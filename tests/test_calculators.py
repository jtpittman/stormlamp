"""Unit tests for deterministic offline emergency calculators."""

from __future__ import annotations

import json
import math
from typing import Any

import pytest

from stormlamp.calculators import (
    CALCULATOR_NAMES,
    CALCULATOR_TOOL_SCHEMA,
    _format_kitchen_tsp_ceil,
    _format_ors_salt_spoon_floor,
    calc_battery_autonomy,
    calc_canning_altitude,
    calc_ors_recipe,
    calc_water_chlorination,
    calc_weight_dosing,
    convert_units,
    run_calculator,
)


def _assert_valid_envelope(payload: dict[str, Any], expected_name: str, expected_url: str) -> None:
    """Assert the standard strictly-finite JSON-serializable Stormlamp calculator envelope."""
    encoded = json.dumps(payload, allow_nan=False)
    assert isinstance(encoded, str)
    assert payload["calculator"] == expected_name
    assert isinstance(payload["inputs"], dict)
    assert isinstance(payload["results"], dict)
    assert isinstance(payload["summary"], str) and payload["summary"].strip()
    assert isinstance(payload["steps"], list) and len(payload["steps"]) >= 1
    assert all(isinstance(s, str) and s.strip() for s in payload["steps"])
    assert isinstance(payload["warnings"], list)
    assert all(isinstance(w, str) and w.strip() for w in payload["warnings"])
    assert isinstance(payload["source_refs"], list) and len(payload["source_refs"]) >= 1
    for ref in payload["source_refs"]:
        assert set(ref.keys()) == {"doc_id", "page", "label", "search_query"}
        assert isinstance(ref["doc_id"], str) and ref["doc_id"]
        assert ref["page"] is None or (isinstance(ref["page"], int) and ref["page"] >= 1)
        assert isinstance(ref["label"], str) and ref["label"]
        assert isinstance(ref["search_query"], str) and ref["search_query"]
    assert payload["calc_url"] == expected_url


# ---------------------------------------------------------------------------
# 1. Water Chlorination (EPA Table Verification & Life-Safety Regressions)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("volume", "unit", "bleach_pct", "expected_drops"),
    [
        # Official EPA Emergency Disinfection of Drinking Water table (p. 2)
        (1, "L", 6.0, 2),
        (1, "qt", 6.0, 2),
        (1, "gal", 6.0, 8),
        (2, "gal", 6.0, 16),
        (1, "L", 8.25, 2),
        (1, "qt", 8.25, 2),
        (1, "gal", 8.25, 6),
        (2, "gal", 8.25, 12),
        # Additional standard household bleach concentrations
        (1, "gal", 7.5, 7),
        (1, "gal", 5.25, 9),
    ],
)
def test_water_chlorination_epa_exact_drops(
    volume: float,
    unit: str,
    bleach_pct: float,
    expected_drops: int,
) -> None:
    out = calc_water_chlorination(volume=volume, volume_unit=unit, bleach_percent=bleach_pct)
    _assert_valid_envelope(out, "water_chlorination", "/emergency/calc#water")
    assert out["results"]["drops_recommended"] == expected_drops
    assert out["results"]["wait_minutes"] == 30
    assert out["results"]["dose_multiplier"] == 1


@pytest.mark.parametrize(
    ("volume", "bleach_pct", "expected_spoon"),
    [
        # Official EPA larger-container spoon equivalents
        (4, 6.0, "1/3 tsp"),
        (4, 8.25, "1/4 tsp"),
        (8, 6.0, "2/3 tsp"),
        (8, 8.25, "1/2 tsp"),
    ],
)
def test_water_chlorination_epa_kitchen_spoons(
    volume: float,
    bleach_pct: float,
    expected_spoon: str,
) -> None:
    out = calc_water_chlorination(volume=volume, volume_unit="gal", bleach_percent=bleach_pct)
    _assert_valid_envelope(out, "water_chlorination", "/emergency/calc#water")
    assert out["results"]["kitchen_measure"] == expected_spoon


def test_water_chlorination_tbsp_ceil_never_rounds_down() -> None:
    assert _format_kitchen_tsp_ceil(3.0) == "3 tsp (1 Tbsp)"
    assert _format_kitchen_tsp_ceil(3.125) == "3 1/8 tsp (1 Tbsp + 1/8 tsp)"
    assert "(1 Tbsp)" not in (_format_kitchen_tsp_ceil(3.125) or "")
    assert _format_kitchen_tsp_ceil(6.0) == "6 tsp (2 Tbsp)"


def test_water_chlorination_cold_and_cloudy_post_ceil_doubling() -> None:
    # Cold-only water doubles drops (EPA 816-F-15-003 p. 1) AND extends wait to 60 min
    cold_only = calc_water_chlorination(1.0, "gal", bleach_percent=6.0, cold_water=True)
    _assert_valid_envelope(cold_only, "water_chlorination", "/emergency/calc#water")
    assert cold_only["results"]["clear_drops"] == 8
    assert cold_only["results"]["dose_multiplier"] == 2
    assert cold_only["results"]["drops_recommended"] == 16
    assert cold_only["results"]["wait_minutes"] == 60
    assert "conservative" in " ".join(cold_only["warnings"]).lower()

    # Cloudy post-ceil doubling (round UP clear drops FIRST, THEN multiply by 2)
    cloudy_1l_825 = calc_water_chlorination(1.0, "L", bleach_percent=8.25, cloudy=True)
    assert cloudy_1l_825["results"]["clear_drops"] == 2
    assert cloudy_1l_825["results"]["drops_recommended"] == 4

    cloudy_2gal_825 = calc_water_chlorination(2.0, "gal", bleach_percent=8.25, cloudy=True)
    assert cloudy_2gal_825["results"]["clear_drops"] == 12
    assert cloudy_2gal_825["results"]["drops_recommended"] == 24

    cloudy_2gal_6 = calc_water_chlorination(2.0, "gal", bleach_percent=6.0, cloudy=True)
    assert cloudy_2gal_6["results"]["clear_drops"] == 16
    assert cloudy_2gal_6["results"]["drops_recommended"] == 32

    # Both cloudy AND cold -> single doubling (2x), NOT 4x
    cloudy_cold = calc_water_chlorination(
        1.0, "gal", bleach_percent=6.0, cloudy=True, cold_water=True
    )
    assert cloudy_cold["results"]["dose_multiplier"] == 2
    assert cloudy_cold["results"]["drops_recommended"] == 16
    assert cloudy_cold["results"]["ml_recommended"] == pytest.approx(0.80)
    assert cloudy_cold["results"]["wait_minutes"] == 60


