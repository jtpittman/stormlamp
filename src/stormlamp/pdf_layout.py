"""Layout- and table-preserving PDF extraction + 150-200 DPI WebP page rendering.

Why this module exists:
Plain-text `pdftotext` sharding destroys obstetric/trauma hand-placement diagrams and
scrambles multi-column pediatric `mg/kg` drug tables and USDA pressure-canning altitude/PSI
tables. We support IBM `docling` as the primary structured extractor when installed offline,
and provide a deterministic coordinate-clustering Poppler XML (`pdftohtml -xml`) extractor
that reconstructs multi-column Markdown pipe tables, respects two-column prose gutters, and
pairs every page with a rendered `.webp` image.
"""

from __future__ import annotations

import concurrent.futures
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from stormlamp.manifest import PageBands, PageLayout

INVALID_XML_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
DIAGRAM_CAPTION_RE = re.compile(
    r"\b(fig(?:ure)?\.?\s*\d*|diagram|maneuver|flowchart|action\s+plan|illustration|hand\s+position)\b",
    re.IGNORECASE,
)
NUMERIC_UNIT_RE = re.compile(
    r"(\b\d+(?:\.\d+)?\s*(?:mg|mcg|g|kg|ml|l|iu|psi|ft|m|min|hr|hrs|drops|tsp|%)\b|\b\d+\s*-\s*\d+\b)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class TextSpan:
    top: float
    left: float
    width: float
    height: float
    text: str
    is_bold: bool = False
    # Whether the PDF text run began or ended with whitespace before `text` was normalized.
    space_before: bool = False
    space_after: bool = False

    @property
    def right(self) -> float:
        return self.left + self.width


@dataclass(frozen=True, slots=True)
class ParsedPage:
    page_num: int
    markdown: str
    has_table: bool
    has_diagram: bool
    section_heading: str
    image_relpath: str = ""


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    parser_backend: str
    page_count: int
    pages: list[ParsedPage]


def _normalize_ws(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def _escape_pipe(cell: str) -> str:
    return _normalize_ws(cell).replace("|", r"\|")


def _cluster_visual_rows(spans: list[TextSpan]) -> list[list[TextSpan]]:
    """Group coordinate spans into horizontal visual rows and merge tiny kerning splits."""
    if not spans:
        return []
    ordered = sorted(spans, key=lambda s: (s.top, s.left))
    raw_rows: list[list[TextSpan]] = []
    for sp in ordered:
        placed = False
        for row in reversed(raw_rows[-4:]):
            avg_top = sum(item.top for item in row) / len(row)
            avg_h = max(8.0, sum(item.height for item in row) / len(row))
            if abs(sp.top - avg_top) <= max(4.5, 0.48 * avg_h):
                row.append(sp)
                placed = True
                break
        if not placed:
            raw_rows.append([sp])

    merged_rows: list[list[TextSpan]] = []
    for row in raw_rows:
        row_sorted = sorted(row, key=lambda s: s.left)
        merged: list[TextSpan] = []
        for sp in row_sorted:
            if not merged:
                merged.append(sp)
                continue
            prev = merged[-1]
            gap = sp.left - prev.right
            merge_thresh = max(6.5, 0.42 * max(prev.height, sp.height, 10.0))
            if gap <= merge_thresh:
                # A near-zero gap is one word split by kerning ("disorder" + "s."), unless the
                # PDF put whitespace at the boundary ("to " + italic "A Book for Midwives").
                kerning_split = gap <= 1.2 and not (prev.space_after or sp.space_before)
                joiner = (
                    ""
                    if (
                        kerning_split
                        or prev.text.endswith("-")
                        or sp.text.startswith((",", ".", ":", ";", ")"))
                    )
                    else " "
                )
                merged[-1] = TextSpan(
                    top=min(prev.top, sp.top),
                    left=prev.left,
                    width=max(prev.right, sp.right) - prev.left,
                    height=max(prev.height, sp.height),
                    text=f"{prev.text}{joiner}{sp.text}",
                    is_bold=prev.is_bold or sp.is_bold,
                    space_before=prev.space_before,
                    space_after=sp.space_after,
                )
            else:
                merged.append(sp)
        merged_rows.append(merged)

    merged_rows.sort(key=lambda r: min(item.top for item in r))
    return merged_rows


def _has_two_column_gutter(
    rows: list[list[TextSpan]],
    page_width: float,
    page_height: float,
) -> bool:
    """Detect two-column pages (pure prose OR mixed table + prose columns) via center gutter."""
    if len(rows) < 5 or page_width <= 0:
        return False
    mid = page_width * 0.5
    body_min_y = page_height * 0.06 if page_height > 0 else 0.0
    body_max_y = page_height * 0.90 if page_height > 0 else float("inf")

    left_rows = 0
    right_rows = 0
    gutter_crossings = 0
    wide_half_prose_spans = 0

    for row in rows:
        row_top = min(sp.top for sp in row)
        if row_top < body_min_y or row_top > body_max_y:
            continue
        # Ignore full-width centered/banner headings spanning across both columns
        if len(row) == 1 and row[0].left < mid * 0.85 and row[0].right > mid * 1.15:
            continue

        has_left = False
        has_right = False
        for sp in row:
            if sp.left < mid * 0.95 and sp.right > mid * 1.05:
                gutter_crossings += 1
            elif sp.right <= mid * 1.05:
                has_left = True
                if sp.width >= page_width * 0.28 and len(sp.text) >= 24:
                    wide_half_prose_spans += 1
            elif sp.left >= mid * 0.94:
                has_right = True
                if sp.width >= page_width * 0.28 and len(sp.text) >= 24:
                    wide_half_prose_spans += 1

        if has_left:
            left_rows += 1
        if has_right:
            right_rows += 1

    return gutter_crossings == 0 and left_rows >= 3 and right_rows >= 3 and wide_half_prose_spans >= 3


def _cluster_column_anchors(table_rows: list[list[TextSpan]], tolerance: float = 28.0) -> list[float]:
    """Cluster cell left-x coordinates into table column anchors without merging same-row cells."""
    min_intra_gap = float("inf")
    for row in table_rows:
        if len(row) >= 2:
            for idx in range(len(row) - 1):
                diff = row[idx + 1].left - row[idx].left
                if diff > 1.0 and diff < min_intra_gap:
                    min_intra_gap = diff

    eff_tol = min(tolerance, max(6.0, 0.46 * min_intra_gap)) if min_intra_gap < float("inf") else tolerance

    anchors: list[list[float]] = []
    all_lefts = sorted(cell.left for row in table_rows for cell in row)
    for x in all_lefts:
        if not anchors or abs(x - (sum(anchors[-1]) / len(anchors[-1]))) > eff_tol:
            anchors.append([x])
        else:
            anchors[-1].append(x)
    return [sum(cluster) / len(cluster) for cluster in anchors]


def _render_markdown_table(table_rows: list[list[TextSpan]]) -> str:
    anchors = _cluster_column_anchors(table_rows)
    if len(anchors) < 2:
        return "\n".join(" ".join(c.text for c in r) for r in table_rows)

    grid: list[list[str]] = []
    for row in table_rows:
        slots = [""] * len(anchors)
        for cell in row:
            best_idx = min(range(len(anchors)), key=lambda idx: abs(cell.left - anchors[idx]))
            escaped = _escape_pipe(cell.text)
            slots[best_idx] = f"{slots[best_idx]} {escaped}".strip() if slots[best_idx] else escaped
        grid.append(slots)

    # Drop completely empty columns if any anchor was spurious
    keep_cols = [c for c in range(len(anchors)) if any(r[c] for r in grid)]
    if len(keep_cols) < 2:
        return "\n".join(" ".join(c.text for c in r) for r in table_rows)

    filtered = [[r[c] for c in keep_cols] for r in grid]
    header = filtered[0]
    sep = ["---"] * len(keep_cols)
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(sep) + " |",
    ]
    for body_row in filtered[1:]:
        lines.append("| " + " | ".join(body_row) + " |")
    return "\n".join(lines)


def _row_looks_tabular(row: list[TextSpan], page_width: float) -> bool:
    if len(row) >= 3:
        return True
    if len(row) == 2:
        left_c, right_c = row[0], row[1]
        if left_c.text in {"●", "○", "•"}:
            return False
        gap = right_c.left - left_c.right
        if gap < 12.0:
            return False
        combined_text = f"{left_c.text} {right_c.text}"
        narrow_cells = left_c.width < page_width * 0.42 and right_c.width < page_width * 0.45
        if NUMERIC_UNIT_RE.search(combined_text) or (narrow_cells and len(combined_text) < 95):
            return True
    return False


def _is_wrapped_table_continuation(
    prev_row: list[TextSpan],
    cand_row: list[TextSpan],
    col_width: float,
    median_h: float,
) -> bool:
    """Return True if `cand_row` is a narrow wrapped cell line belonging to `prev_row`."""
    if not cand_row or len(cand_row) > 2:
        return False
    prev_bottom = max(sp.top + sp.height for sp in prev_row)
    cand_top = min(sp.top for sp in cand_row)
    if cand_top - prev_bottom > max(16.0, median_h * 1.6):
        return False
    if any(sp.width >= col_width * 0.55 for sp in cand_row):
        return False
    line_txt = _normalize_ws(" ".join(sp.text for sp in cand_row))
    if not line_txt or len(line_txt) > 55:
        return False
    return not (cand_row[0].is_bold and line_txt.isupper() and len(line_txt) >= 12)


def _merge_continuation_into_row(
    base_row: list[TextSpan],
    cont_row: list[TextSpan],
) -> list[TextSpan]:
    updated = list(base_row)
    for sp in cont_row:
        best_idx = min(range(len(updated)), key=lambda i: abs(sp.left - updated[i].left))
        if abs(sp.left - updated[best_idx].left) <= 32.0:
            prev = updated[best_idx]
            updated[best_idx] = TextSpan(
                top=prev.top,
                left=min(prev.left, sp.left),
                width=max(prev.right, sp.right) - min(prev.left, sp.left),
                height=max(prev.top + prev.height, sp.top + sp.height) - prev.top,
                text=f"{prev.text} {sp.text}",
                is_bold=prev.is_bold,
            )
        else:
            updated.append(sp)
    updated.sort(key=lambda s: s.left)
    return updated


def _reconstruct_single_column_blocks(
    rows: list[list[TextSpan]],
    col_width: float,
    median_h: float,
) -> tuple[list[str], bool]:
    """Segment one column's visual rows into headings, prose lines, and intact Markdown tables."""
    out_blocks: list[str] = []
    has_table = False
    idx = 0
    while idx < len(rows):
        if _row_looks_tabular(rows[idx], col_width):
            collected: list[list[TextSpan]] = [rows[idx]]
            j = idx + 1
            while j < len(rows):
                if _row_looks_tabular(rows[j], col_width):
                    collected.append(rows[j])
                    j += 1
                elif (
                    _is_wrapped_table_continuation(collected[-1], rows[j], col_width, median_h)
                    and j + 1 < len(rows)
                    and _row_looks_tabular(rows[j + 1], col_width)
                ):
                    collected[-1] = _merge_continuation_into_row(collected[-1], rows[j])
                    j += 1
                else:
                    break
            if len(collected) >= 2:
                table_md = _render_markdown_table(collected)
                if table_md.startswith("| "):
                    has_table = True
                out_blocks.append(table_md)
                idx = j
                continue

        row = rows[idx]
        line_txt = _normalize_ws(" ".join(sp.text for sp in row))
        if line_txt:
            max_h = max(sp.height for sp in row)
            if len(row) == 1 and len(line_txt) <= 110 and (max_h >= median_h * 1.18 or row[0].is_bold):
                out_blocks.append(f"## {line_txt}")
            else:
                out_blocks.append(line_txt)
        idx += 1

    return out_blocks, has_table


def _grid_table(columns: list[list[TextSpan]], dividers: list[float]) -> str:
    """Join wrapped lines within each cell before emitting the complete table."""
    cells: list[list[list[TextSpan]]] = [[[] for _ in columns] for _ in range(len(dividers) + 1)]
    for i, column in enumerate(columns):
        for span in column:
            cells[bisect_right(dividers, span.top + span.height / 2)][i].append(span)
    lines: list[str] = []
    for row in cells:
        values = [
            _escape_pipe(" ".join(s.text for s in sorted(cell, key=lambda s: (s.top, s.left))))
            for cell in row
        ]
        if not values[0] or (not lines and not all(values)):
            raise ValueError("Missing table label or header. Check the pinned PDF layout.")
        lines.append("| " + " | ".join(values) + " |")
    lines.insert(1, "| " + " | ".join(["---"] * len(columns)) + " |")
    return "\n".join(lines)


def reconstruct_page_markdown(
    spans: list[TextSpan],
    page_width: float,
    page_height: float,
    bands: PageBands = (),
    table_rows: PageBands = (),
) -> tuple[str, bool, str]:
    """Convert coordinate spans on one page into structured Markdown + (has_table, heading)."""
    rows = _cluster_visual_rows(spans)
    if not rows:
        return "", False, ""

    # Identify first prominent heading on the page
    heading = ""
    heights = sorted(sp.height for r in rows for sp in r)
    median_h = heights[len(heights) // 2] if heights else 11.0
    for row in rows[:4]:
        line_text = _normalize_ws(" ".join(sp.text for sp in row))
        if not line_text:
            continue
        max_h = max(sp.height for sp in row)
        any_bold = any(sp.is_bold for sp in row)
        if (
            len(row) == 1
            and len(line_text) <= 110
            and not line_text[0].islower()
            and not line_text.endswith(",")
            and (max_h >= median_h * 1.15 or any_bold)
        ):
            heading = line_text
            break

    # A fact sheet can change columns partway down the page. Split before
    # merging text runs, keeping a full-width table in its own band.
    if bands:
        remaining = list(spans)
        blocks: list[str] = []
        has_table = False
        for index, (bottom, *starts) in enumerate(bands):
            starts = starts or [0.0]
            edges = [page_width * x / 100 for x in sorted(starts)] + [page_width]
            cuts = edges[1:-1]
            columns: list[list[TextSpan]] = [[] for _ in edges[1:]]
            below: list[TextSpan] = []
            for sp in remaining:
                if bottom < 100 and sp.top + sp.height / 2 >= page_height * bottom / 100:
                    below.append(sp)
                else:
                    columns[bisect_right(cuts, sp.left + sp.width / 2)].append(sp)
            remaining = below
            if table_rows and table_rows[index]:
                blocks.append(_grid_table(columns, [page_height * y / 100 for y in table_rows[index]]))
                has_table = True
                continue
            for start in starts:
                i = bisect_right(cuts, page_width * start / 100)
                parts, table = _reconstruct_single_column_blocks(
                    _cluster_visual_rows(columns[i]), edges[i + 1] - edges[i], median_h
                )
                blocks.extend(parts)
                has_table |= table
        return "\n\n".join(blocks), has_table, heading

    # Handle two-column pages (both pure prose and mixed table + prose columns) without interleaving
    if _has_two_column_gutter(rows, page_width, page_height):
        mid = page_width * 0.5
        body_max_y = page_height * 0.90 if page_height > 0 else float("inf")
        top_spanning: list[str] = []
        bottom_spanning: list[str] = []
        left_col: list[TextSpan] = []
        right_col: list[TextSpan] = []
        for row in rows:
            row_top = min(sp.top for sp in row)
            if row_top > body_max_y and any(sp.left < mid * 0.95 and sp.right > mid * 1.05 for sp in row):
                bottom_spanning.append(_normalize_ws(" ".join(sp.text for sp in row)))
            elif len(row) == 1 and row[0].left < mid * 0.85 and row[0].right > mid * 1.15:
                txt = _normalize_ws(row[0].text)
                if row[0].height >= median_h * 1.15 or row[0].is_bold:
                    top_spanning.append(f"## {txt}")
                else:
                    top_spanning.append(txt)
            else:
                for sp in row:
                    center_x = sp.left + sp.width * 0.5
                    if center_x < mid:
                        left_col.append(sp)
                    else:
                        right_col.append(sp)
        left_blocks, left_tbl = _reconstruct_single_column_blocks(
            _cluster_visual_rows(left_col),
            mid,
            median_h,
        )
        right_blocks, right_tbl = _reconstruct_single_column_blocks(
            _cluster_visual_rows(right_col),
            page_width - mid,
            median_h,
        )
        all_blocks = [*top_spanning, *left_blocks, *right_blocks, *bottom_spanning]
        return "\n\n".join(b for b in all_blocks if b.strip()), (left_tbl or right_tbl), heading

    out_blocks, has_table = _reconstruct_single_column_blocks(rows, page_width, median_h)
    return "\n\n".join(out_blocks), has_table, heading


# Poppler runs one page range at a time so a slow manual shows progress and cannot hit a
# whole-document time limit. Internet Archive scans store each page as full-page JPEG 2000
# layers that take about 5 CPU-seconds to decode per page on a desktop core.
POPPLER_BATCH_PAGES = 8
POPPLER_MAX_WORKERS = 8
POPPLER_SECONDS_PER_PAGE = 120

# (stage, pages_done, pages_total); stage is "images", "text", or "render".
PageProgress = Callable[[str, int, int], None]


def _batch_timeout_seconds(page_span: int) -> int:
    return max(600, POPPLER_SECONDS_PER_PAGE * page_span)


def _page_ranges(page_count: int, batch_pages: int) -> list[tuple[int, int]]:
    step = max(1, batch_pages)
    return [(first, min(page_count, first + step - 1)) for first in range(1, page_count + 1, step)]


def _poppler_workers(batch_count: int) -> int:
    return max(1, min(POPPLER_MAX_WORKERS, batch_count, os.cpu_count() or 1))


def pdf_page_count(pdf_path: Path) -> int:
    """Return the page count reported by Poppler `pdfinfo`."""
    pdfinfo_bin = shutil.which("pdfinfo")
    if not pdfinfo_bin:
        raise RuntimeError("Poppler `pdfinfo` binary is required to count PDF pages")
    try:
        proc = subprocess.run(
            [pdfinfo_bin, str(pdf_path)],
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"pdfinfo did not finish within 300 s on {pdf_path.name}") from exc
    match = re.search(r"^Pages:\s+(\d+)", proc.stdout, re.MULTILINE)
    if proc.returncode != 0 or match is None:
        raise RuntimeError(
            f"pdfinfo could not read {pdf_path.name} (rc={proc.returncode}): {proc.stderr.strip()}"
        )
    return int(match.group(1))


def _run_poppler_range(cmd: list[str], pdf_name: str, first_page: int, last_page: int) -> str:
    """Run one page-ranged Poppler command; raise an actionable error on failure or timeout."""
    limit = _batch_timeout_seconds(last_page - first_page + 1)
    tool = Path(cmd[0]).name
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=limit)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"{tool} did not finish pages {first_page}-{last_page} of {pdf_name} within {limit} s"
        ) from exc
    if proc.returncode != 0:
        raise RuntimeError(
            f"{tool} failed on pages {first_page}-{last_page} of {pdf_name} "
            f"(rc={proc.returncode}): {proc.stderr.strip()}"
        )
    return proc.stdout


