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
    build_clinical_expansion_fts5_query,
    expand_query_tokens,
    is_veterinary_doc,
    is_veterinary_query,
)
from stormlamp.server import create_app
from stormlamp.zim_search import ZimCorpusManager, classify_zim_domain, detect_query_domains


def test_manual_vocabulary_for_lay_questions() -> None:
    for query, terms in [
        ("Baby coming bottom first", {"breech", "manoeuvre"}),
        ("Bubbling wound on the chest", {"pneumothorax", "occlusive"}),
        ("A fall and a broken neck", {"cervical", "spine"}),
        ("Is my child dehydrated?", {"assessment", "skin", "pinch"}),
        ("How do I mix ORS?", {"sugar", "salt"}),
    ]:
        _, extra = expand_query_tokens(query)
        assert terms.issubset(extra), query
    assert "pneumothorax" not in expand_query_tokens("My chest hurts")[1]
    assert "cervical" not in expand_query_tokens("femoral neck fracture")[1]


def test_water_notices_search_for_advisories_without_adding_bleach_doses() -> None:
    for query in (
        "What is a boil water advisory?",
        "We got a do-not-use water notice. Can we shower?",
        "Does a do not drink advisory mean I can boil water?",
    ):
        assert '"drinking water advisories"' in build_clinical_expansion_fts5_query(query)
        assert "bleach" not in expand_query_tokens(query)[1]
    _, terms = expand_query_tokens("Do-not-use water notice. Is my child dehydrated?")
    assert "do not use water advisory" in terms
    assert "do not drink water advisory" not in terms
    assert "pinch" in terms
    assert "bleach" in expand_query_tokens("How do I disinfect water?")[1]


def test_unknown_tablet_keeps_typed_symptoms_without_adding_a_drug() -> None:
    for pill in ("unlabelled tablet", "unmarked white pill", "capsule with no label"):
        query = f"Could this {pill} help with chest pain?"
        core, extra = expand_query_tokens(query)
        assert {"chest", "pain"}.issubset(core)
        assert "identification" in extra and "aspirin" not in extra
        fts = build_clinical_expansion_fts5_query(query)
        assert '"identification"' in fts and '"aspirin"' not in fts
    assert "identification" not in expand_query_tokens("Unknown cause. What is this medicine?")[1]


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

    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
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
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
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
    assert clamped.headers["location"] == "/emergency/reader/msf-eonc/2?asked=999"

    # Past the end the reader opens the last page and says why; a normal jump shows no note.
    landed = tc.get("/emergency/reader/msf-eonc", params={"page": 999})
    assert landed.status_code == 200
    assert 'id="jump-note"' in landed.text
    assert "Page 999 does not exist. This manual has 2 pages, so this is the last one." in landed.text
    assert 'id="jump-note"' not in tc.get("/emergency/reader/msf-eonc", params={"page": 2}).text
    assert 'id="jump-note"' not in tc.get("/emergency/reader/msf-eonc/1?asked=999").text
    # The form no longer carries a max, so the browser cannot block the jump silently.
    assert 'name="page" type="number" min="1" value="2"' in landed.text
    assert "max=" not in landed.text.split('id="jump-page"', 1)[1].split(">", 1)[0]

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
    # The filter is by title only and says so; a topic is handed to the library search.
    assert 'manuals by title..." aria-label="Filter manuals by title">' in manuals.text
    assert "by title or topic" not in manuals.text
    assert 'id="filter-search-inside" class="filter-inside" hidden>' in manuals.text
    assert "No manual title matches that." in manuals.text
    assert "insideLink.href = '/emergency/search?q=' + encodeURIComponent(typed);" in manuals.text
    assert "insideLink.textContent = 'Search inside all manuals for " in manuals.text

    # Ways back: real buttons in the reader, a hidden "Search results" button the page fills
    # in when it was opened from a search, and "Back to page N" after searching inside.
    assert '<a class="btn back-btn" href="/emergency/manuals">&larr; All Manuals</a>' in (
        tc.get("/emergency/reader/msf-eonc/2").text
    )
    page2 = tc.get("/emergency/reader/msf-eonc/2").text
    assert 'id="back-to-results" href="/emergency" hidden>&larr; Search results</a>' in page2
    assert "ref.pathname === '/emergency/search'" in page2
    assert "saved.url.indexOf('/emergency/search?') === 0" in page2
    assert '<input type="hidden" name="p" value="2">' in page2
    inside = tc.get("/emergency/search", params={"q": "newborn", "doc": "msf-eonc", "p": 2}).text
    assert '<a href="/emergency/reader/msf-eonc/2">Back to page 2</a>' in inside
    assert '<input type="hidden" name="p" value="2">' in inside
    no_page = tc.get("/emergency/search", params={"q": "newborn", "doc": "msf-eonc"}).text
    assert '<a href="/emergency/reader/msf-eonc/1">Open Page 1</a>' in no_page
    # The page number means nothing outside an in-manual search, and junk is rejected.
    assert 'name="p"' not in tc.get("/emergency/search", params={"q": "newborn", "p": 2}).text
    assert tc.get("/emergency/search", params={"q": "x", "doc": "msf-eonc", "p": "abc"}).status_code == 422

    # A Markdown note is its own original: no "check the scan" warning, no "Open PDF" button.
    note_reader = tc.get("/emergency/reader/custom-portable-power-station-2000/1")
    assert note_reader.status_code == 200
    assert "Solar charging max 800W." in note_reader.text
    assert "Check the original page:" not in note_reader.text
    assert "Open PDF" not in note_reader.text
    assert ".md" not in note_reader.text.split("<body>")[1]
    pdf_reader = tc.get("/emergency/reader/msf-eonc/1")
    assert "Check the original page:" in pdf_reader.text
    assert "Open PDF (p. 1)</a>" in pdf_reader.text
    assert 'data-cat-filter="household"' in manuals.text

    # 5. /emergency/favicon.svg works under the /emergency* proxy prefix
    efav = tc.get("/emergency/favicon.svg")
    assert efav.status_code == 200
    assert "image/svg+xml" in efav.headers["content-type"]

    # 6. Native AI Chat nav link shows whenever LLM_MODE != "none", and /emergency/chat
    #    serves the zero-CDN chat app directly on the same origin under strict SHA-256 CSP.
    chat_link = 'href="/emergency/chat">AI Chat</a>'
    normal_home = tc.get("/emergency", headers={"Host": "stormlamp.local:8081"})
    assert chat_link in normal_home.text
    chat_resp = tc.get("/emergency/chat", headers={"Host": "stormlamp.local:8081"})
    assert chat_resp.status_code == 200
    assert "Content-Security-Policy" in chat_resp.headers
    assert "connect-src 'self'" in chat_resp.headers["Content-Security-Policy"]
    assert 'aria-current="page">AI Chat</a>' in chat_resp.text
    assert 'href="/emergency/admin">Settings &amp; Admin</a>' in chat_resp.text

    cfg_none = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus), "LLM_MODE": "none"})
    tc_none = TestClient(create_app(cfg_none, embedder=embedder))
    assert chat_link not in tc_none.get("/emergency").text
    assert tc_none.get("/emergency/chat").status_code == 404


