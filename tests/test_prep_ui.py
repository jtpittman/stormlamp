"""Tests for the Household Supply Planner web UI (stormlamp.prep_ui)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from stormlamp.prep_planner import plan_household_supplies
from stormlamp.prep_ui import render_prep_planner_page


def test_prep_ui_zero_cdn_csp_and_structure() -> None:
    page = render_prep_planner_page()
    assert "<!DOCTYPE html>" in page
    assert "https://" not in page
    assert "http://" not in page
    assert "onclick=" not in page
    assert "StormlampPrep" in page

    # Key redesigned controls & sections
    assert 'id="unit-us"' in page
    assert 'id="unit-metric"' in page
    assert 'id="custom-days"' in page
    assert 'id="food-mode-mix"' in page
    assert 'id="food-mode-nocook"' in page
    assert 'id="btn-prompt"' in page
    assert "Sanitation &amp; Water-Savers" in page
    assert "Health &amp; Household Medical" in page
    assert 'id="sec-evac"' in page
    assert "<h2>5. Go bag</h2>" in page
    assert "Optional" not in page[page.index('id="sec-evac"') : page.index('id="sec-power"')]
    assert page.index('id="sec-health"') < page.index('id="sec-evac"') < page.index('id="sec-power"')
    assert "ABC fire extinguisher or fire blanket" in page
    assert "Mini-UPS for home router/modem" in page
    assert "Heavy plastic sheeting, wide duct tape" in page
    assert "Battery AM/FM & weather alert radio" in page

    # No old rubric/compliance jargon
    assert "VIABLE SHELTER-IN-PLACE" not in page
    assert "provenance" not in page.lower()
    assert "Fish Antibiotics" not in page


def test_prep_ui_catalog_aware_reference_links() -> None:
    empty_page = render_prep_planner_page(set(), {})
    assert "/emergency/search?q=EPA+emergency+water+disinfection" in empty_page
    assert "/emergency/reader/epa-emergency-water/2" not in empty_page

    short_page = render_prep_planner_page(
        {"epa-emergency-water"},
        {"epa-emergency-water": 1},
    )
    assert "/emergency/reader/epa-emergency-water/2" not in short_page

    full_page = render_prep_planner_page(
        {
            "epa-emergency-water",
            "fema-food-water-emergency",
            "usda-home-canning-539",
            "dhs-nifog",
            "osha-niosh-respiratory-toolkit",
            "who-home-care-respiratory",
            "fema-nuclear-detonation-3e",
        },
        {
            "epa-emergency-water": 2,
            "fema-food-water-emergency": 12,
            "usda-home-canning-539": 40,
            "dhs-nifog": 80,
            "osha-niosh-respiratory-toolkit": 96,
            "who-home-care-respiratory": 9,
            "fema-nuclear-detonation-3e": 258,
        },
    )
    assert "/emergency/reader/epa-emergency-water/2" in full_page
    assert "/emergency/reader/fema-food-water-emergency/1" in full_page
    assert "/emergency/reader/usda-home-canning-539/1" in full_page
    assert "/emergency/reader/dhs-nifog/1" in full_page
    assert "/emergency/reader/osha-niosh-respiratory-toolkit/1" in full_page
    assert "/emergency/reader/who-home-care-respiratory/1" in full_page
    assert "/emergency/reader/fema-nuclear-detonation-3e/64" in full_page


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_python_and_js_math_parity() -> None:
    page = render_prep_planner_page()
    match = re.search(r"<script>(.*)</script>", page, re.DOTALL)
    assert match is not None
    js_source = match.group(1)

    scenarios = [
        {"days": 14, "adults": 2},
        {"days": 180, "adults": 2},
        {"days": 180, "adults": 2, "food_mode": "no_cook"},
        {"days": 180, "adults": 2, "no_cook_days": 60},
        {"days": 14, "adults": 2, "no_cook_days": 0},
        {"days": 400, "adults": 2},
        {"days": 730, "adults": 20, "children": 20, "food_mode": "no_cook"},
        {"days": 730, "adults": 1},
        {"days": 30, "adults": 2, "dogs": 1, "dog_size": "medium", "dwelling": "apartment"},
        {
            "days": 7,
            "adults": 2,
            "children": 2,
            "infants": 1,
            "infant_feeding": "formula",
            "pregnant_or_nursing": 1,
            "conditions": ["extreme_heat"],
        },
        {
            "days": 90,
            "adults": 2,
            "children": 1,
            "cats": 2,
            "grid_down_capabilities": ["wood_stove"],
        },
        {"days": 1, "adults": 1, "food_mode": "mix"},
    ]

    harness = (
        "const window = {};\n"
        + js_source
        + "\nconst cases = JSON.parse(process.argv[1]);\n"
        + "const out = cases.map(c => window.StormlampPrep.computeHouseholdPlan(c));\n"
        + "process.stdout.write(JSON.stringify(out));\n"
    )
    js_cases = [
        {
            "days": s.get("days", 14),
            "adults": s.get("adults", 2),
            "children": s.get("children", 0),
            "infants": s.get("infants", 0),
            "infantFeeding": s.get("infant_feeding", "breastfed"),
            "pregnantOrNursing": bool(s.get("pregnant_or_nursing", 0)),
            "dogs": s.get("dogs", 0),
            "dogSize": s.get("dog_size", "medium"),
            "cats": s.get("cats", 0),
            "dwelling": s.get("dwelling", "house"),
            "gear": s.get("grid_down_capabilities", []),
            "conds": s.get("conditions", []),
            "noCookDays": s.get("no_cook_days"),
            "foodModeOverride": s.get("food_mode") if s.get("food_mode") in ("mix", "no_cook") else None,
        }
        for s in scenarios
    ]
    proc = subprocess.run(
        ["node", "-e", harness, json.dumps(js_cases)],
        capture_output=True,
        text=True,
        check=True,
    )
    js_results = json.loads(proc.stdout)

    for scenario, js_res in zip(scenarios, js_results, strict=True):
        py_res = plan_household_supplies(**scenario)  # type: ignore[arg-type]
        assert js_res["dailyGal"] == py_res["water"]["daily_gal"]
        assert js_res["totalGal"] == py_res["water"]["total_gal"]
        assert js_res["totalWaterLb"] == py_res["water"]["total_weight_lb"]
        assert js_res["dailyKcal"] == py_res["food"]["daily_kcal"]
        assert js_res["noCookDays"] == py_res["food"]["no_cook_days"]
        assert js_res["stapleDays"] == py_res["food"]["staple_days"]
        assert js_res["totalFoodLb"] == py_res["food"]["total_weight_lb"]
        assert js_res["totals"]["full"] == py_res["food"]["total_kcal"]
        assert js_res["totals"]["coldFull"] == py_res["food"]["ready_kcal"]
        assert {f["key"]: f["plan"] for f in js_res["groceries"] if f["plan"]} == {
            f["id"]: f["plan"] for f in py_res["food"]["groceries"]
        }


def test_prep_ui_go_bag_is_a_regular_section_in_every_printout() -> None:
    """The go bag is part of the plan, not a folded extra that drops out of the printout."""
    page = render_prep_planner_page()
    assert '<section class="plan-sec" id="sec-evac">' in page
    assert 'renderChecklist("list-evac", "evac", evacItems);' in page
    assert "details.grab-sec" not in page and "evacOpen" not in page


def test_prep_ui_notes_follow_the_unit_switch() -> None:
    page = render_prep_planner_page()
    assert '(state.unit === "metric" ? "1,500 m" : "5,000 ft")' in page
    assert '(state.unit === "metric" ? "20 L" : "5-gal")' in page
    assert '(state.unit === "metric" ? "200 L" : "55-gal")' in page
    # No checklist note hard-codes the imperial figure any more.
    assert "above 5,000 ft)" not in page
    assert '"Two 5-gal buckets' not in page
    assert "long, 55-gal food-grade" not in page


def test_prep_ui_ai_handoff_reads_as_plain_language() -> None:
    for page in (render_prep_planner_page(), render_prep_planner_page(static_site=True)):
        assert '<button type="button" class="btn" id="btn-prompt">Copy for AI Assistant</button>' in page
        assert "Copy Prompt for Chat" not in page
        # The hint under the buttons names the button it explains.
        assert "“Copy for AI Assistant” copies a ready-made request" in page
        # Copied text: correct article and no internal mode identifiers.
        assert '" in a " + p.dwelling' not in page
        assert 'p.dwelling === "apartment" ? "an apartment" : "a house"' in page
        assert '"mode: " + p.mode' not in page
        assert " food, mode: " not in page


def test_prep_ui_item_notes_read_as_sentences() -> None:
    page = render_prep_planner_page()
    # Apartment water note starts with the count like every other container suggestion.
    assert '"carryable 2.5' not in page
    assert '"carryable \\u226410 L' not in page
    assert '\\u00d7 2.5\\u20133 gal carryable jugs for stairs "' in page
    assert '\\u00d7 10 L carryable jugs for stairs "' in page



def test_prep_ui_go_bag_follows_the_evacuation_evidence() -> None:
    """Sources: centcom research/stormlamp-evacuation-evidence-2026-12-04.md."""
    page = render_prep_planner_page()
    evac = page[page.index("const evacItems = [") : page.index('renderChecklist("list-evac"')]
    # Documents, medicines and cash come first: every official guide lists them.
    order = [evac.index(f'id: "{i}"') for i in ("evac_docs", "evac_meds", "evac_cash", "evac_usb")]
    assert order == sorted(order) and order[0] < evac.index('id: "evac_bag"')
    assert "A month of regular medicines" in evac
    assert "72-hour" not in evac
    # No source backed these.
    assert "two routes out" not in evac.lower()
    assert "reunion contact" not in evac
    assert "Leave early." in page


def test_prep_ui_phone_nav_links_are_thumb_sized() -> None:
    page = render_prep_planner_page()
    phone = page.split("@media (max-width: 680px) {")[1].split("@media")[0]
    assert "min-height: 40px;" in phone.split(".navlinks a {")[1].split("}")[0]


def test_prep_ui_clear_checks_asks_before_wiping() -> None:
    page = render_prep_planner_page()
    assert '<button type="button" class="btn subtle" id="btn-reset">Clear checks</button>' in page
    assert 'id="btn-reset-keep" hidden>Keep them</button>' in page
    handler = page[page.index('resetBtn.addEventListener("click", function () {') :]
    handler = handler[: handler.index('resetKeepBtn.addEventListener("click", disarmReset);')]
    # The first tap only asks, naming how many checks would go; the wipe needs a second tap.
    assert handler.index('"Clear all " + n + " checks?"') < handler.index("state.checked = {};")
    assert handler.index("if (!resetArmedTimer) {") < handler.index("state.checked = {};")
    assert "resetArmedTimer = setTimeout(disarmReset, 8000);" in handler
    # No browser dialog, and nothing to confirm when nothing is checked.
    assert "confirm(" not in page
    assert 'showToast("Nothing is checked yet.");' in handler
    assert ".btn[hidden] { display: none; }" in page


def test_prep_ui_syncs_with_situation_and_omits_optional_labels() -> None:
    page = render_prep_planner_page()
    assert "stormlamp-situation" in page
    assert "stormlamp_prep_v2" in page
    assert "(optional)" not in page.lower()
