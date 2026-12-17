"""Tests for table-preserving PDF parsing, 200-DPI WebP rendering, and additive ingestion."""

from __future__ import annotations

import sqlite3
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pdf_helpers import PdfPageSpec, PdfTextItem, write_fixture_manifest, write_real_pdf
from PIL import Image

from stormlamp import pdf_layout
from stormlamp.config import repo_root
from stormlamp.ingest import (
    IngestItemResult,
    _warn_if_little_text,
    ingest_corpus,
    split_page_into_table_safe_chunks,
)
from stormlamp.manifest import load_manifest
from stormlamp.pdf_layout import ParsedPage, parse_pdf_poppler_xml, render_pdf_pages_webp
from stormlamp.search import HashedClinicalEmbedder, HybridCorpusSearcher


def test_poppler_xml_reconstructs_multicolumn_dosing_and_canning_tables(
    sample_clinical_corpus: Path,
) -> None:
    rx_pdf = (
        sample_clinical_corpus
        / "pdfs"
        / "tier1_clinical_pharmacology_peds_dental"
        / "msf-essential-drugs.pdf"
    )
    parsed_rx = parse_pdf_poppler_xml(rx_pdf)
    assert parsed_rx.page_count == 1
    page = parsed_rx.pages[0]
    assert page.has_table is True
    assert "| Weight Band | Dose (mg) | 250 mg/5 mL Susp | Frequency |" in page.markdown
    assert "| 10 - 13.9 kg | 500 mg | 10 mL | Every 12 hours |" in page.markdown

    can_pdf = (
        sample_clinical_corpus
        / "pdfs"
        / "tier1_water_food_canning_comms"
        / "usda-complete-guide-to-home-canning-539.pdf"
    )
    parsed_can = parse_pdf_poppler_xml(can_pdf)
    cpage = parsed_can.pages[0]
    assert cpage.has_table is True
    assert "| Green Beans | Pints | 20 min | 12 PSI | 15 PSI |" in cpage.markdown


def test_two_column_prose_does_not_interleave_across_gutter(sample_clinical_corpus: Path) -> None:
    pcc_pdf = (
        sample_clinical_corpus
        / "pdfs"
        / "tier1_prolonged_casualty_trauma"
        / "jts-prolonged-casualty-care-cpg-91.pdf"
    )
    parsed = parse_pdf_poppler_xml(pcc_pdf)
    md = parsed.pages[0].markdown
    # Entire left column must precede the right column rather than mixing same-y lines
    left_end_idx = md.index("lethal hyperkalemia and acidosis cardiac arrest.")
    right_start_idx = md.index("Crush syndrome entrapment requires fluid loading")
    assert left_end_idx < right_start_idx


def test_wash_cistern_table_stays_whole_below_two_columns(tmp_path: Path) -> None:
    # Match the layout of the pinned CDC sheet with synthetic labels, not treatment advice.
    doc_id = "cdc-cisterns-after-floods"
    items = [PdfTextItem(50, 710, "Cistern maintenance", size=16, bold=True)]
    for i in range(4):
        items.append(PdfTextItem(45, 560 - 18 * i, f"Left column of cleaning instructions {i}"))
        items.append(PdfTextItem(330, 560 - 18 * i, f"Right column of plumbing instructions {i}"))
    for i, label in enumerate(["Size", "Quarter", "Half", "Three quarters", "Full"]):
        items.append(PdfTextItem(45 + i * 110, 210, label, bold=True))
        items.append(PdfTextItem(45 + i * 110, 190, f"Value {i}"))
    pdf = tmp_path / "pdfs" / "tier1_wash" / f"{doc_id}.pdf"
    write_real_pdf(pdf, [PdfPageSpec(items=items)])
    manifest = load_manifest(write_fixture_manifest(tmp_path))
    ingest_corpus(manifest, tmp_path, embedder=HashedClinicalEmbedder(), pack_ids=["tier1_wash"])
    md = (tmp_path / "tables" / doc_id / "page-0001.md").read_text()
    assert md.index("cleaning instructions 3") < md.index("plumbing instructions 0")
    assert md.index("plumbing instructions 3") < md.index("| Size |")
    with sqlite3.connect(tmp_path / "index" / "catalog.sqlite") as db:
        [(table,)] = db.execute(
            "SELECT content_markdown FROM chunks WHERE doc_id = ? AND has_table", (doc_id,)
        ).fetchall()
    assert "| Size | Quarter | Half | Three quarters | Full |" in table
    assert "| Value 0 | Value 1 | Value 2 | Value 3 | Value 4 |" in table