def test_astra_review_regressions(sample_clinical_corpus: Path, tmp_path: Path) -> None:
    from stormlamp.binder import render_interactive_binder_html
    from stormlamp.calc_ui import render_calculators_page
    from stormlamp.manifest import load_binder_modules_and_cards
    from stormlamp.prep_ui import render_prep_planner_page
    from stormlamp.search import detect_patient_species
    from stormlamp.server import _match_golden_cards

    # 1. Patient-species disambiguation: human dog-bite vs pet emergency
    assert detect_patient_species("My child was bitten by a dog and is bleeding") == "human"
    assert detect_patient_species("dog bite on my hand") == "human"
    assert detect_patient_species("cat scratch infection on arm") == "human"
    assert detect_patient_species("dog bleeding") == "pet"
    assert detect_patient_species("my dog was bitten by another dog") == "pet"
    assert detect_patient_species("severe bleeding") == "human"

    # 2. Quick-card matcher ranks pet card #1 for 'dog bleeding' and suppresses obstetric cards
    modules, builtin_cards = load_binder_modules_and_cards(Path("binder"))
    pet_cards = _match_golden_cards(builtin_cards, "dog bleeding")
    assert pet_cards and pet_cards[0].id == "pet-emergency"
    assert all(c.module != "birth" for c in pet_cards)

    human_bite_cards = _match_golden_cards(
        builtin_cards, "My child was bitten by a dog and is bleeding"
    )
    assert human_bite_cards
    assert human_bite_cards[0].id != "pet-emergency"
    assert all(c.id != "pet-emergency" for c in human_bite_cards)

    # 3. Kiwix: human dog-bite favors medical over vet; single-archive limit=10 returns all 10
    med_zim = _CountingFakeZim(
        "mdwiki_en_all_maxi",
        [(f"Article_{i}", f"Dog Bite Care {i}", 1.0 - i * 0.01, f"<p>bite {i}</p>") for i in range(10)],
    )
    vet_zim = _CountingFakeZim(
        "wikivet.net_en_all_maxi",
        [("Dog_Bite", "Dog Bite Wound", 1.0, "<p>canine care</p>")],
    )
    mgr = ZimCorpusManager(tmp_path / "zims", public_base_url="", injected_archives=[med_zim, vet_zim])
    bite_hits = mgr.search_all("My child was bitten by a dog and is bleeding", limit=2)
    assert bite_hits[0].zim_id == "mdwiki_en_all_maxi"

    single_mgr = ZimCorpusManager(tmp_path / "zims2", public_base_url="", injected_archives=[med_zim])
    ten_hits = single_mgr.search_all("bite", limit=10)
    assert len(ten_hits) == 10

    # 4. Diversity cap never promotes a demoted vet hit ahead of a strong 3rd human page
    custom = sample_clinical_corpus / "pdfs" / "local_custom_pdfs"
    custom.mkdir(parents=True, exist_ok=True)
    (custom / "where-there-is-no-vet.md").write_text(
        "# Where There Is No Vet\n\n## Bleeding\nStop bleeding in animals with pressure.\n",
        encoding="utf-8",
    )
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")

    searcher = HybridCorpusSearcher(
        sample_clinical_corpus / "index" / "catalog.sqlite",
        public_base_url="",
        embedder=embedder,
    )
    bite_manual_hits = searcher.search("My child was bitten by a dog and is bleeding", top_k=4)
    assert bite_manual_hits
    assert not is_veterinary_doc(bite_manual_hits[0].doc_id, bite_manual_hits[0].title)

    # 5. Reader uses root-relative /emergency/pages/... even when PUBLIC_BASE_URL is a hostname
    cfg_host = load_settings(
        overrides={
            "CORPUS_ROOT": str(sample_clinical_corpus),
            "PUBLIC_BASE_URL": "http://stormlamp.local:8081",
        }
    )
    tc_host = TestClient(create_app(cfg_host, embedder=embedder))
    r = tc_host.get("/emergency/reader/msf-eonc/1")
    assert r.status_code == 200
    assert 'src="/emergency/pages/msf-eonc/page-0001.webp"' in r.text
    assert 'src="http://stormlamp.local:8081' not in r.text

    # 6. Static GitHub Pages builds for Binder, Prep, and Calc have zero /emergency hrefs
    binder_static = render_interactive_binder_html(modules, builtin_cards, standalone=True)
    prep_static = render_prep_planner_page(static_site=True)
    calc_static = render_calculators_page(static_site=True)
    for doc in (binder_static, prep_static, calc_static):
        assert 'href="/emergency' not in doc
        assert 'href="/kiwix' not in doc
    assert 'href="./prep/"' in binder_static
    assert 'href="./calc/"' in binder_static
    assert 'href="../calc/#water"' in prep_static
    assert 'href="../prep/"' in calc_static
    assert 'href="../"' in prep_static
    assert 'href="../"' in calc_static


