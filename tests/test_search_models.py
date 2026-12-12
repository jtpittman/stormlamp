"""Search models: precision choice, plain errors, index coverage, and pinned downloads."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import types
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from stormlamp.cli import main
from stormlamp.config import load_settings, parse_dotenv_file, repo_root
from stormlamp.fetcher import (
    VerificationError,
    fetch_search_models,
    search_model_fix_hint,
    search_model_statuses,
)
from stormlamp.ingest import ingest_corpus
from stormlamp.manifest import (
    CorpusManifest,
    ManifestModelFile,
    ManifestSearchModel,
    load_manifest,
)
from stormlamp.search import (
    HashedClinicalEmbedder,
    LocalSentenceTransformerEmbedder,
    SearchModelUnavailableError,
    build_default_embedder,
    embedding_coverage,
    resolve_search_model_precision,
)
from stormlamp.server import create_app

X86_NO_BF16 = "processor : 0\nflags : fpu sse2 avx2 avx512f avx512bw avx512vl avx512_vnni\n"
X86_AVX512_BF16 = "processor : 0\nflags : fpu avx2 avx512f avx512_bf16\n"
X86_AMX = "processor : 0\nflags : fpu avx2 amx_bf16 amx_tile\n"
ARM_BF16 = "processor : 0\nFeatures : fp asimd sve bf16 i8mm\n"


def test_auto_precision_uses_bfloat16_only_with_native_x86_instructions() -> None:
    assert resolve_search_model_precision("auto", cpuinfo_text=X86_NO_BF16) == "float32"
    assert resolve_search_model_precision("auto", cpuinfo_text=X86_AVX512_BF16) == "bfloat16"
    assert resolve_search_model_precision("", cpuinfo_text=X86_AMX) == "bfloat16"
    # Arm stays on float32 until bfloat16 is measured faster there.
    assert resolve_search_model_precision("auto", cpuinfo_text=ARM_BF16) == "float32"
    assert resolve_search_model_precision("bfloat16", cpuinfo_text=X86_NO_BF16) == "bfloat16"
    assert resolve_search_model_precision("FLOAT32", cpuinfo_text=X86_AMX) == "float32"
    with pytest.raises(ValueError, match="SEARCH_MODEL_PRECISION"):
        resolve_search_model_precision("fp16")


def test_settings_reject_unknown_precision() -> None:
    assert load_settings(overrides={"SEARCH_MODEL_PRECISION": "bfloat16"}).search_model_precision == (
        "bfloat16"
    )
    with pytest.raises(ValueError, match="SEARCH_MODEL_PRECISION"):
        load_settings(overrides={"SEARCH_MODEL_PRECISION": "int8"})


def _install_fake_sentence_transformers(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Fake torch + sentence-transformers that record how the model was loaded."""
    loads: list[dict[str, Any]] = []
    fake_torch = types.ModuleType("torch")
    fake_torch.float32 = "float32"  # type: ignore[attr-defined]
    fake_torch.bfloat16 = "bfloat16"  # type: ignore[attr-defined]
    fake_torch.Tensor = type("Tensor", (), {})  # type: ignore[attr-defined]

    class _Param:
        dtype = "float32"

    class _FakeSentenceTransformer:
        max_seq_length = 512

        def __init__(self, model_dir: str, **kwargs: Any) -> None:
            self.moved_to: str | None = None
            loads.append({"model_dir": model_dir, **kwargs, "model": self})

        def parameters(self) -> list[_Param]:
            return [_Param()]

        def to(self, *, dtype: str) -> _FakeSentenceTransformer:
            self.moved_to = dtype
            return self

        def get_embedding_dimension(self) -> int:
            return 4

        def encode(self, texts: list[str], **kwargs: Any) -> Any:
            return np.ones((len(texts), 4), dtype=np.float32) / 2.0

    fake_st = types.ModuleType("sentence_transformers")
    fake_st.SentenceTransformer = _FakeSentenceTransformer  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_st)
    return loads


