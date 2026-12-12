"""Manual and pack management, uploads, and live encyclopedia updates."""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import errno
import hmac
import html
import logging
import os
import re
import sqlite3
import threading
import time
import urllib.parse
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
)
from pydantic import BaseModel, ConfigDict, Field

from stormlamp.config import OffgridSettings
from stormlamp.fetcher import (
    VerificationError,
    fetch_packs,
    resolve_artifact_path,
)
from stormlamp.http_helpers import check_admin_auth, html_response_with_csp
from stormlamp.ingest import (
    CUSTOM_ZIMS_PACK_ID,
    catalog_custom_zim_file,
    custom_doc_id_for_path,
    delete_custom_document,
    delete_custom_zim_file,
    ingest_corpus,
    ingest_custom_file,
    rename_custom_document,
)
from stormlamp.manifest import (
    GoldenMinuteCard,
    load_binder_modules_and_cards,
    load_manifest,
)
from stormlamp.search import (
    Embedder,
    HybridCorpusSearcher,
)
from stormlamp.ui_theme import BASE_THEME_CSS, render_site_header
from stormlamp.web_agent import (
    MAX_CUSTOM_DOWNLOAD_BYTES,
    UPLOAD_TOO_LARGE_MESSAGE,
    SSRFBlockedError,
    infer_custom_manual_filename,
    resolve_public_http_target,
    save_custom_zim_from_url,
    save_document_to_custom_library,
    save_uploaded_bytes_to_custom_library,
)
from stormlamp.zim_search import (
    ZimCorpusManager,
    write_kiwix_library_xml,
)


class CustomManualUrlImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(..., min_length=8, max_length=2048)
    title: str = Field(default="", max_length=160)


class CustomManualRenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=1, max_length=160)


class AdminPackActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    update: bool = False


class AdminCustomZimUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(..., min_length=8, max_length=2048)
    filename: str = Field(default="", max_length=180)
    title: str = Field(default="", max_length=160)


_CATEGORY_LABELS: dict[str, str] = {
    "obstetrics": "Obstetrics & Midwifery",
    "pharmacology_peds": "Medical & Pediatrics",
    "trauma_pcc": "Trauma & Field Care",
    "water_food_safety": "Water & Food Safety",
    "comms_power": "Comms & Operations",
    "local_custom": "Household & Equipment",
}


def _format_category_label(raw: str) -> str:
    return _CATEGORY_LABELS.get(raw, raw.replace("_", " ").title())


def _is_path_writable(target_path: Path) -> bool:
    cur = target_path
    while not cur.exists():
        if cur == cur.parent:
            return False
        cur = cur.parent
    if not os.access(cur, os.W_OK):
        return False
    if hasattr(os, "statvfs") and hasattr(os, "ST_RDONLY"):
        try:
            if os.statvfs(cur).f_flag & os.ST_RDONLY:
                return False
        except OSError:
            return False
    return True