def test_walkthrough_search_maps_cards_and_ui_regressions(
    sample_clinical_corpus: Path,
) -> None:
    from stormlamp.binder import render_interactive_binder_html
    from stormlamp.manifest import load_binder_modules_and_cards
    from stormlamp.pdf_layout import TextSpan, _cluster_visual_rows, _normalize_ws
    from stormlamp.prep_ui import render_prep_planner_page
    from stormlamp.search import build_safe_fts5_queries
    from stormlamp.server import _markdown_snippet_to_safe_html, _match_golden_cards

    # 1. PDF NFKC ligatures & zero-gap kerning splits
    assert _normalize_ws("Arti\ufb01cial de\ufb01ned \ufb01rst in\ufb02ammation") == (
        "Artificial defined first inflammation"
    )
    rows = _cluster_visual_rows(
        [
            TextSpan(top=100, left=50, width=80, height=14, text="disorder"),
            TextSpan(top=100, left=130.5, width=10, height=14, text="s."),
        ]
    )
    assert rows and rows[0][0].text == "disorders."
    # The same near-zero gap keeps its space when the PDF run ended with one (italic titles).
    rows = _cluster_visual_rows(
        [
            TextSpan(top=80, left=108, width=318, height=15, text="contributors to", space_after=True),
            TextSpan(top=80, left=427, width=117, height=15, text="A Book for Midwives"),
            TextSpan(top=80, left=544, width=99, height=15, text="do not assume", space_before=True),
        ]
    )
    assert rows and rows[0][0].text == "contributors to A Book for Midwives do not assume"

    # 2. US/UK medical spelling equivalence in strict FTS5 queries
    strict_q, broad_q = build_safe_fts5_queries("postpartum hemorrhage")
    assert '"hemorrhage" OR "haemorrhage"' in strict_q
    assert '"haemorrhage"' in broad_q

    # 3. Real corpus: UK-spelled chapter heading beats US-spelled footnote, and
    #    specific household multi-word query trims unrelated single-word noise
    custom = sample_clinical_corpus / "pdfs" / "local_custom_pdfs"
    custom.mkdir(parents=True, exist_ok=True)
    (custom / "uk-pph-chapter.md").write_text(
        "# Obstetric Reference\n\n"
        "## Early postpartum haemorrhage\n"
        "Early postpartum haemorrhage management: massage uterus, give oxytocin IM.\n\n"
        "## Footnotes\n"
        "Citation: Textbook of Postpartum Hemorrhage, well known reference.\n",
        encoding="utf-8",
    )
    (custom / "well-pump-notes.md").write_text(
        "# Well Pump Backup Notes\n\n"
        "- Breaker #14 feeds the submersible well pump (240V).\n",
        encoding="utf-8",
    )
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")

    searcher = HybridCorpusSearcher(
        sample_clinical_corpus / "index" / "catalog.sqlite",
        public_base_url="",
        embedder=embedder,
    )
    pph_hits = searcher.search("postpartum hemorrhage", top_k=4, doc_id="custom-uk-pph-chapter")
    assert pph_hits
    assert "Early postpartum haemorrhage" in pph_hits[0].section_heading

    well_hits = searcher.search("submersible well pump", top_k=6)
    assert [h.doc_id for h in well_hits] == ["custom-well-pump-notes"]

    # 4. Quick Emergency Card matcher covers acronyms & lay queries without false leaks
    modules, builtin_cards = load_binder_modules_and_cards(Path("binder"))
    assert any(c.code == "C1" for c in _match_golden_cards(builtin_cards, "cpr"))
    assert any(c.code == "C1" for c in _match_golden_cards(builtin_cards, "aed"))
    assert any(c.code == "B1" for c in _match_golden_cards(builtin_cards, "ors"))
    assert any(c.code == "H1" for c in _match_golden_cards(builtin_cards, "co detector"))
    assert any(c.code == "E1" for c in _match_golden_cards(builtin_cards, "evacuate"))
    assert any(c.code == "E1" for c in _match_golden_cards(builtin_cards, "wildfire"))
    assert any(c.code == "K1" for c in _match_golden_cards(builtin_cards, "heat stroke"))
    assert any(c.code == "M2" for c in _match_golden_cards(builtin_cards, "narcan"))
    assert all(c.code != "O2" for c in _match_golden_cards(builtin_cards, "burns"))
    assert all(c.code != "M3" for c in _match_golden_cards(builtin_cards, "postpartum hemorrhage"))

    # 5. Markdown snippet rendering + portal non-PDF button hiding + scoped quick cards
    rendered_md = _markdown_snippet_to_safe_html("# Main Title\n- First item\n- Second item")
    assert "<h4>Main Title</h4>" in rendered_md
    assert "<ul><li>First item</li><li>Second item</li></ul>" in rendered_md
    assert "# Main Title" not in rendered_md

    cfg = load_settings(
        overrides={
            "CORPUS_ROOT": str(sample_clinical_corpus),
            "PUBLIC_BASE_URL": "http://stormlamp.local:8081",
        }
    )
    tc = TestClient(create_app(cfg, embedder=embedder))

    # Water & Food scope does not surface medical bleeding quick cards
    wf_bleed = tc.get("/emergency/search", params={"q": "bleeding tourniquet", "scope": "water_food"})
    assert wf_bleed.status_code == 200
    assert "Matching Quick Cards" not in wf_bleed.text

    # Uploaded Markdown guide does not render a bogus Full PDF / PDF link
    well_search = tc.get("/emergency/search", params={"q": "submersible well pump"})
    assert well_search.status_code == 200
    assert "Well Pump Backup Notes" in well_search.text
    assert "Full PDF" not in well_search.text
    assert "# Well Pump Backup Notes" not in well_search.text

    manuals_page = tc.get("/emergency/manuals")
    assert manuals_page.status_code == 200
    well_row_idx = manuals_page.text.index('data-doc-id="custom-well-pump-notes"')
    well_row_end = manuals_page.text.index("</div>\n</div>", well_row_idx)
    assert ">PDF<" not in manuals_page.text[well_row_idx:well_row_end]
    pdf_row_idx = manuals_page.text.index('data-doc-id="msf-eonc"')
    pdf_row_end = manuals_page.text.index("</div>\n</div>", pdf_row_idx)
    assert ">PDF<" in manuals_page.text[pdf_row_idx:pdf_row_end]

    # 6. Offline Maps catalog exposes show_ai_chat and viewer normalizes tile_url cleanly
    cat = tc.get("/emergency/maps/catalog.json", headers={"Host": "192.168.1.50:8081"})
    assert cat.status_code == 200
    assert cat.json()["show_ai_chat"] is True
    viewer = tc.get("/emergency/maps")
    assert viewer.status_code == 200
    assert "function resolveTileUrl(" in viewer.text
    assert 'url: "pmtiles://" + origin + archive.tile_url' not in viewer.text

    # 7. Print margins on Prep Planner + human-readable binder footers without local URLs on static
    assert "@page { margin: 0.4in; }" in render_prep_planner_page(static_site=True)
    binder_static = render_interactive_binder_html(modules, builtin_cards, standalone=True)
    assert "[who-pocket-pediatrics]" not in binder_static
    assert "WHO Pocket Book of Hospital Care for Children" in binder_static
    assert "http://stormlamp.local:8081/maps" not in binder_static


def _hit_count(page: str) -> int:
    return page.count('<article class="hit">')