def test_indented_supply_list_keeps_each_bullet_with_its_item() -> None:
    spans = [
        pdf_layout.TextSpan(10, 10, 4, 4, "●"),
        pdf_layout.TextSpan(10, 35, 25, 4, "Soap"),
        pdf_layout.TextSpan(20, 10, 4, 4, "●"),
        pdf_layout.TextSpan(20, 35, 25, 4, "Towels"),
    ]
    md, table, _ = pdf_layout.reconstruct_page_markdown(spans, 100, 100)
    assert md.split() == ["●", "Soap", "●", "Towels"]
    assert not table


def test_diagram_with_stacked_fraction_is_only_shown_in_scan(tmp_path: Path) -> None:
    pack = load_manifest(repo_root() / "manifest.toml").get_pack("tier1_wash")
    guide = next(a for a in pack.artifacts if a.doc_id == "who-water-storage-tanks")
    page = PdfPageSpec(
        items=[
            PdfTextItem(250, 700, "Calculating the volume of a tank"),
            PdfTextItem(50, 540, "Left column text"),
            PdfTextItem(260, 540, "Incorrect if flattened"),
            PdfTextItem(270, 527, "Denominator"),
        ]
    )
    pdf = write_real_pdf(tmp_path / "diagram.pdf", [page])
    parsed = parse_pdf_poppler_xml(pdf, page_layout={1: guide.page_layout[3]}).pages[0]
    assert parsed.has_diagram
    assert "Left column text" in parsed.markdown and "volume of a tank" in parsed.markdown
    assert "original page" in parsed.markdown
    assert "Denominator" not in parsed.markdown and "flattened" not in parsed.markdown


def test_sidebar_can_follow_the_text_that_wraps_around_it() -> None:
    spans = [
        pdf_layout.TextSpan(10, 10, 70, 4, "Introduction"),
        pdf_layout.TextSpan(40, 60, 35, 4, "Continued"),
        pdf_layout.TextSpan(40, 10, 35, 4, "Sidebar"),
    ]
    md, table, _ = pdf_layout.reconstruct_page_markdown(spans, 100, 100, ((30,), (100, 50, 0)))
    assert md.split() == ["Introduction", "Continued", "Sidebar"]
    assert not table


def test_render_pdf_pages_webp_produces_valid_200dpi_images(
    sample_clinical_corpus: Path,
    tmp_path: Path,
) -> None:
    ob_pdf = (
        sample_clinical_corpus
        / "pdfs"
        / "tier1_obstetrics_midwifery"
        / "msf-essential-obstetric-and-newborn-care.pdf"
    )
    out_dir = sample_clinical_corpus / "pages" / "msf-eonc"
    rel_map = render_pdf_pages_webp(
        ob_pdf,
        out_dir,
        corpus_root=sample_clinical_corpus,
        dpi=200,
    )
    assert set(rel_map.keys()) == {1, 2}
    webp_1 = sample_clinical_corpus / rel_map[1]
    assert webp_1.is_file()
    with Image.open(webp_1) as im:
        assert im.format == "WEBP"
        # 8.5x11 inch at 200 DPI = ~1700x2200 pixels
        assert im.width >= 1600
        assert im.height >= 2100
    # Batched multi-page rendering (`page_count > batch_size`) renders all pages via `-f`/`-l`
    multi_pdf = tmp_path / "four-page.pdf"
    write_real_pdf(
        multi_pdf,
        [PdfPageSpec(items=[PdfTextItem(72, 700, f"Page {i}")]) for i in range(1, 5)],
    )
    multi_out = sample_clinical_corpus / "pages" / "multi-test"
    batched_map = render_pdf_pages_webp(
        multi_pdf,
        multi_out,
        corpus_root=sample_clinical_corpus,
        dpi=120,
        page_count=4,
        batch_size=2,
    )
    assert set(batched_map.keys()) == {1, 2, 3, 4}
    for pnum in range(1, 5):
        assert (sample_clinical_corpus / batched_map[pnum]).is_file()