def test_water_chlorination_chemistry_warnings_and_refs() -> None:
    clear_1l = calc_water_chlorination(1.0, "L", bleach_percent=6.0)
    _assert_valid_envelope(clear_1l, "water_chlorination", "/emergency/calc#water")
    assert clear_1l["results"]["ml_recommended"] == pytest.approx(0.10)
    assert clear_1l["results"]["nominal_applied_chlorine_mg_per_l"] == pytest.approx(6.0, abs=0.01)
    assert "estimated_free_chlorine_mg_per_l" not in clear_1l["results"]
    assert clear_1l["results"]["kitchen_measure"] is None

    joined_warnings = " ".join(clear_1l["warnings"]).lower()
    assert "cryptosporidium" in joined_warnings
    assert "chemical" in joined_warnings
    assert "ammonia" in joined_warnings
    assert "vinegar" in joined_warnings
    assert "unscented" in joined_warnings
    assert "do not drink" in joined_warnings
    assert "5,000 ft" in joined_warnings

    refs = {ref["doc_id"]: ref["page"] for ref in clear_1l["source_refs"]}
    assert refs["epa-emergency-water"] == 2
    assert refs["fema-food-water-emergency"] is None


@pytest.mark.parametrize(
    "kwargs",
    [
        {"volume": 0},
        {"volume": -2},
        {"volume": 100, "volume_unit": "mL"},  # < 0.25 L rejected
        {"volume": 0.24, "volume_unit": "L"},  # < 0.25 L rejected
        {"volume": 1001, "volume_unit": "L"},  # > 1000 L rejected
        {"volume": 300, "volume_unit": "gal"},  # > 1000 L rejected
        {"volume": math.nan},
        {"volume": math.inf},
        {"volume": -math.inf},
        {"volume": True},
        {"volume": 1, "volume_unit": "oz"},
        {"volume": 1, "bleach_percent": 0.5},
        {"volume": 1, "bleach_percent": 12.6},
        {"volume": 1, "bleach_percent": math.nan},
        {"volume": 1, "bleach_percent": False},
        {"volume": 1, "cloudy": "yes"},
        {"volume": 1, "cold_water": 1},
    ],
)
def test_water_chlorination_rejects_invalid_inputs(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        calc_water_chlorination(**kwargs)


# ---------------------------------------------------------------------------
# 2. WHO / UNICEF Homemade ORS (Annex 12 Exact Grams & Salt Floor Protection)
# ---------------------------------------------------------------------------


def test_ors_recipe_standard_and_scaling() -> None:
    one_l = calc_ors_recipe(1.0, "L")
    _assert_valid_envelope(one_l, "ors_recipe", "/emergency/calc#ors")
    res = one_l["results"]
    assert res["water_liters"] == pytest.approx(1.0)
    assert res["water_ml"] == pytest.approx(1000.0)
    assert res["sugar_tsp"] == pytest.approx(6.0)
    assert res["sugar_grams"] == pytest.approx(30.0)
    assert res["salt_tsp"] == pytest.approx(0.5)
    assert res["salt_grams"] == pytest.approx(2.5)
    assert "6 level tsp" in res["sugar_display"]
    assert "1/2 level tsp" in res["salt_display"]
    assert res["salt_practical_spoon"] == "1/2 level tsp"
    assert "salt) table salt" not in one_l["summary"]

    warn_text = " ".join(one_l["warnings"]).lower()
    assert "level" in warn_text
    assert "tears" in warn_text
    assert "secondary safety" in warn_text
    assert "honey" in warn_text
    assert "24 hours" in warn_text

    # No unverified fake page: 1 references
    assert all(ref["page"] is None for ref in one_l["source_refs"])

    # Small batch in [0.25, 0.5) L -> allowed with small-batch warning, salt floored DOWN
    small = calc_ors_recipe(0.35, "L")
    _assert_valid_envelope(small, "ors_recipe", "/emergency/calc#ors")
    assert small["results"]["salt_tsp"] == pytest.approx(0.175)
    assert small["results"]["salt_practical_spoon"] == "1/8 level tsp"
    assert "1/4" not in small["results"]["salt_display"]
    assert "salt) table salt" not in small["summary"]
    assert any("small batch" in w.lower() for w in small["warnings"])

    # 1 quart (0.946 L -> 0.473 tsp salt) must floor DOWN to 3/8 tsp, never round UP to 1/2
    one_qt = calc_ors_recipe(1.0, "qt")
    _assert_valid_envelope(one_qt, "ors_recipe", "/emergency/calc#ors")
    assert one_qt["results"]["salt_practical_spoon"] == "3/8 level tsp"
    assert "salt) table salt" not in one_qt["summary"]

    # Helper suppresses practical salt spoon below 1/8 tsp (< 0.125 tsp)
    assert _format_ors_salt_spoon_floor(0.10) is None
    assert _format_ors_salt_spoon_floor(0.124) is None
    assert _format_ors_salt_spoon_floor(0.125) == "1/8 level tsp"

    # Large batch (> 10 L -> triggers 24h discard batch warning)
    big = calc_ors_recipe(3.0, "gal")
    _assert_valid_envelope(big, "ors_recipe", "/emergency/calc#ors")
    assert big["results"]["water_liters"] > 10.0
    assert any("large batch" in w.lower() for w in big["warnings"])


@pytest.mark.parametrize(
    "kwargs",
    [
        {"volume": 0},
        {"volume": -1},
        {"volume": 1.0, "volume_unit": "cup"},  # 0.2366 L < 0.25 L rejected
        {"volume": 200, "volume_unit": "mL"},  # < 0.25 L rejected
        {"volume": 0.24, "volume_unit": "L"},  # < 0.25 L rejected
        {"volume": 101.0, "volume_unit": "L"},  # > 100 L rejected
        {"volume": math.nan},
        {"volume": math.inf},
        {"volume": True},
        {"volume": 1.0, "volume_unit": "pint"},
    ],
)
def test_ors_recipe_rejects_invalid_inputs(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        calc_ors_recipe(**kwargs)


# ---------------------------------------------------------------------------
# 3. Weight-Based Dosing & Unit Conversion
# ---------------------------------------------------------------------------


def test_weight_dosing_suspension_and_caps() -> None:
    # 22 lb child (~9.979 kg) at 15 mg/kg with 160 mg / 5 mL suspension
    out = calc_weight_dosing(
        weight=22.0,
        weight_unit="lb",
        dose_mg_per_kg=15.0,
        suspension_mg=160.0,
        suspension_ml=5.0,
        doses_per_day=4,
        max_daily_dose_mg=750.0,
    )
    _assert_valid_envelope(out, "weight_dosing", "/emergency/calc#dosing")
    r = out["results"]
    assert r["weight_kg"] == pytest.approx(9.979, abs=0.002)
    assert r["single_dose_mg"] == pytest.approx(149.69, abs=0.02)
    assert r["single_dose_cap_applied"] is False
    assert r["concentration_mg_per_ml"] == pytest.approx(32.0)
    assert r["single_dose_ml"] == pytest.approx(149.685 / 32.0, abs=0.01)
    assert "single_dose_tsp" not in r
    assert r["measurable_with_standard_syringe"] is True
    assert r["daily_total_mg"] == pytest.approx(598.74, abs=0.05)
    assert r["daily_cap_exceeded"] is False
    assert r["schedule_valid"] is True
    assert all(ref["page"] is None for ref in out["source_refs"])

    # Single-dose cap + daily cap exceeded -> schedule_valid=False, no synthetic capped_daily_dose_mg
    capped = calc_weight_dosing(
        weight=80.0,
        weight_unit="kg",
        dose_mg_per_kg=15.0,
        max_single_dose_mg=1000.0,
        doses_per_day=5,
        max_daily_dose_mg=4000.0,
    )
    _assert_valid_envelope(capped, "weight_dosing", "/emergency/calc#dosing")
    cr = capped["results"]
    assert cr["raw_single_dose_mg"] == pytest.approx(1200.0)
    assert cr["single_dose_mg"] == pytest.approx(1000.0)
    assert cr["single_dose_cap_applied"] is True
    assert cr["daily_total_mg"] == pytest.approx(5000.0)
    assert cr["daily_cap_exceeded"] is True
    assert cr["schedule_valid"] is False
    assert "capped_daily_dose_mg" not in cr
    assert cr["max_per_dose_within_daily_cap_mg"] == pytest.approx(800.0)
    warn_text = " ".join(capped["warnings"]).lower()
    assert "single-dose cap" in warn_text
    assert "invalid schedule" in warn_text
    assert "daily maximum exceeded" in warn_text


def test_weight_dosing_tiny_precision_and_cap_flooring() -> None:
    # 3 kg x 0.01 mg/kg = 0.03 mg (30 mcg); at 5 mg/mL -> 0.006 mL (NEVER rounded to 0.01 mL!)
    tiny = calc_weight_dosing(
        weight=3.0,
        weight_unit="kg",
        dose_mg_per_kg=0.01,
        suspension_mg=5.0,
        suspension_ml=1.0,
    )
    _assert_valid_envelope(tiny, "weight_dosing", "/emergency/calc#dosing")
    tr = tiny["results"]
    assert tr["single_dose_mg"] == pytest.approx(0.03)
    assert "0.03 mg (30 mcg)" in tr["single_dose_display"]
    assert "0.03 mg (30 mcg)" in tiny["summary"]
    assert tr["single_dose_ml"] == pytest.approx(0.006)
    assert tr["single_dose_ml"] < 0.01
    assert tr["measurable_with_standard_syringe"] is False
    assert any("< 0.1 ml" in w.lower() for w in tiny["warnings"])

    # Very tiny mg dose (0.004 mg = 4 mcg) never turns into 0.0 mg
    micro = calc_weight_dosing(weight=0.5, weight_unit="kg", dose_mg_per_kg=0.008)
    _assert_valid_envelope(micro, "weight_dosing", "/emergency/calc#dosing")
    assert micro["results"]["single_dose_mg"] == pytest.approx(0.004)
    assert "0.004 mg (4 mcg)" in micro["results"]["single_dose_display"]

    # Daily cap 1.0 mg / 6 doses -> floored <= 0.166 mg (NEVER rounded up to 0.17 mg!)
    daily_floor = calc_weight_dosing(
        weight=1.0,
        weight_unit="kg",
        dose_mg_per_kg=0.2,
        doses_per_day=6,
        max_daily_dose_mg=1.0,
    )
    _assert_valid_envelope(daily_floor, "weight_dosing", "/emergency/calc#dosing")
    dr = daily_floor["results"]
    assert dr["daily_cap_exceeded"] is True
    assert dr["schedule_valid"] is False
    assert dr["max_per_dose_within_daily_cap_mg"] is not None
    assert dr["max_per_dose_within_daily_cap_mg"] <= 0.166
    assert dr["max_per_dose_within_daily_cap_mg"] * 6 <= 1.0

    # Capped liquid suspension volume floored so mL NEVER exceeds single-dose cap
    capped_ml = calc_weight_dosing(
        weight=20.0,
        weight_unit="kg",
        dose_mg_per_kg=10.0,
        max_single_dose_mg=100.0,
        suspension_mg=30.0,
        suspension_ml=1.0,
    )
    _assert_valid_envelope(capped_ml, "weight_dosing", "/emergency/calc#dosing")
    assert capped_ml["results"]["single_dose_cap_applied"] is True
    assert capped_ml["results"]["single_dose_ml"] == pytest.approx(3.33)
    assert capped_ml["results"]["single_dose_ml"] * 30.0 <= 100.0

    # Exact integral float doses_per_day (4.0) accepted
    float_freq = calc_weight_dosing(weight=10.0, weight_unit="kg", dose_mg_per_kg=5.0, doses_per_day=4.0)
    _assert_valid_envelope(float_freq, "weight_dosing", "/emergency/calc#dosing")
    assert float_freq["inputs"]["doses_per_day"] == 4
    assert float_freq["results"]["daily_total_mg"] == pytest.approx(200.0)


def test_weight_dosing_sanity_guardrails() -> None:
    tiny_wt = calc_weight_dosing(weight=1.0, weight_unit="kg", dose_mg_per_kg=10.0)
    assert any("extreme weight" in w.lower() for w in tiny_wt["warnings"])

    huge_wt = calc_weight_dosing(weight=250.0, weight_unit="kg", dose_mg_per_kg=5.0)
    assert any("extreme weight" in w.lower() for w in huge_wt["warnings"])

    large_vol = calc_weight_dosing(
        weight=70.0,
        weight_unit="kg",
        dose_mg_per_kg=20.0,
        suspension_mg=100.0,
        suspension_ml=5.0,
    )
    assert large_vol["results"]["single_dose_ml"] == pytest.approx(70.0)
    assert any("> 30 ml" in w.lower() for w in large_vol["warnings"])

    sub_01 = calc_weight_dosing(
        weight=5.0,
        weight_unit="kg",
        dose_mg_per_kg=1.0,
        suspension_mg=100.0,
        suspension_ml=1.0,
    )
    assert sub_01["results"]["single_dose_ml"] == pytest.approx(0.05)
    assert sub_01["results"]["measurable_with_standard_syringe"] is False
    assert any("< 0.1 ml" in w.lower() for w in sub_01["warnings"])

    small_015 = calc_weight_dosing(
        weight=15.0,
        weight_unit="kg",
        dose_mg_per_kg=1.0,
        suspension_mg=100.0,
        suspension_ml=1.0,
    )
    assert small_015["results"]["single_dose_ml"] == pytest.approx(0.15)
    assert small_015["results"]["measurable_with_standard_syringe"] is True
    assert any("< 0.2 ml" in w.lower() for w in small_015["warnings"])


@pytest.mark.parametrize(
    "kwargs",
    [
        {"weight": 0, "dose_mg_per_kg": 10},
        {"weight": -5, "dose_mg_per_kg": 10},
        {"weight": 0.4, "weight_unit": "kg", "dose_mg_per_kg": 10},
        {"weight": 501.0, "weight_unit": "kg", "dose_mg_per_kg": 10},
        {"weight": True, "dose_mg_per_kg": 10},
        {"weight": math.nan, "dose_mg_per_kg": 10},
        {"weight": 10, "weight_unit": "st", "dose_mg_per_kg": 10},
        {"weight": 10, "dose_mg_per_kg": 0},
        {"weight": 10, "dose_mg_per_kg": 10001},
        {"weight": 10, "dose_mg_per_kg": math.inf},
        {"weight": 10, "dose_mg_per_kg": 10, "suspension_mg": 160},
        {"weight": 10, "dose_mg_per_kg": 10, "suspension_ml": 5},
        {"weight": 10, "dose_mg_per_kg": 10, "suspension_mg": 1e6 + 1, "suspension_ml": 5},
        {"weight": 10, "dose_mg_per_kg": 10, "suspension_mg": 100, "suspension_ml": 1e4 + 1},
        {"weight": 10, "dose_mg_per_kg": 10, "doses_per_day": 0},
        {"weight": 10, "dose_mg_per_kg": 10, "doses_per_day": 25},
        {"weight": 10, "dose_mg_per_kg": 10, "doses_per_day": 2.5},
        {"weight": 10, "dose_mg_per_kg": 10, "doses_per_day": True},
        {"weight": 10, "dose_mg_per_kg": 10, "max_single_dose_mg": -1},
        {"weight": 10, "dose_mg_per_kg": 10, "max_single_dose_mg": 1e7 + 1},
        {"weight": 10, "dose_mg_per_kg": 10, "max_daily_dose_mg": 0},
        {"weight": 10, "dose_mg_per_kg": 10, "max_daily_dose_mg": 1e7 + 1},
    ],
)
def test_weight_dosing_rejects_invalid_inputs(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        calc_weight_dosing(**kwargs)


def test_convert_units_pairs_same_unit_temp_and_errors() -> None:
    lb_to_kg = convert_units(100.0, "lb", "kg")
    _assert_valid_envelope(lb_to_kg, "unit_conversion", "/emergency/calc#units")
    assert lb_to_kg["results"]["converted_value"] == pytest.approx(45.359, abs=0.001)
    assert all(ref["page"] is None for ref in lb_to_kg["source_refs"])

    kg_to_lb = convert_units(10.0, "KG", "LB")
    assert kg_to_lb["results"]["converted_value"] == pytest.approx(22.046, abs=0.001)

    f_to_c = convert_units(98.6, "f", "c")
    assert f_to_c["results"]["converted_value"] == pytest.approx(37.0, abs=0.01)
    assert f_to_c["warnings"] == []

    # Regression: same-unit F->F normal body temp must NOT trigger fever warning
    same_f_normal = convert_units(98.6, "F", "F")
    _assert_valid_envelope(same_f_normal, "unit_conversion", "/emergency/calc#units")
    assert same_f_normal["results"]["converted_value"] == pytest.approx(98.6)
    assert same_f_normal["warnings"] == []

    # Same-unit F->F fever still triggers fever warning
    same_f_fever = convert_units(102.2, "F", "F")
    assert any("fever" in w.lower() for w in same_f_fever["warnings"])

    # Same-unit C->C hypothermia triggers hypothermia warning
    same_c_hypo = convert_units(34.5, "C", "C")
    assert any("hypothermia" in w.lower() for w in same_c_hypo["warnings"])

    c_to_f = convert_units(-40.0, "C", "F")
    assert c_to_f["results"]["converted_value"] == pytest.approx(-40.0, abs=0.01)

    fever = convert_units(102.2, "F", "C")
    assert fever["results"]["converted_value"] == pytest.approx(39.0, abs=0.01)
    assert any("fever" in w.lower() for w in fever["warnings"])

    with pytest.raises(ValueError):
        convert_units(10.0, "lb", "C")
    with pytest.raises(ValueError):
        convert_units(-5.0, "kg", "lb")
    with pytest.raises(ValueError):
        convert_units(1e6 + 1, "kg", "lb")
    with pytest.raises(ValueError):
        convert_units(-300.0, "C", "F")
    with pytest.raises(ValueError):
        convert_units(1001.0, "C", "F")
    with pytest.raises(ValueError):
        convert_units(-460.0, "F", "C")
    with pytest.raises(ValueError):
        convert_units(1833.0, "F", "C")
    with pytest.raises(ValueError):
        convert_units(math.nan, "F", "C")
    with pytest.raises(ValueError):
        convert_units(True, "kg", "lb")
    with pytest.raises(ValueError):
        convert_units(10.0, "oz", "g")


# ---------------------------------------------------------------------------
# 4. USDA AIB 539 Canning & EPA Altitude Boiling
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("alt_ft", "expected_psi"),
    [
        (-282, 11),
        (0, 11),
        (2000, 11),
        (2001, 12),
        (4000, 12),
        (4001, 13),
        (6000, 13),
        (6001, 14),
        (8000, 14),
        (8001, 15),
        (10000, 15),
        (10001, None),
    ],
)
def test_canning_pressure_dial_bands(alt_ft: float, expected_psi: int | None) -> None:
    out = calc_canning_altitude(altitude=alt_ft, altitude_unit="ft", canning_method="pressure_dial")
    _assert_valid_envelope(out, "canning_altitude", "/emergency/calc#canning")
    assert out["results"]["pressure_psi"] == expected_psi
    assert out["results"]["exceeds_usda_table"] is (expected_psi is None)


@pytest.mark.parametrize(
    ("alt_ft", "expected_psi"),
    [
        (0, 10),
        (1000, 10),
        (1001, 15),
        (10000, 15),
        (11000, None),
    ],
)
def test_canning_pressure_weighted_bands(alt_ft: float, expected_psi: int | None) -> None:
    out = calc_canning_altitude(
        altitude=alt_ft, altitude_unit="ft", canning_method="pressure_weighted"
    )
    _assert_valid_envelope(out, "canning_altitude", "/emergency/calc#canning")
    assert out["results"]["pressure_psi"] == expected_psi


@pytest.mark.parametrize(
    ("alt_ft", "expected_add"),
    [
        (0, 0),
        (1000, 0),
        (1001, 5),
        (3000, 5),
        (3001, 10),
        (6000, 10),
        (6001, 15),
        (8000, 15),
        (8001, 20),
        (10000, 20),
        (10500, None),
    ],
)
def test_canning_water_bath_bands(alt_ft: float, expected_add: int | None) -> None:
    out = calc_canning_altitude(
        altitude=alt_ft,
        altitude_unit="ft",
        canning_method="water_bath",
        base_water_bath_minutes=20,
    )
    _assert_valid_envelope(out, "canning_altitude", "/emergency/calc#canning")
    assert out["results"]["water_bath_added_minutes"] == expected_add
    if expected_add is None:
        assert out["results"]["adjusted_water_bath_minutes"] is None
        assert any("10,000 ft" in w.lower() for w in out["warnings"])
    else:
        assert out["results"]["adjusted_water_bath_minutes"] == 20 + expected_add


def test_canning_boil_times_metric_boundaries_and_warnings() -> None:
    sea = calc_canning_altitude(0, "ft")
    _assert_valid_envelope(sea, "canning_altitude", "/emergency/calc#canning")
    assert sea["results"]["epa_drinking_water_boil_minutes"] == 1
    assert sea["results"]["usda_suspect_low_acid_boil_minutes"] == 10

    warn_text = " ".join(sea["warnings"]).lower()
    assert "restart" in warn_text and "zero" in warn_text
    assert "discard" in warn_text
    assert "cdc" in warn_text
    assert "10,000 ft" in warn_text

    # Verified page citations only
    pages = [(ref["doc_id"], ref["page"]) for ref in sea["source_refs"]]
    assert pages == [
        ("usda-home-canning-539", 35),
        ("usda-home-canning-539", 5),
        ("epa-emergency-water", 1),
    ]

    below_1k = calc_canning_altitude(999, "ft")
    assert below_1k["results"]["usda_suspect_low_acid_boil_minutes"] == 10

    at_1k = calc_canning_altitude(1000, "ft")
    assert at_1k["results"]["usda_suspect_low_acid_boil_minutes"] == 11

    # EPA 816-F-15-003 p. 1 threshold: 3 min above 5,000 ft
    at_5000 = calc_canning_altitude(5000, "ft")
    assert at_5000["results"]["epa_drinking_water_boil_minutes"] == 1

    above_5000 = calc_canning_altitude(5001, "ft")
    assert above_5000["results"]["epa_drinking_water_boil_minutes"] == 3

    denver_m = calc_canning_altitude(1609.344, "m", canning_method="pressure_dial")
    assert denver_m["results"]["altitude_ft"] == pytest.approx(5280.0, abs=0.1)
    assert denver_m["results"]["pressure_psi"] == 13
    assert denver_m["results"]["epa_drinking_water_boil_minutes"] == 3
    assert denver_m["results"]["usda_suspect_low_acid_boil_minutes"] == 15

    # Exact metric altitude boundaries
    m_304_8 = calc_canning_altitude(304.8, "m", canning_method="pressure_weighted")
    assert m_304_8["results"]["altitude_ft"] == pytest.approx(1000.0)
    assert m_304_8["results"]["pressure_psi"] == 10
    assert m_304_8["results"]["usda_suspect_low_acid_boil_minutes"] == 11

    m_609_6 = calc_canning_altitude(609.6, "m", canning_method="pressure_dial")
    assert m_609_6["results"]["altitude_ft"] == pytest.approx(2000.0)
    assert m_609_6["results"]["pressure_psi"] == 11

    m_1524_0 = calc_canning_altitude(1524.0, "m", canning_method="pressure_dial")
    assert m_1524_0["results"]["altitude_ft"] == pytest.approx(5000.0)
    assert m_1524_0["results"]["epa_drinking_water_boil_minutes"] == 1

    m_1524_5 = calc_canning_altitude(1524.5, "m", canning_method="pressure_dial")
    assert m_1524_5["results"]["epa_drinking_water_boil_minutes"] == 3

    m_3048_0 = calc_canning_altitude(3048.0, "m", canning_method="pressure_dial")
    assert m_3048_0["results"]["altitude_ft"] == pytest.approx(10000.0)
    assert m_3048_0["results"]["pressure_psi"] == 15
    assert m_3048_0["results"]["exceeds_usda_table"] is False

    # Exact integral float base_water_bath_minutes accepted
    wb_float = calc_canning_altitude(
        1000, "ft", canning_method="water_bath", base_water_bath_minutes=20.0
    )
    assert wb_float["inputs"]["base_water_bath_minutes"] == 20
    assert wb_float["results"]["adjusted_water_bath_minutes"] == 20

    below_sea = calc_canning_altitude(-200, "ft")
    assert any("below sea level" in w.lower() for w in below_sea["warnings"])


@pytest.mark.parametrize(
    "kwargs",
    [
        {"altitude": -301, "altitude_unit": "ft"},
        {"altitude": 20001, "altitude_unit": "ft"},
        {"altitude": -100, "altitude_unit": "m"},
        {"altitude": math.nan},
        {"altitude": math.inf},
        {"altitude": True},
        {"altitude": 1000, "altitude_unit": "km"},
        {"altitude": 1000, "canning_method": "steam"},
        {"altitude": 1000, "canning_method": "water_bath"},
        {"altitude": 1000, "canning_method": "water_bath", "base_water_bath_minutes": 0},
        {"altitude": 1000, "canning_method": "water_bath", "base_water_bath_minutes": 601},
        {"altitude": 1000, "canning_method": "water_bath", "base_water_bath_minutes": 15.5},
        {"altitude": 1000, "canning_method": "water_bath", "base_water_bath_minutes": True},
    ],
)
def test_canning_altitude_rejects_invalid_inputs(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        calc_canning_altitude(**kwargs)


# ---------------------------------------------------------------------------
# 5. Battery & Solar Autonomy
# ---------------------------------------------------------------------------


def test_battery_autonomy_no_solar_and_with_solar() -> None:
    # 12.8 V x 100 Ah = 1280 Wh, 80% DoD -> 1024 Wh usable
    # 40 W x 10 h = 400 Wh load / 0.80 eff = 500 Wh/day DC draw -> 2.048 days no-solar
    out = calc_battery_autonomy(
        battery_volts=12.8,
        battery_ah=100.0,
        usable_dod_pct=80.0,
        starting_soc_pct=100.0,
        inverter_efficiency_pct=80.0,
        load_watts=40.0,
        hours_per_day=10.0,
        solar_panel_watts=100.0,
        peak_sun_hours=4.0,
        solar_derate_pct=75.0,
    )
    _assert_valid_envelope(out, "battery_autonomy", "/emergency/calc#power")
    r = out["results"]
    assert r["total_battery_wh"] == pytest.approx(1280.0)
    assert r["usable_battery_wh"] == pytest.approx(1024.0)
    assert r["effective_daily_draw_wh"] == pytest.approx(500.0)
    assert r["daily_solar_wh"] == pytest.approx(300.0)
    assert r["lifepo4_charging_blocked"] is False
    assert r["near_freezing_caution"] is False
    assert r["solar_temperature_unconfirmed"] is True
    assert r["net_daily_balance_wh"] == pytest.approx(-200.0)
    assert r["energy_balance_status"] == "deficit"
    assert r["self_sustaining"] is False
    assert r["runtime_no_solar_days"] == pytest.approx(2.05, abs=0.01)
    assert r["runtime_with_solar_days"] == pytest.approx(5.12, abs=0.01)
    assert any("unconfirmed" in w.lower() for w in out["warnings"])


def test_battery_autonomy_self_sustaining_temperature_and_zero_reserve() -> None:
    # Self-sustaining surplus at +15 C
    warm = calc_battery_autonomy(
        battery_wh=2000.0,
        daily_load_wh=500.0,
        inverter_efficiency_pct=100.0,
        solar_panel_watts=300.0,
        peak_sun_hours=4.0,
        solar_derate_pct=75.0,
        ambient_temp_c=15.0,
    )
    _assert_valid_envelope(warm, "battery_autonomy", "/emergency/calc#power")
    assert warm["results"]["self_sustaining"] is True
    assert warm["results"]["energy_balance_status"] == "surplus"
    assert warm["results"]["solar_temperature_unconfirmed"] is False
    assert warm["results"]["near_freezing_caution"] is False
    assert warm["results"]["runtime_with_solar_days"] is None
    assert warm["results"]["net_daily_balance_wh"] == pytest.approx(400.0)
    assert "average-day" in warm["summary"].lower()

    # Exact break-even with usable reserve
    break_even = calc_battery_autonomy(
        battery_wh=2000.0,
        daily_load_wh=600.0,
        inverter_efficiency_pct=100.0,
        solar_panel_watts=200.0,
        peak_sun_hours=4.0,
        solar_derate_pct=75.0,
        ambient_temp_c=20.0,
    )
    assert break_even["results"]["energy_balance_status"] == "break_even"
    assert break_even["results"]["self_sustaining"] is True

    # Near-freezing caution (0 < temp <= 5 C)
    chilly = calc_battery_autonomy(
        battery_wh=2000.0,
        daily_load_wh=500.0,
        inverter_efficiency_pct=100.0,
        solar_panel_watts=300.0,
        peak_sun_hours=4.0,
        solar_derate_pct=75.0,
        ambient_temp_c=3.0,
    )
    assert chilly["results"]["lifepo4_charging_blocked"] is False
    assert chilly["results"]["near_freezing_caution"] is True
    assert any("bms" in w.lower() for w in chilly["warnings"])

    # Exact same setup at 0 C -> sub-zero LiFePO4 charging blocked!
    freezing = calc_battery_autonomy(
        battery_wh=2000.0,
        daily_load_wh=500.0,
        inverter_efficiency_pct=100.0,
        solar_panel_watts=300.0,
        peak_sun_hours=4.0,
        solar_derate_pct=75.0,
        ambient_temp_c=0.0,
    )
    fr = freezing["results"]
    assert fr["lifepo4_charging_blocked"] is True
    assert fr["near_freezing_caution"] is True
    assert fr["daily_solar_wh"] == pytest.approx(900.0)
    assert fr["effective_solar_wh_with_temp"] == pytest.approx(0.0)
    assert fr["self_sustaining"] is False
    assert fr["runtime_with_solar_days"] == fr["runtime_no_solar_days"]
    assert any("sub-zero" in w.lower() and "lifepo4" in w.lower() for w in freezing["warnings"])

    # Regression: zero usable battery (start SoC 20% == reserve floor 20%) is NEVER self_sustaining
    # even when daytime solar exceeds load!
    zero_reserve_with_solar = calc_battery_autonomy(
        battery_wh=1000.0,
        usable_dod_pct=80.0,
        starting_soc_pct=20.0,
        daily_load_wh=200.0,
        solar_panel_watts=500.0,
        peak_sun_hours=5.0,
        ambient_temp_c=20.0,
    )
    _assert_valid_envelope(zero_reserve_with_solar, "battery_autonomy", "/emergency/calc#power")
    zr = zero_reserve_with_solar["results"]
    assert zr["available_soc_pct"] == 0.0
    assert zr["usable_battery_wh"] == 0.0
    assert zr["self_sustaining"] is False
    assert zr["energy_balance_status"] == "depleted_reserve"
    assert zr["runtime_with_solar_days"] == 0.0
    assert zr["runtime_with_solar_hours"] == 0.0
    assert any("overnight" in w.lower() for w in zero_reserve_with_solar["warnings"])

    # starting_soc_pct=0.0 is allowed (parity with UI)
    zero_soc = calc_battery_autonomy(
        battery_wh=1000.0,
        usable_dod_pct=80.0,
        starting_soc_pct=0.0,
        daily_load_wh=200.0,
    )
    assert zero_soc["results"]["usable_battery_wh"] == 0.0
    assert zero_soc["results"]["self_sustaining"] is False
    assert zero_soc["results"]["energy_balance_status"] == "depleted_reserve"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"daily_load_wh": 500},
        {"battery_wh": 1000, "battery_volts": 12, "battery_ah": 100, "daily_load_wh": 500},
        {"battery_volts": 12, "daily_load_wh": 500},
        {"battery_wh": 1000},
        {"battery_wh": 1000, "daily_load_wh": 500, "load_watts": 50},
        {"battery_wh": -100, "daily_load_wh": 500},
        {"battery_wh": 0.5, "daily_load_wh": 500},  # < 1.0 Wh rejected
        {"battery_wh": 1e7 + 1, "daily_load_wh": 500},  # > 1e7 Wh rejected
        {"battery_wh": 1000, "daily_load_wh": 0.5},  # < 1.0 Wh rejected
        {"battery_wh": 1000, "daily_load_wh": 1e7 + 1},  # > 1e7 Wh rejected
        {"battery_wh": True, "daily_load_wh": 500},
        {"battery_wh": math.nan, "daily_load_wh": 500},
        {"battery_wh": 1000, "daily_load_wh": 500, "usable_dod_pct": 5.0},
        {"battery_wh": 1000, "daily_load_wh": 500, "usable_dod_pct": 105.0},
        {"battery_wh": 1000, "daily_load_wh": 500, "starting_soc_pct": -1.0},
        {"battery_wh": 1000, "daily_load_wh": 500, "inverter_efficiency_pct": 49.0},
        {"battery_wh": 1000, "load_watts": 50, "hours_per_day": 0.0},
        {"battery_wh": 1000, "load_watts": 50, "hours_per_day": 25.0},
        {"battery_wh": 1000, "daily_load_wh": 500, "solar_panel_watts": -10.0},
        {"battery_wh": 1000, "daily_load_wh": 500, "solar_panel_watts": 1e6 + 1},
        {"battery_wh": 1000, "daily_load_wh": 500, "peak_sun_hours": 17.0},
        {"battery_wh": 1000, "daily_load_wh": 500, "solar_derate_pct": 5.0},
        {"battery_wh": 1000, "daily_load_wh": 500, "ambient_temp_c": -60.0},
        {"battery_wh": 1000, "daily_load_wh": 500, "ambient_temp_c": 85.0},
    ],
)
def test_battery_autonomy_rejects_invalid_inputs(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        calc_battery_autonomy(**kwargs)


# ---------------------------------------------------------------------------
# 6. Dispatcher, Tool Schema & Extreme Overflow Guardrails
# ---------------------------------------------------------------------------


def test_run_calculator_dispatch_and_schema() -> None:
    assert CALCULATOR_TOOL_SCHEMA["name"] == "run_emergency_calculator"
    schema_enum = CALCULATOR_TOOL_SCHEMA["inputSchema"]["properties"]["calculator"]["enum"]
    assert tuple(schema_enum) == CALCULATOR_NAMES
    assert "verified manual" in CALCULATOR_TOOL_SCHEMA["description"].lower()

    samples: dict[str, dict[str, Any]] = {
        "water_chlorination": {"volume": 1, "volume_unit": "gal"},
        "ors_recipe": {"volume": 1, "volume_unit": "L"},
        "weight_dosing": {"weight": 15, "weight_unit": "kg", "dose_mg_per_kg": 10},
        "unit_conversion": {"value": 100, "from_unit": "F", "to_unit": "C"},
        "canning_altitude": {
            "altitude": 3500,
            "altitude_unit": "ft",
            "canning_method": "pressure_dial",
        },
        "battery_autonomy": {"battery_wh": 1000, "daily_load_wh": 250},
    }
    assert set(samples.keys()) == set(CALCULATOR_NAMES)
    for name, params in samples.items():
        res = run_calculator(name, params)
        assert res["calculator"] == name
        json.dumps(res, allow_nan=False)

    # Explicit unit / method parameters are required in tool dispatcher
    with pytest.raises(ValueError, match="Missing required"):
        run_calculator("water_chlorination", {"volume": 1})
    with pytest.raises(ValueError, match="Missing required"):
        run_calculator("ors_recipe", {"volume": 1})
    with pytest.raises(ValueError, match="Missing required"):
        run_calculator("weight_dosing", {"weight": 15, "dose_mg_per_kg": 10})
    with pytest.raises(ValueError, match="Missing required"):
        run_calculator("canning_altitude", {"altitude": 3500})
    with pytest.raises(ValueError, match="Missing required"):
        run_calculator("canning_altitude", {"altitude": 3500, "altitude_unit": "ft"})

    with pytest.raises(ValueError, match="Unknown calculator"):
        run_calculator("not_a_calc", {})
    with pytest.raises(ValueError, match="Unknown parameter"):
        run_calculator("water_chlorination", {"volume": 1, "volume_unit": "gal", "bleach_pct": 6.0})
    with pytest.raises(ValueError, match="dict"):
        run_calculator("ors_recipe", [])  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("calc_name", "params"),
    [
        ("water_chlorination", {"volume": 1e308, "volume_unit": "gal"}),
        ("water_chlorination", {"volume": 1e-300, "volume_unit": "L"}),
        ("ors_recipe", {"volume": 1e308, "volume_unit": "L"}),
        ("ors_recipe", {"volume": 1e-300, "volume_unit": "L"}),
        ("weight_dosing", {"weight": 1e308, "weight_unit": "kg", "dose_mg_per_kg": 10}),
        ("weight_dosing", {"weight": 1e-300, "weight_unit": "kg", "dose_mg_per_kg": 10}),
        ("weight_dosing", {"weight": 10, "weight_unit": "kg", "dose_mg_per_kg": 1e200}),
        (
            "weight_dosing",
            {
                "weight": 10,
                "weight_unit": "kg",
                "dose_mg_per_kg": 10,
                "suspension_mg": 1e-300,
                "suspension_ml": 1e4,
            },
        ),
        (
            "weight_dosing",
            {
                "weight": 10,
                "weight_unit": "kg",
                "dose_mg_per_kg": 10,
                "suspension_mg": 1e6,
                "suspension_ml": 1e-300,
            },
        ),
        ("unit_conversion", {"value": 1e308, "from_unit": "lb", "to_unit": "kg"}),
        ("unit_conversion", {"value": 1e200, "from_unit": "C", "to_unit": "F"}),
        (
            "canning_altitude",
            {"altitude": 1e308, "altitude_unit": "m", "canning_method": "pressure_dial"},
        ),
        ("battery_autonomy", {"battery_wh": 1e308, "daily_load_wh": 500}),
        ("battery_autonomy", {"battery_volts": 1e200, "battery_ah": 1e200, "daily_load_wh": 500}),
        ("battery_autonomy", {"battery_wh": 1000, "daily_load_wh": 1e-300}),
        ("battery_autonomy", {"battery_wh": 1e-300, "daily_load_wh": 500}),
    ],
)
def test_extreme_overflow_and_underflow_inputs_raise_value_error(
    calc_name: str,
    params: dict[str, Any],
) -> None:
    with pytest.raises(ValueError):
        run_calculator(calc_name, params)