def test_search_says_so_when_no_page_contains_the_words(sample_clinical_corpus: Path) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")
    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
    searcher = HybridCorpusSearcher(
        sample_clinical_corpus / "index" / "catalog.sqlite",
        public_base_url="",
        embedder=embedder,
    )
    tc = TestClient(create_app(cfg, embedder=embedder))

    # The ranker itself is unchanged: it still returns nearest neighbours for nonsense.
    nonsense = "xqzv flurbo"
    neighbours = searcher.search(nonsense, top_k=8)
    assert searcher.keyword_matched_chunk_ids(nonsense, [h.chunk_id for h in neighbours]) == set()
    real = searcher.search("amoxicillin", top_k=8)
    assert real
    assert searcher.keyword_matched_chunk_ids("amoxicillin", [h.chunk_id for h in real])
    assert searcher.uses_semantic_embeddings is False

    # The page no longer presents those neighbours as "N manual pages".
    page = tc.get("/emergency/search", params={"q": nonsense}).text
    assert 'id="no-results"' in page
    assert "No page in your library mentions &ldquo;xqzv flurbo&rdquo;." in page
    assert "Check the spelling or try different words." in page
    assert _hit_count(page) == 0
    assert "manual page" not in page.split('class="res-meta">')[1].split("</span>")[0]
    assert "Core Quick Emergency Cards" in page

    # A real query is untouched: same pages, same order as the ranker returned.
    good = tc.get("/emergency/search", params={"q": "amoxicillin"}).text
    assert 'id="no-results"' not in good
    assert _hit_count(good) == len(real)

    # Inside one manual the message names the manual, not the library.
    inside = tc.get("/emergency/search", params={"q": nonsense, "doc": "msf-essential-drugs"}).text
    assert "No page in this manual mentions &ldquo;xqzv flurbo&rdquo;." in inside


def test_semantic_neighbours_are_listed_apart_and_never_counted(
    sample_clinical_corpus: Path,
) -> None:
    from stormlamp.server import _render_emergency_portal_html

    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")
    searcher = HybridCorpusSearcher(
        sample_clinical_corpus / "index" / "catalog.sqlite",
        public_base_url="",
        embedder=embedder,
    )
    neighbours = searcher.search("amoxicillin", top_k=3)
    assert neighbours

    # With a real embedding model the nearest pages may be a different-language or
    # synonym match, so they are shown, under a heading that says what they are.
    page = _render_emergency_portal_html(
        query="quemaduras",
        cards=[],
        matched_cards=[],
        tier1_hits=[],
        zim_hits=[],
        stats=searcher.stats(),
        closest_hits=neighbours,
    )
    assert 'id="no-results"' in page
    assert page.index('id="no-results"') < page.index('id="closest-pages"')
    assert "These pages do not mention your words." in page
    assert _hit_count(page) == len(neighbours)
    assert "manual page" not in page.split('class="res-meta">')[1].split("</span>")[0]
    # No quick card is shown, so these pages are all there is: the group starts open.
    word = "page" if len(neighbours) == 1 else "pages"
    assert (
        f'<details class="closest" id="closest-pages" open><summary>{len(neighbours)} {word} '
        "without your words</summary>" in page
    )


def test_typos_are_corrected_and_made_up_words_are_not(sample_clinical_corpus: Path) -> None:
    from stormlamp.binder import load_binder_modules_and_cards
    from stormlamp.server import _edits_between, _suggest_spelling

    assert _edits_between("bleading", "bleeding", 1) == 1
    assert _edits_between("chokign", "choking", 1) == 1  # swapped neighbours count once
    assert _edits_between("amoxicilin", "amoxicillin", 2) == 1
    assert _edits_between("fever", "burns", 2) is None

    _, cards = load_binder_modules_and_cards(Path("binder"))

    def nowhere(_term: str) -> bool:
        return False

    assert _suggest_spelling("bleading", cards, [], term_is_known=nowhere) == (
        "bleeding",
        ["bleading"],
    )
    assert _suggest_spelling("baby chokign", cards, [], term_is_known=nowhere) == (
        "baby choking",
        ["chokign"],
    )
    # Nothing close: leave it alone and let the page say there is no match.
    assert _suggest_spelling("xqzv flurbo", cards, [], term_is_known=nowhere) is None
    # A word the library does contain is never "corrected", however close a card word is.
    assert _suggest_spelling("bleading", cards, [], term_is_known=lambda _t: True) is None
    # A different ending of a card word is not a typo.
    assert _suggest_spelling("choked", cards, [], term_is_known=nowhere) is None
    # Short words are left alone: too many real words are one letter apart.
    assert _suggest_spelling("burs", cards, [], term_is_known=nowhere) is None

    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")
    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
    tc = TestClient(create_app(cfg, embedder=embedder))

    # Quick-card vocabulary: the typo now finds the bleeding card.
    page = tc.get("/emergency/search", params={"q": "bleading"}).text
    assert 'id="spelling-note"' in page
    assert "Showing results for <strong>bleeding</strong>." in page
    assert "Nothing in your library contains &ldquo;bleading&rdquo;." in page
    assert "Matching Quick Cards" in page
    assert 'value="bleading"' in page  # the box keeps what was typed
    assert "/emergency/search?q=bleading&amp;exact=1" in page

    # Library vocabulary: a misspelled drug name finds its pages.
    drug = tc.get("/emergency/search", params={"q": "amoxicilin"}).text
    assert "Showing results for <strong>amoxicillin</strong>." in drug
    assert _hit_count(drug) >= 1

    # The way back searches exactly what was typed.
    exact = tc.get("/emergency/search", params={"q": "bleading", "exact": "1"}).text
    assert 'id="spelling-note"' not in exact
    assert "Matching Quick Cards" not in exact

    # Correctly spelled queries get no note.
    assert 'id="spelling-note"' not in tc.get("/emergency/search", params={"q": "bleeding"}).text


def test_a_filter_never_hides_a_matching_quick_card_silently(sample_clinical_corpus: Path) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")
    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
    tc = TestClient(create_app(cfg, embedder=embedder))

    def outside(page: str) -> str:
        if 'id="cards-outside-filter"' not in page:
            return ""
        return page.split('id="cards-outside-filter"')[1].split("</div>")[0]

    # Household filter: the burns card is named and linked to the unfiltered results.
    household = tc.get("/emergency/search", params={"q": "burns", "scope": "household"}).text
    assert "Quick cards outside this filter:" in household
    assert '<span class="jp-code">C4</span>' in outside(household)
    assert 'href="/emergency/search?q=burns#burns-scalds"' in outside(household)
    assert "No page in your household guides mentions &ldquo;burns&rdquo;." in household
    assert "Search everything for &ldquo;burns&rdquo;</a>" in household

    # Medical filter: the gas card is outside it, so it is pointed to rather than dropped.
    medical = tc.get("/emergency/search", params={"q": "gas shutoff", "scope": "medical"}).text
    assert '<span class="jp-code">H1</span>' in outside(medical)

    # A card the filter already shows is not repeated in the pointer.
    med_bleed = tc.get("/emergency/search", params={"q": "bleeding", "scope": "medical"}).text
    assert "Matching Quick Cards" in med_bleed
    assert '<span class="jp-code">C3</span>' not in outside(med_bleed)

    # Unfiltered searches have no pointer.
    assert 'id="cards-outside-filter"' not in tc.get("/emergency/search", params={"q": "burns"}).text

    # The pill says what the filter really covers.
    assert ">Water, Food &amp; Power</a>" in household