def test_table_safe_chunker_never_splits_large_markdown_table() -> None:
    rows = ["| Weight | Dose | Volume |", "| --- | --- | --- |"]
    for kg in range(3, 45):
        rows.append(f"| {kg} kg | {kg * 20} mg | {kg * 0.8:.1f} mL |")
    huge_table = "\n".join(rows)
    page = ParsedPage(
        page_num=5,
        markdown=f"## Pediatric Dosing Schedule\n\n{huge_table}\n\nMonitor hydration closely.",
        has_table=True,
        has_diagram=False,
        section_heading="Pediatric Dosing Schedule",
    )
    chunks = split_page_into_table_safe_chunks("msf-drugs", page, max_prose_chars=800)
    table_chunks = [c for c in chunks if "| 3 kg |" in c[1]]
    assert len(table_chunks) == 1
    assert "| 44 kg |" in table_chunks[0][1]
    assert table_chunks[0][2] is True


def test_additive_incremental_ingestion_skips_unchanged_and_adds_custom_pdf(
    sample_clinical_corpus: Path,
) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()

    first_run = ingest_corpus(
        manifest,
        sample_clinical_corpus,
        embedder=embedder,
        parser_backend="poppler-xml",
        dpi=150,
    )
    indexed_first = [r.doc_id for r in first_run if r.status == "indexed"]
    assert set(indexed_first) == {
        "msf-eonc",
        "msf-essential-drugs",
        "usda-home-canning-539",
        "jts-pcc-cpg-91",
    }

    # Second run without changes MUST skip all 4 docs as "unchanged"
    second_run = ingest_corpus(
        manifest,
        sample_clinical_corpus,
        embedder=embedder,
        parser_backend="poppler-xml",
        dpi=150,
    )
    unchanged = [r.doc_id for r in second_run if r.status == "unchanged"]
    assert set(unchanged) == set(indexed_first)
    assert [r for r in second_run if r.status == "indexed"] == []

    # A catalog title correction must also refresh search results on existing installs.
    with sqlite3.connect(sample_clinical_corpus / "index" / "catalog.sqlite") as conn:
        conn.execute("UPDATE documents SET title = 'Old edition' WHERE doc_id = 'msf-eonc'")
    refreshed = ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, dpi=150)
    assert [r.doc_id for r in refreshed if r.status == "indexed"] == ["msf-eonc"]

    # Drop a custom hardware PDF into local_custom_pdfs and index ONLY that pack
    custom_pdf = sample_clinical_corpus / "pdfs" / "local_custom_pdfs" / "vhf-hf-transceiver-manual.pdf"
    write_real_pdf(
        custom_pdf,
        [
            PdfPageSpec(
                items=[
                    PdfTextItem(72, 720, "VHF HF Transceiver ATU Operation", size=14, bold=True),
                    PdfTextItem(
                        72,
                        695,
                        "Internal lithium battery charges at 12V DC; "
                        "press ATU button to tune 40m dipole antenna.",
                    ),
                ]
            )
        ],
    )
    add_run = ingest_corpus(
        manifest,
        sample_clinical_corpus,
        embedder=embedder,
        pack_ids=["local_custom_pdfs"],
        parser_backend="poppler-xml",
        dpi=150,
    )
    assert len(add_run) == 1
    assert add_run[0].doc_id == "custom-vhf-hf-transceiver-manual"
    assert add_run[0].status == "indexed"

    # Both original obstetric manual AND new radio manual must be searchable!
    searcher = HybridCorpusSearcher(
        sample_clinical_corpus / "index" / "catalog.sqlite",
        public_base_url="http://192.168.1.50:8081",
        embedder=embedder,
    )
    assert searcher.stats()["documents"] == 5
    radio_hits = searcher.search("HF Transceiver 40m dipole ATU")
    assert radio_hits and radio_hits[0].doc_id == "custom-vhf-hf-transceiver-manual"
    ob_hits = searcher.search("baby's head pulled back like a turtle")
    assert ob_hits and ob_hits[0].doc_id == "msf-eonc"
    assert ob_hits[0].has_diagram is True
    assert ob_hits[0].diagram_url.endswith("/emergency/pages/msf-eonc/page-0001.webp")
    assert ob_hits[0].pdf_url.endswith("#page=1")

    # Adversarial FTS5 punctuation / operator / empty queries MUST never crash SQLite
    for hostile_query in (
        "",
        "   ",
        '??!! --- () * NEAR/5 "unclosed quote : column:attack',
        "AND OR NOT",
        "mg/kg >= 35 ft <0C 1:1000",
    ):
        _ = searcher.search(hostile_query, top_k=5)


