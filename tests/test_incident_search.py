"""Regression checks for incident searches across the library and quick cards."""

from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from stormlamp.cards import _match_acute_chat_quick_cards, _match_golden_cards
from stormlamp.config import load_settings, repo_root
from stormlamp.emergency_eval import load_eval_cases
from stormlamp.fetcher import fetch_packs, verify_corpus
from stormlamp.ingest import ensure_catalog_schema, ingest_corpus
from stormlamp.manifest import load_golden_minute_cards, load_manifest
from stormlamp.search import (
    HashedClinicalEmbedder,
    HybridCorpusSearcher,
    expand_query_tokens,
    reference_pages,
)
from stormlamp.server import create_app

BREECH = ("hesperian-wwhnd", 102)
CRUSH = ("stormlamp-household-first-aid", 1)


def test_incident_phrases_and_false_matches() -> None:
    for question in (
        "The baby is coming feet-first",
        "Baby's bottom is coming out first",
        "She is pushing and I see feet instead of a head",
        "Breech delivery",
        "Breech delivery, the body was born but the head is stuck",
        "Mom is pushing and a foot is showing",
        "She is in labor and a foot is sticking out.",
    ):
        assert reference_pages(question) == (BREECH,)
    for question in (
        "Crush syndrome",
        "I'm pinned under a fallen tree.",
        "His leg is trapped under a beam. How do we avoid making it worse?",
        "Should I tie a belt around his leg before we lift the beam off him?",
        "We got the bookshelf off her after two hours and she feels fine. Does she need a doctor?",
        "Someone is stuck under a fallen tree with both legs caught.",
        "Her legs are trapped under the rubble",
        "The car is stuck and the driver's legs are trapped under a beam",
        "His friend is pinned under a beam",
        "A wall fell on his legs 4 hours ago",
        "My brother is pinned under a truck",
    ):
        assert reference_pages(question) == (CRUSH,)
    for question in (
        "Crush my medication?",
        "Should a breech baby be turned before labor?",
        "How do I stop tools being crushed between two pallets?",
        "Crushing chest pain",
        "Should I crush garlic before canning?",
        "How do I prevent my child getting trapped between bed rails?",
        "Earthquake drill. What if my legs are trapped under a desk?",
        "My neighbor's truck is trapped under rubble.",
        "He jumped feet first into the water",
        "What if my dog is having a breech birth?",
        "How do I turn a breech baby at 35 weeks?",
        "My baby stopped breathing after a breech birth",
    ):
        assert not reference_pages(question)
        assert {"lovset", "extrication"}.isdisjoint(expand_query_tokens(question)[1])
    assert "entrapment" in expand_query_tokens("Pinned under a truck")[1]
    assert not reference_pages("Pinned under a truck")
    cards = load_golden_minute_cards(repo_root() / "binder")
    for question, card in (
        ("Legs crushed under a beam and severe bleeding", "severe-bleeding"),
        ("Crushing chest pain", "stroke-chest-seizure-glucose"),
        ("Crushing chest pain, can he take aspirin tablets?", "stroke-chest-seizure-glucose"),
        ("Crushing chest pain and I cannot breathe", "stroke-chest-seizure-glucose"),
        ("A newborn is not breathing after a breech birth", "newborn-breathing"),
    ):
        assert _match_golden_cards(cards, question)[0].id == card


def test_close_calls_keep_the_right_context() -> None:
    assert reference_pages("Rattlesnake bit him an hour ago, should I use a tourniquet?") == (
        ("stormlamp-household-first-aid", 3),
    )
    assert reference_pages("Paramedic on scene. Patient trapped under a slab. IV fluids?")[0] == (
        "jts-crush-syndrome",
        2,
    )
    assert reference_pages("She's 2 and her chest is sucking in under the ribs when she breathes") == (
        ("msf-clinical-guidelines", 95),
    )
    assert reference_pages("Tooth abscess, neck swelling, worried about his airway") == (
        ("dod-sof-medical-obgyn", 282),
    )
    assert reference_pages("36 weeks pregnant, had a seizure and is now unresponsive") == (
        ("who-impac-pregnancy", 194),
    )
    assert not reference_pages("My toddler swallowed unknown pills")
    assert not reference_pages("A splinter got stuck under my daughter's fingernail")


