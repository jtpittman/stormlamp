"""Tests for the zero-CDN Household Prep & Supply Planner web UI (/emergency/prep)."""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from typing import Any

import pytest

from stormlamp.prep_ui import render_prep_planner_page

_ENGINE_SCRIPT_RE = re.compile(
    r'<script id="stormlamp-prep-engine">(.*?)</script>',
    re.DOTALL,
)


def _extract_engine_js(html_doc: str) -> str:
    match = _ENGINE_SCRIPT_RE.search(html_doc)
    assert match is not None, "Expected <script id='stormlamp-prep-engine'> in rendered HTML"
    return match.group(1)


def _run_node_prep(engine_js: str, call_expr: str) -> dict[str, Any]:
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node not available in PATH")

    runner = (
        f"{engine_js}\n"
        f"const res = ({call_expr});\n"
        "process.stdout.write(JSON.stringify(res));\n"
    )
    proc = subprocess.run(
        [node_bin, "-e", runner],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    data = json.loads(proc.stdout)
    assert isinstance(data, dict)
    return data


def test_render_html_structure_zero_cdn_and_nav() -> None:
    page = render_prep_planner_page()

    assert page.startswith("<!DOCTYPE html>")
    assert "<title>" in page
    assert "http://" not in page.lower()
    assert "https://" not in page.lower()
    assert "<link " not in page.lower()
    assert "<script src=" not in page.lower()
    assert "@import" not in page.lower()

    # Visual & print essentials
    assert "#991b1b" in page
    assert "font-size: 16px" in page
    assert "@media print" in page
    assert "#prep-questionnaire" in page

    # Top nav matching Stormlamp :8081
    for href in (
        'href="/emergency"',
        'href="/emergency/calc"',
        'href="/emergency/binder"',
        'href="/emergency/maps"',
        'href="/emergency/manuals"',
        'href="/kiwix/"',
    ):
        assert href in page

    # Sources disclosure sits quietly at the bottom (after the form) with plain-English labels
    for agency in (
        "FEMA/Red Cross",
        "WHO/Sphere",
        "USDA/HHS",
        "CoTCCC/Stop the Bleed",
        "FDA",
        "EPA",
        "Official Guide",
        "Calculated",
        "Estimate",
    ):
        assert agency in page
    assert "Where do these numbers come from?" in page
    assert page.index("Where do these numbers come from?") > page.index('id="prep-questionnaire"')
    assert "Deterministic" not in page
    assert "Provenance Legend" not in page

    # Privacy cue next to chat prompt button
    assert "Stays on your device until you paste it" in page
    assert "cloud LLM" in page

    # <noscript> fallback inside <main>
    assert "<main>" in page
    noscript_match = re.search(r"<noscript>(.*?)</noscript>", page, re.DOTALL)
    assert noscript_match is not None
    noscript_body = noscript_match.group(1)
    assert 'href="/emergency/binder"' in noscript_body
    assert 'href="/emergency/manuals"' in noscript_body

    # 7-row questionnaire controls and defaults
    for day in (3, 14, 30, 60, 90):
        assert f'data-days="{day}"' in page
    assert 'data-days="14"' in page
    assert 'id="prep-adults"' in page
    assert 'id="prep-children"' in page
    assert 'id="prep-infants"' in page
    assert 'id="prep-preg"' in page
    assert 'id="prep-dogs"' in page
    assert 'id="prep-cats"' in page
    assert 'id="prep-well"' in page

    # All grid-down capability chips must be OFF by default
    cap_tags = re.findall(r'<button[^>]*data-cap="[^"]+"[^>]*>', page)
    assert len(cap_tags) == 6
    for tag in cap_tags:
        assert 'aria-pressed="false"' in tag
        assert "active" not in tag

    # All rendered output & action sections
    for sec_id in (
        "plan-output-wrap",
        "out-verdict",
        "sec-conflicts",
        "sec-stages",
        "sec-water",
        "sec-food",
        "sec-sanitation",
        "sec-firstaid",
        "sec-power",
        "sec-actions",
    ):
        assert f'id="{sec_id}"' in page
    for btn_id in ("btn-print-plan", "btn-copy-checklist", "btn-copy-ai-prompt"):
        assert f'id="{btn_id}"' in page


def test_strict_xss_safety_no_unsafe_dom_sinks() -> None:
    page = render_prep_planner_page()
    lowered = page.lower()
    for forbidden in (
        "innerhtml",
        "outerhtml",
        "insertadjacenthtml",
        "document.write",
        "eval(",
        "new function(",
    ):
        assert forbidden not in lowered, f"Unsafe DOM/JS sink found: {forbidden}"


def test_all_inline_scripts_valid_js_syntax() -> None:
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node not available in PATH")

    page = render_prep_planner_page({"epa-emergency-water"})
    scripts = re.findall(r"<script[^>]*>(.*?)</script>", page, re.DOTALL)
    assert len(scripts) == 2
    for script in scripts:
        subprocess.run(
            [node_bin, "--check"],
            input=script,
            text=True,
            capture_output=True,
            check=True,
            timeout=15,
        )


def test_manual_reference_links_adapt_to_indexed_docs() -> None:
    empty_page = render_prep_planner_page(set())
    assert "/emergency/reader/" not in empty_page
    assert "/emergency/calc#water" in empty_page
    assert "/emergency/calc#power" in empty_page
    assert "/emergency/search?q=EPA+emergency+water+disinfection" in empty_page
    assert "/emergency/search?q=FEMA+food+water+emergency+storage" in empty_page
    assert "/emergency/search?q=USDA+pressure+canning+food+storage" in empty_page
    assert "/emergency/search?q=tourniquet+bleeding+control+hemorrhage" in empty_page
    assert "/emergency/search?q=emergency+radio+NOAA+frequencies" in empty_page

    full_page = render_prep_planner_page(
        {
            "epa-emergency-water",
            "fema-food-water-emergency",
            "usda-home-canning-539",
            "jts-pcc-cpg-91",
            "msf-essential-drugs",
            "dhs-nifog",
        }
    )
    assert "/emergency/reader/epa-emergency-water/2" in full_page
    assert "/emergency/reader/fema-food-water-emergency/1" in full_page
    assert "/emergency/reader/usda-home-canning-539/1" in full_page
    assert "/emergency/reader/jts-pcc-cpg-91/1" in full_page
    assert "/emergency/reader/msf-essential-drugs/1" in full_page
    assert "/emergency/reader/dhs-nifog/1" in full_page

    # Page-count-safe manual links (indexed_doc_pages guard)
    short_epa_page = render_prep_planner_page(
        {"epa-emergency-water", "fema-food-water-emergency"},
        indexed_doc_pages={"epa-emergency-water": 1, "fema-food-water-emergency": 4},
    )
    assert "/emergency/reader/epa-emergency-water/2" not in short_epa_page
    assert "/emergency/search?q=EPA+emergency+water+disinfection" in short_epa_page
    assert "/emergency/reader/fema-food-water-emergency/1" in short_epa_page

    two_page_epa = render_prep_planner_page(
        {"epa-emergency-water"},
        indexed_doc_pages={"epa-emergency-water": 2},
    )
    assert "/emergency/reader/epa-emergency-water/2" in two_page_epa

    pages_only = render_prep_planner_page(
        indexed_doc_pages={"epa-emergency-water": 2, "dhs-nifog": 0}
    )
    assert "/emergency/reader/epa-emergency-water/2" in pages_only
    assert "/emergency/reader/dhs-nifog/1" not in pages_only


def test_js_apartment_generator_and_outdoor_stove_conflict() -> None:
    engine = _extract_engine_js(render_prep_planner_page())
    out = _run_node_prep(
        engine,
        """({
          genOutdoor: StormlampPrep.planHouseholdSupplies({
            days: 14,
            adults: 2,
            children: 0,
            infants: 0,
            dwelling: "apartment",
            capabilities: ["generator", "outdoor_stove"]
          }),
          woodOnly: StormlampPrep.planHouseholdSupplies({
            days: 30,
            adults: 2,
            dwelling: "apartment",
            capabilities: ["wood_stove"]
          }),
          woodAndGas: StormlampPrep.planHouseholdSupplies({
            days: 30,
            adults: 2,
            dwelling: "apartment",
            capabilities: ["wood_stove", "gas_range"]
          }),
          outdoorAndGas: StormlampPrep.planHouseholdSupplies({
            days: 30,
            adults: 2,
            dwelling: "apartment",
            capabilities: ["outdoor_stove", "gas_range"]
          })
        })""",
    )
    gen_outdoor = out["genOutdoor"]
    assert gen_outdoor["ok"] is True
    food = gen_outdoor["food"]
    assert food["hasSafeOffgridCooking"] is False
    assert food["noCookDays"] == 14
    assert food["stapleDays"] == 0
    assert food["uncoveredCookingDays"] == 0

    conflicts = {c["code"]: c for c in gen_outdoor["conflicts"]}
    assert "apartment_generator" in conflicts
    assert conflicts["apartment_generator"]["severity"] == "danger"
    assert "20 ft" in conflicts["apartment_generator"]["detail"]

    assert "apartment_outdoor_stove" in conflicts
    assert conflicts["apartment_outdoor_stove"]["severity"] == "danger"
    assert "open or enclosed" in conflicts["apartment_outdoor_stove"]["detail"].lower()
    assert "defaults to no-cook" in conflicts["apartment_outdoor_stove"]["detail"].lower()

    # Apartment + wood_stove emits conflict and is NOT counted as verified safe cooking
    wood_only = out["woodOnly"]
    assert wood_only["ok"] is True
    assert wood_only["food"]["hasSafeOffgridCooking"] is False
    wood_conflicts = {c["code"]: c for c in wood_only["conflicts"]}
    assert "apartment_wood_stove" in wood_conflicts

    # Apartment + wood_stove + gas_range -> still emits conflict, gas_range makes cooking true
    wood_gas = out["woodAndGas"]
    assert wood_gas["ok"] is True
    assert wood_gas["food"]["hasSafeOffgridCooking"] is True
    assert "apartment_wood_stove" in {c["code"] for c in wood_gas["conflicts"]}

    # Apartment + outdoor_stove + gas_range -> emits conflict, does NOT say "defaults to no-cook"
    outdoor_gas = out["outdoorAndGas"]
    assert outdoor_gas["ok"] is True
    assert outdoor_gas["food"]["hasSafeOffgridCooking"] is True
    og_conflicts = {c["code"]: c for c in outdoor_gas["conflicts"]}
    assert "apartment_outdoor_stove" in og_conflicts
    assert "defaults to no-cook" not in og_conflicts["apartment_outdoor_stove"]["detail"].lower()


def test_js_electric_only_90d_no_cook_vector() -> None:
    engine = _extract_engine_js(render_prep_planner_page())
    out = _run_node_prep(
        engine,
        """StormlampPrep.planHouseholdSupplies({
          days: 90,
          adults: 2,
          children: 0,
          infants: 0,
          dwelling: "house",
          capabilities: []
        })""",
    )
    assert out["ok"] is True

    w = out["water"]
    assert math.isclose(w["dailyWaterGal"], 2.0, rel_tol=1e-9)
    assert math.isclose(w["dailyWaterLiters"], 7.6, rel_tol=1e-9)
    assert w["storedDays"] == 14
    assert math.isclose(w["storedWaterGal"], 28.0, rel_tol=1e-9)
    assert math.isclose(w["storedWaterWeightLb"], 233.5, rel_tol=1e-9)
    assert w["needsWaterReplenishment"] is True
    assert math.isclose(w["sustainedDailyLiters"], 30.0, rel_tol=1e-9)
    assert math.isclose(w["sustainedDailyGal"], 7.9, rel_tol=1e-9)

    f = out["food"]
    assert f["dailyKcal"] == 4200
    assert f["hasSafeOffgridCooking"] is False
    assert f["noCookDays"] == 14
    assert f["stapleDays"] == 0
    assert f["uncoveredCookingDays"] == 76
    assert math.isclose(f["noCookWeightLb"], 56.0, rel_tol=1e-9)
    assert f["grainsKg"] == 0
    assert f["pulsesKg"] == 0
    assert f["oilKg"] == 0
    assert f["saltG"] == 0
    assert f["totalStaplesLb"] == 0

    codes = {c["code"] for c in out["conflicts"]}
    assert "uncovered_cooking_days" in codes
    assert "water_replenishment" in codes


def test_js_private_well_cold_large_dog_and_staples_vector() -> None:
    engine = _extract_engine_js(render_prep_planner_page())
    out = _run_node_prep(
        engine,
        """StormlampPrep.planHouseholdSupplies({
          days: 30,
          adults: 2,
          children: 2,
          infants: 0,
          dogs: 1,
          dogSize: "large",
          cats: 0,
          dwelling: "house",
          privateWell: true,
          hazards: ["extreme_cold"],
          capabilities: ["gas_range"]
        })""",
    )
    assert out["ok"] is True

    w = out["water"]
    assert w["eaters"] == 4
    assert w["petLbs"] == 80
    assert math.isclose(w["petGal"], 80.0 / 128.0, rel_tol=1e-9)
    assert math.isclose(w["dailyWaterGal"], 4.63, rel_tol=1e-9)
    assert math.isclose(w["dailyWaterLiters"], 17.5, rel_tol=1e-9)
    assert math.isclose(w["stage1_3dGal"], 13.9, rel_tol=1e-9)
    assert math.isclose(w["stage1_3dWeightLb"], 115.9, rel_tol=1e-9)
    assert w["storedDays"] == 14
    assert math.isclose(w["storedWaterGal"], 64.8, rel_tol=1e-9)
    assert w["needsWaterReplenishment"] is True

    f = out["food"]
    assert f["dailyKcal"] == 7200
    assert f["hasSafeOffgridCooking"] is True
    assert f["noCookDays"] == 3
    assert f["stapleDays"] == 27
    assert f["uncoveredCookingDays"] == 0
    kcal_equiv = 7200.0 / 2100.0
    assert math.isclose(f["noCookWeightLb"], round(3 * kcal_equiv * 2.0, 1), rel_tol=1e-9)
    assert math.isclose(f["grainsKg"], round(27 * kcal_equiv * 0.400, 1), rel_tol=1e-9)
    assert math.isclose(f["pulsesKg"], round(27 * kcal_equiv * 0.060, 1), rel_tol=1e-9)
    assert math.isclose(f["blendedFoodKg"], round(27 * kcal_equiv * 0.050, 1), rel_tol=1e-9)
    assert math.isclose(f["oilKg"], round(27 * kcal_equiv * 0.025, 1), rel_tol=1e-9)
    assert math.isclose(f["sugarKg"], round(27 * kcal_equiv * 0.015, 1), rel_tol=1e-9)
    assert f["saltG"] == round(27 * kcal_equiv * 0.005 * 1000)
    assert math.isclose(
        f["totalStaplesLb"], round(27 * kcal_equiv * 0.555 * 2.20462, 1), rel_tol=1e-9
    )

    # 4+ eaters -> 2x CoTCCC tourniquets + explicit clinical boundary
    assert out["tourniquetCount"] == 2
    tier1_text = " ".join(i["item"] + " " + i["note"] for i in out["firstAid"]["tier1"])
    assert "2x CoTCCC Tourniquet" in tier1_text
    assert "CAT Gen 7" in tier1_text
    assert "SOFTT-W" in tier1_text
    assert "NO Sutures" in tier1_text
    assert "Fish Antibiotics" in tier1_text

    # Private well Hour-0 + 120V/240V warning + extreme cold no-safe-heat shortfall
    conflicts = {c["code"]: c for c in out["conflicts"]}
    assert "private_well" in conflicts
    assert conflicts["private_well"]["severity"] == "danger"
    assert "Hour 0" in conflicts["private_well"]["detail"]
    assert "240V" in conflicts["private_well"]["detail"]
    assert "120V" in conflicts["private_well"]["detail"]
    assert "cold_no_safe_heat" in conflicts
    assert "55" in conflicts["cold_no_safe_heat"]["detail"]
    assert "32" in conflicts["cold_no_safe_heat"]["detail"]


def test_js_insulin_cpap_hurricane_smoke_heat_and_infant_vector() -> None:
    engine = _extract_engine_js(render_prep_planner_page())
    out = _run_node_prep(
        engine,
        """StormlampPrep.planHouseholdSupplies({
          days: 30,
          adults: 2,
          children: 0,
          infants: 1,
          feeding: "formula",
          pregnantOrNursing: 1,
          dwelling: "house",
          hazards: ["hurricane_flood", "wildfire_smoke", "extreme_heat"],
          capabilities: ["outdoor_stove", "solar_battery"],
          medicalNeeds: [
            "daily_rx_meds",
            "refrigerated_meds",
            "severe_allergies_asthma",
            "powered_medical_device"
          ]
        })""",
    )
    assert out["ok"] is True

    w = out["water"]
    # 2 base + 1.0 extreme_heat + 0.25 preg + 0.35 formula = 3.60 gal/day
    assert math.isclose(w["baseGal"], 2.0, rel_tol=1e-9)
    assert math.isclose(w["heatGal"], 1.0, rel_tol=1e-9)
    assert math.isclose(w["pregGal"], 0.25, rel_tol=1e-9)
    assert math.isclose(w["formulaGal"], 0.35, rel_tol=1e-9)
    assert math.isclose(w["dailyWaterGal"], 3.6, rel_tol=1e-9)

    f = out["food"]
    assert f["dailyKcal"] == 2 * 2100 + 400
    assert f["hasSafeOffgridCooking"] is True

    conflicts = {c["code"]: c for c in out["conflicts"]}

    # Refrigerated meds (FDA 28-day 59-86F, 48h pump, other meds, passive cooler, cold-chain deadline)
    assert conflicts["refrigerated_meds"]["severity"] == "danger"
    ref_detail = conflicts["refrigerated_meds"]["detail"]
    assert "28 days" in ref_detail
    assert "59-86" in ref_detail
    assert "48 hours" in ref_detail
    assert "24-48 hours" in ref_detail
    assert "other refrigerated" in ref_detail.lower()
    assert "cold-chain deadline" in ref_detail.lower()

    # Daily Rx (>= 7-day Red Cross baseline, ask prescriber/pharmacist for >=14d)
    rx_detail = conflicts["daily_rx_meds"]["detail"]
    assert "7-day" in rx_detail
    assert "pharmacist" in rx_detail.lower()
    assert "never guess" in rx_detail.lower()

    # Powered medical device (measured Wh/day + surge W, NO invented 20% SoC or 12V DC cord)
    pwr_detail = conflicts["powered_medical_device"]["detail"]
    assert "/emergency/calc#power" in pwr_detail
    assert "Medical Baseline" in pwr_detail
    assert "relocation" in pwr_detail.lower()
    assert "20%" not in pwr_detail
    assert "12v" not in pwr_detail.lower()

    # Combined smoke+heat, heat+vulnerable, smoke blocking outdoor cooking, Day 14 infant cliff
    assert "smoke_and_heat" in conflicts
    assert "heat_vulnerable_relocation" in conflicts
    assert "smoke_blocks_outdoor_cooking" in conflicts
    assert "infant_formula_day14" in conflicts
    assert out["verdict"]["level"] == "critical"

    # Wildfire smoke (adult-only N95, never child N95, MERV-13 + UL/ETL 2012+ box fan)
    assert out["powerAndHazards"]["n95Count"] == 6
    smoke_detail = conflicts["wildfire_smoke"]["detail"]
    assert "ADULTS ONLY" in smoke_detail
    assert "MERV-13" in smoke_detail
    assert "UL/ETL" in smoke_detail
    assert "2012+" in smoke_detail

    # Infant safety (ready-to-feed 24-32 fl oz, Cronobacter >=70C, SIDS-safe sleep sack, never dilute)
    inf_detail = conflicts["infant_safety"]["detail"]
    assert "Ready-to-feed" in inf_detail
    assert "24-32 fl oz" in inf_detail
    assert "70" in inf_detail
    assert "NEVER dilute" in inf_detail
    assert "honey" in inf_detail.lower()
    assert "plain water" in inf_detail.lower()
    assert "sleep sack" in inf_detail.lower()


def test_js_single_adult_3d_minimal_floor_and_exports() -> None:
    engine = _extract_engine_js(render_prep_planner_page())
    out = _run_node_prep(
        engine,
        """(function() {
          var plan = StormlampPrep.planHouseholdSupplies({
            days: 3,
            adults: 1,
            children: 0,
            infants: 0,
            dwelling: "house",
            capabilities: []
          });
          return {
            plan: plan,
            checklist: StormlampPrep.formatPlainTextChecklist(plan),
            prompt: StormlampPrep.formatAiRefinementPrompt(plan)
          };
        })()""",
    )
    plan = out["plan"]
    assert plan["ok"] is True
    assert plan["conflicts"] == []
    assert plan["verdict"]["level"] == "viable"
    assert plan["tourniquetCount"] == 1
    # 3-day plan MUST render ONLY Stage 1 and NO "Day 14" timeline entry
    assert len(plan["stages"]) == 1
    assert plan["stages"][0]["id"] == "stage1"
    assert all("Day 14" not in ev["when"] for ev in plan["runsOutFirst"])

    w = plan["water"]
    assert math.isclose(w["dailyWaterGal"], 1.0, rel_tol=1e-9)
    assert math.isclose(w["dailyWaterLiters"], 3.8, rel_tol=1e-9)
    assert math.isclose(w["stage1_3dGal"], 3.0, rel_tol=1e-9)
    assert math.isclose(w["stage1_3dWeightLb"], 25.0, rel_tol=1e-9)
    assert w["storedDays"] == 3
    assert math.isclose(w["storedWaterGal"], 3.0, rel_tol=1e-9)
    assert math.isclose(w["storedWaterLiters"], 11.4, rel_tol=1e-9)
    assert math.isclose(w["storedWaterWeightLb"], 25.0, rel_tol=1e-9)
    assert w["needsWaterReplenishment"] is False
    assert math.isclose(w["sustainedDailyLiters"], 15.0, rel_tol=1e-9)
    assert math.isclose(w["sustainedDailyGal"], 4.0, rel_tol=1e-9)

    f = plan["food"]
    assert f["dailyKcal"] == 2100
    assert f["noCookDays"] == 3
    assert f["stapleDays"] == 0
    assert f["uncoveredCookingDays"] == 0
    assert math.isclose(f["noCookWeightLb"], 6.0, rel_tol=1e-9)

    # Checklist preserves safety notes, chemical-water stop condition, CDC Crypto spec, NFPA 58 & item notes
    checklist = out["checklist"]
    assert "STORMLAMP HOUSEHOLD PREP & SUPPLY CHECKLIST" in checklist
    assert "[ ] Daily drinking/basic need: 1 gal/day" in checklist
    assert "do NOT remove fuel, sewage chemicals" in checklist
    assert "specifically for cyst reduction/removal" in checklist
    assert "maximum TWO (2) 1-lb propane cylinders" in checklist
    assert "SANITATION & HYGIENE:" in checklist
    assert "Card B1" in checklist
    assert "    Note: " in checklist

    prompt = out["prompt"]
    prompt_lines = prompt.splitlines()
    assert len(prompt_lines) == 6
    assert "1 adult(s)" in prompt
    assert "3 days" in prompt
    assert "2100 kcal/day" in prompt


def test_js_validation_and_snake_case_support() -> None:
    engine = _extract_engine_js(render_prep_planner_page())
    out = _run_node_prep(
        engine,
        """({
          noPeople: StormlampPrep.planHouseholdSupplies({ adults: 0, children: 0, infants: 0 }),
          infantOnly: StormlampPrep.planHouseholdSupplies({ adults: 0, children: 0, infants: 1 }),
          badDays4: StormlampPrep.planHouseholdSupplies({ days: 4, adults: 1 }),
          badDays7: StormlampPrep.planHouseholdSupplies({ days: 7, adults: 1 }),
          badDays365: StormlampPrep.planHouseholdSupplies({ days: 365, adults: 1 }),
          blankAdults: StormlampPrep.planHouseholdSupplies({ adults: "" }),
          boolAdults: StormlampPrep.planHouseholdSupplies({ adults: true }),
          strFalseWell: StormlampPrep.planHouseholdSupplies({ adults: 1, privateWell: "false" }),
          intWell: StormlampPrep.planHouseholdSupplies({ adults: 1, private_well: 1 }),
          badHazard: StormlampPrep.planHouseholdSupplies({ adults: 1, hazards: ["volcano"] }),
          nonArrayHazard: StormlampPrep.planHouseholdSupplies({ adults: 1, hazards: "earthquake" }),
          badCap: StormlampPrep.planHouseholdSupplies({ adults: 1, capabilities: ["nuclear"] }),
          badMed: StormlampPrep.planHouseholdSupplies({ adults: 1, medical_needs: ["alien_flu"] }),
          noneFeedWithInfant: StormlampPrep.planHouseholdSupplies({
            adults: 1, infants: 1, infant_feeding: "none"
          }),
          noneFeedNoInfant: StormlampPrep.planHouseholdSupplies({
            adults: 1, infants: 0, infant_feeding: "none"
          }),
          tooManyPreg: StormlampPrep.planHouseholdSupplies({ adults: 1, pregnantOrNursing: 2 }),
          badDwelling: StormlampPrep.planHouseholdSupplies({ adults: 1, dwelling: "boat" }),
          badDogSize: StormlampPrep.planHouseholdSupplies({ adults: 1, dogs: 1, dogSize: "giant" }),
          snakeCase: StormlampPrep.planHouseholdSupplies({
            days: 14,
            adults: 2,
            pregnant_or_nursing: 1,
            dogs: 1,
            dog_size: "small",
            cats: 2,
            private_well: true,
            offgrid_capabilities: ["wood_stove"],
            medical_needs: ["daily_rx_meds"]
          })
        })""",
    )
    for bad_key in (
        "noPeople",
        "infantOnly",
        "badDays4",
        "badDays7",
        "badDays365",
        "blankAdults",
        "boolAdults",
        "strFalseWell",
        "intWell",
        "badHazard",
        "nonArrayHazard",
        "badCap",
        "badMed",
        "noneFeedWithInfant",
        "tooManyPreg",
        "badDwelling",
        "badDogSize",
    ):
        assert out[bad_key]["ok"] is False, f"Expected {bad_key} to fail validation"

    assert out["noneFeedNoInfant"]["ok"] is True
    assert out["noneFeedNoInfant"]["input"]["feeding"] == "none"

    snake = out["snakeCase"]
    assert snake["ok"] is True
    # petLbs = 1*15 + 2*10 = 35 -> 35/128 = 0.2734375; base 2 + preg 0.25 = 2.5234375 -> 2.52
    assert snake["water"]["petLbs"] == 35
    assert math.isclose(snake["water"]["dailyWaterGal"], 2.52, rel_tol=1e-9)
    assert snake["food"]["hasSafeOffgridCooking"] is True
    assert snake["input"]["privateWell"] is True


def test_js_safety_hardening_flooded_well_smoke_power_cold_n95_and_rounding() -> None:
    engine = _extract_engine_js(render_prep_planner_page())
    out = _run_node_prep(
        engine,
        """(function() {
          var floodedWell = StormlampPrep.planHouseholdSupplies({
            days: 3,
            adults: 2,
            dwelling: "house",
            privateWell: true,
            hazards: ["hurricane_flood"]
          });
          var smokeNoPower = StormlampPrep.planHouseholdSupplies({
            days: 14,
            adults: 0,
            children: 2,
            dwelling: "apartment",
            hazards: ["wildfire_smoke"],
            capabilities: [],
            medicalNeeds: ["powered_medical_device"]
          });
          var quakeGas = StormlampPrep.planHouseholdSupplies({
            days: 30,
            adults: 2,
            infants: 1,
            feeding: "formula",
            cats: 1,
            dwelling: "house",
            hazards: ["earthquake", "extreme_cold"],
            capabilities: ["gas_range"]
          });
          return {
            rHalfUp: StormlampPrep.roundHalfUp(2.625, 2),
            floodedWell: floodedWell,
            floodedChecklist: StormlampPrep.formatPlainTextChecklist(floodedWell),
            smokeNoPower: smokeNoPower,
            quakeGas: quakeGas
          };
        })()""",
    )
    # ROUND_HALF_UP parity check
    assert math.isclose(out["rHalfUp"], 2.63, rel_tol=1e-9)

    # Flooded well on 3-day horizon: critical stop condition, NO "14-day" mandatory claim, 1 stage
    fw = out["floodedWell"]
    assert fw["ok"] is True
    assert fw["verdict"]["level"] == "critical"
    fw_conflicts = {c["code"]: c for c in fw["conflicts"]}
    assert "flooded_well" in fw_conflicts
    assert "DO NOT DRINK from a flooded private well" in fw_conflicts["flooded_well"]["detail"]
    assert "14-day" not in fw_conflicts["private_well"]["detail"]
    assert len(fw["stages"]) == 1
    assert all("Day 14" not in ev["when"] for ev in fw["runsOutFirst"])
    assert "DO NOT DRINK from a flooded private well" in out["floodedChecklist"]
    assert "do NOT remove fuel, sewage chemicals" in out["floodedChecklist"]

    # Smoke + zero backup power + child-only N95=0 + apartment water weight >120 lb + Hour-0 CPAP
    snp = out["smokeNoPower"]
    assert snp["ok"] is True
    assert snp["powerAndHazards"]["n95Count"] == 0
    snp_conflicts = {c["code"]: c for c in snp["conflicts"]}
    assert "smoke_no_power" in snp_conflicts
    assert "powered_medical_device" in snp_conflicts
    assert "HOUR-0" in snp_conflicts["powered_medical_device"]["title"]
    assert "Hour 0 (immediate)" in snp_conflicts["powered_medical_device"]["detail"]
    assert "20%" not in snp_conflicts["powered_medical_device"]["detail"]
    assert "12v" not in snp_conflicts["powered_medical_device"]["detail"].lower()
    # Apartment 14d water weight = 233.5 lb > 120 lb
    assert "apartment_water_weight" in {n["code"] for n in snp["water"]["notes"]}
    # Stage 2 incremental days (+11 days, not Stage 3)
    assert len(snp["stages"]) == 2
    assert "+11" in snp["stages"][1]["title"]

    # Quake + gas_range warning + heavy water haul (>60 lb/day) + SIDS sleep + diapers + cat litter
    qg = out["quakeGas"]
    assert qg["ok"] is True
    qg_conflicts = {c["code"]: c for c in qg["conflicts"]}
    assert "earthquake_gas_range" in qg_conflicts
    assert "heavy_water_haul" in {n["code"] for n in qg["water"]["notes"]}
    san_text = " ".join(i["item"] + " " + i["note"] for i in qg["sanitation"])
    assert "Card B1" in san_text
    assert "8-10" in san_text
    assert "Cat Litter" in san_text
    cold_mod = next(
        m for m in qg["powerAndHazards"]["hazardModules"] if "Extreme Cold" in m["item"]
    )
    assert "2x cold-rated sleeping bag" in cold_mod["note"]
    assert "wearable infant sleep sack" in cold_mod["note"]

    # Strict lowercase provenance vocabulary across all structured items
    allowed_prov = {"authority", "arithmetic", "judgment"}
    for plan in (fw, snp, qg):
        for c in plan["conflicts"]:
            assert c["provenance"] in allowed_prov
        for n in plan["water"]["notes"]:
            assert n["provenance"] in allowed_prov
        for w_item in plan["food"]["warnings"]:
            assert w_item["provenance"] in allowed_prov
        for s_item in plan["sanitation"]:
            assert s_item["provenance"] in allowed_prov
        for tier in ("tier1", "tier2", "tier3"):
            for k_item in plan["firstAid"][tier]:
                assert k_item["provenance"] in allowed_prov
        for grp in ("baseline", "powerNotes", "hazardModules"):
            for p_item in plan["powerAndHazards"][grp]:
                assert p_item["provenance"] in allowed_prov


def test_ui_dom_invalid_input_clears_stale_output_disables_actions_and_checks_clipboard() -> None:
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node not available in PATH")

    page = render_prep_planner_page()
    scripts = re.findall(r"<script[^>]*>(.*?)</script>", page, re.DOTALL)
    assert len(scripts) == 2
    engine_js, ui_js = scripts

    harness = f"""
    const elements = Object.create(null);
    function makeClassList() {{
      const set = new Set();
      return {{
        add: (c) => set.add(c),
        remove: (c) => set.delete(c),
        toggle(c, force) {{
          if (force === undefined) {{
            if (set.has(c)) {{ set.delete(c); }} else {{ set.add(c); }}
          }} else if (force) {{
            set.add(c);
          }} else {{
            set.delete(c);
          }}
        }},
        contains: (c) => set.has(c),
      }};
    }}
    function makeEl(tag, id) {{
      const node = {{
        tagName: tag.toUpperCase(),
        id: id || "",
        value: "",
        checked: false,
        disabled: false,
        validity: {{ badInput: false }},
        style: {{}},
        attrs: Object.create(null),
        classList: makeClassList(),
        children: [],
        listeners: Object.create(null),
        get firstChild() {{ return this.children[0] || null; }},
        set textContent(v) {{ this._text = String(v); this.children = v ? [{{ text: String(v) }}] : []; }},
        get textContent() {{
          if (this._text !== undefined && this.children.length <= 1) return this._text;
          return this.children.map((c) => (c.text !== undefined ? c.text : c.textContent)).join("");
        }},
        setAttribute(k, v) {{ this.attrs[k] = String(v); }},
        getAttribute(k) {{ return this.attrs[k] !== undefined ? this.attrs[k] : null; }},
        removeAttribute(k) {{ delete this.attrs[k]; }},
        appendChild(c) {{ this.children.push(c); return c; }},
        removeChild(c) {{
          const i = this.children.indexOf(c);
          if (i !== -1) this.children.splice(i, 1);
          return c;
        }},
        addEventListener(ev, fn) {{
          (this.listeners[ev] = this.listeners[ev] || []).push(fn);
        }},
        trigger(ev) {{
          const fns = this.listeners[ev] || [];
          for (const fn of fns) fn.call(this);
        }},
        select() {{}},
      }};
      if (id) elements[id] = node;
      return node;
    }}

    const ids = [
      "prep-adults", "prep-children", "prep-infants", "prep-preg", "prep-dogs", "prep-cats",
      "prep-feeding-wrap", "prep-dog-size-wrap", "prep-well", "prep-error-wrap",
      "plan-output-wrap", "out-verdict", "out-conflicts", "out-stages", "out-water",
      "out-food", "out-sanitation", "out-firstaid", "out-power", "print-profile-summary",
      "btn-print-plan", "btn-copy-checklist", "btn-copy-ai-prompt", "prep-action-status"
    ];
    for (const id of ids) makeEl("div", id);
    elements["prep-adults"].value = "2";
    elements["prep-children"].value = "0";
    elements["prep-infants"].value = "0";
    elements["prep-preg"].value = "0";
    elements["prep-dogs"].value = "0";
    elements["prep-cats"].value = "0";

    const day3Btn = makeEl("button");
    day3Btn.setAttribute("data-days", "3");
    const day14Btn = makeEl("button");
    day14Btn.setAttribute("data-days", "14");

    let printCalls = 0;
    let execCommandResult = false;
    global.window = {{
      print() {{ printCalls += 1; }},
    }};
    global.navigator = {{}};
    global.document = {{
      body: makeEl("body"),
      getElementById: (id) => elements[id] || null,
      querySelectorAll: (sel) => (sel === "[data-days]" ? [day3Btn, day14Btn] : []),
      createElement: (tag) => makeEl(tag),
      createTextNode: (t) => ({{ text: String(t) }}),
      execCommand: () => execCommandResult,
    }};

    {engine_js}
    {ui_js}

    // 1. Initial valid 14-day render
    const initStagesCount = elements["out-stages"].children[0].children.length;
    const initPrintDisabled = elements["btn-print-plan"].disabled;

    // 2. Switch to 3-day horizon -> only 1 stage rendered, no "Day 14" in conflicts/timeline
    day3Btn.trigger("click");
    const day3StagesCount = elements["out-stages"].children[0].children.length;
    const day3ConflictsText = elements["out-conflicts"].textContent;

    // 3. Clipboard fallback returning false reports failure cleanly
    execCommandResult = false;
    elements["btn-copy-checklist"].trigger("click");
    const copyFailStatus = elements["prep-action-status"].textContent;

    // 4. Blank adults input MUST error, CLEAR output boxes, hide wrap, and disable buttons
    elements["prep-adults"].value = "";
    elements["prep-adults"].trigger("input");
    const blankErrorText = elements["prep-error-wrap"].textContent;
    const blankWrapHidden = elements["plan-output-wrap"].classList.contains("hidden");
    const blankWaterChildren = elements["out-water"].children.length;
    const blankConflictsChildren = elements["out-conflicts"].children.length;
    const blankPrintDisabled = elements["btn-print-plan"].disabled;
    const blankCopyDisabled = elements["btn-copy-checklist"].disabled;
    const blankPromptDisabled = elements["btn-copy-ai-prompt"].disabled;
    elements["btn-print-plan"].trigger("click");
    const printCallsWhileInvalid = printCalls;

    // 5. badInput validity flag also rejected cleanly
    elements["prep-adults"].value = "2";
    elements["prep-adults"].validity.badInput = true;
    elements["prep-adults"].trigger("input");
    const badInputWrapHidden = elements["plan-output-wrap"].classList.contains("hidden");

    process.stdout.write(JSON.stringify({{
      initStagesCount,
      initPrintDisabled,
      day3StagesCount,
      day3HasDay14: day3ConflictsText.includes("Day 14"),
      copyFailStatus,
      blankErrorText,
      blankWrapHidden,
      blankWaterChildren,
      blankConflictsChildren,
      blankPrintDisabled,
      blankCopyDisabled,
      blankPromptDisabled,
      printCallsWhileInvalid,
      badInputWrapHidden
    }}));
    """
    proc = subprocess.run(
        [node_bin, "-e", harness],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    res = json.loads(proc.stdout)
    assert res["initStagesCount"] == 2
    assert res["initPrintDisabled"] is False
    assert res["day3StagesCount"] == 1
    assert res["day3HasDay14"] is False
    assert "failed" in res["copyFailStatus"].lower()
    assert "cannot be blank" in res["blankErrorText"].lower()
    assert res["blankWrapHidden"] is True
    assert res["blankWaterChildren"] == 0
    assert res["blankConflictsChildren"] == 0
    assert res["blankPrintDisabled"] is True
    assert res["blankCopyDisabled"] is True
    assert res["blankPromptDisabled"] is True
    assert res["printCallsWhileInvalid"] == 0
    assert res["badInputWrapHidden"] is True


def test_python_and_js_prep_planner_15_persona_parity() -> None:
    import tomllib
    from pathlib import Path

    from stormlamp.prep_planner import run_prep_planner

    personas_path = Path(__file__).resolve().parent.parent / "evals" / "prep_planner_personas.toml"
    data = tomllib.loads(personas_path.read_text(encoding="utf-8"))
    personas = data["personas"]
    assert len(personas) == 15

    engine = _extract_engine_js(render_prep_planner_page())
    payloads = [p["inputs"] for p in personas]
    js_out = _run_node_prep(
        engine,
        f"{{ results: ({json.dumps(payloads)}).map(function(inp) {{ "
        "return StormlampPrep.planHouseholdSupplies(inp); }) }",
    )
    js_list = js_out["results"]
    assert isinstance(js_list, list)
    assert len(js_list) == len(personas)

    for persona, js_plan in zip(personas, js_list, strict=True):
        pid = persona["id"]
        py_plan = run_prep_planner(persona["inputs"])
        assert js_plan["ok"] is True, f"{pid}: JS returned error {js_plan}"

        # Exact Water parity (shared ROUND_HALF_UP — zero tolerance!)
        py_w = py_plan["water"]
        js_w = js_plan["water"]
        assert js_w["dailyWaterGal"] == py_w["daily_water_gal"], pid
        assert js_w["storedDays"] == py_w["stored_days"], pid
        assert js_w["storedWaterGal"] == py_w["stored_water_gal"], pid
        assert js_w["storedWaterWeightLb"] == py_w["stored_water_weight_lb"], pid
        assert js_w["needsWaterReplenishment"] is py_w["needs_water_replenishment"], pid
        if py_w["needs_water_replenishment"]:
            assert js_w["sustainedDailyLiters"] == py_w["sustained_daily_liters"], pid
            assert js_w["sustainedDailyGal"] == py_w["sustained_daily_gal"], pid
            assert js_w["sustainedDailyWeightLb"] == py_w["sustained_daily_weight_lb"], pid

        # Exact unified viability_tier parity across all 15 personas
        assert js_plan["verdict"]["viabilityTier"] == py_plan["viability_tier"], pid

        # Exact Food & cooking parity (complete 555g UNHCR/WFP Table 2 basket)
        py_f = py_plan["food"]
        js_f = js_plan["food"]
        assert js_f["dailyKcal"] == py_f["daily_kcal"], pid
        assert js_f["hasSafeOffgridCooking"] is py_f["has_safe_offgrid_cooking"], pid
        assert js_f["noCookDays"] == py_f["no_cook_days"], pid
        assert js_f["stapleDays"] == py_f["staple_days"], pid
        assert js_f["uncoveredCookingDays"] == py_f["uncovered_cooking_days"], pid
        assert js_f["noCookWeightLb"] == py_f["no_cook_weight_lb"], pid
        if py_f["staple_days"] > 0:
            py_ds = py_f["dry_staples"]
            assert js_f["grainsKg"] == py_ds["grains_kg"], pid
            assert js_f["pulsesKg"] == py_ds["pulses_kg"], pid
            assert js_f["blendedFoodKg"] == py_ds["blended_food_kg"], pid
            assert js_f["oilKg"] == py_ds["oil_kg"], pid
            assert js_f["sugarKg"] == py_ds["sugar_kg"], pid
            assert js_f["saltG"] == py_ds["salt_g"], pid
            assert js_f["totalStaplesLb"] == py_ds["total_weight_lb"], pid

        # Hard dwelling/equipment conflict parity
        js_hard_conflicts = [
            c
            for c in js_plan["conflicts"]
            if c.get("code")
            in {"apartment_generator", "apartment_outdoor_stove", "apartment_wood_stove"}
        ]
        assert bool(js_hard_conflicts) is bool(py_plan["conflicts"]), pid

    # Infant with child-only caregiver (adults=0, children=1, infants=1) rejected identically in JS
    bad_infant = _run_node_prep(
        engine,
        (
            "StormlampPrep.planHouseholdSupplies("
            '{ days: 3, adults: 0, children: 1, infants: 1, feeding: "formula" })'
        ),
    )
    assert bad_infant["ok"] is False
    assert "adult" in bad_infant["error"].lower()


def test_aed_ux_steppers_sticky_bar_checkoffs_and_provenance_toggle() -> None:
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node not available in PATH")

    page = render_prep_planner_page({"epa-emergency-water"})

    # Static HTML checks for AED UX controls
    assert 'id="prep-sticky-bar"' in page
    assert 'id="btn-toggle-provenance"' in page
    assert 'id="btn-reset-prep"' in page
    assert 'id="prep-packed-progress"' in page
    assert 'id="plan-output-wrap" class="hide-provenance"' in page
    assert 'data-step-for="prep-adults"' in page
    assert 'id="prep-preg" type="number" min="0" max="20"' in page
    assert "Gas Range (match-lit burners)" in page
    assert "<h2>5. Toilets, Hygiene &amp; Pet Waste</h2>" in page
    assert "<h2>6. First-Aid &amp; Trauma Kit</h2>" in page
    assert "<h2>7. Power, Air, Heat &amp; Radio</h2>" in page

    scripts = re.findall(r"<script[^>]*>(.*?)</script>", page, re.DOTALL)
    assert len(scripts) == 2
    engine_js, ui_js = scripts

    harness = f"""
    const elements = Object.create(null);
    const allNodes = [];
    const store = Object.create(null);

    function makeClassList() {{
      const s = new Set();
      return {{
        add: (c) => s.add(c),
        remove: (c) => s.delete(c),
        contains: (c) => s.has(c),
        toggle(c, f) {{
          if (f === undefined) return s.has(c) ? (s.delete(c), false) : (s.add(c), true);
          return f ? (s.add(c), true) : (s.delete(c), false);
        }},
      }};
    }}
    function makeEl(tag, id) {{
      const node = {{
        tagName: tag.toUpperCase(),
        id: id || "",
        value: "",
        checked: false,
        disabled: false,
        validity: {{ badInput: false }},
        style: {{}},
        attrs: Object.create(null),
        classList: makeClassList(),
        children: [],
        listeners: Object.create(null),
        get firstChild() {{ return this.children[0] || null; }},
        set textContent(v) {{ this._text = String(v); this.children = v ? [{{ text: String(v) }}] : []; }},
        get textContent() {{
          if (this._text !== undefined && this.children.length <= 1) return this._text;
          return this.children.map((c) => (c.text !== undefined ? c.text : c.textContent)).join("");
        }},
        setAttribute(k, v) {{
          this.attrs[k] = String(v);
          if (k === "class") {{
            for (const part of String(v).split(/\\s+/)) if (part) this.classList.add(part);
          }}
        }},
        getAttribute(k) {{ return this.attrs[k] !== undefined ? this.attrs[k] : null; }},
        removeAttribute(k) {{ delete this.attrs[k]; }},
        appendChild(c) {{ this.children.push(c); return c; }},
        removeChild(c) {{
          const i = this.children.indexOf(c);
          if (i !== -1) this.children.splice(i, 1);
          return c;
        }},
        addEventListener(ev, fn) {{
          (this.listeners[ev] = this.listeners[ev] || []).push(fn);
        }},
        trigger(ev) {{
          const fns = this.listeners[ev] || [];
          for (const fn of fns) fn.call(this);
        }},
      }};
      if (id) elements[id] = node;
      allNodes.push(node);
      return node;
    }}

    function collectByClass(root, cls, out) {{
      if (!root || !root.children) return;
      if (root.classList && root.classList.contains(cls)) out.push(root);
      for (const ch of root.children) collectByClass(ch, cls, out);
    }}

    const ids = [
      "prep-sticky-bar", "sticky-badge", "sticky-metrics",
      "prep-packed-progress", "btn-toggle-provenance", "btn-reset-prep",
      "prep-adults", "prep-children", "prep-infants", "prep-preg", "prep-dogs", "prep-cats",
      "prep-feeding-wrap", "prep-dog-size-wrap", "prep-well", "prep-error-wrap",
      "plan-output-wrap", "out-verdict", "out-conflicts", "out-stages", "out-water",
      "out-food", "out-sanitation", "out-firstaid", "out-power", "print-profile-summary",
      "btn-print-plan", "btn-copy-checklist", "btn-copy-ai-prompt", "prep-action-status"
    ];
    for (const id of ids) makeEl("div", id);
    const outIds = [
      "out-verdict", "out-conflicts", "out-stages", "out-water",
      "out-food", "out-sanitation", "out-firstaid", "out-power"
    ];
    for (const childId of outIds) {{
      elements["plan-output-wrap"].appendChild(elements[childId]);
    }}
    elements["plan-output-wrap"].classList.add("hide-provenance");
    elements["prep-adults"].value = "2";
    elements["prep-adults"].setAttribute("min", "0");
    elements["prep-adults"].setAttribute("max", "20");
    elements["prep-children"].value = "0";
    elements["prep-infants"].value = "0";
    elements["prep-preg"].value = "0";
    elements["prep-preg"].setAttribute("min", "0");
    elements["prep-preg"].setAttribute("max", "20");
    elements["prep-dogs"].value = "0";
    elements["prep-cats"].value = "0";

    const stepAdultsDown = makeEl("button");
    stepAdultsDown.setAttribute("data-step-for", "prep-adults");
    stepAdultsDown.setAttribute("data-step", "-1");
    const stepAdultsUp = makeEl("button");
    stepAdultsUp.setAttribute("data-step-for", "prep-adults");
    stepAdultsUp.setAttribute("data-step", "1");
    const stepInfantsUp = makeEl("button");
    stepInfantsUp.setAttribute("data-step-for", "prep-infants");
    stepInfantsUp.setAttribute("data-step", "1");
    const hazCold = makeEl("button");
    hazCold.setAttribute("data-hazard", "extreme_cold");

    global.window = {{
      localStorage: {{
        getItem: (k) => (k in store ? store[k] : null),
        setItem: (k, v) => {{ store[k] = String(v); }},
        removeItem: (k) => {{ delete store[k]; }},
      }},
      print() {{}},
    }};
    global.navigator = {{}};
    global.document = {{
      body: makeEl("body"),
      getElementById: (id) => elements[id] || null,
      querySelectorAll: (sel) => {{
        if (sel === "[data-step-for]") return [stepAdultsDown, stepAdultsUp, stepInfantsUp];
        if (sel === "[data-hazard]") return [hazCold];
        if (sel === ".kit-check") {{
          const found = [];
          collectByClass(elements["plan-output-wrap"], "kit-check", found);
          return found;
        }}
        return [];
      }},
      createElement: (tag) => makeEl(tag),
      createTextNode: (t) => ({{ text: String(t) }}),
    }};

    {engine_js}
    {ui_js}

    const initBadge = elements["sticky-badge"].textContent;
    const initWaterText = elements["out-water"].textContent;
    const initFoodText = elements["out-food"].textContent;
    const initHiddenProv = elements["plan-output-wrap"].classList.contains("hide-provenance");

    // 1. Poka-yoke steppers: adults 2 -> 3 updates prep-preg max to 3; cannot step adults below 1
    stepAdultsUp.trigger("click");
    const adultsAfterUp = elements["prep-adults"].value;
    const pregMaxAfterUp = elements["prep-preg"].getAttribute("max");
    stepAdultsDown.trigger("click");
    stepAdultsDown.trigger("click");
    stepAdultsDown.trigger("click");
    const adultsFlooredAt1 = elements["prep-adults"].value;

    // 2. Selecting Extreme Cold flips sticky bar immediately to NOT VIABLE · 1 BLOCKER
    hazCold.trigger("click");
    const coldBadge = elements["sticky-badge"].textContent;
    const coldBarDanger = elements["prep-sticky-bar"].classList.contains("danger");
    const coldVerdictText = elements["out-verdict"].textContent;

    // 3. Toggle provenance visibility
    elements["btn-toggle-provenance"].trigger("click");
    const provVisibleAfterToggle = !elements["plan-output-wrap"].classList.contains("hide-provenance");

    // 4. Interactive check-off persists & updates packed counter
    const boxes = global.document.querySelectorAll(".kit-check");
    const totalBoxes = boxes.length;
    boxes[0].checked = true;
    boxes[0].trigger("change");
    const packedAfterCheck = elements["prep-packed-progress"].textContent;
    const savedJsonPresent = Boolean(store["stormlamp.prep.v1"]);

    // 5. Reset clears storage, checkmarks, and restores defaults
    elements["btn-reset-prep"].trigger("click");
    const adultsAfterReset = elements["prep-adults"].value;
    const packedAfterReset = elements["prep-packed-progress"].textContent;
    const provHiddenAfterReset = elements["plan-output-wrap"].classList.contains("hide-provenance");

    process.stdout.write(JSON.stringify({{
      initBadge,
      initWaterHasAquatainers: initWaterText.includes("Aquatainers"),
      initFoodHasCans: initFoodText.includes("cans/pouches"),
      initHiddenProv,
      adultsAfterUp,
      pregMaxAfterUp,
      adultsFlooredAt1,
      coldBadge,
      coldBarDanger,
      coldVerdictText,
      provVisibleAfterToggle,
      totalBoxes,
      packedAfterCheck,
      savedJsonPresent,
      adultsAfterReset,
      packedAfterReset,
      provHiddenAfterReset
    }}));
    """
    proc = subprocess.run(
        [node_bin, "-e", harness],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    res = json.loads(proc.stdout)
    assert res["initBadge"] == "READY"
    assert res["initWaterHasAquatainers"] is True
    assert res["initFoodHasCans"] is True
    assert res["initHiddenProv"] is True
    assert res["adultsAfterUp"] == "3"
    assert res["pregMaxAfterUp"] == "3"
    assert res["adultsFlooredAt1"] == "1"
    assert "FIX FIRST" in res["coldBadge"]
    assert "1 BLOCKER" in res["coldBadge"]
    assert res["coldBarDanger"] is True
    assert "Extreme Cold" in res["coldVerdictText"]
    assert res["provVisibleAfterToggle"] is True
    assert res["totalBoxes"] >= 8
    assert res["packedAfterCheck"].startswith("Packed: 1 / ")
    assert res["savedJsonPresent"] is True
    assert res["adultsAfterReset"] == "2"
    assert res["packedAfterReset"].startswith("Packed: 0 / ")
    assert res["provHiddenAfterReset"] is True