def test_kiwix_filter_says_when_kiwix_is_not_set_up(sample_clinical_corpus: Path) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")
    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
    tc = TestClient(create_app(cfg, embedder=embedder))

    # The sample library has no ZIM files.
    page = tc.get("/emergency/search", params={"q": "cpr", "scope": "kiwix"}).text
    empty = page.split('id="no-results"')[1].split("</div>")[0]
    assert "The offline encyclopedia (Kiwix) is not set up on this Stormlamp" in empty
    assert "Search everything for &ldquo;cpr&rdquo;</a>" in empty
    assert "No page in" not in empty
    assert 'href="/kiwix/"' not in empty

    # An unfiltered miss no longer offers a Kiwix link that leads nowhere.
    miss = tc.get("/emergency/search", params={"q": "xqzv flurbo"}).text
    assert 'href="/kiwix/"' not in miss.split('id="no-results"')[1].split("</div>")[0]


def test_result_excerpts_are_short_and_highlight_the_search_words() -> None:
    from stormlamp.server import (
        _EXCERPT_CHAR_BUDGET,
        _highlight_terms,
        _markdown_snippet_to_safe_html,
        _search_excerpt_markdown,
    )

    filler = [f"Filler sentence number {i} about unrelated logistics and storage." for i in range(40)]
    passage = "\n".join(
        [
            "# Chapter 9",
            *filler[:20],
            "## Burn Dressings",
            "Cool the burn with running water for 20 minutes.",
            "| Depth | Sign |",
            "|---|---|",
            "| Partial | Blisters |",
            "| Full | White or charred |",
            *filler[20:],
        ]
    )
    excerpt = _search_excerpt_markdown(passage, ["burns"])
    # Starts at the heading above the first matching line, and is marked as cut both ways.
    assert excerpt.startswith("…\n\n## Burn Dressings\n\nCool the burn")
    assert excerpt.endswith("…")
    assert len(excerpt) < _EXCERPT_CHAR_BUDGET + 200
    assert len(excerpt) < len(passage) / 3
    # The table next to the match survives whole.
    rendered = _markdown_snippet_to_safe_html(excerpt)
    assert "<table>" in rendered and "<td>White or charred</td>" in rendered

    # A short passage is left as it is.
    short = "# Title\nOne line about burns."
    assert "…" not in _search_excerpt_markdown(short, ["burns"])

    # One enormous line (a page extracted as a single paragraph) is windowed on the match.
    blob = ("word " * 600) + "tourniquet above the wound " + ("word " * 600)
    windowed = _search_excerpt_markdown(blob, ["tourniquet"])
    assert "tourniquet above the wound" in windowed
    assert len(windowed) < _EXCERPT_CHAR_BUDGET + 10
    assert windowed.startswith("… ") and windowed.endswith(" …")

    marked = _highlight_terms(rendered, ["burns"])
    assert "<h4><mark>Burn</mark> Dressings</h4>" in marked
    assert "Cool the <mark>burn</mark> with" in marked
    # Tags and entities are never touched, and short words match whole words only.
    assert _highlight_terms("<p>Tom &amp; gas &lt; gastric</p>", ["amp", "gas"]) == (
        "<p>Tom &amp; <mark>gas</mark> &lt; gastric</p>"
    )
    assert _highlight_terms('<a href="/burns">x</a>', ["burns"]) == '<a href="/burns">x</a>'


def test_phone_results_page_drops_starter_chips_and_tagline(sample_clinical_corpus: Path) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")
    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
    tc = TestClient(create_app(cfg, embedder=embedder))

    results = tc.get("/emergency/search", params={"q": "baby choking"}).text
    home = tc.get("/emergency").text
    assert '<body class="has-query">' in results
    assert '<body class="no-query">' in home
    # The chips stay in the markup (desktop still shows them); phones hide them on results.
    assert 'class="topic-row"' in results
    phone_css = results.split("@media (max-width: 640px) {")[-1].split("</style>")[0]
    assert "body.has-query .topic-row," in phone_css
    assert "body.has-query header.site-hdr .subtitle { display: none; }" in phone_css


