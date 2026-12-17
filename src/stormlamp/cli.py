"""Command-line interface (`stormlamp`) for corpus management, serving, and safety evals."""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import io
import json
import os
import re
import shutil
import sys
import tarfile
import tomllib
import urllib.parse
from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx
import uvicorn

from stormlamp.binder import lint_binder_cards, write_static_binder_html
from stormlamp.cards import _match_golden_cards, card_text
from stormlamp.config import OffgridSettings, load_settings, repo_root
from stormlamp.emergency_eval import load_eval_cases, run_e2e_eval, run_retrieval_eval
from stormlamp.fetcher import (
    DEFAULT_FETCH_USER_AGENT,
    VerificationError,
    fetch_packs,
    resolve_artifact_path,
    search_model_fix_hint,
    search_model_statuses,
    verify_corpus,
    verify_magic_header,
)
from stormlamp.hotspot import add_hotspot_subparser, run_hotspot_args
from stormlamp.ingest import catalog_custom_zim_file, ingest_corpus
from stormlamp.llm_client import (
    ClinicalLLMClient,
    GroundedAnswer,
    is_failover_eligible_llm_error,
)
from stormlamp.manifest import (
    CorpusManifest,
    GoldenMinuteCard,
    load_binder_modules_and_cards,
    load_manifest,
)
from stormlamp.search import (
    Embedder,
    HashedClinicalEmbedder,
    HybridCorpusSearcher,
    Reranker,
    SearchModelUnavailableError,
    build_default_embedder,
    build_default_reranker,
    resolve_search_model_precision,
)
from stormlamp.server import OFFLINE_SEARCH_MODEL_ID, create_app
from stormlamp.web_agent import save_custom_zim_from_url
from stormlamp.zim_search import ZimCorpusManager, write_kiwix_library_xml


def _build_cli_offline_grounded_answer(
    question: str,
    *,
    searcher: HybridCorpusSearcher,
    cards: list[GoldenMinuteCard],
    zim_mgr: ZimCorpusManager,
    banner: str,
) -> GroundedAnswer:
    matched_cards = _match_golden_cards(cards, question)
    tier1_hits = searcher.search(question, top_k=5)
    zim_hits = zim_mgr.search_all(question, limit=4)

    lines: list[str] = [f"*{banner}*"]
    cites: list[str] = []
    diags: list[str] = []
    pdfs: list[str] = []

    for card in matched_cards:
        cid = f"[tier0:{card.id}]"
        cites.append(cid)
        lines.append(f"### {card.title} {cid}\n{card_text(card, markdown=True)}")

    for h in tier1_hits:
        if h.citation not in cites:
            cites.append(h.citation)
        if h.diagram_url and h.diagram_url not in diags:
            diags.append(h.diagram_url)
        if h.pdf_url and h.pdf_url not in pdfs:
            pdfs.append(h.pdf_url)
        link_row: list[str] = []
        if h.pdf_url:
            link_row.append(f"[Open PDF]({h.pdf_url})")
        if h.diagram_url:
            link_row.append(f"![Diagram]({h.diagram_url})")
        tail = ("\n\n" + " · ".join(link_row)) if link_row else ""
        lines.append(f"### {h.title} {h.citation}\n{h.content_markdown[:1400].strip()}{tail}")

    for zh in zim_hits:
        zc = f"[zim:{zh.zim_id}:{zh.entry_path}]"
        if zc not in cites:
            cites.append(zc)
        lines.append(f"- **{zh.title}** {zc}: {zh.snippet}")

    if len(lines) == 1:
        lines.append("No matching offline manual passages or Golden Minute cards found.")

    return GroundedAnswer(
        question=question,
        answer="\n\n".join(lines),
        model=OFFLINE_SEARCH_MODEL_ID,
        ttft_seconds=0.0,
        total_seconds=0.0,
        citations_retrieved=cites,
        diagram_urls_retrieved=diags,
        pdf_urls_retrieved=pdfs,
        safety_warnings=[],
        reasoning_content="",
        tool_calls_count=0,
    )


