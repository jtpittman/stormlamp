"""Offline household supply planner (water, food, sanitation, health, power).

Pure-Python, zero-network, zero-LLM planner that translates household counts,
duration (1-730 days), dwelling, optional off-grid gear, medical needs, and
conditions into honest, uncapped supply quantities and practical shopping/packing
checklists backed by FEMA/Red Cross, USDA/WHO, EPA, and CDC guidance.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

# ---------------------------------------------------------------------------
# Constants & allowed enums
# ---------------------------------------------------------------------------

PRESET_DURATIONS: tuple[int, ...] = (3, 14, 30, 60, 90)
MIN_DAYS: int = 1
MAX_DAYS: int = 730

ALLOWED_INFANT_FEEDING: tuple[str, ...] = ("breastfed", "formula", "mixed")
ALLOWED_DOG_SIZES: tuple[str, ...] = ("small", "medium", "large")
ALLOWED_DWELLINGS: tuple[str, ...] = ("house", "apartment")
ALLOWED_FOOD_MODES: tuple[str, ...] = ("auto", "mix", "no_cook")
ALLOWED_GRID_DOWN: tuple[str, ...] = (
    "gas_range",
    "outdoor_stove",
    "wood_stove",
    "battery_solar",
    "generator",
)
ALLOWED_MEDICAL_NEEDS: tuple[str, ...] = (
    "daily_rx_meds",
    "refrigerated_meds",
    "powered_medical_device",
)
ALLOWED_CONDITIONS: tuple[str, ...] = (
    "extreme_cold",
    "extreme_heat",
    "air_bio",
)

DOG_WEIGHT_LB: dict[str, float] = {
    "small": 15.0,
    "medium": 45.0,
    "large": 80.0,
}
CAT_WEIGHT_LB: float = 10.0

LITERS_PER_US_GALLON: float = 3.785411784
WATER_LB_PER_US_GALLON: float = 8.34
LB_PER_KG: float = 2.20462

_ALLOWED_PARAM_KEYS: frozenset[str] = frozenset(
    {
        "days",
        "adults",
        "children",
        "infants",
        "infant_feeding",
        "pregnant_or_nursing",
        "dogs",
        "dog_size",
        "cats",
        "dwelling",
        "private_well",
        "food_mode",
        "grid_down_capabilities",
        "medical_needs",
        "conditions",
    }
)


# ---------------------------------------------------------------------------
# Validation & rounding helpers
# ---------------------------------------------------------------------------


def _round_half_up(value: float, decimals: int = 0) -> float:
    """Round using Decimal ROUND_HALF_UP for deterministic cross-runtime parity."""
    quant = Decimal("1") if decimals <= 0 else Decimal(f"1e-{decimals}")
    cleaned = Decimal(str(round(float(value), 10)))
    return float(cleaned.quantize(quant, rounding=ROUND_HALF_UP))


def _require_int_range(value: Any, name: str, *, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{name} must be an integer (got {type(value).__name__})")
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ValueError(f"{name} must be an integer (got {value})")
        ival = int(value)
    else:
        ival = value
    if not (lo <= ival <= hi):
        raise ValueError(f"{name} must be an integer between {lo} and {hi} (got {ival})")
    return ival


def _require_bool(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean (got {type(value).__name__})")
    return value


def _require_enum(value: Any, allowed: tuple[str, ...], name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string; allowed values: {', '.join(allowed)}")
    norm = value.strip().lower()
    if norm not in allowed:
        raise ValueError(f"Unsupported {name} '{value}'. Allowed values: {', '.join(allowed)}")
    return norm


def _require_enum_set(
    values: Any,
    allowed: tuple[str, ...],
    name: str,
) -> tuple[str, ...]:
    if isinstance(values, str | bytes) or not isinstance(values, list | tuple):
        raise ValueError(
            f"{name} must be a list or tuple of strings; allowed values: {', '.join(allowed)}"
        )
    seen: set[str] = set()
    for raw in values:
        seen.add(_require_enum(raw, allowed, name))
    return tuple(val for val in allowed if val in seen)


def _item(item_id: str, title: str, quantity: str, note: str = "") -> dict[str, str]:
    return {
        "id": item_id,
        "title": title,
        "quantity": quantity,
        "note": note,
    }


def _validate_finite_outputs(payload: dict[str, Any]) -> dict[str, Any]:
    def _check(obj: Any, path: str) -> None:
        if isinstance(obj, bool) or obj is None or isinstance(obj, str | int):
            return
        if isinstance(obj, float):
            if not math.isfinite(obj):
                raise ValueError(f"Prep planner produced non-finite output at '{path}': {obj}")
            return
        if isinstance(obj, dict):
            for k, v in obj.items():
                _check(v, f"{path}.{k}")
            return
        if isinstance(obj, list | tuple):
            for idx, elem in enumerate(obj):
                _check(elem, f"{path}[{idx}]")

    _check(payload, "payload")
    return payload


def _water_container_hint(total_gal: float, dwelling: str) -> str:
    jugs_7 = math.ceil(total_gal / 7.0)
    jugs_1 = math.ceil(total_gal)
    drums_55 = math.ceil(total_gal / 55.0)
    if total_gal >= 45.0 and dwelling != "apartment":
        drum_word = "drum" if drums_55 == 1 else "drums"
        return f"~{drums_55}x 55-gal {drum_word} (or ~{jugs_7}x 7-gal Aquatainers)"
    if total_gal >= 30.0 and dwelling == "apartment":
        return (
            f"~{jugs_7}x 7-gal Aquatainers or {jugs_1}x 1-gal jugs "
            "(or store 1-2 weeks + bathtub bladder / filter)"
        )
    return f"~{jugs_7}x 7-gal Aquatainers or {jugs_1}x 1-gal jugs"


# ---------------------------------------------------------------------------
# Core Planner
# ---------------------------------------------------------------------------


def plan_household_supplies(
    *,
    days: int = 14,
    adults: int = 2,
    children: int = 0,
    infants: int = 0,
    infant_feeding: str = "breastfed",
    pregnant_or_nursing: int = 0,
    dogs: int = 0,
    dog_size: str = "medium",
    cats: int = 0,
    dwelling: str = "house",
    private_well: bool = False,
    food_mode: str = "auto",
    grid_down_capabilities: Sequence[str] = (),
    medical_needs: Sequence[str] = (),
    conditions: Sequence[str] = (),
) -> dict[str, Any]:
    """Compute an honest, uncapped offline household supply plan."""
    # --- 1. Validate inputs ---
    v_days = _require_int_range(days, "days", lo=MIN_DAYS, hi=MAX_DAYS)
    v_adults = _require_int_range(adults, "adults", lo=0, hi=20)
    v_children = _require_int_range(children, "children", lo=0, hi=20)
    v_infants = _require_int_range(infants, "infants", lo=0, hi=10)
    if v_adults + v_children + v_infants < 1:
        raise ValueError(
            "Household must include at least 1 person (adults + children + infants >= 1)."
        )
    if v_infants > 0 and v_adults == 0:
        raise ValueError("A household with infants requires at least 1 adult caregiver (adults >= 1).")

    v_pregnant = _require_int_range(
        pregnant_or_nursing, "pregnant_or_nursing", lo=0, hi=v_adults
    )

    if v_infants == 0:
        if isinstance(infant_feeding, str) and infant_feeding.strip().lower() == "none":
            v_infant_feeding = "none"
        else:
            _require_enum(infant_feeding, ALLOWED_INFANT_FEEDING, "infant_feeding")
            v_infant_feeding = "none"
    else:
        v_infant_feeding = _require_enum(infant_feeding, ALLOWED_INFANT_FEEDING, "infant_feeding")

    v_dogs = _require_int_range(dogs, "dogs", lo=0, hi=10)
    v_dog_size = _require_enum(dog_size, ALLOWED_DOG_SIZES, "dog_size")
    v_cats = _require_int_range(cats, "cats", lo=0, hi=10)
    v_dwelling = _require_enum(dwelling, ALLOWED_DWELLINGS, "dwelling")
    v_private_well = _require_bool(private_well, "private_well")
    v_food_mode = _require_enum(food_mode, ALLOWED_FOOD_MODES, "food_mode")
    v_gear = _require_enum_set(grid_down_capabilities, ALLOWED_GRID_DOWN, "grid_down_capabilities")
    v_meds = _require_enum_set(medical_needs, ALLOWED_MEDICAL_NEEDS, "medical_needs")
    v_conds = _require_enum_set(conditions, ALLOWED_CONDITIONS, "conditions")

    gear_set = set(v_gear)
    med_set = set(v_meds)
    cond_set = set(v_conds)

    total_people = v_adults + v_children + v_infants
    total_pets = v_dogs + v_cats
    eaters = v_adults + v_children
    has_cooking_gear = bool(gear_set & {"gas_range", "outdoor_stove", "wood_stove"})

    safety_notes: list[str] = []

    # --- 2. Water (uncapped full duration) ---
    base_gal_per_day = eaters * 1.0
    heat_gal_per_day = (eaters * 0.5) if "extreme_heat" in cond_set else 0.0
    preg_gal_per_day = v_pregnant * 0.25
    formula_gal_per_day = (
        v_infants * 0.35 if (v_infants > 0 and v_infant_feeding in ("formula", "mixed")) else 0.0
    )
    pet_lbs = v_dogs * DOG_WEIGHT_LB[v_dog_size] + v_cats * CAT_WEIGHT_LB
    pet_gal_per_day = pet_lbs / 128.0

    daily_water_gal = _round_half_up(
        base_gal_per_day
        + heat_gal_per_day
        + preg_gal_per_day
        + formula_gal_per_day
        + pet_gal_per_day,
        2,
    )
    daily_water_liters = _round_half_up(daily_water_gal * LITERS_PER_US_GALLON, 1)

    total_water_gal = _round_half_up(daily_water_gal * v_days, 1)
    total_water_liters = _round_half_up(total_water_gal * LITERS_PER_US_GALLON, 1)
    total_water_weight_lb = _round_half_up(total_water_gal * WATER_LB_PER_US_GALLON, 1)
    total_water_weight_kg = _round_half_up(total_water_weight_lb / LB_PER_KG, 1)

    water_notes: list[str] = []
    if v_dwelling == "apartment" and total_water_weight_lb > 120.0:
        water_notes.append(
            f"Weight reality check: {total_water_gal:g} gal of water weighs "
            f"~{total_water_weight_lb:.0f} lb (~{total_water_weight_kg:.0f} kg) — "
            "heavy to carry up stairs or store in apartment closets. "
            "Many apartment households store 3-14 days of drinking water and pair it with a "
            "bathtub water bladder or a filter + boiling/bleach plan for longer stays."
        )
    elif total_water_gal >= 55.0:
        water_notes.append(
            f"Space & weight note: {total_water_gal:g} gal weighs ~{total_water_weight_lb:.0f} lb "
            f"(~{total_water_weight_kg:.0f} kg). For longer stretches, 55-gal food-grade drums or a "
            "gravity/pump filter + disinfection backup take far less floor space than individual jugs."
        )
    if v_private_well:
        water_notes.append(
            "Private well: electric well pumps stop during power outages. Keep stored water ready, "
            "or verify your generator/inverter can handle your pump's starting surge wattage."
        )

    water_items = [
        _item(
            "stored_water",
            f"Stored drinking & basic water ({v_days} days)",
            f"{total_water_gal:g} gal ({total_water_liters:g} L) · ~{total_water_weight_lb:.0f} lb",
            f"{_water_container_hint(total_water_gal, v_dwelling)}. "
            "Use food-grade containers out of direct sun; rotate every 6 months.",
        ),
        _item(
            "water_treatment",
            "Water treatment backup (filter + plain unscented bleach + dropper)",
            "1 kit",
            "Rolling boil (1 min; 3 min above 5,000 ft) or plain unscented household bleach "
            "(5.25-8.25%). For parasites like Cryptosporidium, boil or pair bleach with a "
            "<=1 micron / cyst-rated filter.",
        ),
    ]

    water_section: dict[str, Any] = {
        "days": v_days,
        "daily_gal": daily_water_gal,
        "daily_liters": daily_water_liters,
        "total_gal": total_water_gal,
        "total_liters": total_water_liters,
        "total_weight_lb": total_water_weight_lb,
        "total_weight_kg": total_water_weight_kg,
        "breakdown_gal_per_day": {
            "baseline": _round_half_up(base_gal_per_day, 2),
            "extreme_heat": _round_half_up(heat_gal_per_day, 2),
            "pregnant_or_nursing": _round_half_up(preg_gal_per_day, 2),
            "infant_formula": _round_half_up(formula_gal_per_day, 2),
            "pets": _round_half_up(pet_gal_per_day, 2),
        },
        "notes": water_notes,
        "items": water_items,
    }

    # --- 3. Food (grounded USDA/WHO calorie math, uncapped, shoppable groceries) ---
    daily_kcal = (v_adults * 2100) + (v_children * 1500) + (v_pregnant * 400)
    kcal_equiv = daily_kcal / 2100.0

    effective_food_mode = (
        ("mix" if has_cooking_gear else "no_cook") if v_food_mode == "auto" else v_food_mode
    )
    no_cook_days = 3 if (effective_food_mode == "mix" and v_days > 3) else v_days
    staple_days = (v_days - 3) if (effective_food_mode == "mix" and v_days > 3) else 0

    no_cook_weight_lb = (
        _round_half_up(no_cook_days * kcal_equiv * 2.0, 1) if (daily_kcal > 0 and no_cook_days > 0) else 0.0
    )

    staples_detail: dict[str, float] | None = None
    dry_total_lb = 0.0
    if daily_kcal > 0 and staple_days > 0:
        grains_lb = _round_half_up(staple_days * kcal_equiv * 0.400 * LB_PER_KG, 1)
        protein_lb = _round_half_up(staple_days * kcal_equiv * 0.110 * LB_PER_KG, 1)
        oil_lb = _round_half_up(staple_days * kcal_equiv * 0.025 * LB_PER_KG, 1)
        sugar_lb = _round_half_up(staple_days * kcal_equiv * 0.015 * LB_PER_KG, 1)
        salt_g = _round_half_up(staple_days * kcal_equiv * 5.0, 0)
        dry_total_lb = _round_half_up(
            grains_lb + protein_lb + oil_lb + sugar_lb + (salt_g / 453.6), 1
        )
        staples_detail = {
            "staple_days": float(staple_days),
            "grains_lb": grains_lb,
            "grains_kg": _round_half_up(grains_lb / LB_PER_KG, 1),
            "protein_dry_eq_lb": protein_lb,
            "protein_dry_eq_kg": _round_half_up(protein_lb / LB_PER_KG, 1),
            "oil_lb": oil_lb,
            "oil_quarts": max(0.5, _round_half_up(oil_lb / 2.0, 1)),
            "sugar_lb": sugar_lb,
            "salt_g": salt_g,
            "total_weight_lb": dry_total_lb,
            "total_weight_kg": _round_half_up(dry_total_lb / LB_PER_KG, 1),
        }

    total_food_weight_lb = _round_half_up(no_cook_weight_lb + dry_total_lb, 1)
    total_food_weight_kg = _round_half_up(total_food_weight_lb / LB_PER_KG, 1)

    food_notes: list[str] = []
    if "outdoor_stove" in gear_set or (
        v_dwelling == "apartment" and bool(gear_set & {"outdoor_stove", "wood_stove"})
    ):
        co_cook_msg = (
            "Carbon monoxide safety: use camp stoves and charcoal/propane grills outdoors only — "
            "never inside, in a garage, or on an apartment balcony."
        )
        food_notes.append(co_cook_msg)
        safety_notes.append(co_cook_msg)
    elif effective_food_mode == "mix" and not has_cooking_gear:
        food_notes.append(
            "Cooking note: dry staples like rice and beans require heat and extra water. "
            "Without an off-grid stove, switch to all no-cook or lean on canned beans "
            "and ready-to-eat meals."
        )

    food_items: list[dict[str, str]] = []
    if daily_kcal > 0 and no_cook_days > 0:
        approx_cans = max(4, round(no_cook_weight_lb * 1.1))
        day_word = "day" if no_cook_days == 1 else "days"
        food_items.append(
            _item(
                "nocook_food",
                f"Ready-to-eat / no-cook food ({no_cook_days} {day_word})",
                f"~{no_cook_weight_lb:.0f} lb (~{_round_half_up(no_cook_weight_lb / LB_PER_KG, 0):.0f} kg)",
                f"Needs no heat or extra water: ~{approx_cans} cans/pouches (tuna, chicken, chili, "
                "beans, soup), plus peanut/seed butter, crackers, granola, and canned fruit.",
            )
        )
        food_items.append(
            _item(
                "can_opener",
                "Manual can opener",
                "1-2",
                "Essential for canned goods when the power is out.",
            )
        )

    if staples_detail is not None:
        bags_20 = max(1, math.ceil(staples_detail["grains_lb"] / 20.0))
        bag_word = "bag" if bags_20 == 1 else "bags"
        bag_hint = (
            f"about {bags_20}x 20 lb {bag_word}"
            if staples_detail["grains_lb"] >= 14
            else "a few standard bags/boxes"
        )
        food_items.extend(
            [
                _item(
                    "staple_grains",
                    f"Grains & carbs ({staple_days} days)",
                    f"~{staples_detail['grains_lb']:.0f} lb (~{staples_detail['grains_kg']:.0f} kg)",
                    f"Parboiled/white rice, rolled oats, or pasta ({bag_hint}). "
                    "Fast-cooking rice and oats save fuel and water.",
                ),
                _item(
                    "staple_protein",
                    f"Beans, lentils & pantry protein ({staple_days} days)",
                    f"~{staples_detail['protein_dry_eq_lb']:.0f} lb dry eq.",
                    "Split red lentils, quick-cook beans, nut/seed butter, or canned beans & meat "
                    "(canned saves cooking water/fuel; dry weighs ~3x less).",
                ),
                _item(
                    "staple_fats_basics",
                    "Cooking oil, salt, sugar & daily multivitamins",
                    f"~{staples_detail['oil_quarts']:g} qt oil",
                    f"Plus ~{max(1, round(staples_detail['sugar_lb']))} lb sugar/honey, "
                    f"salt ({int(staples_detail['salt_g'])} g+), spices, coffee/tea, and multivitamins.",
                ),
            ]
        )

    if v_infants > 0 and v_infant_feeding in ("formula", "mixed"):
        oz_per_day = 32 if v_infant_feeding == "formula" else 16
        cans_formula = max(1, math.ceil((v_infants * v_days * oz_per_day) / 90.0))
        can_word = "can" if cans_formula == 1 else "cans"
        food_items.append(
            _item(
                "infant_formula",
                f"Infant formula ({v_days} days)",
                f"~{cans_formula} standard {can_word} or ready-to-feed",
                "Ready-to-feed liquid needs no water for the first few days. "
                "Mix powder only with bottled or boiled-and-cooled water.",
            )
        )

    if total_pets > 0:
        pet_food_lb = max(
            1,
            round(((v_dogs * DOG_WEIGHT_LB[v_dog_size] * 0.025) + (v_cats * 0.25)) * v_days),
        )
        food_items.append(
            _item(
                "pet_food",
                f"Pet food ({v_days} days)",
                f"~{pet_food_lb} lb",
                "Dry kibble or canned food in sealed containers.",
            )
        )

    food_section: dict[str, Any] = {
        "daily_kcal": daily_kcal,
        "food_mode": effective_food_mode,
        "has_offgrid_cooking": has_cooking_gear,
        "no_cook_days": no_cook_days,
        "staple_days": staple_days,
        "no_cook_weight_lb": no_cook_weight_lb,
        "dry_staples": staples_detail,
        "total_weight_lb": total_food_weight_lb,
        "total_weight_kg": total_food_weight_kg,
        "notes": food_notes,
        "items": food_items,
    }

    # --- 4. Sanitation & Water-Savers ---
    people_count = max(1, eaters)
    plates_needed = max(12, math.ceil((people_count * v_days * 2) / 25.0) * 25)
    tp_rolls = max(2, math.ceil((people_count * v_days) / 7.0))

    san_items = [
        _item(
            "paper_plates",
            "Disposable plates, bowls, cups & utensils",
            f"~{plates_needed} sets",
            "Cuts dishwashing water down to nearly zero.",
        ),
        _item(
            "sanitizer_wipes",
            "Alcohol hand sanitizer (60%+) & wet wipes",
            "2-3 large bottles + wipes" if v_days >= 30 else "1-2 bottles + wipes",
            "Saves handwashing water. Alcohol gel does not kill stomach bugs like norovirus well; "
            "wash hands with soap when able and wipe toilet/kitchen surfaces with diluted "
            "unscented household bleach.",
        ),
        _item(
            "tp_bags",
            f"Toilet paper, soap & heavy trash bags ({v_days} days)",
            f"{tp_rolls} rolls TP",
            "Include menstrual or incontinence supplies if needed.",
        ),
    ]
    if v_days >= 3:
        san_items.append(
            _item(
                "backup_toilet",
                "Backup waterless toilet kit (if municipal water stops)",
                "2 buckets + bags",
                "Two 5-gal buckets with tight lids + snap-on seat, heavy contractor bags (3+ mil), "
                "and kitty litter or sawdust. Separating liquids cuts odor sharply.",
            )
        )
    if v_infants > 0:
        san_items.append(
            _item(
                "diapers",
                f"Diapers, baby wipes & rash cream ({v_days} days)",
                f"~{v_infants * v_days * 8} diapers",
                "Estimated ~8 diapers/day per infant.",
            )
        )
    if total_pets > 0:
        san_items.append(
            _item(
                "pet_waste",
                "Pet waste bags / cat litter",
                f"{v_days}-day supply",
                "Extra litter or waste bags + sealed disposal bags.",
            )
        )

    sanitation_section: dict[str, Any] = {
        "water_saving_tip": (
            "Disposable plates and alcohol hand sanitizer are light, cheap, and save gallons "
            "of stored water you would otherwise spend washing dishes and hands."
        ),
        "items": san_items,
    }

    # --- 5. Health & Household Medical (everyday/emergency stock, no clinical procedure bloat) ---
    mask_count = (
        people_count * max(10, min(30, v_days))
        if "air_bio" in cond_set
        else people_count * 10
    )
    health_items: list[dict[str, str]] = []
    if "powered_medical_device" in med_set:
        health_items.append(
            _item(
                "powered_med",
                "Backup battery plan for powered medical device",
                "Verify Wh runtime",
                "Check device wattage x hours needed in the Battery Calculator, and enroll in your "
                "utility's medical baseline alert list.",
            )
        )
    if "refrigerated_meds" in med_set:
        health_items.append(
            _item(
                "refrig_meds",
                "Cooler & ice packs for refrigerated medications",
                "1 insulated cooler",
                "Check each medication's room-temperature window (many insulins stay usable ~28 days "
                "at room temp — verify your label).",
            )
        )
    if "daily_rx_meds" in med_set:
        health_items.append(
            _item(
                "daily_rx",
                f"Check whether the medicine we have will last {v_days} days.",
                "",
            )
        )

    n95_item = (
        _item(
            "n95_masks",
            "Head-strap N95 masks + 1 reusable elastomeric half-mask per adult",
            f"{mask_count} N95s + {v_adults} elastomeric",
            "Head straps seal far better than ear-loop KN95s; one wipe-clean NIOSH P100 "
            "elastomeric half-mask per adult outlasts months of disposable shortages.",
        )
        if "air_bio" in cond_set
        else _item(
            "n95_masks",
            "Well-fitting head-strap N95 masks",
            f"{mask_count} masks",
            "Useful for wildfire smoke, dust, or airborne illness. "
            "Head straps seal better than ear loops; try one on now to check fit.",
        )
    )
    health_items.extend(
        [
            n95_item,
            _item(
                "otc_meds",
                "Everyday OTC medicines",
                "1 household kit",
                "Fever/pain reliever (adult & child strengths as needed), antihistamine, "
                "anti-diarrheal, hydrocortisone cream.",
            ),
            _item(
                "wound_care",
                "Basic wound care & digital thermometer",
                "1 kit",
                "Assorted bandages, sterile gauze, medical tape, antiseptic wipes/ointment, "
                "tweezers, nitrile gloves.",
            ),
            _item(
                "ors",
                "Oral rehydration packets (or sugar + salt)",
                "1-2 boxes",
                "Important for stomach illness or heat dehydration.",
            ),
            _item(
                "personal_med",
                "Personal essentials",
                "As needed",
                "Spare eyeglasses/contacts, hearing-aid batteries, sunscreen.",
            ),
        ]
    )

    health_section: dict[str, Any] = {
        "items": health_items,
    }

    # --- 6. Power, Light & Comms ---
    power_notes: list[str] = []
    if "generator" in gear_set:
        gen_msg = (
            "Carbon monoxide safety: always run a fuel generator outdoors at least 20 ft (6 m) "
            "from doors, windows, and vents — never inside a home, attached garage, or balcony."
        )
        power_notes.append(gen_msg)
        safety_notes.append(gen_msg)
    if "extreme_cold" in cond_set and "wood_stove" not in gear_set:
        cold_msg = (
            "Cold weather: never heat indoors with a gas oven, camp stove, or grill. Keep warm "
            "layers and sleeping bags ready, and know how to shut off and drain water pipes "
            "before freezing temperatures."
        )
        power_notes.append(cold_msg)
        safety_notes.append(cold_msg)

    power_items = [
        _item(
            "lighting",
            "LED headlamps / flashlights + spare batteries",
            f"{max(2, people_count)} lights",
            "Safer than candles, which are a top cause of house fires during blackouts.",
        ),
        _item(
            "power_banks",
            "Charged phone power banks",
            "1-2 banks (10,000+ mAh)",
            "Keep topped up (~80%+); a 12V car USB charger is a handy backup.",
        ),
        _item(
            "radio",
            "Battery or hand-crank NOAA weather radio",
            "1 radio + batteries",
            "Receives local alerts and news when cell towers and internet are down.",
        ),
        _item(
            "co_smoke",
            "Battery-powered CO & smoke alarms",
            "Verify batteries",
            "Essential if using backup power, alternative heat, or generators nearby.",
        ),
        _item(
            "cash_docs",
            "Small-bill cash, printed contacts & offline maps",
            "Binder / folder",
            "Card readers and ATMs fail when power or networks drop.",
        ),
    ]
    if "generator" in gear_set:
        power_items.append(
            _item(
                "gen_fuel",
                "Stabilized generator fuel + heavy-duty outdoor extension cords",
                "Plan fuel rotation" if v_days >= 14 else "3+ days fuel",
                "Store fuel outdoors in approved cans with stabilizer; use outdoor-rated 12-gauge cords.",
            )
        )
    if "battery_solar" in gear_set:
        power_items.append(
            _item(
                "battery_station",
                "Battery station / solar panels (tested on real loads)",
                "Keep ~80% charged",
                "Test fridge or medical device runtime ahead of time using the Battery Calculator.",
            )
        )
    if "extreme_cold" in cond_set:
        power_items.append(
            _item(
                "cold_gear",
                "Warm layers & sleeping bags",
                f"{people_count} sets",
                "Close off one small room to hold body heat if heating fails.",
            )
        )
    if "extreme_heat" in cond_set:
        power_items.append(
            _item(
                "heat_gear",
                "Battery fans, spray bottles & shade plan",
                "1-2 fans",
                "Keep curtains drawn during peak sun and know your nearest cooled space.",
            )
        )
    if "air_bio" in cond_set:
        power_items.append(
            _item(
                "air_filter",
                "Low-watt HEPA room purifier + spare filter (or box-fan MERV-13 backup)",
                "1 purifier + 1-2 filters",
                "A quiet ~15 W HEPA purifier cuts indoor smoke on battery power; a box fan taped "
                "to MERV-13 filters is a louder, higher-watt backup when grid power is on.",
            )
        )

    power_section: dict[str, Any] = {
        "notes": power_notes,
        "items": power_items,
    }

    # --- 7. Summary, Chat Prompt & Source Refs ---
    person_word = "person" if total_people == 1 else "people"
    pet_suffix = (
        f" and {total_pets} {'pet' if total_pets == 1 else 'pets'}" if total_pets > 0 else ""
    )
    summary = (
        f"{v_days}-day {v_dwelling} plan for {total_people} {person_word}{pet_suffix}: "
        f"{total_water_gal:g} gal (~{total_water_weight_lb:.0f} lb) water, "
        f"{daily_kcal:,} kcal/day (~{total_food_weight_lb:.0f} lb food, {effective_food_mode})."
    )

    ai_refinement_prompt = "\n".join(
        [
            f"Help me customize this {v_days}-day household supply plan for my family.",
            f"Household: {v_adults} adult(s), {v_children} child(ren), {v_infants} infant(s), "
            f"{v_dogs} dog(s), {v_cats} cat(s) in a {v_dwelling}.",
            f"Baselines: {total_water_gal:g} gal ({total_water_liters:g} L, "
            f"~{total_water_weight_lb:.0f} lb) water; "
            f"{daily_kcal:,} kcal/day (~{total_food_weight_lb:.0f} lb food, "
            f"mode: {effective_food_mode}).",
            "Please suggest a practical grocery/Costco shopping list matching these totals "
            "(accounting for our preferences/allergies below) and flag what to prioritize first:",
        ]
    )

    source_refs: list[dict[str, Any]] = [
        {
            "doc_id": "fema-food-water-emergency",
            "page": None,
            "label": "FEMA/Red Cross: Food and Water in an Emergency",
            "search_query": "1 gallon per person per day emergency water food supply",
        },
        {
            "doc_id": "epa-emergency-water",
            "page": 2,
            "label": "EPA Emergency Disinfection of Drinking Water (816-F-15-003)",
            "search_query": "bleach drops gallon boil 1 minute Cryptosporidium",
        },
        {
            "doc_id": "golden-minute-binder",
            "page": None,
            "label": "Stormlamp Printable Emergency Cards",
            "search_query": "CO generator two bucket toilet water chlorination",
        },
    ]
    if v_children > 0 or v_infants > 0:
        source_refs.append(
            {
                "doc_id": "who-pocket-pediatrics",
                "page": None,
                "label": "WHO Pocket Book of Hospital Care for Children",
                "search_query": "pediatric oral rehydration fever dosing infant",
            }
        )
    if med_set:
        source_refs.append(
            {
                "doc_id": "msf-essential-drugs",
                "page": None,
                "label": "MSF Essential Drugs — Practical Guidelines",
                "search_query": "insulin oral rehydration storage temperature",
            }
        )

    return _validate_finite_outputs(
        {
            "tool": "plan_household_supplies",
            "inputs": {
                "days": v_days,
                "adults": v_adults,
                "children": v_children,
                "infants": v_infants,
                "infant_feeding": v_infant_feeding,
                "pregnant_or_nursing": v_pregnant,
                "dogs": v_dogs,
                "dog_size": v_dog_size,
                "cats": v_cats,
                "dwelling": v_dwelling,
                "private_well": v_private_well,
                "food_mode": v_food_mode,
                "grid_down_capabilities": list(v_gear),
                "medical_needs": list(v_meds),
                "conditions": list(v_conds),
            },
            "summary": summary,
            "safety_notes": safety_notes,
            "water": water_section,
            "food": food_section,
            "sanitation": sanitation_section,
            "health": health_section,
            "power": power_section,
            "ai_refinement_prompt": ai_refinement_prompt,
            "source_refs": source_refs,
            "prep_url": "/emergency/prep",
        }
    )


# ---------------------------------------------------------------------------
# Dispatcher & MCP / OpenAI Tool Schema
# ---------------------------------------------------------------------------


def run_prep_planner(params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate parameter keys and dispatch ``plan_household_supplies``."""
    if params is None:
        return plan_household_supplies()
    if not isinstance(params, dict):
        raise ValueError(f"params must be a dict/object (got {type(params).__name__})")
    unknown = sorted(k for k in params if k not in _ALLOWED_PARAM_KEYS)
    if unknown:
        raise ValueError(
            f"Unknown parameter(s) for 'plan_household_supplies': {', '.join(unknown)}. "
            f"Allowed: {', '.join(sorted(_ALLOWED_PARAM_KEYS))}"
        )
    return plan_household_supplies(**params)