def _safetensors_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    (path / "config.json").write_text("{}", encoding="utf-8")
    (path / "model.safetensors").write_bytes(b"stub")
    return path


def test_embedder_loads_in_the_resolved_precision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    loads = _install_fake_sentence_transformers(monkeypatch)
    model_dir = _safetensors_dir(tmp_path / "bge-small-en-v1.5")

    fp32 = LocalSentenceTransformerEmbedder(model_dir, "BAAI/bge-small-en-v1.5", precision="float32")
    assert fp32.precision == "float32"
    assert loads[-1]["model_kwargs"]["torch_dtype"] == "float32"
    assert loads[-1]["model"].moved_to is None  # already float32: no conversion

    bf16 = LocalSentenceTransformerEmbedder(model_dir, "BAAI/bge-small-en-v1.5", precision="bfloat16")
    assert bf16.precision == "bfloat16"
    assert loads[-1]["model_kwargs"]["torch_dtype"] == "bfloat16"
    assert loads[-1]["model"].moved_to == "bfloat16"


def test_named_model_that_is_missing_raises_instead_of_falling_back(tmp_path: Path) -> None:
    root = tmp_path / "models"
    with pytest.raises(SearchModelUnavailableError) as err:
        build_default_embedder(root, "BAAI/bge-base-en-v1.5")
    assert err.value.setting == "EMBED_MODEL_NAME"
    assert err.value.model_name == "BAAI/bge-base-en-v1.5"
    assert "no folder" in str(err.value) and "bge-base-en-v1.5" in str(err.value)
    # The basic model is a deliberate setting, never a silent substitute.
    for setting in ("hashed", "HASHED", "off", "hashed-clinical-v1-384"):
        assert isinstance(build_default_embedder(root, setting), HashedClinicalEmbedder)


def test_load_error_names_only_the_real_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The model folder is there but PyTorch isn't: say that, not "no folder" for the
    # unused `BAAI--name` spelling.
    root = tmp_path / "models"
    _safetensors_dir(root / "bge-base-en-v1.5")
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    with pytest.raises(SearchModelUnavailableError) as err:
        build_default_embedder(root, "BAAI/bge-base-en-v1.5")
    assert "isn't installed" in str(err.value)
    assert "no folder" not in str(err.value)
    # Downloading the model again won't help, so the admin page suggests installing PyTorch.
    assert err.value.missing_dependency is True


def _model(name: str, role: str = "embedder", size: int = 2_000_000_000) -> ManifestSearchModel:
    return ManifestSearchModel(
        name=name,
        role=role,  # type: ignore[arg-type]
        revision="a" * 40,
        license="MIT",
        description="",
        files=(
            ManifestModelFile("config.json", "b" * 64, 10),
            ManifestModelFile("model.safetensors", "c" * 64, size),
        ),
    )


def _manifest(*models: ManifestSearchModel) -> CorpusManifest:
    return CorpusManifest(
        schema_version=1, profile_name="t", description="", packs=(), search_models=models
    )


def test_fix_hint_says_what_to_run() -> None:
    manifest = _manifest(_model("BAAI/bge-base-en-v1.5"), _model("BAAI/bge-reranker-base", "reranker"))
    listed = search_model_fix_hint(manifest, "EMBED_MODEL_NAME", "BAAI/bge-base-en-v1.5")
    assert "./stormlamp fetch" in listed and "(2.0 GB)" in listed and "EMBED_MODEL_NAME=hashed" in listed
    unlisted = search_model_fix_hint(manifest, "EMBED_MODEL_NAME", "BAAI/bge-m3")
    assert "doesn't download BAAI/bge-m3" in unlisted
    assert "BAAI/bge-base-en-v1.5" in unlisted and "bge-reranker-base" not in unlisted
    rerank = search_model_fix_hint(manifest, "RERANK_MODEL_NAME", "BAAI/bge-reranker-v2-m3")
    assert "RERANK_MODEL_NAME=none" in rerank and "BAAI/bge-reranker-base" in rerank


