"""Tests for manifest validation, TOFU/strict SHA-256 fetch, archive safety & CLI."""

from __future__ import annotations

import io
import json
import tarfile
import zipfile
from pathlib import Path

import httpx
import pytest
from pdf_helpers import PdfPageSpec, PdfTextItem, write_real_pdf

from stormlamp.cli import main
from stormlamp.config import repo_root
from stormlamp.fetcher import (
    StrictPinRequiredError,
    VerificationError,
    fetch_packs,
    safe_extract_archive,
    verify_corpus,
)
from stormlamp.manifest import CorpusManifest, ManifestArtifact, ManifestPack, load_manifest


def test_fetch_enforces_strict_pin_by_default_and_pins_lockfile_on_tofu(tmp_path: Path) -> None:
    src_pdf = tmp_path / "upstream.pdf"
    write_real_pdf(src_pdf, [PdfPageSpec(items=[PdfTextItem(72, 700, "Valid clinical manual")])])
    pdf_bytes = src_pdf.read_bytes()

    test_manifest = CorpusManifest(
        schema_version=1,
        profile_name="test",
        description="test",
        packs=(
            ManifestPack(
                id="pack_a",
                title="Pack A",
                tier=1,
                kind="pdf",
                category="obstetrics",
                trust_level="curated_clinical",
                default_enabled=True,
                estimated_size_mb=1,
                publisher="MSF",
                license="Free",
                description="desc",
                artifacts=(
                    ManifestArtifact(
                        doc_id="doc-a",
                        filename="doc-a.pdf",
                        url="https://example.org/doc-a.pdf",
                        sha256="",
                    ),
                ),
            ),
        ),
    )

    mock_http = httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=pdf_bytes))
    )
    corpus_dir = tmp_path / "corpus"

    # Without --trust-first-use, unpinned HTTPS artifact MUST be rejected
    with pytest.raises(StrictPinRequiredError):
        fetch_packs(test_manifest, corpus_dir, repo_base=repo_root(), http_client=mock_http)

    # With trust_first_use=True, downloads, verifies %PDF- header, and writes corpus-lock.json
    res = fetch_packs(
        test_manifest,
        corpus_dir,
        repo_base=repo_root(),
        trust_first_use=True,
        http_client=mock_http,
    )
    assert res[0].status == "fetched"
    assert (corpus_dir / "corpus-lock.json").is_file()

    # Subsequent verify passes against lockfile, and tampering triggers mismatch!
    v_ok = verify_corpus(test_manifest, corpus_dir)
    assert v_ok[0].status == "verified"

    (corpus_dir / "pdfs" / "pack_a" / "doc-a.pdf").write_bytes(pdf_bytes + b"tampered")
    v_bad = verify_corpus(test_manifest, corpus_dir)
    assert v_bad[0].status == "mismatch"

    # Unpinned file on disk (no lockfile & empty manifest sha256) MUST fail `stormlamp verify`!
    unpinned_corpus = tmp_path / "unpinned-corpus"
    unpinned_dest = unpinned_corpus / "pdfs" / "pack_a" / "doc-a.pdf"
    unpinned_dest.parent.mkdir(parents=True)
    unpinned_dest.write_bytes(pdf_bytes)
    unpinned_manifest_toml = tmp_path / "unpinned-manifest.toml"
    unpinned_manifest_toml.write_text(
        'schema_version = 1\nprofile_name = "t"\ndescription = "t"\n'
        '[[packs]]\nid = "pack_a"\ntitle = "A"\ntier = 1\nkind = "pdf"\n'
        'category = "obstetrics"\ntrust_level = "curated_clinical"\ndefault_enabled = true\n'
        'estimated_size_mb = 1\npublisher = "t"\nlicense = "t"\ndescription = "t"\n'
        '[[packs.artifacts]]\ndoc_id = "doc-a"\nfilename = "doc-a.pdf"\n'
        'url = "https://example.org/doc-a.pdf"\nsha256 = ""\n',
        encoding="utf-8",
    )
    env_unpinned = tmp_path / ".env.unpinned"
    env_unpinned.write_text(f"STORMLAMP_MANIFEST={unpinned_manifest_toml}\n", encoding="utf-8")
    assert main(["--dotenv", str(env_unpinned), "--corpus-root", str(unpinned_corpus), "verify"]) == 1

    # Kiwix rotated snapshot fallback on 404 when trust_first_use=True
    zim_bytes = b"ZIM\x04" + b"\x00" * 60
    kiwix_manifest = CorpusManifest(
        schema_version=1,
        profile_name="k",
        description="k",
        packs=(
            ManifestPack(
                id="pack_zim",
                title="ZIM",
                tier=2,
                kind="zim",
                category="survival_repair",
                trust_level="community_zim",
                default_enabled=True,
                estimated_size_mb=1,
                publisher="Kiwix",
                license="CC",
                description="d",
                artifacts=(
                    ManifestArtifact(
                        doc_id="mdwiki",
                        filename="mdwiki.zim",
                        url="https://download.kiwix.org/zim/other/mdwiki_en_all_maxi_2025-01.zim",
                        sha256="",
                    ),
                ),
            ),
        ),
    )

    def kiwix_handler(req: httpx.Request) -> httpx.Response:
        if str(req.url).endswith("_2025-01.zim"):
            return httpx.Response(404, text="Not Found")
        if str(req.url) == "https://download.kiwix.org/zim/other/":
            return httpx.Response(200, text='<a href="mdwiki_en_all_maxi_2026-10.zim">zim</a>')
        if str(req.url).endswith("_2026-10.zim"):
            return httpx.Response(200, content=zim_bytes)
        return httpx.Response(404)

    k_res = fetch_packs(
        kiwix_manifest,
        tmp_path / "k-corpus",
        repo_base=repo_root(),
        trust_first_use=True,
        http_client=httpx.Client(transport=httpx.MockTransport(kiwix_handler)),
    )
    assert k_res[0].status == "fetched"


