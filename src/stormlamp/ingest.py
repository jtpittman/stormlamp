"""Additive, non-destructive corpus ingestion into SQLite FTS5 + dense vectors + WebP pages.

Key safety guarantees:
1. Never uses plain-text `pdftotext` character sharding; preserves Markdown pipe tables
   intact inside single chunks and pre-renders 150-200 DPI `.webp` page diagrams.
2. Strictly additive/incremental: unchanged documents (matching `doc_id`, `sha256`, and
   `parser_backend`) are skipped in O(1); adding optional packs or custom user PDFs updates
   only the new documents without rebuilding existing pack indexes.
3. Finalizes SQLite in `DELETE` journal mode (`wal_checkpoint(TRUNCATE)`) so `:ro` Docker
   bind mounts and `0555` directories work cleanly with zero `-wal`/`-shm` write attempts.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import re
import shutil
import sqlite3
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from stormlamp.fetcher import compute_sha256_streaming, expected_sha256_for, verify_magic_header
from stormlamp.manifest import (
    CorpusManifest,
    ManifestPack,
    PageLayout,
    load_lockfile,
    validate_safe_slug,
)
from stormlamp.pdf_layout import ParsedPage, parse_pdf_document, render_pdf_pages_webp
from stormlamp.search import Embedder
from stormlamp.zim_search import write_kiwix_library_xml

MD_TABLE_SEP_RE = re.compile(
    r"^\|\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$",
    re.MULTILINE,
)
CUSTOM_PACK_ID = "local_custom_pdfs"
CUSTOM_ZIMS_PACK_ID = "local_custom_zims"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS pdf_layouts (
    doc_id TEXT PRIMARY KEY,
    layout TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
    doc_id TEXT PRIMARY KEY,
    pack_id TEXT NOT NULL,
    title TEXT NOT NULL,
    tier INTEGER NOT NULL,
    category TEXT NOT NULL,
    trust_level TEXT NOT NULL,
    pdf_relpath TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    page_count INTEGER NOT NULL,
    parser_backend TEXT NOT NULL,
    indexed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pages (
    doc_id TEXT NOT NULL,
    page_num INTEGER NOT NULL,
    image_relpath TEXT NOT NULL,
    markdown_text TEXT NOT NULL,
    has_table INTEGER NOT NULL,
    has_diagram INTEGER NOT NULL,
    PRIMARY KEY (doc_id, page_num)
);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL,
    pack_id TEXT NOT NULL,
    title TEXT NOT NULL,
    page_start INTEGER NOT NULL,
    page_end INTEGER NOT NULL,
    section_heading TEXT NOT NULL,
    content_markdown TEXT NOT NULL,
    has_table INTEGER NOT NULL,
    has_diagram INTEGER NOT NULL,
    image_relpath TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    chunk_id UNINDEXED,
    doc_id UNINDEXED,
    title,
    section_heading,
    content_markdown,
    tokenize='porter unicode61'
);

CREATE TABLE IF NOT EXISTS chunk_embeddings (
    chunk_id PRIMARY KEY,
    model_name TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vector_f32 BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS zim_archives (
    zim_id PRIMARY KEY,
    pack_id TEXT NOT NULL,
    title TEXT NOT NULL,
    zim_relpath TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    indexed_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chunks_doc_id ON chunks(doc_id);
CREATE INDEX IF NOT EXISTS idx_documents_pack_id ON documents(pack_id);
"""


@dataclass(frozen=True, slots=True)
class IngestItemResult:
    doc_id: str
    pack_id: str
    kind: str
    status: str  # "indexed", "unchanged", "skipped_missing"
    pages_indexed: int
    chunks_indexed: int
    parser_backend: str = ""


def split_page_into_table_safe_chunks(
    doc_id: str,
    page: ParsedPage,
    *,
    max_prose_chars: int = 2400,
) -> list[tuple[str, str, bool]]:
    """Split a single page's Markdown into chunks WITHOUT EVER splitting a Markdown table."""
    text = page.markdown.strip()
    if not text:
        return []

    blocks = text.split("\n\n")
    segments: list[tuple[str, bool]] = []
    cur_lines: list[str] = []
    cur_has_table = False
    cur_len = 0

    for block in blocks:
        stripped = block.strip()
        if not stripped:
            continue
        is_table_block = bool(MD_TABLE_SEP_RE.search(stripped))
        if is_table_block:
            # Keep preceding caption/heading attached to the table if compact; never split table!
            if cur_lines and cur_len > 600:
                segments.append(("\n\n".join(cur_lines), cur_has_table))
                cur_lines = []
                cur_has_table = False
                cur_len = 0
            cur_lines.append(stripped)
            cur_has_table = True
            segments.append(("\n\n".join(cur_lines), True))
            cur_lines = []
            cur_has_table = False
            cur_len = 0
        else:
            if cur_lines and (cur_len + len(stripped) > max_prose_chars):
                segments.append(("\n\n".join(cur_lines), cur_has_table))
                cur_lines = [stripped]
                cur_has_table = False
                cur_len = len(stripped)
            else:
                cur_lines.append(stripped)
                cur_len += len(stripped)

    if cur_lines:
        segments.append(("\n\n".join(cur_lines), cur_has_table))

    result: list[tuple[str, str, bool]] = []
    for idx, (seg_md, seg_table) in enumerate(segments):
        chunk_id = f"{doc_id}:p{page.page_num:04d}:c{idx:02d}"
        result.append((chunk_id, seg_md, seg_table))
    return result