def _coverage_db(path: Path, chunks: int, vectors: list[tuple[str, int]]) -> Path:
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE chunks (chunk_id TEXT PRIMARY KEY)")
    conn.execute(
        "CREATE TABLE chunk_embeddings "
        "(chunk_id PRIMARY KEY, model_name TEXT, dim INTEGER, vector_f32 BLOB)"
    )
    conn.executemany("INSERT INTO chunks VALUES (?)", [(f"c{i}",) for i in range(chunks)])
    conn.executemany(
        "INSERT INTO chunk_embeddings VALUES (?, ?, ?, ?)",
        [(f"c{i}", name, dim, b"") for i, (name, dim) in enumerate(vectors)],
    )
    conn.commit()
    conn.close()
    return path


def test_embedding_coverage_flags_an_index_built_with_another_model(tmp_path: Path) -> None:
    db = _coverage_db(tmp_path / "a.sqlite", 3, [("BAAI/bge-m3", 1024)] * 3)
    assert embedding_coverage(db, "BAAI/bge-m3", 1024).status == "ok"
    assert embedding_coverage(db, "BAAI/bge-m3", 1024).problem() == ""

    other = embedding_coverage(db, "hashed-clinical-v1-384", 384)
    assert other.status == "mismatch"
    assert "built with BAAI/bge-m3" in other.problem() and "./stormlamp ingest" in other.problem()

    db2 = _coverage_db(tmp_path / "b.sqlite", 4, [("BAAI/bge-m3", 1024)] * 3)
    partial = embedding_coverage(db2, "BAAI/bge-m3", 1024)
    assert partial.status == "partial" and "1 of 4 indexed sections" in partial.problem()

    assert embedding_coverage(tmp_path / "absent.sqlite", "x/y", 4).status == "empty"


def test_manifest_lists_pinned_safetensors_search_models() -> None:
    manifest = load_manifest(repo_root() / "manifest.toml")
    assert manifest.search_models, "manifest.toml should list the search models fetch downloads"
    for model in manifest.search_models:
        assert len(model.revision) == 40
        paths = [f.path for f in model.files]
        assert "config.json" in paths and any(p.endswith(".safetensors") for p in paths)
        assert not any(p.endswith((".bin", ".pt", ".pkl", ".onnx")) for p in paths)
        assert all(len(f.sha256) == 64 and f.size_bytes > 0 for f in model.files)

    # The fresh-install defaults must be models `fetch` downloads, and they must agree:
    # `fetch` and `ingest` run before `.env` exists (config.py defaults), the app runs
    # from `.env` (copied from .env.example) inside compose.yaml.
    example = parse_dotenv_file(repo_root() / ".env.example")
    defaults = load_settings(
        dotenv_path=repo_root() / "no-such.env",
        overrides={"EMBED_MODEL_NAME": "", "RERANK_MODEL_NAME": ""},
    )
    compose = (repo_root() / "compose.yaml").read_text(encoding="utf-8")
    for key, default in (
        ("EMBED_MODEL_NAME", defaults.embed_model_name),
        ("RERANK_MODEL_NAME", defaults.rerank_model_name),
    ):
        assert example[key] == default, key
        assert f'{key}: "${{{key}:-{default}}}"' in compose, key
        assert default.lower() == "none" or manifest.find_search_model(default) is not None, key


def _write_model_manifest(path: Path, files: str, revision: str = "a" * 40) -> Path:
    path.write_text(
        'schema_version = 1\nprofile_name = "t"\ndescription = "t"\n'
        f'[[search_models]]\nname = "BAAI/bge-small-en-v1.5"\nrole = "embedder"\nrevision = "{revision}"\n'
        + files,
        encoding="utf-8",
    )
    return path


