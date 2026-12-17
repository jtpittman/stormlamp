"""A bare installation has a map. Embedded guide titles require a local archive."""

from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from stormlamp.cli import resolve_fetch_preset_pack_ids
from stormlamp.config import load_settings, repo_root
from stormlamp.manifest import load_manifest
from stormlamp.search import HashedClinicalEmbedder
from stormlamp.server import create_app
from stormlamp.zim_search import LibzimArchiveAdapter, ZimCorpusManager


def test_reference_archives_are_separately_selectable() -> None:
    manifest = load_manifest(repo_root() / "manifest.toml")
    additions = {"opt_zim_gardenology", "opt_zim_energypedia", "opt_zim_vikidia"}
    for preset in ("starter", "standard"):
        assert additions.isdisjoint(resolve_fetch_preset_pack_ids(manifest, preset)[0])
    assert additions <= set(resolve_fetch_preset_pack_ids(manifest, "full")[0])
    for pack_id in additions:
        pack = manifest.get_pack(pack_id)
        assert pack.kind == "zim" and len(pack.artifacts) == 1
        assert pack.artifacts[0].url.startswith("https://download.kiwix.org/zim/")


def test_bundled_world_without_map_download_or_ai(tmp_path: Path) -> None:
    cfg = load_settings(overrides={"CORPUS_ROOT": str(tmp_path), "LLM_MODE": "none"})
    with TestClient(create_app(cfg, embedder=HashedClinicalEmbedder())) as client:
        catalog = client.get("/emergency/maps/catalog.json").json()
        assert catalog["available_pmtiles"] == []
        world = catalog["world_overview"]
        assert world == "/emergency/maps/world.geojson"
        compressed = client.get(world, headers={"Accept-Encoding": "br,gzip"})
        assert compressed.headers["content-encoding"] == "gzip"
        assert int(compressed.headers["content-length"]) < 1_500_000
        plain = client.get(world, headers={"Accept-Encoding": "identity"})
        assert "content-encoding" not in plain.headers
        assert plain.content == compressed.content
        features = plain.json()["features"]
        assert {"land", "state", "river", "lake", "city", "country"} == {
            f["properties"]["kind"] for f in features
        }
        names = {f["properties"].get("name") for f in features}
        assert {"Canada", "Mexico", "Brazil", "Nigeria", "France", "India", "Australia"} <= names
        assert {"Tokyo", "Cairo", "Toronto"} <= names
        viewer = client.get("/maps").text
        assert "No streets" in viewer and "fetch --preset full" not in viewer
        assert "Open offline maps" in client.get("/emergency/search?q=world+map").text
        assert "Open offline maps" not in client.get("/emergency/search?q=look+up+a+road").text


def _archive(name: str, catalog: bytes) -> LibzimArchiveAdapter:
    adapter = LibzimArchiveAdapter.__new__(LibzimArchiveAdapter)
    adapter._path = Path(name + ".zim")
    adapter._zim_id = name
    entries = {
        "database.js": SimpleNamespace(
            get_item=lambda: SimpleNamespace(size=len(catalog), content=catalog)
        ),
        "files/Food Preparation (1).pdf": SimpleNamespace(
            get_item=lambda: SimpleNamespace(size=423, mimetype="application/pdf")
        ),
        "files/Food Preparation (2).pdf": SimpleNamespace(
            get_item=lambda: SimpleNamespace(size=423, mimetype="text/html")
        ),
    }
    adapter._archive = SimpleNamespace(
        has_title_index=False, get_entry_by_path=entries.__getitem__
    )
    return adapter


def test_archive_pdf_titles_are_scoped_deduplicated_and_safe(tmp_path: Path) -> None:
    catalog = b"""var DATABASE = [
{'_id': '1', 'ti': 'Seed_saving-<guide>', 'dsc': '', 'aut': 'X', 'fp': ['Food Preparation (1).pdf']},
{'_id': '2', 'ti': 'Wrong type', 'dsc': '', 'aut': 'X', 'fp': ['Food Preparation (2).pdf']},
{'_id': '3', 'ti': 'Missing', 'dsc': '', 'aut': 'X', 'fp': ['Food Preparation (3).pdf']},
{'_id': '4', 'ti': 'Bad path', 'dsc': '', 'aut': 'X', 'fp': ['../Food Preparation (1).pdf']},
];"""
    archives = [
        _archive("zimgit-post-disaster_en", catalog),
        _archive("zimgit-food-preparation_en", catalog),
        _archive("wikipedia", catalog),
    ]
    mgr = ZimCorpusManager(tmp_path, public_base_url="", injected_archives=archives)
    assert len(mgr.find_pdfs("")) == 1
    assert not mgr.find_pdfs("seed", zim_id="wikipedia")
    assert not mgr.find_pdfs("seed", zim_id="absent")
    assert not mgr.find_pdfs("seed corn")
    assert not mgr.search_all("seed saving")
    assert not _archive("zimgit-other", b"\xff").pdf_catalog
    assert not _archive("zimgit-other", b" " * 300_000).pdf_catalog
    cfg = load_settings(overrides={"CORPUS_ROOT": str(tmp_path), "LLM_MODE": "none"})
    app = create_app(cfg, embedder=HashedClinicalEmbedder(), injected_zim_archives=archives)
    with TestClient(app) as client:
        listing = client.get("/kiwix/").text
        assert "Browse 1 PDF" in listing
        for path in (
            "/kiwix/?zim=zimgit-post-disaster_en",
            "/kiwix/?q=SEED+saving",
            "/emergency/search?q=food+preparation&scope=kiwix",
            "/emergency/search?q=seed+saving",
        ):
            page = client.get(path).text
            assert page.count("Seed saving &lt;guide&gt;") == 1
            assert "files/Food%20Preparation%20%281%29.pdf" in page
            assert "Wrong type" not in page and "Bad path" not in page
            assert 'id="no-results"' not in page
        assert "Food%20Preparation" not in client.get("/emergency/search?q=seed&scope=household").text
