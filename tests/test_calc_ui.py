"""Tests for the zero-CDN offline emergency calculators web UI (/emergency/calc)."""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from typing import Any

import pytest

from stormlamp.calc_ui import render_calculators_page

_ENGINE_SCRIPT_RE = re.compile(
    r'<script id="stormlamp-calc-engine">(.*?)</script>',
    re.DOTALL,
)


def _extract_engine_js(html_doc: str) -> str:
    match = _ENGINE_SCRIPT_RE.search(html_doc)
    assert match is not None, "Expected <script id='stormlamp-calc-engine'> in rendered HTML"
    return match.group(1)


def _run_node_calc(engine_js: str, call_expr: str) -> dict[str, object]:
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node not available in PATH")

    runner = (
        f"{engine_js}\n"
        f"const res = ({call_expr});\n"
        "process.stdout.write(JSON.stringify(res, (_k, v) => "
        "(v === Infinity ? '__INF__' : v)));\n"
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


def test_render_html_structure_and_zero_cdn() -> None:
    page = render_calculators_page()

    assert page.startswith("<!DOCTYPE html>")
    assert "<title>" in page
    assert "http://" not in page.lower()
    assert "https://" not in page.lower()
    assert "<link " not in page.lower()
    assert "<script src=" not in page.lower()
    assert "@import" not in page.lower()

    # Visual & accessibility essentials
    assert "#991b1b" in page
    assert "font-size: 16px" in page
    assert "@media print" in page
    assert "@media (max-width: 640px)" in page
    # The jump bar stays pinned on phones and wraps into two compact rows instead of clipping.
    assert ".jump-bar { position: static; }" not in page
    phone_css = page.split("nothing clips off-screen to the right. */")[1]
    phone_css = phone_css.split("@media (max-width: 560px)")[0]
    assert phone_css.lstrip().startswith("@media (max-width: 640px) {")
    assert "flex-wrap: wrap;" in phone_css
    assert "overflow-x: auto;" not in phone_css
    assert "LIFE-SAFETY VERIFICATION REQUIRED" not in page
    assert "Check the prescribed dose and the concentration on the bottle." in page
    assert "Use a tested recipe for your food and jar size." in page

    # No-script fallback inside <main>
    assert "<main>" in page
    noscript_match = re.search(r"<noscript>(.*?)</noscript>", page, re.DOTALL)
    assert noscript_match is not None
    noscript_body = noscript_match.group(1)
    assert 'href="/emergency/binder"' in noscript_body
    assert 'href="/emergency/manuals"' in noscript_body

    # No unsafe canning defaults & no decimal-only keyboard blocking negative signs
    can_elev_match = re.search(r'<input id="can-elev"[^>]*>', page)
    assert can_elev_match is not None
    assert 'value="0"' not in can_elev_match.group(0)
    assert 'inputmode="decimal"' not in can_elev_match.group(0)

    can_base_match = re.search(r'<input id="can-base-min"[^>]*>', page)
    assert can_base_match is not None
    assert 'value="15"' not in can_base_match.group(0)

    for neg_input_id in ("pwr-temp", "unit-f", "unit-c"):
        inp_match = re.search(rf'<input id="{neg_input_id}"[^>]*>', page)
        assert inp_match is not None
        assert 'inputmode="decimal"' not in inp_match.group(0)

    # Clear bottle concentration chip labels
    assert "Bottle: 160 mg / 5 mL (verify label)" in page

    # Top nav matching unified primary Stormlamp destinations
    for href in (
        'href="/emergency"',
        'href="/emergency/plan"',
        'href="/emergency/prep"',
        'href="/emergency/binder"',
        'href="/emergency/calc"',
        'href="/emergency/gear"',
        'href="/emergency/maps"',
    ):
        assert href in page

    # All 6 calculator sections + jump anchors
    for section_id in ("water", "ors", "dosing", "canning", "power", "units"):
        assert f'id="{section_id}"' in page
        assert f'href="#{section_id}"' in page

    # Built-in water contact timer controls
    assert 'id="water-timer-display"' in page
    assert 'id="water-timer-start"' in page
    assert 'id="water-timer-pause"' in page
    assert 'id="water-timer-reset"' in page


def test_strict_xss_safety_no_unsafe_dom_sinks() -> None:
    page = render_calculators_page()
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


def test_manual_reference_links_adapt_to_indexed_docs() -> None:
    empty_page = render_calculators_page(set())
    assert "/emergency/reader/" not in empty_page
    assert "/emergency/search?q=bleach+water+disinfection" in empty_page
    assert "/emergency/search?q=WHO+homemade+ORS+sugar+salt" in empty_page
    assert "/emergency/search?q=pediatric+dosing+mg%2Fkg" in empty_page
    assert "/emergency/search?q=USDA+pressure+canning+altitude+PSI" in empty_page
    assert "/emergency/binder" in empty_page

    full_page = render_calculators_page(
        {
            "epa-emergency-water",
            "who-pocket-pediatrics",
            "msf-essential-drugs",
            "usda-home-canning-539",
        }
    )
    assert "/emergency/reader/epa-emergency-water/2" in full_page
    assert "/emergency/reader/who-pocket-pediatrics/1" in full_page
    assert "/emergency/reader/msf-essential-drugs/1" in full_page
    assert "/emergency/reader/usda-home-canning-539/35" in full_page
    assert "/emergency/reader/usda-home-canning-539/5" in full_page
    assert "/emergency/binder" in full_page


def test_js_water_chlorination_vectors() -> None:
    engine = _extract_engine_js(render_calculators_page())
    out = _run_node_calc(
        engine,
        """({
          gal6: StormlampCalc.calcWaterChlorination({
            volume: 1, unit: "gal", bleachPct: 6.0, cloudy: false, coldWater: false
          }),
          gal6ColdOnly: StormlampCalc.calcWaterChlorination({
            volume: 1, unit: "gal", bleachPct: 6.0, cloudy: false, coldWater: true
          }),
          gal6CloudyCold: StormlampCalc.calcWaterChlorination({
            volume: 1, unit: "gal", bleachPct: 6.0, cloudy: true, coldWater: true
          }),
          gal2_6: StormlampCalc.calcWaterChlorination({
            volume: 2, unit: "gal", bleachPct: 6.0, cloudy: false, coldWater: false
          }),
          gal4_6: StormlampCalc.calcWaterChlorination({
            volume: 4, unit: "gal", bleachPct: 6.0, cloudy: false, coldWater: false
          }),
          gal8_6: StormlampCalc.calcWaterChlorination({
            volume: 8, unit: "gal", bleachPct: 6.0, cloudy: false, coldWater: false
          }),
          gal2_825: StormlampCalc.calcWaterChlorination({
            volume: 2, unit: "gal", bleachPct: 8.25, cloudy: false, coldWater: false
          }),
          gal4_825: StormlampCalc.calcWaterChlorination({
            volume: 4, unit: "gal", bleachPct: 8.25, cloudy: false, coldWater: false
          }),
          gal8_825: StormlampCalc.calcWaterChlorination({
            volume: 8, unit: "gal", bleachPct: 8.25, cloudy: false, coldWater: false
          }),
          gal2_75_cc: StormlampCalc.calcWaterChlorination({
            volume: 2, unit: "gal", bleachPct: 7.5, cloudy: true, coldWater: true
          }),
          gal825: StormlampCalc.calcWaterChlorination({
            volume: 1, unit: "gal", bleachPct: 8.25, cloudy: false, coldWater: false
          }),
          oneLiter: StormlampCalc.calcWaterChlorination({
            volume: 1, unit: "L", bleachPct: 6.0, cloudy: false, coldWater: false
          }),
          oneQuart: StormlampCalc.calcWaterChlorination({
            volume: 1, unit: "qt", bleachPct: 6.0, cloudy: false, coldWater: false
          }),
          fiveGal: StormlampCalc.calcWaterChlorination({
            volume: 5, unit: "gal", bleachPct: 6.0, cloudy: false, coldWater: false
          }),
          tooSmall: StormlampCalc.calcWaterChlorination({
            volume: 200, unit: "mL", bleachPct: 6.0, cloudy: false, coldWater: false
          }),
          tooLarge: StormlampCalc.calcWaterChlorination({
            volume: 1001, unit: "L", bleachPct: 6.0, cloudy: false, coldWater: false
          }),
          blankVol: StormlampCalc.calcWaterChlorination({
            volume: "", unit: "gal", bleachPct: 6.0, cloudy: false, coldWater: false
          }),
          badPct: StormlampCalc.calcWaterChlorination({
            volume: 1, unit: "gal", bleachPct: 15.0, cloudy: false, coldWater: false
          }),
          timerStart: StormlampCalc.calcTimerRemainingSeconds(1800000, 0),
          timerSubSec: StormlampCalc.calcTimerRemainingSeconds(1000500, 1000000),
          timerExact: StormlampCalc.calcTimerRemainingSeconds(1000000, 1000000),
          timerPastSleep: StormlampCalc.calcTimerRemainingSeconds(1000000, 2500000)
        })""",
    )

    gal6 = out["gal6"]
    assert isinstance(gal6, dict)
    assert gal6["ok"] is True
    assert gal6["drops"] == 8
    assert math.isclose(float(gal6["ml"]), 0.40, rel_tol=1e-9)
    assert gal6["waitMinutes"] == 30
    assert gal6["tspFraction"] is None
    assert math.isclose(float(gal6["estPpm"]), (0.40 * 6.0 * 10.0) / 3.785411784, rel_tol=1e-6)
    warnings_text = " ".join(str(w) for w in gal6["warnings"])  # type: ignore[union-attr]
    assert "Cryptosporidium" in warnings_text
    assert "ammonia" in warnings_text.lower()
    assert "DO NOT DRINK" in warnings_text
    assert "5,000 ft" in warnings_text

    # EPA doubles dose for very cold water even when clear
    cold_only = out["gal6ColdOnly"]
    assert isinstance(cold_only, dict)
    assert cold_only["multiplier"] == 2
    assert cold_only["drops"] == 16
    assert math.isclose(float(cold_only["ml"]), 0.80, rel_tol=1e-9)
    assert cold_only["waitMinutes"] == 60
    assert cold_only["tspFraction"] == "~1/4 tsp"

    cloudy = out["gal6CloudyCold"]
    assert isinstance(cloudy, dict)
    assert cloudy["multiplier"] == 2
    assert cloudy["drops"] == 16
    assert math.isclose(float(cloudy["ml"]), 0.80, rel_tol=1e-9)
    assert cloudy["waitMinutes"] == 60
    assert cloudy["tspFraction"] == "~1/4 tsp"

    # Round UP clear drops first, then multiply by 2: ceil(12.1133) = 13 -> 26 drops
    assert out["gal2_75_cc"]["drops"] == 26  # type: ignore[index]

    # Exact EPA round-UP kitchen teaspoon table vectors (including 1/3 and 2/3)
    assert out["gal2_6"]["tspFraction"] == "~1/4 tsp"  # type: ignore[index]
    assert out["gal4_6"]["tspFraction"] == "~1/3 tsp"  # type: ignore[index]
    assert out["gal8_6"]["tspFraction"] == "~2/3 tsp"  # type: ignore[index]
    assert out["gal2_825"]["tspFraction"] == "~1/8 tsp"  # type: ignore[index]
    assert out["gal4_825"]["tspFraction"] == "~1/4 tsp"  # type: ignore[index]
    assert out["gal8_825"]["tspFraction"] == "~1/2 tsp"  # type: ignore[index]

    gal825 = out["gal825"]
    assert isinstance(gal825, dict)
    assert gal825["drops"] == 6

    one_l = out["oneLiter"]
    assert isinstance(one_l, dict)
    assert one_l["drops"] == 2
    assert math.isclose(float(one_l["ml"]), 0.10, rel_tol=1e-9)

    one_qt = out["oneQuart"]
    assert isinstance(one_qt, dict)
    assert one_qt["drops"] == 2

    five_gal = out["fiveGal"]
    assert isinstance(five_gal, dict)
    assert five_gal["drops"] == 38
    assert five_gal["tspFraction"] == "~1/2 tsp"

    # Strict bounds & blank checks
    assert out["tooSmall"]["ok"] is False  # type: ignore[index]
    assert "< 0.25 L" in str(out["tooSmall"]["error"])  # type: ignore[index]
    assert out["tooLarge"]["ok"] is False  # type: ignore[index]
    assert out["blankVol"]["ok"] is False  # type: ignore[index]
    assert out["badPct"]["ok"] is False  # type: ignore[index]

    # Wall-clock timer math
    assert out["timerStart"] == 1800
    assert out["timerSubSec"] == 1
    assert out["timerExact"] == 0
    assert out["timerPastSleep"] == 0


def test_js_ors_vectors() -> None:
    engine = _extract_engine_js(render_calculators_page())
    out = _run_node_calc(
        engine,
        """({
          oneL: StormlampCalc.calcOrs({ volume: 1, unit: "L" }),
          quarterL: StormlampCalc.calcOrs({ volume: 250, unit: "mL" }),
          oneQt: StormlampCalc.calcOrs({ volume: 1, unit: "qt" }),
          oneCupTooSmall: StormlampCalc.calcOrs({ volume: 1, unit: "cup" }),
          threeGal: StormlampCalc.calcOrs({ volume: 3, unit: "gal" }),
          tooLarge: StormlampCalc.calcOrs({ volume: 101, unit: "L" }),
          blankVol: StormlampCalc.calcOrs({ volume: "", unit: "L" }),
          saltDownSmall: StormlampCalc.formatSaltTspDown(0.10)
        })""",
    )

    one_l = out["oneL"]
    assert isinstance(one_l, dict)
    assert one_l["ok"] is True
    assert math.isclose(float(one_l["sugarTsp"]), 6.0, rel_tol=1e-9)
    assert math.isclose(float(one_l["sugarGrams"]), 30.0, rel_tol=1e-9)
    assert math.isclose(float(one_l["saltTsp"]), 0.5, rel_tol=1e-9)
    assert math.isclose(float(one_l["saltGrams"]), 2.5, rel_tol=1e-9)
    assert one_l["saltTspPractical"] == "1/2 level tsp"
    assert one_l["smallBatchWarning"] is False
    assert one_l["largeBatchWarning"] is False
    mandatory_text = " ".join(str(w) for w in one_l["mandatoryWarnings"])  # type: ignore[union-attr]
    assert "secondary" in mandatory_text.lower()

    quarter_l = out["quarterL"]
    assert isinstance(quarter_l, dict)
    assert quarter_l["ok"] is True
    assert quarter_l["smallBatchWarning"] is True
    assert math.isclose(float(quarter_l["saltGrams"]), 0.625, rel_tol=1e-9)
    assert quarter_l["saltTspPractical"] == "1/8 level tsp"

    # 1 qt -> 0.473 tsp salt rounds DOWN to 3/8 level tsp (never up to 1/2!)
    one_qt = out["oneQt"]
    assert isinstance(one_qt, dict)
    assert one_qt["ok"] is True
    assert one_qt["saltTspPractical"] == "3/8 level tsp"

    # < 0.25 L rejected to prevent hypernatremia
    one_cup = out["oneCupTooSmall"]
    assert isinstance(one_cup, dict)
    assert one_cup["ok"] is False
    assert "hypernatremia" in str(one_cup["error"]).lower()

    three_gal = out["threeGal"]
    assert isinstance(three_gal, dict)
    assert three_gal["smallBatchWarning"] is False
    assert three_gal["largeBatchWarning"] is True

    assert out["tooLarge"]["ok"] is False  # type: ignore[index]
    assert out["blankVol"]["ok"] is False  # type: ignore[index]
    assert out["saltDownSmall"] is None


def test_js_weight_based_dosing_vectors() -> None:
    engine = _extract_engine_js(render_calculators_page())
    out = _run_node_calc(
        engine,
        """({
          normal: StormlampCalc.calcWeightBasedDose({
            weight: 15, weightUnit: "kg", mgPerKg: 15,
            maxSingleMg: 500, suspMg: 160, suspMl: 5,
            dosesPerDay: 4, maxDailyMg: 1000
          }),
          cappedLb: StormlampCalc.calcWeightBasedDose({
            weight: 44, weightUnit: "lb", mgPerKg: 30,
            maxSingleMg: 500, suspMg: 250, suspMl: 5,
            dosesPerDay: 4, maxDailyMg: 1500
          }),
          singleExceedsDailyNoFreq: StormlampCalc.calcWeightBasedDose({
            weight: 50, weightUnit: "kg", mgPerKg: 20,
            maxDailyMg: 800
          }),
          sanityTiny: StormlampCalc.calcWeightBasedDose({
            weight: 1.0, weightUnit: "kg", mgPerKg: 1,
            suspMg: 100, suspMl: 5
          }),
          unmeasurableVol: StormlampCalc.calcWeightBasedDose({
            weight: 3.0, weightUnit: "kg", mgPerKg: 0.04,
            suspMg: 100, suspMl: 5
          }),
          sanityHuge: StormlampCalc.calcWeightBasedDose({
            weight: 210, weightUnit: "kg", mgPerKg: 20,
            suspMg: 100, suspMl: 5
          }),
          tooLight: StormlampCalc.calcWeightBasedDose({
            weight: 0.4, weightUnit: "kg", mgPerKg: 10
          }),
          tooHeavy: StormlampCalc.calcWeightBasedDose({
            weight: 501, weightUnit: "kg", mgPerKg: 10
          }),
          fracFreq: StormlampCalc.calcWeightBasedDose({
            weight: 15, weightUnit: "kg", mgPerKg: 10, dosesPerDay: 2.5
          }),
          fmtTiny: StormlampCalc.formatDoseSigFigs(0.03, false),
          fmtTinyMl: StormlampCalc.formatDoseSigFigs(0.006, true),
          fmtSixthFloor: StormlampCalc.formatDoseSigFigs(1 / 6, true),
          fmtThirdFloor: StormlampCalc.formatDoseSigFigs(500 / 3, true),
          fmtExact115: StormlampCalc.formatDoseSigFigs(1.15, true)
        })""",
    )

    normal = out["normal"]
    assert isinstance(normal, dict)
    assert normal["ok"] is True
    assert math.isclose(float(normal["singleMg"]), 225.0, rel_tol=1e-9)
    assert normal["singleDoseCapApplied"] is False
    assert math.isclose(float(normal["singleMl"]), 7.03125, rel_tol=1e-9)
    assert math.isclose(float(normal["dailyMg"]), 900.0, rel_tol=1e-9)
    assert normal["exceedsMaxDaily"] is False
    assert normal["scheduleValid"] is True
    assert normal["weightOutOfRange"] is False
    assert normal["unmeasurableVolumeWarning"] is False

    capped = out["cappedLb"]
    assert isinstance(capped, dict)
    assert math.isclose(float(capped["weightKg"]), 44 * 0.45359237, rel_tol=1e-9)
    assert capped["singleDoseCapApplied"] is True
    assert math.isclose(float(capped["singleMg"]), 500.0, rel_tol=1e-9)
    assert math.isclose(float(capped["singleMl"]), 10.0, rel_tol=1e-9)
    assert math.isclose(float(capped["dailyMg"]), 2000.0, rel_tol=1e-9)
    assert capped["exceedsMaxDaily"] is True
    assert capped["scheduleValid"] is False
    assert math.isclose(float(capped["maxPerDoseForDailyCap"]), 375.0, rel_tol=1e-9)

    # Single dose exceeds maxDailyMg even when dosesPerDay is blank
    no_freq = out["singleExceedsDailyNoFreq"]
    assert isinstance(no_freq, dict)
    assert no_freq["ok"] is True
    assert no_freq["dosesPerDay"] is None
    assert no_freq["exceedsMaxDaily"] is True
    assert no_freq["scheduleValid"] is False

    tiny = out["sanityTiny"]
    assert isinstance(tiny, dict)
    assert tiny["weightOutOfRange"] is True
    assert tiny["volumeLowWarning"] is True
    assert tiny["unmeasurableVolumeWarning"] is True

    unmeas = out["unmeasurableVol"]
    assert isinstance(unmeas, dict)
    assert math.isclose(float(unmeas["singleMl"]), 0.006, rel_tol=1e-9)
    assert unmeas["unmeasurableVolumeWarning"] is True

    huge = out["sanityHuge"]
    assert isinstance(huge, dict)
    assert huge["weightOutOfRange"] is True
    assert huge["volumeHighWarning"] is True

    assert out["tooLight"]["ok"] is False  # type: ignore[index]
    assert out["tooHeavy"]["ok"] is False  # type: ignore[index]
    assert out["fracFreq"]["ok"] is False  # type: ignore[index]

    assert out["fmtTiny"] == "0.03"
    assert out["fmtTinyMl"] == "0.006"
    assert out["fmtSixthFloor"] == "0.166"
    assert out["fmtThirdFloor"] == "166.6"
    assert out["fmtExact115"] == "1.15"


def test_js_canning_and_altitude_boil_vectors() -> None:
    engine = _extract_engine_js(render_calculators_page())
    out = _run_node_calc(
        engine,
        """({
          blankElev: StormlampCalc.calcCanningAltitude({
            elevation: "", elevationUnit: "ft", method: "dial"
          }),
          dial0: StormlampCalc.calcCanningAltitude({
            elevation: 0, elevationUnit: "ft", method: "dial"
          }),
          dial2000: StormlampCalc.calcCanningAltitude({
            elevation: 2000, elevationUnit: "ft", method: "dial"
          }),
          dial2001: StormlampCalc.calcCanningAltitude({
            elevation: 2001, elevationUnit: "ft", method: "dial"
          }),
          dial5000: StormlampCalc.calcCanningAltitude({
            elevation: 5000, elevationUnit: "ft", method: "dial"
          }),
          dial5001: StormlampCalc.calcCanningAltitude({
            elevation: 5001, elevationUnit: "ft", method: "dial"
          }),
          dial5500: StormlampCalc.calcCanningAltitude({
            elevation: 5500, elevationUnit: "ft", method: "dial"
          }),
          dial8000: StormlampCalc.calcCanningAltitude({
            elevation: 8000, elevationUnit: "ft", method: "dial"
          }),
          dial10000: StormlampCalc.calcCanningAltitude({
            elevation: 10000, elevationUnit: "ft", method: "dial"
          }),
          dialOver: StormlampCalc.calcCanningAltitude({
            elevation: 10500, elevationUnit: "ft", method: "dial"
          }),
          elevTooLow: StormlampCalc.calcCanningAltitude({
            elevation: -301, elevationUnit: "ft", method: "dial"
          }),
          elevTooHigh: StormlampCalc.calcCanningAltitude({
            elevation: 20001, elevationUnit: "ft", method: "dial"
          }),
          wt1000: StormlampCalc.calcCanningAltitude({
            elevation: 1000, elevationUnit: "ft", method: "weighted"
          }),
          wt1001: StormlampCalc.calcCanningAltitude({
            elevation: 1001, elevationUnit: "ft", method: "weighted"
          }),
          wbMissingBase: StormlampCalc.calcCanningAltitude({
            elevation: 5000, elevationUnit: "ft", method: "water_bath", baseMinutes: ""
          }),
          wbFracBase: StormlampCalc.calcCanningAltitude({
            elevation: 5000, elevationUnit: "ft", method: "water_bath", baseMinutes: 15.5
          }),
          wb5000: StormlampCalc.calcCanningAltitude({
            elevation: 5000, elevationUnit: "ft", method: "water_bath", baseMinutes: 15
          }),
          wb9000: StormlampCalc.calcCanningAltitude({
            elevation: 9000, elevationUnit: "ft", method: "water_bath", baseMinutes: 20
          }),
          metric304_8m: StormlampCalc.calcCanningAltitude({
            elevation: 304.8, elevationUnit: "m", method: "weighted"
          }),
          metric609_6m: StormlampCalc.calcCanningAltitude({
            elevation: 609.6, elevationUnit: "m", method: "dial"
          }),
          metric2000m: StormlampCalc.calcCanningAltitude({
            elevation: 2000, elevationUnit: "m", method: "dial"
          }),
          metric3048m: StormlampCalc.calcCanningAltitude({
            elevation: 3048, elevationUnit: "m", method: "dial"
          }),
          boil999: StormlampCalc.calcCanningAltitude({
            elevation: 999, elevationUnit: "ft", method: "dial"
          })
        })""",
    )

    assert out["blankElev"]["ok"] is False  # type: ignore[index]
    assert "Enter your elevation" in str(out["blankElev"]["error"])  # type: ignore[index]
    assert out["elevTooLow"]["ok"] is False  # type: ignore[index]
    assert out["elevTooHigh"]["ok"] is False  # type: ignore[index]
    assert out["wbMissingBase"]["ok"] is False  # type: ignore[index]
    assert out["wbFracBase"]["ok"] is False  # type: ignore[index]

    assert out["dial0"]["psi"] == 11  # type: ignore[index]
    assert out["dial2000"]["psi"] == 11  # type: ignore[index]
    assert out["dial2001"]["psi"] == 12  # type: ignore[index]
    assert out["dial5000"]["drinkingWaterBoilMinutes"] == 1  # type: ignore[index]
    assert out["dial5001"]["drinkingWaterBoilMinutes"] == 3  # type: ignore[index]
    assert out["dial5500"]["psi"] == 13  # type: ignore[index]
    assert out["dial5500"]["suspectFoodBoilMinutes"] == 15  # type: ignore[index]
    assert out["dial8000"]["psi"] == 14  # type: ignore[index]
    assert out["dial10000"]["psi"] == 15  # type: ignore[index]
    assert out["dialOver"]["psi"] is None  # type: ignore[index]
    assert out["dialOver"]["exceedsUsdaTable"] is True  # type: ignore[index]
    dial_warn = " ".join(str(w) for w in out["dial0"]["warnings"])  # type: ignore[index]
    assert "RESTART" in dial_warn
    assert "usda-home-canning-539" in dial_warn

    assert out["wt1000"]["psi"] == 10  # type: ignore[index]
    assert out["wt1000"]["suspectFoodBoilMinutes"] == 11  # type: ignore[index]
    assert out["wt1001"]["psi"] == 15  # type: ignore[index]

    wb5000 = out["wb5000"]
    assert isinstance(wb5000, dict)
    assert wb5000["addMinutes"] == 10
    assert wb5000["totalWaterBathMinutes"] == 25

    wb9000 = out["wb9000"]
    assert isinstance(wb9000, dict)
    assert wb9000["addMinutes"] == 20
    assert wb9000["totalWaterBathMinutes"] == 40

    # Exact metric conversion boundaries (1 / 0.3048)
    m304 = out["metric304_8m"]
    assert isinstance(m304, dict)
    assert m304["psi"] == 10
    assert m304["suspectFoodBoilMinutes"] == 11

    m609 = out["metric609_6m"]
    assert isinstance(m609, dict)
    assert m609["psi"] == 11
    assert m609["suspectFoodBoilMinutes"] == 12

    m3048 = out["metric3048m"]
    assert isinstance(m3048, dict)
    assert m3048["psi"] == 15
    assert m3048["exceedsUsdaTable"] is False
    assert m3048["suspectFoodBoilMinutes"] == 20

    # 2000 m = 6561.68 ft -> dial 14 PSI, water boil 3 min (>5000 ft), suspect boil 16 min
    m2000 = out["metric2000m"]
    assert isinstance(m2000, dict)
    assert m2000["psi"] == 14
    assert m2000["drinkingWaterBoilMinutes"] == 3
    assert m2000["suspectFoodBoilMinutes"] == 16

    assert out["boil999"]["suspectFoodBoilMinutes"] == 10  # type: ignore[index]


def test_js_battery_solar_and_freeze_lockout_vectors() -> None:
    engine = _extract_engine_js(render_calculators_page())
    out = _run_node_calc(
        engine,
        """({
          surplus: StormlampCalc.calcBatteryAutonomy({
            capacityMode: "volts_ah", volts: 12.8, ah: 100,
            usableDodPct: 80, startSocPct: 100, inverterEffPct: 85,
            loadMode: "watts_hours", loadWatts: 50, loadHoursPerDay: 8,
            solarPanelWatts: 200, peakSunHours: 4, solarDeratePct: 75,
            tempValue: 20, tempUnit: "C"
          }),
          breakEven: StormlampCalc.calcBatteryAutonomy({
            capacityMode: "wh", totalWh: 1000,
            usableDodPct: 80, startSocPct: 100, inverterEffPct: 100,
            loadMode: "wh_day", dailyLoadWh: 300,
            solarPanelWatts: 100, peakSunHours: 4, solarDeratePct: 75,
            tempValue: 20, tempUnit: "C"
          }),
          depletedWithSolar: StormlampCalc.calcBatteryAutonomy({
            capacityMode: "wh", totalWh: 1000,
            usableDodPct: 80, startSocPct: 20, inverterEffPct: 100,
            loadMode: "wh_day", dailyLoadWh: 200,
            solarPanelWatts: 400, peakSunHours: 5, solarDeratePct: 75,
            tempValue: 20, tempUnit: "C"
          }),
          freezeF: StormlampCalc.calcBatteryAutonomy({
            capacityMode: "volts_ah", volts: 12.8, ah: 100,
            usableDodPct: 80, startSocPct: 100, inverterEffPct: 85,
            loadMode: "watts_hours", loadWatts: 50, loadHoursPerDay: 8,
            solarPanelWatts: 200, peakSunHours: 4, solarDeratePct: 75,
            tempValue: 32, tempUnit: "F"
          }),
          deficitUnconfirmedTemp: StormlampCalc.calcBatteryAutonomy({
            capacityMode: "wh", totalWh: 1000,
            usableDodPct: 80, startSocPct: 50, inverterEffPct: 100,
            loadMode: "wh_day", dailyLoadWh: 400,
            solarPanelWatts: 100, peakSunHours: 2, solarDeratePct: 75,
            tempValue: "", tempUnit: "C"
          }),
          blankSoc: StormlampCalc.calcBatteryAutonomy({
            capacityMode: "wh", totalWh: 1000,
            usableDodPct: 80, startSocPct: "", inverterEffPct: 85,
            loadMode: "wh_day", dailyLoadWh: 400
          }),
          badEff: StormlampCalc.calcBatteryAutonomy({
            capacityMode: "wh", totalWh: 1000,
            usableDodPct: 80, startSocPct: 100, inverterEffPct: 40,
            loadMode: "wh_day", dailyLoadWh: 400
          }),
          badSunHours: StormlampCalc.calcBatteryAutonomy({
            capacityMode: "wh", totalWh: 1000,
            usableDodPct: 80, startSocPct: 100, inverterEffPct: 85,
            loadMode: "wh_day", dailyLoadWh: 400,
            solarPanelWatts: 100, peakSunHours: 17, solarDeratePct: 75
          }),
          badTempF: StormlampCalc.calcBatteryAutonomy({
            capacityMode: "wh", totalWh: 1000,
            usableDodPct: 80, startSocPct: 100, inverterEffPct: 85,
            loadMode: "wh_day", dailyLoadWh: 400,
            tempValue: -60, tempUnit: "F"
          })
        })""",
    )

    surplus = out["surplus"]
    assert isinstance(surplus, dict)
    assert surplus["ok"] is True
    assert math.isclose(float(surplus["totalWh"]), 1280.0, rel_tol=1e-9)
    assert math.isclose(float(surplus["usableWh"]), 1024.0, rel_tol=1e-9)
    assert math.isclose(float(surplus["effectiveDrawWh"]), 400.0 / 0.85, rel_tol=1e-9)
    assert math.isclose(float(surplus["effectiveSolarWh"]), 600.0, rel_tol=1e-9)
    assert surplus["freezeLockout"] is False
    assert surplus["solarTemperatureUnconfirmed"] is False
    assert surplus["selfSustaining"] is True
    assert surplus["energyBalanceStatus"] == "surplus"
    assert surplus["runtimeWithSolarDays"] is None
    assert surplus["runtimeWithSolarHours"] is None
    surplus_warn = " ".join(str(w) for w in surplus["warnings"])  # type: ignore[union-attr]
    assert "idle/tare" in surplus_warn
    assert "DoD reserve floor" in surplus_warn
    assert "20 ft" in surplus_warn

    break_even = out["breakEven"]
    assert isinstance(break_even, dict)
    assert break_even["energyBalanceStatus"] == "break_even"
    assert break_even["selfSustaining"] is True
    assert break_even["runtimeWithSolarDays"] is None

    depleted = out["depletedWithSolar"]
    assert isinstance(depleted, dict)
    assert depleted["usableWh"] == 0
    assert depleted["selfSustaining"] is False
    assert depleted["energyBalanceStatus"] == "depleted_reserve"
    assert depleted["runtimeWithSolarDays"] == 0
    assert depleted["runtimeWithSolarHours"] == 0

    freeze = out["freezeF"]
    assert isinstance(freeze, dict)
    assert freeze["freezeLockout"] is True
    freeze_warn = " ".join(str(w) for w in freeze["warnings"])  # type: ignore[union-attr]
    assert "wall AC, generator, or solar" in freeze_warn
    assert "Rolling blackouts" in freeze_warn
    page_html = render_calculators_page()
    assert 'data-pwr-preset="router"' in page_html
    assert 'data-pwr-preset="blanket"' in page_html
    assert math.isclose(float(freeze["effectiveSolarWh"]), 0.0, abs_tol=1e-9)
    assert freeze["selfSustaining"] is False
    assert freeze["energyBalanceStatus"] == "deficit"
    assert math.isclose(
        float(freeze["runtimeWithSolarDays"]),
        float(freeze["runtimeNoSolarDays"]),
        rel_tol=1e-9,
    )

    deficit = out["deficitUnconfirmedTemp"]
    assert isinstance(deficit, dict)
    assert deficit["solarTemperatureUnconfirmed"] is True
    assert deficit["energyBalanceStatus"] == "deficit"
    assert math.isclose(float(deficit["availableSocPct"]), 30.0, rel_tol=1e-9)
    assert math.isclose(float(deficit["usableWh"]), 300.0, rel_tol=1e-9)
    assert math.isclose(float(deficit["netDailyBalanceWh"]), -250.0, rel_tol=1e-9)
    assert math.isclose(float(deficit["runtimeNoSolarDays"]), 0.75, rel_tol=1e-9)
    assert math.isclose(float(deficit["runtimeWithSolarDays"]), 1.2, rel_tol=1e-9)

    assert out["blankSoc"]["ok"] is False  # type: ignore[index]
    assert out["badEff"]["ok"] is False  # type: ignore[index]
    assert out["badSunHours"]["ok"] is False  # type: ignore[index]
    assert out["badTempF"]["ok"] is False  # type: ignore[index]


def test_js_unit_converter_vectors() -> None:
    engine = _extract_engine_js(render_calculators_page())
    out = _run_node_calc(
        engine,
        """({
          lbToKg: StormlampCalc.lbToKg(22.0462262185),
          kgToLb: StormlampCalc.kgToLb(10),
          f32ToC: StormlampCalc.fToC(32),
          f212ToC: StormlampCalc.fToC(212),
          c38ToF: StormlampCalc.cToF(38),
          negWeight: StormlampCalc.convertUnitWeight(-5, "kg"),
          hugeWeight: StormlampCalc.convertUnitWeight(1000001, "lb"),
          zeroWeight: StormlampCalc.convertUnitWeight(0, "kg"),
          belowAbsZeroC: StormlampCalc.convertUnitTemp(-274, "C"),
          belowAbsZeroF: StormlampCalc.convertUnitTemp(-460, "F"),
          overMaxTempF: StormlampCalc.convertUnitTemp(1833, "F"),
          feverF: StormlampCalc.convertUnitTemp(100.4, "F"),
          feverC: StormlampCalc.convertUnitTemp(38.0, "C"),
          hypoF: StormlampCalc.convertUnitTemp(93.2, "F"),
          hypoC: StormlampCalc.convertUnitTemp(34.0, "C")
        })""",
    )

    assert math.isclose(float(out["lbToKg"]), 10.0, rel_tol=1e-6)
    assert math.isclose(float(out["kgToLb"]), 22.0462262, rel_tol=1e-6)
    assert math.isclose(float(out["f32ToC"]), 0.0, abs_tol=1e-9)
    assert math.isclose(float(out["f212ToC"]), 100.0, rel_tol=1e-9)
    assert math.isclose(float(out["c38ToF"]), 100.4, rel_tol=1e-9)

    assert out["negWeight"]["ok"] is False  # type: ignore[index]
    assert out["hugeWeight"]["ok"] is False  # type: ignore[index]
    assert out["zeroWeight"]["ok"] is True  # type: ignore[index]
    assert out["belowAbsZeroC"]["ok"] is False  # type: ignore[index]
    assert out["belowAbsZeroF"]["ok"] is False  # type: ignore[index]
    assert out["overMaxTempF"]["ok"] is False  # type: ignore[index]
    assert out["feverF"]["clinicalNote"] == out["feverC"]["clinicalNote"]  # type: ignore[index]
    assert "Fever" in str(out["feverF"]["clinicalNote"])  # type: ignore[index]
    assert out["hypoF"]["clinicalNote"] == out["hypoC"]["clinicalNote"]  # type: ignore[index]
    assert "Hypothermia" in str(out["hypoF"]["clinicalNote"])  # type: ignore[index]


def test_all_inline_scripts_valid_js_syntax() -> None:
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node not available in PATH")

    page = render_calculators_page({"epa-emergency-water"})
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


def test_python_and_js_calculator_parity() -> None:
    from stormlamp.calculators import (
        calc_battery_autonomy,
        calc_canning_altitude,
        calc_ors_recipe,
        calc_water_chlorination,
        calc_weight_dosing,
        convert_units,
        run_calculator,
    )

    page = render_calculators_page({"epa-emergency-water", "usda-home-canning-539"})
    engine = _extract_engine_js(page)
    js_out = _run_node_calc(
        engine,
        """({
          water: [
            StormlampCalc.calcWaterChlorination({
              volume: 1, unit: "gal", bleachPct: 6.0, cloudy: false, coldWater: false
            }),
            StormlampCalc.calcWaterChlorination({
              volume: 1, unit: "gal", bleachPct: 6.0, cloudy: false, coldWater: true
            }),
            StormlampCalc.calcWaterChlorination({
              volume: 1, unit: "gal", bleachPct: 8.25, cloudy: false, coldWater: false
            }),
            StormlampCalc.calcWaterChlorination({
              volume: 1, unit: "L", bleachPct: 8.25, cloudy: true, coldWater: false
            }),
            StormlampCalc.calcWaterChlorination({
              volume: 4, unit: "gal", bleachPct: 6.0, cloudy: false, coldWater: false
            }),
            StormlampCalc.calcWaterChlorination({
              volume: 8, unit: "gal", bleachPct: 6.0, cloudy: false, coldWater: false
            })
          ],
          waterTooSmall: StormlampCalc.calcWaterChlorination({
            volume: 0.1, unit: "L", bleachPct: 6.0, cloudy: false, coldWater: false
          }),
          ors: [
            StormlampCalc.calcOrs({volume: 1, unit: "L"}),
            StormlampCalc.calcOrs({volume: 250, unit: "mL"}),
            StormlampCalc.calcOrs({volume: 1, unit: "gal"})
          ],
          orsTooSmall: StormlampCalc.calcOrs({volume: 100, unit: "mL"}),
          dosing: [
            StormlampCalc.calcWeightBasedDose({
              weight: 12, weightUnit: "kg", mgPerKg: 40,
              suspMg: 250, suspMl: 5, dosesPerDay: 2
            }),
            StormlampCalc.calcWeightBasedDose({
              weight: 44, weightUnit: "lb", mgPerKg: 30, maxSingleMg: 500,
              suspMg: 250, suspMl: 5, dosesPerDay: 4, maxDailyMg: 1500
            }),
            StormlampCalc.calcWeightBasedDose({
              weight: 70, weightUnit: "kg", mgPerKg: 50, maxDailyMg: 1500
            })
          ],
          canning: [
            StormlampCalc.calcCanningAltitude({
              elevation: 3500, elevationUnit: "ft", method: "dial"
            }),
            StormlampCalc.calcCanningAltitude({
              elevation: 304.8, elevationUnit: "m", method: "weighted"
            }),
            StormlampCalc.calcCanningAltitude({
              elevation: 1524.0, elevationUnit: "m", method: "dial"
            }),
            StormlampCalc.calcCanningAltitude({
              elevation: 1524.5, elevationUnit: "m", method: "dial"
            }),
            StormlampCalc.calcCanningAltitude({
              elevation: 3048.0, elevationUnit: "m", method: "water_bath", baseMinutes: 20
            })
          ],
          power: [
            StormlampCalc.calcBatteryAutonomy({
              capacityMode: "wh", totalWh: 2048, usableDodPct: 80, startSocPct: 100,
              inverterEffPct: 85, loadMode: "wh_day", dailyLoadWh: 500,
              solarPanelWatts: 200, peakSunHours: 4, solarDeratePct: 75,
              tempValue: 15, tempUnit: "C"
            }),
            StormlampCalc.calcBatteryAutonomy({
              capacityMode: "wh", totalWh: 1280, usableDodPct: 80, startSocPct: 90,
              inverterEffPct: 85, loadMode: "wh_day", dailyLoadWh: 400,
              solarPanelWatts: 300, peakSunHours: 5, solarDeratePct: 75,
              tempValue: -2, tempUnit: "C"
            }),
            StormlampCalc.calcBatteryAutonomy({
              capacityMode: "wh", totalWh: 1000, usableDodPct: 80, startSocPct: 20,
              inverterEffPct: 100, loadMode: "wh_day", dailyLoadWh: 200,
              solarPanelWatts: 400, peakSunHours: 5, solarDeratePct: 75,
              tempValue: 20, tempUnit: "C"
            })
          ],
          units: {
            lbToKg: StormlampCalc.lbToKg(22),
            fToC: StormlampCalc.fToC(100.4)
          }
        })""",
    )

    water_cases: list[dict[str, Any]] = [
        dict(volume=1, volume_unit="gal", bleach_percent=6.0, cloudy=False, cold_water=False),
        dict(volume=1, volume_unit="gal", bleach_percent=6.0, cloudy=False, cold_water=True),
        dict(volume=1, volume_unit="gal", bleach_percent=8.25, cloudy=False, cold_water=False),
        dict(volume=1, volume_unit="L", bleach_percent=8.25, cloudy=True, cold_water=False),
        dict(volume=4, volume_unit="gal", bleach_percent=6.0, cloudy=False, cold_water=False),
        dict(volume=8, volume_unit="gal", bleach_percent=6.0, cloudy=False, cold_water=False),
    ]
    for py_kwargs, js_res in zip(water_cases, js_out["water"], strict=True):
        py_res = calc_water_chlorination(**py_kwargs)["results"]
        assert js_res["drops"] == py_res["drops_recommended"]
        assert math.isclose(js_res["ml"], py_res["ml_recommended"], rel_tol=1e-4)
        assert js_res["waitMinutes"] == py_res["wait_minutes"]
        assert math.isclose(
            js_res["estPpm"], py_res["nominal_applied_chlorine_mg_per_l"], rel_tol=1e-2
        )
    assert js_out["waterTooSmall"]["ok"] is False
    with pytest.raises(ValueError):
        calc_water_chlorination(volume=0.1, volume_unit="L", bleach_percent=6.0)

    ors_cases: list[dict[str, Any]] = [
        dict(volume=1, volume_unit="L"),
        dict(volume=250, volume_unit="mL"),
        dict(volume=1, volume_unit="gal"),
    ]
    for py_kwargs, js_res in zip(ors_cases, js_out["ors"], strict=True):
        py_res = calc_ors_recipe(**py_kwargs)["results"]
        assert math.isclose(js_res["sugarTsp"], py_res["sugar_tsp"], abs_tol=0.01)
        assert math.isclose(js_res["sugarGrams"], py_res["sugar_grams"], abs_tol=0.02)
        assert math.isclose(js_res["saltTsp"], py_res["salt_tsp"], abs_tol=0.01)
        assert math.isclose(js_res["saltGrams"], py_res["salt_grams"], abs_tol=0.02)
    assert js_out["orsTooSmall"]["ok"] is False
    with pytest.raises(ValueError):
        calc_ors_recipe(volume=100, volume_unit="mL")

    dosing_cases: list[dict[str, Any]] = [
        dict(
            weight=12,
            weight_unit="kg",
            dose_mg_per_kg=40,
            suspension_mg=250,
            suspension_ml=5,
            doses_per_day=2,
        ),
        dict(
            weight=44,
            weight_unit="lb",
            dose_mg_per_kg=30,
            max_single_dose_mg=500,
            suspension_mg=250,
            suspension_ml=5,
            doses_per_day=4,
            max_daily_dose_mg=1500,
        ),
        dict(
            weight=70,
            weight_unit="kg",
            dose_mg_per_kg=50,
            max_daily_dose_mg=1500,
        ),
    ]
    for py_kwargs, js_res in zip(dosing_cases, js_out["dosing"], strict=True):
        py_res = calc_weight_dosing(**py_kwargs)["results"]
        assert math.isclose(js_res["weightKg"], py_res["weight_kg"], rel_tol=1e-3)
        assert math.isclose(js_res["singleMg"], py_res["single_dose_mg"], rel_tol=1e-3)
        if py_res["single_dose_ml"] is not None:
            assert math.isclose(js_res["singleMl"], py_res["single_dose_ml"], rel_tol=1e-3)
        assert js_res["singleDoseCapApplied"] is py_res["single_dose_cap_applied"]
        assert js_res["exceedsMaxDaily"] is py_res["daily_cap_exceeded"]
        assert js_res["scheduleValid"] is py_res["schedule_valid"]

    canning_cases: list[dict[str, Any]] = [
        dict(altitude=3500, altitude_unit="ft", canning_method="pressure_dial"),
        dict(altitude=304.8, altitude_unit="m", canning_method="pressure_weighted"),
        dict(altitude=1524.0, altitude_unit="m", canning_method="pressure_dial"),
        dict(altitude=1524.5, altitude_unit="m", canning_method="pressure_dial"),
        dict(
            altitude=3048.0,
            altitude_unit="m",
            canning_method="water_bath",
            base_water_bath_minutes=20,
        ),
    ]
    for py_kwargs, js_res in zip(canning_cases, js_out["canning"], strict=True):
        py_res = calc_canning_altitude(**py_kwargs)["results"]
        assert js_res["psi"] == py_res["pressure_psi"]
        assert js_res["totalWaterBathMinutes"] == py_res["adjusted_water_bath_minutes"]
        assert js_res["drinkingWaterBoilMinutes"] == py_res["epa_drinking_water_boil_minutes"]
        assert js_res["suspectFoodBoilMinutes"] == py_res["usda_suspect_low_acid_boil_minutes"]

    power_cases: list[dict[str, Any]] = [
        dict(
            battery_wh=2048,
            usable_dod_pct=80,
            starting_soc_pct=100,
            inverter_efficiency_pct=85,
            daily_load_wh=500,
            solar_panel_watts=200,
            peak_sun_hours=4,
            solar_derate_pct=75,
            ambient_temp_c=15,
        ),
        dict(
            battery_wh=1280,
            usable_dod_pct=80,
            starting_soc_pct=90,
            inverter_efficiency_pct=85,
            daily_load_wh=400,
            solar_panel_watts=300,
            peak_sun_hours=5,
            solar_derate_pct=75,
            ambient_temp_c=-2,
        ),
        dict(
            battery_wh=1000,
            usable_dod_pct=80,
            starting_soc_pct=20,
            inverter_efficiency_pct=100,
            daily_load_wh=200,
            solar_panel_watts=400,
            peak_sun_hours=5,
            solar_derate_pct=75,
            ambient_temp_c=20,
        ),
    ]
    for py_kwargs, js_res in zip(power_cases, js_out["power"], strict=True):
        py_res = calc_battery_autonomy(**py_kwargs)["results"]
        assert math.isclose(js_res["usableWh"], py_res["usable_battery_wh"], abs_tol=0.05)
        assert math.isclose(
            js_res["effectiveDrawWh"], py_res["effective_daily_draw_wh"], abs_tol=0.05
        )
        assert js_res["freezeLockout"] is py_res["lifepo4_charging_blocked"]
        assert math.isclose(
            js_res["effectiveSolarWh"], py_res["effective_solar_wh_with_temp"], abs_tol=0.05
        )
        assert js_res["selfSustaining"] is py_res["self_sustaining"]
        assert js_res["energyBalanceStatus"] == py_res["energy_balance_status"]
        assert math.isclose(
            js_res["runtimeNoSolarDays"], py_res["runtime_no_solar_days"], abs_tol=0.01
        )
        if py_res["runtime_with_solar_days"] is None:
            assert js_res["runtimeWithSolarDays"] is None
        else:
            assert math.isclose(
                js_res["runtimeWithSolarDays"], py_res["runtime_with_solar_days"], abs_tol=0.01
            )

    assert math.isclose(
        js_out["units"]["lbToKg"],
        convert_units(22, "lb", "kg")["results"]["converted_value"],
        rel_tol=1e-4,
    )
    assert math.isclose(
        js_out["units"]["fToC"],
        convert_units(100.4, "F", "C")["results"]["converted_value"],
        rel_tol=1e-4,
    )

    # Every calc_url fragment returned by run_calculator must exist as an HTML id on /emergency/calc
    sample_calls: list[tuple[str, dict[str, Any]]] = [
        ("water_chlorination", {"volume": 1, "volume_unit": "gal"}),
        ("ors_recipe", {"volume": 1, "volume_unit": "L"}),
        ("weight_dosing", {"weight": 10, "weight_unit": "kg", "dose_mg_per_kg": 15}),
        ("unit_conversion", {"value": 10, "from_unit": "kg", "to_unit": "lb"}),
        (
            "canning_altitude",
            {"altitude": 2500, "altitude_unit": "ft", "canning_method": "pressure_dial"},
        ),
        ("battery_autonomy", {"battery_wh": 1000, "daily_load_wh": 250}),
    ]
    for calc_name, calc_params in sample_calls:
        out = run_calculator(calc_name, calc_params)
        calc_url = str(out["calc_url"])
        assert calc_url.startswith("/emergency/calc#")
        frag = calc_url.split("#", 1)[1]
        assert f'id="{frag}"' in page, f"{calc_name} calc_url #{frag} missing in /emergency/calc"




def test_water_result_leads_with_the_usable_measure() -> None:
    page = render_calculators_page()

    # Past 20 drops the kitchen-spoon measure leads; the drop count becomes a cross-check.
    assert "var LEAD_WITH_DROPS_MAX = 20;" in page
    assert "var spoonLeads = res.drops > LEAD_WITH_DROPS_MAX && !!res.tspFraction;" in page
    assert '"Add This Much Bleach"' in page
    assert '"Same Dose in Drops"' in page
    assert '"Same Dose in Teaspoons"' in page
    # The old subline read "Clear: 31 x 2 (18.93 L)".
    assert '"Clear: "' not in page
    assert '" for clear water, doubled because the water is "' in page


def test_water_wait_time_follows_the_dose_and_ppm_is_a_footnote() -> None:
    page = render_calculators_page()

    ui_js = page.split("function updateWater()")[1].split("function updateOrs()")[0]
    lead = ui_js.index("leadTile,")
    wait = ui_js.index('statTile("Then Wait Before Drinking"')
    alt = ui_js.index('statTile("Same Dose in mL"')
    assert lead < wait < alt
    # ppm is still reported, with its caveat, but not as a tile.
    assert '"Nominal Applied Cl2 Dose"' not in page
    assert '"class": "stat-note"' in ui_js
    assert "nominal applied chlorine dose" in ui_js
    assert "Not a measured residual." in ui_js


def test_dosing_says_where_the_mg_per_kg_number_comes_from() -> None:
    page = render_calculators_page()

    assert "This tool does not know any medicine's dose." in page
    assert "milligrams per kilogram of body weight" in page
    assert 'placeholder="from package insert or manual"' in page
    # The empty state used to say only "from your manual page", which the public site lacks.
    assert "verified mg/kg dose from your manual page" not in page
    assert "ask a pharmacist, clinician or poison control" in page


def test_dose_weight_defaults_to_pounds_and_echoes_the_typed_unit() -> None:
    page = render_calculators_page()

    unit_select = page.split('<select id="dose-weight-unit"')[1].split("</select>")[0]
    assert '<option value="lb" selected>lb</option>' in unit_select
    assert '<option value="kg">kg</option>' in unit_select
    assert "selected" not in unit_select.split('value="kg"')[1]
    assert 'var typedInLb = byId("dose-weight-unit").value === "lb";' in page
    assert 'statTile("Patient Weight", typedInLb ? weightLbText : weightKgText,' in page


def test_dosing_form_order_and_single_strength_row() -> None:
    page = render_calculators_page()
    dosing = page.split('<section class="calc-card" id="dosing">')[1].split("</section>")[0]

    # Weight, mg/kg and the bottle strength reach a result; the caps come after, grouped.
    order = [
        dosing.index('id="dose-weight"'),
        dosing.index('id="dose-mgkg"'),
        dosing.index('id="dose-susp-mg"'),
        dosing.index('id="dose-susp-ml"'),
        dosing.index("Safety limits from the label or manual"),
        dosing.index('id="dose-max-single"'),
        dosing.index('id="dose-per-day"'),
        dosing.index('id="dose-max-daily"'),
        dosing.index('id="dose-result"'),
    ]
    assert order == sorted(order)

    # Strength is one labelled row ("160 mg per 5 mL"), not two separate fields.
    row = dosing.split('<div class="input-row strength-row">')[1].split("</div>")[0]
    assert 'id="dose-susp-mg"' in row and 'id="dose-susp-ml"' in row
    assert '<span class="unit-word">mg per</span>' in row
    assert "Per Volume: mL" not in dosing
    assert dosing.count("<label ") == 6


def test_example_loads_add_up_and_leave_inverter_efficiency_alone() -> None:
    page = render_calculators_page()
    power = page.split('<section class="calc-card" id="power">')[1].split("</section>")[0]

    chips = re.findall(
        r'data-pwr-preset="(\w+)"\s+data-name="([^"]+)"\s+'
        r'data-watts="([\d.]+)"\s+data-hours="([\d.]+)"\s+data-port="(dc|ac)"\s+'
        r'aria-pressed="false"',
        power,
    )
    assert chips == [
        ("router", "Router / Fiber", "10", "24", "dc"),
        ("cpap", "CPAP (DC adapter)", "35", "8", "dc"),
        ("hepa", "HEPA Purifier", "15", "24", "ac"),
        ("blanket", "Electric Blanket", "50", "8", "ac"),
        ("fridge", "Refrigerator (avg)", "50", "24", "ac"),
        ("ai_burst", "Local AI Server (4x 15m)", "180", "1", "ac"),
        ("inv_idle", "AC Inverter Idle", "15", "1", "ac"),
        ("instant_pot", "Instant Pot Meal", "1000", "0.2", "ac"),
        ("kettle", "Electric Kettle (0.5 L)", "1500", "0.08", "ac"),
    ]
    assert 'id="pwr-add-device"' in power
    assert 'id="pwr-device-list"' in power
    assert "tap to add row; tap again to remove" in power
    assert 'id="pwr-load-sum"' in power
    # A preset no longer carries, or overwrites, global inverter efficiency.
    assert "data-eff" not in page
    handler = page.split("function createDeviceRow(")[1].split("bindUnitConverters();")[0]
    assert "pwr-eff" not in handler


def test_js_multi_device_burst_and_dc_vs_ac_vectors() -> None:
    engine = _extract_engine_js(render_calculators_page())
    out = _run_node_calc(
        engine,
        """({
          mixedBurst: StormlampCalc.calcBatteryAutonomy({
            capacityMode: "wh",
            totalWh: 2048,
            usableDodPct: 80,
            startSocPct: 100,
            inverterEffPct: 85,
            loadMode: "devices",
            devices: [
              { name: "Router", watts: 10, hours: 24, port: "dc" },
              { name: "Local AI (4x 15m)", watts: 180, hours: 1, port: "ac" },
              { name: "Inverter idle", watts: 15, hours: 1, port: "ac" },
              { name: "Instant Pot", watts: 1000, hours: 0.2, port: "ac" }
            ],
            solarPanelWatts: 200,
            peakSunHours: 1.5,
            solarDeratePct: 65,
            tempValue: 65,
            tempUnit: "F"
          }),
          dcOnly: StormlampCalc.calcBatteryAutonomy({
            capacityMode: "wh",
            totalWh: 1280,
            usableDodPct: 80,
            startSocPct: 100,
            inverterEffPct: 85,
            loadMode: "devices",
            devices: [{ name: "Router", watts: 10, hours: 24, port: "dc" }]
          }),
          emptyDevices: StormlampCalc.calcBatteryAutonomy({
            capacityMode: "wh",
            totalWh: 1280,
            usableDodPct: 80,
            startSocPct: 100,
            inverterEffPct: 85,
            loadMode: "devices",
            devices: []
          }),
          badDeviceHours: StormlampCalc.calcBatteryAutonomy({
            capacityMode: "wh",
            totalWh: 1280,
            usableDodPct: 80,
            startSocPct: 100,
            inverterEffPct: 85,
            loadMode: "devices",
            devices: [{ name: "Bad", watts: 50, hours: 30, port: "ac" }]
          })
        })""",
    )

    mixed = out["mixedBurst"]
    assert isinstance(mixed, dict) and mixed["ok"] is True
    assert math.isclose(float(mixed["dcLoadWh"]), 240.0, rel_tol=1e-9)
    assert math.isclose(float(mixed["acLoadWh"]), 395.0, rel_tol=1e-9)
    assert math.isclose(float(mixed["rawLoadWh"]), 635.0, rel_tol=1e-9)
    # 240 Wh DC (100%) + 395 / 0.85 AC = 704.70588 Wh/day battery draw
    assert math.isclose(float(mixed["effectiveDrawWh"]), 240.0 + 395.0 / 0.85, rel_tol=1e-9)
    # 200 W * 1.5h * 0.65 (coastal fog) = 195 Wh/day solar at 65°F (no freeze lockout)
    assert mixed["freezeLockout"] is False
    assert mixed["solarTemperatureUnconfirmed"] is False
    assert math.isclose(float(mixed["effectiveSolarWh"]), 195.0, rel_tol=1e-9)

    dc_only = out["dcOnly"]
    assert isinstance(dc_only, dict) and dc_only["ok"] is True
    assert math.isclose(float(dc_only["effectiveDrawWh"]), 240.0, rel_tol=1e-9)
    dc_warn = " ".join(str(w) for w in dc_only["warnings"])  # type: ignore[union-attr]
    assert "idle/tare" not in dc_warn

    assert out["emptyDevices"]["ok"] is False  # type: ignore[index]
    assert out["badDeviceHours"]["ok"] is False  # type: ignore[index]


def test_battery_answer_sits_near_the_inputs_and_solar_tiles_need_solar() -> None:
    page = render_calculators_page()
    power = page.split('<section class="calc-card" id="power">')[1].split("</section>")[0]

    # Capacity, multi-device table, and preset chips come first; settings with safe defaults fold.
    order = [
        power.index('id="pwr-total-wh"'),
        power.index('id="pwr-add-device"'),
        power.index('id="pwr-device-list"'),
        power.index('data-pwr-preset="router"'),
        power.index('<details class="adv-fields" id="pwr-adv-battery">'),
        power.index('id="pwr-dod"'),
        power.index('id="pwr-soc"'),
        power.index('id="pwr-eff"'),
        power.index('<details class="adv-fields" id="pwr-adv-solar">'),
        power.index('data-solar-preset="fog"'),
        power.index('id="pwr-solar-w"'),
        power.index('id="pwr-temp"'),
        power.index('id="pwr-result"'),
    ]
    assert order == sorted(order)
    assert power.count("<details") == power.count("</details>") == 2
    assert " open" not in power.split('id="pwr-adv-battery"')[0].rsplit("<details", 1)[1]
    assert 'id="pwr-temp" type="number" step="any" value="65"' in power
    solar_chips = re.findall(
        r'data-solar-preset="(\w+)"\s+data-sun="([\d.]+)"\s+data-derate="(\d+)"',
        power,
    )
    assert solar_chips == [
        ("clear", "5", "75"),
        ("fog", "1.5", "65"),
        ("balcony", "1.5", "50"),
    ]

    ui_js = page.split("function updatePower()")[1].split("function setUnitMsg(")[0]
    # With no panels entered only Runtime and Usable Reserve are shown.
    assert 'statTile(hasSolar ? "Runtime Without Solar" : "Runtime",' in ui_js
    solar_tiles = ui_js.split("if (hasSolar) {")[1]
    assert '"Avg-Day Net Balance"' in solar_tiles
    assert '"Avg-Day Autonomy With Solar"' in solar_tiles
    assert ui_js.index('"Runtime Without Solar"') < ui_js.index('statTile("Usable Reserve"')
    # A rejected value inside a folded group unfolds it.
    assert 'byId("pwr-adv-battery").open = true;' in ui_js


def test_calc_plain_english_jump_bar_fahrenheit_battery_and_no_optional_labels() -> None:
    page = render_calculators_page()

    jump = page.split('<nav class="jump-bar"')[1].split("</nav>")[0]
    labels = re.findall(r'<a class="jump-link" href="#\w+">(.*?)</a>', jump)
    assert labels == [
        "1. Bleach for Water",
        "2. Dehydration Drink",
        "3. Child Dose",
        "4. Canning",
        "5. Battery Runtime",
        "6. Units",
    ]

    temp_select = page.split('<select id="pwr-temp-unit"')[1].split("</select>")[0]
    assert '<option value="F" selected>&deg;F</option>' in temp_select
    assert '<option value="C">&deg;C</option>' in temp_select
    assert "selected" not in temp_select.split('value="C"')[1]

    solar_fold = page.split('<details class="adv-fields" id="pwr-adv-solar">')[1].split("</details>")[0]
    assert "Real-world solar efficiency % (75% is typical)" in solar_fold
    assert "Solar Derate %" not in page
    assert "DO NOT CHARGE LiFePO4 AT OR BELOW 32\u00b0F (0\u00b0C)" in page
    assert "(optional)" not in page.lower()
    assert "Optional safety limits" not in page
