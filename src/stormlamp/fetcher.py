"""Streaming SHA-256 verification, host-only corpus fetch, and safe archive unpack."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import shutil
import sys
import tarfile
import time
import urllib.parse
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from stormlamp import __version__
from stormlamp.manifest import (
    CorpusManifest,
    LockEntry,
    ManifestArtifact,
    ManifestPack,
    ManifestSearchModel,
    load_lockfile,
    save_lockfile,
)

STREAM_CHUNK_BYTES = 1024 * 1024  # 1 MiB streaming buffer
DEFAULT_MAX_ARCHIVE_BYTES = 8 * 1024 * 1024 * 1024  # 8 GiB unpack guard
DEFAULT_MAX_ARCHIVE_FILES = 10_000
DEFAULT_FETCH_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 stormlamp/0.1"
)
KIWIX_DATED_ZIM_RE = re.compile(
    r"^(https://download\.kiwix\.org/zim/[^/]+/)([^/]+_)(\d{4}-\d{2}[a-z]?)\.zim$"
)


class VerificationError(RuntimeError):
    """Raised when an artifact fails cryptographic, header, or archive safety checks."""


class StrictPinRequiredError(VerificationError):
    """Raised when attempting to download an unpinned artifact without --trust-first-use."""


@dataclass(frozen=True, slots=True)
class ArtifactStatus:
    doc_id: str
    pack_id: str
    path: Path
    status: str  # "verified", "fetched", "missing", "mismatch", "unpinned"
    sha256: str
    size_bytes: int
    detail: str = ""


def compute_sha256_streaming(file_path: Path, chunk_size: int = STREAM_CHUNK_BYTES) -> tuple[str, int]:
    """Compute (sha256_hex, size_bytes) in constant memory."""
    digest = hashlib.sha256()
    total = 0
    with file_path.open("rb") as fh:
        while True:
            buf = fh.read(chunk_size)
            if not buf:
                break
            digest.update(buf)
            total += len(buf)
    return digest.hexdigest(), total


def verify_magic_header(file_path: Path, filename: str) -> None:
    """Reject HTML captive-portal / 404 pages masquerading as .pdf or .zim downloads."""
    lower = filename.lower()
    with file_path.open("rb") as fh:
        head = fh.read(16)
    if not head:
        raise VerificationError(f"Empty artifact file: {file_path}")
    if lower.endswith(".pdf") and not head.startswith(b"%PDF-"):
        raise VerificationError(
            f"Invalid PDF header in {file_path.name}: expected b'%PDF-', got {head[:8]!r}"
        )
    if lower.endswith(".zim") and not head.startswith(b"ZIM\x04"):
        raise VerificationError(
            f"Invalid ZIM header in {file_path.name}: expected b'ZIM\\x04', got {head[:8]!r}"
        )
    if lower.endswith(".pmtiles") and not head.startswith(b"PMTiles"):
        raise VerificationError(
            f"Invalid PMTiles header in {file_path.name}: expected b'PMTiles', got {head[:8]!r}"
        )


def resolve_artifact_path(corpus_root: Path, pack: ManifestPack, artifact: ManifestArtifact) -> Path:
    base_dir = pack.target_subdir(corpus_root).resolve()
    dest = (base_dir / artifact.filename).resolve()
    if not dest.is_relative_to(corpus_root.resolve()):
        raise VerificationError(f"Resolved path {dest} escapes corpus_root {corpus_root}")
    return dest


def expected_sha256_for(artifact: ManifestArtifact, lock_entries: dict[str, LockEntry]) -> str:
    if artifact.sha256:
        return artifact.sha256.lower()
    locked = lock_entries.get(artifact.doc_id)
    return locked.sha256.lower() if locked else ""


def verify_corpus(
    manifest: CorpusManifest,
    corpus_root: Path,
    *,
    pack_ids: list[str] | None = None,
    include_optional: bool = False,
    lockfile_path: Path | None = None,
) -> list[ArtifactStatus]:
    """Verify every present or expected artifact against manifest + lockfile SHA-256."""
    lpath = lockfile_path or (corpus_root / "corpus-lock.json")
    locks = load_lockfile(lpath)
    results: list[ArtifactStatus] = []

    for pack in manifest.select_packs(pack_ids=pack_ids, include_optional=include_optional):
        for art in pack.artifacts:
            dest = resolve_artifact_path(corpus_root, pack, art)
            if not dest.is_file():
                results.append(
                    ArtifactStatus(
                        doc_id=art.doc_id,
                        pack_id=pack.id,
                        path=dest,
                        status="missing",
                        sha256="",
                        size_bytes=0,
                        detail="Artifact not downloaded yet",
                    )
                )
                continue

            try:
                verify_magic_header(dest, art.filename)
            except VerificationError as exc:
                results.append(
                    ArtifactStatus(
                        doc_id=art.doc_id,
                        pack_id=pack.id,
                        path=dest,
                        status="mismatch",
                        sha256="",
                        size_bytes=dest.stat().st_size,
                        detail=str(exc),
                    )
                )
                continue

            actual_sha, actual_size = compute_sha256_streaming(dest)
            expected_sha = expected_sha256_for(art, locks)
            if expected_sha and actual_sha != expected_sha:
                results.append(
                    ArtifactStatus(
                        doc_id=art.doc_id,
                        pack_id=pack.id,
                        path=dest,
                        status="mismatch",
                        sha256=actual_sha,
                        size_bytes=actual_size,
                        detail=f"Expected sha256 {expected_sha}, got {actual_sha}",
                    )
                )
            elif not expected_sha:
                results.append(
                    ArtifactStatus(
                        doc_id=art.doc_id,
                        pack_id=pack.id,
                        path=dest,
                        status="unpinned",
                        sha256=actual_sha,
                        size_bytes=actual_size,
                        detail="Present on disk with valid header, but not pinned in manifest/lockfile",
                    )
                )
            else:
                results.append(
                    ArtifactStatus(
                        doc_id=art.doc_id,
                        pack_id=pack.id,
                        path=dest,
                        status="verified",
                        sha256=actual_sha,
                        size_bytes=actual_size,
                        detail="SHA-256 verified",
                    )
                )

    return results


def _resolve_kiwix_rotated_url(client: httpx.Client, url: str) -> str | None:
    """Resolve the newest `<prefix>_YYYY-MM.zim` in the same Kiwix directory on 404."""
    m = KIWIX_DATED_ZIM_RE.match(url)
    if not m:
        return None
    dir_url, prefix, _ = m.groups()
    resp = client.get(dir_url)
    if resp.status_code != 200:
        return None
    candidates = sorted(
        href
        for href in re.findall(r'href="([^"]+\.zim)"', resp.text)
        if href.startswith(prefix) and "/" not in href
    )
    if not candidates:
        return None
    return f"{dir_url}{candidates[-1]}"


def _download_https_with_retries(
    client: httpx.Client,
    url: str,
    part_path: Path,
    *,
    doc_id: str,
    trust_first_use: bool,
    expected_sha: str,
    max_attempts: int = 3,
    progress_cb: Callable[[str, int, int], None] | None = None,
) -> tuple[str, int, str]:
    """Stream an HTTPS artifact to `part_path` with retries on transient mid-stream disconnects."""
    target_url = url
    last_exc: Exception | None = None
    for attempt in range(1, max(1, max_attempts) + 1):
        digest = hashlib.sha256()
        total_bytes = 0
        try:
            sys.stderr.write(f"[stormlamp fetch] {doc_id} (attempt {attempt}/{max_attempts})...\n")
            sys.stderr.flush()
            # CDC rejects the browser-style user agent on its public PDF downloads.
            headers = None
            if urllib.parse.urlsplit(target_url).hostname == "www.cdc.gov":
                headers = {"User-Agent": f"Stormlamp/{__version__}"}
            with client.stream("GET", target_url, headers=headers) as resp:
                if resp.status_code == 404 and trust_first_use and not expected_sha:
                    rotated = _resolve_kiwix_rotated_url(client, target_url)
                    if rotated and rotated != target_url:
                        target_url = rotated
                        continue
                if resp.status_code in {429, 500, 502, 503, 504} and attempt < max_attempts:
                    raise httpx.HTTPStatusError(
                        f"Transient HTTP {resp.status_code} for {doc_id}",
                        request=resp.request,
                        response=resp,
                    )
                resp.raise_for_status()
                cl_hdr = (resp.headers.get("content-length") or "").strip()
                expected_bytes = int(cl_hdr) if cl_hdr.isdigit() else 0
                last_emit = 0.0
                if progress_cb is not None:
                    progress_cb(doc_id, 0, expected_bytes)
                with part_path.open("wb") as out_fh:
                    for chunk in resp.iter_bytes(chunk_size=STREAM_CHUNK_BYTES):
                        if not chunk:
                            continue
                        digest.update(chunk)
                        out_fh.write(chunk)
                        total_bytes += len(chunk)
                        if progress_cb is not None:
                            now_t = time.monotonic()
                            if now_t - last_emit >= 0.2:
                                progress_cb(doc_id, total_bytes, expected_bytes)
                                last_emit = now_t
                if progress_cb is not None:
                    progress_cb(doc_id, total_bytes, expected_bytes or total_bytes)
            mb = total_bytes / (1024 * 1024)
            sys.stderr.write(f"[stormlamp fetch] {doc_id}: ok ({mb:.2f} MiB)\n")
            sys.stderr.flush()
            return digest.hexdigest(), total_bytes, target_url
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            last_exc = exc
            part_path.unlink(missing_ok=True)
            is_retryable_status = isinstance(exc, httpx.HTTPStatusError) and (
                exc.response is not None and exc.response.status_code in {429, 500, 502, 503, 504}
            )
            if attempt >= max_attempts or (
                isinstance(exc, httpx.HTTPStatusError) and not is_retryable_status
            ):
                raise
            delay = min(1.5 * attempt, 5.0)
            sys.stderr.write(
                f"[stormlamp fetch] {doc_id}: transient error ({exc}); retrying in {delay:.1f}s...\n"
            )
            sys.stderr.flush()
            time.sleep(delay)
    assert last_exc is not None
    raise last_exc


def fetch_packs(
    manifest: CorpusManifest,
    corpus_root: Path,
    *,
    repo_base: Path,
    pack_ids: list[str] | None = None,
    include_optional: bool = False,
    trust_first_use: bool = False,
    allow_file_urls: bool = False,
    update: bool = False,
    http_client: httpx.Client | None = None,
    progress_cb: Callable[[str, int, int], None] | None = None,
) -> list[ArtifactStatus]:
    """Host/appliance downloader with streaming SHA-256 verification and atomic .part rename."""
    corpus_root = corpus_root.resolve()
    corpus_root.mkdir(parents=True, exist_ok=True)
    for subdir in ("pdfs", "pages", "zims", "maps", "index"):
        dpath = corpus_root / subdir
        dpath.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            dpath.chmod(0o755)
    lock_path = corpus_root / "corpus-lock.json"
    locks = load_lockfile(lock_path)
    locks_dirty = False
    results: list[ArtifactStatus] = []

    owns_client = http_client is None
    client = http_client or httpx.Client(
        follow_redirects=True,
        timeout=httpx.Timeout(120.0, connect=20.0),
        headers={"User-Agent": DEFAULT_FETCH_USER_AGENT},
    )

    try:
        for pack in manifest.select_packs(pack_ids=pack_ids, include_optional=include_optional):
            for art in pack.artifacts:
                dest = resolve_artifact_path(corpus_root, pack, art)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with contextlib.suppress(OSError):
                    dest.parent.chmod(0o755)
                locked_entry = locks.get(art.doc_id)
                expected_sha = expected_sha256_for(art, locks)
                local_src_sha = ""
                download_url = art.url
                is_upgrade = False

                if art.url.startswith("local://") and not art.sha256:
                    rel_local = art.url[len("local://") :].lstrip("/")
                    src_candidate = (repo_base / rel_local).resolve()
                    if src_candidate.is_relative_to(repo_base.resolve()) and src_candidate.is_file():
                        local_src_sha, _ = compute_sha256_streaming(src_candidate)
                        expected_sha = local_src_sha

                # Skip re-downloading if already present and verified (unless update detects newer upstream)
                if dest.is_file():
                    verify_magic_header(dest, art.filename)
                    actual_sha, actual_size = compute_sha256_streaming(dest)
                    if not update:
                        if expected_sha:
                            if actual_sha != expected_sha:
                                if not local_src_sha:
                                    hint = (
                                        " manifest.toml now pins a different file; run "
                                        "`./stormlamp fetch --update` to replace the old copy."
                                        if art.sha256
                                        else ""
                                    )
                                    raise VerificationError(
                                        f"Existing file {dest} failed SHA-256 check: "
                                        f"expected {expected_sha}, got {actual_sha}.{hint}"
                                    )
                            else:
                                results.append(
                                    ArtifactStatus(
                                        doc_id=art.doc_id,
                                        pack_id=pack.id,
                                        path=dest,
                                        status="verified",
                                        sha256=actual_sha,
                                        size_bytes=actual_size,
                                        detail="Already present and SHA-256 verified",
                                    )
                                )
                                continue
                        elif trust_first_use:
                            locks[art.doc_id] = LockEntry(
                                doc_id=art.doc_id,
                                pack_id=pack.id,
                                relpath=str(dest.relative_to(corpus_root)),
                                sha256=actual_sha,
                                size_bytes=actual_size,
                                resolved_url=art.url if not art.url.startswith("local://") else "",
                            )
                            locks_dirty = True
                            results.append(
                                ArtifactStatus(
                                    doc_id=art.doc_id,
                                    pack_id=pack.id,
                                    path=dest,
                                    status="verified",
                                    sha256=actual_sha,
                                    size_bytes=actual_size,
                                    detail="Pinned existing file via --trust-first-use",
                                )
                            )
                            continue
                    else:
                        # Update mode: check manifest SHA-256 changes, rotated Kiwix ZIMs, or changed URLs
                        if art.url.startswith("local://") or art.sha256:
                            if expected_sha and actual_sha == expected_sha:
                                results.append(
                                    ArtifactStatus(
                                        doc_id=art.doc_id,
                                        pack_id=pack.id,
                                        path=dest,
                                        status="verified",
                                        sha256=actual_sha,
                                        size_bytes=actual_size,
                                        detail="Already on latest pinned version",
                                    )
                                )
                                continue
                            is_upgrade = True
                        elif KIWIX_DATED_ZIM_RE.match(art.url):
                            rotated = _resolve_kiwix_rotated_url(client, art.url)
                            candidate_url = rotated or art.url
                            baseline_url = (
                                locked_entry.resolved_url
                                if (locked_entry is not None and locked_entry.resolved_url)
                                else art.url
                            )
                            if (
                                expected_sha
                                and actual_sha == expected_sha
                                and candidate_url == baseline_url
                            ):
                                if locked_entry is not None and not locked_entry.resolved_url:
                                    locks[art.doc_id] = LockEntry(
                                        doc_id=art.doc_id,
                                        pack_id=pack.id,
                                        relpath=locked_entry.relpath,
                                        sha256=locked_entry.sha256,
                                        size_bytes=locked_entry.size_bytes,
                                        resolved_url=candidate_url,
                                    )
                                    locks_dirty = True
                                results.append(
                                    ArtifactStatus(
                                        doc_id=art.doc_id,
                                        pack_id=pack.id,
                                        path=dest,
                                        status="verified",
                                        sha256=actual_sha,
                                        size_bytes=actual_size,
                                        detail="Already on latest Kiwix release",
                                    )
                                )
                                continue
                            if not expected_sha and not trust_first_use:
                                raise StrictPinRequiredError(
                                    f"Artifact {art.doc_id!r} ({art.filename}) has no pinned sha256 in "
                                    "manifest.toml or corpus-lock.json. Pass --trust-first-use on initial "
                                    "download to record its SHA-256 into corpus-lock.json."
                                )
                            download_url = candidate_url
                            expected_sha = ""
                            is_upgrade = True
                        else:
                            baseline_url = (
                                locked_entry.resolved_url
                                if (locked_entry is not None and locked_entry.resolved_url)
                                else ""
                            )
                            if (
                                expected_sha
                                and actual_sha == expected_sha
                                and (not baseline_url or baseline_url == art.url)
                            ):
                                if locked_entry is not None and not locked_entry.resolved_url:
                                    locks[art.doc_id] = LockEntry(
                                        doc_id=art.doc_id,
                                        pack_id=pack.id,
                                        relpath=locked_entry.relpath,
                                        sha256=locked_entry.sha256,
                                        size_bytes=locked_entry.size_bytes,
                                        resolved_url=art.url,
                                    )
                                    locks_dirty = True
                                results.append(
                                    ArtifactStatus(
                                        doc_id=art.doc_id,
                                        pack_id=pack.id,
                                        path=dest,
                                        status="verified",
                                        sha256=actual_sha,
                                        size_bytes=actual_size,
                                        detail="Already present and SHA-256 verified",
                                    )
                                )
                                continue
                            if not expected_sha and not trust_first_use:
                                raise StrictPinRequiredError(
                                    f"Artifact {art.doc_id!r} ({art.filename}) has no pinned sha256 in "
                                    "manifest.toml or corpus-lock.json. Pass --trust-first-use on initial "
                                    "download to record its SHA-256 into corpus-lock.json."
                                )
                            expected_sha = ""
                            is_upgrade = True

                if (
                    not expected_sha
                    and not trust_first_use
                    and not is_upgrade
                    and not art.url.startswith("local://")
                ):
                    raise StrictPinRequiredError(
                        f"Artifact {art.doc_id!r} ({art.filename}) has no pinned sha256 in "
                        "manifest.toml or corpus-lock.json. Pass --trust-first-use on initial "
                        "host download to record its SHA-256 into corpus-lock.json."
                    )

                # On initial download in update mode for a Kiwix dated ZIM, resolve newest snapshot upfront
                if (
                    update
                    and not dest.is_file()
                    and not art.sha256
                    and KIWIX_DATED_ZIM_RE.match(download_url)
                ):
                    rotated_new = _resolve_kiwix_rotated_url(client, download_url)
                    if rotated_new:
                        download_url = rotated_new

                part_path = dest.with_name(f".{dest.name}.part.{os.getpid()}")
                digest = hashlib.sha256()
                actual_sha = ""
                total_bytes = 0
                final_resolved_url = ""

                try:
                    if download_url.startswith("local://"):
                        rel = download_url[len("local://") :].lstrip("/")
                        src_local = (repo_base / rel).resolve()
                        if not src_local.is_relative_to(repo_base.resolve()) or not src_local.is_file():
                            raise VerificationError(f"Invalid local:// artifact source: {download_url}")
                        with src_local.open("rb") as src_fh, part_path.open("wb") as out_fh:
                            while True:
                                chunk = src_fh.read(STREAM_CHUNK_BYTES)
                                if not chunk:
                                    break
                                digest.update(chunk)
                                out_fh.write(chunk)
                                total_bytes += len(chunk)
                    else:
                        parsed = urllib.parse.urlparse(download_url)
                        if parsed.scheme == "file":
                            if not allow_file_urls:
                                raise VerificationError(
                                    f"file:// URL {download_url!r} rejected without allow_file_urls=True"
                                )
                            src_file = Path(urllib.parse.unquote(parsed.path)).resolve()
                            with src_file.open("rb") as src_fh, part_path.open("wb") as out_fh:
                                while True:
                                    chunk = src_fh.read(STREAM_CHUNK_BYTES)
                                    if not chunk:
                                        break
                                    digest.update(chunk)
                                    out_fh.write(chunk)
                                    total_bytes += len(chunk)
                        elif parsed.scheme == "https":
                            actual_sha, total_bytes, final_resolved_url = _download_https_with_retries(
                                client,
                                download_url,
                                part_path,
                                doc_id=art.doc_id,
                                trust_first_use=(trust_first_use or is_upgrade),
                                expected_sha=expected_sha,
                                progress_cb=progress_cb,
                            )
                        else:
                            raise VerificationError(
                                f"Insecure or unsupported URL scheme {parsed.scheme!r} for {art.doc_id}; "
                                "only https:// and local:// are allowed."
                            )

                    verify_magic_header(part_path, art.filename)
                    if not actual_sha:
                        actual_sha = digest.hexdigest()
                    if expected_sha and actual_sha != expected_sha:
                        raise VerificationError(
                            f"SHA-256 mismatch for {art.doc_id}: expected {expected_sha}, got {actual_sha}"
                        )

                    part_path.chmod(0o644)
                    part_path.replace(dest)
                except Exception:
                    part_path.unlink(missing_ok=True)
                    raise

                if not art.sha256 or local_src_sha or art.doc_id in locks:
                    locks[art.doc_id] = LockEntry(
                        doc_id=art.doc_id,
                        pack_id=pack.id,
                        relpath=str(dest.relative_to(corpus_root)),
                        sha256=actual_sha,
                        size_bytes=total_bytes,
                        resolved_url=final_resolved_url,
                    )
                    locks_dirty = True

                detail_msg = (
                    f"Updated ({final_resolved_url.rsplit('/', 1)[-1]})"
                    if (is_upgrade and final_resolved_url)
                    else ("Updated and verified" if is_upgrade else "Downloaded and verified")
                )
                results.append(
                    ArtifactStatus(
                        doc_id=art.doc_id,
                        pack_id=pack.id,
                        path=dest,
                        status="fetched",
                        sha256=actual_sha,
                        size_bytes=total_bytes,
                        detail=detail_msg,
                    )
                )
    finally:
        if locks_dirty:
            save_lockfile(lock_path, locks)
        if owns_client:
            client.close()

    return results


@dataclass(frozen=True, slots=True)
class SearchModelFileStatus:
    model: str
    path: Path
    status: str  # "verified", "fetched", "missing", "mismatch", "present-unlisted"
    sha256: str
    size_bytes: int
    detail: str = ""


def _off_value(setting: str) -> str:
    return "hashed" if setting == "EMBED_MODEL_NAME" else "none"


def search_model_fix_hint(manifest: CorpusManifest | None, setting: str, model_name: str) -> str:
    """What to run when the model named by `setting` (`EMBED_MODEL_NAME`/`RERANK_MODEL_NAME`) is missing."""
    off = _off_value(setting)
    off_effect = (
        "use the basic built-in search model"
        if setting == "EMBED_MODEL_NAME"
        else "search without re-sorting the results"
    )
    listed = manifest.find_search_model(model_name) if manifest is not None else None
    if listed is not None:
        gb = listed.total_bytes / 1e9
        return (
            f"Run `./stormlamp fetch` to download it ({gb:.1f} GB), "
            f"or set {setting}={off} in .env to {off_effect}."
        )
    role = "embedder" if setting == "EMBED_MODEL_NAME" else "reranker"
    names = [m.name for m in manifest.search_models if m.role == role] if manifest is not None else []
    choices = f" ({', '.join(names)})" if names else ""
    return (
        f"Stormlamp doesn't download {model_name}. Set {setting} in .env to a model it "
        f"downloads{choices} and run `./stormlamp fetch`, set {setting}={off} to {off_effect}, "
        "or put a .safetensors copy of the model in the models folder yourself."
    )


def search_model_statuses(
    manifest: CorpusManifest,
    *,
    embed_model_name: str,
    rerank_model_name: str,
    models_embed_root: Path,
    verify_only: bool,
    http_client: httpx.Client | None = None,
) -> list[SearchModelFileStatus]:
    """Fetch (or check) the search models that `EMBED_MODEL_NAME` and `RERANK_MODEL_NAME` turn on.

    Models the manifest lists are downloaded and checked against their pins. A model it
    doesn't list is accepted when a `.safetensors` copy is already on disk; otherwise fetching
    raises VerificationError with what to set, and checking reports it as missing.
    """
    from stormlamp.search import (
        _has_safetensors_weights,
        is_hashed_embedder_setting,
        is_reranker_disabled_setting,
        search_model_dirs,
    )

    wanted: list[tuple[str, str]] = []
    if not is_hashed_embedder_setting(embed_model_name):
        wanted.append(("EMBED_MODEL_NAME", embed_model_name.strip()))
    if not is_reranker_disabled_setting(rerank_model_name):
        wanted.append(("RERANK_MODEL_NAME", rerank_model_name.strip()))
    listed: list[ManifestSearchModel] = []
    unlisted: list[SearchModelFileStatus] = []
    for setting, name in wanted:
        entry = manifest.find_search_model(name)
        if entry is not None:
            listed.append(entry)
            continue
        dirs = search_model_dirs(models_embed_root, name)
        on_disk = next((d for d in dirs if _has_safetensors_weights(d)), None)
        if on_disk is not None:
            unlisted.append(
                SearchModelFileStatus(
                    name,
                    on_disk,
                    "present-unlisted",
                    "",
                    0,
                    detail="not in Stormlamp's download list; using the copy on disk unchecked",
                )
            )
        elif verify_only:
            hint = search_model_fix_hint(manifest, setting, name)
            unlisted.append(SearchModelFileStatus(name, dirs[0], "missing", "", 0, detail=hint))
        else:
            raise VerificationError(
                f"{setting}={name} isn't in the models folder. "
                + search_model_fix_hint(manifest, setting, name)
            )
    return [
        *fetch_search_models(
            listed, models_embed_root, verify_only=verify_only, http_client=http_client
        ),
        *unlisted,
    ]


def fetch_search_models(
    models: list[ManifestSearchModel],
    models_embed_root: Path,
    *,
    verify_only: bool = False,
    http_client: httpx.Client | None = None,
) -> list[SearchModelFileStatus]:
    """Download (or with `verify_only`, check) each model file against its pinned SHA-256.

    Files land in `MODELS_EMBED_ROOT/<model short name>/`. A file that's present with the
    right digest is left alone; a wrong one is replaced. Downloads go to a `.part` file and
    are renamed only after the digest and size match.
    """
    results: list[SearchModelFileStatus] = []
    owns_client = http_client is None and not verify_only
    client = http_client
    if client is None and not verify_only:
        client = httpx.Client(
            follow_redirects=True,
            timeout=httpx.Timeout(120.0, connect=20.0),
            headers={"User-Agent": DEFAULT_FETCH_USER_AGENT},
        )
    try:
        for model in models:
            target = (models_embed_root / model.dir_name).resolve()
            for mf in model.files:
                dest = (target / mf.path).resolve()
                if not dest.is_relative_to(target):
                    raise VerificationError(f"{model.name}: file {mf.path!r} escapes {target}")
                if dest.is_file():
                    actual, size = compute_sha256_streaming(dest)
                    if actual == mf.sha256:
                        results.append(
                            SearchModelFileStatus(model.name, dest, "verified", actual, size)
                        )
                        continue
                    if verify_only:
                        results.append(
                            SearchModelFileStatus(
                                model.name,
                                dest,
                                "mismatch",
                                actual,
                                size,
                                detail=f"expected {mf.sha256}",
                            )
                        )
                        continue
                elif verify_only:
                    results.append(SearchModelFileStatus(model.name, dest, "missing", "", 0))
                    continue
                assert client is not None
                dest.parent.mkdir(parents=True, exist_ok=True)
                part = dest.with_name(f".{dest.name}.part.{os.getpid()}")
                try:
                    actual, size, _ = _download_https_with_retries(
                        client,
                        model.file_url(mf),
                        part,
                        doc_id=f"{model.name}/{mf.path}",
                        trust_first_use=False,
                        expected_sha=mf.sha256,
                    )
                    if actual != mf.sha256 or size != mf.size_bytes:
                        raise VerificationError(
                            f"{model.name}/{mf.path}: download doesn't match its pin "
                            f"(expected {mf.sha256}, {mf.size_bytes} bytes; "
                            f"got {actual}, {size} bytes)"
                        )
                    part.chmod(0o644)
                    part.replace(dest)
                finally:
                    part.unlink(missing_ok=True)
                results.append(SearchModelFileStatus(model.name, dest, "fetched", actual, size))
    finally:
        if owns_client and client is not None:
            client.close()
    return results


def safe_extract_archive(
    archive_path: Path,
    dest_dir: Path,
    *,
    max_total_bytes: int = DEFAULT_MAX_ARCHIVE_BYTES,
    max_files: int = DEFAULT_MAX_ARCHIVE_FILES,
) -> list[Path]:
    """Extract .zip or .tar(.gz/.zst/.bz2) rejecting path traversal, symlinks, and zip bombs."""
    dest_resolved = dest_dir.resolve()
    dest_resolved.mkdir(parents=True, exist_ok=True)
    extracted: list[Path] = []
    total_written = 0
    file_count = 0

    def _safe_target(member_name: str) -> Path:
        if not member_name or member_name.startswith(("/", "\\")) or "\x00" in member_name:
            raise VerificationError(f"Unsafe archive member path: {member_name!r}")
        parts = Path(member_name).parts
        if ".." in parts:
            raise VerificationError(f"Archive path traversal rejected: {member_name!r}")
        target = (dest_resolved / member_name).resolve()
        if not target.is_relative_to(dest_resolved):
            raise VerificationError(f"Archive member {member_name!r} escapes {dest_resolved}")
        return target

    name_lower = archive_path.name.lower()
    if name_lower.endswith(".zip"):
        with zipfile.ZipFile(archive_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                # Reject Unix symlinks encoded in external_attr (S_IFLNK = 0o120000)
                unix_mode = (info.external_attr >> 16) & 0o170000
                if unix_mode == 0o120000:
                    raise VerificationError(f"Symlink rejected in zip archive: {info.filename!r}")
                file_count += 1
                if file_count > max_files:
                    raise VerificationError(f"Archive exceeds max_files={max_files}")
                target = _safe_target(info.filename)
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, target.open("wb") as dst:
                    while True:
                        buf = src.read(STREAM_CHUNK_BYTES)
                        if not buf:
                            break
                        total_written += len(buf)
                        if total_written > max_total_bytes:
                            target.unlink(missing_ok=True)
                            raise VerificationError(
                                f"Archive decompression exceeded max_total_bytes={max_total_bytes}"
                            )
                        dst.write(buf)
                extracted.append(target)
    elif ".tar" in name_lower or name_lower.endswith(".tgz"):
        with tarfile.open(archive_path, "r:*") as tf:
            for member in tf.getmembers():
                if member.isdir():
                    continue
                if member.issym() or member.islnk() or member.ischr() or member.isblk() or member.isfifo():
                    raise VerificationError(
                        f"Special tar member (symlink/hardlink/device) rejected: {member.name!r}"
                    )
                if not member.isfile():
                    raise VerificationError(f"Unsupported tar member type: {member.name!r}")
                file_count += 1
                if file_count > max_files:
                    raise VerificationError(f"Archive exceeds max_files={max_files}")
                target = _safe_target(member.name)
                target.parent.mkdir(parents=True, exist_ok=True)
                src_io = tf.extractfile(member)
                if src_io is None:
                    continue
                with src_io, target.open("wb") as dst:
                    shutil.copyfileobj(src_io, dst, length=STREAM_CHUNK_BYTES)
                total_written += target.stat().st_size
                if total_written > max_total_bytes:
                    target.unlink(missing_ok=True)
                    raise VerificationError(
                        f"Archive decompression exceeded max_total_bytes={max_total_bytes}"
                    )
                extracted.append(target)
    else:
        raise VerificationError(f"Unsupported archive format: {archive_path.name}")

    return extracted
