"""Household reference selection, scope boundaries, and offline fallbacks."""

from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from stormlamp.cards import _match_golden_cards
from stormlamp.config import load_settings, repo_root
from stormlamp.household_search import FOOD, HAZARDS, HEALTH, household_pages, water_warning
from stormlamp.ingest import ingest_corpus
from stormlamp.manifest import load_golden_minute_cards, load_manifest
from stormlamp.search import HashedClinicalEmbedder, HybridCorpusSearcher
from stormlamp.server import create_app
from stormlamp.zim_search import LibzimArchiveAdapter


def test_water_warning_without_installed_manual(tmp_path: Path) -> None:
    cfg = load_settings(overrides={"CORPUS_ROOT": str(tmp_path), "LLM_MODE": "none"})
    with TestClient(create_app(cfg, embedder=HashedClinicalEmbedder())) as client:
        for query, instruction in (
            ("Can boiling remove gasoline from tap water?", "cannot make water"),
            ("Can I shower under a do-not-use order?", "avoid all contact"),
            ("Can I wash baby bottles under a do not drink notice?", "bottled water"),
            ("Can we drink water under a boil-water advisory?", "properly boiled water"),
            ("Can I mix bleach with vinegar for flood mold cleanup?", "toxic gas"),
        ):
            page = client.get("/emergency/search", params={"q": query, "exact": 1}).text
            assert 'id="household-reference"' in page
            assert instruction in page
            assert 'id="water-ors"' not in page
            assert "/emergency/reader/cdc-make-water-safe" not in page
        for query in ("oral rehydration solution", "how much bleach to disinfect water"):
            page = client.get("/emergency/search", params={"q": query}).text
            assert 'id="water-ors"' in page
            assert 'id="household-reference"' not in page


def test_household_topics_keep_similar_questions_apart() -> None:
    assert not water_warning("Chemical plume outside, shelter now")
    assert not household_pages("How long do I pressure can dried beans?")
    assert household_pages("green beans pressure canning altitude")[0] == ("usda-home-canning-539", 118)
    assert household_pages("Can I drive through floodwater?") == ((HAZARDS, 1),)
    assert household_pages("Can I use food cans after a flood?")[0] == ("fda-food-floods", 3)
    assert household_pages("no fridge for insulin during an outage") == ((HEALTH, 3),)
    assert household_pages("no fridge for eggs and cheese during an outage") == (
        (FOOD, 1),
        (FOOD, 2),
        (FOOD, 3),
    )
    assert household_pages("What if my Medicare prescription got wet in floodwater?") == ((HEALTH, 2),)
    assert household_pages("Medicare disaster dialysis") == (("cms-disaster-care", 3),)
    assert household_pages("How do I get emergency alerts without cell phones?") == (("dhs-nifog", 44),)
    assert household_pages("portable generator distance")[0] == ("cdc-mold-cleanup", 4)
    cards = load_golden_minute_cards(repo_root() / "binder")
    for query in (
        "sewage cleanup",
        "chemical contamination drinking water",
        "green beans canning altitude",
    ):
        assert not _match_golden_cards(cards, query)
    for query, match in (
        ("portable generator distance", "generator-battery-safety"),
        ("NOAA weather radio", "blackout-radio-distress"),
        ("Chemical plume outside, shelter now", "air-radiation-shelter"),
        ("The roads are flooded and the baby's head is crowning", "birth-imminent"),
        ("Green beans pressure canning. My hand is bleeding heavily.", "severe-bleeding"),
        ("During a power outage there's a seizure. What about insulin?", "stroke-chest-seizure-glucose"),
    ):
        assert match in [c.id for c in _match_golden_cards(cards, query)]


def test_reviewed_pages_respect_filters_and_show_the_entire_exception(eval_corpus: Path) -> None:
    cfg = load_settings(overrides={"CORPUS_ROOT": str(eval_corpus), "LLM_MODE": "none"})
    embedder = HashedClinicalEmbedder()
    ingest_corpus(load_manifest(eval_corpus / "manifest.toml"), eval_corpus, embedder=embedder, dpi=150)
    searcher = HybridCorpusSearcher(cfg.index_db_path, public_base_url="", embedder=embedder)
    query = "Floodwater got into my prescriptions. Can I still use those pills?"
    assert searcher.search(query, top_k=1)[0].doc_id == HEALTH
    for filters in ({"pack_id": "tier1_wash"}, {"category": "water_food_safety"}, {"doc_id": "msf-eonc"}):
        assert all(h.doc_id != HEALTH for h in searcher.search(query, **filters))
    # This library has no FDA workbook, so a device query should produce only one shortcut.
    with TestClient(create_app(cfg, embedder=embedder)) as client:
        page = client.get("/emergency/search", params={"q": query}).text
        assert page.index(f'href="/emergency/reader/{HEALTH}/2"') < page.index('class="hit"')
        first = page.split('class="hit"', 1)[1].split("</article>", 1)[0]
        first = first.replace("<mark>", "").replace("</mark>", "")
        assert "dry and appears unchanged" in first and "Never use wet or altered medicine" in first
        page = client.get("/emergency/search", params={"q": "home oxygen power outage"}).text
        assert f"/emergency/reader/{HEALTH}/5" in page
        assert "/emergency/reader/fda-home-devices/" not in page
        page = client.get("/emergency/search", params={"q": "battery runtime watts"}).text
        assert 'href="/emergency/calc#power"' in page
        assert 'id="poisoning"' not in page
        page = client.get("/emergency/search", params={"q": "power outage", "scope": "kiwix"}).text
        assert 'id="household-reference"' not in page
        for q, path in (
            ("winter power outage stay warm", "/emergency/stay#t-warm"),
            ("no air conditioning", "/emergency/stay#t-cool"),
            ("pets evacuation shelter", "/emergency/leave#t-pet-destination"),
        ):
            page = client.get("/emergency/search", params={"q": q}).text
            assert path in page.split('id="household-reference"')[1].split("</aside>")[0]


def test_ready_lookup_requires_readable_english_article() -> None:
    adapter = LibzimArchiveAdapter.__new__(LibzimArchiveAdapter)
    adapter._zim_id = "ready.gov_en_all"
    entry = SimpleNamespace(path="www.ready.gov/heat", title="Extreme heat", is_redirect=False)
    entry.get_item = lambda: SimpleNamespace(mimetype="text/html")
    adapter._archive = SimpleNamespace(
        has_title_index=False, get_entry_by_path={entry.path: entry}.__getitem__
    )
    assert adapter.search("no air conditioning", limit=1) == [(entry.path, entry.title, 2.0)]
    assert not adapter.search("tornado shelter")
    adapter._zim_id = "ready.gov_es_all"
    assert not adapter.search("no air conditioning")
    adapter._zim_id = "ready.gov_en_all"
    entry.get_item = lambda: SimpleNamespace(mimetype="image/jpeg")
    assert not adapter.search("no air conditioning")
