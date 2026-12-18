"""Shared deterministic fixtures: real multi-page PDF 1.4 generator + clinical test corpus."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from pdf_helpers import PdfPageSpec, PdfTextItem, write_fixture_manifest, write_real_pdf


@pytest.fixture(autouse=True)
def _basic_search_models(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run on the built-in hashed search model with no reranker unless a test opts in.

    A named search model that isn't on disk stops setup commands (`ingest`, `fetch`), so
    tests say which model they mean instead of relying on the old silent fallback.
    """
    monkeypatch.setenv("EMBED_MODEL_NAME", "hashed")
    monkeypatch.setenv("RERANK_MODEL_NAME", "none")


@pytest.fixture()
def sample_clinical_corpus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create a realistic miniature CORPUS_ROOT with obstetric, dosing, canning & trauma PDFs."""
    corpus_root = tmp_path / "offgrid-corpus"

    # 1. Obstetrics PDF (Page 1: Shoulder Dystocia + diagram; Page 2: Newborn Golden Minute + PPH)
    ob_pdf = (
        corpus_root / "pdfs" / "tier1_obstetrics_midwifery" / "msf-essential-obstetric-and-newborn-care.pdf"
    )
    write_real_pdf(
        ob_pdf,
        [
            PdfPageSpec(
                draw_diagram_box=True,
                items=[
                    PdfTextItem(
                        72, 735, "Chapter 7: Shoulder Dystocia Emergency Maneuvers", size=15, bold=True
                    ),
                    PdfTextItem(
                        72,
                        705,
                        "Figure 7.1: McRoberts Maneuver and Suprapubic Hand Position",
                        size=11,
                        bold=True,
                    ),
                    PdfTextItem(
                        72,
                        505,
                        "Shoulder dystocia: the baby's shoulders are stuck after the head delivers.",
                    ),
                    PdfTextItem(
                        72,
                        485,
                        "Turtle sign: fetal head delivers then retracts tightly against maternal perineum.",
                    ),
                    PdfTextItem(
                        72,
                        465,
                        "1. McRoberts maneuver: hyperflex both maternal thighs tightly against abdomen.",
                    ),
                    PdfTextItem(
                        72,
                        445,
                        "2. Suprapubic pressure: apply firm downward pressure just above pubic bone.",
                    ),
                    PdfTextItem(
                        72,
                        425,
                        "CONTRAINDICATION: NEVER apply fundal pressure; risks uterine rupture.",
                        bold=True,
                    ),
                ],
            ),
            PdfPageSpec(
                draw_diagram_box=True,
                items=[
                    PdfTextItem(72, 735, "Golden Minute Newborn Resuscitation and PPH", size=15, bold=True),
                    PdfTextItem(
                        72, 705, "Action Plan Diagram: Helping Babies Breathe within 60 seconds", bold=True
                    ),
                    PdfTextItem(
                        72,
                        485,
                        "Dry newborn thoroughly, discard wet cloth, position sniffing head, "
                        "ventilate room air at 40-60 breaths/min.",
                    ),
                    PdfTextItem(
                        72,
                        465,
                        "Postpartum hemorrhage PPH: uterine massage, oxytocin 10 IU IM or "
                        "misoprostol 800 mcg, empty bladder, bimanual compression.",
                    ),
                    PdfTextItem(
                        72,
                        445,
                        "Eclampsia seizure: left lateral position and magnesium sulfate loading dose.",
                    ),
                    PdfTextItem(
                        72,
                        425,
                        "Emergency breech delivery: hands-off until umbilicus; Lovset maneuver for arms "
                        "and Mauriceau maneuver with suprapubic pressure for aftercoming head.",
                    ),
                ],
            ),
        ],
    )

    # 2. Pharmacology & Pediatrics PDF with a real 4-column mg/kg table!
    rx_pdf = corpus_root / "pdfs" / "tier1_clinical_pharmacology_peds_dental" / "msf-essential-drugs.pdf"
    write_real_pdf(
        rx_pdf,
        [
            PdfPageSpec(
                items=[
                    PdfTextItem(
                        72,
                        735,
                        "Pediatric Oral Amoxicillin Dosing Table (Severe Pneumonia)",
                        size=14,
                        bold=True,
                    ),
                    PdfTextItem(72, 700, "Weight Band", bold=True),
                    PdfTextItem(195, 700, "Dose (mg)", bold=True),
                    PdfTextItem(310, 700, "250 mg/5 mL Susp", bold=True),
                    PdfTextItem(455, 700, "Frequency", bold=True),
                    PdfTextItem(72, 680, "3 - 5.9 kg"),
                    PdfTextItem(195, 680, "250 mg"),
                    PdfTextItem(310, 680, "5 mL"),
                    PdfTextItem(455, 680, "Every 12 hours"),
                    PdfTextItem(72, 660, "6 - 9.9 kg"),
                    PdfTextItem(195, 660, "375 mg"),
                    PdfTextItem(310, 660, "7.5 mL"),
                    PdfTextItem(455, 660, "Every 12 hours"),
                    PdfTextItem(72, 640, "10 - 13.9 kg"),
                    PdfTextItem(195, 640, "500 mg"),
                    PdfTextItem(310, 640, "10 mL"),
                    PdfTextItem(455, 640, "Every 12 hours"),
                    PdfTextItem(
                        72,
                        595,
                        "Paracetamol 15 mg/kg every 4-6 hours. Penicillin anaphylaxis: "
                        "avoid amoxicillin; use clindamycin or macrolide.",
                    ),
                    PdfTextItem(
                        72,
                        575,
                        "Avulsed tooth: hold crown only, never scrub root, store in cold milk "
                        "or saliva. Degraded tetracycline causes Fanconi renal toxicity; "
                        "prefer doxycycline.",
                    ),
                    PdfTextItem(
                        72,
                        555,
                        "Severe dehydration signs: lethargic, sunken eyes, slow skin pinch.",
                    ),
                ]
            )
        ],
    )

    # 3. USDA Canning & Water Safety PDF with a real multi-column PSI/altitude table!
    can_pdf = (
        corpus_root
        / "pdfs"
        / "tier1_water_food_canning_comms"
        / "usda-complete-guide-to-home-canning-539.pdf"
    )
    write_real_pdf(
        can_pdf,
        [
            PdfPageSpec(
                items=[
                    PdfTextItem(
                        72,
                        735,
                        "USDA Low-Acid Pressure Canning Table (Clostridium botulinum)",
                        size=14,
                        bold=True,
                    ),
                    PdfTextItem(
                        72,
                        710,
                        "NEVER use a boiling-water bath for green beans or meat; "
                        "botulism spores survive boiling.",
                    ),
                    PdfTextItem(72, 675, "Food Pack", bold=True),
                    PdfTextItem(185, 675, "Jar Size", bold=True),
                    PdfTextItem(275, 675, "Minutes", bold=True),
                    PdfTextItem(365, 675, "Dial 2001-4000 ft", bold=True),
                    PdfTextItem(485, 675, "Weighted >1000 ft", bold=True),
                    PdfTextItem(72, 655, "Green Beans"),
                    PdfTextItem(185, 655, "Pints"),
                    PdfTextItem(275, 655, "20 min"),
                    PdfTextItem(365, 655, "12 PSI"),
                    PdfTextItem(485, 655, "15 PSI"),
                    PdfTextItem(72, 635, "Green Beans"),
                    PdfTextItem(185, 635, "Quarts"),
                    PdfTextItem(275, 635, "25 min"),
                    PdfTextItem(365, 635, "12 PSI"),
                    PdfTextItem(485, 635, "15 PSI"),
                    PdfTextItem(
                        72,
                        590,
                        "Bulging jar: never taste suspected botulism. Refrigerator safe 4 hours, "
                        "full freezer 48 hours (half-full 24 hours) below 40F.",
                    ),
                    PdfTextItem(
                        72,
                        570,
                        "Two-bucket sanitation: double-bag human waste and follow local disposal "
                        "instructions. Never mix bleach with ammonia or vinegar "
                        "(toxic chloramine/chlorine gas). Natural gas leak: never flip "
                        "light switch. Leave and call from outside.",
                    ),
                    PdfTextItem(
                        72,
                        550,
                        "VHF 2m simplex calling 146.520 MHz NIFOG. LiFePO4 battery: "
                        "never charge below 0C (32F) due to lithium plating.",
                    ),
                ]
            )
        ],
    )

    # 4. JTS Prolonged Casualty Care PDF (including Two-Column Prose layout on Page 1!)
    pcc_pdf = (
        corpus_root / "pdfs" / "tier1_prolonged_casualty_trauma" / "jts-prolonged-casualty-care-cpg-91.pdf"
    )
    write_real_pdf(
        pcc_pdf,
        [
            PdfPageSpec(
                items=[
                    PdfTextItem(
                        130, 740, "JTS Prolonged Casualty Care & Trauma Protocol", size=15, bold=True
                    ),
                    # Left column prose (x=60, width ~210)
                    PdfTextItem(60, 700, "Tourniquet conversion window is 2 to 6 hours"),
                    PdfTextItem(60, 682, "when EMS is delayed and patient is not in shock."),
                    PdfTextItem(60, 664, "Pack wound with hemostatic gauze and apply firm"),
                    PdfTextItem(60, 646, "direct pressure before slowly loosening windlass."),
                    PdfTextItem(60, 628, "NEVER release a tourniquet after 6 hours due to"),
                    PdfTextItem(60, 610, "lethal hyperkalemia and acidosis cardiac arrest."),
                    # Right column prose (x=325, width ~215)
                    PdfTextItem(325, 700, "Crush syndrome entrapment requires fluid loading"),
                    PdfTextItem(325, 682, "with potassium-free saline BEFORE lifting rubble."),
                    PdfTextItem(325, 664, "Open chest wound needs vented 3-sided chest seal."),
                    PdfTextItem(325, 646, "Anaphylaxis: epinephrine 1:1000 IM thigh 0.3-0.5mg."),
                    PdfTextItem(325, 628, "Infant choking: 5 back slaps and 5 chest thrusts."),
                    PdfTextItem(325, 610, "Snakebite: immobilize limb, no cut/suction/tourniquet."),
                ]
            ),
            PdfPageSpec(
                items=[
                    PdfTextItem(72, 735, "Additional Austere Trauma & Burn Care", size=14, bold=True),
                    PdfTextItem(
                        72,
                        705,
                        "Burn resuscitation Rule of Tens and oral fluids. "
                        "Spinal trauma: jaw-thrust inline immobilization.",
                    ),
                    PdfTextItem(
                        72,
                        685,
                        "Open fracture: irrigate, sterile moist dressing, splint, antibiotic.",
                    ),
                    PdfTextItem(
                        72,
                        665,
                        "Severe hypothermia: gentle horizontal handling, remove wet clothes, "
                        "rewarm core, never rub limbs.",
                    ),
                    PdfTextItem(
                        72,
                        645,
                        "Heat stroke: rapid cold-water cooling, avoid paracetamol. "
                        "MARCH triage: massive hemorrhage tourniquet first.",
                    ),
                ]
            ),
        ],
    )

    fixture_manifest = write_fixture_manifest(corpus_root)
    monkeypatch.setenv("STORMLAMP_MANIFEST", str(fixture_manifest))
    return corpus_root


@pytest.fixture()
def eval_corpus(sample_clinical_corpus: Path) -> Path:
    """Exercise the household queries with the checked-in guides and small publisher fixtures."""
    from stormlamp.config import repo_root

    pdfs = sample_clinical_corpus / "pdfs"
    guides = pdfs / "tier1_household_safety"
    guides.mkdir()
    for name in ("household-health.pdf", "household-hazards.pdf", "household-first-aid.pdf"):
        shutil.copyfile(repo_root() / "binder" / name, guides / name)
    for pack, doc, heading in (
        (
            "tier1_wash",
            "cdc-make-water-safe",
            "Chemical contamination, toxins, bottled water, boiling times in minutes at altitude",
        ),
        (
            "tier1_wash",
            "vce-drinking-water-advisories",
            "Do not drink water advisory, do not use water advisory, water authority",
        ),
    ):
        write_real_pdf(pdfs / pack / f"{doc}.pdf", [PdfPageSpec(items=[PdfTextItem(50, 735, heading)])])
    write_real_pdf(
        pdfs / "tier1_wash/cdc-mold-cleanup.pdf",
        [
            PdfPageSpec(items=[PdfTextItem(50, 735, "Cleanup after flooding")]),
            PdfPageSpec(items=[PdfTextItem(50, 735, "Mold cleanup, gloves, goggles and respirator")]),
            PdfPageSpec(items=[PdfTextItem(50, 735, "Never mix bleach with ammonia. Toxic vapors.")]),
        ],
    )
    # First-page table begins at 76% of page height with a row divider at 85%.
    write_real_pdf(
        pdfs / "tier1_food_outages/foodsafety-outage-charts.pdf",
        [
            PdfPageSpec(
                items=[
                    PdfTextItem(50, 735, "Eggs, cheese and leftovers, discard chart"),
                    PdfTextItem(50, 150, "Food"),
                    PdfTextItem(425, 150, "Action"),
                    PdfTextItem(50, 90, "Example item"),
                    PdfTextItem(425, 90, "See chart"),
                ]
            )
        ],
    )
    write_fixture_manifest(sample_clinical_corpus)
    return sample_clinical_corpus