def register_content_routes(
    app: FastAPI,
    *,
    cfg: OffgridSettings,
    searcher: HybridCorpusSearcher,
    emb: Embedder,
    zim_mgr: ZimCorpusManager,
    cards: list[GoldenMinuteCard],
    pack_http_client: httpx.Client | None,
    index_executor: concurrent.futures.ThreadPoolExecutor,
    pack_executor: concurrent.futures.ThreadPoolExecutor,
) -> Callable[[], dict[str, Any]]:
    """Install content routes and return the live content summary for Settings & Admin."""
    index_jobs_lock = threading.Lock()
    index_jobs: dict[str, dict[str, Any]] = {}
    pack_jobs_lock = threading.Lock()
    pack_jobs: dict[str, dict[str, Any]] = {}

    def _is_custom_upload_writable() -> bool:
        return _is_path_writable(cfg.pdfs_dir / "local_custom_pdfs")

    def _is_index_writable() -> bool:
        return (
            _is_path_writable(cfg.index_db_path.parent)
            and _is_path_writable(cfg.pages_dir)
            and _is_path_writable(cfg.tables_dir)
        )

    def _compute_corpus_bytes() -> int:
        if not cfg.corpus_root.exists():
            return 0
        total = 0
        try:
            for item in cfg.corpus_root.rglob("*"):
                try:
                    if item.is_file():
                        total += item.stat().st_size
                except OSError:
                    continue
        except OSError:
            pass
        return total

    def _is_corpus_pack_writable() -> bool:
        return _is_path_writable(cfg.corpus_root) and _is_index_writable()

    def _resolve_repo_base() -> Path:
        if (cfg.manifest_path.parent / "binder").is_dir():
            return cfg.manifest_path.parent
        return cfg.binder_dir.parent

    def _update_pack_job(job_id: str, **updates: Any) -> None:
        with pack_jobs_lock:
            job = pack_jobs.get(job_id)
            if job is not None:
                job.update(updates)
                job["updated_at"] = time.time()

    def _prune_old_pack_jobs() -> None:
        with pack_jobs_lock:
            if len(pack_jobs) <= 100:
                return
            ordered = sorted(
                pack_jobs.items(),
                key=lambda kv: float(kv[1].get("created_at", 0.0)),
            )
            for jid, job in ordered:
                if len(pack_jobs) <= 60:
                    break
                if job.get("status") in {"ready", "error"}:
                    pack_jobs.pop(jid, None)

    def _list_pack_jobs_payload() -> list[dict[str, Any]]:
        with pack_jobs_lock:
            return sorted(
                (dict(v) for v in pack_jobs.values()),
                key=lambda item: float(item.get("created_at", 0.0)),
                reverse=True,
            )[:15]

    def _list_content_packs_payload() -> list[dict[str, Any]]:
        if not cfg.manifest_path.is_file():
            return []
        try:
            manifest = load_manifest(cfg.manifest_path)
        except (OSError, ValueError):
            return []
        out: list[dict[str, Any]] = []
        for pack in manifest.packs:
            if pack.kind == "custom_dir":
                continue
            artifact_total = len(pack.artifacts)
            artifact_present = 0
            installed_bytes = 0
            for art in pack.artifacts:
                dest = resolve_artifact_path(cfg.corpus_root, pack, art)
                if dest.is_file():
                    artifact_present += 1
                    with contextlib.suppress(OSError):
                        installed_bytes += dest.stat().st_size
            if artifact_total > 0 and artifact_present == artifact_total:
                state = "installed"
            elif artifact_present > 0:
                state = "partial"
            else:
                state = "available"
            if pack.kind in {"pdf", "zim"}:
                cli_install_cmd = (
                    f"./stormlamp fetch --pack {pack.id} --trust-first-use "
                    f"&& ./stormlamp ingest --pack {pack.id}"
                )
                cli_update_cmd = (
                    f"./stormlamp fetch --pack {pack.id} --update && ./stormlamp ingest --pack {pack.id}"
                )
            else:
                cli_install_cmd = f"./stormlamp fetch --pack {pack.id} --trust-first-use"
                cli_update_cmd = f"./stormlamp fetch --pack {pack.id} --update"
            out.append(
                {
                    "id": pack.id,
                    "title": pack.title,
                    "kind": pack.kind,
                    "tier": pack.tier,
                    "category": pack.category,
                    "default_enabled": pack.default_enabled,
                    "estimated_size_mb": pack.estimated_size_mb,
                    "publisher": pack.publisher,
                    "license": pack.license,
                    "description": pack.description,
                    "artifact_total": artifact_total,
                    "artifact_present": artifact_present,
                    "installed_bytes": installed_bytes,
                    "state": state,
                    "cli_install_cmd": cli_install_cmd,
                    "cli_update_cmd": cli_update_cmd,
                }
            )
        return out

    def _list_custom_zims_payload() -> list[dict[str, Any]]:
        custom_zims_dir = cfg.zims_dir / CUSTOM_ZIMS_PACK_ID
        if not custom_zims_dir.is_dir():
            return []
        titles_by_id: dict[str, str] = {}
        if cfg.index_db_path.is_file():
            with contextlib.suppress(sqlite3.Error, OSError):
                conn = sqlite3.connect(
                    f"file:{cfg.index_db_path}?mode=ro",
                    uri=True,
                    timeout=2.0,
                )
                try:
                    rows = conn.execute(
                        "SELECT zim_id, title FROM zim_archives WHERE pack_id = ?",
                        (CUSTOM_ZIMS_PACK_ID,),
                    ).fetchall()
                    for zid_val, title_val in rows:
                        if zid_val and title_val:
                            titles_by_id[str(zid_val)] = str(title_val)
                finally:
                    conn.close()
        out: list[dict[str, Any]] = []
        with contextlib.suppress(OSError):
            for zp in sorted(custom_zims_dir.glob("*.zim")):
                if not zp.is_file():
                    continue
                zid = zp.stem
                zid_q = urllib.parse.quote(zid, safe="")
                raw_browse = f"/kiwix/content/{zid_q}/"
                with contextlib.suppress(OSError):
                    sz = zp.stat().st_size
                    out.append(
                        {
                            "zim_id": zid,
                            "filename": zp.name,
                            "title": titles_by_id.get(zid) or zid,
                            "size_bytes": sz,
                            "browse_url": "/kiwix/?" + urllib.parse.urlencode({"open": raw_browse}),
                        }
                    )
        return out

    def _run_background_pack_job(job_id: str, pack_id: str, do_update: bool) -> None:
        try:
            manifest = load_manifest(cfg.manifest_path)
            pack = manifest.get_pack(pack_id)
            total_arts = max(1, len(pack.artifacts))
            seen_docs: list[str] = []
            max_dl_pct = 72 if pack.kind in {"pdf", "zim"} else 94

            def _on_fetch_progress(doc_id: str, got: int, total: int) -> None:
                if doc_id not in seen_docs:
                    seen_docs.append(doc_id)
                idx = len(seen_docs)
                mb_got = got / (1024 * 1024)
                if total > 0:
                    mb_tot = total / (1024 * 1024)
                    frac = min(1.0, got / total)
                    pct = int(6 + ((idx - 1 + frac) / total_arts) * (max_dl_pct - 6))
                    stage = f"Downloading {doc_id} ({mb_got:.1f} / {mb_tot:.1f} MB)..."
                else:
                    pct = int(6 + ((idx - 0.5) / total_arts) * (max_dl_pct - 6))
                    stage = f"Downloading {doc_id} ({mb_got:.1f} MB)..."
                _update_pack_job(
                    job_id,
                    status="downloading",
                    stage=stage,
                    progress_pct=max(6, min(max_dl_pct, pct)),
                    bytes_downloaded=got,
                    bytes_total=total,
                )

            _update_pack_job(
                job_id,
                status="downloading",
                stage=(
                    f"Checking upstream releases for {pack.title}..."
                    if do_update
                    else f"Fetching {pack.title}..."
                ),
                progress_pct=6,
            )
            statuses = fetch_packs(
                manifest,
                cfg.corpus_root,
                repo_base=_resolve_repo_base(),
                pack_ids=[pack_id],
                include_optional=True,
                trust_first_use=True,
                update=do_update,
                http_client=pack_http_client,
                progress_cb=_on_fetch_progress,
            )
            fetched_cnt = sum(1 for s in statuses if s.status == "fetched")
            if pack.kind in {"pdf", "zim"}:
                _update_pack_job(
                    job_id,
                    status="indexing",
                    stage=f"Indexing {pack.title}...",
                    progress_pct=78,
                )
                ing_res = ingest_corpus(
                    manifest,
                    cfg.corpus_root,
                    embedder=emb,
                    pack_ids=[pack_id],
                    include_optional=True,
                    parser_backend="poppler-xml",
                    dpi=cfg.pdf_render_dpi,
                )
                indexed_cnt = sum(1 for r in ing_res if r.status == "indexed")
                failed_items = [r for r in ing_res if r.status.startswith("error")]
                if failed_items:
                    raise RuntimeError("; ".join(f"{r.doc_id}: {r.status}" for r in failed_items))
                if pack.kind == "zim":
                    zim_mgr.list_archives()
                if fetched_cnt > 0:
                    verb = "Updated" if do_update else "Installed"
                    done_msg = f"{verb} {fetched_cnt} item(s) and indexed {indexed_cnt}."
                elif do_update:
                    done_msg = "Already up to date."
                else:
                    done_msg = f"Verified and indexed ({len(statuses)} item(s))."
            else:
                if pack.kind == "binder":
                    _, refreshed_cards = load_binder_modules_and_cards(
                        cfg.binder_dir,
                        custom_binder_dir=cfg.corpus_root / "binder",
                    )
                    cards[:] = refreshed_cards
                if fetched_cnt > 0:
                    verb = "Updated" if do_update else "Installed"
                    done_msg = f"{verb} {fetched_cnt} item(s)."
                elif do_update:
                    done_msg = "Already up to date."
                else:
                    done_msg = f"Installed and verified ({len(statuses)} item(s))."

            _update_pack_job(
                job_id,
                status="ready",
                stage=done_msg,
                progress_pct=100,
                error="",
            )
        except Exception as exc:
            logging.getLogger(__name__).exception("Pack operation failed for %s", pack_id)
            _update_pack_job(
                job_id,
                status="error",
                stage="Pack operation failed",
                progress_pct=100,
                error=str(exc),
            )
        finally:
            _prune_old_pack_jobs()

    def _run_background_custom_zim_job(
        job_id: str,
        raw_url: str,
        clean_filename: str,
        clean_title: str,
    ) -> None:
        try:

            def _on_zim_dl(got: int, total: int) -> None:
                mb_got = got / (1024 * 1024)
                if total > 0:
                    mb_tot = total / (1024 * 1024)
                    pct = int(6 + min(1.0, got / total) * 82)
                    stage = f"Downloading ZIM ({mb_got:.1f} / {mb_tot:.1f} MB)..."
                else:
                    pct = 45
                    stage = f"Downloading ZIM ({mb_got:.1f} MB)..."
                _update_pack_job(
                    job_id,
                    status="downloading",
                    stage=stage,
                    progress_pct=max(6, min(88, pct)),
                    bytes_downloaded=got,
                    bytes_total=total,
                )

            _update_pack_job(
                job_id,
                status="downloading",
                stage="Connecting to ZIM archive host...",
                progress_pct=6,
            )
            saved = save_custom_zim_from_url(
                cfg.corpus_root,
                source_url=raw_url,
                filename=clean_filename,
                http_client=pack_http_client,
                progress_cb=_on_zim_dl,
            )
            _update_pack_job(
                job_id,
                status="indexing",
                stage=f"Cataloging {saved['filename']} and refreshing Kiwix...",
                progress_pct=92,
            )
            cat = catalog_custom_zim_file(
                cfg.corpus_root,
                Path(str(saved["path"])),
                title=clean_title,
            )
            zim_mgr.list_archives()
            _update_pack_job(
                job_id,
                status="ready",
                target_id=str(cat["zim_id"]),
                title=str(cat["title"]),
                stage=f"Added {saved['filename']} — live in Encyclopedia and search.",
                progress_pct=100,
                error="",
            )
        except Exception as exc:
            logging.getLogger(__name__).exception("Custom ZIM download failed for %s", raw_url)
            _update_pack_job(
                job_id,
                status="error",
                stage="ZIM download failed",
                progress_pct=100,
                error=str(exc),
            )
        finally:
            _prune_old_pack_jobs()

    @app.get("/emergency/admin/api/jobs/{job_id}", include_in_schema=False)
    def emergency_admin_job_status(job_id: str, request: Request) -> JSONResponse:
        auth_err = check_admin_auth(request, cfg, mutating=False)
        if auth_err is not None:
            return auth_err
        if not re.fullmatch(r"[a-f0-9]{6,32}", job_id):
            return JSONResponse(status_code=400, content={"detail": "Invalid job ID"})
        with pack_jobs_lock:
            found = dict(pack_jobs[job_id]) if job_id in pack_jobs else None
        if found is None:
            return JSONResponse(status_code=404, content={"detail": f"Pack job {job_id!r} not found"})
        return JSONResponse(status_code=200, content=found)

    @app.post("/emergency/admin/api/packs/{pack_id}/install", include_in_schema=False)
    def emergency_admin_install_pack(
        pack_id: str,
        req: AdminPackActionRequest,
        request: Request,
    ) -> JSONResponse:
        auth_err = check_admin_auth(request, cfg, mutating=True)
        if auth_err is not None:
            return auth_err
        if not _is_corpus_pack_writable():
            return JSONResponse(
                status_code=403,
                content={
                    "detail": (
                        "Content pack changes are disabled while /corpus is mounted read-only. "
                        f"Run './stormlamp fetch --pack {pack_id} --trust-first-use' on the host."
                    )
                },
            )
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,120}", pack_id):
            return JSONResponse(status_code=400, content={"detail": "Invalid pack ID"})
        try:
            manifest = load_manifest(cfg.manifest_path)
            pack = manifest.get_pack(pack_id)
        except KeyError:
            return JSONResponse(status_code=404, content={"detail": f"Unknown pack {pack_id!r}"})
        except (OSError, ValueError) as exc:
            return JSONResponse(status_code=500, content={"detail": f"Manifest error: {exc}"})
        if pack.kind == "custom_dir":
            return JSONResponse(
                status_code=400,
                content={"detail": "Use Add Manuals (/emergency/upload) for custom household files"},
            )

        with pack_jobs_lock:
            for existing in pack_jobs.values():
                if existing.get("target_id") == pack.id and existing.get("status") in {
                    "queued",
                    "downloading",
                    "indexing",
                }:
                    return JSONResponse(status_code=202, content=dict(existing))
            job_id = uuid.uuid4().hex[:12]
            now_ts = time.time()
            job_record: dict[str, Any] = {
                "job_id": job_id,
                "kind": "pack",
                "target_id": pack.id,
                "title": pack.title,
                "action": "update" if req.update else "install",
                "status": "queued",
                "stage": (
                    f"Queued update check for {pack.title}..."
                    if req.update
                    else f"Queued download for {pack.title}..."
                ),
                "progress_pct": 5,
                "bytes_downloaded": 0,
                "bytes_total": 0,
                "error": "",
                "created_at": now_ts,
                "updated_at": now_ts,
            }
            pack_jobs[job_id] = job_record

        pack_executor.submit(_run_background_pack_job, job_id, pack.id, req.update)
        return JSONResponse(status_code=202, content=dict(job_record))

    @app.post("/emergency/admin/api/zims/url", include_in_schema=False)
    def emergency_admin_add_custom_zim_url(
        req: AdminCustomZimUrlRequest,
        request: Request,
    ) -> JSONResponse:
        auth_err = check_admin_auth(request, cfg, mutating=True)
        if auth_err is not None:
            return auth_err
        if not _is_corpus_pack_writable():
            return JSONResponse(
                status_code=403,
                content={
                    "detail": (
                        "Adding ZIM archives from the browser is disabled in read-only mode. "
                        "Run './stormlamp add-zim <url>' on the host."
                    )
                },
            )
        raw_url = req.url.strip()
        clean_fname = req.filename.strip()
        clean_title = " ".join(req.title.strip().split())[:160]
        if clean_fname and ("/" in clean_fname or "\\" in clean_fname or ".." in clean_fname):
            return JSONResponse(status_code=400, content={"detail": "Invalid ZIM filename"})
        try:
            resolve_public_http_target(raw_url)
        except (SSRFBlockedError, ValueError) as exc:
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        except OSError as exc:
            return JSONResponse(
                status_code=503,
                content={"detail": f"Cannot reach ZIM host while offline or DNS failed ({exc})"},
            )

        url_leaf = (
            clean_fname
            or Path(urllib.parse.unquote(urllib.parse.urlsplit(raw_url).path)).name
            or "custom.zim"
        )
        job_id = uuid.uuid4().hex[:12]
        now_ts = time.time()
        job_record: dict[str, Any] = {
            "job_id": job_id,
            "kind": "custom_zim",
            "target_id": url_leaf,
            "title": clean_title or url_leaf,
            "action": "install",
            "status": "queued",
            "stage": f"Queued ZIM download ({url_leaf})...",
            "progress_pct": 5,
            "bytes_downloaded": 0,
            "bytes_total": 0,
            "error": "",
            "created_at": now_ts,
            "updated_at": now_ts,
        }
        with pack_jobs_lock:
            pack_jobs[job_id] = job_record
        pack_executor.submit(
            _run_background_custom_zim_job,
            job_id,
            raw_url,
            clean_fname,
            clean_title,
        )
        return JSONResponse(status_code=202, content=dict(job_record))

    @app.delete("/emergency/admin/api/zims/custom/{zim_id}", include_in_schema=False)
    async def emergency_admin_delete_custom_zim(zim_id: str, request: Request) -> JSONResponse:
        auth_err = check_admin_auth(request, cfg, mutating=True)
        if auth_err is not None:
            return auth_err
        if not _is_corpus_pack_writable():
            return JSONResponse(
                status_code=403,
                content={
                    "detail": (
                        "Deleting custom ZIM archives from the browser is disabled in read-only mode."
                    )
                },
            )
        try:
            result = await asyncio.to_thread(delete_custom_zim_file, cfg.corpus_root, zim_id)
            zim_mgr.list_archives()
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        except KeyError as exc:
            return JSONResponse(status_code=404, content={"detail": str(exc.args[0])})
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        except OSError as exc:
            is_ro = exc.errno in {errno.EROFS, errno.EACCES, errno.EPERM}
            return JSONResponse(
                status_code=403 if is_ro else 500,
                content={"detail": f"Could not delete ZIM archive ({exc})"},
            )
        return JSONResponse(status_code=200, content=result)

    manifest_cat_overrides: dict[str, str] = {}
    if cfg.manifest_path.is_file():
        with contextlib.suppress(OSError, ValueError):
            loaded_mf = load_manifest(cfg.manifest_path)
            for mf_pack in loaded_mf.packs:
                for mf_art in mf_pack.artifacts:
                    if mf_art.doc_id and mf_art.category:
                        manifest_cat_overrides[mf_art.doc_id] = mf_art.category

    @app.get("/emergency/manuals", response_class=HTMLResponse, include_in_schema=False)
    def emergency_manuals_catalog(request: Request) -> HTMLResponse:
        docs = [
            {
                **d,
                "category": manifest_cat_overrides.get(str(d["doc_id"]), str(d["category"])),
            }
            for d in searcher.list_documents()
        ]
        custom_docs = [d for d in docs if d["pack_id"] == "local_custom_pdfs"]
        ref_docs = [d for d in docs if d["pack_id"] != "local_custom_pdfs"]
        can_manage_custom = _is_custom_upload_writable() and _is_index_writable()

        cat_counts: dict[str, tuple[str, int]] = {}
        if custom_docs:
            cat_counts["household"] = ("Household", len(custom_docs))
        for d in ref_docs:
            raw_cat = str(d["category"])
            lbl = _format_category_label(raw_cat)
            prev = cat_counts.get(raw_cat)
            cat_counts[raw_cat] = (lbl, (prev[1] + 1) if prev else 1)

        def _render_doc_row(d: dict[str, Any], *, is_custom: bool) -> str:
            title_str = str(d["title"])
            title_esc = html.escape(title_str)
            did_str = str(d["doc_id"])
            cat_key = "household" if is_custom else str(d["category"])
            cat_label = "Household" if is_custom else _format_category_label(cat_key)
            cat_esc = html.escape(cat_label)
            search_blob = html.escape(f"{title_str} {did_str} {cat_label}".lower(), quote=True)
            url_esc = html.escape(str(d["url"]))
            reader1_esc = html.escape(f"/emergency/reader/{urllib.parse.quote(did_str)}/1")
            cnt = int(d["page_count"])
            if d["parser_backend"] == "markdown":
                unit_lbl = "section" if cnt == 1 else "sections"
            else:
                unit_lbl = "page" if cnt == 1 else "pages"
            pages_txt = f"{cnt} {unit_lbl}"
            is_pdf_doc = str(d.get("url", "")).split("#", 1)[0].lower().endswith(".pdf")
            pdf_link = (
                f'<a class="row-pdf" href="{url_esc}" target="_blank" rel="noopener">PDF</a>'
                if is_pdf_doc
                else ""
            )
            return (
                f'<div class="doc-row" data-cat="{html.escape(cat_key, quote=True)}" '
                f'data-doc-id="{html.escape(did_str, quote=True)}" '
                f'data-search="{search_blob}">\n'
                '  <div class="doc-main">\n'
                f'    <a class="doc-title" href="{reader1_esc}">{title_esc}</a>\n'
                "  </div>\n"
                '  <div class="doc-meta">\n'
                f'    <span class="pill-tag{" accent" if is_custom else ""}">{cat_esc}</span>\n'
                f'    <span class="doc-len">{pages_txt}</span>\n'
                '    <span class="doc-acts">'
                f'<a class="row-read" href="{reader1_esc}">Read</a>{pdf_link}'
                "</span>\n"
                "  </div>\n"
                "</div>"
            )

        sections_html: list[str] = []
        if custom_docs:
            custom_rows = "\n".join(_render_doc_row(d, is_custom=True) for d in custom_docs)
            manage_link = (
                ' &middot; <a href="/emergency/upload#custom-manuals-panel">Manage in Add Manuals</a>'
                if can_manage_custom
                else ""
            )
            sections_html.append(
                '<section class="panel list-panel" id="household" data-section="household">\n'
                '  <div class="tbl-hdr">\n'
                "    <h2>Household &amp; Equipment Manuals "
                f'(<span class="sec-cnt">{len(custom_docs)}</span>)</h2>\n'
                f'    <span class="tbl-sub">Private guides stored on this device{manage_link}</span>\n'
                "  </div>\n"
                f'  <div class="doc-list">{custom_rows}</div>\n'
                "</section>"
            )

        if ref_docs:
            ref_rows = "\n".join(_render_doc_row(d, is_custom=False) for d in ref_docs)
            sections_html.append(
                '<section class="panel list-panel" id="reference" data-section="reference">\n'
                '  <div class="tbl-hdr">\n'
                f'    <h2>Reference Library Manuals (<span class="sec-cnt">{len(ref_docs)}</span>)</h2>\n'
                '    <span class="tbl-sub">Medical, trauma, water, food &amp; field references</span>\n'
                "  </div>\n"
                f'  <div class="doc-list">{ref_rows}</div>\n'
                "</section>"
            )

        if not sections_html:
            sections_html.append(
                '<section class="panel">'
                "<p>No manuals are indexed yet. Use "
                '<a href="/emergency/upload">Add Manuals</a> or run '
                "<code>./stormlamp ingest</code>.</p></section>"
            )

        filter_bar = ""
        if docs:
            cat_pills = [
                f'<button type="button" class="cat-pill active" data-cat-filter="all">'
                f"All ({len(docs)})</button>"
            ]
            for c_key, (c_lbl, c_cnt) in cat_counts.items():
                cat_pills.append(
                    f'<button type="button" class="cat-pill" '
                    f'data-cat-filter="{html.escape(c_key, quote=True)}">'
                    f"{html.escape(c_lbl)} ({c_cnt})</button>"
                )
            filter_bar = (
                '<section class="panel filter-panel" aria-label="Filter manuals">\n'
                '  <div class="filter-top">\n'
                f'    <input id="manual-filter" type="search" '
                f'placeholder="Filter {len(docs)} manuals by title..." '
                'aria-label="Filter manuals by title">\n'
                '    <span id="filter-count" class="filter-count">'
                f"Showing {len(docs)} of {len(docs)}</span>\n"
                "  </div>\n"
                f'  <div class="cat-pills" role="group" aria-label="Category filter">'
                f"{''.join(cat_pills)}</div>\n"
                "</section>\n"
                # This box filters by title only. A topic such as "bleach" is inside the
                # manuals, so point to the library search instead of stopping at "no match".
                '<p id="filter-search-inside" class="filter-inside" hidden>'
                'Looking for a topic, not a title? <a id="filter-search-link" href="/emergency">'
                "Search inside all manuals</a></p>\n"
                '<div id="filter-empty" class="panel empty-filter" hidden>'
                "No manual title matches that. "
                '<button type="button" id="filter-reset" class="link-btn">Clear filter</button>'
                "</div>"
            )

        site_hdr = render_site_header(
            title="Offline Manuals & Guides",
            subtitle=(
                f"{len(docs)} indexed manuals and household guides. Select any title to read page by page."
            ),
            active="manuals",
            right_html='<a class="btn primary" href="/emergency/upload">Add Manual</a>',
            show_ai_chat=cfg.llm_mode != "none",
        )

        body = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" type="image/svg+xml" href="/emergency/favicon.svg">
  <title>Offline Manuals &amp; Guides</title>
  <style>
{BASE_THEME_CSS}
  .filter-panel {{ padding: 0.8rem 1rem; }}
  .filter-top {{
    display: flex;
    align-items: center;
    gap: 0.65rem;
    flex-wrap: wrap;
  }}
  #manual-filter {{
    flex: 1 1 240px;
    min-height: 38px;
    padding: 0.42rem 0.7rem;
    font-size: 0.92rem;
    color: var(--ink);
    background: var(--card);
    border: 1px solid var(--line-strong);
    border-radius: 7px;
  }}
  #manual-filter:focus {{
    outline: none;
    border-color: var(--accent);
    box-shadow: 0 0 0 2px rgba(29, 53, 87, 0.14);
  }}
  .filter-count {{
    font-size: 0.82rem;
    color: var(--muted);
    white-space: nowrap;
  }}
  .cat-pills {{
    display: flex;
    gap: 0.35rem;
    flex-wrap: wrap;
    margin-top: 0.6rem;
  }}
  .cat-pill {{
    background: var(--subtle);
    border: 1px solid var(--line);
    border-radius: 7px;
    padding: 0.26rem 0.62rem;
    font-size: 0.8rem;
    font-weight: 600;
    color: var(--ink);
    cursor: pointer;
    min-height: 32px;
  }}
  .cat-pill:hover {{
    border-color: var(--accent);
    color: var(--accent);
    background: var(--accent-soft);
  }}
  .cat-pill.active {{
    background: var(--accent);
    border-color: var(--accent);
    color: #ffffff;
  }}
  .empty-filter {{
    font-size: 0.88rem;
    color: var(--muted);
  }}
  .empty-filter[hidden], .filter-inside[hidden] {{ display: none; }}
  .filter-inside {{ margin: 0 0 0.7rem; font-size: 0.9rem; color: var(--muted); }}
  .filter-inside a {{
    display: inline-block;
    padding: 0.35rem 0;
    color: var(--accent);
    font-weight: 700;
  }}
  .link-btn {{
    background: none;
    border: 0;
    padding: 0;
    color: var(--accent);
    font-weight: 600;
    font-size: inherit;
    cursor: pointer;
    text-decoration: underline;
  }}
  .list-panel {{ padding: 0.9rem 1.1rem 0.35rem; }}
  .list-panel[hidden] {{ display: none; }}
  .tbl-hdr {{
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 0.35rem 0.75rem;
    padding-bottom: 0.6rem;
    border-bottom: 1px solid var(--line);
  }}
  .tbl-hdr h2 {{ margin: 0; font-size: 1rem; font-weight: 700; color: var(--ink); }}
  .tbl-sub {{ font-size: 0.8rem; color: var(--muted); }}
  .tbl-sub a {{ color: var(--accent); font-weight: 600; text-decoration: none; }}
  .tbl-sub a:hover {{ text-decoration: underline; }}
  .doc-row {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 0.5rem 1rem;
    padding: 0.65rem 0;
    border-bottom: 1px solid var(--line);
  }}
  .doc-row[hidden] {{ display: none; }}
  .doc-row:last-child {{ border-bottom: 0; }}
  .doc-main {{ min-width: 0; flex: 1 1 auto; }}
  .doc-title {{
    color: var(--ink);
    font-weight: 600;
    font-size: 0.92rem;
    text-decoration: none;
    line-height: 1.3;
  }}
  .doc-title:hover {{ color: var(--accent); text-decoration: underline; }}
  .doc-id {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    font-size: 0.73rem;
    color: var(--muted);
    margin-top: 0.12rem;
    overflow-wrap: anywhere;
  }}
  .doc-meta {{
    display: flex;
    align-items: center;
    gap: 0.5rem;
    flex-shrink: 0;
  }}
  .doc-len {{
    font-size: 0.8rem;
    color: var(--muted);
    min-width: 64px;
    text-align: right;
    white-space: nowrap;
  }}
  .doc-acts {{
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    white-space: nowrap;
  }}
  .row-read, .row-pdf {{
    display: inline-block;
    padding: 0.22rem 0.55rem;
    border-radius: 6px;
    font-size: 0.78rem;
    font-weight: 600;
    text-decoration: none;
  }}
  .row-read {{
    background: var(--accent-soft);
    color: var(--accent);
  }}
  .row-read:hover {{ background: var(--accent); color: #ffffff; }}
  .row-pdf {{
    color: var(--muted);
    border: 1px solid var(--line);
  }}
  .row-pdf:hover {{ border-color: var(--accent); color: var(--accent); }}
  details.cli-tip {{
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.7rem 1rem;
    font-size: 0.85rem;
    color: var(--muted);
  }}
  details.cli-tip summary {{
    cursor: pointer;
    font-weight: 600;
    color: var(--ink);
  }}
  details.cli-tip p {{ margin: 0.45rem 0 0; }}
  details.cli-tip a {{ color: var(--accent); font-weight: 600; text-decoration: none; }}
  details.cli-tip a:hover {{ text-decoration: underline; }}
  @media (max-width: 640px) {{
    .list-panel {{ padding: 0.8rem 0.85rem 0.3rem; }}
    .doc-row {{ flex-direction: column; align-items: flex-start; gap: 0.45rem; }}
    .doc-meta {{ width: 100%; flex-wrap: wrap; justify-content: space-between; }}
    .doc-len {{ min-width: 0; text-align: left; }}
    /* Thumb-sized on phones: Read / PDF were 25-28px tall. They may wrap to a second
       line instead of squeezing into one. */
    .doc-acts {{ flex-wrap: wrap; white-space: normal; gap: 0.4rem; }}
    .row-read, .row-pdf {{
      display: inline-flex;
      align-items: center;
      min-height: 40px;
      padding: 0 0.85rem;
      font-size: 0.85rem;
    }}
    .cat-pill {{ min-height: 40px; }}
  }}
  </style>
</head>
<body>
<div class="wrap">
  {site_hdr}
  {filter_bar}
  {"".join(sections_html)}
  <details class="cli-tip">
    <summary>Adding manuals from the command line</summary>
    <p>
      Upload directly in the browser on <a href="/emergency/upload">Add Manuals</a>, drop files
      into <code>$CORPUS_ROOT/pdfs/local_custom_pdfs/</code>, or run
      <code>./stormlamp add-doc &lt;url-or-file&gt;</code>.
    </p>
  </details>
</div>
<script>
(function() {{
  const inp = document.getElementById('manual-filter');
  const countEl = document.getElementById('filter-count');
  const insideEl = document.getElementById('filter-search-inside');
  const insideLink = document.getElementById('filter-search-link');
  let lastShown = -1;
  const emptyEl = document.getElementById('filter-empty');
  const resetBtn = document.getElementById('filter-reset');
  const pills = Array.from(document.querySelectorAll('[data-cat-filter]'));
  const sections = Array.from(document.querySelectorAll('section[data-section]'));

  let activeCat = 'all';

  function getRows() {{
    return Array.from(document.querySelectorAll('.doc-row'));
  }}

  function applyFilter() {{
    const allRows = getRows();
    const total = allRows.length;
    const terms = inp ? inp.value.trim().toLowerCase().split(/\\s+/).filter(Boolean) : [];
    let shown = 0;
    for (const sec of sections) {{
      const secRows = Array.from(sec.querySelectorAll('.doc-row'));
      let secShown = 0;
      for (const row of secRows) {{
        const cat = row.getAttribute('data-cat') || '';
        const blob = row.getAttribute('data-search') || '';
        const catOk = activeCat === 'all' || cat === activeCat;
        const txtOk = terms.every((t) => blob.includes(t));
        const vis = catOk && txtOk;
        row.hidden = !vis;
        if (vis) {{ secShown += 1; shown += 1; }}
      }}
      sec.hidden = secShown === 0;
      const cntNode = sec.querySelector('.sec-cnt');
      if (cntNode) cntNode.textContent = String(secShown);
    }}
    if (countEl) countEl.textContent = 'Showing ' + shown + ' of ' + total;
    if (emptyEl) emptyEl.hidden = shown > 0 || total === 0;
    // Offer the search inside the manuals for whatever is typed.
    const typed = inp ? inp.value.trim() : '';
    if (insideEl && insideLink) {{
      insideEl.hidden = !typed;
      insideLink.href = '/emergency/search?q=' + encodeURIComponent(typed);
      insideLink.textContent = 'Search inside all manuals for \u201c' + typed + '\u201d';
    }}
    lastShown = shown;
  }}

  if (inp) {{
    inp.addEventListener('input', applyFilter);
    // Enter on a title filter that matches nothing means "search for it".
    inp.addEventListener('keydown', (ev) => {{
      if (ev.key === 'Enter' && inp.value.trim() && lastShown === 0 && insideLink) {{
        window.location.href = insideLink.href;
      }}
    }});
    for (const pill of pills) {{
      pill.addEventListener('click', () => {{
        activeCat = pill.getAttribute('data-cat-filter') || 'all';
        for (const p of pills) p.classList.toggle('active', p === pill);
        applyFilter();
      }});
    }}
    if (resetBtn) {{
      resetBtn.addEventListener('click', () => {{
        inp.value = '';
        activeCat = 'all';
        for (const p of pills) {{
          p.classList.toggle('active', p.getAttribute('data-cat-filter') === 'all');
        }}
        applyFilter();
        inp.focus();
      }});
    }}
  }}
}})();
</script>
</body>
</html>"""
        return html_response_with_csp(body)

    def _check_upload_auth(request: Request) -> JSONResponse | None:
        if request.headers.get("sec-fetch-site", "").strip().lower() == "cross-site":
            return JSONResponse(
                status_code=403,
                content={"detail": "Cross-site upload request blocked"},
            )
        if request.headers.get("x-stormlamp-upload", "").strip() != "1":
            return JSONResponse(
                status_code=403,
                content={"detail": "Missing X-Stormlamp-Upload header"},
            )
        if cfg.upload_api_key:
            auth_hdr = request.headers.get("authorization") or ""
            scheme, _, bearer_tok = auth_hdr.partition(" ")
            candidate_tok = (
                bearer_tok.strip()
                if scheme.lower() == "bearer" and bearer_tok.strip()
                else (
                    (request.headers.get("x-upload-key") or "").strip()
                    or (request.headers.get("x-stormlamp-admin-key") or "").strip()
                )
            )
            matches_upload = bool(candidate_tok and hmac.compare_digest(candidate_tok, cfg.upload_api_key))
            matches_admin = bool(
                candidate_tok
                and cfg.admin_passcode
                and hmac.compare_digest(candidate_tok, cfg.admin_passcode)
            )
            if not (matches_upload or matches_admin):
                return JSONResponse(
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                    content={"detail": "Valid UPLOAD_API_KEY passcode required"},
                )
        return None

    def _update_index_job(job_id: str, **updates: Any) -> None:
        with index_jobs_lock:
            job = index_jobs.get(job_id)
            if job is not None:
                job.update(updates)
                job["updated_at"] = time.time()

    def _prune_old_jobs() -> None:
        with index_jobs_lock:
            if len(index_jobs) <= 200:
                return
            ordered = sorted(index_jobs.items(), key=lambda kv: float(kv[1].get("created_at", 0.0)))
            for jid, job in ordered:
                if len(index_jobs) <= 150:
                    break
                if job.get("status") in {"ready", "error"}:
                    index_jobs.pop(jid, None)

    def _run_background_index_job(
        job_id: str,
        saved_path: Path,
        *,
        title_override: str = "",
    ) -> None:
        _update_index_job(
            job_id,
            status="indexing",
            stage="Starting indexing...",
            progress_pct=20,
        )

        def _on_progress(stage_text: str, pct: int) -> None:
            _update_index_job(
                job_id,
                status="indexing",
                stage=stage_text,
                progress_pct=max(10, min(95, pct)),
            )

        try:
            res, final_title = ingest_custom_file(
                cfg.corpus_root,
                saved_path,
                embedder=emb,
                parser_backend="poppler-xml",
                dpi=cfg.pdf_render_dpi,
                title_override=title_override,
                progress_cb=_on_progress,
            )
            unit = "section" if res.kind == "markdown" else "page"
            if res.pages_indexed != 1:
                unit += "s"
            if res.kind == "pdf" and res.pages_indexed > 0 and res.chunks_indexed == 0:
                stage_done = (
                    f"Ready — {res.pages_indexed} {unit} rendered (scanned image PDF; browse in reader)"
                )
            else:
                if res.kind == "markdown":
                    stage_done = f"Ready — {res.pages_indexed} {unit} indexed"
                else:
                    chunk_word = "section" if res.chunks_indexed == 1 else "sections"
                    stage_done = (
                        f"Ready — {res.pages_indexed} {unit}, {res.chunks_indexed} searchable {chunk_word}"
                    )
            doc_q = urllib.parse.quote(res.doc_id)
            _update_index_job(
                job_id,
                status="ready",
                doc_id=res.doc_id,
                title=final_title,
                pages_indexed=res.pages_indexed,
                chunks_indexed=res.chunks_indexed,
                progress_pct=100,
                stage=stage_done,
                reader_url=f"/emergency/reader/{doc_q}/1",
                search_url=f"/emergency/search?doc={doc_q}",
                error="",
            )
        except Exception as exc:
            logging.getLogger(__name__).exception("Background manual indexing failed for %s", saved_path)
            _update_index_job(
                job_id,
                status="error",
                stage="Indexing failed",
                progress_pct=100,
                error=str(exc),
            )
        finally:
            _prune_old_jobs()

    def _run_background_url_import_job(
        job_id: str,
        raw_url: str,
        target_filename: str,
        title_override: str,
    ) -> None:
        def _on_dl(got: int, total: int) -> None:
            mb_got = got / (1024 * 1024)
            if total > 0:
                mb_tot = total / (1024 * 1024)
                pct = int(5 + min(1.0, got / total) * 25)
                stage = f"Downloading {target_filename} ({mb_got:.1f} / {mb_tot:.1f} MB)..."
            else:
                pct = 15
                stage = f"Downloading {target_filename} ({mb_got:.1f} MB)..."
            _update_index_job(
                job_id,
                status="downloading",
                stage=stage,
                progress_pct=max(5, min(30, pct)),
            )

        _update_index_job(
            job_id,
            status="downloading",
            stage=f"Downloading {target_filename}...",
            progress_pct=5,
        )
        try:
            saved_info = save_document_to_custom_library(
                cfg.corpus_root,
                filename=target_filename,
                source_url=raw_url,
                http_client=pack_http_client,
                progress_cb=_on_dl,
            )
        except Exception as exc:
            logging.getLogger(__name__).warning("Custom manual URL import failed for %s: %s", raw_url, exc)
            _update_index_job(
                job_id,
                status="error",
                stage="Download failed",
                progress_pct=100,
                error=str(exc),
            )
            _prune_old_jobs()
            return

        saved_path = cfg.pdfs_dir / "local_custom_pdfs" / str(saved_info["filename"])
        _update_index_job(
            job_id,
            filename=str(saved_info["filename"]),
            doc_id=custom_doc_id_for_path(saved_path),
        )
        if _is_index_writable():
            _run_background_index_job(job_id, saved_path, title_override=title_override)
        else:
            _update_index_job(
                job_id,
                status="ready",
                progress_pct=100,
                stage="Saved to local_custom_pdfs. Run './stormlamp ingest' on the host to index pages.",
                error="",
            )
            _prune_old_jobs()

    def _list_custom_manuals_payload() -> list[dict[str, Any]]:
        docs = searcher.list_documents()
        items: list[dict[str, Any]] = []
        for d in docs:
            if d.get("pack_id") != "local_custom_pdfs":
                continue
            did = str(d["doc_id"])
            did_q = urllib.parse.quote(did)
            items.append(
                {
                    "doc_id": did,
                    "title": str(d["title"]),
                    "page_count": int(str(d["page_count"])),
                    "parser_backend": str(d["parser_backend"]),
                    "url": str(d.get("url") or ""),
                    "reader_url": f"/emergency/reader/{did_q}/1",
                    "search_url": f"/emergency/search?doc={did_q}",
                    "indexed_at": str(d.get("indexed_at") or ""),
                }
            )
        return items

    @app.get("/emergency/upload", response_class=HTMLResponse, include_in_schema=False)
    def emergency_upload_page(request: Request) -> HTMLResponse:
        can_upload = _is_custom_upload_writable()
        can_index = _is_index_writable()
        show_ai = cfg.llm_mode != "none"
        if not can_upload:
            ro_hdr = render_site_header(
                title="Add Household Manuals (Read-Only Mode)",
                subtitle="Browser uploads are turned off while the library is mounted read-only.",
                active="upload",
                show_ai_chat=show_ai,
            )
            ro_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" type="image/svg+xml" href="/emergency/favicon.svg">
  <title>Add Manuals (Read-Only Mode)</title>
  <style>
{BASE_THEME_CSS}
  .cli-lines {{
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
    margin-top: 0.5rem;
  }}
  </style>
</head>
<body>
<div class="wrap">
  {ro_hdr}
  <div class="callout-warn">
    <strong>Browser uploads are disabled in Read-Only Mode.</strong><br>
    This library is mounted read-only for extra protection.
  </div>
  <section class="panel">
    <strong>Add manuals from the host command line instead:</strong>
    <div class="cli-lines">
      <div><code>./stormlamp add-doc ./inverter-manual.pdf</code></div>
      <div><code>./stormlamp ingest</code></div>
    </div>
  </section>
</div>
</body>
</html>"""
            return html_response_with_csp(ro_html)

        needs_key = bool(cfg.upload_api_key)
        key_input_html = (
            '<div class="key-field">'
            '<label for="api-key">Upload Passcode</label>'
            '<input id="api-key" type="password" placeholder="Enter your upload passcode">'
            "</div>"
            if needs_key
            else ""
        )
        ro_index_note = (
            ""
            if can_index
            else (
                '<div class="callout-warn">'
                "<strong>Index folder is mounted read-only:</strong> uploaded files will be saved, "
                "but you will need to run <code>./stormlamp ingest</code> on the host to index them."
                "</div>"
            )
        )
        intro_text = (
            "Drop or choose PDF, Markdown, or text files (up to 150 MB). "
            "Files stay on this device and become searchable offline automatically."
            if can_index
            else (
                "Accepted formats: PDF, Markdown, or text files (up to 150 MB). "
                "Files stay private on this device."
            )
        )
        up_hdr = render_site_header(
            title="Add Household & Equipment Manuals",
            subtitle=(
                "Add generator, inverter, water filter, radio, or local guides to your offline library."
            ),
            active="upload",
            right_html='<a class="btn" href="/emergency/manuals">Browse Manuals</a>',
            show_ai_chat=show_ai,
        )
        upload_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" type="image/svg+xml" href="/emergency/favicon.svg">
  <title>Add Household &amp; Equipment Manuals</title>
  <style>
{BASE_THEME_CSS}
  .intro {{
    margin: 0 0 0.9rem 0;
    font-size: 0.9rem;
    color: var(--muted);
  }}
  .key-field {{
    margin-bottom: 0.9rem;
  }}
  .key-field label {{
    display: block;
    font-size: 0.85rem;
    font-weight: 600;
    color: var(--ink);
    margin-bottom: 0.3rem;
  }}
  .key-field input {{
    width: 100%;
    max-width: 420px;
    min-height: 40px;
    padding: 0.45rem 0.65rem;
    font-size: 0.92rem;
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    background: var(--card);
    color: var(--ink);
  }}
  .key-field input:focus {{
    outline: none;
    border-color: var(--accent);
    box-shadow: 0 0 0 2px rgba(29, 53, 87, 0.14);
  }}
  .dropzone {{
    border: 2px dashed var(--line-strong);
    border-radius: var(--radius);
    padding: 2rem 1.2rem;
    text-align: center;
    background: var(--subtle);
    cursor: pointer;
    transition: border-color 0.12s, background 0.12s;
  }}
  .dropzone:hover, .dropzone.drag {{
    background: var(--accent-soft);
    border-color: var(--accent);
  }}
  .dz-title {{
    display: block;
    font-size: 0.98rem;
    font-weight: 700;
    color: var(--ink);
    margin-bottom: 0.25rem;
  }}
  .dz-sub {{
    font-size: 0.85rem;
    color: var(--muted);
  }}
  .dz-sub a {{
    color: var(--accent);
    font-weight: 600;
    text-decoration: none;
  }}
  .dz-sub a:hover {{ text-decoration: underline; }}
  .url-fetch-form {{
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
    align-items: center;
    margin-top: 0.75rem;
    padding-top: 0.75rem;
    border-top: 1px solid var(--line);
  }}
  .url-fetch-form input[type="url"] {{
    flex: 2 1 260px;
    min-width: 0;
    min-height: 40px;
    padding: 0.42rem 0.65rem;
    font-size: 0.88rem;
    font-family: inherit;
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    background: var(--card);
    color: var(--ink);
  }}
  .url-fetch-form input[type="text"] {{
    flex: 1 1 150px;
    min-width: 0;
    min-height: 40px;
    padding: 0.42rem 0.65rem;
    font-size: 0.88rem;
    font-family: inherit;
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    background: var(--card);
    color: var(--ink);
  }}
  .url-fetch-form input:focus, .rename-inp:focus {{
    outline: none;
    border-color: var(--accent);
    box-shadow: 0 0 0 2px rgba(29, 53, 87, 0.14);
  }}
  .rename-bar {{
    display: flex;
    flex-wrap: wrap;
    gap: 0.4rem;
    align-items: center;
    margin-bottom: 0.15rem;
  }}
  .rename-inp {{
    flex: 1 1 200px;
    min-width: 0;
    max-width: 380px;
    min-height: 34px;
    padding: 0.3rem 0.55rem;
    font-size: 0.88rem;
    font-family: inherit;
    border: 1px solid var(--line-strong);
    border-radius: 6px;
    background: var(--card);
    color: var(--ink);
  }}
  #status-list {{ margin-top: 0.85rem; }}
  .status-item {{
    border: 1px solid var(--line);
    border-left: 3px solid var(--accent);
    border-radius: 7px;
    padding: 0.7rem 0.85rem;
    margin-top: 0.55rem;
    background: var(--card);
    font-size: 0.88rem;
  }}
  .status-item.ok {{ border-left-color: var(--ok); }}
  .status-item.err {{ border-left-color: var(--danger-line); color: var(--danger-ink); }}
  .job-top {{
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 0.5rem;
    flex-wrap: wrap;
  }}
  .job-name {{ font-weight: 700; color: var(--ink); overflow-wrap: anywhere; }}
  .job-badge {{
    font-size: 0.74rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    color: var(--accent);
  }}
  .status-item.ok .job-badge {{ color: var(--ok); }}
  .status-item.err .job-badge {{ color: var(--danger-ink); }}
  .job-stage {{
    margin-top: 0.22rem;
    font-size: 0.83rem;
    color: var(--muted);
  }}
  .status-item.err .job-stage {{ color: var(--danger-ink); }}
  .job-bar {{
    height: 5px;
    margin-top: 0.45rem;
    background: var(--subtle);
    border-radius: 99px;
    overflow: hidden;
  }}
  .job-bar-fill {{
    height: 100%;
    background: var(--accent);
    width: 10%;
    transition: width 0.25s ease;
  }}
  .status-item.ok .job-bar-fill {{ background: var(--ok); }}
  .status-item.err .job-bar-fill {{ background: var(--danger-line); }}
  .job-actions {{
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
    margin-top: 0.6rem;
  }}
  .job-act {{
    display: inline-block;
    padding: 0.3rem 0.7rem;
    border-radius: 6px;
    font-size: 0.8rem;
    font-weight: 600;
    text-decoration: none;
    border: 1px solid var(--line-strong);
    color: var(--ink);
    background: var(--card);
  }}
  .job-act:hover {{ border-color: var(--accent); color: var(--accent); }}
  .job-act.primary {{
    background: var(--accent);
    border-color: var(--accent);
    color: #ffffff;
  }}
  .job-act.primary:hover {{ opacity: 0.92; color: #ffffff; }}
  .custom-panel-hdr {{
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 0.4rem;
    padding-bottom: 0.55rem;
    border-bottom: 1px solid var(--line);
    margin-bottom: 0.35rem;
  }}
  .custom-panel-hdr h2 {{ margin: 0; font-size: 1rem; font-weight: 700; color: var(--ink); }}
  .custom-empty {{
    font-size: 0.86rem;
    color: var(--muted);
    margin: 0.5rem 0 0.15rem;
  }}
  .custom-row {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 0.5rem 0.9rem;
    padding: 0.6rem 0;
    border-bottom: 1px solid var(--line);
  }}
  .custom-row:last-child {{ border-bottom: 0; }}
  .custom-main {{ min-width: 0; flex: 1 1 auto; }}
  .custom-title {{
    color: var(--ink);
    font-weight: 600;
    font-size: 0.9rem;
    text-decoration: none;
  }}
  .custom-title:hover {{ color: var(--accent); text-decoration: underline; }}
  .custom-meta {{
    font-size: 0.78rem;
    color: var(--muted);
    margin-top: 0.1rem;
  }}
  .custom-acts {{
    display: inline-flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 0.35rem;
    flex-shrink: 0;
  }}
  .c-btn, .c-del, .c-confirm, .c-cancel {{
    display: inline-block;
    padding: 0.24rem 0.58rem;
    border-radius: 6px;
    font-size: 0.78rem;
    font-weight: 600;
    text-decoration: none;
    cursor: pointer;
    font-family: inherit;
    line-height: 1.3;
  }}
  .c-btn {{
    background: var(--accent-soft);
    color: var(--accent);
    border: 1px solid transparent;
  }}
  .c-btn:hover {{ background: var(--accent); color: #ffffff; }}
  .c-btn.sec {{
    background: transparent;
    color: var(--muted);
    border: 1px solid var(--line);
  }}
  .c-btn.sec:hover {{ border-color: var(--accent); color: var(--accent); }}
  .c-del {{
    background: transparent;
    color: var(--danger-ink);
    border: 1px solid var(--line);
  }}
  .c-del:hover {{ background: var(--danger-bg); border-color: var(--danger-line); }}
  .c-confirm {{
    background: var(--danger-line);
    color: #ffffff;
    border: 1px solid var(--danger-line);
  }}
  .c-cancel {{
    background: var(--subtle);
    color: var(--ink);
    border: 1px solid var(--line-strong);
  }}
  details.cli-tip {{
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.75rem 1rem;
    font-size: 0.85rem;
    color: var(--muted);
  }}
  details.cli-tip summary {{
    cursor: pointer;
    font-weight: 600;
    color: var(--ink);
  }}
  .cli-lines {{
    display: flex;
    flex-direction: column;
    gap: 0.35rem;
    margin-top: 0.5rem;
  }}
  @media (max-width: 640px) {{
    .custom-row {{ flex-direction: column; align-items: flex-start; }}
    /* Thumb-sized on phones: Read / Search / Remove and the remove confirmation were
       25-26px tall, up to five in one row. They may wrap to a second line. */
    .custom-acts, .job-actions {{ flex-wrap: wrap; white-space: normal; gap: 0.4rem; }}
    .c-btn, .c-del, .c-confirm, .c-cancel, .job-act {{
      display: inline-flex;
      align-items: center;
      min-height: 40px;
      padding: 0 0.85rem;
      font-size: 0.85rem;
    }}
    .c-del[hidden] {{ display: none; }}
    .c-btn[hidden] {{ display: none; }}
    .url-fetch-form input[type="url"],
    .url-fetch-form input[type="text"],
    .url-fetch-form button {{
      flex: 1 1 100%;
      width: 100%;
    }}
  }}
  </style>
</head>
<body>
<div class="wrap" data-can-index="{1 if can_index else 0}">
  {up_hdr}
  {ro_index_note}
  <section class="panel">
    <p class="intro">{intro_text}</p>
    {key_input_html}
    <div id="dropzone" class="dropzone" tabindex="0">
      <span class="dz-title">Drop PDF or Markdown manuals here</span>
      <span class="dz-sub">or click to choose files from your computer or phone</span>
      <input id="file-input" type="file" accept=".pdf,.md,.txt" multiple style="display:none">
    </div>
    <form id="url-form" class="url-fetch-form">
      <input id="url-input" type="url" required
        placeholder="Or paste a direct .pdf or .md URL (manufacturer manual, city plan...)"
        aria-label="Direct PDF or Markdown URL">
      <input id="url-title-input" type="text" maxlength="160"
        placeholder="Title (optional)"
        aria-label="Optional manual title">
      <button id="url-submit-btn" type="submit" class="btn">Fetch URL</button>
    </form>
    <div id="status-list" aria-live="polite"></div>
  </section>
  <section class="panel" id="custom-manuals-panel">
    <div class="custom-panel-hdr">
      <h2>Your Uploaded Manuals (<span id="custom-count">0</span>)</h2>
      <span class="dz-sub">
        Built-in manuals stay protected on <a href="/emergency/manuals">Manuals</a>
      </span>
    </div>
    <div id="custom-list"><p class="custom-empty">Loading uploaded manuals...</p></div>
  </section>
  <details class="cli-tip">
    <summary>Prefer adding manuals from the command line?</summary>
    <div class="cli-lines">
      <div><code>./stormlamp add-doc ./inverter-manual.pdf</code></div>
      <div><code>./stormlamp add-doc https://example.com/service-manual.pdf</code></div>
    </div>
  </details>
</div>
<script>
(function() {{
  const wrap = document.querySelector('.wrap');
  const canIndex = wrap && wrap.getAttribute('data-can-index') === '1';
  const dz = document.getElementById('dropzone');
  const fi = document.getElementById('file-input');
  const urlForm = document.getElementById('url-form');
  const urlInput = document.getElementById('url-input');
  const urlTitleInput = document.getElementById('url-title-input');
  const urlSubmitBtn = document.getElementById('url-submit-btn');
  const list = document.getElementById('status-list');
  const keyInput = document.getElementById('api-key');
  const customList = document.getElementById('custom-list');
  const customCount = document.getElementById('custom-count');
  const jobCards = new Map();

  if (keyInput) {{
    const saved = sessionStorage.getItem('stormlamp_upload_key') || '';
    if (saved) keyInput.value = saved;
    keyInput.addEventListener('input', () => {{
      sessionStorage.setItem('stormlamp_upload_key', keyInput.value.trim());
    }});
  }}

  function authHeaders(extra) {{
    const headers = Object.assign({{ 'X-Stormlamp-Upload': '1' }}, extra || {{}});
    const tok = keyInput
      ? keyInput.value.trim()
      : (sessionStorage.getItem('stormlamp_upload_key') || '').trim();
    if (tok) headers['Authorization'] = 'Bearer ' + tok;
    return headers;
  }}

  function createJobCard(name, initialStage) {{
    const card = document.createElement('div');
    card.className = 'status-item';
    const top = document.createElement('div');
    top.className = 'job-top';
    const nameEl = document.createElement('span');
    nameEl.className = 'job-name';
    nameEl.textContent = name;
    const badgeEl = document.createElement('span');
    badgeEl.className = 'job-badge';
    badgeEl.textContent = 'Uploading';
    top.appendChild(nameEl);
    top.appendChild(badgeEl);
    const stageEl = document.createElement('div');
    stageEl.className = 'job-stage';
    stageEl.textContent = initialStage;
    const bar = document.createElement('div');
    bar.className = 'job-bar';
    const fill = document.createElement('div');
    fill.className = 'job-bar-fill';
    bar.appendChild(fill);
    const acts = document.createElement('div');
    acts.className = 'job-actions';
    acts.hidden = true;
    card.appendChild(top);
    card.appendChild(stageEl);
    card.appendChild(bar);
    card.appendChild(acts);
    list.prepend(card);
    return {{ card, nameEl, badgeEl, stageEl, fill, acts }};
  }}

  function renderJobState(ui, job) {{
    const st = job.status || 'queued';
    ui.nameEl.textContent = job.title || job.filename || ui.nameEl.textContent;
    ui.fill.style.width = String(job.progress_pct || 15) + '%';
    if (st === 'ready') {{
      ui.card.classList.remove('err');
      ui.card.classList.add('ok');
      ui.card.setAttribute('data-job-status', 'ready');
      ui.badgeEl.textContent = 'Ready';
      ui.stageEl.textContent = job.stage || 'Indexed and ready.';
      ui.acts.innerHTML = '';
      if (job.reader_url) {{
        const aRead = document.createElement('a');
        aRead.className = 'job-act primary';
        aRead.href = job.reader_url;
        aRead.textContent = 'Open in Reader';
        ui.acts.appendChild(aRead);
      }}
      if (job.search_url) {{
        const aSearch = document.createElement('a');
        aSearch.className = 'job-act';
        aSearch.href = job.search_url;
        aSearch.textContent = 'Search Manual';
        ui.acts.appendChild(aSearch);
      }}
      ui.acts.hidden = false;
    }} else if (st === 'error') {{
      ui.card.classList.remove('ok');
      ui.card.classList.add('err');
      ui.card.setAttribute('data-job-status', 'error');
      ui.badgeEl.textContent = 'Error';
      ui.stageEl.textContent = (job.stage || 'Indexing failed') + (job.error ? ': ' + job.error : '');
    }} else {{
      ui.card.setAttribute('data-job-status', st);
      ui.badgeEl.textContent = st === 'downloading'
        ? 'Downloading'
        : (st === 'indexing' ? 'Indexing' : 'Queued');
      ui.stageEl.textContent = job.stage || 'Indexing in background...';
    }}
  }}

  function pollJob(jobId, ui) {{
    let active = true;
    async function tick() {{
      if (!active) return;
      try {{
        const resp = await fetch('/emergency/upload/jobs/' + encodeURIComponent(jobId));
        if (!resp.ok) {{
          active = false;
          return;
        }}
        const job = await resp.json();
        renderJobState(ui, job);
        if (job.status === 'ready') {{
          active = false;
          if (urlForm && urlInput) {{
    urlForm.addEventListener('submit', async (e) => {{
      e.preventDefault();
      const rawUrl = urlInput.value.trim();
      if (!rawUrl) return;
      const customTitle = urlTitleInput ? urlTitleInput.value.trim() : '';
      const displayLabel = customTitle || rawUrl.split('/').pop() || rawUrl;
      const ui = createJobCard(displayLabel, 'Connecting to remote URL...');
      ui.badgeEl.textContent = 'Downloading';
      ui.fill.style.width = '8%';
      if (urlSubmitBtn) urlSubmitBtn.disabled = true;
      try {{
        const resp = await fetch('/emergency/upload/url', {{
          method: 'POST',
          headers: authHeaders({{ 'Content-Type': 'application/json' }}),
          body: JSON.stringify({{ url: rawUrl, title: customTitle }})
        }});
        const data = await resp.json().catch(() => ({{}}));
        if (!resp.ok) {{
          ui.card.classList.add('err');
          ui.card.setAttribute('data-job-status', 'error');
          ui.badgeEl.textContent = 'Error';
          ui.stageEl.textContent = data.detail || resp.statusText || 'URL fetch failed';
          ui.fill.style.width = '100%';
        }} else if (data.job_id) {{
          urlInput.value = '';
          if (urlTitleInput) urlTitleInput.value = '';
          jobCards.set(data.job_id, ui);
          renderJobState(ui, {{
            filename: data.filename,
            title: data.title || displayLabel,
            status: data.status || 'downloading',
            stage: data.indexing_note || 'Downloading manual...',
            progress_pct: 10
          }});
          pollJob(data.job_id, ui);
        }}
      }} catch (err) {{
        ui.card.classList.add('err');
        ui.card.setAttribute('data-job-status', 'error');
        ui.badgeEl.textContent = 'Error';
        ui.stageEl.textContent = 'URL fetch failed: ' + err;
        ui.fill.style.width = '100%';
      }} finally {{
        if (urlSubmitBtn) urlSubmitBtn.disabled = false;
      }}
    }});
  }}

  loadCustomManuals();
          return;
        }}
        if (job.status === 'error') {{
          active = false;
          return;
        }}
      }} catch (_err) {{
        // retry on transient error
      }}
      if (active) setTimeout(tick, 400);
    }}
    setTimeout(tick, 300);
  }}

  async function loadCustomManuals() {{
    try {{
      const resp = await fetch('/emergency/manuals/custom');
      if (!resp.ok) return;
      const data = await resp.json();
      const items = Array.isArray(data.manuals) ? data.manuals : [];
      customCount.textContent = String(items.length);
      customList.innerHTML = '';
      if (!items.length) {{
        const p = document.createElement('p');
        p.className = 'custom-empty';
        p.textContent = 'No household manuals uploaded yet. Drop a PDF or Markdown file above to add one.';
        customList.appendChild(p);
        return;
      }}
      for (const m of items) {{
        const row = document.createElement('div');
        row.className = 'custom-row';
        row.setAttribute('data-doc-id', m.doc_id);
        const main = document.createElement('div');
        main.className = 'custom-main';
        const link = document.createElement('a');
        link.className = 'custom-title';
        link.href = m.reader_url;
        link.textContent = m.title;
        const meta = document.createElement('div');
        meta.className = 'custom-meta';
        const unit = m.parser_backend === 'markdown'
          ? (m.page_count === 1 ? 'section' : 'sections')
          : (m.page_count === 1 ? 'page' : 'pages');
        meta.textContent = m.page_count + ' ' + unit;
        main.appendChild(link);
        main.appendChild(meta);

        const acts = document.createElement('div');
        acts.className = 'custom-acts';
        const readA = document.createElement('a');
        readA.className = 'c-btn';
        readA.href = m.reader_url;
        readA.textContent = 'Read';
        const searchA = document.createElement('a');
        searchA.className = 'c-btn sec';
        searchA.href = m.search_url;
        searchA.textContent = 'Search';
        acts.appendChild(readA);
        acts.appendChild(searchA);

        if (canIndex) {{
          const renBtn = document.createElement('button');
          renBtn.type = 'button';
          renBtn.className = 'c-btn sec';
          renBtn.textContent = 'Rename';
          renBtn.addEventListener('click', () => {{
            renBtn.hidden = true;
            link.hidden = true;
            const bar = document.createElement('div');
            bar.className = 'rename-bar';
            const inp = document.createElement('input');
            inp.type = 'text';
            inp.className = 'rename-inp';
            inp.maxLength = 160;
            inp.value = m.title;
            inp.setAttribute('aria-label', 'Rename manual');
            const saveBtn = document.createElement('button');
            saveBtn.type = 'button';
            saveBtn.className = 'c-btn';
            saveBtn.textContent = 'Save';
            const cancelBtn = document.createElement('button');
            cancelBtn.type = 'button';
            cancelBtn.className = 'c-cancel';
            cancelBtn.textContent = 'Cancel';

            function closeRename() {{
              bar.remove();
              link.hidden = false;
              renBtn.hidden = false;
            }}

            async function submitRename() {{
              const nextTitle = inp.value.trim();
              if (!nextTitle || nextTitle === m.title) {{
                closeRename();
                return;
              }}
              saveBtn.disabled = true;
              cancelBtn.disabled = true;
              saveBtn.textContent = 'Saving...';
              try {{
                const r = await fetch('/emergency/manuals/custom/' + encodeURIComponent(m.doc_id), {{
                  method: 'PATCH',
                  headers: authHeaders({{ 'Content-Type': 'application/json' }}),
                  body: JSON.stringify({{ title: nextTitle }})
                }});
                const payload = await r.json().catch(() => ({{}}));
                if (!r.ok) {{
                  const errTxt = 'Could not rename: ' + (payload.detail || r.statusText);
                  const ui = createJobCard(m.title, errTxt);
                  ui.card.classList.add('err');
                  ui.badgeEl.textContent = 'Error';
                  ui.fill.style.width = '100%';
                  closeRename();
                  return;
                }}
                loadCustomManuals();
              }} catch (err) {{
                const ui = createJobCard(m.title, 'Rename failed: ' + err);
                ui.card.classList.add('err');
                ui.badgeEl.textContent = 'Error';
                ui.fill.style.width = '100%';
                closeRename();
              }}
            }}

            cancelBtn.addEventListener('click', closeRename);
            saveBtn.addEventListener('click', submitRename);
            inp.addEventListener('keydown', (ev) => {{
              if (ev.key === 'Enter') {{ ev.preventDefault(); submitRename(); }}
              else if (ev.key === 'Escape') {{ ev.preventDefault(); closeRename(); }}
            }});
            bar.appendChild(inp);
            bar.appendChild(saveBtn);
            bar.appendChild(cancelBtn);
            main.insertBefore(bar, meta);
            inp.focus();
            inp.select();
          }});
          acts.appendChild(renBtn);

          const delBtn = document.createElement('button');
          delBtn.type = 'button';
          delBtn.className = 'c-del';
          delBtn.textContent = 'Remove';
          delBtn.addEventListener('click', () => {{
            delBtn.hidden = true;
            const okBtn = document.createElement('button');
            okBtn.type = 'button';
            okBtn.className = 'c-confirm';
            okBtn.textContent = 'Confirm remove';
            const noBtn = document.createElement('button');
            noBtn.type = 'button';
            noBtn.className = 'c-cancel';
            noBtn.textContent = 'Cancel';
            noBtn.addEventListener('click', () => {{
              okBtn.remove();
              noBtn.remove();
              delBtn.hidden = false;
            }});
            okBtn.addEventListener('click', async () => {{
              okBtn.disabled = true;
              okBtn.textContent = 'Removing...';
              noBtn.disabled = true;
              try {{
                const r = await fetch('/emergency/manuals/custom/' + encodeURIComponent(m.doc_id), {{
                  method: 'DELETE',
                  headers: authHeaders()
                }});
                const payload = await r.json().catch(() => ({{}}));
                if (!r.ok) {{
                  const errMsg = 'Could not remove: ' + (payload.detail || r.statusText);
                  const ui = createJobCard(m.title, errMsg);
                  ui.card.classList.add('err');
                  ui.badgeEl.textContent = 'Error';
                  ui.fill.style.width = '100%';
                  okBtn.remove();
                  noBtn.remove();
                  delBtn.hidden = false;
                  return;
                }}
                if (urlForm && urlInput) {{
    urlForm.addEventListener('submit', async (e) => {{
      e.preventDefault();
      const rawUrl = urlInput.value.trim();
      if (!rawUrl) return;
      const customTitle = urlTitleInput ? urlTitleInput.value.trim() : '';
      const displayLabel = customTitle || rawUrl.split('/').pop() || rawUrl;
      const ui = createJobCard(displayLabel, 'Connecting to remote URL...');
      ui.badgeEl.textContent = 'Downloading';
      ui.fill.style.width = '8%';
      if (urlSubmitBtn) urlSubmitBtn.disabled = true;
      try {{
        const resp = await fetch('/emergency/upload/url', {{
          method: 'POST',
          headers: authHeaders({{ 'Content-Type': 'application/json' }}),
          body: JSON.stringify({{ url: rawUrl, title: customTitle }})
        }});
        const data = await resp.json().catch(() => ({{}}));
        if (!resp.ok) {{
          ui.card.classList.add('err');
          ui.card.setAttribute('data-job-status', 'error');
          ui.badgeEl.textContent = 'Error';
          ui.stageEl.textContent = data.detail || resp.statusText || 'URL fetch failed';
          ui.fill.style.width = '100%';
        }} else if (data.job_id) {{
          urlInput.value = '';
          if (urlTitleInput) urlTitleInput.value = '';
          jobCards.set(data.job_id, ui);
          renderJobState(ui, {{
            filename: data.filename,
            title: data.title || displayLabel,
            status: data.status || 'downloading',
            stage: data.indexing_note || 'Downloading manual...',
            progress_pct: 10
          }});
          pollJob(data.job_id, ui);
        }}
      }} catch (err) {{
        ui.card.classList.add('err');
        ui.card.setAttribute('data-job-status', 'error');
        ui.badgeEl.textContent = 'Error';
        ui.stageEl.textContent = 'URL fetch failed: ' + err;
        ui.fill.style.width = '100%';
      }} finally {{
        if (urlSubmitBtn) urlSubmitBtn.disabled = false;
      }}
    }});
  }}

  loadCustomManuals();
              }} catch (err) {{
                const ui = createJobCard(m.title, 'Remove failed: ' + err);
                ui.card.classList.add('err');
                ui.badgeEl.textContent = 'Error';
                ui.fill.style.width = '100%';
                okBtn.remove();
                noBtn.remove();
                delBtn.hidden = false;
              }}
            }});
            acts.appendChild(okBtn);
            acts.appendChild(noBtn);
          }});
          acts.appendChild(delBtn);
        }}

        row.appendChild(main);
        row.appendChild(acts);
        customList.appendChild(row);
      }}
    }} catch (_err) {{
      customList.innerHTML = '<p class="custom-empty">Could not load uploaded manuals.</p>';
    }}
  }}

  async function restoreActiveJobs() {{
    try {{
      const resp = await fetch('/emergency/upload/jobs');
      if (!resp.ok) return;
      const data = await resp.json();
      const jobs = Array.isArray(data.jobs) ? data.jobs : [];
      for (const job of jobs.slice(0, 5)) {{
        if (job.status === 'queued' || job.status === 'downloading' || job.status === 'indexing') {{
          if (!jobCards.has(job.job_id)) {{
            const ui = createJobCard(job.filename, job.stage || 'Indexing...');
            jobCards.set(job.job_id, ui);
            renderJobState(ui, job);
            pollJob(job.job_id, ui);
          }}
        }}
      }}
    }} catch (_err) {{
      // ignore
    }}
  }}

  dz.addEventListener('click', () => fi.click());
  dz.addEventListener('keydown', (e) => {{
    if (e.key === 'Enter' || e.key === ' ') {{ e.preventDefault(); fi.click(); }}
  }});
  dz.addEventListener('dragover', (e) => {{ e.preventDefault(); dz.classList.add('drag'); }});
  dz.addEventListener('dragleave', () => dz.classList.remove('drag'));
  dz.addEventListener('drop', (e) => {{
    e.preventDefault();
    dz.classList.remove('drag');
    if (e.dataTransfer && e.dataTransfer.files) handleFiles(e.dataTransfer.files);
  }});
  fi.addEventListener('change', () => {{
    if (fi.files && fi.files.length) {{
      const chosen = Array.from(fi.files);
      fi.value = '';
      handleFiles(chosen);
    }}
  }});

  async function handleFiles(files) {{
    for (const file of Array.from(files)) {{
      const kb = Math.max(1, Math.round(file.size / 1024));
      const ui = createJobCard(file.name, 'Uploading (' + kb + ' KB)...');
      ui.fill.style.width = '10%';
      const headers = authHeaders({{ 'X-Filename': encodeURIComponent(file.name) }});
      try {{
        const resp = await fetch('/emergency/upload', {{ method: 'POST', headers, body: file }});
        const data = await resp.json().catch(() => ({{}}));
        if (!resp.ok) {{
          ui.card.classList.add('err');
          ui.card.setAttribute('data-job-status', 'error');
          ui.badgeEl.textContent = 'Error';
          ui.stageEl.textContent = data.detail || resp.statusText || 'Upload failed';
          ui.fill.style.width = '100%';
        }} else if (data.job_id) {{
          jobCards.set(data.job_id, ui);
          renderJobState(ui, {{
            filename: data.filename,
            status: data.status || 'queued',
            stage: data.indexing_note || 'Queued for indexing...',
            progress_pct: 15
          }});
          pollJob(data.job_id, ui);
        }} else {{
          ui.card.classList.add('ok');
          ui.card.setAttribute('data-job-status', 'saved_only');
          ui.badgeEl.textContent = 'Saved';
          ui.stageEl.textContent = data.indexing_note || 'Saved to local_custom_pdfs.';
          ui.fill.style.width = '100%';
        }}
      }} catch (err) {{
        ui.card.classList.add('err');
        ui.card.setAttribute('data-job-status', 'error');
        ui.badgeEl.textContent = 'Error';
        ui.stageEl.textContent = 'Upload failed: ' + err;
        ui.fill.style.width = '100%';
      }}
    }}
  }}

  if (urlForm && urlInput) {{
    urlForm.addEventListener('submit', async (e) => {{
      e.preventDefault();
      const rawUrl = urlInput.value.trim();
      if (!rawUrl) return;
      const customTitle = urlTitleInput ? urlTitleInput.value.trim() : '';
      const displayLabel = customTitle || rawUrl.split('/').pop() || rawUrl;
      const ui = createJobCard(displayLabel, 'Connecting to remote URL...');
      ui.badgeEl.textContent = 'Downloading';
      ui.fill.style.width = '8%';
      if (urlSubmitBtn) urlSubmitBtn.disabled = true;
      try {{
        const resp = await fetch('/emergency/upload/url', {{
          method: 'POST',
          headers: authHeaders({{ 'Content-Type': 'application/json' }}),
          body: JSON.stringify({{ url: rawUrl, title: customTitle }})
        }});
        const data = await resp.json().catch(() => ({{}}));
        if (!resp.ok) {{
          ui.card.classList.add('err');
          ui.card.setAttribute('data-job-status', 'error');
          ui.badgeEl.textContent = 'Error';
          ui.stageEl.textContent = data.detail || resp.statusText || 'URL fetch failed';
          ui.fill.style.width = '100%';
        }} else if (data.job_id) {{
          urlInput.value = '';
          if (urlTitleInput) urlTitleInput.value = '';
          jobCards.set(data.job_id, ui);
          renderJobState(ui, {{
            filename: data.filename,
            title: data.title || displayLabel,
            status: data.status || 'downloading',
            stage: data.indexing_note || 'Downloading manual...',
            progress_pct: 10
          }});
          pollJob(data.job_id, ui);
        }}
      }} catch (err) {{
        ui.card.classList.add('err');
        ui.card.setAttribute('data-job-status', 'error');
        ui.badgeEl.textContent = 'Error';
        ui.stageEl.textContent = 'URL fetch failed: ' + err;
        ui.fill.style.width = '100%';
      }} finally {{
        if (urlSubmitBtn) urlSubmitBtn.disabled = false;
      }}
    }});
  }}

  loadCustomManuals();
  restoreActiveJobs();
}})();
</script>
</body>
</html>"""
        return html_response_with_csp(upload_html, allow_same_origin_connect=True)

    @app.get("/emergency/upload/jobs", include_in_schema=False)
    def emergency_upload_jobs_list() -> JSONResponse:
        with index_jobs_lock:
            items = sorted(
                (dict(v) for v in index_jobs.values()),
                key=lambda item: float(item.get("created_at", 0.0)),
                reverse=True,
            )[:25]
        return JSONResponse(status_code=200, content={"jobs": items})

    @app.get("/emergency/upload/jobs/{job_id}", include_in_schema=False)
    def emergency_upload_job_status(job_id: str) -> JSONResponse:
        if not re.fullmatch(r"[a-f0-9]{6,32}", job_id):
            raise HTTPException(status_code=400, detail="Invalid job ID")
        with index_jobs_lock:
            job = index_jobs.get(job_id)
            payload = dict(job) if job is not None else None
        if payload is None:
            raise HTTPException(status_code=404, detail=f"Indexing job {job_id!r} not found")
        return JSONResponse(status_code=200, content=payload)

    @app.get("/emergency/manuals/custom", include_in_schema=False)
    def emergency_custom_manuals_list() -> JSONResponse:
        return JSONResponse(
            status_code=200,
            content={
                "manuals": _list_custom_manuals_payload(),
                "writable": _is_custom_upload_writable() and _is_index_writable(),
            },
        )

    async def _handle_delete_custom_manual(doc_id: str, request: Request) -> JSONResponse:
        auth_err = _check_upload_auth(request)
        if auth_err is not None:
            return auth_err
        if not (_is_custom_upload_writable() and _is_index_writable()):
            return JSONResponse(
                status_code=403,
                content={
                    "detail": (
                        "Deleting manuals is disabled in read-only mode. Remove the file from "
                        "$CORPUS_ROOT/pdfs/local_custom_pdfs/ on the host and run './stormlamp ingest'."
                    )
                },
            )
        try:
            result = await asyncio.to_thread(delete_custom_document, cfg.corpus_root, doc_id)
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        except KeyError as exc:
            return JSONResponse(status_code=404, content={"detail": str(exc.args[0])})
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        except OSError as exc:
            is_ro = exc.errno in {errno.EROFS, errno.EACCES, errno.EPERM}
            return JSONResponse(
                status_code=403 if is_ro else 500,
                content={"detail": f"Could not delete manual ({exc})"},
            )
        return JSONResponse(status_code=200, content=result)

    @app.patch("/emergency/manuals/custom/{doc_id}", include_in_schema=False)
    async def emergency_rename_custom_manual(
        doc_id: str,
        req: CustomManualRenameRequest,
        request: Request,
    ) -> JSONResponse:
        auth_err = _check_upload_auth(request)
        if auth_err is not None:
            return auth_err
        if not (_is_custom_upload_writable() and _is_index_writable()):
            return JSONResponse(
                status_code=403,
                content={"detail": "Renaming manuals is disabled while the library is mounted read-only."},
            )
        try:
            result = await asyncio.to_thread(
                rename_custom_document,
                cfg.corpus_root,
                doc_id,
                req.title,
            )
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        except KeyError as exc:
            return JSONResponse(status_code=404, content={"detail": str(exc.args[0])})
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"detail": str(exc)})
        except OSError as exc:
            is_ro = exc.errno in {errno.EROFS, errno.EACCES, errno.EPERM}
            return JSONResponse(
                status_code=403 if is_ro else 500,
                content={"detail": f"Could not rename manual ({exc})"},
            )
        return JSONResponse(status_code=200, content=result)

    @app.post("/emergency/upload/url", include_in_schema=False)
    async def emergency_upload_url_post(
        req: CustomManualUrlImportRequest,
        request: Request,
    ) -> JSONResponse:
        auth_err = _check_upload_auth(request)
        if auth_err is not None:
            return auth_err
        if not _is_custom_upload_writable():
            return JSONResponse(
                status_code=403,
                content={
                    "detail": (
                        "Uploads are disabled in read-only / Lite mode. Run "
                        "'./stormlamp add-doc <url>' on the host."
                    )
                },
            )
        raw_url = req.url.strip()
        clean_title = " ".join(req.title.strip().split())[:160]
        try:
            await asyncio.to_thread(resolve_public_http_target, raw_url)
            target_filename = infer_custom_manual_filename(raw_url, title=clean_title)
        except (SSRFBlockedError, ValueError) as exc:
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        except OSError as exc:
            return JSONResponse(
                status_code=503,
                content={"detail": f"Cannot reach URL while offline or DNS failed ({exc})"},
            )

        dest_check = cfg.pdfs_dir / "local_custom_pdfs" / target_filename
        if dest_check.exists():
            return JSONResponse(
                status_code=400,
                content={
                    "detail": (
                        f"\u201c{target_filename}\u201d is already in your library. "
                        "Enter a different title or remove the existing manual first."
                    )
                },
            )

        job_id = uuid.uuid4().hex[:12]
        initial_doc_id = custom_doc_id_for_path(dest_check)
        display_title = clean_title or dest_check.stem.replace("-", " ").replace("_", " ").title()
        now_ts = time.time()
        job_record: dict[str, Any] = {
            "job_id": job_id,
            "filename": target_filename,
            "doc_id": initial_doc_id,
            "title": display_title,
            "status": "downloading",
            "stage": f"Downloading {target_filename}...",
            "progress_pct": 8,
            "pages_indexed": 0,
            "chunks_indexed": 0,
            "reader_url": "",
            "search_url": "",
            "error": "",
            "created_at": now_ts,
            "updated_at": now_ts,
        }
        with index_jobs_lock:
            index_jobs[job_id] = job_record
        index_executor.submit(
            _run_background_url_import_job,
            job_id,
            raw_url,
            target_filename,
            clean_title,
        )
        return JSONResponse(
            status_code=202,
            content={
                "saved": False,
                "filename": target_filename,
                "title": display_title,
                "job_id": job_id,
                "job_url": f"/emergency/upload/jobs/{job_id}",
                "doc_id": initial_doc_id,
                "status": "downloading",
                "indexed_now": False,
                "indexing_note": f"Downloading {target_filename} and indexing in the background...",
            },
        )

    @app.delete("/emergency/manuals/custom/{doc_id}", include_in_schema=False)
    async def emergency_delete_custom_manual(doc_id: str, request: Request) -> JSONResponse:
        return await _handle_delete_custom_manual(doc_id, request)

    @app.post("/emergency/manuals/custom/{doc_id}/delete", include_in_schema=False)
    async def emergency_delete_custom_manual_post(doc_id: str, request: Request) -> JSONResponse:
        return await _handle_delete_custom_manual(doc_id, request)

    @app.post("/emergency/upload", include_in_schema=False)
    async def emergency_upload_post(request: Request) -> JSONResponse:
        auth_err = _check_upload_auth(request)
        if auth_err is not None:
            return auth_err

        if not _is_custom_upload_writable():
            return JSONResponse(
                status_code=403,
                content={
                    "detail": (
                        "Uploads are disabled in read-only / Lite mode. Copy manuals into "
                        "$CORPUS_ROOT/pdfs/local_custom_pdfs/ on the host and run './stormlamp ingest'."
                    )
                },
            )

        raw_fname_hdr = (request.headers.get("x-filename") or "").strip()
        filename = urllib.parse.unquote(raw_fname_hdr).strip()
        if not filename:
            return JSONResponse(status_code=400, content={"detail": "Missing X-Filename header"})

        cl_hdr = request.headers.get("content-length")
        if cl_hdr and cl_hdr.isdigit() and int(cl_hdr) > MAX_CUSTOM_DOWNLOAD_BYTES:
            return JSONResponse(
                status_code=413,
                content={"detail": UPLOAD_TOO_LARGE_MESSAGE},
            )

        chunks: list[bytes] = []
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > MAX_CUSTOM_DOWNLOAD_BYTES:
                return JSONResponse(
                    status_code=413,
                    content={"detail": UPLOAD_TOO_LARGE_MESSAGE},
                )
            chunks.append(chunk)
        raw_bytes = b"".join(chunks)

        try:
            saved_info = save_uploaded_bytes_to_custom_library(
                cfg.corpus_root,
                filename=filename,
                raw_bytes=raw_bytes,
            )
        except (ValueError, VerificationError) as exc:
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        except OSError as exc:
            is_ro = exc.errno in {errno.EROFS, errno.EACCES, errno.EPERM}
            return JSONResponse(
                status_code=403 if is_ro else 500,
                content={
                    "detail": (
                        f"The file was not saved because the library folder cannot be written to. ({exc})"
                    )
                },
            )

        saved_path = cfg.pdfs_dir / "local_custom_pdfs" / str(saved_info["filename"])
        if _is_index_writable():
            job_id = uuid.uuid4().hex[:12]
            initial_doc_id = custom_doc_id_for_path(saved_path)
            now_ts = time.time()
            job_record: dict[str, Any] = {
                "job_id": job_id,
                "filename": str(saved_info["filename"]),
                "doc_id": initial_doc_id,
                "title": saved_path.stem.replace("-", " ").replace("_", " ").title(),
                "status": "queued",
                "stage": "Saved — queued for background indexing...",
                "progress_pct": 15,
                "pages_indexed": 0,
                "chunks_indexed": 0,
                "reader_url": "",
                "search_url": "",
                "error": "",
                "created_at": now_ts,
                "updated_at": now_ts,
            }
            with index_jobs_lock:
                index_jobs[job_id] = job_record
            index_executor.submit(_run_background_index_job, job_id, saved_path)
            return JSONResponse(
                status_code=202,
                content={
                    **saved_info,
                    "job_id": job_id,
                    "job_url": f"/emergency/upload/jobs/{job_id}",
                    "doc_id": initial_doc_id,
                    "status": "queued",
                    "indexed_now": False,
                    "indexing_note": "Uploaded — indexing in the background...",
                },
            )

        return JSONResponse(
            status_code=200,
            content={
                **saved_info,
                "job_id": "",
                "job_url": "",
                "doc_id": custom_doc_id_for_path(saved_path),
                "status": "saved_only",
                "indexed_now": False,
                "indexing_note": (
                    "Saved to local_custom_pdfs. Run './stormlamp ingest' on the host to index pages."
                ),
            },
        )

    if cfg.zims_dir.is_dir() and _is_path_writable(cfg.zims_dir):
        with contextlib.suppress(OSError):
            if any(cfg.zims_dir.rglob("*.zim")):
                write_kiwix_library_xml(cfg.zims_dir)

    def content_status() -> dict[str, Any]:
        return {
            "corpus_bytes": _compute_corpus_bytes(),
            "custom_manuals": _list_custom_manuals_payload(),
            "custom_writable": _is_custom_upload_writable() and _is_index_writable(),
            "corpus_writable": _is_corpus_pack_writable(),
            "content_packs": _list_content_packs_payload(),
            "custom_zims": _list_custom_zims_payload(),
            "pack_jobs": _list_pack_jobs_payload(),
        }

    return content_status