def _emit_json(data: Any) -> None:
    def _default(obj: Any) -> str:
        if isinstance(obj, Path):
            return str(obj)
        raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")

    sys.stdout.write(json.dumps(data, indent=2, default=_default) + "\n")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="stormlamp",
        description="Self-hosted offline emergency medical manuals, vector maps, Kiwix, and resilient AI",
    )
    parser.add_argument("--dotenv", type=Path, default=None, help="Optional path to .env file")
    parser.add_argument("--corpus-root", type=Path, default=None, help="Override CORPUS_ROOT")
    parser.add_argument(
        "--llm-mode",
        choices=["local", "none", "navigator", "cloud", "hybrid"],
        default=None,
        help="Override LLM_MODE (local, none, navigator, cloud, or hybrid)",
    )
    parser.add_argument(
        "--base-url", type=str, default=None, help="Override LLM_BASE_URL / OPENAI_BASE_URL"
    )
    parser.add_argument("--model", type=str, default=None, help="Override OPENAI_MODEL")
    parser.add_argument(
        "--public-base-url",
        type=str,
        default=None,
        help="Override PUBLIC_BASE_URL (default empty for root-relative /emergency and /kiwix links)",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_packs = sub.add_parser("packs", help="List additive packs defined in manifest.toml")
    p_packs.add_argument("--all", action="store_true", help="Include disabled-by-default optional packs")

    p_fetch = sub.add_parser("fetch", help="Download packs on the host with streaming SHA-256 verification")
    p_fetch.add_argument(
        "--preset",
        choices=["starter", "standard", "full"],
        default=None,
        help=(
            "Disk-budget preset: 'starter' (~163 MB core PDFs + binder), "
            "'standard' (~35 GB default PDFs + WikiMed/ZIMs), or 'full' (~150 GB all packs). "
            "Every preset also downloads the search models (~1.3 GB with the defaults)"
        ),
    )
    p_fetch.add_argument("--pack", action="append", default=None, help="Specific pack ID(s) to fetch")
    p_fetch.add_argument("--include-optional", action="store_true", help="Also fetch optional packs")
    p_fetch.add_argument(
        "--trust-first-use",
        action="store_true",
        help="Pin SHA-256 into corpus-lock.json on initial download when manifest sha256 is empty",
    )
    p_fetch.add_argument(
        "--update",
        action="store_true",
        help="Check upstream for newer Kiwix monthly ZIMs or updated manifest pins and upgrade in place",
    )
    p_fetch.add_argument("--allow-file-urls", action="store_true", help="Allow file:// local mirror URLs")
    p_fetch.add_argument(
        "--skip-search-models",
        action="store_true",
        help="Don't download the search models named by EMBED_MODEL_NAME and RERANK_MODEL_NAME",
    )

    p_verify = sub.add_parser("verify", help="Verify SHA-256 digests and magic headers in CORPUS_ROOT")
    p_verify.add_argument("--pack", action="append", default=None, help="Specific pack ID(s) to verify")
    p_verify.add_argument("--include-optional", action="store_true", help="Include optional packs")
    p_verify.add_argument(
        "--require-present", action="store_true", help="Fail if any selected artifact is missing"
    )

    p_ingest = sub.add_parser(
        "ingest",
        help="Incrementally parse PDFs (preserving tables), render 200-DPI WebPs, and update index",
    )
    p_ingest.add_argument("--pack", action="append", default=None, help="Specific pack ID(s) to ingest")
    p_ingest.add_argument(
        "--parser",
        choices=["auto", "docling", "poppler-xml"],
        default="auto",
        help="PDF table/layout parser backend",
    )
    p_ingest.add_argument("--dpi", type=int, default=None, help="Override PDF page WebP render DPI")
    p_ingest.add_argument("--force", action="store_true", help="Re-index even if SHA-256 is unchanged")

    p_search = sub.add_parser("search", help="Run offline hybrid search without any LLM server")
    p_search.add_argument("query", type=str, help="Clinical or survival search query")
    p_search.add_argument("--top-k", type=int, default=5, help="Max Tier 1 hits")
    p_search.add_argument("--category", type=str, default=None, help="Filter by category")

    p_ask = sub.add_parser("ask", help="Run a grounded clinical/emergency query against OPENAI_BASE_URL")
    p_ask.add_argument("question", type=str, help="Emergency clinical or survival question")
    p_ask.add_argument("--image", type=Path, default=None, help="Optional image file for VLM upload")
    p_ask.add_argument("--tool-loop", action="store_true", help="Enable multi-turn OpenAI tool calls")
    p_ask.add_argument(
        "--allow-unsafe-model", action="store_true", help="Bypass abliterated/<7B model block"
    )

    p_eval = sub.add_parser("eval", help="Run the life-safety verification gate")
    p_eval.add_argument(
        "--mode",
        choices=["retrieval", "e2e"],
        default="retrieval",
        help="'retrieval' checks offline index only; 'e2e' grades live /v1 model answers",
    )
    p_eval.add_argument("--category", type=str, default=None, help="Run only one category")
    p_eval.add_argument("--limit", type=int, default=None, help="Limit number of cases")
    p_eval.add_argument("--allow-unsafe-model", action="store_true", help="Allow unsafe model checkpoint")
    p_eval.add_argument(
        "--min-pass-rate", type=float, default=0.85, help="Minimum overall pass rate (0 to 1)"
    )

    p_doc = sub.add_parser(
        "doctor", help="Audit host tools, offline corpus readiness, and /v1 model safety"
    )
    p_doc.add_argument(
        "--allow-empty", action="store_true", help="Allow a cards-only library with no indexed manuals"
    )
    p_doc.add_argument("--check-llm", action="store_true", help="Also query OPENAI_BASE_URL/models")

    p_add = sub.add_parser(
        "add-doc",
        help="Fetch or copy one or more .pdf/.md/.txt files into local_custom_pdfs and index immediately",
    )
    p_add.add_argument(
        "sources",
        nargs="+",
        help="One or more https:// URLs or local file paths (.pdf, .md, .txt)",
    )
    p_add.add_argument(
        "--filename",
        type=str,
        default=None,
        help="Optional target filename (when adding a single source)",
    )
    p_add.add_argument(
        "--parser",
        choices=["auto", "docling", "poppler-xml"],
        default="poppler-xml",
        help="PDF table/layout parser backend (default: poppler-xml)",
    )

    p_add_zim = sub.add_parser(
        "add-zim",
        help="Fetch or copy one or more Kiwix .zim archives into zims/local_custom_zims and hot-reload",
    )
    p_add_zim.add_argument(
        "sources",
        nargs="+",
        help="One or more https:// .zim URLs or local .zim file paths",
    )
    p_add_zim.add_argument(
        "--filename",
        type=str,
        default=None,
        help="Optional target .zim filename (when adding a single source)",
    )

    p_serve = sub.add_parser("serve", help="Run the read-only FastAPI OpenAPI/MCP + :8081 emergency server")
    p_serve.add_argument("--host", type=str, default="0.0.0.0", help="Listen address inside container/host")
    p_serve.add_argument("--port", type=int, default=8090, help="Listen port")
    p_serve.add_argument(
        "--allow-unsafe-model",
        action="store_true",
        help="Deprecated compatibility flag (all upstream models are now exposed without 403 blocks)",
    )

    p_bundle = sub.add_parser(
        "bundle",
        help="Export or import private household files (landmarks, custom PDFs/notes, custom cards)",
    )
    b_sub = p_bundle.add_subparsers(dest="bundle_action", required=True)
    p_bexp = b_sub.add_parser("export", help="Export household layer into a portable .tar.gz archive")
    p_bexp.add_argument("archive", type=Path, help="Output .tar.gz path")
    p_bimp = b_sub.add_parser("import", help="Import a household .tar.gz archive into CORPUS_ROOT")
    p_bimp.add_argument("archive", type=Path, help="Input .tar.gz path")
    p_bimp.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing household files on collision",
    )

    p_binder = sub.add_parser(
        "binder",
        help="Build or lint printable emergency prep cards",
    )
    bn_sub = p_binder.add_subparsers(dest="binder_action", required=True)
    p_bn_build = bn_sub.add_parser("build", help="Render standalone golden-minute-binder.html")
    p_bn_build.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional output HTML path (defaults to binder/golden-minute-binder.html)",
    )
    bn_sub.add_parser("lint", help="Check built-in binder cards against cognitive-load limits")

    add_hotspot_subparser(sub)

    return parser