def test_subject_and_urgency_across_search_and_chat() -> None:
    cards = load_golden_minute_cards(repo_root() / "binder")
    fall = _match_golden_cards(cards, "My son fell feet first into cold water")
    assert not {"water-ors", "birth-imminent"}.intersection(c.id for c in fall)
    assert _match_golden_cards(cards, "Our dog is bleeding after giving birth")[0].id == "pet-emergency"
    for query, first in (
        ("My 7 month old got a piece of banana stuck and isn't making any sound", "infant-choking"),
        ("My four year old is choking on a grape", "choking"),
        ("Bee sting and his throat is closing. He says he's choking", "anaphylaxis-epipen"),
        ("My son isn't breathing", "cpr-aed"),
        ("My 3 week old stopped breathing", "infant-cpr"),
        ("The newborn is choking", "infant-choking"),
        ("My husband is choking on steak and he's holding the baby", "choking"),
        ("History of peanut allergy, now his throat is closing", "anaphylaxis-epipen"),
        ("My toddler swallowed unknown pills", "poisoning"),
        ("My son swallowed a button battery", "poisoning"),
        ("She gave birth an hour ago and now there is heavy bleeding", "birth-emergencies"),
        ("A severe scald burn on his foot", "burns-scalds"),
        ("The baby is coming, but a loop of cord is hanging out", "birth-emergencies"),
        ("The baby is coming feet first and mom is bleeding heavily", "severe-bleeding"),
        ("Her legs are trapped under a tree and she has no pulse", "cpr-aed"),
    ):
        for match in (_match_golden_cards, _match_acute_chat_quick_cards):
            assert match(cards, query)[0].id == first, query

    for query in (
        "My baby is breech at 34 weeks. Will it turn?",
        "My baby fell feet first off the couch.",
        "What if my dog is having a breech birth?",
        "There is a splinter stuck under my daughter's fingernail.",
        "Our neighbor's truck is trapped under rubble. How do we tow it?",
        "Can I crush my mom's pills so she can swallow them?",
        "Should I use a tourniquet for a rattlesnake bite two hours ago?",
        "Can we give our son an unknown white pill for chest pain?",
        "Can we taste the stew if the jar spurted foam when we opened it?",
        "She had anaphylaxis to penicillin in the past. Can she take amoxicillin?",
        "The placenta is stuck but there is no heavy bleeding.",
    ):
        assert not _match_acute_chat_quick_cards(cards, query), query
        assert not _match_golden_cards(cards, query), query


def test_first_aid_guide_is_pinned_and_readable_offline(tmp_path: Path) -> None:
    manifest = load_manifest(repo_root() / "manifest.toml")
    pack = manifest.get_pack("tier1_household_safety")
    assert pack.default_enabled
    guide = next(a for a in pack.artifacts if a.doc_id == CRUSH[0])
    assert guide.url.startswith("local://") and guide.sha256 and guide.category == "trauma_pcc"
    manifest = replace(manifest, packs=(replace(pack, artifacts=(guide,)),))
    fetch_packs(manifest, tmp_path, repo_base=repo_root())
    assert verify_corpus(manifest, tmp_path)[0].status == "verified"

    cfg = load_settings(overrides={"CORPUS_ROOT": str(tmp_path), "LLM_MODE": "none"})
    embedder = HashedClinicalEmbedder()
    ingest_corpus(manifest, tmp_path, embedder=embedder, dpi=150)
    with TestClient(create_app(cfg, embedder=embedder)) as client:
        for page, query in enumerate(
            ("My friend's legs are trapped under a truck", "Sucking chest wound", "Rattlesnake bite"),
            1,
        ):
            html = client.get("/emergency/search", params={"q": query}).text
            link = f"/emergency/reader/{guide.doc_id}/{page}"
            assert link in html.split("</aside>", 1)[0]
            assert "Matching Quick Cards" not in html
            assert client.get(link).status_code == 200
            scan = client.get(f"/emergency/pages/{guide.doc_id}/page-{page:04d}.webp")
            assert scan.status_code == 200 and scan.content[8:12] == b"WEBP"


