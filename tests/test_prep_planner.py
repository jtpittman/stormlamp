"""Unit tests for the offline Household Supply Planner (stormlamp.prep_planner)."""

from __future__ import annotations

import json

import pytest

from stormlamp.prep_planner import (
    PREP_PLANNER_TOOL_SCHEMA,
    plan_household_supplies,
    run_prep_planner,
)


def test_default_14_day_house_plan() -> None:
    plan = plan_household_supplies()
    assert plan["tool"] == "plan_household_supplies"
    assert plan["inputs"]["days"] == 14
    assert plan["inputs"]["adults"] == 2
    assert plan["inputs"]["dwelling"] == "house"

    water = plan["water"]
    assert water["days"] == 14
    assert water["daily_gal"] == 2.0
    assert water["total_gal"] == 28.0
    assert water["total_weight_lb"] == 233.5

    food = plan["food"]
    assert food["daily_kcal"] == 4200
    assert food["food_mode"] == "no_cook"
    assert food["no_cook_days"] == 14
    assert food["staple_days"] == 0
    assert food["total_weight_lb"] == 62.4
    assert all(item["ready"] for item in food["groceries"])
    assert food["days_without_cooking"] == food["days_covered"] == 14

    assert plan["safety_notes"] == []
    json.dumps(plan, allow_nan=False)


@pytest.mark.parametrize("mode", ["mix", "no_cook"])
def test_canned_food_uses_a_meal_example_instead_of_converting_total_weight(mode: str) -> None:
    plan = plan_household_supplies(days=180, adults=2, food_mode=mode)
    item = next(i for i in plan["food"]["items"] if i["id"] == "can_opener")
    assert "15 oz (425 g) can of beans" in item["note"]
    assert "¾ cup each" in item["note"]
    assert "cans/pouches" not in item["note"]
    assert "regular cans by size and count" in plan["ai_refinement_prompt"]


def test_uncapped_water_and_food_for_30_and_90_days() -> None:
    plan_30 = plan_household_supplies(days=30, adults=2, dwelling="apartment")
    assert plan_30["water"]["days"] == 30
    assert plan_30["water"]["total_gal"] == 60.0
    assert plan_30["water"]["total_weight_lb"] == 500.4
    assert any("Weight reality check" in note for note in plan_30["water"]["notes"])
    assert plan_30["food"]["no_cook_days"] == 19
    assert plan_30["food"]["no_cook_weight_lb"] == 82
    assert any("Cooking note" in note for note in plan_30["food"]["notes"])

    plan_90 = plan_household_supplies(
        days=90,
        adults=2,
        children=1,
        dwelling="house",
        grid_down_capabilities=["wood_stove"],
    )
    assert plan_90["water"]["total_gal"] == 270.0
    assert any("55-gal" in note for note in plan_90["water"]["notes"])
    assert plan_90["food"]["food_mode"] == "mix"
    assert plan_90["food"]["no_cook_days"] == 39
    assert plan_90["food"]["staple_days"] == 51
    assert plan_90["food"]["dry_staples"] is not None
    assert plan_90["food"]["dry_staples"]["grains_lb"] > 0


def test_custom_days_and_food_mode_overrides() -> None:
    plan_7 = plan_household_supplies(days=7, adults=1, food_mode="mix", no_cook_days=3)
    assert plan_7["water"]["total_gal"] == 7.0
    assert plan_7["food"]["food_mode"] == "mix"
    assert plan_7["food"]["no_cook_days"] == 3
    assert plan_7["food"]["staple_days"] == 4
    assert any("Cooking note" in n for n in plan_7["food"]["notes"])

    plan_1 = plan_household_supplies(days=1, adults=2, food_mode="mix")
    assert plan_1["water"]["total_gal"] == 2.0
    assert plan_1["food"]["no_cook_days"] == 1
    assert plan_1["food"]["staple_days"] == 0
    assert not any(i["id"] == "backup_toilet" for i in plan_1["sanitation"]["items"])

    plan_730 = plan_household_supplies(days=730, adults=1, food_mode="no_cook")
    assert plan_730["water"]["total_gal"] == 730.0
    assert plan_730["food"]["no_cook_days"] == 730

    plan = plan_household_supplies(days=400, medical_needs=["daily_rx_meds"])
    medicine = next(item for item in plan["health"]["items"] if item["id"] == "daily_rx")
    assert medicine["title"] == "Check whether the medicine we have will last 400 days."
    assert not medicine["quantity"]


@pytest.mark.parametrize(("days", "ready"), [(1, 1), (14, 14), (30, 19), (90, 39), (180, 68), (730, 247)])
def test_starter_groceries_cover_both_goals_independently_of_gear(days: int, ready: int) -> None:
    plan = plan_household_supplies(days=days)["food"]
    with_stove = plan_household_supplies(days=days, grid_down_capabilities=["gas_range"])["food"]
    assert plan["groceries"] == with_stove["groceries"]
    assert plan["no_cook_days"] == ready
    assert plan["staple_days"] == days - ready
    assert plan["total_kcal"] == sum(row["plan"] * row["kcal"] for row in plan["groceries"])
    assert plan["ready_kcal"] == sum(
        row["plan"] * row["kcal"] for row in plan["groceries"] if row["ready"]
    )
    assert plan["days_covered"] >= days
    assert plan["days_without_cooking"] >= ready
    assert plan["total_kcal"] < (days + 1) * plan["daily_kcal"]
    assert all(isinstance(row["plan"], int) and row["plan"] > 0 for row in plan["groceries"])
    assert not any("Cooking note" in note for note in with_stove["notes"])


