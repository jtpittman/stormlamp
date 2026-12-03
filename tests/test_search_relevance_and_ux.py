"""Tests for ZIM domain ranking, manual search diversity/vet guard, reader jump, and manuals filter."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from stormlamp.config import load_settings
from stormlamp.ingest import ingest_corpus
from stormlamp.manifest import load_manifest
from stormlamp.search import (
    HashedClinicalEmbedder,
    HybridCorpusSearcher,
    is_veterinary_doc,
    is_veterinary_query,
)
from stormlamp.server import create_app
from stormlamp.zim_search import ZimCorpusManager, classify_zim_domain, detect_query_domains


class _CountingFakeZim:
    """In-memory ZIM double that tracks read_entry calls to verify rank-before-read."""

    def __init__(self, zim_id: str, entries: list[tuple[str, str, float, str]]) -> None:
        self._zim_id = zim_id
        self._entries = entries
        self.read_calls: list[str] = []

    @property
    def zim_id(self) -> str:
        return self._zim_id

    @property
    def filename(self) -> str:
        return f"{self._zim_id}.zim"

    def search(self, query: str, limit: int = 5) -> list[tuple[str, str, float]]:
        _ = query
        return [(p, t, s) for p, t, s, _ in self._entries[:limit]]

    def read_entry(self, entry_path: str) -> tuple[str, str]:
        self.read_calls.append(entry_path)
        for p, t, _, body in self._entries:
            if p == entry_path:
                return t, body
        raise KeyError(entry_path)


def test_zim_domain_ranking_beats_alphabetical_tiebreak(tmp_path: Path) -> None:
    assert classify_zim_domain("mdwiki_en_all_maxi") == "medical"
    assert classify_zim_domain("askubuntu.com_en_all") == "tech"
    assert classify_zim_domain("bicycles.stackexchange.com_en_all") == "bicycles"
    assert classify_zim_domain("wikivet.net_en_all_maxi") == "vet"
    assert "medical" in detect_query_domains("severe bleeding")
    assert "vet" in detect_query_domains("dog bleeding paw")
    assert "tech" in detect_query_domains("ubuntu python venv error")

    # Even though askubuntu and bicycles sort alphabetically BEFORE mdwiki and wikipedia,
    # medical queries MUST rank mdwiki/medlineplus/wikipedia ahead of tech/bicycle/vet ZIMs,
    # and MUST NOT read HTML from unranked noise archives.
    askubuntu = _CountingFakeZim(
        "askubuntu.com_en_all",
        [("q/1", "Ubuntu 18.04 Python bleeding edge", 1.0, "<p>apt install python3</p>")],
    )
    bicycles = _CountingFakeZim(
        "bicycles.stackexchange.com_en_all",
        [("q/2", "Brake bleeding without bleeding kit", 1.0, "<p>hydraulic disc brakes</p>")],
    )
    wikivet = _CountingFakeZim(
        "wikivet.net_en_all_maxi",
        [("Canine_Bleeding", "Canine Bleeding Disorders", 1.0, "<p>dog bleeding care</p>")],
    )
    mdwiki = _CountingFakeZim(
        "mdwiki_en_all_maxi",
        [("Bleeding", "Bleeding", 1.0, "<p>Direct pressure and tourniquet for hemorrhage.</p>")],
    )
    medline = _CountingFakeZim(
        "medlineplus.gov_en_all",
        [("hemorrhage", "Bleeding and First Aid", 1.0, "<p>Control severe bleeding immediately.</p>")],
    )
    wiktionary = _CountingFakeZim(
        "wiktionary_en_all",
        [("Anis", "Anis (Bahasa Indonesia)", 1.0, "<p>Indonesian entry</p>")],
    )

    mgr = ZimCorpusManager(
        tmp_path / "zims",
        public_base_url="",
        injected_archives=[askubuntu, bicycles, wikivet, mdwiki, medline, wiktionary],
    )

    # 1. Human medical query -> medical archives win; noise archives aren't even read!
    med_hits = mgr.search_all("bleeding", limit=2)
    assert [h.zim_id for h in med_hits] == ["mdwiki_en_all_maxi", "medlineplus.gov_en_all"]
    assert askubuntu.read_calls == []
    assert bicycles.read_calls == []
    assert wikivet.read_calls == []

    # 2. Veterinary query -> wikivet rises to #1!
    vet_hits = mgr.search_all("dog bleeding", limit=2)
    assert vet_hits[0].zim_id == "wikivet.net_en_all_maxi"

    # 3. Tech/Linux query -> askubuntu rises to #1!
    tech_hits = mgr.search_all("ubuntu python error", limit=2)
    assert tech_hits[0].zim_id == "askubuntu.com_en_all"


def test_manual_search_vet_guard_diversity_and_scoping(sample_clinical_corpus: Path) -> None:
    custom = sample_clinical_corpus / "pdfs" / "local_custom_pdfs"
    custom.mkdir(parents=True, exist_ok=True)
    (custom / "where-there-is-no-vet.md").write_text(
        "# Where There Is No Vet\n\n"
        "## Bleeding in Livestock and Dogs\n"
        "Stop bleeding in animals, dogs, goats, and cattle by applying firm direct pressure "
        "over the bleeding wound and keeping the animal calm.\n",
        encoding="utf-8",
    )
    (custom / "portable-power-station-2000.md").write_text(
        "# Portable Power Station 2000 Field Guide\n\n"
        "## LiFePO4 Solar Charging\n"
        "Maximum solar input is 800W. Never charge LiFePO4 below 0C.\n",
        encoding="utf-8",
    )

    manifest = load_manifest(Path("manifest.toml"))
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")

    assert is_veterinary_doc("custom-where-there-is-no-vet", "Where There Is No Vet")
    assert not is_veterinary_doc("jts-pcc-cpg-91", "JTS Prolonged Casualty Care")
    assert is_veterinary_query("dog bleeding paw")
    assert not is_veterinary_query("severe bleeding tourniquet")

    searcher = HybridCorpusSearcher(
        sample_clinical_corpus / "index" / "catalog.sqlite",
        public_base_url="",
        embedder=embedder,
    )

    # Human bleeding search demotes veterinary manual below human clinical manuals
    human_hits = searcher.search("bleeding tourniquet", top_k=5)
    assert human_hits
    assert not is_veterinary_doc(human_hits[0].doc_id, human_hits[0].title)

    # Veterinary query boosts veterinary manual to #1
    pet_hits = searcher.search("dog bleeding", top_k=5)
    assert pet_hits
    assert pet_hits[0].doc_id == "custom-where-there-is-no-vet"

    # Single-document scoping returns ONLY that document
    doc_hits = searcher.search("solar", top_k=5, doc_id="custom-portable-power-station-2000")
    assert doc_hits
    assert all(h.doc_id == "custom-portable-power-station-2000" for h in doc_hits)

    # Pack scoping isolates household manuals
    hh_hits = searcher.search("solar", top_k=5, pack_id="local_custom_pdfs")
    assert hh_hits
    assert all(h.pack_id == "local_custom_pdfs" for h in hh_hits)


def test_search_scopes_reader_jump_manuals_filter_and_favicon(sample_clinical_corpus: Path) -> None:
    custom = sample_clinical_corpus / "pdfs" / "local_custom_pdfs"
    custom.mkdir(parents=True, exist_ok=True)
    (custom / "portable-power-station-2000.md").write_text(
        "# Portable Power Station 2000 Field Guide\n\nSolar charging max 800W.\n",
        encoding="utf-8",
    )
    manifest = load_manifest(Path("manifest.toml"))
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")

    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
    tc = TestClient(create_app(cfg, embedder=embedder))

    # 1. Offline SVG favicon returns 200 OK
    fav = tc.get("/favicon.ico")
    assert fav.status_code == 200
    assert "image/svg+xml" in fav.headers["content-type"]
    assert "<svg" in fav.text

    # 2. Search scope pills and doc-scoped search
    scoped = tc.get("/emergency/search", params={"q": "solar", "scope": "household"})
    assert scoped.status_code == 200
    assert "scope-pill active" in scoped.text
    assert "Portable Power Station 2000" in scoped.text

    doc_scoped = tc.get(
        "/emergency/search",
        params={"q": "amoxicillin", "doc": "msf-essential-drugs"},
    )
    assert doc_scoped.status_code == 200
    assert "Searching inside:" in doc_scoped.text
    assert "Search all manuals" in doc_scoped.text

    # 3. Reader page jump redirect (including out-of-range clamping) + in-manual search form
    jump = tc.get("/emergency/reader/msf-eonc", params={"page": 2}, follow_redirects=False)
    assert jump.status_code == 303
    assert jump.headers["location"] == "/emergency/reader/msf-eonc/2"

    clamped = tc.get("/emergency/reader/msf-eonc", params={"page": 999}, follow_redirects=False)
    assert clamped.status_code == 303
    assert clamped.headers["location"] == "/emergency/reader/msf-eonc/2"

    reader = tc.get("/emergency/reader/msf-eonc/1")
    assert reader.status_code == 200
    assert "Content-Security-Policy" in reader.headers
    assert 'id="jump-page"' in reader.text
    assert "Search inside this manual..." in reader.text

    # 4. Manuals catalog instant filter + category pills + strict SHA-256 CSP
    manuals = tc.get("/emergency/manuals")
    assert manuals.status_code == 200
    assert "Content-Security-Policy" in manuals.headers
    assert 'id="manual-filter"' in manuals.text
    assert 'data-cat-filter="household"' in manuals.text