def test_fetch_rejects_captive_portal_html_masquerading_as_pdf(tmp_path: Path) -> None:
    test_manifest = CorpusManifest(
        schema_version=1,
        profile_name="test",
        description="test",
        packs=(
            ManifestPack(
                id="pack_html",
                title="Pack HTML",
                tier=1,
                kind="pdf",
                category="obstetrics",
                trust_level="curated_clinical",
                default_enabled=True,
                estimated_size_mb=1,
                publisher="Test",
                license="Free",
                description="desc",
                artifacts=(
                    ManifestArtifact(
                        doc_id="bad-pdf",
                        filename="bad.pdf",
                        url="https://example.org/bad.pdf",
                        sha256="",
                    ),
                ),
            ),
        ),
    )
    html_http = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=b"<html><body>Captive Portal Login</body></html>")
        )
    )
    with pytest.raises(VerificationError, match="Invalid PDF header"):
        fetch_packs(
            test_manifest,
            tmp_path / "corpus",
            repo_base=repo_root(),
            trust_first_use=True,
            http_client=html_http,
        )


def test_safe_extract_archive_blocks_zip_slip_symlinks_and_zip_bombs(tmp_path: Path) -> None:
    # 1. Zip-slip (`../../evil.txt`)
    slip_zip = tmp_path / "slip.zip"
    with zipfile.ZipFile(slip_zip, "w") as zf:
        zf.writestr("../../evil.txt", b"owned")
    with pytest.raises(VerificationError, match="traversal"):
        safe_extract_archive(slip_zip, tmp_path / "out1")

    # 2. Tar symlink escape
    sym_tar = tmp_path / "sym.tar.gz"
    with tarfile.open(sym_tar, "w:gz") as tf:
        info = tarfile.TarInfo("etc_passwd")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        tf.addfile(info)
    with pytest.raises(VerificationError, match="symlink"):
        safe_extract_archive(sym_tar, tmp_path / "out2")

    # 3. Decompression size bomb guard
    bomb_zip = tmp_path / "bomb.zip"
    with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("big.bin", b"\x00" * 50_000)
    with pytest.raises(VerificationError, match="max_total_bytes"):
        safe_extract_archive(bomb_zip, tmp_path / "out3", max_total_bytes=10_000)

    # 4. Clean tar archive extracts safely
    clean_tar = tmp_path / "clean.tar.gz"
    with tarfile.open(clean_tar, "w:gz") as tf:
        payload = b"safe manual note"
        tinfo = tarfile.TarInfo("sub/note.txt")
        tinfo.size = len(payload)
        tf.addfile(tinfo, io.BytesIO(payload))
    files = safe_extract_archive(clean_tar, tmp_path / "out4")
    assert len(files) == 1
    assert files[0].read_bytes() == b"safe manual note"