def test_no_cook_days_are_an_adjustable_part_of_the_total() -> None:
    groceries = plan_household_supplies(days=180)["food"]["groceries"]
    rice = next(row for row in groceries if row["id"] == "rice")
    assert (rice["plan"], rice["size"], rice["unit"]) == (6, "20 lb", "bag")
    for target in [0, 60, 180]:
        plan = run_prep_planner({"days": 180, "no_cook_days": target})["food"]
        assert plan["days_covered"] == 180
        assert plan["days_without_cooking"] == target
        assert plan["staple_days"] == 180 - target


def test_additive_water_factors_heat_pregnancy_infant_pets() -> None:
    base = plan_household_supplies(days=10, adults=2, children=1)
    assert base["water"]["daily_gal"] == 3.0

    hot = plan_household_supplies(
        days=10,
        adults=2,
        children=1,
        pregnant_or_nursing=1,
        infants=1,
        infant_feeding="formula",
        dogs=1,
        dog_size="large",
        cats=2,
        conditions=["extreme_heat"],
    )
    # 3.0 base + 1.5 heat + 0.25 preg + 0.35 formula + (80 + 20)/128 pets = 5.88 gal/day
    assert hot["water"]["daily_gal"] == 5.88
    assert hot["water"]["total_gal"] == 58.8
    assert hot["food"]["daily_kcal"] == 2 * 2100 + 1500 + 400
    assert any(i["id"] == "infant_formula" for i in hot["food"]["items"])
    assert any(i["id"] == "pet_food" for i in hot["food"]["items"])
    assert any(i["id"] == "diapers" for i in hot["sanitation"]["items"])
    assert any(i["id"] == "pet_waste" for i in hot["sanitation"]["items"])


def test_practical_water_savers_and_household_medical_scope() -> None:
    plan = plan_household_supplies(
        days=14,
        adults=2,
        medical_needs=["daily_rx_meds", "refrigerated_meds", "powered_medical_device"],
        conditions=["air_bio"],
    )
    san_ids = {i["id"] for i in plan["sanitation"]["items"]}
    assert {"paper_plates", "sanitizer_wipes", "tp_bags", "backup_toilet"} <= san_ids

    health_ids = {i["id"] for i in plan["health"]["items"]}
    assert {
        "n95_masks",
        "otc_meds",
        "wound_care",
        "ors",
        "daily_rx",
        "refrig_meds",
        "powered_med",
    } <= health_ids

    # No tactical trauma / decompression needle / fish-antibiotic / failed-RCT gadget copy
    health_blob = json.dumps(plan["health"]).lower()
    assert "tourniquet" not in health_blob
    assert "decompression" not in health_blob
    assert "fish antibiotics" not in health_blob
    assert "oximeter" not in health_blob
    assert "goggles" not in health_blob
    assert "elastomeric" in health_blob

    power_blob = json.dumps(plan["power"]).lower()
    assert "low-watt hepa" in power_blob

    san_blob = json.dumps(plan["sanitation"]).lower()
    assert "norovirus" in san_blob and "bleach" in san_blob


def test_calm_safety_notes_for_co_and_cold() -> None:
    plan = plan_household_supplies(
        days=30,
        adults=2,
        dwelling="apartment",
        grid_down_capabilities=["outdoor_stove", "generator"],
        conditions=["extreme_cold"],
    )
    notes_text = " ".join(plan["safety_notes"]).lower()
    assert "20 ft" in notes_text
    assert "garage" in notes_text
    assert "balcony" in notes_text
    assert "gas oven" in notes_text
    # Safety notes inform without zeroing out food or capping water
    assert plan["water"]["total_gal"] == 60.0
    assert plan["food"]["staple_days"] == 11


@pytest.mark.parametrize(
    "kwargs",
    [
        {"days": 0},
        {"days": 731},
        {"days": True},
        {"adults": 0, "children": 0, "infants": 0},
        {"adults": 0, "infants": 1},
        {"adults": 1, "pregnant_or_nursing": 2},
        {"adults": True},
        {"dwelling": "castle"},
        {"food_mode": "raw"},
        {"no_cook_days": -1},
        {"no_cook_days": 15},
        {"no_cook_days": True},
        {"no_cook_days": 2.5},
        {"food_mode": "no_cook", "no_cook_days": 0},
        {"conditions": ["aliens"]},
        {"grid_down_capabilities": ["nuclear_reactor"]},
        {"medical_needs": ["unknown"]},
        {"private_well": "yes"},
    ],
)
def test_validation_rejects_invalid_inputs(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        plan_household_supplies(**kwargs)  # type: ignore[arg-type]


def test_run_prep_planner_dispatcher_and_schema() -> None:
    assert run_prep_planner(None)["inputs"]["days"] == 14
    with pytest.raises(ValueError, match="Unknown parameter"):
        run_prep_planner({"days": 14, "bogus": 1})
    with pytest.raises(ValueError, match="dict"):
        run_prep_planner(["not", "a", "dict"])  # type: ignore[arg-type]

    assert PREP_PLANNER_TOOL_SCHEMA["name"] == "plan_household_supplies"
    props = PREP_PLANNER_TOOL_SCHEMA["inputSchema"]["properties"]
    assert props["days"]["minimum"] == 1
    assert props["days"]["maximum"] == 730
    assert "conditions" in props
    assert "food_mode" in props