def resolve_fetch_preset_pack_ids(manifest: CorpusManifest, preset: str) -> tuple[list[str], bool]:
    """Return `(pack_ids, include_optional)` for a `stormlamp fetch --preset` tier."""
    clean = preset.strip().lower()
    if clean == "starter":
        return (
            [p.id for p in manifest.packs if p.kind in {"binder", "pdf"}],
            False,
        )
    if clean == "standard":
        return (
            [p.id for p in manifest.packs if p.default_enabled and p.kind != "custom_dir"],
            False,
        )
    if clean == "full":
        return (
            [p.id for p in manifest.packs if p.kind != "custom_dir"],
            True,
        )
    raise ValueError(f"Unsupported fetch preset {preset!r}")


_MAX_BUNDLE_MEMBER_BYTES = 150 * 1024 * 1024


def _export_household_bundle(corpus_root: Path, archive_path: Path) -> dict[str, Any]:
    root = corpus_root.resolve()
    candidates: list[tuple[str, Path]] = []
    for rel_str in ("maps/landmarks.json", "binder/custom_cards.toml"):
        fp = (root / rel_str).resolve()
        if fp.is_relative_to(root) and fp.is_file() and not fp.is_symlink():
            candidates.append((rel_str, fp))

    custom_pdfs_dir = (root / "pdfs" / "local_custom_pdfs").resolve()
    if custom_pdfs_dir.is_dir():
        for child in sorted(custom_pdfs_dir.iterdir()):
            if (
                child.is_file()
                and not child.is_symlink()
                and not child.name.startswith(".")
                and child.suffix.lower() in {".pdf", ".md", ".txt"}
            ):
                candidates.append((f"pdfs/local_custom_pdfs/{child.name}", child))

    archive_resolved = archive_path.expanduser().resolve()
    archive_resolved.parent.mkdir(parents=True, exist_ok=True)
    meta_bytes = (
        json.dumps(
            {
                "schema_version": 1,
                "created_at": dt.datetime.now(dt.UTC).isoformat(),
                "files": [rel for rel, _ in candidates],
            },
            indent=2,
        )
        + "\n"
    ).encode("utf-8")

    with tarfile.open(archive_resolved, "w:gz") as tf:
        meta_info = tarfile.TarInfo(name="stormlamp-bundle.json")
        meta_info.size = len(meta_bytes)
        meta_info.mtime = int(dt.datetime.now(dt.UTC).timestamp())
        meta_info.mode = 0o644
        tf.addfile(meta_info, io.BytesIO(meta_bytes))
        for rel_arc, src_fp in candidates:
            tf.add(src_fp, arcname=rel_arc, recursive=False)

    return {
        "archive": str(archive_resolved),
        "file_count": len(candidates),
        "files": [rel for rel, _ in candidates],
    }


