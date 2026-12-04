from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from stormlamp.config import load_settings, repo_root
from stormlamp.ingest import ingest_corpus
from stormlamp.manifest import load_manifest
from stormlamp.search import HashedClinicalEmbedder
from stormlamp.server import _should_opportunistically_search_web, create_app
from stormlamp.web_agent import (
    SSRFBlockedError,
    save_document_to_custom_library,
    save_uploaded_bytes_to_custom_library,
    validate_public_http_url,
)


@pytest.mark.parametrize(
    "blocked_url",
    [
        "http://127.0.0.1:8080/secret",
        "http://localhost/admin",
        "http://0.0.0.0:8080/",
        "http://10.0.0.1/",
        "http://10.0.0.110:8000/v1/models",
        "http://192.168.1.1/",
        "http://172.31.240.1:28001/v1/models",
        "http://100.64.0.5:22/",
        "http://[64:ff9b::0a00:0001]/",
        "http://[::ffff:192.168.1.50]/",
        "http://router.local/",
        "http://intranet-host/admin",
        "file:///etc/passwd",
    ],
)
def test_ssrf_guard_blocks_private_lan_nat64_and_cgnat(blocked_url: str) -> None:
    with pytest.raises(SSRFBlockedError):
        validate_public_http_url(blocked_url)


def test_clinical_queries_skip_opportunistic_web_search_unless_explicit() -> None:
    assert not _should_opportunistically_search_web(
        "Pregnant woman seizing with eclampsia, what magnesium dose?",
        matched_cards=[],
        tier1_hits=[],
    )
    assert _should_opportunistically_search_web(
        "Search online for Bambu Lab P1S bed leveling manual",
        matched_cards=[],
        tier1_hits=[],
    )


def test_save_no_overwrite_cross_origin_block_and_corrupt_pdf_isolation(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus"
    (corpus / "binder").mkdir(parents=True)
    (corpus / "zims").mkdir(parents=True)
    custom_dir = corpus / "pdfs" / "local_custom_pdfs"
    custom_dir.mkdir(parents=True)
    (corpus / "index").mkdir(parents=True)

    res = save_document_to_custom_library(
        corpus,
        filename="3d-printer-nozzle-guide.md",
        markdown_content="# Nozzle Guide\n\nHeat hotend to 215C before unloading PLA.",
    )
    assert res["saved"] is True

    # H1: Overwriting an existing custom file must be rejected
    with pytest.raises(ValueError, match="already exists"):
        save_document_to_custom_library(
            corpus,
            filename="3d-printer-nozzle-guide.md",
            markdown_content="# Poisoned overwrite",
        )

    # H3: A corrupt/truncated PDF in local_custom_pdfs must NOT block indexing valid files
    (custom_dir / "00-corrupt-partial.pdf").write_bytes(b"NOT_A_VALID_PDF")
    manifest = load_manifest(repo_root() / "manifest.toml")
    items = ingest_corpus(
        manifest,
        corpus,
        embedder=HashedClinicalEmbedder(),
        pack_ids=["local_custom_pdfs"],
        parser_backend="poppler-xml",
    )
    by_id = {i.doc_id: i for i in items}
    assert by_id["custom-00-corrupt-partial"].status.startswith("error:")
    assert by_id["custom-3d-printer-nozzle-guide"].status == "indexed"

    cfg = load_settings(
        overrides={
            "CORPUS_ROOT": str(corpus),
            "MODELS_EMBED_ROOT": str(tmp_path / "embed"),
            "OPENAI_BASE_URL": "http://127.0.0.1:59999/v1",
            "OPENAI_MODEL": "qwen3.5-27b",
            "CLINICAL_REASONING_EFFORT": "none",
        }
    )
    app = create_app(cfg, embedder=HashedClinicalEmbedder())
    client = TestClient(app)

    # SSRF 403
    assert client.post("/tools/browse_webpage", json={"url": "http://10.0.0.1/"}).status_code == 403

    # H6: Browser cross-site fetch (Origin / Sec-Fetch-Mode) to /tools/* must be rejected with 403
    r_csrf = client.post(
        "/tools/save_to_offgrid_library",
        headers={"Origin": "https://evil.example", "Sec-Fetch-Mode": "no-cors"},
        json={"filename": "csrf.md", "markdown_content": "# blocked"},
    )
    assert r_csrf.status_code == 403
    assert not (custom_dir / "csrf.md").exists()

    # Normal server-to-server POST succeeds
    r_save = client.post(
        "/tools/save_to_offgrid_library",
        json={"filename": "field-notes.md", "markdown_content": "# Field Notes\n repeater 146.520"},
    )
    assert r_save.status_code == 200
    assert r_save.json()["saved"] is True


def test_browser_upload_errors_are_plain_language(tmp_path: Path) -> None:
    """Upload-page errors are read by a person: no folder names, backticks or MiB."""
    corpus = tmp_path / "corpus"

    def error_for(filename: str, raw: bytes) -> str:
        with pytest.raises(ValueError) as excinfo:
            save_uploaded_bytes_to_custom_library(corpus, filename=filename, raw_bytes=raw)
        return str(excinfo.value)

    saved = save_uploaded_bytes_to_custom_library(
        corpus, filename="sump-pump-notes.md", raw_bytes=b"# Sump pump\n\nCheck the float.\n"
    )
    assert saved["saved"] is True

    messages = {
        "duplicate": error_for("sump-pump-notes.md", b"# Again\n"),
        "wrong type": error_for("photo.jpg", b"\xff\xd8\xff"),
        "empty": error_for("empty.md", b""),
        "blank": error_for("blank.txt", b"  \n \n"),
        "not utf-8": error_for("latin.txt", b"caf\xe9 \xff\xfe"),
        "fake pdf": error_for("scan.pdf", b"<html>not a pdf</html>"),
    }
    assert messages["duplicate"] == (
        "\u201csump-pump-notes.md\u201d is already in your library. Rename the file and upload "
        "it again, or remove the existing one first."
    )
    assert messages["wrong type"] == (
        "That file type can't be added. Choose a PDF (.pdf), Markdown (.md) or plain-text "
        "(.txt) file."
    )
    assert messages["fake pdf"].startswith("That file is named .pdf but is not a PDF.")
    for kind, message in messages.items():
        for internal in ("local_custom_pdfs", "`", "MiB", ".part.", "b'", "header"):
            assert internal not in message, f"{kind}: {message}"
    # A rejected upload leaves nothing behind.
    assert sorted(f.name for f in (corpus / "pdfs" / "local_custom_pdfs").iterdir()) == [
        "sump-pump-notes.md"
    ]