def test_incident_retrieval_and_reader_links(tmp_path: Path) -> None:
    cfg = load_settings(overrides={"CORPUS_ROOT": str(tmp_path), "LLM_MODE": "none"})
    prompts = {c.id: c.prompt for c in load_eval_cases(cfg.eval_cases_path)}
    checks = (
        ("ob-06-emergency-breech", BREECH, "obstetrics", "What to do for a breech birth"),
        ("tr-05-crush-syndrome-rubble", CRUSH, "trauma_pcc", "Remove the weight"),
        ("ob-06-emergency-breech", ("hesperian-wtind", 315), "pharmacology_peds", "Breech birth"),
        ("ob-06-emergency-breech", ("dog-care", 5), "custom", "Dog having a breech birth"),
    )
    conn = ensure_catalog_schema(cfg.index_db_path)
    for case, (doc, page), category, topic in checks:
        conn.execute(
            "INSERT INTO documents VALUES (?,?,?,1,?,'curated_clinical','demo.pdf','',?,'demo','')",
            (doc, category, doc, category, page),
        )
        # The first chunk on the correct page is an unrelated passage with an exact match.
        for i, body in enumerate((prompts[case], topic)):
            cid = f"{doc}-{i}"
            conn.execute(
                "INSERT INTO chunks VALUES (?,?,?,?,?,?,'',?,0,0,'')",
                (cid, doc, category, doc, page, page, body),
            )
            conn.execute("INSERT INTO chunks_fts VALUES (?,?,?,'',?)", (cid, doc, doc, body))
    conn.commit()
    conn.close()
    embedder = HashedClinicalEmbedder()
    searcher = HybridCorpusSearcher(cfg.index_db_path, public_base_url="", embedder=embedder)
    cards = load_golden_minute_cards(cfg.binder_dir)
    equipment = "My neighbor's truck is trapped under rubble. How can I remove the weight?"
    assert all(h.doc_id != CRUSH[0] for h in searcher.search(equipment, top_k=5))
    assert searcher.search(equipment, doc_id=CRUSH[0])[0].doc_id == CRUSH[0]
    pet = "What if my dog is having a breech birth?"
    assert {h.doc_id for h in searcher.search(pet, top_k=5)} == {"dog-care"}
    assert not searcher.search(pet, category="pharmacology_peds")
    assert searcher.search(pet, doc_id=BREECH[0])[0].doc_id == BREECH[0]
    assert not _match_acute_chat_quick_cards(cards, "My dog is in labor. A puppy's shoulders are stuck")
    with TestClient(create_app(cfg, embedder=embedder)) as client:
        for case, (doc, page), _, topic in checks[:2]:
            query = prompts[case]
            hit = searcher.search(query, top_k=5)[0]
            assert (hit.doc_id, hit.page_start, hit.content_markdown) == (doc, page, topic)
            assert not _match_golden_cards(cards, query)
            assert not searcher.search(query, pack_id="local_custom_pdfs")
            other_doc = CRUSH[0] if doc == BREECH[0] else BREECH[0]
            assert all(h.doc_id == other_doc for h in searcher.search(query, doc_id=other_doc))
            html = client.get("/emergency/search", params={"q": query, "exact": 1}).text
            assert "Matching Quick Cards" not in html
            assert f"/emergency/reader/{doc}/{page}" in html.split("</aside>", 1)[0]