def _import_household_bundle(
    corpus_root: Path,
    archive_path: Path,
    *,
    overwrite: bool = False,
) -> tuple[list[str], bool]:
    src_arc = archive_path.expanduser().resolve()
    if not src_arc.is_file():
        raise FileNotFoundError(f"Bundle archive not found: {src_arc}")

    root = corpus_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    restored: list[str] = []
    touched_custom_pdfs = False

    with tarfile.open(src_arc, "r:*") as tf:
        for member in tf.getmembers():
            if member.isdir():
                continue
            if not member.isfile():
                raise ValueError(f"Refusing non-regular tar entry {member.name!r}")
            if member.size < 0 or member.size > _MAX_BUNDLE_MEMBER_BYTES:
                raise ValueError(f"Bundle member {member.name!r} exceeds 150 MiB safety limit")

            rel = member.name.lstrip("./")
            if "\\" in rel or rel.startswith("/") or ".." in Path(rel).parts:
                raise ValueError(f"Unsafe path in bundle archive: {member.name!r}")
            if rel == "stormlamp-bundle.json":
                continue

            is_custom_doc = False
            if rel in {"maps/landmarks.json", "binder/custom_cards.toml"}:
                dest = (root / rel).resolve()
            elif rel.startswith("pdfs/local_custom_pdfs/"):
                fname = rel[len("pdfs/local_custom_pdfs/") :]
                if (
                    "/" in fname
                    or not re.fullmatch(r"[A-Za-z0-9._-]{1,180}", fname)
                    or Path(fname).suffix.lower() not in {".pdf", ".md", ".txt"}
                ):
                    raise ValueError(f"Disallowed custom document path in bundle: {rel!r}")
                dest = (root / "pdfs" / "local_custom_pdfs" / fname).resolve()
                is_custom_doc = True
            else:
                raise ValueError(f"Unexpected path in household bundle: {rel!r}")

            if not dest.is_relative_to(root):
                raise ValueError(f"Path traversal blocked for {rel!r}")
            if dest.exists() and not overwrite:
                raise ValueError(
                    f"{rel!r} already exists in CORPUS_ROOT (pass --overwrite to replace)"
                )

            fobj = tf.extractfile(member)
            if fobj is None:
                raise ValueError(f"Could not read tar member {rel!r}")
            payload = fobj.read(_MAX_BUNDLE_MEMBER_BYTES + 1)
            if len(payload) > _MAX_BUNDLE_MEMBER_BYTES:
                raise ValueError(f"Bundle member {rel!r} exceeds 150 MiB safety limit")

            if rel == "maps/landmarks.json":
                parsed_json = json.loads(payload.decode("utf-8"))
                if not isinstance(parsed_json, dict):
                    raise ValueError("maps/landmarks.json in bundle must be a JSON object")
            elif rel == "binder/custom_cards.toml":
                tomllib.loads(payload.decode("utf-8"))

            dest.parent.mkdir(parents=True, exist_ok=True)
            part = dest.with_name(f".{dest.name}.part.{os.getpid()}")
            try:
                part.write_bytes(payload)
                if dest.suffix.lower() == ".pdf":
                    verify_magic_header(part, dest.name)
                part.chmod(0o644)
                part.replace(dest)
            finally:
                part.unlink(missing_ok=True)

            restored.append(rel)
            if is_custom_doc:
                touched_custom_pdfs = True

    return restored, touched_custom_pdfs


def _resolve_settings(args: argparse.Namespace) -> OffgridSettings:
    overrides: dict[str, str] = {}
    if args.corpus_root is not None:
        overrides["CORPUS_ROOT"] = str(args.corpus_root)
    if getattr(args, "llm_mode", None) is not None:
        overrides["LLM_MODE"] = str(args.llm_mode)
    if args.base_url is not None:
        overrides["LLM_BASE_URL"] = args.base_url
        overrides["OPENAI_BASE_URL"] = args.base_url
    if args.model is not None:
        overrides["OPENAI_MODEL"] = args.model
    if args.public_base_url is not None:
        overrides["PUBLIC_BASE_URL"] = args.public_base_url
    return load_settings(dotenv_path=args.dotenv, overrides=overrides)


class _CliError(Exception):
    """Stop the command: print the message on stderr and exit with status 1."""


def _search_model_message(cfg: OffgridSettings, exc: SearchModelUnavailableError) -> str:
    try:
        manifest: CorpusManifest | None = load_manifest(cfg.manifest_path)
    except (OSError, ValueError):
        manifest = None
    return f"{exc} {search_model_fix_hint(manifest, exc.setting, exc.model_name)}"


def _search_embedder(cfg: OffgridSettings) -> Embedder:
    try:
        return build_default_embedder(
            cfg.models_embed_root, cfg.embed_model_name, precision=cfg.search_model_precision
        )
    except SearchModelUnavailableError as exc:
        raise _CliError(_search_model_message(cfg, exc)) from exc


def _search_reranker(cfg: OffgridSettings) -> Reranker | None:
    try:
        return build_default_reranker(
            cfg.models_embed_root, cfg.rerank_model_name, precision=cfg.search_model_precision
        )
    except SearchModelUnavailableError as exc:
        raise _CliError(_search_model_message(cfg, exc)) from exc


def _warn_index_coverage(searcher: HybridCorpusSearcher) -> None:
    problem = searcher.embedding_coverage().problem()
    if problem:
        sys.stderr.write(f"Warning: {problem}\n")


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    except _CliError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1


