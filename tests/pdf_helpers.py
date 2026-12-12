"""Pure-Python deterministic PDF 1.4 builder for table, column, and diagram tests."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from stormlamp.config import repo_root
from stormlamp.manifest import load_manifest


def write_fixture_manifest(corpus_root: Path) -> Path:
    # Keep the real integrity checks for generated PDFs, including CLI and server tests.
    source = repo_root() / "manifest.toml"
    text = source.read_text(encoding="utf-8")
    for pack in load_manifest(source).select_packs(kinds={"pdf"}):
        for artifact in pack.artifacts:
            pdf = pack.target_subdir(corpus_root) / artifact.filename
            if pdf.is_file():
                digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
                assert artifact.sha256 and text.count(artifact.sha256) == 1
                text = text.replace(artifact.sha256, digest)
    fixture_manifest = corpus_root / "manifest.toml"
    fixture_manifest.write_text(text, encoding="utf-8")
    return fixture_manifest


@dataclass(frozen=True, slots=True)
class PdfTextItem:
    x: float
    y: float  # PDF bottom-left origin (792 = top of US Letter)
    text: str
    size: float = 11.0
    bold: bool = False


@dataclass(frozen=True, slots=True)
class PdfPageSpec:
    items: list[PdfTextItem]
    draw_diagram_box: bool = False
    width: float = 612.0
    height: float = 792.0


def _escape_pdf_str(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_real_pdf(path: Path, pages: list[PdfPageSpec]) -> Path:
    """Build a valid multi-page PDF 1.4 file with exact text coordinates & optional vector box."""
    path.parent.mkdir(parents=True, exist_ok=True)
    objects: list[bytes] = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    font_reg_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    font_bold_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
    pages_root_placeholder_idx = add_obj(b"")

    page_obj_ids: list[int] = []
    for spec in pages:
        ops: list[str] = []
        if spec.draw_diagram_box:
            ops.append("1.5 w 72 520 220 90 re S 90 540 m 270 595 l S")
        for item in spec.items:
            font_tag = "/F2" if item.bold else "/F1"
            escaped = _escape_pdf_str(item.text)
            ops.append(
                f"BT {font_tag} {item.size:.1f} Tf 1 0 0 1 {item.x:.1f} {item.y:.1f} Tm ({escaped}) Tj ET"
            )
        stream_bytes = ("\n".join(ops) + "\n").encode("latin-1", errors="replace")
        content_id = add_obj(
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii") + stream_bytes + b"endstream"
        )
        page_dict = (
            f"<< /Type /Page /Parent {pages_root_placeholder_idx} 0 R "
            f"/MediaBox [0 0 {spec.width:.0f} {spec.height:.0f}] "
            f"/Resources << /Font << /F1 {font_reg_id} 0 R /F2 {font_bold_id} 0 R >> >> "
            f"/Contents {content_id} 0 R >>"
        ).encode("ascii")
        page_obj_ids.append(add_obj(page_dict))

    kids_str = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects[pages_root_placeholder_idx - 1] = (
        f"<< /Type /Pages /Kids [{kids_str}] /Count {len(page_obj_ids)} >>".encode("ascii")
    )
    catalog_id = add_obj(f"<< /Type /Catalog /Pages {pages_root_placeholder_idx} 0 R >>".encode("ascii"))

    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for obj_num, body in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{obj_num} 0 obj\n".encode("ascii"))
        buf.extend(body)
        buf.extend(b"\nendobj\n")

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    path.write_bytes(bytes(buf))
    return path