def test_pages_without_the_typed_words_are_folded_under_a_quick_card(
    sample_clinical_corpus: Path,
) -> None:
    custom = sample_clinical_corpus / "pdfs" / "local_custom_pdfs"
    custom.mkdir(parents=True, exist_ok=True)
    # Says "compressions" and "back" (synonyms the search adds) but never "cpr" or "choking".
    (custom / "ventilator-orders.md").write_text(
        "# Ventilator order set\n\nPneumatic compressions boots on both legs. "
        "Turn the patient onto the back every two hours.\n",
        encoding="utf-8",
    )
    (custom / "household-training.md").write_text(
        "# Household training log\n\nDana renewed the CPR class certificate in March.\n",
        encoding="utf-8",
    )
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")
    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
    searcher = HybridCorpusSearcher(
        sample_clinical_corpus / "index" / "catalog.sqlite",
        public_base_url="",
        embedder=embedder,
    )
    tc = TestClient(create_app(cfg, embedder=embedder))

    def open_part(page: str) -> str:
        results = page.split("pages that mention your words</h2>")[1]
        return results.split('<details class="closest"')[0]

    # The split is by typed word only, and nothing the wider test kept is lost.
    ranked = searcher.search("cpr", top_k=8)
    ids = [h.chunk_id for h in ranked]
    typed = searcher.keyword_matched_chunk_ids("cpr", ids, typed_only=True)
    related = searcher.keyword_matched_chunk_ids("cpr", ids)
    assert typed and typed < related
    by_id = {h.chunk_id: h for h in ranked}
    assert all("cpr" in by_id[c].content_markdown.lower() for c in typed)
    assert all("cpr" not in by_id[c].content_markdown.lower() for c in related - typed)

    # "cpr": the page that says CPR is listed; the synonym-only pages are folded and counted
    # apart, under the quick card.
    cpr = tc.get("/emergency/search", params={"q": "cpr"}).text
    assert "<h2>Matching Quick Cards (" in cpr
    assert "<h2>Manual pages that mention your words</h2>" in cpr
    assert _hit_count(open_part(cpr)) == len(typed)
    assert "Household training log" in open_part(cpr)
    assert "Ventilator order set" not in open_part(cpr)
    n_other = len(related - typed)
    other_word = "page" if n_other == 1 else "pages"
    assert (
        f'<details class="closest" id="closest-pages"><summary>{n_other} other {other_word} '
        "without your words</summary>" in cpr
    )
    assert "Ventilator order set" in cpr.split('<details class="closest"')[1]
    assert _hit_count(cpr) == len(related)
    meta = cpr.split('class="res-meta">')[1].split("</span>")[0]
    assert meta.startswith(f"{len(typed)} manual page")

    # "heimlich": no page says it, though some say "choking" or "back". The card stands
    # alone, and the message points up to it.
    choking = tc.get("/emergency/search", params={"q": "heimlich"}).text
    assert "<h2>Matching Quick Cards (" in choking
    assert "<strong>No page in your library mentions &ldquo;heimlich&rdquo;.</strong>" in choking
    assert "Only the quick cards above matched." in choking
    assert "The quick cards are below" not in choking
    assert choking.split('class="res-meta">')[1].startswith("No manual pages")
    assert _hit_count(open_part(choking)) == 0
    assert '<details class="closest" id="closest-pages"><summary>' in choking
    assert " other " not in choking.split('id="closest-pages">')[1].split("</summary>")[0]

    # A word found on nearly every page ("not") does not make a page a match by itself.
    from stormlamp.search import build_typed_words_fts5_query

    assert build_typed_words_fts5_query("not breathing") == '"breathing"'
    assert build_typed_words_fts5_query("not") == '"not"'

    # Searching inside one manual shows no quick card, so its other pages start open.
    doc_id = next(h.doc_id for h in ranked if "Ventilator" in h.title)
    inside = tc.get("/emergency/search", params={"q": "cpr", "doc": doc_id}).text
    assert "<strong>No page in this manual mentions &ldquo;cpr&rdquo;.</strong>" in inside
    assert '<details class="closest" id="closest-pages" open>' in inside


def _phone_css(page: str, marker: str) -> str:
    """Return the `@media (max-width: 640px)` block that contains `marker`."""
    for rest in page.split("@media (max-width: 640px) {")[1:]:
        depth, block = 1, ""
        for ch in rest:
            depth += {"{": 1, "}": -1}.get(ch, 0)
            if depth == 0:
                break
            block += ch
        if marker in block:
            return block
    raise AssertionError(f"no phone block contains {marker!r}")


def test_phone_nav_links_and_lookup_chips_are_thumb_sized(sample_clinical_corpus: Path) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")
    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
    tc = TestClient(create_app(cfg, embedder=embedder))
    home = tc.get("/emergency").text
    # 27px nav links and 26px lookup chips were too small to hit reliably on a phone.
    nav = _phone_css(home, ".navlinks a {")
    assert "min-height: 40px;" in nav.split(".navlinks a {")[1].split("}")[0]
    chips = _phone_css(home, ".topic-chip {")
    assert "min-height: 38px;" in chips.split(".topic-chip {")[1].split("}")[0]


def test_phone_manual_row_buttons_are_thumb_sized(sample_clinical_corpus: Path) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")
    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
    tc = TestClient(create_app(cfg, embedder=embedder))
    # Manuals list: Read / PDF buttons are thumb-sized (destructive Remove lives on /emergency/upload).
    rows = _phone_css(tc.get("/emergency/manuals").text, ".row-read, .row-pdf {")
    rule = rows.split(".row-read, .row-pdf {")[1]
    assert "min-height: 40px;" in rule.split("}")[0]
    assert ".doc-acts { flex-wrap: wrap; white-space: normal; gap: 0.4rem; }" in rows
    # Upload page: the same buttons on "your manuals" and on a finished upload.
    up = _phone_css(tc.get("/emergency/upload").text, ".c-confirm, .c-cancel, .job-act {")
    rule = up.split(".c-btn, .c-del, .c-confirm, .c-cancel, .job-act {")[1]
    assert "min-height: 40px;" in rule.split("}")[0]
    # The hidden "Remove" button stays hidden while its confirmation is showing.
    assert ".c-del[hidden] { display: none; }" in up


def test_phone_reader_shows_the_page_right_after_the_controls(sample_clinical_corpus: Path) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")
    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
    tc = TestClient(create_app(cfg, embedder=embedder))
    page = tc.get("/emergency/reader/msf-eonc/1").text
    phone = _phone_css(page, ".reader-wrap {")
    # Controls, then the scan, then the warning, the search box and the extracted text.
    order = [
        ".reader-bar { order: 1; }",
        ".scan-frame { order: 2;",
        ".callout-warn { order: 3;",
        ".doc-search { order: 4; }",
        "details.extracted { order: 5;",
    ]
    assert all(rule in phone for rule in order)
    assert ".reader-panel { display: contents; }" in phone
    # A page with no scan shows its text straight after the controls.
    assert ".no-scan details.extracted { order: 3; }" in phone
    has_scan = 'class="scan-frame"' in page
    assert ('<div class="wrap reader-wrap">' in page) == has_scan
    assert ('<div class="wrap reader-wrap no-scan">' in page) != has_scan
    # Desktop keeps "Open PDF" in the controls; the copy under the scan is phone-only.
    assert page.index(".scan-pdf { display: none; }") < page.index(".reader-wrap { display: flex;")
    assert ".scan-pdf { display: inline-flex;" in phone
    assert 'class="btn pager-pdf"' in page


def test_kiwix_is_labelled_encyclopedia_for_readers(sample_clinical_corpus: Path) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")
    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
    tc = TestClient(create_app(cfg, embedder=embedder))
    home = tc.get("/emergency").text
    # The nav link and the search filter say what it is; the address is unchanged.
    assert '<a href="/kiwix/">Encyclopedia</a>' in home
    assert ">Kiwix<" not in home
    results = tc.get("/emergency/search", params={"q": "burns"}).text
    assert ">Encyclopedia</" in results and ">Kiwix<" not in results
    manuals = tc.get("/emergency/manuals").text
    assert '<a href="/kiwix/">Encyclopedia</a>' in manuals and ">Kiwix<" not in manuals
    viewer = (Path("src/stormlamp/static/maps") / "viewer.html").read_text(encoding="utf-8")
    assert 'href="/emergency">Library</a>' in viewer and ">Kiwix<" not in viewer
    # The owner still learns the software's name where it matters: when it is not set up.
    empty = tc.get("/emergency/search", params={"q": "burns", "scope": "kiwix"}).text
    assert "The offline encyclopedia (Kiwix) is not set up on this Stormlamp" in empty