def _embedded_image_pages(
    pdf_path: Path,
    page_count: int | None = None,
    progress: PageProgress | None = None,
) -> set[int]:
    """Return 1-based page numbers containing embedded raster images via `pdfimages -list`.

    This only sets the `has_diagram` hint, so a page range that fails or runs out of time is
    reported on stderr and skipped instead of failing the whole manual.
    """
    pdfimages_bin = shutil.which("pdfimages")
    if not pdfimages_bin:
        return set()
    total = page_count if page_count is not None else pdf_page_count(pdf_path)
    ranges = _page_ranges(total, POPPLER_BATCH_PAGES)

    def list_range(first_page: int, last_page: int) -> set[int]:
        try:
            stdout = _run_poppler_range(
                [pdfimages_bin, "-list", "-f", str(first_page), "-l", str(last_page), str(pdf_path)],
                pdf_path.name,
                first_page,
                last_page,
            )
        except RuntimeError as exc:
            sys.stderr.write(f"[stormlamp ingest] WARN: skipped the image check: {exc}\n")
            sys.stderr.flush()
            return set()
        found: set[int] = set()
        for line in stdout.splitlines()[2:]:
            parts = line.split()
            if parts and parts[0].isdigit():
                found.add(int(parts[0]))
        return found

    pages: set[int] = set()
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=_poppler_workers(len(ranges))) as pool:
        futures = {pool.submit(list_range, f_p, l_p): (f_p, l_p) for f_p, l_p in ranges}
        for fut in concurrent.futures.as_completed(futures):
            f_p, l_p = futures[fut]
            pages.update(fut.result())
            done += l_p - f_p + 1
            if progress is not None:
                progress("images", done, total)
    return pages