def ensure_catalog_schema(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=120.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=120000")
    jm_row = conn.execute("PRAGMA journal_mode").fetchone()
    if jm_row is not None and str(jm_row[0]).lower() != "delete":
        conn.execute("PRAGMA journal_mode=DELETE")
    conn.executescript(SCHEMA_SQL)
    return conn


def finalize_readonly_safe_sqlite(conn: sqlite3.Connection) -> None:
    """Close catalog cleanly (kept in DELETE journal mode so `:ro` mounts need no sidecars)."""
    conn.close()


@contextlib.contextmanager
def _acquire_ingest_lock(corpus_root: Path, *, timeout_seconds: float = 180.0) -> Iterator[None]:
    """Acquire an exclusive filesystem lock on `$CORPUS_ROOT/index/.ingest.lock`."""
    index_dir = corpus_root.resolve() / "index"
    index_dir.mkdir(parents=True, exist_ok=True)
    lock_fd = (index_dir / ".ingest.lock").open("a+", encoding="utf-8")
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError as exc:
            if time.monotonic() >= deadline:
                lock_fd.close()
                raise TimeoutError(
                    f"Timed out after {int(timeout_seconds)}s waiting for .ingest.lock"
                ) from exc
            time.sleep(0.25)
    try:
        yield
    finally:
        try:
            fcntl.flock(lock_fd.fileno(), fcntl.LOCK_UN)
        finally:
            lock_fd.close()


def custom_doc_id_for_path(doc_file: Path, *, used_ids: set[str] | None = None) -> str:
    """Derive a deterministic, safe `custom-*` document ID for a file in `local_custom_pdfs/`."""
    slug_clean = re.sub(r"[^a-z0-9._-]+", "-", doc_file.stem.lower()).strip("-._")
    if not slug_clean:
        slug_clean = hashlib.sha256(doc_file.name.encode("utf-8")).hexdigest()[:10]
    candidate_id = f"custom-{slug_clean[:96]}"
    if used_ids is not None and candidate_id in used_ids:
        short_h = hashlib.sha256(doc_file.name.encode("utf-8")).hexdigest()[:6]
        candidate_id = f"{candidate_id}-{short_h}"
    return validate_safe_slug(candidate_id, "custom.doc_id")


def _delete_doc_rows(conn: sqlite3.Connection, doc_id: str) -> None:
    conn.execute("DELETE FROM pdf_layouts WHERE doc_id = ?", (doc_id,))
    existing_cids = [
        str(r["chunk_id"])
        for r in conn.execute("SELECT chunk_id FROM chunks WHERE doc_id = ?", (doc_id,)).fetchall()
    ]
    if existing_cids:
        placeholders = ",".join("?" for _ in existing_cids)
        conn.execute(f"DELETE FROM chunk_embeddings WHERE chunk_id IN ({placeholders})", existing_cids)
    conn.execute("DELETE FROM chunks_fts WHERE doc_id = ?", (doc_id,))
    conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
    conn.execute("DELETE FROM pages WHERE doc_id = ?", (doc_id,))
    conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))


# stage -> (message shown to the user, percent at stage start, percent at stage end)
_PAGE_STAGES: dict[str, tuple[str, int, int]] = {
    "images": ("Checking pages for pictures", 25, 30),
    "text": ("Extracting text and tables", 30, 55),
    "render": ("Rendering pages for offline reader", 55, 82),
}


class _StderrProgress:
    """Print a manual's progress to stderr, at most one line every few seconds."""

    def __init__(self, doc_id: str, *, min_interval_s: float = 10.0) -> None:
        self._doc_id = doc_id
        self._min_interval_s = min_interval_s
        self._last = time.monotonic()

    def __call__(self, message: str, _pct: int) -> None:
        now = time.monotonic()
        if now - self._last < self._min_interval_s:
            return
        self._last = now
        sys.stderr.write(f"[stormlamp ingest]   {self._doc_id}: {message}\n")
        sys.stderr.flush()


def _warn_if_little_text(res: IngestItemResult) -> None:
    """Warn when a PDF is mostly page images: a text page yields at least one chunk."""
    if res.status != "indexed" or res.pages_indexed == 0:
        return
    if res.chunks_indexed * 4 >= res.pages_indexed:
        return
    sys.stderr.write(
        f"[stormlamp ingest] WARN: {res.doc_id} has almost no searchable text "
        f"({res.chunks_indexed} text chunks from {res.pages_indexed} pages; it is probably a scan). "
        f"Search and AI answers cannot use it. Its pages stay readable at "
        f"/emergency/reader/{res.doc_id}/1\n"
    )