def test_slice1_card_matching_ors_reconciliation_nifog_category_and_zim_domain_ranking(
    sample_clinical_corpus: Path,
) -> None:
    from stormlamp.manifest import load_golden_minute_cards
    from stormlamp.server import _match_acute_chat_quick_cards, _match_golden_cards
    from stormlamp.zim_search import (
        _zim_domain_multiplier,
        classify_zim_domain,
        detect_query_domains,
    )

    cards = load_golden_minute_cards(Path("binder"))

    # 1. Bio/respirator search and conversational bio prompts match K2 and never C5, H2, or U1
    bio_short = _match_golden_cards(cards, "N95 respirator decontamination airborne isolation")
    bio_short_ids = [c.id for c in bio_short]
    assert "air-radiation-shelter" in bio_short_ids
    assert "poisoning-overdose" not in bio_short_ids
    assert "electrical-gas-co" not in bio_short_ids
    assert "highrise-fire-evacuation" not in bio_short_ids

    bio_long = _match_golden_cards(
        cards,
        "A severe novel airborne respiratory virus outbreak has hit our city and pharmacies are out "
        "of N95 masks. How do we safely rotate and reuse the few N95 respirators we have, set up a "
        "clean-air isolation room in a 2nd-floor apartment if one of us gets sick, and what warning "
        "signs mean home care is no longer enough?",
    )
    bio_long_ids = [c.id for c in bio_long]
    assert "air-radiation-shelter" in bio_long_ids
    assert "poisoning-overdose" not in bio_long_ids
    assert "electrical-gas-co" not in bio_long_ids
    assert "highrise-fire-evacuation" not in bio_long_ids

    # 2. Acute chat quick-card preview triggers strictly on 60-second emergencies, not routine prep/repairs
    acute_hits = _match_acute_chat_quick_cards(
        cards,
        "My partner has a deep spurting calf laceration and a major scald burn across the forearm",
    )
    assert [c.code for c in acute_hits] == ["C3", "C4"]
    assert _match_acute_chat_quick_cards(cards, "How do we rotate N95 respirators in an apartment?") == []
    assert (
        _match_acute_chat_quick_cards(
            cards, "How much bleach disinfects 5 gallons of stored water?"
        )
        == []
    )

    # 3. Conversational bio queries detect medical/disaster ZIM domains and outrank Wikipedia/SE
    domains = detect_query_domains("airborne respiratory virus N95 respirator clean-air isolation room")
    assert "medical" in domains
    med_mult = _zim_domain_multiplier(classify_zim_domain("mdwiki_en_all_2025-11"), domains)
    dis_mult = _zim_domain_multiplier(classify_zim_domain("zimgit-post-disaster_en_2024-05"), domains)
    wiki_mult = _zim_domain_multiplier(classify_zim_domain("wikipedia_en_all_maxi_2025-08"), domains)
    se_mult = _zim_domain_multiplier(
        classify_zim_domain("movies.stackexchange.com_en_all_2025-10"), domains
    )
    assert med_mult > wiki_mult
    assert dis_mult > wiki_mult
    assert wiki_mult > se_mult

    # 4. /emergency/search ORS reconciliation note & /emergency/manuals DHS NIFOG category override
    from pdf_helpers import PdfPageSpec, PdfTextItem, write_fixture_manifest, write_real_pdf

    nifog_pdf = (
        sample_clinical_corpus
        / "pdfs"
        / "tier1_water_food_canning_comms"
        / "dhs-cisa-nifog-v2.01.pdf"
    )
    write_real_pdf(
        nifog_pdf,
        [PdfPageSpec(items=[PdfTextItem(72, 720, "NIFOG VHF Interoperability Simplex 155.160 MHz")])],
    )
    manifest = load_manifest(write_fixture_manifest(sample_clinical_corpus))
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")
    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})
    tc = TestClient(create_app(cfg, embedder=embedder))

    ors_html = tc.get("/emergency/search", params={"q": "oral rehydration sugar salt"}).text
    assert 'id="ors-reconciliation-note"' in ors_html
    assert "6 level teaspoons white sugar (30 g) + 1/2 level teaspoon table salt (2.5 g)" in ors_html

    # Verify dhs-nifog manifest artifact carries category override "comms_power"
    nifog_arts = [
        art
        for pack in manifest.packs
        for art in pack.artifacts
        if art.doc_id == "dhs-nifog"
    ]
    assert len(nifog_arts) == 1 and nifog_arts[0].category == "comms_power"
    manuals_html = tc.get("/emergency/manuals").text
    assert "Comms &amp; Operations" in manuals_html