def _pdftohtml_xml_range(
    pdftohtml_bin: str, pdf_path: Path, first_page: int, last_page: int
) -> ET.Element:
    with tempfile.TemporaryDirectory(prefix="stormlamp-xml-") as tmpdir:
        xml_out = Path(tmpdir) / "layout.xml"
        _run_poppler_range(
            [
                pdftohtml_bin,
                "-xml",
                "-i",
                "-nodrm",
                "-q",
                "-f",
                str(first_page),
                "-l",
                str(last_page),
                str(pdf_path),
                str(xml_out),
            ],
            pdf_path.name,
            first_page,
            last_page,
        )
        if not xml_out.is_file():
            raise RuntimeError(
                f"pdftohtml wrote no XML for pages {first_page}-{last_page} of {pdf_path.name}"
            )
        xml_raw = xml_out.read_text(encoding="utf-8", errors="replace")
    return ET.fromstring(INVALID_XML_CHARS_RE.sub("", xml_raw))


def parse_pdf_poppler_xml(
    pdf_path: Path,
    progress: PageProgress | None = None,
    *,
    page_layout: dict[int, PageLayout] | None = None,
) -> ParsedDocument:
    """Coordinate-aware PDF parser using Poppler `pdftohtml -xml` (never plain `pdftotext`)."""
    pdftohtml_bin = shutil.which("pdftohtml")
    if not pdftohtml_bin:
        raise RuntimeError("Poppler `pdftohtml` binary is required for coordinate PDF parsing")

    total = pdf_page_count(pdf_path)
    raster_pages = _embedded_image_pages(pdf_path, total, progress)

    # Font ids restart in every pdftohtml run, so bold fonts are resolved per page range.
    ranges = _page_ranges(total, POPPLER_BATCH_PAGES)
    roots: list[ET.Element] = []
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=_poppler_workers(len(ranges))) as pool:
        futures = [
            pool.submit(_pdftohtml_xml_range, pdftohtml_bin, pdf_path, f_p, l_p)
            for f_p, l_p in ranges
        ]
        for (f_p, l_p), fut in zip(ranges, futures, strict=True):
            roots.append(fut.result())
            done += l_p - f_p + 1
            if progress is not None:
                progress("text", done, total)

    parsed_pages: list[ParsedPage] = []
    last_heading = ""
    for root in roots:
        bold_fonts: set[str] = set()
        for fspec in root.findall(".//fontspec"):
            fid = fspec.attrib.get("id", "")
            family = fspec.attrib.get("family", "").lower()
            if "bold" in family or "black" in family:
                bold_fonts.add(fid)

        for page_elem in root.findall("page"):
            pnum = int(page_elem.attrib.get("number", len(parsed_pages) + 1))
            pwidth = float(page_elem.attrib.get("width", "612"))
            pheight = float(page_elem.attrib.get("height", "792"))

            spans: list[TextSpan] = []
            for txt_elem in page_elem.findall("text"):
                raw_text = "".join(txt_elem.itertext())
                full_text = _normalize_ws(raw_text)
                if not full_text:
                    continue
                font_id = txt_elem.attrib.get("font", "")
                has_bold_tag = txt_elem.find("b") is not None or font_id in bold_fonts
                spans.append(
                    TextSpan(
                        top=float(txt_elem.attrib.get("top", "0")),
                        left=float(txt_elem.attrib.get("left", "0")),
                        width=float(txt_elem.attrib.get("width", "0")),
                        height=float(txt_elem.attrib.get("height", "10")),
                        text=full_text,
                        is_bold=has_bold_tag,
                        space_before=raw_text[:1].isspace(),
                        space_after=raw_text[-1:].isspace(),
                    )
                )

            layout = page_layout.get(pnum) if page_layout else None
            bands = layout.bands if layout else ()
            # Flattening a diagram can move a denominator onto a separate line.
            # Keep a reference at its location and preserve the full original scan.
            if layout and layout.scan_only:
                x1, y1, x2, y2 = layout.scan_only
                left, right = pwidth * x1 / 100, pwidth * x2 / 100
                top, bottom = pheight * y1 / 100, pheight * y2 / 100
                spans = [
                    sp for sp in spans
                    if not (
                        left <= sp.left + sp.width / 2 < right
                        and top <= sp.top + sp.height / 2 < bottom
                    )
                ]
                note = layout.scan_label or "See diagram on the original page."
                spans.append(TextSpan(top, left, right - left, 10, f"[{note}]"))
            markdown, has_table, heading = reconstruct_page_markdown(
                spans, pwidth, pheight, bands, layout.table_rows if layout else ()
            )
            if heading:
                last_heading = heading
            elif last_heading:
                heading = last_heading
            else:
                for line in markdown.splitlines():
                    cand = line.lstrip("#").strip()
                    if cand and len(cand) <= 90 and not cand[0].islower():
                        heading = cand
                        break
            has_xml_image = page_elem.find("image") is not None
            has_diagram = (
                pnum in raster_pages
                or has_xml_image
                or bool(layout and layout.scan_only)
                or bool(DIAGRAM_CAPTION_RE.search(markdown))
            )
            parsed_pages.append(
                ParsedPage(
                    page_num=pnum,
                    markdown=markdown,
                    has_table=has_table,
                    has_diagram=has_diagram,
                    section_heading=heading,
                )
            )

    return ParsedDocument(
        parser_backend="poppler-xml",
        page_count=len(parsed_pages),
        pages=parsed_pages,
    )