def test_blank_page_and_pipe_escaped_sparse_table_cells(tmp_path: Path) -> None:
    corpus_root = tmp_path / "edge-corpus"
    edge_pdf = corpus_root / "pdfs" / "local_custom_pdfs" / "edge-table-and-blank.pdf"
    write_real_pdf(
        edge_pdf,
        [
            # Page 1: zero text spans (diagram-only / blank scan)
            PdfPageSpec(items=[], draw_diagram_box=True),
            # Page 2: literal pipe char inside cell + missing middle cell on row 2
            PdfPageSpec(
                items=[
                    PdfTextItem(72, 700, "Drug | Form", bold=True),
                    PdfTextItem(240, 700, "Child Dose", bold=True),
                    PdfTextItem(410, 700, "Adult Dose", bold=True),
                    PdfTextItem(72, 680, "Amox | Clav"),
                    # Intentionally omit middle column (x=240) to test sparse column alignment!
                    PdfTextItem(410, 680, "875 mg"),
                    PdfTextItem(72, 660, "Doxycycline"),
                    PdfTextItem(240, 660, "2.2 mg/kg"),
                    PdfTextItem(410, 660, "100 mg"),
                ]
            ),
        ],
    )
    parsed = parse_pdf_poppler_xml(edge_pdf)
    assert parsed.page_count == 2
    assert parsed.pages[0].markdown == ""
    md2 = parsed.pages[1].markdown
    assert r"Amox \| Clav" in md2
    # Row 2 must keep middle column empty and place 875 mg in column 3!
    assert r"| Amox \| Clav |  | 875 mg |" in md2

    manifest = load_manifest(repo_root() / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    res = ingest_corpus(
        manifest,
        corpus_root,
        embedder=embedder,
        pack_ids=["local_custom_pdfs"],
        parser_backend="poppler-xml",
        dpi=120,
    )
    assert res[0].pages_indexed == 2
    assert (corpus_root / "zims" / "library.xml").is_file()


def test_two_column_page_with_left_table_and_right_prose_plus_wrapped_cells_and_custom_filenames(
    tmp_path: Path,
) -> None:
    corpus_root = tmp_path / "epa-style-corpus"
    # Uppercase .PDF with parentheses, brackets, and spaces to exercise custom_dir slug sanitizer
    mixed_pdf = corpus_root / "pdfs" / "local_custom_pdfs" / "EPA Water & Bleach Guide (v2.1) [EN].PDF"
    write_real_pdf(
        mixed_pdf,
        [
            PdfPageSpec(
                items=[
                    PdfTextItem(
                        140, 745, "Emergency Bleach Disinfection & Alt Methods", size=14, bold=True
                    ),
                    # Left column: 3-column bleach table (x=55..275, left of x=306 center gutter)
                    PdfTextItem(55, 705, "Volume", bold=True),
                    PdfTextItem(135, 705, "6% Bleach", bold=True),
                    PdfTextItem(215, 705, "8.25%", bold=True),
                    PdfTextItem(55, 685, "1 liter"),
                    PdfTextItem(135, 685, "2 drops"),
                    PdfTextItem(215, 685, "2 drops"),
                    PdfTextItem(55, 665, "1 gallon"),
                    PdfTextItem(135, 665, "8 drops"),
                    PdfTextItem(215, 665, "6 drops"),
                    # Wrapped continuation cell on row 2 before row 3!
                    PdfTextItem(135, 653, "(1/8 tsp)"),
                    PdfTextItem(55, 633, "2 gallons"),
                    PdfTextItem(135, 633, "16 drops"),
                    PdfTextItem(215, 633, "12 drops"),
                    # Right column: running prose (x=325..550, right of x=306 center gutter)
                    PdfTextItem(325, 705, "If liquid bleach is unavailable during a flood,"),
                    PdfTextItem(325, 685, "granular calcium hypochlorite can disinfect water"),
                    PdfTextItem(325, 665, "safely when mixed in a ventilated outdoor area."),
                    PdfTextItem(325, 645, "Never use scented or color-safe laundry bleach."),
                ]
            )
        ],
    )
    parsed = parse_pdf_poppler_xml(mixed_pdf)
    p1 = parsed.pages[0]
    assert p1.has_table is True
    # Left-column 3-column table must NOT absorb right-column prose, and wrapped cell stays merged!
    assert "| Volume | 6% Bleach | 8.25% |" in p1.markdown
    assert "| 1 gallon | 8 drops (1/8 tsp) | 6 drops |" in p1.markdown
    assert "| 2 gallons | 16 drops | 12 drops |" in p1.markdown
    assert p1.markdown.index("| 2 gallons |") < p1.markdown.index("granular calcium hypochlorite")

    # Docling compact `|---|---|` pipe table format must also be recognized by chunker
    docling_page = ParsedPage(
        page_num=1,
        markdown="## Docling Table\n\n|Drug|Dose|\n|---|---|\n|Amox|500 mg|",
        has_table=True,
        has_diagram=False,
        section_heading="Docling Table",
    )
    d_chunks = split_page_into_table_safe_chunks("docling-test", docling_page)
    assert len(d_chunks) == 1 and d_chunks[0][2] is True

    # Ingest custom_dir with `.PDF` + punctuation in filename
    manifest = load_manifest(repo_root() / "manifest.toml")
    res = ingest_corpus(
        manifest,
        corpus_root,
        embedder=HashedClinicalEmbedder(),
        pack_ids=["local_custom_pdfs"],
        parser_backend="poppler-xml",
        dpi=120,
    )
    assert len(res) == 1 and res[0].status == "indexed"
    assert res[0].doc_id.startswith("custom-epa-water-bleach-guide")


def test_one_unreadable_manual_does_not_stop_the_rest(
    sample_clinical_corpus: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    broken = next(sample_clinical_corpus.glob("pdfs/**/msf-essential-drugs.pdf"))
    broken.write_bytes(b"%PDF-1.4\nnot really a pdf\n")

    results = ingest_corpus(
        manifest,
        sample_clinical_corpus,
        embedder=HashedClinicalEmbedder(),
        parser_backend="poppler-xml",
        dpi=150,
    )
    by_id = {r.doc_id: r for r in results}
    assert "SHA-256 mismatch" in by_id["msf-essential-drugs"].status
    assert {d for d, r in by_id.items() if r.status == "indexed"} == {
        "msf-eonc",
        "usda-home-canning-539",
        "jts-pcc-cpg-91",
    }
    assert "ERROR: msf-essential-drugs was not indexed" in capsys.readouterr().err


def test_slow_image_check_is_skipped_and_slow_text_extraction_names_the_pages(
    sample_clinical_corpus: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pdf_path = next(sample_clinical_corpus.glob("pdfs/**/msf-essential-drugs.pdf"))
    baseline = parse_pdf_poppler_xml(pdf_path)
    real_run = subprocess.run

    def timeout_for(tool: str) -> Callable[..., subprocess.CompletedProcess[str]]:
        def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            if Path(cmd[0]).name == tool:
                raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 0))
            return real_run(cmd, **kwargs)

        return fake_run

    # `pdfimages -list` only feeds the has_diagram hint: a timeout is reported, not fatal.
    monkeypatch.setattr(pdf_layout.subprocess, "run", timeout_for("pdfimages"))
    parsed = parse_pdf_poppler_xml(pdf_path)
    assert [p.markdown for p in parsed.pages] == [p.markdown for p in baseline.pages]
    assert "skipped the image check: pdfimages did not finish pages 1-" in capsys.readouterr().err

    # Text extraction is required: the error says which tool, pages, and file ran out of time.
    monkeypatch.setattr(pdf_layout.subprocess, "run", timeout_for("pdftohtml"))
    with pytest.raises(RuntimeError, match=r"pdftohtml did not finish pages 1-\d+ of msf-essential-drugs"):
        parse_pdf_poppler_xml(pdf_path)


def test_page_batches_match_single_run_and_report_progress(
    sample_clinical_corpus: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pdf_path = next(sample_clinical_corpus.glob("pdfs/**/msf-essential-obstetric-and-newborn-care.pdf"))
    total = pdf_layout.pdf_page_count(pdf_path)
    assert total >= 2
    whole = parse_pdf_poppler_xml(pdf_path)

    monkeypatch.setattr(pdf_layout, "POPPLER_BATCH_PAGES", 1)
    seen: list[tuple[str, int, int]] = []
    batched = parse_pdf_poppler_xml(pdf_path, progress=lambda *step: seen.append(step))
    assert batched == whole
    assert [done for stage, done, _ in seen if stage == "text"] == list(range(1, total + 1))
    assert ("images", total, total) in seen
    assert pdf_layout._batch_timeout_seconds(1) >= 600
    assert pdf_layout._batch_timeout_seconds(32) == 32 * pdf_layout.POPPLER_SECONDS_PER_PAGE


def test_warns_when_a_pdf_has_almost_no_searchable_text(capsys: pytest.CaptureFixture[str]) -> None:
    def result(pages: int, chunks: int) -> IngestItemResult:
        return IngestItemResult(
            doc_id="scan",
            pack_id="p",
            kind="pdf",
            status="indexed",
            pages_indexed=pages,
            chunks_indexed=chunks,
        )

    _warn_if_little_text(result(pages=512, chunks=1))
    assert "scan has almost no searchable text (1 text chunks from 512 pages" in capsys.readouterr().err
    _warn_if_little_text(result(pages=279, chunks=366))
    assert capsys.readouterr().err == ""


def test_us_brand_names_search_for_the_drug_name() -> None:
    from stormlamp.search import expand_query_tokens

    _, extra = expand_query_tokens("infant tylenol dose")
    assert {"acetaminophen", "paracetamol"} <= set(extra)
    _, extra = expand_query_tokens("How much Motrin for a toddler?")
    assert "ibuprofen" in extra


def test_outage_chart_keeps_wrapped_items_under_temperature_header() -> None:
    span = pdf_layout.TextSpan
    # Nonsynchronous lines in each cell. Both temperatures must stay in the same header.
    spans = [
        span(5, 5, 15, 3, "Item"),
        span(3, 42, 16, 3, "Ice crystals"),
        span(8, 42, 16, 3, "and cold"),
        span(3, 66, 20, 3, "Above threshold"),
        span(8, 66, 20, 3, "for two hours"),
        span(15, 5, 10, 3, "Example"),
        span(20, 5, 10, 3, "food"),
        span(17, 42, 10, 3, "Keep"),
        span(17, 66, 10, 3, "Discard"),
        span(28, 5, 12, 3, "Last row"),
        span(28, 42, 10, 3, "A"),
        span(28, 66, 10, 3, "B"),
        span(70, 10, 33, 3, "Unrelated footer"),
    ]
    md, table, _ = pdf_layout.reconstruct_page_markdown(
        spans, 100, 100, ((50, 0, 41, 65), (100,)), ((12, 24), ())
    )
    assert table
    assert md.splitlines()[:4] == [
        "| Item | Ice crystals and cold | Above threshold for two hours |",
        "| --- | --- | --- |",
        "| Example food | Keep | Discard |",
        "| Last row | A | B |",
    ]
    page = ParsedPage(1, md, True, False, "")
    chunks = split_page_into_table_safe_chunks("food", page, max_prose_chars=20)
    assert chunks[0][2] and "Last row" in chunks[0][1] and "footer" not in chunks[0][1]


def test_changed_layout_refreshes_unchanged_file_and_removes_unsafe_excerpt(tmp_path: Path) -> None:
    pdf = tmp_path / "pdfs/tier1_wash/indiana-sewer-backups.pdf"
    write_real_pdf(pdf, [PdfPageSpec(items=[PdfTextItem(60, 710, "Unsafe orphan cell")])])
    path = write_fixture_manifest(tmp_path)
    before = load_manifest(path)
    embedder = HashedClinicalEmbedder()
    packs = ["tier1_wash"]
    ingest_corpus(before, tmp_path, embedder=embedder, pack_ids=packs)
    page = tmp_path / "tables/indiana-sewer-backups/page-0001.md"
    assert "Unsafe orphan" in page.read_text()
    path.write_text(path.read_text().replace(
        'doc_id = "indiana-sewer-backups"',
        'doc_id = "indiana-sewer-backups"\n'
        'page_layout = { 1 = { bands = [[100]], scan_only = [0,0,100,100], scan_label = "See scan" } }',
    ))
    after = load_manifest(path)
    ingest_corpus(after, tmp_path, embedder=embedder, pack_ids=packs)
    assert page.read_text().strip() == "[See scan]"
    again = ingest_corpus(after, tmp_path, embedder=embedder, pack_ids=packs)
    assert any(r.doc_id == "indiana-sewer-backups" and r.status == "unchanged" for r in again)
    ingest_corpus(before, tmp_path, embedder=embedder, pack_ids=packs)
    assert "Unsafe orphan" in page.read_text()