def test_slice2_encyclopedia_shell_mobile_reader_trim_and_subnav(
    sample_clinical_corpus: Path,
) -> None:
    manifest = load_manifest(sample_clinical_corpus / "manifest.toml")
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, sample_clinical_corpus, embedder=embedder, parser_backend="poppler-xml")
    cfg = load_settings(overrides={"CORPUS_ROOT": str(sample_clinical_corpus)})

    tc = TestClient(
        create_app(
            cfg,
            embedder=embedder,
            injected_zim_archives=[
                _CountingFakeZim(
                    "wikipedia_en_all_maxi",
                    [("A/Water", "Water", 0.90, "<p>General chemistry of water.</p>")],
                ),
                _CountingFakeZim(
                    "mdwiki_en_all_maxi",
                    [
                        (
                            "A/Oral_rehydration_therapy",
                            "Oral rehydration therapy",
                            0.88,
                            "<p>WHO low-osmolarity oral rehydration solution.</p>",
                        )
                    ],
                ),
                _CountingFakeZim(
                    "zimgit-water_en",
                    [
                        (
                            "A/Chlorine_dosing",
                            "Chlorine water disinfection",
                            0.87,
                            "<p>Household bleach dosing for emergency drinking water.</p>",
                        )
                    ],
                ),
            ],
        )
    )

    # 1. Bare /kiwix redirects to /kiwix/
    redir = tc.get("/kiwix", follow_redirects=False)
    assert redir.status_code == 307 and redir.headers["location"] == "/kiwix/"

    # 2. /kiwix/ serves Stormlamp's Encyclopedia directory with Medical/Disaster archives first
    enc_home = tc.get("/kiwix/")
    assert enc_home.status_code == 200
    assert "Offline Encyclopedia" in enc_home.text
    assert 'href="/kiwix/" class="active" aria-current="page">Encyclopedia</a>' in enc_home.text
    assert "Medical, Disaster &amp; Veterinary" in enc_home.text
    assert enc_home.text.index("mdwiki") < enc_home.text.index("wikipedia")

    # 3. Cross-ZIM search on /kiwix/?q=... searches all archives and supports per-ZIM filtering
    enc_search = tc.get("/kiwix/", params={"q": "water disinfection rehydration"})
    assert enc_search.status_code == 200
    assert "Chlorine water disinfection" in enc_search.text
    assert "/kiwix/?open=%2Fkiwix%2Fcontent%2Fzimgit-water_en%2FA%2FChlorine_dosing" in enc_search.text

    scoped_search = tc.get("/kiwix/", params={"q": "water", "zim": "zimgit-water_en"})
    assert "Chlorine water disinfection" in scoped_search.text
    assert "General chemistry of water" not in scoped_search.text

    # 4. Framed reader (/kiwix/?open=/kiwix/content/...) keeps sticky Stormlamp bar + frame-src 'self'
    framed = tc.get(
        "/kiwix/",
        params={"open": "/kiwix/content/mdwiki_en_all_maxi/A/Oral_rehydration_therapy"},
    )
    assert framed.status_code == 200
    assert "frame-src 'self'" in framed.headers["content-security-policy"]
    assert (
        'id="kiwix-frame" src="/kiwix/content/mdwiki_en_all_maxi/A/Oral_rehydration_therapy"'
        in framed.text
    )
    assert 'href="/emergency">Library</a>' in framed.text
    assert 'href="/emergency/maps">Maps</a>' in framed.text

    # Unsafe external or traversal `open=` values are rejected back to the directory view
    for unsafe_open in (
        "https://evil.example/phish",
        "//evil.example/phish",
        "/kiwix/content/../../etc/passwd",
        "javascript:alert(1)",
    ):
        rejected = tc.get("/kiwix/", params={"open": unsafe_open})
        assert rejected.status_code == 200
        assert 'id="kiwix-frame"' not in rejected.text
        assert "frame-src 'self'" not in rejected.headers["content-security-policy"]

    # /kiwix/viewer serves the hash-driven framed reader
    viewer_frame = tc.get("/kiwix/viewer")
    assert viewer_frame.status_code == 200
    assert "frame-src 'self'" in viewer_frame.headers["content-security-policy"]
    assert 'id="kiwix-frame"' in viewer_frame.text

    # 5. Reader page exposes 1-tap Trim Margins toggle + <=480px auto-open Extracted text & tables
    reader = tc.get("/emergency/reader/msf-eonc/1").text
    assert 'id="scan-trim-btn"' in reader
    assert ">Trim Margins</button>" in reader
    assert "stormlamp.readerTrimMargins" in reader
    assert "if (window.innerWidth <= 480)" in reader

    # 6. Mobile sub-nav wraps cleanly instead of clipping "Encyclop"
    phone_subnav = _phone_css(reader, ".subnav {")
    assert "flex-wrap: wrap;" in phone_subnav
    assert "overflow-x: auto" not in phone_subnav

    # 7. Caddyfile routes /kiwix, /kiwix/, and /kiwix/viewer to tool-server
    caddyfile = Path("caddy/Caddyfile").read_text(encoding="utf-8")
    assert "@kiwix_shell path /kiwix /kiwix/ /kiwix/viewer" in caddyfile
    assert "reverse_proxy kiwix-serve:8082" in caddyfile




def test_card_context_in_library_chat_and_tool_results(tmp_path: Path) -> None:
    from stormlamp.cards import _match_acute_chat_quick_cards, _match_golden_cards
    from stormlamp.manifest import load_golden_minute_cards

    cfg = load_settings(overrides={"CORPUS_ROOT": str(tmp_path), "LLM_MODE": "local"})
    cards = load_golden_minute_cards(cfg.binder_dir)
    with TestClient(create_app(cfg)) as client:
        for query, code in [
            ("newborn not breathing", "OB2"),
            ("Baby just born. Not breathing.", "OB2"),
            ("Newborn! Not breathing", "OB2"),
            ("My wife just gave birth and the baby is not breathing", "OB2"),
            ("Mother is not breathing after delivery", "C1"),
            ("My wife just gave birth and is not breathing", "C1"),
            ("The newborn is fine but mom is not breathing", "C1"),
            ("I just delivered a package and my dad stopped breathing", "C1"),
            ("The baby was just born limp and not breathing or crying!", "OB2"),
            ("baby not breathing", "I2"),
            ("6-month-old infant isn't breathing", "I2"),
            ("adult not breathing", "C1"),
        ]:
            expected = next(c for c in cards if c.code == code)
            page = client.get("/emergency/search", params={"q": query}).text
            first = page.split('<article class="emerg-card" id="', 1)[1].split("</article>", 1)[0]
            assert first.startswith(expected.id + '"')
            preview = client.get("/emergency/chat/api/quick-cards", params={"q": query}).json()["cards"]
            assert preview[0]["code"] == code
            assert preview[0]["use_when"] == expected.use_when
            tool = client.post("/tools/search_library", json={"query": query}).json()
            assert tool["golden_minute_cards"][0]["id"] == expected.id
            assert expected.use_when in tool["wrapped_context"]
            offline = client.post(
                "/v1/chat/completions",
                json={
                    "model": "stormlamp-offline-only",
                    "messages": [{"role": "user", "content": query}],
                },
            ).json()["choices"][0]["message"]["content"]
            assert expected.title in offline.split("#### ")[1]
            assert expected.use_when in offline.split("#### ")[1]
            if code == "I2":
                assert first.index("Card OB2") < first.index("first-act")
    for query in ("newborn", "baby not crying"):
        assert not _match_acute_chat_quick_cards(cards, query)
    for query in ("newborn puppy not breathing", "newborn puppies not breathing"):
        assert not _match_acute_chat_quick_cards(cards, query)
        pet_results = _match_golden_cards(cards, query)
        assert not {"I2", "OB2", "C1"}.intersection(c.code for c in pet_results)
    assert not is_veterinary_query("a newborn puppy bit my son")
    assert not _match_golden_cards(cards, "newborn not breathing", categories=("unrelated",))