def parse_pdf_docling(pdf_path: Path, progress: PageProgress | None = None) -> ParsedDocument:
    """Offline-strict IBM Docling table-and-layout extractor when `docling` is installed."""
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    pipeline_opts = PdfPipelineOptions(do_table_structure=True, do_ocr=False)
    converter = DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_opts)}
    )
    conv_res = converter.convert(str(pdf_path))
    doc = conv_res.document

    page_numbers = sorted(doc.pages.keys()) if getattr(doc, "pages", None) else [1]
    raster_pages = _embedded_image_pages(pdf_path, progress=progress)
    parsed_pages: list[ParsedPage] = []

    for pnum in page_numbers:
        md = unicodedata.normalize("NFKC", doc.export_to_markdown(page_no=pnum)).strip()
        has_table = "| ---" in md or "|---" in md
        has_diagram = pnum in raster_pages or "<!-- image -->" in md or bool(DIAGRAM_CAPTION_RE.search(md))
        first_heading = ""
        for line in md.splitlines():
            stripped = line.lstrip("#").strip()
            if stripped:
                first_heading = stripped[:90]
                break
        parsed_pages.append(
            ParsedPage(
                page_num=int(pnum),
                markdown=md,
                has_table=has_table,
                has_diagram=has_diagram,
                section_heading=first_heading,
            )
        )

    return ParsedDocument(
        parser_backend="docling",
        page_count=len(parsed_pages),
        pages=parsed_pages,
    )