def test_manifest_rejects_pickle_unpinned_or_incomplete_models(tmp_path: Path) -> None:
    good = (
        f'[[search_models.files]]\npath = "config.json"\nsha256 = "{"a" * 64}"\nsize_bytes = 1\n'
        f'[[search_models.files]]\npath = "model.safetensors"\nsha256 = "{"b" * 64}"\nsize_bytes = 1\n'
    )
    ok = load_manifest(_write_model_manifest(tmp_path / "ok.toml", good))
    assert ok.search_models[0].dir_name == "bge-small-en-v1.5"
    with pytest.raises(ValueError, match="40-character commit"):
        load_manifest(_write_model_manifest(tmp_path / "rev.toml", good, revision="main"))
    pickle = good.replace("model.safetensors", "pytorch_model.bin")
    with pytest.raises(ValueError, match="unsupported file"):
        load_manifest(_write_model_manifest(tmp_path / "pickle.toml", pickle))
    escape = good.replace("config.json", "../config.json")
    with pytest.raises(ValueError, match="unsafe or unsupported"):
        load_manifest(_write_model_manifest(tmp_path / "escape.toml", escape))


def _served_model(tmp_path: Path) -> tuple[ManifestSearchModel, dict[str, bytes]]:
    blobs = {"config.json": b'{"x": 1}', "1_Pooling/config.json": b"{}", "model.safetensors": b"W" * 1000}
    files = tuple(
        ManifestModelFile(path, hashlib.sha256(data).hexdigest(), len(data)) for path, data in blobs.items()
    )
    model = ManifestSearchModel(
        name="BAAI/bge-small-en-v1.5",
        role="embedder",
        revision="5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
        license="MIT",
        description="",
        files=files,
    )
    return model, blobs


def test_fetch_search_models_downloads_pinned_files_once(tmp_path: Path) -> None:
    model, blobs = _served_model(tmp_path)
    requested: list[str] = []
    prefix = f"/BAAI/bge-small-en-v1.5/resolve/{model.revision}/"

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        assert request.url.host == "huggingface.co" and request.url.path.startswith(prefix)
        return httpx.Response(200, content=blobs[request.url.path.removeprefix(prefix)])

    root = tmp_path / "models"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        first = fetch_search_models([model], root, http_client=client)
        assert [s.status for s in first] == ["fetched"] * 3
        assert (root / "bge-small-en-v1.5" / "1_Pooling" / "config.json").read_bytes() == b"{}"
        assert len(requested) == 3

        second = fetch_search_models([model], root, http_client=client)
        assert [s.status for s in second] == ["verified"] * 3
        assert len(requested) == 3  # nothing downloaded again

    checked = fetch_search_models([model], root, verify_only=True)
    assert {s.status for s in checked} == {"verified"}
    (root / "bge-small-en-v1.5" / "model.safetensors").write_bytes(b"tampered")
    checked = fetch_search_models([model], root, verify_only=True)
    assert "mismatch" in {s.status for s in checked}