PREP_PLANNER_TOOL_SCHEMA: dict[str, Any] = {
    "name": "plan_household_supplies",
    "description": (
        "Generate an offline household supply plan for any duration (1-730 days). "
        "Computes uncapped water volume and weight (FEMA/Red Cross baseline), "
        "shoppable no-cook and pantry-staple food quantities (USDA/WHO calorie math), "
        "water-saving sanitation items, everyday household medical stock, power/comms basics, "
        "and plain-English safety notes."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "days": {
                "type": "integer",
                "minimum": MIN_DAYS,
                "maximum": MAX_DAYS,
                "default": 14,
                "description": "Number of days to plan for (1-730).",
            },
            "adults": {
                "type": "integer",
                "minimum": 0,
                "maximum": 20,
                "default": 2,
                "description": "Number of adults/teens (ages 13+).",
            },
            "children": {
                "type": "integer",
                "minimum": 0,
                "maximum": 20,
                "default": 0,
                "description": "Number of children (ages 1-12).",
            },
            "infants": {
                "type": "integer",
                "minimum": 0,
                "maximum": 10,
                "default": 0,
                "description": "Number of infants under 12 months (requires >=1 adult).",
            },
            "infant_feeding": {
                "type": "string",
                "enum": list(ALLOWED_INFANT_FEEDING),
                "default": "breastfed",
                "description": "Infant feeding method ('breastfed', 'formula', or 'mixed').",
            },
            "pregnant_or_nursing": {
                "type": "integer",
                "minimum": 0,
                "maximum": 20,
                "default": 0,
                "description": "Count of pregnant or nursing adults (must be <= adults).",
            },
            "dogs": {
                "type": "integer",
                "minimum": 0,
                "maximum": 10,
                "default": 0,
                "description": "Number of dogs in household.",
            },
            "dog_size": {
                "type": "string",
                "enum": list(ALLOWED_DOG_SIZES),
                "default": "medium",
                "description": "Typical dog size ('small' ~15 lb, 'medium' ~45 lb, 'large' ~80 lb).",
            },
            "cats": {
                "type": "integer",
                "minimum": 0,
                "maximum": 10,
                "default": 0,
                "description": "Number of cats in household.",
            },
            "dwelling": {
                "type": "string",
                "enum": list(ALLOWED_DWELLINGS),
                "default": "house",
                "description": "Living space ('house' or 'apartment').",
            },
            "private_well": {
                "type": "boolean",
                "default": False,
                "description": "True if the home relies on an electrically pumped private well.",
            },
            "food_mode": {
                "type": "string",
                "enum": list(ALLOWED_FOOD_MODES),
                "default": "auto",
                "description": "'auto' (mix if off-grid stove present, else no_cook), 'mix', or 'no_cook'.",
            },
            "grid_down_capabilities": {
                "type": "array",
                "items": {"type": "string", "enum": list(ALLOWED_GRID_DOWN)},
                "default": [],
                "description": "Available off-grid cooking or backup power gear.",
            },
            "medical_needs": {
                "type": "array",
                "items": {"type": "string", "enum": list(ALLOWED_MEDICAL_NEEDS)},
                "default": [],
                "description": "Household medical continuity needs.",
            },
            "conditions": {
                "type": "array",
                "items": {"type": "string", "enum": list(ALLOWED_CONDITIONS)},
                "default": [],
                "description": (
                    "Optional conditions to plan for "
                    "('extreme_cold', 'extreme_heat', 'air_bio')."
                ),
            },
        },
        "additionalProperties": False,
    },
}