def _main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "hotspot":
        dotenv_p = args.dotenv if args.dotenv is not None else (repo_root() / ".env")
        return run_hotspot_args(args, dotenv_path=dotenv_p)

    try:
        cfg = _resolve_settings(args)
    except ValueError as exc:
        sys.stderr.write(f"Configuration error: {exc}\n")
        return 2

    if args.command == "packs":
        manifest = load_manifest(cfg.manifest_path)
        selected = manifest.select_packs(include_optional=bool(args.all))
        total_mb = sum(p.estimated_size_mb for p in selected)
        _emit_json(
            {
                "profile": manifest.profile_name,
                "pack_count": len(selected),
                "estimated_total_mb": total_mb,
                "packs": [asdict(p) for p in selected],
            }
        )
        return 0

    if args.command == "fetch":
        if args.preset and args.pack:
            sys.stderr.write("Cannot combine --preset and --pack in the same fetch command\n")
            return 2
        manifest = load_manifest(cfg.manifest_path)
        pack_ids = args.pack
        inc_opt = bool(args.include_optional)
        if args.preset:
            pack_ids, preset_opt = resolve_fetch_preset_pack_ids(manifest, args.preset)
            inc_opt = inc_opt or preset_opt
        elif args.update and not pack_ids and not inc_opt:
            installed_packs = [
                p.id
                for p in manifest.packs
                if p.kind != "custom_dir"
                and any(resolve_artifact_path(cfg.corpus_root, p, a).is_file() for a in p.artifacts)
            ]
            if installed_packs:
                pack_ids = installed_packs
        try:
            statuses = fetch_packs(
                manifest,
                cfg.corpus_root,
                repo_base=repo_root(),
                pack_ids=pack_ids,
                include_optional=inc_opt,
                trust_first_use=bool(args.trust_first_use),
                allow_file_urls=bool(args.allow_file_urls),
                update=bool(args.update),
            )
            if any(s.path.suffix.lower() == ".zim" and s.status == "fetched" for s in statuses):
                with contextlib.suppress(OSError):
                    write_kiwix_library_xml(cfg.corpus_root / "zims")
            model_statuses = (
                []
                if args.skip_search_models
                else search_model_statuses(
                    manifest,
                    embed_model_name=cfg.embed_model_name,
                    rerank_model_name=cfg.rerank_model_name,
                    models_embed_root=cfg.models_embed_root,
                    verify_only=False,
                )
            )
        except (VerificationError, httpx.HTTPError, OSError) as exc:
            sys.stderr.write(f"Fetch failed: {exc}\n")
            return 1
        _emit_json(
            {
                "preset": args.preset,
                "update": bool(args.update),
                "results": [asdict(s) for s in statuses],
                "search_models": [asdict(s) for s in model_statuses],
            }
        )
        return 0

    if args.command == "verify":
        manifest = load_manifest(cfg.manifest_path)
        statuses = verify_corpus(
            manifest,
            cfg.corpus_root,
            pack_ids=args.pack,
            include_optional=bool(args.include_optional),
        )
        model_statuses = search_model_statuses(
            manifest,
            embed_model_name=cfg.embed_model_name,
            rerank_model_name=cfg.rerank_model_name,
            models_embed_root=cfg.models_embed_root,
            verify_only=True,
        )
        every_status = [s.status for s in statuses] + [s.status for s in model_statuses]
        mismatches = [st for st in every_status if st == "mismatch"]
        unpinned = [s for s in statuses if s.status == "unpinned"]
        missing = [st for st in every_status if st == "missing"]
        ok = (not mismatches) and (not unpinned) and (not (args.require_present and missing))
        _emit_json(
            {
                "verified_ok": ok,
                "mismatch_count": len(mismatches),
                "unpinned_count": len(unpinned),
                "missing_count": len(missing),
                "results": [asdict(s) for s in statuses],
                "search_models": [asdict(s) for s in model_statuses],
            }
        )
        return 0 if ok else 1

    if args.command == "ingest":
        manifest = load_manifest(cfg.manifest_path)
        embedder = _search_embedder(cfg)
        dpi = int(args.dpi) if args.dpi is not None else cfg.pdf_render_dpi
        try:
            items = ingest_corpus(
                manifest,
                cfg.corpus_root,
                embedder=embedder,
                pack_ids=args.pack,
                include_optional=True,
                parser_backend=args.parser,
                dpi=dpi,
                force=bool(args.force),
            )
        except Exception as exc:
            sys.stderr.write(f"Ingestion failed: {exc}\n")
            return 1
        _emit_json(
            {
                "embedder": embedder.model_name,
                "corpus_root": cfg.corpus_root,
                "results": [asdict(i) for i in items],
            }
        )
        failed = [i for i in items if i.status.startswith("error")]
        if failed:
            done = sum(1 for i in items if i.status in {"indexed", "unchanged"})
            sys.stderr.write(
                f"[stormlamp ingest] {len(failed)} not indexed, {done} ready: "
                f"{', '.join(i.doc_id for i in failed)}. "
                "Fix or remove those files and run ingest again; finished manuals are skipped.\n"
            )
            return 1
        return 0

    if args.command == "search":
        embedder = _search_embedder(cfg)
        reranker = _search_reranker(cfg)
        searcher = HybridCorpusSearcher(
            cfg.index_db_path,
            public_base_url=cfg.public_base_url,
            embedder=embedder,
            reranker=reranker,
        )
        _warn_index_coverage(searcher)
        zim_mgr = ZimCorpusManager(cfg.zims_dir, public_base_url=cfg.public_base_url)
        hits = searcher.search(args.query, top_k=args.top_k, category=args.category)
        zim_hits = zim_mgr.search_all(args.query, limit=4)
        _emit_json(
            {
                "query": args.query,
                "tier1_hits": [asdict(h) for h in hits],
                "tier2_zim_hits": [asdict(z) for z in zim_hits],
            }
        )
        return 0

    if args.command == "ask":
        embedder = _search_embedder(cfg)
        reranker = _search_reranker(cfg)
        searcher = HybridCorpusSearcher(
            cfg.index_db_path,
            public_base_url=cfg.public_base_url,
            embedder=embedder,
            reranker=reranker,
        )
        _warn_index_coverage(searcher)
        zim_mgr = ZimCorpusManager(cfg.zims_dir, public_base_url=cfg.public_base_url)
        _, cards = load_binder_modules_and_cards(
            cfg.binder_dir, custom_binder_dir=cfg.corpus_root / "binder"
        )
        if cfg.llm_mode == "none":
            if args.image is not None:
                sys.stderr.write(
                    "Image analysis requires an active VLM (LLM_MODE=local, cloud, or hybrid); "
                    "LLM_MODE=none runs pure offline text search.\n"
                )
                return 1
            ans = _build_cli_offline_grounded_answer(
                args.question,
                searcher=searcher,
                cards=cards,
                zim_mgr=zim_mgr,
                banner="Offline Library Search (`LLM_MODE=none` — zero LLM calls).",
            )
            _emit_json(asdict(ans))
            return 0
        try:
            with ClinicalLLMClient(cfg) as client:
                ans = client.answer_grounded_query(
                    args.question,
                    searcher=searcher,
                    cards=cards,
                    zim_manager=zim_mgr,
                    image_path=args.image,
                    enable_tool_loop=bool(args.tool_loop),
                    allow_unsafe_model=bool(args.allow_unsafe_model),
                )
        except Exception as exc:
            if is_failover_eligible_llm_error(exc):
                if cfg.llm_mode == "hybrid" and cfg.fallback_openai_base_url:
                    try:
                        with ClinicalLLMClient(
                            cfg,
                            base_url_override=cfg.fallback_openai_base_url,
                            api_key_override=cfg.fallback_openai_api_key,
                            model_override=cfg.fallback_openai_model,
                            connect_timeout_override=5.0,
                            probe_timeout_override=4.0,
                        ) as fb_client:
                            ans = fb_client.answer_grounded_query(
                                args.question,
                                searcher=searcher,
                                cards=cards,
                                zim_manager=zim_mgr,
                                image_path=args.image,
                                enable_tool_loop=bool(args.tool_loop),
                                allow_unsafe_model=bool(args.allow_unsafe_model),
                            )
                            _emit_json(asdict(ans))
                            return 0
                    except Exception as fb_exc:
                        exc = fb_exc
                if cfg.offline_search_fallback and args.image is None:
                    ans = _build_cli_offline_grounded_answer(
                        args.question,
                        searcher=searcher,
                        cards=cards,
                        zim_mgr=zim_mgr,
                        banner="AI server unreachable — offline library search fallback.",
                    )
                    _emit_json(asdict(ans))
                    return 0
            sys.stderr.write(f"Clinical LLM query failed: {exc}\n")
            return 1
        _emit_json(asdict(ans))
        return 0

    if args.command == "eval":
        if not 0 <= args.min_pass_rate <= 1:
            parser.error("--min-pass-rate must be between 0 and 1")
        cases = load_eval_cases(cfg.eval_cases_path)
        if args.category:
            cases = [c for c in cases if c.category == args.category]
        if args.limit is not None:
            cases = cases[: max(1, args.limit)]

        embedder = _search_embedder(cfg)
        reranker = _search_reranker(cfg)
        searcher = HybridCorpusSearcher(
            cfg.index_db_path,
            public_base_url=cfg.public_base_url,
            embedder=embedder,
            reranker=reranker,
        )
        _warn_index_coverage(searcher)
        _, cards = load_binder_modules_and_cards(
            cfg.binder_dir, custom_binder_dir=cfg.corpus_root / "binder"
        )

        if args.mode == "retrieval":
            summary = run_retrieval_eval(
                cases, searcher=searcher, cards=cards, min_pass_rate=args.min_pass_rate
            )
            _emit_json(asdict(summary))
            return 0 if summary.gate_passed else 2

        zim_mgr = ZimCorpusManager(cfg.zims_dir, public_base_url=cfg.public_base_url)
        try:
            with ClinicalLLMClient(cfg) as client:
                summary = run_e2e_eval(
                    cases,
                    settings=cfg,
                    client=client,
                    searcher=searcher,
                    cards=cards,
                    zim_manager=zim_mgr,
                    allow_unsafe_model=bool(args.allow_unsafe_model),
                    min_pass_rate=float(args.min_pass_rate),
                )
        except Exception as exc:
            sys.stderr.write(f"End-to-end eval failed: {exc}\n")
            return 2

        _emit_json(asdict(summary))
        return 0 if summary.gate_passed else 2

    if args.command == "doctor":
        search_problems: list[str] = []
        embedder_loaded = True
        try:
            embedder = build_default_embedder(
                cfg.models_embed_root, cfg.embed_model_name, precision=cfg.search_model_precision
            )
        except SearchModelUnavailableError as exc:
            search_problems.append(_search_model_message(cfg, exc))
            embedder = HashedClinicalEmbedder()
            embedder_loaded = False
        reranker_loaded = False
        try:
            reranker_loaded = (
                build_default_reranker(
                    cfg.models_embed_root,
                    cfg.rerank_model_name,
                    precision=cfg.search_model_precision,
                )
                is not None
            )
        except SearchModelUnavailableError as exc:
            search_problems.append(_search_model_message(cfg, exc))
        searcher = HybridCorpusSearcher(
            cfg.index_db_path,
            public_base_url=cfg.public_base_url,
            embedder=embedder,
        )
        coverage = searcher.embedding_coverage()
        stats = searcher.stats()
        index_ready = searcher.is_ready(stats)
        if not index_ready and not args.allow_empty:
            search_problems.append(
                "No searchable manuals. Fetch or add manuals and run ./stormlamp ingest. "
                "For a cards-only library, run ./stormlamp doctor --allow-empty."
            )
        if embedder_loaded and coverage.problem():
            search_problems.append(coverage.problem())
        _, cards = load_binder_modules_and_cards(
            cfg.binder_dir, custom_binder_dir=cfg.corpus_root / "binder"
        )
        tools_found = {
            name: shutil.which(name) is not None
            for name in ("pdfinfo", "pdftohtml", "pdftoppm", "pdfimages", "docker")
        }
        llm_info: dict[str, Any] | None = None
        doctor_ok = bool(
            tools_found["pdfinfo"]
            and tools_found["pdftohtml"]
            and tools_found["pdftoppm"]
            and len(cards) > 0
            and not search_problems
        )
        if args.check_llm and cfg.llm_mode != "none":
            try:
                with ClinicalLLMClient(cfg) as client:
                    rep = client.inspect_served_models()
                llm_info = asdict(rep)
                if not rep.available_models:
                    doctor_ok = False
            except Exception as exc:
                llm_info = {"error": str(exc), "passed": False}
                doctor_ok = False

        _emit_json(
            {
                "ok": doctor_ok,
                "settings": {
                    "corpus_root": cfg.corpus_root,
                    "llm_mode": cfg.llm_mode,
                    "openai_base_url": cfg.openai_base_url,
                    "fallback_openai_base_url": cfg.fallback_openai_base_url,
                    "offline_search_fallback": cfg.offline_search_fallback,
                    "public_base_url": cfg.public_base_url,
                    "clinical_temperature": cfg.clinical_temperature,
                    "clinical_reasoning_effort": cfg.clinical_reasoning_effort,
                    "offline_mode": cfg.offline_mode,
                },
                "host_binaries": tools_found,
                "tier0_cards": len(cards),
                "embedder": embedder.model_name,
                "search": {
                    "embed_model_name": cfg.embed_model_name,
                    "embedder_loaded": embedder_loaded,
                    "rerank_model_name": cfg.rerank_model_name,
                    "reranker_loaded": reranker_loaded,
                    "precision": resolve_search_model_precision(cfg.search_model_precision),
                    "index_vectors": coverage.status,
                    "indexed_sections": coverage.chunks,
                    "sections_with_vectors": coverage.matching,
                    "problems": search_problems,
                },
                "index_ready": index_ready,
                "corpus_stats": stats,
                "llm_safety": llm_info,
            }
        )
        return 0 if doctor_ok else 1

    if args.command == "add-doc":
        if args.filename and len(args.sources) != 1:
            sys.stderr.write("--filename can only be used when adding a single source\n")
            return 2

        custom_dir = (cfg.corpus_root / "pdfs" / "local_custom_pdfs").resolve()
        custom_dir.mkdir(parents=True, exist_ok=True)
        added_files: list[str] = []

        try:
            with httpx.Client(
                follow_redirects=True,
                timeout=httpx.Timeout(120.0, connect=20.0),
                headers={"User-Agent": DEFAULT_FETCH_USER_AGENT},
            ) as client:
                for src in args.sources:
                    is_url = src.startswith(("https://", "http://"))
                    raw_name = args.filename or (
                        Path(urllib.parse.unquote(urllib.parse.urlparse(src).path)).name
                        if is_url
                        else Path(src).name
                    )
                    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", raw_name).strip("-._")
                    if not safe_name or Path(safe_name).suffix.lower() not in {".pdf", ".md", ".txt"}:
                        raise ValueError(
                            f"Target filename {raw_name!r} must end in .pdf, .md, or .txt "
                            "(pass --filename <name.pdf> if the URL omits an extension)"
                        )
                    dest = (custom_dir / safe_name).resolve()
                    if not dest.is_relative_to(custom_dir):
                        raise ValueError(f"Invalid filename {safe_name!r}")
                    part = dest.with_name(f".{dest.name}.part.{os.getpid()}")
                    try:
                        if is_url:
                            with client.stream("GET", src) as resp:
                                resp.raise_for_status()
                                with part.open("wb") as fh:
                                    for chunk in resp.iter_bytes(1024 * 1024):
                                        fh.write(chunk)
                        else:
                            src_path = Path(src).expanduser().resolve()
                            if not src_path.is_file():
                                raise FileNotFoundError(f"Local file not found: {src_path}")
                            shutil.copyfile(src_path, part)

                        if dest.suffix.lower() == ".pdf":
                            verify_magic_header(part, dest.name)
                        part.chmod(0o644)
                        part.replace(dest)
                        added_files.append(str(dest))
                    finally:
                        part.unlink(missing_ok=True)

            manifest = load_manifest(cfg.manifest_path)
            embedder = _search_embedder(cfg)
            items = ingest_corpus(
                manifest,
                cfg.corpus_root,
                embedder=embedder,
                pack_ids=["local_custom_pdfs"],
                include_optional=True,
                parser_backend=args.parser,
                dpi=cfg.pdf_render_dpi,
            )
            # Ensure non-root container UID 65534:65534 can read new pages, tables, and SQLite index
            # without stripping write ACLs/bits on local_custom_pdfs or failing on 65534-owned files.
            for sub_name in ("pdfs/local_custom_pdfs", "pages", "tables", "index"):
                target_sub = cfg.corpus_root / sub_name
                if target_sub.exists():
                    for root_p, dirs_p, files_p in os.walk(target_sub):
                        for p_dir in [Path(root_p), *(Path(root_p) / d for d in dirs_p)]:
                            with contextlib.suppress(PermissionError, OSError):
                                cur_m = p_dir.stat().st_mode & 0o7777
                                if (cur_m & 0o555) != 0o555:
                                    p_dir.chmod(cur_m | 0o555)
                        for f_name in files_p:
                            p_file = Path(root_p) / f_name
                            with contextlib.suppress(PermissionError, OSError):
                                cur_fm = p_file.stat().st_mode & 0o7777
                                if (cur_fm & 0o444) != 0o444:
                                    p_file.chmod(cur_fm | 0o444)
        except Exception as exc:
            sys.stderr.write(f"add-doc failed: {exc}\n")
            return 1

        _emit_json(
            {
                "added_files": added_files,
                "embedder": embedder.model_name,
                "indexed": [asdict(i) for i in items],
            }
        )
        return 0

    if args.command == "add-zim":
        if args.filename and len(args.sources) != 1:
            sys.stderr.write("--filename can only be used when adding a single source\n")
            return 2

        zims_custom_dir = (cfg.corpus_root / "zims" / "local_custom_zims").resolve()
        zims_custom_dir.mkdir(parents=True, exist_ok=True)
        added_zims: list[dict[str, Any]] = []
        try:
            for src in args.sources:
                if src.startswith(("https://", "http://")):
                    saved_z = save_custom_zim_from_url(
                        cfg.corpus_root,
                        source_url=src,
                        filename=args.filename or "",
                    )
                    dest = Path(str(saved_z["path"]))
                else:
                    src_path = Path(src).expanduser().resolve()
                    if not src_path.is_file():
                        raise FileNotFoundError(f"Local ZIM file not found: {src_path}")
                    raw_name = args.filename or src_path.name
                    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", raw_name).strip("-._")
                    if not safe_name.lower().endswith(".zim"):
                        raise ValueError(f"Target filename {raw_name!r} must end in .zim")
                    dest = (zims_custom_dir / safe_name).resolve()
                    if not dest.is_relative_to(zims_custom_dir):
                        raise ValueError(f"Invalid filename {safe_name!r}")
                    part = dest.with_name(f".{dest.name}.part.{os.getpid()}")
                    try:
                        shutil.copyfile(src_path, part)
                        verify_magic_header(part, dest.name)
                        part.chmod(0o644)
                        part.replace(dest)
                    finally:
                        part.unlink(missing_ok=True)

                cat_info = catalog_custom_zim_file(cfg.corpus_root, dest)
                added_zims.append(cat_info)
        except Exception as exc:
            sys.stderr.write(f"add-zim failed: {exc}\n")
            return 1

        _emit_json({"added_zims": added_zims})
        return 0

    if args.command == "bundle":
        if args.bundle_action == "export":
            try:
                summary_out = _export_household_bundle(cfg.corpus_root, args.archive)
            except Exception as exc:
                sys.stderr.write(f"bundle export failed: {exc}\n")
                return 1
            _emit_json(summary_out)
            return 0
        if args.bundle_action == "import":
            try:
                restored_files, has_docs = _import_household_bundle(
                    cfg.corpus_root,
                    args.archive,
                    overwrite=bool(args.overwrite),
                )
                indexed_items: list[dict[str, Any]] = []
                if has_docs and cfg.manifest_path.is_file():
                    manifest = load_manifest(cfg.manifest_path)
                    embedder = _search_embedder(cfg)
                    indexed_items = [
                        asdict(it)
                        for it in ingest_corpus(
                            manifest,
                            cfg.corpus_root,
                            embedder=embedder,
                            pack_ids=["local_custom_pdfs"],
                            include_optional=True,
                            dpi=cfg.pdf_render_dpi,
                        )
                    ]
            except Exception as exc:
                sys.stderr.write(f"bundle import failed: {exc}\n")
                return 1
            _emit_json(
                {
                    "restored_files": restored_files,
                    "indexed": indexed_items,
                }
            )
            return 0

    if args.command == "binder":
        custom_bdir = cfg.corpus_root / "binder"
        if args.binder_action == "lint":
            _, cards = load_binder_modules_and_cards(cfg.binder_dir, custom_binder_dir=custom_bdir)
            issues = lint_binder_cards(cards)
            _emit_json({"card_count": len(cards), "issues": issues, "ok": len(issues) == 0})
            return 0 if not issues else 1
        if args.binder_action == "build":
            out_path = write_static_binder_html(
                cfg.binder_dir,
                output_path=args.output,
                custom_binder_dir=custom_bdir,
            )
            _, cards = load_binder_modules_and_cards(cfg.binder_dir, custom_binder_dir=custom_bdir)
            _emit_json(
                {
                    "output": str(out_path),
                    "size_bytes": out_path.stat().st_size,
                    "card_count": len(cards),
                }
            )
            return 0

    if args.command == "serve":
        app = create_app(cfg, allow_unsafe_model=bool(args.allow_unsafe_model))
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