def test_fetch_search_models_rejects_a_download_that_does_not_match_its_pin(tmp_path: Path) -> None:
    model, _ = _served_model(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not the pinned bytes")

    root = tmp_path / "models"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client, pytest.raises(
        VerificationError, match="doesn't match its pin"
    ):
        fetch_search_models([model], root, http_client=client)
    leftovers = [p.name for p in (root / "bge-small-en-v1.5").rglob("*") if p.is_file()]
    assert leftovers == []


def test_unlisted_model_is_fine_on_disk_and_explained_when_missing(tmp_path: Path) -> None:
    manifest = _manifest(_model("BAAI/bge-base-en-v1.5"))
    root = tmp_path / "models"
    with pytest.raises(VerificationError, match="doesn't download BAAI/bge-m3"):
        search_model_statuses(
            manifest,
            embed_model_name="BAAI/bge-m3",
            rerank_model_name="none",
            models_embed_root=root,
            verify_only=False,
        )
    missing = search_model_statuses(
        manifest,
        embed_model_name="BAAI/bge-m3",
        rerank_model_name="none",
        models_embed_root=root,
        verify_only=True,
    )
    assert [s.status for s in missing] == ["missing"]
    _safetensors_dir(root / "bge-m3")
    present = search_model_statuses(
        manifest,
        embed_model_name="BAAI/bge-m3",
        rerank_model_name="none",
        models_embed_root=root,
        verify_only=False,
    )
    assert [s.status for s in present] == ["present-unlisted"]


def test_cli_ingest_stops_with_what_to_run_when_the_model_is_missing(
    sample_clinical_corpus: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("EMBED_MODEL_NAME", "BAAI/bge-m3")
    monkeypatch.setenv("MODELS_EMBED_ROOT", str(tmp_path / "no-models"))
    rc = main(["--corpus-root", str(sample_clinical_corpus), "ingest", "--parser", "poppler-xml"])
    assert rc == 1
    err = capsys.readouterr().err
    assert "Search model BAAI/bge-m3 (EMBED_MODEL_NAME) can't be loaded" in err
    assert "EMBED_MODEL_NAME=hashed" in err
    assert not (sample_clinical_corpus / "index" / "catalog.sqlite").exists()


def test_doctor_and_healthz_report_missing_model_and_index_mismatch(
    sample_clinical_corpus: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ingest_corpus(
        load_manifest(sample_clinical_corpus / "manifest.toml"),
        sample_clinical_corpus,
        embedder=HashedClinicalEmbedder(),
        parser_backend="poppler-xml",
        dpi=120,
    )
    # Healthy: index and settings both use the hashed model.
    assert main(["--corpus-root", str(sample_clinical_corpus), "doctor"]) == 0
    healthy = json.loads(capsys.readouterr().out)["search"]
    assert healthy["problems"] == [] and healthy["index_vectors"] == "ok"

    # A named model that isn't on disk: doctor fails and says what to run.
    monkeypatch.setenv("EMBED_MODEL_NAME", "BAAI/bge-m3")
    monkeypatch.setenv("MODELS_EMBED_ROOT", str(tmp_path / "no-models"))
    assert main(["--corpus-root", str(sample_clinical_corpus), "doctor"]) == 1
    broken = json.loads(capsys.readouterr().out)["search"]
    assert broken["embedder_loaded"] is False
    assert any("BAAI/bge-m3" in p for p in broken["problems"])

    # The app keeps serving the library and reports the same problem in /healthz.
    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
    client = TestClient(create_app(cfg))
    assert client.get("/emergency").status_code == 200
    health = client.get("/healthz").json()["search_models"]
    assert health["ok"] is False and health["embedder_loaded"] == "hashed-clinical-v1-384"
    assert any("can't be loaded" in p for p in health["problems"])


def test_healthz_flags_an_index_built_with_a_different_model(
    sample_clinical_corpus: Path,
) -> None:
    class _OtherEmbedder(HashedClinicalEmbedder):
        @property
        def model_name(self) -> str:
            return "BAAI/bge-small-en-v1.5"

    ingest_corpus(
        load_manifest(sample_clinical_corpus / "manifest.toml"),
        sample_clinical_corpus,
        embedder=_OtherEmbedder(),
        parser_backend="poppler-xml",
        dpi=120,
    )
    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
    health = TestClient(create_app(cfg)).get("/healthz").json()["search_models"]
    assert health["index_vectors"]["status"] == "mismatch"
    assert any("built with BAAI/bge-small-en-v1.5" in p for p in health["problems"])
    [notice] = health["notices"]
    assert notice["summary"] == (
        "The library was indexed with a different search model (BAAI/bge-small-en-v1.5), "
        "so search matches keywords only."
    )
    assert "`./stormlamp ingest`" in notice["fix"]

    # Same index, but now the settings name its model and the model is missing: the fix is
    # to restore the model, so /healthz must not advise re-indexing with the fallback.
    cfg_missing = load_settings(
        overrides={
            "CORPUS_ROOT": str(sample_clinical_corpus),
            "EMBED_MODEL_NAME": "BAAI/bge-small-en-v1.5",
            "MODELS_EMBED_ROOT": str(sample_clinical_corpus.parent / "no-models"),
        }
    )
    missing = TestClient(create_app(cfg_missing)).get("/healthz").json()["search_models"]
    assert missing["ok"] is False
    assert any("runs on keywords only" in p for p in missing["problems"])
    assert not any("./stormlamp ingest" in p for p in missing["problems"])
    # Downloading the model doesn't help until the running app reloads it.
    assert any("./stormlamp up --force-recreate" in p for p in missing["problems"])


def test_admin_page_reports_a_missing_search_model(sample_clinical_corpus: Path) -> None:
    ingest_corpus(
        load_manifest(sample_clinical_corpus / "manifest.toml"),
        sample_clinical_corpus,
        embedder=HashedClinicalEmbedder(),
        parser_backend="poppler-xml",
        dpi=120,
    )
    cfg = load_settings(
        overrides={
            "CORPUS_ROOT": str(sample_clinical_corpus),
            "EMBED_MODEL_NAME": "BAAI/bge-small-en-v1.5",
            "RERANK_MODEL_NAME": "BAAI/bge-reranker-base",
            "MODELS_EMBED_ROOT": str(sample_clinical_corpus.parent / "no-models"),
        }
    )
    client = TestClient(create_app(cfg))
    assert 'id="admin-search-warn"' in client.get("/emergency/admin").text
    status = client.get("/emergency/admin/api/status")
    assert status.status_code == 200
    search = status.json()["search_models"]
    assert search["ok"] is False
    assert search["embedder_fallback"] is True
    assert search["reranker_loaded"] is False
    assert search["reranker_wanted"] is True
    # One problem per missing model; the index matches the fallback, so no re-index advice.
    assert len(search["problems"]) == 2
    assert all("./stormlamp up --force-recreate" in p for p in search["problems"])
    # The admin page shows a plain line per model, one shared fix, and the full messages.
    summaries = [n["summary"] for n in search["notices"]]
    assert summaries == [
        "The search-by-meaning model (BAAI/bge-small-en-v1.5) didn't load, "
        "so search uses the basic built-in model.",
        "The re-sorting model (BAAI/bge-reranker-base) didn't load, so results aren't re-sorted.",
    ]
    fixes = {n["fix"] for n in search["notices"]}
    assert fixes == {
        "To fix it, run `./stormlamp fetch`, then `./stormlamp up --force-recreate`, "
        "on the computer that runs Stormlamp."
    }
    assert [n["detail"] for n in search["notices"]] == search["problems"]


def test_empty_catalog_is_live_but_not_ready_for_manual_search(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from stormlamp.ingest import ensure_catalog_schema

    cfg = load_settings(overrides={"CORPUS_ROOT": str(tmp_path), "LLM_MODE": "none"})
    args = ["--corpus-root", str(tmp_path), "doctor"]
    assert main(args) == 1
    report = json.loads(capsys.readouterr().out)
    assert not report["index_ready"]
    assert "./stormlamp ingest" in report["search"]["problems"][0]
    ensure_catalog_schema(cfg.index_db_path).close()
    assert main(args) == 1
    assert not json.loads(capsys.readouterr().out)["ok"]
    assert main([*args, "--allow-empty"]) == 0
    assert not json.loads(capsys.readouterr().out)["index_ready"]
    with TestClient(create_app(cfg)) as client:
        health = client.get("/healthz").json()
        assert health["status"] == "ok" and not health["index_ready"]
        assert health["tier0_cards"] > 0
        assert client.get("/emergency").is_success
