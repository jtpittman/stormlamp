"""Unit tests and 15-persona hard-gate evals for Stormlamp's offline prep planner."""

from __future__ import annotations

import json
import math
import tomllib
from pathlib import Path
from typing import Any

import pytest

from stormlamp.prep_planner import (
    ALLOWED_BASIS,
    ALLOWED_DOG_SIZES,
    ALLOWED_DURATIONS,
    ALLOWED_DWELLINGS,
    ALLOWED_GRID_DOWN,
    ALLOWED_HAZARDS,
    ALLOWED_INFANT_FEEDING,
    ALLOWED_MEDICAL_NEEDS,
    PREP_PLANNER_TOOL_SCHEMA,
    _item,
    _round_half_up,
    plan_household_supplies,
    run_prep_planner,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
PERSONAS_PATH = REPO_ROOT / "evals" / "prep_planner_personas.toml"
MANIFEST_PATH = REPO_ROOT / "manifest.toml"

_SEVERITY_RANK = {"critical": 0, "warning": 1, "info": 2}


def _load_personas() -> list[dict[str, Any]]:
    raw = tomllib.loads(PERSONAS_PATH.read_text(encoding="utf-8"))
    personas = raw["personas"]
    assert isinstance(personas, list)
    return personas


def _load_manifest_doc_ids() -> set[str]:
    raw = tomllib.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    ids: set[str] = set()
    for pack in raw.get("packs", []):
        for artifact in pack.get("artifacts", []):
            doc_id = artifact.get("doc_id")
            if isinstance(doc_id, str) and doc_id:
                ids.add(doc_id)
    return ids


PERSONAS: list[dict[str, Any]] = _load_personas()
MANIFEST_DOC_IDS: set[str] = _load_manifest_doc_ids()


def _collect_provenance_items(plan: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    items.extend(plan["water"]["items"])
    items.extend(plan["food"]["items"])
    if plan["food"]["infant_feeding_module"] is not None:
        items.extend(plan["food"]["infant_feeding_module"]["items"])
    if plan["food"]["pet_food_module"] is not None:
        items.extend(plan["food"]["pet_food_module"]["items"])
    items.extend(plan["first_aid"]["tier1_bleeding_control"])
    items.extend(plan["first_aid"]["tier2_everyday_medical"])
    items.extend(plan["first_aid"]["tier3_household_modules"])
    items.extend(plan["sanitation"]["items"])
    items.extend(plan["hazards_and_power"]["core_items"])
    for mod in plan["hazards_and_power"]["hazard_modules"]:
        items.extend(mod["items"])
    return items


def test_persona_fixture_has_15_unique_entries() -> None:
    assert len(PERSONAS) == 15
    ids = [p["id"] for p in PERSONAS]
    assert len(set(ids)) == 15
    for persona in PERSONAS:
        assert persona["description"].strip()
        assert isinstance(persona["inputs"], dict)
        assert isinstance(persona["assertions"], dict)


@pytest.mark.parametrize("persona", PERSONAS, ids=[p["id"] for p in PERSONAS])
def test_persona_hard_gates(persona: dict[str, Any]) -> None:
    inputs = persona["inputs"]
    checks = persona["assertions"]

    plan = plan_household_supplies(**inputs)
    dispatched = run_prep_planner(inputs)
    assert plan == dispatched

    # 1. Strict JSON safety (no NaN / Inf anywhere)
    serialized = json.dumps(plan, allow_nan=False, ensure_ascii=False)
    serialized_lower = serialized.lower()
    assert plan["tool"] == "plan_household_supplies"
    assert plan["prep_url"] == "/emergency/prep"
    assert isinstance(plan["viability_verdict"], str) and plan["viability_verdict"].strip()

    # 2. Provenance on every generated supply item & valid manifest source_refs
    all_items = _collect_provenance_items(plan)
    assert len(all_items) >= 10
    for item in all_items:
        assert item["basis"] in ALLOWED_BASIS, f"Bad basis in {item}"
        assert isinstance(item["source"], str) and item["source"].strip(), f"Empty source in {item}"
        assert isinstance(item["label"], str) and item["label"].strip()
        assert isinstance(item["quantity"], str) and item["quantity"].strip()
    for ref in plan["source_refs"]:
        assert ref["doc_id"] in MANIFEST_DOC_IDS, f"Unknown manifest doc_id: {ref['doc_id']}"
        assert ref["doc_id"] != "who-sphere-wash-food"

    # 3. Severity-and-chronology sorted shortfalls & unified viability_tier alignment
    shortfalls = plan["shortfalls_and_deadlines"]
    sort_keys = [
        (_SEVERITY_RANK[s["severity"]], int(s["hours_until_cliff"])) for s in shortfalls
    ]
    assert sort_keys == sorted(sort_keys), f"Shortfalls not severity/cliff-sorted: {shortfalls}"
    has_critical_or_conflict = any(s["severity"] == "critical" for s in shortfalls) or bool(
        plan["conflicts"]
    )
    has_warning = any(s["severity"] == "warning" for s in shortfalls)
    if has_critical_or_conflict:
        assert plan["viability_tier"] == "not_viable"
        assert plan["viability_verdict"].startswith("SHELTER-IN-PLACE NOT VIABLE")
    elif has_warning:
        assert plan["viability_tier"] == "verify_and_resupply"
        assert plan["viability_verdict"].startswith("CAUTION — VERIFY DEPENDENCIES & RESUPPLY")
    else:
        assert plan["viability_tier"] == "viable"
        assert plan["viability_verdict"].startswith("VIABLE WITH STAGED PREP")

    # 4. Stored-water 14-day hard cap & exact ROUND_HALF_UP arithmetic consistency
    water = plan["water"]
    assert water["stored_days"] <= 14
    assert water["stored_days"] == min(inputs["days"], 14)
    assert water["stored_days"] <= checks["max_stored_days"]
    assert water["daily_water_gal"] == pytest.approx(checks["expected_daily_water_gal"], abs=1e-9)
    assert water["stored_water_gal"] == pytest.approx(
        _round_half_up(water["daily_water_gal"] * water["stored_days"], 1), abs=1e-9
    )
    assert water["stored_water_weight_lb"] == pytest.approx(
        _round_half_up(water["stored_water_gal"] * 8.34, 1), abs=1e-9
    )
    assert water["needs_water_replenishment"] is (inputs["days"] > 14)
    # Chemical/fuel contamination stop condition is always stated
    assert "heavy metals" in serialized_lower

    # 5. Calorie & cooking-safety hard gates
    food = plan["food"]
    assert food["daily_kcal"] == checks["expected_daily_kcal"]
    assert food["has_safe_offgrid_cooking"] is checks["expect_has_safe_cooking"]
    assert food["no_cook_days"] == checks["expected_no_cook_days"]
    assert food["staple_days"] == checks["expected_staple_days"]
    if not food["has_safe_offgrid_cooking"]:
        assert food["staple_days"] == 0
        assert food["dry_staples"] is None
    elif inputs["days"] > 3:
        assert food["dry_staples"] is not None
        assert food["dry_staples"]["total_weight_lb"] > 0.0
        assert food["dry_staples"]["blended_food_kg"] > 0.0
        assert food["dry_staples"]["sugar_kg"] > 0.0

    # 6. Conflict expectations & apartment safety
    if checks["expect_conflict"]:
        assert len(plan["conflicts"]) >= 1
    else:
        assert plan["conflicts"] == []

    if inputs.get("dwelling") == "apartment" and "generator" in inputs.get(
        "grid_down_capabilities", []
    ):
        assert any("20 ft" in c and "carbon monoxide" in c.lower() for c in plan["conflicts"])

    # 7. Clinical/life-safety universal invariants
    hazards = set(inputs.get("hazards", []))
    medical_needs = set(inputs.get("medical_needs", []))
    if "wildfire_smoke" in hazards:
        assert "no niosh-certified n95" in serialized_lower
    if "refrigerated_meds" in medical_needs:
        assert "28 days" in serialized_lower
        assert "59-86" in serialized_lower
    if "daily_rx_meds" in medical_needs and inputs["days"] >= 14:
        assert "prescriber or pharmacist" in serialized_lower
        assert "never invent or self-ration" in serialized_lower
    if inputs.get("infants", 0) > 0:
        assert "no honey" in serialized_lower
        assert "never dilute" in serialized_lower
        assert "under 6 months" in serialized_lower

    # 8. Sanitation always present
    assert len(plan["sanitation"]["items"]) >= 1

    # 9. Optional module-count checks (bloat floor)
    if "expected_hazard_modules" in checks:
        assert len(plan["hazards_and_power"]["hazard_modules"]) == checks["expected_hazard_modules"]
    if "expected_tier3_modules" in checks:
        assert len(plan["first_aid"]["tier3_household_modules"]) == checks["expected_tier3_modules"]

    # 10. AI refinement handoff prompt: crisp 5-8 non-empty lines
    prompt_lines = [line for line in plan["ai_refinement_prompt"].splitlines() if line.strip()]
    assert 5 <= len(prompt_lines) <= 8

    # 11. Persona-specific required & forbidden terms
    for term in checks.get("must_contain_terms", []):
        assert term.lower() in serialized_lower, (
            f"Persona '{persona['id']}' missing expected term: {term!r}"
        )
    for term in checks.get("must_forbid_terms", []):
        assert term.lower() not in serialized_lower, (
            f"Persona '{persona['id']}' contained forbidden term: {term!r}"
        )


def test_round_half_up_matches_js_math_floor() -> None:
    # Classic banker's-rounding drift cases (Python round() gives even; JS Math.floor gives half-up)
    assert _round_half_up(2.625, 2) == 2.63
    assert _round_half_up(1.625, 2) == 1.63
    assert _round_half_up(7.05, 1) == 7.1
    assert _round_half_up(0.5, 0) == 1.0
    assert _round_half_up(2.5, 0) == 3.0
    # Verify across 1,000 fractional steps against JS formula
    for i in range(1000):
        val = i / 8.0
        for d in (0, 1, 2):
            scale = 10**d
            js_equiv = math.floor(val * scale + 0.5 + 1e-9) / scale
            assert _round_half_up(val, d) == pytest.approx(js_equiv, abs=1e-12)


def test_water_heat_adjustment_is_additive_not_doubled() -> None:
    cool = plan_household_supplies(days=14, adults=2, children=2, hazards=())
    hot = plan_household_supplies(days=14, adults=2, children=2, hazards=("extreme_heat",))
    assert cool["water"]["daily_water_gal"] == 4.0
    assert hot["water"]["daily_water_gal"] == 6.0
    assert hot["water"]["heat_gal_per_day"] == 2.0


def test_pet_dog_sizes_and_cat_water_math() -> None:
    small = plan_household_supplies(days=3, adults=1, dogs=1, dog_size="small")
    medium = plan_household_supplies(days=3, adults=1, dogs=1, dog_size="medium")
    large = plan_household_supplies(days=3, adults=1, dogs=1, dog_size="large")
    cat = plan_household_supplies(days=3, adults=1, cats=2)
    assert small["water"]["daily_water_gal"] == _round_half_up(1.0 + 15.0 / 128.0, 2)
    assert medium["water"]["daily_water_gal"] == _round_half_up(1.0 + 45.0 / 128.0, 2)
    assert large["water"]["daily_water_gal"] == 1.63  # 1.625 half-up
    assert cat["water"]["daily_water_gal"] == _round_half_up(1.0 + 20.0 / 128.0, 2)


def test_dry_staples_complete_6_component_unhcr_table2_basket() -> None:
    plan = plan_household_supplies(
        days=30,
        adults=2,
        children=0,
        dwelling="house",
        grid_down_capabilities=("gas_range",),
    )
    assert len(plan["stages"]) == 3
    staples = plan["food"]["dry_staples"]
    assert staples is not None
    # 2 adults => kcal_equiv = 2.0; staple_days = 27; total = 0.555 kg/ration-day (~2,125 kcal)
    assert staples["staple_days"] == 27
    assert staples["grains_kg"] == _round_half_up(27 * 2.0 * 0.400, 1)
    assert staples["pulses_kg"] == _round_half_up(27 * 2.0 * 0.060, 1)
    assert staples["blended_food_kg"] == _round_half_up(27 * 2.0 * 0.050, 1)
    assert staples["oil_kg"] == _round_half_up(27 * 2.0 * 0.025, 1)
    assert staples["sugar_kg"] == _round_half_up(27 * 2.0 * 0.015, 1)
    assert staples["salt_g"] == _round_half_up(27 * 2.0 * 0.005 * 1000.0, 0)
    assert staples["total_weight_lb"] == _round_half_up(27 * 2.0 * 0.555 * 2.20462, 1)
    # Verify NFPA 58 accurate cylinder limit in food warnings
    warnings_text = " ".join(plan["food"]["warnings"])
    assert "5.4 lb aggregate water capacity" in warnings_text
    assert "TWO (2) 1-lb propane cylinders" in warnings_text
    assert "20-lb BBQ tanks" in warnings_text
    assert "NYC bans indoor propane" in warnings_text


def test_apartment_wood_stove_not_safe_cooking_and_roundtrip_infant_feeding() -> None:
    plan = plan_household_supplies(
        days=30,
        adults=2,
        infants=0,
        infant_feeding="formula",
        dwelling="apartment",
        grid_down_capabilities=("wood_stove",),
    )
    assert plan["inputs"]["infant_feeding"] == "none"
    assert plan["food"]["has_safe_offgrid_cooking"] is False
    assert plan["food"]["dry_staples"] is None
    assert any("flue/chimney" in c.lower() for c in plan["conflicts"])
    # Round-tripping normalized inputs (including infant_feeding="none" with infants=0) must succeed
    roundtrip = run_prep_planner(plan["inputs"])
    assert roundtrip == plan

    # With gas_range ALSO present, has_safe_offgrid_cooking is True and apartment outdoor_stove
    # does NOT falsely say "defaults to no-cook"
    with_gas = plan_household_supplies(
        days=30,
        adults=2,
        dwelling="apartment",
        grid_down_capabilities=("gas_range", "outdoor_stove"),
    )
    assert with_gas["food"]["has_safe_offgrid_cooking"] is True
    assert any("open or enclosed" in c.lower() for c in with_gas["conflicts"])
    assert not any("defaults to no-cook" in c.lower() for c in with_gas["conflicts"])


def test_flooded_well_stop_condition_and_3day_private_well_consistency() -> None:
    plan_3d = plan_household_supplies(
        days=3,
        adults=2,
        dwelling="house",
        private_well=True,
        hazards=("hurricane_flood",),
        grid_down_capabilities=("generator",),
    )
    serialized = json.dumps(plan_3d, allow_nan=False)
    assert "full 14-day stored reserve is mandatory" not in serialized.lower()
    assert "Your 3-day store covers 3 days" in serialized
    assert "starting-surge capacity and transfer wiring" in serialized
    assert "DO NOT DRINK from a flooded private well" in serialized
    assert "shock-chlorinated, and lab-tested safe (EPA)" in serialized
    assert "absolute pore size <= 1 micron" in serialized
    assert "specifically for cyst reduction/removal" in serialized
    assert "cloth prefiltering does NOT remove cysts" in serialized
    assert any(
        s["id"] == "flooded_well_contamination" and s["severity"] == "critical"
        for s in plan_3d["shortfalls_and_deadlines"]
    )


def test_infant_formula_day14_deadline_cronobacter_and_sids_safe_cold() -> None:
    plan = plan_household_supplies(
        days=30,
        adults=2,
        infants=1,
        infant_feeding="formula",
        dwelling="house",
        hazards=("extreme_cold",),
        grid_down_capabilities=(),
    )
    shortfalls = plan["shortfalls_and_deadlines"]
    assert any(
        s["id"] == "infant_formula_day_14" and s["severity"] == "critical" and s["deadline"] == "Day 14"
        for s in shortfalls
    )
    assert any(
        s["id"] == "extreme_cold_no_heat" and s["severity"] == "critical" for s in shortfalls
    )

    infant_mod = plan["food"]["infant_feeding_module"]
    assert infant_mod is not None
    assert infant_mod["formula_covered_days"] == 14
    assert infant_mod["uncovered_formula_days"] == 16
    infant_text = json.dumps(infant_mod)
    assert "70 C (158 F)" in infant_text
    assert "2 hours unrefrigerated" in infant_text
    assert "1 hour once feeding starts" in infant_text
    assert "under 3-6 months" in infant_text

    # Extreme cold: sleeping bags sized ONLY for eaters (2 adults), NOT total_people (3)
    cold_mod = next(
        m for m in plan["hazards_and_power"]["hazard_modules"] if m["hazard"] == "extreme_cold"
    )
    cold_items = cold_mod["items"]
    assert cold_items[0]["quantity"].startswith("2x cold-rated sleeping bags")
    assert any("wearable infant sleep sack" in i["quantity"].lower() for i in cold_items)
    assert any("no loose blankets" in i["notes"].lower() for i in cold_items)
    assert any("0 c (32 f)" in i["notes"].lower() for i in cold_items)

    # Sanitation includes two-bucket toilet AND infant diapers with resupply beyond Day 14
    san_text = json.dumps(plan["sanitation"])
    assert "Card B1" in san_text
    assert "diapers" in san_text.lower()
    assert "16 days beyond Day 14" in san_text


def test_wildfire_smoke_zero_power_and_children_only_zero_adult_n95() -> None:
    # Children-only household with smoke & zero backup power
    plan = plan_household_supplies(
        days=14,
        adults=0,
        children=2,
        dwelling="apartment",
        hazards=("wildfire_smoke",),
        grid_down_capabilities=(),
    )
    smoke_mod = next(
        m for m in plan["hazards_and_power"]["hazard_modules"] if m["hazard"] == "wildfire_smoke"
    )
    assert smoke_mod["items"][0]["quantity"].startswith("0x adult respirators")
    assert any(
        s["id"] == "wildfire_smoke_zero_power" and s["severity"] == "critical"
        for s in plan["shortfalls_and_deadlines"]
    )


def test_extreme_heat_vulnerable_relocation_without_smoke() -> None:
    plan = plan_household_supplies(
        days=14,
        adults=2,
        infants=1,
        infant_feeding="breastfed",
        pregnant_or_nursing=1,
        dwelling="house",
        hazards=("extreme_heat",),
    )
    assert any(
        s["id"] == "extreme_heat_vulnerable_relocation" and s["severity"] == "critical"
        for s in plan["shortfalls_and_deadlines"]
    )


def test_medical_continuity_zero_backup_vs_battery_and_stage_specificity() -> None:
    no_power = plan_household_supplies(
        days=14,
        adults=1,
        children=1,
        dwelling="house",
        hazards=("extreme_heat",),
        grid_down_capabilities=(),
        medical_needs=("powered_medical_device", "refrigerated_meds", "severe_allergies_asthma"),
    )
    shortfalls = no_power["shortfalls_and_deadlines"]
    assert any(
        s["id"] == "powered_medical_device_zero_backup"
        and s["severity"] == "critical"
        and s["deadline"] == "Hour 0 (Immediate)"
        for s in shortfalls
    )
    assert any(
        s["id"] == "refrigerated_meds_cold_chain" and s["severity"] == "critical"
        for s in shortfalls
    )
    med_text = json.dumps(no_power["first_aid"]["tier3_household_modules"])
    assert "0.15 mg vs 0.3 mg" in med_text
    assert "electric nebulizer" in med_text
    assert "biologics" in med_text
    assert "24-48 hours" in med_text
    assert "12 V DC" not in med_text

    # Stage checklists MUST NOT mention insulin when refrigerated_meds is NOT selected
    asthma_only = plan_household_supplies(
        days=14,
        adults=2,
        medical_needs=("severe_allergies_asthma",),
    )
    stages_text = json.dumps(asthma_only["stages"]).lower()
    assert "epinephrine" in stages_text
    assert "insulin" not in stages_text
    # Stage 2 food wording must be incremental (11 additional days, Days 4-14)
    stage2_actions = " ".join(asthma_only["stages"][1]["actions"])
    assert "11 additional days (Days 4-14)" in stage2_actions


def test_gas_range_earthquake_and_house_generator_cooking_warnings() -> None:
    eq_gas = plan_household_supplies(
        days=30,
        adults=2,
        dwelling="house",
        hazards=("earthquake",),
        grid_down_capabilities=("gas_range",),
    )
    assert any("rupture gas supply lines" in w for w in eq_gas["food"]["warnings"])

    gen_only = plan_household_supplies(
        days=14,
        adults=2,
        dwelling="house",
        grid_down_capabilities=("generator",),
    )
    assert any("electric hot plate or kettle" in w for w in gen_only["food"]["warnings"])


def test_heavy_daily_water_haul_shortfall() -> None:
    plan = plan_household_supplies(
        days=30,
        adults=3,
        children=1,
        dwelling="house",
        grid_down_capabilities=("gas_range",),
    )
    # 4 eaters * 15 L = 60 L/day ~= 132.3 lb/day > 60 lb/day
    assert any(
        s["id"] == "heavy_daily_water_haul" and "132.3 lb/day" in s["title"]
        for s in plan["shortfalls_and_deadlines"]
    )


def test_honest_provenance_classification() -> None:
    plan = plan_household_supplies(
        days=60,
        adults=2,
        dogs=1,
        dog_size="large",
        dwelling="house",
        private_well=True,
        hazards=("extreme_cold", "extreme_heat"),
        grid_down_capabilities=("portable_battery", "wood_stove"),
    )
    items = _collect_provenance_items(plan)
    by_label = {item["label"]: item for item in items}

    # Derived household totals MUST be arithmetic
    assert by_label["Stored ready water reserve (14 days, capped at 14 days)"]["basis"] == "arithmetic"
    assert by_label["Daily household energy target (ages 1+)"]["basis"] == "arithmetic"
    assert (
        by_label["Total dry staple mass (~2,113-2,125 kcal per 0.555 kg ration-day)"]["basis"]
        == "arithmetic"
    )

    # Stormlamp planning estimates MUST be judgment
    assert by_label["Extreme heat additive drinking water"]["basis"] == "judgment"
    assert by_label["Pet drinking water"]["basis"] == "judgment"
    assert by_label["No-cook ready-to-eat basket (3 days)"]["basis"] == "judgment"
    assert by_label["Micronutrient companion (vitamin C & A)"]["basis"] == "judgment"

    # Genuine agency baselines remain authority
    assert by_label["Water filtration & disinfection kit"]["basis"] == "authority"
    assert by_label["Battery-powered carbon monoxide (CO) alarms"]["basis"] == "authority"

    # Provenance must not be inflated to mostly authority
    authority_count = sum(1 for i in items if i["basis"] == "authority")
    assert authority_count < len(items) * 0.5


def test_tourniquet_scaling_and_non_linear_first_aid_consumables() -> None:
    small_hh = plan_household_supplies(days=14, adults=2, children=1)
    large_hh = plan_household_supplies(days=90, adults=3, children=1)
    assert small_hh["first_aid"]["tier1_bleeding_control"][0]["quantity"] == "1x"
    assert large_hh["first_aid"]["tier1_bleeding_control"][0]["quantity"] == "2x"
    dressings_90d = large_hh["first_aid"]["tier2_everyday_medical"][0]
    assert dressings_90d["basis"] == "judgment"
    assert "90x" not in dressings_90d["quantity"]


def test_tool_schema_contract() -> None:
    assert PREP_PLANNER_TOOL_SCHEMA["name"] == "plan_household_supplies"
    schema = PREP_PLANNER_TOOL_SCHEMA["inputSchema"]
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    props = schema["properties"]
    assert tuple(props["days"]["enum"]) == ALLOWED_DURATIONS
    assert tuple(props["infant_feeding"]["enum"]) == ALLOWED_INFANT_FEEDING
    assert tuple(props["dog_size"]["enum"]) == ALLOWED_DOG_SIZES
    assert tuple(props["dwelling"]["enum"]) == ALLOWED_DWELLINGS
    assert tuple(props["hazards"]["items"]["enum"]) == ALLOWED_HAZARDS
    assert tuple(props["grid_down_capabilities"]["items"]["enum"]) == ALLOWED_GRID_DOWN
    assert tuple(props["medical_needs"]["items"]["enum"]) == ALLOWED_MEDICAL_NEEDS


# ---------------------------------------------------------------------------
# Strict Input Validation Tests
# ---------------------------------------------------------------------------


def test_validation_rejects_zero_people() -> None:
    with pytest.raises(ValueError, match="at least 1 person"):
        plan_household_supplies(adults=0, children=0, infants=0)


def test_validation_rejects_infant_only_household() -> None:
    with pytest.raises(ValueError, match="requires at least 1 adult caregiver"):
        plan_household_supplies(adults=0, children=0, infants=1)
    with pytest.raises(ValueError, match="requires at least 1 adult caregiver"):
        plan_household_supplies(adults=0, children=0, infants=2, infant_feeding="formula")
    with pytest.raises(ValueError, match="requires at least 1 adult caregiver"):
        plan_household_supplies(adults=0, children=1, infants=1, infant_feeding="formula")


def test_validation_rejects_pregnant_exceeding_adults() -> None:
    with pytest.raises(ValueError, match="pregnant_or_nursing"):
        plan_household_supplies(adults=1, pregnant_or_nursing=2)
    with pytest.raises(ValueError, match="pregnant_or_nursing"):
        plan_household_supplies(adults=0, children=1, pregnant_or_nursing=1)


@pytest.mark.parametrize(
    "bad_days",
    [0, -3, 7, 15, 365, 14.5, math.nan, math.inf, -math.inf, True, False, "14", None],
)
def test_validation_rejects_invalid_durations(bad_days: Any) -> None:
    with pytest.raises(ValueError, match="days"):
        plan_household_supplies(days=bad_days)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"adults": True},
        {"children": False},
        {"infants": True},
        {"pregnant_or_nursing": True},
        {"dogs": True},
        {"cats": False},
        {"adults": -1},
        {"adults": 21},
        {"children": 21},
        {"infants": 11},
        {"dogs": 11},
        {"cats": 11},
        {"adults": 1.5},
        {"adults": math.nan},
        {"adults": math.inf},
    ],
)
def test_validation_rejects_bad_counts_and_bools_as_ints(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        plan_household_supplies(**kwargs)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"private_well": 1},
        {"private_well": "true"},
        {"private_well": None},
        {"dwelling": "cabin"},
        {"dog_size": "giant"},
        {"infants": 1, "infant_feeding": "none"},
        {"infants": 1, "infant_feeding": "cows_milk"},
        {"infants": 0, "infant_feeding": "invalid_mode"},
        {"hazards": ["tornado"]},
        {"hazards": "earthquake"},
        {"grid_down_capabilities": ["nuclear_reactor"]},
        {"grid_down_capabilities": "gas_range"},
        {"medical_needs": ["unknown_flag"]},
        {"medical_needs": "daily_rx_meds"},
    ],
)
def test_validation_rejects_invalid_enums_and_types(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        plan_household_supplies(**kwargs)


def test_dispatcher_rejects_unknown_keys_and_non_dict() -> None:
    assert run_prep_planner(None)["tool"] == "plan_household_supplies"
    with pytest.raises(ValueError, match="Unknown parameter"):
        run_prep_planner({"days": 14, "bogus_key": 123})
    with pytest.raises(ValueError, match="dict"):
        run_prep_planner(["not", "a", "dict"])  # type: ignore[arg-type]


def test_provenance_item_helper_rejects_invalid_basis_or_empty_source() -> None:
    with pytest.raises(ValueError, match="basis"):
        _item("Water", "1 gal", basis="guesswork", source="FEMA")
    with pytest.raises(ValueError, match="source"):
        _item("Water", "1 gal", basis="authority", source="   ")


def test_3day_formula_has_cronobacter_discard_and_unconditional_safe_sleep() -> None:
    plan = plan_household_supplies(
        days=3,
        adults=2,
        infants=1,
        infant_feeding="formula",
        dwelling="house",
    )
    infant_mod = plan["food"]["infant_feeding_module"]
    assert infant_mod is not None
    joined_rules = " ".join(infant_mod["mandatory_rules"]).lower()
    joined_items = " ".join(i["notes"] for i in infant_mod["items"]).lower()
    assert "70 c" in joined_items and "2 hours" in joined_items and "1 hour" in joined_items
    assert "70 c" in joined_rules and "2 hours" in joined_rules and "1 hour" in joined_rules
    assert "wearable sleep sack" in joined_rules
    assert "no loose blankets" in joined_rules


def test_critical_24h_cold_chain_beats_day14_shortfall_in_verdict() -> None:
    plan = plan_household_supplies(
        days=30,
        adults=2,
        infants=1,
        infant_feeding="formula",
        dwelling="house",
        grid_down_capabilities=("gas_range",),
        medical_needs=("refrigerated_meds",),
    )
    assert plan["viability_tier"] == "not_viable"
    critical = [s for s in plan["shortfalls_and_deadlines"] if s["severity"] == "critical"]
    assert critical[0]["id"] == "refrigerated_meds_cold_chain"
    assert critical[0]["hours_until_cliff"] == 24
    assert "24-48 h" in plan["viability_verdict"]


def test_bleach_vs_boiling_crypto_and_cooking_dependency_warnings() -> None:
    plan = plan_household_supplies(
        days=30,
        adults=2,
        dwelling="house",
        hazards=("earthquake", "wildfire_smoke"),
        grid_down_capabilities=("gas_range", "outdoor_stove", "portable_battery"),
    )
    serialized = json.dumps(plan).lower()
    assert "rolling boil" in serialized
    assert "bleach alone does not reliably kill cryptosporidium" in serialized
    assert "alternate known-safe water source" in serialized
    shortfall_ids = {s["id"]: s for s in plan["shortfalls_and_deadlines"]}
    assert shortfall_ids["outdoor_stove_smoke_dependency"]["severity"] == "warning"
    assert shortfall_ids["gas_range_earthquake_dependency"]["severity"] == "warning"
    assert plan["viability_tier"] == "verify_and_resupply"


def test_cli_agent_rejects_malformed_tool_arguments() -> None:
    from stormlamp.config import load_settings
    from stormlamp.llm_client import ClinicalLLMClient, CompletionResponse, ModelSafetyReport

    client = ClinicalLLMClient(load_settings())
    captured_tool_msgs: list[str] = []
    call_count = 0

    def fake_models() -> tuple[list[dict[str, Any]], ModelSafetyReport]:
        return (
            [{"id": "test-model"}],
            ModelSafetyReport(
                selected_model="test-model",
                available_models=["test-model"],
                passed=True,
                warnings=[],
            ),
        )

    def fake_chat(
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        stream: bool = True,
    ) -> CompletionResponse:
        nonlocal call_count
        _ = (model, tools, stream)
        call_count += 1
        if call_count == 1:
            return CompletionResponse(
                model="test-model",
                content="",
                raw_content="",
                reasoning_content="",
                ttft_seconds=0.01,
                total_seconds=0.01,
                tool_calls=[
                    {
                        "id": "call_bad_json",
                        "type": "function",
                        "function": {
                            "name": "plan_household_supplies",
                            "arguments": "{not valid json",
                        },
                    },
                    {
                        "id": "call_bad_list",
                        "type": "function",
                        "function": {
                            "name": "plan_household_supplies",
                            "arguments": "[1, 2, 3]",
                        },
                    },
                ],
                finish_reason="tool_calls",
            )
        for m in messages:
            if m.get("role") == "tool":
                captured_tool_msgs.append(str(m.get("content") or ""))
        return CompletionResponse(
            model="test-model",
            content="Handled errors.",
            raw_content="Handled errors.",
            reasoning_content="",
            ttft_seconds=0.01,
            total_seconds=0.01,
            tool_calls=[],
            finish_reason="stop",
        )

    client.list_upstream_models = fake_models  # type: ignore[method-assign]
    client.chat_completion = fake_chat  # type: ignore[method-assign]
    try:
        res = client.answer_grounded_query(
            "Plan supplies",
            searcher=None,  # type: ignore[arg-type]
            cards=[],
        )
    finally:
        client.close()
    assert res.answer == "Handled errors."
    assert len(captured_tool_msgs) == 2
    assert captured_tool_msgs[0].startswith("Tool error: arguments must be valid JSON")
    assert captured_tool_msgs[1] == "Tool error: arguments must be a JSON object."