def ingest_single_pdf(
    conn: sqlite3.Connection,
    *,
    corpus_root: Path,
    pdf_path: Path,
    doc_id: str,
    pack_id: str,
    title: str,
    tier: int,
    category: str,
    trust_level: str,
    embedder: Embedder,
    expected_sha256: str = "",
    page_layout: dict[int, PageLayout] | None = None,
    parser_backend: str = "auto",
    dpi: int = 200,
    force: bool = False,
    progress_cb: Callable[[str, int], None] | None = None,
) -> IngestItemResult:
    """Incrementally parse, render, and index a single PDF without touching other documents."""
    corpus_root = corpus_root.resolve()
    pdf_resolved = pdf_path.resolve()
    if not pdf_resolved.is_relative_to(corpus_root):
        raise ValueError(f"PDF {pdf_resolved} must reside inside CORPUS_ROOT {corpus_root}")

    verify_magic_header(pdf_resolved, pdf_resolved.name)
    actual_sha, _ = compute_sha256_streaming(pdf_resolved)
    if expected_sha256 and actual_sha != expected_sha256.lower():
        raise ValueError(
            f"Refusing to ingest {doc_id}: SHA-256 mismatch (expected {expected_sha256}, "
            f"got {actual_sha}). If manifest.toml changed, run `./stormlamp fetch --update` first."
        )

    page_img_dir = corpus_root / "pages" / doc_id
    # A corrected table or scan boundary must invalidate even a byte-identical PDF.
    layout_key = json.dumps({n: asdict(v) for n, v in (page_layout or {}).items()}, sort_keys=True)
    existing = conn.execute(
        "SELECT sha256, title, pack_id, page_count, parser_backend, layout FROM documents "
        "LEFT JOIN pdf_layouts USING (doc_id) WHERE doc_id = ?",
        (doc_id,),
    ).fetchone()

    if (
        not force
        and existing is not None
        and str(existing["sha256"]) == actual_sha
        and existing["pack_id"] == pack_id
        and existing["title"] == title  # Included in both FTS and the embedded text.
        and (existing["layout"] or "{}") == layout_key
        and (
            parser_backend == "auto"
            or existing["parser_backend"] == ("poppler-xml" if page_layout else parser_backend)
        )
    ):
        expected_pages = int(existing["page_count"])
        rendered_ok = all(
            (page_img_dir / f"page-{p:04d}.webp").is_file() for p in range(1, expected_pages + 1)
        )
        emb_row = conn.execute(
            """
            SELECT COUNT(*) FROM chunk_embeddings e
            JOIN chunks c ON c.chunk_id = e.chunk_id
            WHERE c.doc_id = ? AND e.model_name = ?
            """,
            (doc_id, embedder.model_name),
        ).fetchone()
        chunk_row = conn.execute(
            "SELECT COUNT(*) FROM chunks WHERE doc_id = ?",
            (doc_id,),
        ).fetchone()
        if rendered_ok and int(emb_row[0]) == int(chunk_row[0]):
            return IngestItemResult(
                doc_id=doc_id,
                pack_id=pack_id,
                kind="pdf",
                status="unchanged",
                pages_indexed=expected_pages,
                chunks_indexed=int(chunk_row[0]),
                parser_backend=str(existing["parser_backend"]),
            )

    def page_progress(stage: str, done: int, total: int) -> None:
        if progress_cb is None or total <= 0:
            return
        label, pct_from, pct_to = _PAGE_STAGES[stage]
        pct = pct_from + (pct_to - pct_from) * done // total
        progress_cb(f"{label} (page {done} of {total})...", pct)

    if progress_cb is not None:
        progress_cb("Extracting text and tables...", 25)
    parsed = parse_pdf_document(
        pdf_resolved, backend=parser_backend, progress=page_progress, page_layout=page_layout
    )
    if progress_cb is not None:
        page_word = "page" if parsed.page_count == 1 else "pages"
        progress_cb(f"Rendering {parsed.page_count} {page_word} for offline reader...", 55)
    image_rel_map = render_pdf_pages_webp(
        pdf_resolved,
        page_img_dir,
        corpus_root=corpus_root,
        dpi=dpi,
        page_count=parsed.page_count,
        progress=page_progress,
    )

    tables_doc_dir = corpus_root / "tables" / doc_id
    tables_doc_dir.mkdir(parents=True, exist_ok=True)
    for stale_webp in page_img_dir.glob("page-*.webp"):
        stem_num = stale_webp.stem.rsplit("-", 1)[-1]
        if stem_num.isdigit() and int(stem_num) > parsed.page_count:
            stale_webp.unlink(missing_ok=True)
    for stale_md in tables_doc_dir.glob("page-*.md"):
        stem_num = stale_md.stem.rsplit("-", 1)[-1]
        if stem_num.isdigit() and int(stem_num) > parsed.page_count:
            stale_md.unlink(missing_ok=True)

    chunk_rows: list[tuple[str, str, str, str, int, int, str, str, int, int, str]] = []
    fts_rows: list[tuple[str, str, str, str, str]] = []
    page_rows: list[tuple[str, int, str, str, int, int]] = []
    texts_to_embed: list[str] = []

    for p in parsed.pages:
        img_rel = image_rel_map.get(p.page_num, "")
        (tables_doc_dir / f"page-{p.page_num:04d}.md").write_text(p.markdown + "\n", encoding="utf-8")
        page_rows.append(
            (
                doc_id,
                p.page_num,
                img_rel,
                p.markdown,
                int(p.has_table),
                int(p.has_diagram),
            )
        )
        for chunk_id, chunk_md, chunk_has_table in split_page_into_table_safe_chunks(doc_id, p):
            chunk_rows.append(
                (
                    chunk_id,
                    doc_id,
                    pack_id,
                    title,
                    p.page_num,
                    p.page_num,
                    p.section_heading,
                    chunk_md,
                    int(chunk_has_table),
                    int(p.has_diagram),
                    img_rel,
                )
            )
            fts_rows.append((chunk_id, doc_id, title, p.section_heading, chunk_md))
            texts_to_embed.append(f"{title} — {p.section_heading}\n{chunk_md}")

    if progress_cb is not None:
        progress_cb("Building search index...", 82)
    vectors = embedder.encode(texts_to_embed) if texts_to_embed else None
    now_iso = dt.datetime.now(dt.UTC).isoformat()
    pdf_rel = str(pdf_resolved.relative_to(corpus_root))

    with conn:
        _delete_doc_rows(conn, doc_id)
        if page_layout:
            conn.execute("INSERT INTO pdf_layouts (doc_id, layout) VALUES (?, ?)", (doc_id, layout_key))
        conn.execute(
            """
            INSERT INTO documents (
                doc_id, pack_id, title, tier, category, trust_level,
                pdf_relpath, sha256, page_count, parser_backend, indexed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_id,
                pack_id,
                title,
                tier,
                category,
                trust_level,
                pdf_rel,
                actual_sha,
                parsed.page_count,
                parsed.parser_backend,
                now_iso,
            ),
        )
        conn.executemany(
            """
            INSERT INTO pages (doc_id, page_num, image_relpath, markdown_text, has_table, has_diagram)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            page_rows,
        )
        conn.executemany(
            """
            INSERT INTO chunks (
                chunk_id, doc_id, pack_id, title, page_start, page_end,
                section_heading, content_markdown, has_table, has_diagram, image_relpath
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            chunk_rows,
        )
        conn.executemany(
            """
            INSERT INTO chunks_fts (chunk_id, doc_id, title, section_heading, content_markdown)
            VALUES (?, ?, ?, ?, ?)
            """,
            fts_rows,
        )
        if vectors is not None and len(chunk_rows) > 0:
            emb_rows = [
                (chunk_rows[i][0], embedder.model_name, embedder.dim, vectors[i].tobytes())
                for i in range(len(chunk_rows))
            ]
            conn.executemany(
                """
                INSERT INTO chunk_embeddings (chunk_id, model_name, dim, vector_f32)
                VALUES (?, ?, ?, ?)
                """,
                emb_rows,
            )

    return IngestItemResult(
        doc_id=doc_id,
        pack_id=pack_id,
        kind="pdf",
        status="indexed",
        pages_indexed=parsed.page_count,
        chunks_indexed=len(chunk_rows),
        parser_backend=parsed.parser_backend,
    )


def _split_markdown_into_section_pages(raw_md: str) -> tuple[str, list[ParsedPage]]:
    """Extract optional `# H1` title and split Markdown into `## ` section pages."""
    lines = raw_md.replace("\r\n", "\n").splitlines()
    detected_title = ""
    sections: list[tuple[str, list[str]]] = []
    cur_heading = "Overview"
    cur_buf: list[str] = []

    for line in lines:
        if not detected_title and line.startswith("# ") and not line.startswith("## "):
            detected_title = line[2:].strip()
            cur_heading = detected_title[:90]
            cur_buf.append(line)
            continue
        if line.startswith("## "):
            if any(x.strip() for x in cur_buf):
                sections.append((cur_heading, cur_buf))
            cur_heading = line[3:].strip()[:90] or "Section"
            cur_buf = [line]
        else:
            cur_buf.append(line)

    if any(x.strip() for x in cur_buf):
        sections.append((cur_heading, cur_buf))
    if not sections:
        sections = [("Overview", [raw_md.strip()])]

    pages: list[ParsedPage] = []
    for idx, (sec_head, sec_lines) in enumerate(sections, start=1):
        sec_md = "\n".join(sec_lines).strip()
        has_tbl = bool(MD_TABLE_SEP_RE.search(sec_md))
        pages.append(
            ParsedPage(
                page_num=idx,
                markdown=sec_md,
                has_table=has_tbl,
                has_diagram=False,
                section_heading=sec_head,
            )
        )
    return detected_title, pages


def ingest_single_markdown(
    conn: sqlite3.Connection,
    *,
    corpus_root: Path,
    md_path: Path,
    doc_id: str,
    pack_id: str,
    fallback_title: str,
    tier: int,
    category: str,
    trust_level: str,
    embedder: Embedder,
    force: bool = False,
    progress_cb: Callable[[str, int], None] | None = None,
) -> IngestItemResult:
    """Incrementally index a local `.md` or `.txt` reference guide in `custom_dir`."""
    corpus_root = corpus_root.resolve()
    md_resolved = md_path.resolve()
    if not md_resolved.is_relative_to(corpus_root):
        raise ValueError(f"Markdown path {md_resolved} must reside inside {corpus_root}")

    actual_sha, _ = compute_sha256_streaming(md_resolved)
    existing = conn.execute(
        "SELECT sha256, page_count FROM documents WHERE doc_id = ?",
        (doc_id,),
    ).fetchone()
    if not force and existing is not None and str(existing["sha256"]) == actual_sha:
        emb_row = conn.execute(
            """
            SELECT COUNT(*) FROM chunk_embeddings e
            JOIN chunks c ON c.chunk_id = e.chunk_id
            WHERE c.doc_id = ? AND e.model_name = ?
            """,
            (doc_id, embedder.model_name),
        ).fetchone()
        chunk_row = conn.execute("SELECT COUNT(*) FROM chunks WHERE doc_id = ?", (doc_id,)).fetchone()
        if int(emb_row[0]) == int(chunk_row[0]) and int(chunk_row[0]) > 0:
            return IngestItemResult(
                doc_id=doc_id,
                pack_id=pack_id,
                kind="markdown",
                status="unchanged",
                pages_indexed=int(existing["page_count"]),
                chunks_indexed=int(chunk_row[0]),
                parser_backend="markdown",
            )

    if progress_cb is not None:
        progress_cb("Parsing sections and tables...", 35)
    raw_text = md_resolved.read_text(encoding="utf-8", errors="replace")
    detected_title, pages = _split_markdown_into_section_pages(raw_text)
    title = detected_title or fallback_title

    tables_doc_dir = corpus_root / "tables" / doc_id
    tables_doc_dir.mkdir(parents=True, exist_ok=True)
    for stale_md in tables_doc_dir.glob("page-*.md"):
        stale_md.unlink(missing_ok=True)

    chunk_rows: list[tuple[str, str, str, str, int, int, str, str, int, int, str]] = []
    fts_rows: list[tuple[str, str, str, str, str]] = []
    page_rows: list[tuple[str, int, str, str, int, int]] = []
    texts_to_embed: list[str] = []

    for p in pages:
        (tables_doc_dir / f"page-{p.page_num:04d}.md").write_text(p.markdown + "\n", encoding="utf-8")
        page_rows.append((doc_id, p.page_num, "", p.markdown, int(p.has_table), 0))
        for chunk_id, chunk_md, chunk_has_table in split_page_into_table_safe_chunks(doc_id, p):
            chunk_rows.append(
                (
                    chunk_id,
                    doc_id,
                    pack_id,
                    title,
                    p.page_num,
                    p.page_num,
                    p.section_heading,
                    chunk_md,
                    int(chunk_has_table),
                    0,
                    "",
                )
            )
            fts_rows.append((chunk_id, doc_id, title, p.section_heading, chunk_md))
            texts_to_embed.append(f"{title} — {p.section_heading}\n{chunk_md}")

    if progress_cb is not None:
        progress_cb("Building search index...", 78)
    vectors = embedder.encode(texts_to_embed) if texts_to_embed else None
    now_iso = dt.datetime.now(dt.UTC).isoformat()
    doc_rel = str(md_resolved.relative_to(corpus_root))

    with conn:
        _delete_doc_rows(conn, doc_id)
        conn.execute(
            """
            INSERT INTO documents (
                doc_id, pack_id, title, tier, category, trust_level,
                pdf_relpath, sha256, page_count, parser_backend, indexed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_id,
                pack_id,
                title,
                tier,
                category,
                trust_level,
                doc_rel,
                actual_sha,
                len(pages),
                "markdown",
                now_iso,
            ),
        )
        conn.executemany(
            """
            INSERT INTO pages (doc_id, page_num, image_relpath, markdown_text, has_table, has_diagram)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            page_rows,
        )
        conn.executemany(
            """
            INSERT INTO chunks (
                chunk_id, doc_id, pack_id, title, page_start, page_end,
                section_heading, content_markdown, has_table, has_diagram, image_relpath
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            chunk_rows,
        )
        conn.executemany(
            """
            INSERT INTO chunks_fts (chunk_id, doc_id, title, section_heading, content_markdown)
            VALUES (?, ?, ?, ?, ?)
            """,
            fts_rows,
        )
        if vectors is not None and len(chunk_rows) > 0:
            emb_rows = [
                (chunk_rows[i][0], embedder.model_name, embedder.dim, vectors[i].tobytes())
                for i in range(len(chunk_rows))
            ]
            conn.executemany(
                """
                INSERT INTO chunk_embeddings (chunk_id, model_name, dim, vector_f32)
                VALUES (?, ?, ?, ?)
                """,
                emb_rows,
            )

    return IngestItemResult(
        doc_id=doc_id,
        pack_id=pack_id,
        kind="markdown",
        status="indexed",
        pages_indexed=len(pages),
        chunks_indexed=len(chunk_rows),
        parser_backend="markdown",
    )


def _ingest_zim_catalog_entry(
    conn: sqlite3.Connection,
    *,
    corpus_root: Path,
    zim_path: Path,
    zim_id: str,
    pack_id: str,
    title: str,
    expected_sha256: str = "",
    force: bool = False,
) -> IngestItemResult:
    verify_magic_header(zim_path, zim_path.name)
    actual_sha, actual_size = compute_sha256_streaming(zim_path)
    if expected_sha256 and actual_sha != expected_sha256.lower():
        raise ValueError(
            f"Refusing to catalog ZIM {zim_id}: SHA-256 mismatch "
            f"(expected {expected_sha256}, got {actual_sha})"
        )

    existing = conn.execute(
        "SELECT sha256 FROM zim_archives WHERE zim_id = ?",
        (zim_id,),
    ).fetchone()
    if not force and existing is not None and str(existing["sha256"]) == actual_sha:
        return IngestItemResult(
            doc_id=zim_id,
            pack_id=pack_id,
            kind="zim",
            status="unchanged",
            pages_indexed=0,
            chunks_indexed=0,
        )

    zim_rel = str(zim_path.resolve().relative_to(corpus_root.resolve()))
    now_iso = dt.datetime.now(dt.UTC).isoformat()
    with conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO zim_archives (
                zim_id, pack_id, title, zim_relpath, sha256, size_bytes, indexed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (zim_id, pack_id, title, zim_rel, actual_sha, actual_size, now_iso),
        )
    return IngestItemResult(
        doc_id=zim_id,
        pack_id=pack_id,
        kind="zim",
        status="indexed",
        pages_indexed=0,
        chunks_indexed=0,
    )


def ingest_custom_file(
    corpus_root: Path,
    file_path: Path,
    *,
    embedder: Embedder,
    parser_backend: str = "poppler-xml",
    dpi: int = 200,
    force: bool = False,
    title_override: str = "",
    progress_cb: Callable[[str, int], None] | None = None,
) -> tuple[IngestItemResult, str]:
    """Incrementally index a single uploaded `.pdf`/`.md`/`.txt` inside `local_custom_pdfs/`."""
    root = corpus_root.resolve()
    custom_dir = (root / "pdfs" / CUSTOM_PACK_ID).resolve()
    target = file_path.resolve()
    if not target.is_relative_to(custom_dir) or not target.is_file():
        raise ValueError(f"Custom manual must reside inside {custom_dir}")
    ext = target.suffix.lower()
    if ext not in {".pdf", ".md", ".txt"}:
        raise ValueError("Custom manual must end in .pdf, .md, or .txt")

    rel_path = str(target.relative_to(root))
    clean_override = " ".join(title_override.strip().split())[:160]
    nice_title = clean_override or target.stem.replace("-", " ").replace("_", " ").title()
    db_path = root / "index" / "catalog.sqlite"

    with _acquire_ingest_lock(root):
        conn = ensure_catalog_schema(db_path)
        try:
            existing_rows = conn.execute(
                "SELECT doc_id, pdf_relpath, title FROM documents WHERE pack_id = ?",
                (CUSTOM_PACK_ID,),
            ).fetchall()
            used_by_others = {
                str(r["doc_id"])
                for r in existing_rows
                if str(r["pdf_relpath"]) != rel_path
            }
            doc_id = custom_doc_id_for_path(target, used_ids=used_by_others)
            if not clean_override:
                for r in existing_rows:
                    if str(r["doc_id"]) == doc_id and str(r["title"]).strip():
                        nice_title = str(r["title"]).strip()
                        break
            if ext == ".pdf":
                res = ingest_single_pdf(
                    conn,
                    corpus_root=root,
                    pdf_path=target,
                    doc_id=doc_id,
                    pack_id=CUSTOM_PACK_ID,
                    title=nice_title,
                    tier=1,
                    category="custom",
                    trust_level="user_local",
                    embedder=embedder,
                    parser_backend=parser_backend,
                    dpi=dpi,
                    force=force,
                    progress_cb=progress_cb,
                )
            else:
                res = ingest_single_markdown(
                    conn,
                    corpus_root=root,
                    md_path=target,
                    doc_id=doc_id,
                    pack_id=CUSTOM_PACK_ID,
                    fallback_title=nice_title,
                    tier=1,
                    category="custom",
                    trust_level="user_local",
                    embedder=embedder,
                    force=force,
                    progress_cb=progress_cb,
                )
            if clean_override:
                with conn:
                    conn.execute(
                        "UPDATE documents SET title = ? WHERE doc_id = ?",
                        (clean_override, doc_id),
                    )
                    conn.execute(
                        "UPDATE chunks SET title = ? WHERE doc_id = ?",
                        (clean_override, doc_id),
                    )
                    conn.execute(
                        "UPDATE chunks_fts SET title = ? WHERE doc_id = ?",
                        (clean_override, doc_id),
                    )
            title_row = conn.execute(
                "SELECT title FROM documents WHERE doc_id = ?",
                (doc_id,),
            ).fetchone()
            final_title = str(title_row["title"]) if title_row is not None else nice_title
        finally:
            finalize_readonly_safe_sqlite(conn)
    return res, final_title


def rename_custom_document(corpus_root: Path, doc_id: str, new_title: str) -> dict[str, Any]:
    """Rename a user-uploaded custom manual in `documents`, `chunks`, and `chunks_fts`."""
    safe_id = validate_safe_slug(doc_id, "doc_id")
    clean_title = " ".join(new_title.strip().split())[:160]
    if not clean_title:
        raise ValueError("Manual title cannot be empty")

    root = corpus_root.resolve()
    db_path = root / "index" / "catalog.sqlite"
    if not db_path.is_file():
        raise KeyError(f"Manual {safe_id!r} not found")

    with _acquire_ingest_lock(root):
        conn = ensure_catalog_schema(db_path)
        try:
            row = conn.execute(
                "SELECT doc_id, pack_id, title FROM documents WHERE doc_id = ?",
                (safe_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Manual {safe_id!r} not found")
            if str(row["pack_id"]) != CUSTOM_PACK_ID:
                raise PermissionError(
                    "Curated reference manuals are protected and cannot be renamed from the browser"
                )
            previous_title = str(row["title"])
            with conn:
                conn.execute(
                    "UPDATE documents SET title = ? WHERE doc_id = ?",
                    (clean_title, safe_id),
                )
                conn.execute(
                    "UPDATE chunks SET title = ? WHERE doc_id = ?",
                    (clean_title, safe_id),
                )
                conn.execute(
                    "UPDATE chunks_fts SET title = ? WHERE doc_id = ?",
                    (clean_title, safe_id),
                )
        finally:
            finalize_readonly_safe_sqlite(conn)

    return {
        "renamed": True,
        "doc_id": safe_id,
        "previous_title": previous_title,
        "title": clean_title,
    }


def catalog_custom_zim_file(
    corpus_root: Path,
    zim_path: Path,
    *,
    title: str = "",
) -> dict[str, Any]:
    """Catalog a custom `.zim` archive in `zims/local_custom_zims/` and refresh `zims/library.xml`."""
    root = corpus_root.resolve()
    zims_root = (root / "zims").resolve()
    target = zim_path.resolve()
    if not target.is_relative_to(zims_root) or not target.is_file():
        raise ValueError(f"Custom ZIM must reside inside {zims_root}")
    if target.suffix.lower() != ".zim":
        raise ValueError("Custom ZIM archive must end in .zim")

    zim_id = target.stem
    clean_title = " ".join(title.strip().split())[:160] or zim_id
    db_path = root / "index" / "catalog.sqlite"
    with _acquire_ingest_lock(root):
        conn = ensure_catalog_schema(db_path)
        try:
            res = _ingest_zim_catalog_entry(
                conn,
                corpus_root=root,
                zim_path=target,
                zim_id=zim_id,
                pack_id=CUSTOM_ZIMS_PACK_ID,
                title=clean_title,
                force=True,
            )
            lib_xml = write_kiwix_library_xml(zims_root)
        finally:
            finalize_readonly_safe_sqlite(conn)

    return {
        "zim_id": zim_id,
        "filename": target.name,
        "title": clean_title,
        "status": res.status,
        "library_xml": str(lib_xml),
    }


def delete_custom_zim_file(corpus_root: Path, zim_id: str) -> dict[str, Any]:
    """Remove a user-curated `.zim` inside `zims/local_custom_zims/` while protecting built-in packs."""
    clean_zid = zim_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,180}", clean_zid) or ".." in clean_zid:
        raise ValueError(f"Unsafe or malformed zim_id: {zim_id!r}")
    root = corpus_root.resolve()
    custom_zims_dir = (root / "zims" / CUSTOM_ZIMS_PACK_ID).resolve()
    candidate = (custom_zims_dir / f"{clean_zid}.zim").resolve()
    if not candidate.is_relative_to(custom_zims_dir):
        raise ValueError(f"Invalid zim_id: {zim_id!r}")
    if not candidate.is_file():
        # Check if it belongs to a curated pack so we return a clear 403
        for zf in (root / "zims").rglob("*.zim"):
            if zf.stem == clean_zid and not zf.resolve().is_relative_to(custom_zims_dir):
                raise PermissionError(
                    "Built-in Kiwix packs are protected and cannot be deleted from the browser"
                )
        raise KeyError(f"Custom ZIM {clean_zid!r} not found")

    db_path = root / "index" / "catalog.sqlite"
    with _acquire_ingest_lock(root):
        candidate.unlink()
        if db_path.is_file():
            conn = ensure_catalog_schema(db_path)
            try:
                with conn:
                    conn.execute(
                        "DELETE FROM zim_archives WHERE zim_id = ? AND pack_id = ?",
                        (clean_zid, CUSTOM_ZIMS_PACK_ID),
                    )
            finally:
                finalize_readonly_safe_sqlite(conn)
        write_kiwix_library_xml(root / "zims")

    return {"deleted": True, "zim_id": clean_zid}


def delete_custom_document(corpus_root: Path, doc_id: str) -> dict[str, Any]:
    """Delete a user-uploaded custom manual, its rendered assets, and its index rows.

    Curated upstream packs (`pack_id != 'local_custom_pdfs'`) are strictly protected.
    """
    safe_id = validate_safe_slug(doc_id, "doc_id")
    root = corpus_root.resolve()
    custom_dir = (root / "pdfs" / CUSTOM_PACK_ID).resolve()
    pages_root = (root / "pages").resolve()
    tables_root = (root / "tables").resolve()
    db_path = root / "index" / "catalog.sqlite"
    if not db_path.is_file():
        raise KeyError(f"Manual {safe_id!r} not found")

    with _acquire_ingest_lock(root):
        conn = ensure_catalog_schema(db_path)
        try:
            row = conn.execute(
                "SELECT doc_id, pack_id, title, pdf_relpath FROM documents WHERE doc_id = ?",
                (safe_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Manual {safe_id!r} not found")
            if str(row["pack_id"]) != CUSTOM_PACK_ID:
                raise PermissionError(
                    "Curated reference manuals are protected and cannot be deleted from the browser"
                )
            title = str(row["title"])
            pdf_rel = str(row["pdf_relpath"])

            removed_file = False
            if pdf_rel:
                src_candidate = root / pdf_rel
                if not src_candidate.is_symlink():
                    src_resolved = src_candidate.resolve()
                    if src_resolved.is_relative_to(custom_dir) and src_resolved.is_file():
                        src_resolved.unlink()
                        removed_file = True

            pages_doc_dir = (pages_root / safe_id).resolve()
            if pages_doc_dir.is_relative_to(pages_root) and pages_doc_dir.is_dir():
                shutil.rmtree(pages_doc_dir, ignore_errors=True)

            tables_doc_dir = (tables_root / safe_id).resolve()
            if tables_doc_dir.is_relative_to(tables_root) and tables_doc_dir.is_dir():
                shutil.rmtree(tables_doc_dir, ignore_errors=True)

            with conn:
                _delete_doc_rows(conn, safe_id)
        finally:
            finalize_readonly_safe_sqlite(conn)

    return {
        "deleted": True,
        "doc_id": safe_id,
        "title": title,
        "removed_file": removed_file,
    }


def ingest_corpus(
    manifest: CorpusManifest,
    corpus_root: Path,
    *,
    embedder: Embedder,
    pack_ids: list[str] | None = None,
    include_optional: bool = True,
    parser_backend: str = "auto",
    dpi: int = 200,
    force: bool = False,
) -> list[IngestItemResult]:
    """Incrementally index all present PDFs and catalog present ZIMs without rebuilding unchanged packs."""
    corpus_root = corpus_root.resolve()
    with _acquire_ingest_lock(corpus_root):
        return _ingest_corpus_locked(
            manifest,
            corpus_root,
            embedder=embedder,
            pack_ids=pack_ids,
            include_optional=include_optional,
            parser_backend=parser_backend,
            dpi=dpi,
            force=force,
        )


def _ingest_corpus_locked(
    manifest: CorpusManifest,
    corpus_root: Path,
    *,
    embedder: Embedder,
    pack_ids: list[str] | None = None,
    include_optional: bool = True,
    parser_backend: str = "auto",
    dpi: int = 200,
    force: bool = False,
) -> list[IngestItemResult]:
    db_path = corpus_root / "index" / "catalog.sqlite"
    locks = load_lockfile(corpus_root / "corpus-lock.json")
    conn = ensure_catalog_schema(db_path)
    results: list[IngestItemResult] = []

    try:
        packs: list[ManifestPack] = manifest.select_packs(
            pack_ids=pack_ids,
            include_optional=include_optional,
        )
        pdf_total = sum(
            1
            for pack in packs
            if pack.kind == "pdf"
            for art in pack.artifacts
            if (pack.target_subdir(corpus_root) / art.filename).is_file()
        )
        pdf_seen = 0
        if pdf_total > 1:
            sys.stderr.write(
                f"[stormlamp ingest] Checking {pdf_total} manuals. New ones take seconds to minutes "
                "each; you can stop and run ingest again, and finished manuals are skipped.\n"
            )
            sys.stderr.flush()
        for pack in packs:
            if pack.kind == "pdf":
                for art in pack.artifacts:
                    pdf_file = pack.target_subdir(corpus_root) / art.filename
                    if not pdf_file.is_file():
                        results.append(
                            IngestItemResult(
                                doc_id=art.doc_id,
                                pack_id=pack.id,
                                kind="pdf",
                                status="skipped_missing",
                                pages_indexed=0,
                                chunks_indexed=0,
                            )
                        )
                        continue
                    exp_sha = expected_sha256_for(art, locks)
                    doc_t0 = time.monotonic()
                    pdf_seen += 1
                    sys.stderr.write(
                        f"[stormlamp ingest] ({pdf_seen} of {pdf_total}) {art.doc_id} ({art.filename})...\n"
                    )
                    sys.stderr.flush()
                    try:
                        res = ingest_single_pdf(
                            conn,
                            corpus_root=corpus_root,
                            pdf_path=pdf_file,
                            doc_id=art.doc_id,
                            pack_id=pack.id,
                            title=art.title or art.doc_id,
                            tier=pack.tier,
                            category=art.category or pack.category,
                            trust_level=pack.trust_level,
                            embedder=embedder,
                            expected_sha256=exp_sha,
                            page_layout=art.page_layout,
                            parser_backend=parser_backend,
                            dpi=dpi,
                            force=force,
                            progress_cb=_StderrProgress(art.doc_id),
                        )
                    except Exception as exc:
                        # Record the failure and keep going so the other manuals still index.
                        sys.stderr.write(
                            f"[stormlamp ingest] ERROR: {art.doc_id} was not indexed: {exc}\n"
                        )
                        sys.stderr.flush()
                        results.append(
                            IngestItemResult(
                                doc_id=art.doc_id,
                                pack_id=pack.id,
                                kind="pdf",
                                status=f"error: {exc}",
                                pages_indexed=0,
                                chunks_indexed=0,
                            )
                        )
                        continue
                    elapsed_s = time.monotonic() - doc_t0
                    sys.stderr.write(
                        f"[stormlamp ingest] {res.doc_id}: {res.status} "
                        f"({res.pages_indexed} pages, {res.chunks_indexed} chunks, {elapsed_s:.1f}s)\n"
                    )
                    _warn_if_little_text(res)
                    sys.stderr.flush()
                    results.append(res)

            elif pack.kind == "custom_dir":
                custom_dir = pack.target_subdir(corpus_root)
                custom_dir.mkdir(parents=True, exist_ok=True)
                custom_files = [
                    p
                    for p in sorted(custom_dir.iterdir())
                    if p.is_file()
                    and p.suffix.lower() in {".pdf", ".md", ".txt"}
                    and not p.name.startswith(".")
                ]
                existing_custom_titles = {
                    str(r["doc_id"]): str(r["title"])
                    for r in conn.execute(
                        "SELECT doc_id, title FROM documents WHERE pack_id = ?",
                        (pack.id,),
                    ).fetchall()
                    if str(r["title"]).strip()
                }
                seen_custom_ids: set[str] = set()
                for doc_file in custom_files:
                    doc_id = custom_doc_id_for_path(doc_file, used_ids=seen_custom_ids)
                    seen_custom_ids.add(doc_id)
                    nice_title = existing_custom_titles.get(doc_id) or (
                        doc_file.stem.replace("-", " ").replace("_", " ").title()
                    )
                    doc_kind = "pdf" if doc_file.suffix.lower() == ".pdf" else "markdown"
                    try:
                        doc_t0 = time.monotonic()
                        sys.stderr.write(f"[stormlamp ingest] {doc_id} ({doc_file.name})...\n")
                        sys.stderr.flush()
                        if doc_kind == "pdf":
                            res = ingest_single_pdf(
                                conn,
                                corpus_root=corpus_root,
                                pdf_path=doc_file,
                                doc_id=doc_id,
                                pack_id=pack.id,
                                title=nice_title,
                                tier=pack.tier,
                                category=pack.category,
                                trust_level=pack.trust_level,
                                embedder=embedder,
                                parser_backend=parser_backend,
                                dpi=dpi,
                                force=force,
                                progress_cb=_StderrProgress(doc_id),
                            )
                        else:
                            res = ingest_single_markdown(
                                conn,
                                corpus_root=corpus_root,
                                md_path=doc_file,
                                doc_id=doc_id,
                                pack_id=pack.id,
                                fallback_title=nice_title,
                                tier=pack.tier,
                                category=pack.category,
                                trust_level=pack.trust_level,
                                embedder=embedder,
                                force=force,
                            )
                        elapsed_s = time.monotonic() - doc_t0
                        sys.stderr.write(
                            f"[stormlamp ingest] {res.doc_id}: {res.status} "
                            f"({res.pages_indexed} pages, {res.chunks_indexed} chunks, {elapsed_s:.1f}s)\n"
                        )
                        if doc_kind == "pdf":
                            _warn_if_little_text(res)
                        sys.stderr.flush()
                    except Exception as exc:
                        sys.stderr.write(
                            f"[stormlamp ingest] ERROR: {doc_id} was not indexed: {exc}\n"
                        )
                        sys.stderr.flush()
                        res = IngestItemResult(
                            doc_id=doc_id,
                            pack_id=pack.id,
                            kind=doc_kind,
                            status=f"error: {exc}",
                            pages_indexed=0,
                            chunks_indexed=0,
                        )
                    results.append(res)

                # Prune removed custom_dir documents so deleted files do not linger in search
                existing_custom = [
                    str(r["doc_id"])
                    for r in conn.execute(
                        "SELECT doc_id FROM documents WHERE pack_id = ?",
                        (pack.id,),
                    ).fetchall()
                ]
                stale_ids = [did for did in existing_custom if did not in seen_custom_ids]
                if stale_ids:
                    with conn:
                        for did in stale_ids:
                            _delete_doc_rows(conn, did)

            elif pack.kind == "zim":
                for art in pack.artifacts:
                    zim_file = pack.target_subdir(corpus_root) / art.filename
                    if not zim_file.is_file():
                        results.append(
                            IngestItemResult(
                                doc_id=art.doc_id,
                                pack_id=pack.id,
                                kind="zim",
                                status="skipped_missing",
                                pages_indexed=0,
                                chunks_indexed=0,
                            )
                        )
                        continue
                    exp_sha = expected_sha256_for(art, locks)
                    res = _ingest_zim_catalog_entry(
                        conn,
                        corpus_root=corpus_root,
                        zim_path=zim_file,
                        zim_id=zim_file.stem,
                        pack_id=pack.id,
                        title=art.title or art.doc_id,
                        expected_sha256=exp_sha,
                        force=force,
                    )
                    results.append(res)

        write_kiwix_library_xml(corpus_root / "zims")
    finally:
        finalize_readonly_safe_sqlite(conn)

    return results