def parse_pdf_document(
    pdf_path: Path,
    backend: str = "auto",
    progress: PageProgress | None = None,
    *,
    page_layout: dict[int, PageLayout] | None = None,
) -> ParsedDocument:
    """Parse PDF with requested backend ('auto', 'docling', or 'poppler-xml')."""
    if backend not in {"auto", "docling", "poppler-xml"}:
        raise ValueError(f"Unsupported PDF parser backend {backend!r}")
    if backend == "docling" and not page_layout:
        return parse_pdf_docling(pdf_path, progress)
    if backend == "auto" and not page_layout:
        try:
            import docling  # noqa: F401

            return parse_pdf_docling(pdf_path, progress)
        except ImportError:
            pass
    return parse_pdf_poppler_xml(pdf_path, progress, page_layout=page_layout)


def _render_webp_batch(
    pdftoppm_bin: str,
    pdf_path: Path,
    output_dir: Path,
    corpus_resolved: Path,
    *,
    dpi: int,
    webp_quality: int,
    first_page: int,
    last_page: int,
) -> dict[int, str]:
    batch_map: dict[int, str] = {}
    with tempfile.TemporaryDirectory(prefix="stormlamp-ppm-") as tmpdir:
        prefix = Path(tmpdir) / "page"
        _run_poppler_range(
            [
                pdftoppm_bin,
                "-png",
                "-r",
                str(dpi),
                "-f",
                str(first_page),
                "-l",
                str(last_page),
                str(pdf_path),
                str(prefix),
            ],
            pdf_path.name,
            first_page,
            last_page,
        )

        for png_file in sorted(Path(tmpdir).glob("page-*.png")):
            # Poppler names outputs page-1.png / page-01.png / page-001.png
            suffix_num = png_file.stem.rsplit("-", 1)[-1]
            if not suffix_num.isdigit():
                continue
            page_num = int(suffix_num)
            webp_file = output_dir / f"page-{page_num:04d}.webp"
            with Image.open(png_file) as im:
                im.save(webp_file, format="WEBP", quality=webp_quality, method=4)
            batch_map[page_num] = str(webp_file.resolve().relative_to(corpus_resolved))
    return batch_map