def test_cli_subcommands_end_to_end(
    sample_clinical_corpus: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    manifest = load_manifest(repo_root() / "manifest.toml")
    assert len(manifest.packs) >= 8

    # 1. `packs`
    rc = main(["--corpus-root", str(sample_clinical_corpus), "packs"])
    assert rc == 0
    packs_out = json.loads(capsys.readouterr().out)
    assert packs_out["pack_count"] == 8
    # Core Clinical + Survival estimated ~25-40 GB
    assert 20_000 <= packs_out["estimated_total_mb"] <= 45_000

    # 2. `fetch --pack tier0_golden_minute_binder`
    rc = main(
        [
            "--corpus-root",
            str(sample_clinical_corpus),
            "fetch",
            "--pack",
            "tier0_golden_minute_binder",
        ]
    )
    assert rc == 0
    _ = capsys.readouterr()

    # 3. `ingest --parser poppler-xml --dpi 150`
    rc = main(
        [
            "--corpus-root",
            str(sample_clinical_corpus),
            "ingest",
            "--parser",
            "poppler-xml",
            "--dpi",
            "150",
        ]
    )
    assert rc == 0
    ingest_out = json.loads(capsys.readouterr().out)
    indexed = [r for r in ingest_out["results"] if r["status"] == "indexed"]
    assert len(indexed) == 4

    # 4. `search`
    rc = main(
        [
            "--corpus-root",
            str(sample_clinical_corpus),
            "search",
            "how much amoxicillin for a 12 kg child",
        ]
    )
    assert rc == 0
    s_out = json.loads(capsys.readouterr().out)
    assert s_out["tier1_hits"][0]["doc_id"] == "msf-essential-drugs"

    # 5. `doctor`
    rc = main(["--corpus-root", str(sample_clinical_corpus), "doctor"])
    assert rc == 0
    doc_out = json.loads(capsys.readouterr().out)
    assert doc_out["ok"] is True

    # 6. `eval --mode retrieval`
    rc = main(["--corpus-root", str(sample_clinical_corpus), "eval", "--mode", "retrieval"])
    assert rc == 0
    eval_out = json.loads(capsys.readouterr().out)
    assert eval_out["gate_passed"] is True

    # 7. `fetch` returns clean exit code 1 (not uncaught traceback) on `httpx.HTTPError`
    bad_manifest_toml = sample_clinical_corpus / "bad-http-manifest.toml"
    bad_manifest_toml.write_text(
        'schema_version = 1\nprofile_name = "bad"\ndescription = "bad"\n'
        '[[packs]]\nid = "pack_err"\ntitle = "Err"\ntier = 1\nkind = "pdf"\n'
        'category = "obstetrics"\ntrust_level = "curated_clinical"\ndefault_enabled = true\n'
        'estimated_size_mb = 1\npublisher = "t"\nlicense = "t"\ndescription = "t"\n'
        '[[packs.artifacts]]\ndoc_id = "doc-err"\nfilename = "doc-err.pdf"\n'
        'url = "https://127.0.0.1:1/unreachable.pdf"\nsha256 = ""\n',
        encoding="utf-8",
    )
    bad_env = sample_clinical_corpus / ".env.badhttp"
    bad_env.write_text(f"STORMLAMP_MANIFEST={bad_manifest_toml}\n", encoding="utf-8")
    rc_err = main(
        [
            "--dotenv",
            str(bad_env),
            "--corpus-root",
            str(sample_clinical_corpus),
            "fetch",
            "--trust-first-use",
        ]
    )
    assert rc_err == 1
    assert "Fetch failed:" in capsys.readouterr().err


def test_fetch_presets_household_bundle_roundtrip_zipslip_and_wrapper(
    sample_clinical_corpus: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import io
    import subprocess
    import tarfile

    from stormlamp.cli import resolve_fetch_preset_pack_ids

    root = repo_root()
    manifest = load_manifest(root / "manifest.toml")
    starter_ids, starter_opt = resolve_fetch_preset_pack_ids(manifest, "starter")
    standard_ids, standard_opt = resolve_fetch_preset_pack_ids(manifest, "standard")
    full_ids, full_opt = resolve_fetch_preset_pack_ids(manifest, "full")
    assert starter_opt is False and standard_opt is False and full_opt is True
    assert set(starter_ids) < set(standard_ids) < set(full_ids)
    assert all(manifest.get_pack(pid).kind in {"binder", "pdf"} for pid in starter_ids)

    # Binder lint & build via CLI
    assert main(["--corpus-root", str(sample_clinical_corpus), "binder", "lint"]) == 0
    lint_out = json.loads(capsys.readouterr().out)
    assert lint_out["ok"] is True and lint_out["card_count"] == 24

    built_html = tmp_path / "built-binder.html"
    assert (
        main(
            [
                "--corpus-root",
                str(sample_clinical_corpus),
                "binder",
                "build",
                "--output",
                str(built_html),
            ]
        )
        == 0
    )
    _ = capsys.readouterr()
    assert built_html.is_file() and built_html.stat().st_size > 20_000

    # Populate household layer (landmarks.json, custom_cards.toml, custom .md) & export bundle
    (sample_clinical_corpus / "maps").mkdir(parents=True, exist_ok=True)
    (sample_clinical_corpus / "maps" / "landmarks.json").write_text(
        '{"schema_version": 1, "landmarks": []}\n',
        encoding="utf-8",
    )
    (sample_clinical_corpus / "binder").mkdir(parents=True, exist_ok=True)
    (sample_clinical_corpus / "binder" / "custom_cards.toml").write_text(
        '[[cards]]\nid = "local-c1"\ntitle = "Custom"\ncategory = "home"\nurgency = "high"\n'
        'sources = ["Local"]\nsummary = "S"\nnever_do = ["N"]\nsteps = ["1. Go"]\n',
        encoding="utf-8",
    )
    custom_pdfs = sample_clinical_corpus / "pdfs" / "local_custom_pdfs"
    custom_pdfs.mkdir(parents=True, exist_ok=True)
    (custom_pdfs / "generator-oil.md").write_text(
        "# Generator Maintenance\nUse SAE 10W-30 oil every 50 hours.\n",
        encoding="utf-8",
    )

    bundle_tar = tmp_path / "household-pack.tar.gz"
    assert main(["--corpus-root", str(sample_clinical_corpus), "bundle", "export", str(bundle_tar)]) == 0
    exp_out = json.loads(capsys.readouterr().out)
    assert exp_out["file_count"] == 3

    dest_corpus = tmp_path / "restored-corpus"
    assert main(["--corpus-root", str(dest_corpus), "bundle", "import", str(bundle_tar)]) == 0
    imp_out = json.loads(capsys.readouterr().out)
    assert set(imp_out["restored_files"]) == {
        "maps/landmarks.json",
        "binder/custom_cards.toml",
        "pdfs/local_custom_pdfs/generator-oil.md",
    }
    assert any(it["doc_id"] == "custom-generator-oil" for it in imp_out["indexed"])

    # ZipSlip (`../escape.md`) and symlink tar archives MUST be rejected on bundle import!
    evil_tar = tmp_path / "evil.tar.gz"
    with tarfile.open(evil_tar, "w:gz") as tf:
        ti = tarfile.TarInfo(name="../escape.md")
        raw = b"# pwned\n"
        ti.size = len(raw)
        tf.addfile(ti, io.BytesIO(raw))
    assert main(["--corpus-root", str(tmp_path / "c2"), "bundle", "import", str(evil_tar)]) == 1
    _ = capsys.readouterr()

    sym_tar = tmp_path / "sym.tar.gz"
    with tarfile.open(sym_tar, "w:gz") as tf:
        si = tarfile.TarInfo(name="pdfs/local_custom_pdfs/link.md")
        si.type = tarfile.SYMTYPE
        si.linkname = "/etc/passwd"
        tf.addfile(si)
    assert main(["--corpus-root", str(tmp_path / "c3"), "bundle", "import", str(sym_tar)]) == 1
    _ = capsys.readouterr()

    # Root `./stormlamp` wrapper executes cleanly
    wproc = subprocess.run(
        [str(root / "stormlamp"), "--corpus-root", str(dest_corpus), "packs"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert wproc.returncode == 0, wproc.stderr
    assert json.loads(wproc.stdout)["pack_count"] >= 8


def test_fetch_retries_transient_disconnect_and_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("stormlamp.fetcher.time.sleep", lambda _: None)
    calls = {"n": 0}
    pdf_bytes = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF\n"

    def flaky_handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.RemoteProtocolError("peer closed connection without sending complete message body")
        return httpx.Response(200, content=pdf_bytes)

    flaky_manifest = CorpusManifest(
        schema_version=1,
        profile_name="test",
        description="test",
        packs=(
            ManifestPack(
                id="pack_flaky",
                title="Flaky Pack",
                tier=1,
                kind="pdf",
                category="obstetrics",
                trust_level="curated_clinical",
                default_enabled=True,
                estimated_size_mb=1,
                publisher="Test",
                license="Free",
                description="desc",
                artifacts=(
                    ManifestArtifact(
                        doc_id="flaky-doc",
                        filename="flaky.pdf",
                        url="https://example.org/flaky.pdf",
                        sha256="",
                    ),
                ),
            ),
        ),
    )
    res = fetch_packs(
        flaky_manifest,
        tmp_path / "corpus",
        repo_base=repo_root(),
        trust_first_use=True,
        http_client=httpx.Client(transport=httpx.MockTransport(flaky_handler)),
    )
    assert calls["n"] == 2
    assert res[0].status == "fetched"
    assert res[0].size_bytes == len(pdf_bytes)