def render_pdf_pages_webp(
    pdf_path: Path,
    output_dir: Path,
    *,
    corpus_root: Path,
    dpi: int = 200,
    webp_quality: int = 82,
    page_count: int | None = None,
    batch_size: int = POPPLER_BATCH_PAGES,
    progress: PageProgress | None = None,
) -> dict[int, str]:
    """Render every PDF page at 150-200 DPI into WebP images and return {page_num: relpath}."""
    pdftoppm_bin = shutil.which("pdftoppm")
    if not pdftoppm_bin:
        raise RuntimeError("Poppler `pdftoppm` binary is required to render page diagrams")

    output_dir.mkdir(parents=True, exist_ok=True)
    corpus_resolved = corpus_root.resolve()
    total = page_count if page_count is not None else pdf_page_count(pdf_path)
    ranges = _page_ranges(total, batch_size)

    rel_map: dict[int, str] = {}
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=_poppler_workers(len(ranges))) as pool:
        futures = {
            pool.submit(
                _render_webp_batch,
                pdftoppm_bin,
                pdf_path,
                output_dir,
                corpus_resolved,
                dpi=dpi,
                webp_quality=webp_quality,
                first_page=f_p,
                last_page=l_p,
            ): (f_p, l_p)
            for f_p, l_p in ranges
        }
        for fut in concurrent.futures.as_completed(futures):
            f_p, l_p = futures[fut]
            rel_map.update(fut.result())
            done += l_p - f_p + 1
            if progress is not None:
                progress("render", done, total)
    return rel_map
