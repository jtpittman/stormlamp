"""Deterministic offline household prep & supply planner with clinical/safety provenance.

Pure-Python, zero-network, zero-LLM planner that translates household composition,
dwelling constraints, hazards, off-grid capabilities, and medical needs into staged
water, food, first-aid, sanitation, and hazard-resilience recommendations backed by
FEMA, American Red Cross, WHO/Sphere, UNHCR/WFP, USDA, CoTCCC, FDA, CDC, AAP, NFPA 58,
and EPA guidance.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

# ---------------------------------------------------------------------------
# Authoritative constants & allowed enums
# ---------------------------------------------------------------------------

ALLOWED_DURATIONS: tuple[int, ...] = (3, 14, 30, 60, 90)
ALLOWED_INFANT_FEEDING: tuple[str, ...] = ("breastfed", "formula", "mixed")
ALLOWED_DOG_SIZES: tuple[str, ...] = ("small", "medium", "large")
ALLOWED_DWELLINGS: tuple[str, ...] = ("apartment", "house")
ALLOWED_HAZARDS: tuple[str, ...] = (
    "earthquake",
    "hurricane_flood",
    "wildfire_smoke",
    "extreme_cold",
    "extreme_heat",
)
ALLOWED_GRID_DOWN: tuple[str, ...] = (
    "gas_range",
    "outdoor_stove",
    "wood_stove",
    "portable_battery",
    "solar_battery",
    "generator",
)
ALLOWED_MEDICAL_NEEDS: tuple[str, ...] = (
    "daily_rx_meds",
    "refrigerated_meds",
    "severe_allergies_asthma",
    "powered_medical_device",
)
ALLOWED_BASIS: tuple[str, ...] = ("authority", "arithmetic", "judgment")

DOG_WEIGHT_LB: dict[str, float] = {
    "small": 15.0,
    "medium": 45.0,
    "large": 80.0,
}
CAT_WEIGHT_LB: float = 10.0

LITERS_PER_US_GALLON: float = 3.785411784
WATER_LB_PER_US_GALLON: float = 8.34
LB_PER_KG: float = 2.20462

_SEVERITY_RANK: dict[str, int] = {
    "critical": 0,
    "warning": 1,
    "info": 2,
}

_CDC_CRYPTO_FILTER_TEXT: str = (
    "A rolling boil (1 min; 3 min above 5,000 ft) kills Cryptosporidium directly, whereas "
    "plain unscented bleach alone does NOT reliably kill Cryptosporidium — when disinfecting "
    "with bleach instead of boiling, pair with an absolute pore size <= 1 micron OR NSF/ANSI "
    "53 or 58 filter certified specifically for cyst reduction/removal (a generic NSF 53/58 "
    "badge does not guarantee cyst protection; cloth prefiltering does NOT remove cysts)."
)

_NFPA58_PROPANE_TEXT: str = (
    "NFPA 58 residential indoor limit is 5.4 lb aggregate water capacity — maximum "
    "TWO (2) 1-lb propane cylinders (~2 lb propane total; empty cylinders count; "
    "20-lb BBQ tanks are strictly prohibited indoors or in attached garages; NYC "
    "bans indoor propane entirely — check lease & local fire code)."
)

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
        "hazards",
        "grid_down_capabilities",
        "medical_needs",
    }
)


# ---------------------------------------------------------------------------
# Exact shared rounding & strict validation helpers
# ---------------------------------------------------------------------------


def _round_half_up(value: float, decimals: int = 0) -> float:
    """Round using Decimal ROUND_HALF_UP to match JS Math.floor(x * 10**d + 0.5 + 1e-9) / 10**d."""
    quant = Decimal("1") if decimals <= 0 else Decimal(f"1e-{decimals}")
    cleaned = Decimal(str(round(float(value), 10)))
    return float(cleaned.quantize(quant, rounding=ROUND_HALF_UP))


def _require_int_range(value: Any, name: str, *, lo: int, hi: int) -> int:
    """Require an integer (or exact integral finite float) within [lo, hi]; reject bools."""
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


def _require_duration(value: Any) -> int:
    """Require days to be one of ALLOWED_DURATIONS; reject bools, NaN/Inf, and other numbers."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(
            f"days must be an integer in {ALLOWED_DURATIONS} (got {type(value).__name__})"
        )
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ValueError(f"days must be an integer in {ALLOWED_DURATIONS} (got {value})")
        ival = int(value)
    else:
        ival = value
    if ival not in ALLOWED_DURATIONS:
        allowed_str = ", ".join(str(d) for d in ALLOWED_DURATIONS)
        raise ValueError(f"Unsupported days={ival}. Allowed durations: {allowed_str}")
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
    """Validate a list/tuple of enum strings and return a canonical deduplicated tuple."""
    if isinstance(values, str | bytes) or not isinstance(values, list | tuple):
        raise ValueError(
            f"{name} must be a list or tuple of strings; allowed values: {', '.join(allowed)}"
        )
    seen: set[str] = set()
    for raw in values:
        item = _require_enum(raw, allowed, name)
        seen.add(item)
    return tuple(val for val in allowed if val in seen)


def _item(
    label: str,
    quantity: str,
    *,
    basis: str,
    source: str,
    notes: str = "",
) -> dict[str, Any]:
    """Create a provenance-tagged supply or preparedness line item."""
    if basis not in ALLOWED_BASIS:
        raise ValueError(f"Invalid provenance basis '{basis}'. Allowed: {', '.join(ALLOWED_BASIS)}")
    if not source.strip():
        raise ValueError(f"Item '{label}' must include a non-empty provenance source")
    return {
        "label": label,
        "quantity": quantity,
        "basis": basis,
        "source": source,
        "notes": notes,
    }


def _validate_finite_outputs(payload: dict[str, Any]) -> dict[str, Any]:
    """Recursively verify every numeric value in the output envelope is finite."""

    def _check(obj: Any, path: str) -> None:
        if isinstance(obj, bool) or obj is None or isinstance(obj, str):
            return
        if isinstance(obj, float):
            if not math.isfinite(obj):
                raise ValueError(f"Prep planner produced non-finite output at '{path}': {obj}")
            return
        if isinstance(obj, int):
            return
        if isinstance(obj, dict):
            for key, val in obj.items():
                _check(val, f"{path}.{key}")
            return
        if isinstance(obj, list | tuple):
            for idx, elem in enumerate(obj):
                _check(elem, f"{path}[{idx}]")

    _check(payload, "payload")
    return payload


# ---------------------------------------------------------------------------
# Core Deterministic Planner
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
    hazards: Sequence[str] = (),
    grid_down_capabilities: Sequence[str] = (),
    medical_needs: Sequence[str] = (),
) -> dict[str, Any]:
    """Compute a deterministic, provenance-tagged offline household preparedness plan."""
    # --- 1. Strict validation ---
    v_days = _require_duration(days)
    v_adults = _require_int_range(adults, "adults", lo=0, hi=20)
    v_children = _require_int_range(children, "children", lo=0, hi=20)
    v_infants = _require_int_range(infants, "infants", lo=0, hi=10)
    if v_adults + v_children + v_infants < 1:
        raise ValueError(
            "Household must include at least 1 person (adults + children + infants >= 1)"
        )
    if v_infants > 0 and v_adults == 0:
        raise ValueError("A household with infants requires at least 1 adult caregiver (adults >= 1).")

    v_pregnant = _require_int_range(
        pregnant_or_nursing,
        "pregnant_or_nursing",
        lo=0,
        hi=v_adults,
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
    v_hazards = _require_enum_set(hazards, ALLOWED_HAZARDS, "hazards")
    v_grid_down = _require_enum_set(
        grid_down_capabilities,
        ALLOWED_GRID_DOWN,
        "grid_down_capabilities",
    )
    v_medical = _require_enum_set(medical_needs, ALLOWED_MEDICAL_NEEDS, "medical_needs")

    hazard_set = set(v_hazards)
    grid_set = set(v_grid_down)
    med_set = set(v_medical)
    total_people = v_adults + v_children + v_infants
    total_pets = v_dogs + v_cats
    eaters = v_adults + v_children

    has_safe_offgrid_cooking = (
        ("gas_range" in grid_set)
        or ("wood_stove" in grid_set and v_dwelling == "house")
        or ("outdoor_stove" in grid_set and v_dwelling == "house")
    )
    has_any_backup_power = bool(grid_set & {"portable_battery", "solar_battery", "generator"})
    has_usable_backup_power = (
        ("portable_battery" in grid_set)
        or ("solar_battery" in grid_set)
        or ("generator" in grid_set and v_dwelling == "house")
    )

    # --- 2. Hard Conflicts ---
    conflicts: list[str] = []
    if v_dwelling == "apartment" and "generator" in grid_set:
        conflicts.append(
            "CONFLICT — Generator selected for an apartment: portable fuel generators MUST run "
            "outdoors >= 20 ft (6 m) from all doors, windows, and vents (lethal carbon monoxide "
            "risk). Never run a generator indoors, in a garage, or on an apartment balcony."
        )
    if v_dwelling == "apartment" and "wood_stove" in grid_set:
        wood_cook_note = (
            " Food plan defaults to no-cook until flue/code compliance is confirmed."
            if not has_safe_offgrid_cooking
            else ""
        )
        conflicts.append(
            "VERIFY — Wood stove in apartment: confirm inspected flue/chimney and lease/fire code "
            "before relying on it for cooking or heat, and install battery-powered carbon monoxide "
            f"alarms.{wood_cook_note}"
        )
    if v_dwelling == "apartment" and "outdoor_stove" in grid_set:
        outdoor_cook_note = (
            " Food plan defaults to no-cook until a safe ground-level outdoor setup is confirmed."
            if not has_safe_offgrid_cooking
            else ""
        )
        conflicts.append(
            "CONFLICT — Outdoor stove selected for an apartment: NEVER use camp stoves or grills "
            "indoors or on ANY apartment balcony — open or enclosed — lethal CO and fire hazard; "
            f"check lease/fire code for ground-level outdoor area.{outdoor_cook_note}"
        )

    # --- 3. Water Calculations ---
    base_gal_per_day = eaters * 1.0
    heat_gal_per_day = (eaters * 0.5) if "extreme_heat" in hazard_set else 0.0
    preg_gal_per_day = v_pregnant * 0.25
    formula_water_gal_per_day = (
        v_infants * 0.35 if (v_infants > 0 and v_infant_feeding in ("formula", "mixed")) else 0.0
    )
    pet_lbs = v_dogs * DOG_WEIGHT_LB[v_dog_size] + v_cats * CAT_WEIGHT_LB
    pet_gal_per_day = pet_lbs / 128.0

    daily_water_gal = _round_half_up(
        base_gal_per_day
        + heat_gal_per_day
        + preg_gal_per_day
        + formula_water_gal_per_day
        + pet_gal_per_day,
        2,
    )
    daily_water_liters = _round_half_up(daily_water_gal * LITERS_PER_US_GALLON, 1)

    stage1_3d_gal = _round_half_up(daily_water_gal * 3, 1)
    stage1_3d_weight_lb = _round_half_up(stage1_3d_gal * WATER_LB_PER_US_GALLON, 1)

    stored_days = min(v_days, 14)
    stored_water_gal = _round_half_up(daily_water_gal * stored_days, 1)
    stored_water_liters = _round_half_up(stored_water_gal * LITERS_PER_US_GALLON, 1)
    stored_water_weight_lb = _round_half_up(stored_water_gal * WATER_LB_PER_US_GALLON, 1)

    is_heavy_apartment_water = v_dwelling == "apartment" and stored_water_weight_lb > 120.0
    needs_water_replenishment = v_days > 14
    sustained_daily_liters = _round_half_up(
        (eaters * 15.0)
        + (v_pregnant * 1.0)
        + (formula_water_gal_per_day * LITERS_PER_US_GALLON)
        + (pet_gal_per_day * LITERS_PER_US_GALLON),
        1,
    )
    sustained_daily_gal = _round_half_up(sustained_daily_liters / LITERS_PER_US_GALLON, 1)
    daily_haul_lb = _round_half_up(sustained_daily_liters * LB_PER_KG, 1)

    water_items: list[dict[str, Any]] = [
        _item(
            "Daily drinking & basic sanitation baseline",
            f"{base_gal_per_day:.2f} gal/day ({eaters} person(s) x 1.0 gal/day)",
            basis="authority" if eaters == 1 else "arithmetic",
            source="FEMA/Red Cross: Food and Water in an Emergency",
            notes=(
                "1.0 gal/person/day baseline drinking & minimal hygiene for adults "
                "and children (ages 1+)."
            ),
        ),
    ]
    if heat_gal_per_day > 0.0:
        water_items.append(
            _item(
                "Extreme heat additive drinking water",
                f"+{heat_gal_per_day:.2f} gal/day ({eaters} person(s) x 0.5 gal/day)",
                basis="judgment",
                source="Stormlamp planning estimate (informed by American Red Cross extreme heat guidance)",
                notes="Additive delta on drinking half only (not a 2x multiplier on total water).",
            )
        )
    if preg_gal_per_day > 0.0:
        water_items.append(
            _item(
                "Pregnant or nursing additive hydration",
                f"+{preg_gal_per_day:.2f} gal/day ({v_pregnant} person(s) x 0.25 gal/day)",
                basis="judgment",
                source=(
                    "Stormlamp planning estimate (informed by NASEM Dietary Reference "
                    "Intakes for Water)"
                ),
                notes="Supports increased fluid needs during pregnancy and lactation.",
            )
        )
    if formula_water_gal_per_day > 0.0:
        water_items.append(
            _item(
                "Infant formula mixing & bottle-washing water",
                f"+{formula_water_gal_per_day:.2f} gal/day ({v_infants} infant(s) x 0.35 gal/day)",
                basis="judgment",
                source="Stormlamp planning estimate (informed by CDC infant feeding guidance)",
                notes=(
                    "Allows ~32 oz/day for powdered/concentrate mixing plus bottle washing. "
                    "Sterile ready-to-feed single-serve formula requires 0 mixing water and is "
                    "strongly preferred during outages."
                ),
            )
        )
    if pet_gal_per_day > 0.0:
        water_items.append(
            _item(
                "Pet drinking water",
                f"+{pet_gal_per_day:.2f} gal/day (~1 US fl oz/lb across {pet_lbs:.0f} lb total pet weight)",
                basis="judgment",
                source="Stormlamp planning estimate (~1 US fl oz/lb/day)",
                notes=(
                    f"Estimated from {v_dogs} {v_dog_size} dog(s) ({DOG_WEIGHT_LB[v_dog_size]:.0f} lb ea) "
                    f"and {v_cats} cat(s) ({CAT_WEIGHT_LB:.0f} lb ea)."
                ),
            )
        )

    water_items.append(
        _item(
            f"Stored ready water reserve ({stored_days} days, capped at 14 days)",
            f"{stored_water_gal:.1f} gal ({stored_water_liters:.1f} L) — {stored_water_weight_lb:.1f} lb",
            basis="arithmetic",
            source="FEMA/Red Cross: Food and Water in an Emergency & Physical constant (8.34 lb/US gal)",
            notes=(
                f"Stage 1 (3-day) target: {stage1_3d_gal:.1f} gal ({stage1_3d_weight_lb:.1f} lb). "
                "Store in food-grade BPA-free containers away from heat, sunlight, and freezing."
            ),
        )
    )

    if needs_water_replenishment:
        water_items.append(
            _item(
                f"Extended sustained water target (Days 15-{v_days})",
                (
                    f"{sustained_daily_liters:.1f} L/day ({sustained_daily_gal:.1f} gal/day "
                    f"— ~{daily_haul_lb:.1f} lb/day)"
                ),
                basis="arithmetic",
                source="Sphere Handbook / WHO WASH Minimum Standard (15 L/person/day)",
                notes=(
                    "15 L/person/day covers 2.5-3 L drinking, 3-6 L cooking, and 2-6 L hygiene "
                    "(plus pregnancy, formula, and pet needs). Requires a named refill source, "
                    "haul containers, and treatment."
                ),
            )
        )
        water_items.append(
            _item(
                "Water filtration & disinfection kit",
                (
                    "Named refill source + haul containers + absolute <=1 micron or "
                    "cyst-certified NSF/ANSI 53/58 filter + plain unscented bleach"
                ),
                basis="authority",
                source=(
                    "EPA Emergency Disinfection of Drinking Water (816-F-15-003) & "
                    "CDC Water Treatment Guidance"
                ),
                notes=(
                    f"{_CDC_CRYPTO_FILTER_TEXT} Disinfect with plain unscented liquid bleach via "
                    "/emergency/calc#water (EPA 6%/8.25% table) or rolling boil 1 min "
                    "(3 min above 5,000 ft)."
                ),
            )
        )

    water_notes: list[str] = []
    if v_infants > 0:
        nursing_hint = (
            " (If a household adult is nursing, set pregnant_or_nursing >= 1 to add +0.25 gal/day "
            "maternal hydration.)"
            if (v_infant_feeding == "breastfed" and v_pregnant == 0)
            else ""
        )
        water_notes.append(
            f"INFANT WATER ACCOUNTING: Eaters ({eaters} = adults + children) receive FEMA's "
            "1.0 gal/day baseline, while infants < 12 months are accounted separately via "
            "dedicated formula/washing water (+0.35 gal/day if formula/mixed) or maternal "
            f"nursing hydration (+0.25 gal/day if nursing).{nursing_hint}"
        )
    if is_heavy_apartment_water:
        water_notes.append(
            f"APARTMENT WEIGHT & SPACE REALITY: Full {stored_days}-day stored water weighs "
            f"{stored_water_weight_lb:.1f} lb ({stored_water_gal:.1f} gal). Space-limited "
            f"apartments may stage a 3-day reserve ({stage1_3d_gal:.1f} gal / "
            f"{stage1_3d_weight_lb:.1f} lb) plus a verified refill or relocation plan "
            f"(water deadline: Day {stored_days} at full reserve, or Day 3 if space-limited)."
        )
    if v_private_well:
        water_notes.append(
            "PRIVATE WELL (HOUR-0 PRESSURE LOSS): Electric well pumps stop when grid power fails "
            "unless backed up by verified pump-rated power (a 120 V battery station cannot start "
            "a 240 V deep well pump; even a fuel generator requires verified 240 V / starting-surge "
            f"capacity and transfer wiring). Your {stored_days}-day store covers {stored_days} days "
            "before refill/pump power is needed."
        )
    if v_private_well and "hurricane_flood" in hazard_set:
        water_notes.append(
            "FLOODED WELL STOP CONDITION: DO NOT DRINK from a flooded private well — keep it out "
            "of service until inspected, shock-chlorinated, and lab-tested safe (EPA)."
        )
    if not needs_water_replenishment and ("hurricane_flood" in hazard_set or v_private_well):
        water_notes.append(
            f"BIOLOGICAL TREATMENT & FILTRATION: {_CDC_CRYPTO_FILTER_TEXT} See "
            "/emergency/calc#water for EPA bleach drop dosing."
        )
    water_notes.append(
        "CHEMICAL/FUEL STOP CONDITION: Boiling, household filters, and bleach address biological "
        "pathogens ONLY — they do NOT remove fuel, sewage chemicals, or heavy metals. If chemical "
        "or fuel contamination is suspected, switch to an alternate known-safe water source or relocate."
    )

    water_section: dict[str, Any] = {
        "eaters": eaters,
        "base_gal_per_day": _round_half_up(base_gal_per_day, 2),
        "heat_gal_per_day": _round_half_up(heat_gal_per_day, 2),
        "preg_gal_per_day": _round_half_up(preg_gal_per_day, 2),
        "formula_water_gal_per_day": _round_half_up(formula_water_gal_per_day, 2),
        "pet_gal_per_day": _round_half_up(pet_gal_per_day, 3),
        "daily_water_gal": daily_water_gal,
        "daily_water_liters": daily_water_liters,
        "stage1_3d_gal": stage1_3d_gal,
        "stage1_3d_weight_lb": stage1_3d_weight_lb,
        "stored_days": stored_days,
        "stored_water_gal": stored_water_gal,
        "stored_water_liters": stored_water_liters,
        "stored_water_weight_lb": stored_water_weight_lb,
        "needs_water_replenishment": needs_water_replenishment,
        "sustained_daily_liters": sustained_daily_liters,
        "sustained_daily_gal": sustained_daily_gal,
        "sustained_daily_weight_lb": daily_haul_lb,
        "items": water_items,
        "notes": water_notes,
        "calc_url": "/emergency/calc#water",
    }

    # --- 4. Food & Cooking ---
    daily_kcal = (v_adults * 2100) + (v_children * 1500) + (v_pregnant * 400)
    kcal_equiv = daily_kcal / 2100.0

    no_cook_days = min(v_days, 3) if has_safe_offgrid_cooking else min(v_days, 14)
    staple_days = max(0, v_days - no_cook_days) if has_safe_offgrid_cooking else 0
    uncovered_cooking_days = max(0, v_days - no_cook_days) if not has_safe_offgrid_cooking else 0

    no_cook_weight_lb = (
        _round_half_up(no_cook_days * kcal_equiv * 2.0, 1) if no_cook_days > 0 else 0.0
    )

    food_items: list[dict[str, Any]] = []
    food_warnings: list[str] = []

    if daily_kcal > 0:
        food_items.append(
            _item(
                "Daily household energy target (ages 1+)",
                f"{daily_kcal:,} kcal/day",
                basis="arithmetic",
                source=(
                    "UNHCR/UNICEF/WFP/WHO: Food and Nutrition Needs in Emergencies "
                    "(2,100 kcal/adult) & USDA/HHS Dietary Guidelines for Americans"
                ),
                notes=(
                    f"Adults ({v_adults} x 2,100) + children ({v_children} x 1,500) + "
                    f"pregnant/nursing ({v_pregnant} x +400). Infants under 12 months are planned "
                    "separately."
                ),
            )
        )

    if no_cook_days > 0 and daily_kcal > 0:
        allergen_note = (
            (
                " Verify every package against household food allergies "
                "(substitute seed butter if nut-allergic)."
            )
            if "severe_allergies_asthma" in med_set
            else ""
        )
        food_items.append(
            _item(
                f"No-cook ready-to-eat basket ({no_cook_days} days)",
                f"~{no_cook_weight_lb:.1f} lb packaged food + manual can opener",
                basis="judgment",
                source="Stormlamp planning estimate (~2 lb per 2,100-kcal-day ready-to-eat food)",
                notes=(
                    "Canned fish/poultry/beans, nut or seed butter, whole-grain crackers/oats, "
                    f"and canned fruit/vegetables that need no heat or extra water.{allergen_note}"
                ),
            )
        )

    dry_staples: dict[str, Any] | None = None
    if staple_days > 0 and daily_kcal > 0:
        grains_kg = _round_half_up(staple_days * kcal_equiv * 0.400, 1)
        grains_lb = _round_half_up(staple_days * kcal_equiv * 0.400 * LB_PER_KG, 1)
        pulses_kg = _round_half_up(staple_days * kcal_equiv * 0.060, 1)
        pulses_lb = _round_half_up(staple_days * kcal_equiv * 0.060 * LB_PER_KG, 1)
        blended_food_kg = _round_half_up(staple_days * kcal_equiv * 0.050, 1)
        blended_food_lb = _round_half_up(staple_days * kcal_equiv * 0.050 * LB_PER_KG, 1)
        oil_kg = _round_half_up(staple_days * kcal_equiv * 0.025, 1)
        oil_lb = _round_half_up(staple_days * kcal_equiv * 0.025 * LB_PER_KG, 1)
        sugar_kg = _round_half_up(staple_days * kcal_equiv * 0.015, 1)
        sugar_lb = _round_half_up(staple_days * kcal_equiv * 0.015 * LB_PER_KG, 1)
        salt_g = _round_half_up(staple_days * kcal_equiv * 0.005 * 1000.0, 0)
        total_dry_lb = _round_half_up(staple_days * kcal_equiv * 0.555 * LB_PER_KG, 1)

        dry_staples = {
            "staple_days": staple_days,
            "grains_kg": grains_kg,
            "grains_lb": grains_lb,
            "pulses_kg": pulses_kg,
            "pulses_lb": pulses_lb,
            "blended_food_kg": blended_food_kg,
            "blended_food_lb": blended_food_lb,
            "oil_kg": oil_kg,
            "oil_lb": oil_lb,
            "sugar_kg": sugar_kg,
            "sugar_lb": sugar_lb,
            "salt_g": salt_g,
            "total_weight_lb": total_dry_lb,
        }

        unhcr_table2 = "UNHCR/UNICEF/WFP/WHO: Food and Nutrition Needs in Emergencies (Table 2)"
        blended_label_opts = (
            "fortified blended food, rolled oats, or seed butter (check nut allergies)"
            if "severe_allergies_asthma" in med_set
            else "fortified blended food, rolled oats, or nut butter"
        )
        vitamin_parts: list[str] = ["canned fruits/vegetables"]
        if v_pregnant > 0:
            vitamin_parts.append("prenatal vitamins (for pregnant/nursing adult)")
        if v_children > 0:
            vitamin_parts.append(
                "age-appropriate pediatric multivitamin (verify with pediatrician for young children)"
            )
        vitamin_parts.append("adult daily multivitamin")

        food_items.extend(
            [
                _item(
                    f"Extended dry staples — cereals/grains ({staple_days} days)",
                    f"{grains_kg:.1f} kg ({grains_lb:.1f} lb) — parboiled rice, rolled oats, pasta",
                    basis="arithmetic",
                    source=unhcr_table2,
                    notes=(
                        "Scaled from 400 g (~1,440 kcal) per 2,100-kcal-day; prefer fast-cooking "
                        "varieties to save fuel and water."
                    ),
                ),
                _item(
                    f"Extended dry staples — dry pulses/legumes ({staple_days} days)",
                    f"{pulses_kg:.1f} kg ({pulses_lb:.1f} lb) — split red lentils or quick-cook beans",
                    basis="arithmetic",
                    source=unhcr_table2,
                    notes=(
                        "Scaled from 60 g (~205 kcal) per 2,100-kcal-day. Canned beans/protein "
                        "cut cooking water & fuel but weigh ~2.5-3x more for equal calories."
                    ),
                ),
                _item(
                    (
                        "Extended dry staples — fortified blended food / oats / nut butter "
                        f"({staple_days} days)"
                    ),
                    f"{blended_food_kg:.1f} kg ({blended_food_lb:.1f} lb) — {blended_label_opts}",
                    basis="arithmetic",
                    source=unhcr_table2,
                    notes=(
                        "Scaled from 50 g (~200 kcal) per 2,100-kcal-day for dense energy "
                        "& micronutrients."
                    ),
                ),
                _item(
                    f"Extended dry staples — vegetable cooking oil ({staple_days} days)",
                    f"{oil_kg:.1f} kg ({oil_lb:.1f} lb)",
                    basis="arithmetic",
                    source=unhcr_table2,
                    notes=(
                        "Scaled from 25 g (~220 kcal) per 2,100-kcal-day; rotate every 6-12 months "
                        "to prevent rancidity."
                    ),
                ),
                _item(
                    f"Extended dry staples — sugar / energy sweetener ({staple_days} days)",
                    f"{sugar_kg:.1f} kg ({sugar_lb:.1f} lb)",
                    basis="arithmetic",
                    source=unhcr_table2,
                    notes=(
                        "Scaled from 15 g (~60 kcal) per 2,100-kcal-day; also serves as backup "
                        "for homemade ORS (/emergency/calc#ors)."
                    ),
                ),
                _item(
                    f"Extended dry staples — iodized salt ({staple_days} days)",
                    f"{salt_g:.0f} g",
                    basis="arithmetic",
                    source=unhcr_table2,
                    notes=(
                        "Scaled from 5 g per 2,100-kcal-day; also serves as backup for "
                        "homemade ORS (/emergency/calc#ors)."
                    ),
                ),
                _item(
                    "Total dry staple mass (~2,113-2,125 kcal per 0.555 kg ration-day)",
                    f"{total_dry_lb:.1f} lb (~1.22 lb / 0.555 kg per 2,100-kcal-day)",
                    basis="arithmetic",
                    source=unhcr_table2,
                    notes=(
                        "Complete 6-component UNHCR/WFP Table 2 basket: 400 g grains + 60 g pulses "
                        "+ 50 g fortified blended food + 25 g fortified vegetable oil + 15 g sugar "
                        "+ 5 g iodized salt. If substituting unfortified home oats/nut butter/oil, "
                        "pair with the micronutrient companion (canned produce + vitamins) below."
                    ),
                ),
                _item(
                    "Micronutrient companion (vitamin C & A)",
                    f"{'; '.join(vitamin_parts)} ({staple_days} days)",
                    basis="judgment",
                    source="Stormlamp planning estimate (addressing dry-ration vitamin C & A gap)",
                    notes=(
                        "Dry grain/pulse rations lack vitamin C and vitamin A; pair with "
                        "shelf-stable produce and age/pregnancy-appropriate vitamins."
                    ),
                ),
            ]
        )

        food_warnings.append(
            "COOKING WATER & FUEL CONSISTENCY: Dry grains and legumes require extra cooking water "
            "(accounted for inside WHO/Sphere's 3-6 L/person/day cooking allowance). Do NOT rely "
            "on raw dry beans during a 1 gal/day stored-water-only outage — prefer parboiled rice, "
            "rolled oats, red lentils, or canned beans. Propane arithmetic: 21,500 BTU/lb yields "
            f"~2 hours on a 10,000 BTU/hr burner per 1-lb cylinder. {_NFPA58_PROPANE_TEXT}"
        )

    if v_dwelling == "house" and "outdoor_stove" in grid_set and "wildfire_smoke" in hazard_set:
        smoke_propane_extra = (
            ""
            if dry_staples is not None
            else (
                " Budget propane carefully (21,500 BTU/lb ~= 2 hr per 1-lb cylinder on a "
                f"10,000 BTU/hr burner). {_NFPA58_PROPANE_TEXT}"
            )
        )
        food_warnings.append(
            "WILDFIRE SMOKE + OUTDOOR COOKING: Heavy wildfire smoke (hazardous AQI) may make "
            "outdoor cooking unsafe — keep extra no-cook ready-to-eat backup food on hand."
            f"{smoke_propane_extra}"
        )
    elif v_dwelling == "house" and "outdoor_stove" in grid_set and dry_staples is None:
        food_warnings.append(
            "OUTDOOR STOVE PROPANE SAFETY: 21,500 BTU/lb yields ~2 hours per 1-lb cylinder on a "
            f"10,000 BTU/hr burner. {_NFPA58_PROPANE_TEXT}"
        )
    if "gas_range" in grid_set and "earthquake" in hazard_set:
        food_warnings.append(
            "EARTHQUAKE + GAS RANGE: Earthquakes can rupture gas supply lines — keep a "
            "non-sparking gas shutoff wrench accessible (shut off gas ONLY if you smell gas, hear "
            "hissing, or see a spinning meter) and store extra no-cook backup food in case gas "
            "must be shut off."
        )
    if (
        v_dwelling == "house"
        and "generator" in grid_set
        and not has_safe_offgrid_cooking
        and not (grid_set & {"gas_range", "wood_stove", "outdoor_stove"})
    ):
        food_warnings.append(
            "GENERATOR COOKING OPTION (VERIFY FUEL): A portable generator can power a single "
            "electric hot plate or kettle ONLY when operated outdoors >= 20 ft (6 m) with exhaust "
            "pointed away from all occupied buildings and sufficient stored fuel — keep the "
            "no-cook baseline until your generator fuel budget is verified."
        )

    if uncovered_cooking_days > 0:
        food_warnings.append(
            f"EXTENDED NO-COOK SHORTFALL ({uncovered_cooking_days} UNCOVERED DAYS, Days "
            f"{no_cook_days + 1}-{v_days}): No verified safe off-grid cooking capability is "
            "configured, so uncooked dry staples are NOT recommended. Covering beyond Day 14 "
            "requires either a verified safe outdoor cooking setup, an expanded ready-to-eat "
            "no-cook stock, or relocation."
        )

    infant_module: dict[str, Any] | None = None
    if v_infants > 0:
        infant_items: list[dict[str, Any]] = []
        formula_covered_days: int | None = None
        uncovered_formula_days: int = 0
        if v_infant_feeding in ("formula", "mixed"):
            formula_covered_days = stored_days
            uncovered_formula_days = max(0, v_days - stored_days)
            rtf_3d_low = 72 * v_infants
            rtf_3d_high = 96 * v_infants
            infant_items.append(
                _item(
                    "Sterile ready-to-feed single-serve infant formula (Days 1-3)",
                    (
                        f"~{rtf_3d_low}-{rtf_3d_high} fl oz total (~72-96 fl oz/infant, "
                        f"~24-32 fl oz/day reference) + clean single-use nipples"
                    ),
                    basis="judgment",
                    source="Stormlamp planning estimate (CDC / AAP infant feeding in emergencies)",
                    notes=(
                        "Planning reference ~24-32 fl oz/day — confirm against your infant's "
                        "actual daily oz and container yield. Sterile ready-to-feed needs 0 mixing "
                        "water and no boiling; safest choice during outages. If mixing powdered "
                        "formula for high-risk infants (< 2 months, premature, or "
                        "immunocompromised), follow CDC Cronobacter guidance (boiled water cooled "
                        "to >= 70 C / 158 F); discard prepared/opened formula after 2 hours "
                        "unrefrigerated or 1 hour once feeding starts."
                    ),
                )
            )
            if v_days > 3:
                extra_formula_days = stored_days - 3
                ext_low = extra_formula_days * 24 * v_infants
                ext_high = extra_formula_days * 32 * v_infants
                rtf_requirement = (
                    "REQUIRED to stay on sterile ready-to-feed (no verified safe water "
                    "heating/cleaning configured)"
                    if not has_safe_offgrid_cooking
                    else (
                        "Sterile ready-to-feed strongly preferred (REQUIRED over powder for "
                        "infants < 2 months, premature, or immunocompromised)"
                    )
                )
                infant_items.append(
                    _item(
                        (
                            f"Infant formula stock (Days 4-{stored_days}, "
                            f"{extra_formula_days} additional days)"
                        ),
                        (
                            f"~{ext_low}-{ext_high} fl oz equivalent (~24-32 fl oz/day per infant) "
                            "— sterile ready-to-feed preferred + sanitized bottles/disposable cups"
                        ),
                        basis="judgment",
                        source="Stormlamp planning estimate (CDC Cronobacter & infant feeding guidance)",
                        notes=(
                            f"{rtf_requirement}. Confirm exact quantities against your infant's "
                            "actual daily oz and container yield. Per CDC Cronobacter guidance, "
                            "powdered formula for high-risk infants (< 2 months, premature, or "
                            "immunocompromised) requires boiling water cooled to >= 70 C (158 F); "
                            "discard prepared bottles after 2 hours unrefrigerated or 1 hour once "
                            "feeding starts."
                        ),
                    )
                )
        else:
            infant_items.append(
                _item(
                    "Breastfeeding support & hygiene",
                    f"{v_infants} infant(s) — on-demand nursing + hand/pump hygiene supplies",
                    basis="authority",
                    source="CDC / AAP / WHO Infant and Young Child Feeding in Emergencies",
                    notes=(
                        "Breastfeeding protects infants from contaminated water; prioritize extra "
                        "hydration and calories for the nursing parent."
                    ),
                )
            )

        infant_rules = [
            "NEVER dilute infant formula to stretch supplies (can cause fatal hyponatremia and seizures).",
            "NO honey for infants under 12 months (infant botulism risk).",
            "NO plain supplemental water for infants under 6 months.",
            (
                "AAP SIDS-safe sleep: place infants under 12 months on a firm, flat, bare sleep "
                "surface in a wearable sleep sack — NO loose blankets, quilts, or adult sleeping bags."
            ),
            (
                "For newborns/infants under 3-6 months, do NOT self-dose OTC fever/pain "
                "medications — seek prompt medical evaluation for any fever."
            ),
        ]
        if v_infant_feeding in ("formula", "mixed"):
            infant_rules.append(
                "CDC formula safety: discard opened/prepared formula after 2 hours unrefrigerated "
                "or 1 hour once feeding starts; for high-risk infants (< 2 months, premature, or "
                "immunocompromised), use sterile ready-to-feed or mix powder with boiled water "
                ">= 70 C (158 F)."
            )
        infant_module = {
            "infants": v_infants,
            "feeding_mode": v_infant_feeding,
            "formula_covered_days": formula_covered_days,
            "uncovered_formula_days": uncovered_formula_days,
            "items": infant_items,
            "mandatory_rules": infant_rules,
        }

    pet_food_module: dict[str, Any] | None = None
    if total_pets > 0:
        pet_food_module = {
            "dogs": v_dogs,
            "dog_size": v_dog_size if v_dogs > 0 else None,
            "cats": v_cats,
            "items": [
                _item(
                    f"Pet food supply ({v_days} days)",
                    (
                        f"{v_days} days usual dry/wet food for {v_dogs} dog(s) & "
                        f"{v_cats} cat(s) + manual can opener"
                    ),
                    basis="judgment",
                    source="Stormlamp planning estimate (informed by ASPCA / Red Cross pet preparedness)",
                    notes="Keep in airtight waterproof containers; rotate regularly.",
                ),
                _item(
                    "Pet evacuation & identification kit",
                    "Sturdy carrier(s), spare leash/collar with ID tags, vaccination & microchip records",
                    basis="authority",
                    source="American Red Cross / FEMA Ready.gov Pet Disaster Preparedness",
                    notes="Required by most emergency pet-friendly shelters and boarding facilities.",
                ),
            ],
        }

    food_section: dict[str, Any] = {
        "daily_kcal": daily_kcal,
        "has_safe_offgrid_cooking": has_safe_offgrid_cooking,
        "no_cook_days": no_cook_days,
        "no_cook_weight_lb": no_cook_weight_lb,
        "staple_days": staple_days,
        "uncovered_cooking_days": uncovered_cooking_days,
        "dry_staples": dry_staples,
        "infant_feeding_module": infant_module,
        "pet_food_module": pet_food_module,
        "items": food_items,
        "warnings": food_warnings,
    }

    # --- 5. Tiered First-Aid & Trauma Kit ---
    tourniquet_count = 2 if eaters >= 4 else 1
    tier1_bleeding: list[dict[str, Any]] = [
        _item(
            "CoTCCC-recommended windlass tourniquet (CAT Gen 7 or SOFTT-W)",
            f"{tourniquet_count}x",
            basis="authority" if tourniquet_count == 1 else "judgment",
            source="CoTCCC / ACS Stop the Bleed",
            notes=(
                "Buy ONLY from the manufacturer, ACS Stop the Bleed, or an authorized medical "
                "dealer to avoid counterfeit failure. Take a Stop the Bleed class."
            ),
        ),
        _item(
            "Hemostatic or compressed wound-packing gauze",
            f"{tourniquet_count}x pack(s)",
            basis="authority" if tourniquet_count == 1 else "judgment",
            source="CoTCCC / ACS Stop the Bleed",
            notes="For junctional/deep bleeding where a tourniquet cannot be applied.",
        ),
        _item(
            "Pressure dressing (emergency trauma bandage)",
            f"{tourniquet_count}x",
            basis="authority" if tourniquet_count == 1 else "judgment",
            source="CoTCCC / ACS Stop the Bleed",
            notes="Maintains firm direct pressure over packed wounds.",
        ),
        _item(
            "Trauma adjuncts (nitrile gloves, trauma shears, permanent marker, thermal blanket)",
            "1x set (multiple glove pairs)",
            basis="authority",
            source="CoTCCC / ACS Stop the Bleed",
            notes=(
                "Write exact tourniquet application time on the strap/forehead. Skip sutures, "
                "chest decompression needles, and fish antibiotics."
            ),
        ),
    ]

    consumable_scale_note = (
        "Modest 2x refill pack for 30+ day autonomy (do not scale consumables linearly by day count)."
        if v_days >= 30
        else "Standard household baseline."
    )
    consumable_basis = "judgment" if v_days >= 30 else "authority"
    dressings_qty = "4x (2x refill pack)" if v_days >= 30 else "2x"
    gauze_qty = (
        "2x boxes (3x3 & 4x4) + 2x roller bandages + tape"
        if v_days >= 30
        else "1x box each (3x3 & 4x4) + roller bandage + tape"
    )
    ors_qty = (
        "20-30 WHO ORS packets + sugar/salt backup"
        if v_days >= 30
        else "10-12 WHO ORS packets + sugar/salt backup"
    )

    tier2_everyday: list[dict[str, Any]] = [
        _item(
            "5x9 inch absorbent compress dressings",
            dressings_qty,
            basis=consumable_basis,
            source="American Red Cross: Anatomy of a First Aid Kit",
            notes=consumable_scale_note,
        ),
        _item(
            "Sterile gauze pads, roller bandage, medical tape & assorted adhesive bandages",
            gauze_qty,
            basis=consumable_basis,
            source="American Red Cross: Anatomy of a First Aid Kit",
            notes=consumable_scale_note,
        ),
        _item(
            "Antiseptic wipes & antibiotic ointment packets",
            "2x packs" if v_days >= 30 else "1x pack",
            basis=consumable_basis,
            source="American Red Cross: Anatomy of a First Aid Kit",
            notes=consumable_scale_note,
        ),
        _item(
            "Digital thermometer, marked oral mL syringe, tweezers & instant cold pack",
            "1x kit",
            basis="authority",
            source="American Red Cross: Anatomy of a First Aid Kit",
            notes="Always measure liquid medicines with a marked oral mL syringe — never kitchen spoons.",
        ),
        _item(
            "Oral Rehydration Solution (WHO ORS packets)",
            ors_qty,
            basis="judgment",
            source="Stormlamp planning estimate (WHO/UNICEF Oral Rehydration Salts)",
            notes="Keep plain white sugar and table salt as backup using /emergency/calc#ors.",
        ),
        _item(
            "Age-appropriate OTC pain, fever & antihistamine medications",
            "1x household supply (check expiration dates)",
            basis="authority",
            source="American Red Cross: Anatomy of a First Aid Kit",
            notes=(
                "Verify weight-based mg/kg doses in verified manuals and /emergency/calc#dosing"
                + (
                    "; do NOT self-dose OTC meds for newborns/infants < 3-6 months."
                    if v_infants > 0
                    else "."
                )
            ),
        ),
    ]

    tier3_modules: list[dict[str, Any]] = []
    if "daily_rx_meds" in med_set:
        rx_note = (
            "American Red Cross baseline is >=7 days. For 14+ day planning, ask your prescriber "
            "or pharmacist about an emergency refill / 30-to-90-day supply — never invent or "
            "self-ration doses. Keep a printed medication list with dosages and pharmacy numbers."
            if v_days >= 14
            else (
                "Maintain at least a >=7-day backup supply plus a printed medication list "
                "and pharmacy contacts."
            )
        )
        tier3_modules.append(
            _item(
                "Daily prescription medications",
                ">=7-day baseline (coordinate prescriber/pharmacist refill for longer stays)",
                basis="authority",
                source="American Red Cross / CDC Prescription Preparedness",
                notes=rx_note,
            )
        )
    if "refrigerated_meds" in med_set:
        cold_chain_extra = (
            " Because your plan exceeds 28 days or includes extreme heat, budget active cold-chain "
            "power (/emergency/calc#power) or an early relocation trigger before meds exceed 86 F."
            if (v_days > 28 or "extreme_heat" in hazard_set)
            else " Use an insulated cooler with digital min/max thermometer (never freeze)."
        )
        tier3_modules.append(
            _item(
                "Refrigerated medications & insulin cold-chain kit",
                "Insulated cooler + min/max thermometer + cold-chain plan",
                basis="authority",
                source="FDA Information Regarding Insulin Storage and Switching",
                notes=(
                    "Insulin (FDA emergency guidance): vials/cartridges tolerate 59-86 F (15-30 C) "
                    "for up to 28 days; pump reservoirs 48 hours; pens vary — verify package insert. "
                    "Other refrigerated medications (biologics, liquid antibiotics) have shorter or "
                    "zero room-temp excursion limits — confirm exact limits with your pharmacist. "
                    f"Ice packs only last ~24-48 hours without powered refreezing.{cold_chain_extra}"
                ),
            )
        )
    if "severe_allergies_asthma" in med_set:
        spacer_note = " + valved holding chamber (spacer) for children" if v_children > 0 else ""
        ped_epi_note = (
            " Verify weight-based pediatric/junior epinephrine dose (0.15 mg vs 0.3 mg) with "
            "your prescriber."
            if v_children > 0
            else ""
        )
        neb_note = (
            " Zero backup power is configured: if relying on an electric nebulizer, ask your "
            "prescriber about an MDI + spacer backup or powered backup."
            if not has_usable_backup_power
            else ""
        )
        tier3_modules.append(
            _item(
                "Severe allergies & asthma emergency kit",
                f"2x unexpired epinephrine auto-injectors + spare rescue inhaler{spacer_note}",
                basis="authority",
                source="CDC / AAAAI Anaphylaxis & Asthma Emergency Guidance",
                notes=(
                    "Keep auto-injectors together and check all stored emergency food labels "
                    f"for allergens.{ped_epi_note}{neb_note}"
                ),
            )
        )
    if "powered_medical_device" in med_set:
        if not has_usable_backup_power:
            device_qty = (
                "Pre-outage assisted evacuation / powered shelter plan + "
                "utility medical-baseline enrollment"
            )
            device_notes = (
                "Zero backup power selected: powered medical equipment stops immediately at "
                "Hour 0 on grid loss. Arrange assisted evacuation or powered shelter before an "
                "outage, and audit measured Wh/day & surge W (/emergency/calc#power) before "
                "purchasing manufacturer-compatible backup."
            )
        else:
            device_qty = (
                "Manufacturer-compatible backup power + measured Wh/day & surge W audit "
                "(/emergency/calc#power) + utility medical-baseline enrollment"
            )
            device_notes = (
                "Verify exact Wh/day and surge W in /emergency/calc#power, test your device on "
                "manufacturer-compatible backup BEFORE an outage, keep spare masks/tubing, and "
                "set an explicit early relocation trigger before backup power depletes."
            )
        tier3_modules.append(
            _item(
                "Powered medical device continuity (CPAP, O2 concentrator, etc.)",
                device_qty,
                basis="authority",
                source="FDA / HHS ASPR Medical Device Power Outage Guidance",
                notes=device_notes,
            )
        )
    if v_children > 0 or v_infants > 0:
        infant_fever_note = (
            " For infants < 3-6 months, do NOT self-dose OTC fever meds — seek medical evaluation."
            if v_infants > 0
            else ""
        )
        tier3_modules.append(
            _item(
                "Pediatric dosing & care module",
                "Marked oral mL dosing syringes + current child weight log",
                basis="authority",
                source="AAP / WHO Pocket Book of Hospital Care for Children",
                notes=(
                    "Verify every mg/kg pediatric dose against manual pages and "
                    f"/emergency/calc#dosing.{infant_fever_note}"
                ),
            )
        )
    if v_pregnant > 0:
        tier3_modules.append(
            _item(
                "Clean-delivery obstetric backup kit",
                (
                    "Sterile cord ties/clamps, clean scissors, clean towels/chux pads, "
                    "newborn dry blanket & hat"
                ),
                basis="authority",
                source="WHO / Hesperian Clean Delivery & Stormlamp Cards OB1-OB4",
                notes="Keep packed and accessible; review Stormlamp Cards OB1-OB4 in /emergency/binder.",
            )
        )
    if total_pets > 0:
        tier3_modules.append(
            _item(
                "Pet first-aid & veterinary records module",
                "Vet contact card, vaccination/microchip records, pet Rx meds, cohesive wrap",
                basis="authority",
                source="AVMA / ASPCA Pet First Aid",
                notes="Never give human acetaminophen, ibuprofen, or xylitol-sweetened products to pets.",
            )
        )

    first_aid_section: dict[str, Any] = {
        "tier1_bleeding_control": tier1_bleeding,
        "tier2_everyday_medical": tier2_everyday,
        "tier3_household_modules": tier3_modules,
        "dosing_calc_url": "/emergency/calc#dosing",
        "ors_calc_url": "/emergency/calc#ors",
    }

    # --- 6. Sanitation & Hygiene Module (ALWAYS included) ---
    sanitation_items: list[dict[str, Any]] = [
        _item(
            "Waterless two-bucket emergency toilet & hygiene kit",
            (
                "2x 5-gal buckets (separate urine/solids) + snap-on seat lid + heavy-duty "
                "contractor bags (3-mil+) + absorbent cover (kitty litter/sawdust/ash) + "
                "toilet paper + hand sanitizer & soap"
            ),
            basis="judgment",
            source="Stormlamp Tier 0 Golden Minute Binder (Card B1)",
            notes=(
                "Essential when water pressure or municipal sewer fails (especially in "
                "apartments, during pumped-water outages, or >=14-day disruptions). Separating "
                "urine from solids controls odor and reduces waste volume."
            ),
        ),
    ]
    if v_infants > 0:
        diaper_stored_count = stored_days * 9 * v_infants
        diaper_resupply = (
            f" Plan diaper resupply for remaining {v_days - stored_days} days beyond Day 14 "
            "(or reusable cloth diapers with verified wash water)."
            if v_days > 14
            else ""
        )
        sanitation_items.append(
            _item(
                f"Infant diapers, wipes & sealed waste bags ({stored_days}-day stored window)",
                f"~{diaper_stored_count} diapers (~8-10/day per infant) + unscented wipes + sealed bags",
                basis="judgment",
                source="Stormlamp planning estimate (~8-10 diapers/day per infant)",
                notes=f"Adjust to your infant's actual daily diaper count and size.{diaper_resupply}",
            )
        )
    if v_cats > 0:
        litter_resupply = (
            f" Plan litter resupply beyond Day 14 for remaining {v_days - 14} days."
            if v_days > 14
            else ""
        )
        sanitation_items.append(
            _item(
                f"Cat litter & waste disposal ({stored_days}-day stored window)",
                f"{stored_days}-day litter supply for {v_cats} cat(s) + scoop + sealed waste bags",
                basis="judgment",
                source="Stormlamp planning estimate (ASPCA Pet Preparedness)",
                notes=f"Store litter in waterproof containers.{litter_resupply}",
            )
        )

    sanitation_notes: list[str] = [
        "Wash hands with soap and safe water (or >=60% alcohol sanitizer) after toilet use, "
        "diaper changes, pet waste handling, and before preparing food or formula."
    ]
    if v_dogs > 0:
        sanitation_notes.append(
            f"Pack {v_days}-day supply of dog waste bags to prevent sanitation hazards near shelter."
        )

    sanitation_section: dict[str, Any] = {
        "items": sanitation_items,
        "notes": sanitation_notes,
        "binder_card": "B1",
    }

    # --- 7. Power, Air, Heat/Cool & Hazard Modules ---
    core_items: list[dict[str, Any]] = [
        _item(
            "Hands-free lighting",
            f"{max(2, total_people)}x LED headlamps/flashlights + spare batteries",
            basis="judgment",
            source="Stormlamp planning estimate (FEMA Ready.gov: Build A Kit)",
            notes="Headlamps keep hands free for first aid, cooking, and evacuation.",
        ),
        _item(
            "Emergency alerts & radio",
            "1x battery or hand-crank NOAA Weather Radio",
            basis="authority",
            source="FEMA Ready.gov: Build A Kit",
            notes="Receives emergency broadcasts when cellular and internet networks are down.",
        ),
        _item(
            "Phone backup power",
            "1x charged USB power bank (10,000-20,000 mAh) + cables",
            basis="judgment",
            source="Stormlamp planning estimate (FEMA Ready.gov: Build A Kit)",
            notes="Keep charged for alerts, offline maps, and family check-ins.",
        ),
        _item(
            "Emergency cash & vital documents",
            "Small-bill cash + waterproof copies of IDs, insurance, medical & emergency contacts",
            basis="authority",
            source="FEMA Ready.gov: Build A Kit",
            notes="Card terminals and ATMs fail during grid outages.",
        ),
        _item(
            "Printed 0-watt emergency manual binder",
            "1x printed Stormlamp Golden Minute binder (/emergency/binder)",
            basis="judgment",
            source="Stormlamp Tier 0 Golden Minute Binder",
            notes="Works with zero electricity, zero screens, and zero network.",
        ),
    ]

    hazard_modules: list[dict[str, Any]] = []
    if "wildfire_smoke" in hazard_set:
        adult_n95_count = v_adults * 3
        child_n95_note = (
            "IMPORTANT: NO NIOSH-certified N95 respirators exist for children (poor facial seal) "
            "— protect children inside a filtered clean-air room or relocate early."
        )
        n95_item = (
            _item(
                "Adult-only NIOSH-certified N95 or P100 respirators",
                f"{adult_n95_count}x adult respirators (fit-checked)",
                basis="judgment",
                source="Stormlamp planning estimate (EPA / CDC Wildfire Smoke Guidance)",
                notes=f"For adults only. {child_n95_note}",
            )
            if v_adults > 0
            else _item(
                "Adult-only NIOSH-certified N95 or P100 respirators",
                "0x adult respirators (no adults in household)",
                basis="authority",
                source="NIOSH / CDC / EPA Wildfire Smoke Guidance",
                notes=child_n95_note,
            )
        )
        clean_room_note = (
            "Never use pre-2012 box fans lacking fused plugs/thermal cutoffs. "
            + (
                "WARNING: HEPA cleaners and box fans require electricity — with zero backup power "
                "selected, filtration will NOT run during a blackout; plan early relocation."
                if not has_usable_backup_power
                else (
                    "Set an early relocation trigger if smoke persists with high indoor "
                    "heat or respiratory symptoms."
                )
            )
        )
        hazard_modules.append(
            {
                "hazard": "wildfire_smoke",
                "title": "Wildfire Smoke & Indoor Clean-Air Room",
                "items": [
                    n95_item,
                    _item(
                        "Clean-air room filtration",
                        "HEPA air cleaner OR MERV-13 filter + UL/ETL-listed 2012-or-newer box fan",
                        basis="authority",
                        source="EPA: Wildfires and Indoor Air Quality (Create a Clean Room)",
                        notes=clean_room_note,
                    ),
                ],
            }
        )
    if "extreme_cold" in hazard_set:
        cold_items: list[dict[str, Any]] = [
            _item(
                "Passive cold-weather shelter gear (ages 1+)",
                f"{eaters}x cold-rated sleeping bags/blankets + thermal layers, hats & gloves",
                basis="judgment",
                source="Stormlamp planning estimate (FEMA / Red Cross Winter Storm Guidance)",
                notes=(
                    "Consolidate household into one interior room to retain body heat. "
                    "Pipes and stored water freeze below 0 C (32 F) — store water in an interior "
                    "insulated space and know your main water shutoff valve."
                ),
            ),
        ]
        if v_infants > 0:
            cold_items.append(
                _item(
                    "Infant cold-weather sleepwear (SIDS-safe)",
                    f"{v_infants}x wearable infant sleep sack(s) + snug thermal layers",
                    basis="authority",
                    source="AAP Safe Sleep Guidelines",
                    notes=(
                        "NO loose blankets, quilts, or adult sleeping bags for infants under "
                        "12 months (SIDS and suffocation hazard). Dress infant in snug layers + "
                        "wearable sleep sack on a firm, flat sleep surface."
                    ),
                )
            )
        cold_items.append(
            _item(
                "Battery-powered carbon monoxide (CO) alarms",
                "1x battery-backed CO alarm on every level (plus spare batteries)",
                basis="authority",
                source="CDC / CPSC Carbon Monoxide Prevention",
                notes=(
                    "NEVER heat indoors with a gas oven, charcoal grill, camp stove, or unvented "
                    "propane heater (lethal CO and fire hazard)."
                ),
            )
        )
        hazard_modules.append(
            {
                "hazard": "extreme_cold",
                "title": "Extreme Cold & Carbon Monoxide Safety",
                "items": cold_items,
            }
        )
    if "extreme_heat" in hazard_set:
        hazard_modules.append(
            {
                "hazard": "extreme_heat",
                "title": "Extreme Heat & Cooling Relocation Plan",
                "items": [
                    _item(
                        "Passive cooling & evaporative kit",
                        "Reflective window shade, spray bottle, damp cooling cloths & WHO ORS packets",
                        basis="judgment",
                        source="Stormlamp planning estimate (CDC / Red Cross Extreme Heat Guidance)",
                        notes=(
                            "Pair with +0.5 gal/person/day drinking water and /emergency/calc#ors. "
                            "Relocate early to an air-conditioned cooling center if indoor heat "
                            "rises dangerously."
                        ),
                    ),
                ],
            }
        )
    if "earthquake" in hazard_set:
        hazard_modules.append(
            {
                "hazard": "earthquake",
                "title": "Earthquake Immediate Safety & Grab-and-Go",
                "items": [
                    _item(
                        "Bedside shoes, headlamp & work gloves",
                        f"{max(1, eaters)}x sets placed beside every bed",
                        basis="judgment",
                        source="Stormlamp planning estimate (USGS / Earthquake Country Alliance)",
                        notes="Prevents glass and debris foot injuries during night earthquakes.",
                    ),
                    _item(
                        "Gas shutoff wrench & 3-day grab-and-go bag",
                        "1x non-sparking gas shutoff wrench (if gas service) + packed 3-day go-bag",
                        basis="authority",
                        source="FEMA / USGS Earthquake Preparedness",
                        notes=(
                            "Shut off gas ONLY if you smell gas, hear hissing, or see a spinning "
                            "meter; only the utility should restore service."
                        ),
                    ),
                ],
            }
        )
    if "hurricane_flood" in hazard_set:
        flood_items = [
            _item(
                "Waterproof evacuation & document kit",
                "Waterproof pouch for vital docs + 3-day grab-and-go bags + early evacuation route",
                basis="authority",
                source="FEMA / NOAA Hurricane Preparedness",
                notes=(
                    "Evacuate early when ordered. Turn Around Don't Drown: 6 in of moving water "
                    "knocks down adults and 12 in floats most vehicles."
                ),
            ),
        ]
        if v_private_well:
            flood_items.append(
                _item(
                    "Post-flood private well protection & testing",
                    "EPA flooded-well inspection, shock-chlorination & certified lab test before use",
                    basis="authority",
                    source="EPA: What to Do with Your Private Well After a Flood",
                    notes="Keep well out of service until verified safe (see water stop conditions).",
                )
            )
        hazard_modules.append(
            {
                "hazard": "hurricane_flood",
                "title": "Hurricane & Flood Evacuation Readiness",
                "items": flood_items,
            }
        )

    power_notes: list[str] = [
        "Audit critical loads (Wh/day, inverter efficiency, solar derate) in /emergency/calc#power."
    ]
    if "generator" in grid_set:
        if v_dwelling == "house":
            power_notes.append(
                "GENERATOR CO STANDOFF (CPSC): Run portable fuel generators outdoors >= 20 ft (6 m) "
                "downwind from all doors, windows, and vents; install battery-powered CO alarms "
                "on every level; never backfeed a wall outlet (use a transfer switch or heavy-duty "
                "outdoor cord)."
            )
        else:
            power_notes.append(
                "APARTMENT GENERATOR PROHIBITED: Portable fuel generators cannot run safely at an "
                "apartment (see hard conflicts)."
            )
    if v_private_well and has_any_backup_power:
        power_notes.append(
            "WELL PUMP POWER VERIFICATION: A 120 V battery station cannot start a 240 V deep well "
            "pump, and a fuel generator requires verified 240 V / locked-rotor surge capacity and "
            "transfer wiring before counting on backup power for well water."
        )
    if ("solar_battery" in grid_set or "portable_battery" in grid_set) and "extreme_cold" in hazard_set:
        power_notes.append(
            "SUB-ZERO LiFePO4 CHARGING LOCKOUT: NEVER charge LiFePO4 batteries at or below "
            "0 C (32 F) without a built-in internal battery heater (permanent lithium plating "
            "and fire hazard). Keep battery indoors or expect 0 Wh/day solar recharge during "
            "freezing snaps (/emergency/calc#power)."
        )

    hazards_and_power_section: dict[str, Any] = {
        "core_items": core_items,
        "hazard_modules": hazard_modules,
        "power_notes": power_notes,
        "power_calc_url": "/emergency/calc#power",
        "binder_url": "/emergency/binder",
    }

    # --- 8. Staged Action Roadmap (specific to selected flags, no double counting) ---
    stage1_med_parts: list[str] = []
    if "daily_rx_meds" in med_set:
        stage1_med_parts.append("7+ day Rx meds & printed medication list")
    if "severe_allergies_asthma" in med_set:
        stage1_med_parts.append("2x unexpired epinephrine auto-injectors & spare rescue inhaler")
    if "refrigerated_meds" in med_set:
        stage1_med_parts.append("insulated cold-chain cooler & min/max thermometer")
    if "powered_medical_device" in med_set:
        stage1_med_parts.append(
            "medical-device backup power & early relocation plan"
            if has_usable_backup_power
            else "Hour-0 assisted evacuation / powered shelter plan"
        )

    stages: list[dict[str, Any]] = [
        {
            "stage": 1,
            "title": "Days 1-3: Immediate & Evacuation-Ready",
            "actions": [
                f"Stage {stage1_3d_gal:.1f} gal ({stage1_3d_weight_lb:.1f} lb) ready drinking water.",
                (
                    "Pack 3 days of no-cook food, manual can opener, headlamps, NOAA radio, "
                    "cash, vital docs, waterless toilet essentials, and printed /emergency/binder."
                ),
                (
                    "Assemble Tier 1 bleeding-control kit (CoTCCC tourniquet + gauze) and "
                    "Tier 2 everyday first aid."
                ),
                *(
                    [
                        "Pack sterile ready-to-feed infant formula (0 mixing water), diapers, "
                        "and infant essentials."
                    ]
                    if (v_infants > 0 and v_infant_feeding in ("formula", "mixed"))
                    else (
                        ["Pack infant diapers, wipes, and breastfeeding hygiene essentials."]
                        if v_infants > 0
                        else []
                    )
                ),
                *(
                    [f"Stage household medical essentials: {'; '.join(stage1_med_parts)}."]
                    if stage1_med_parts
                    else []
                ),
                *(
                    ["Stage pet carriers, leashes, 3-day pet food, and vaccination/microchip records."]
                    if total_pets > 0
                    else []
                ),
            ],
        }
    ]

    if v_days >= 14:
        stage2_days_end = min(v_days, 14)
        stage2_extra_days = stage2_days_end - 3
        stage2_water = (
            f"Build stored water to {stored_water_gal:.1f} gal ({stored_water_weight_lb:.1f} lb) "
            f"OR stage 3 days ({stage1_3d_gal:.1f} gal / {stage1_3d_weight_lb:.1f} lb) plus a "
            "pre-identified apartment refill/relocation plan."
            if is_heavy_apartment_water
            else (
                f"Build stored ready water to full {stored_days}-day reserve: "
                f"{stored_water_gal:.1f} gal ({stored_water_weight_lb:.1f} lb)."
            )
        )
        stage2_extra_no_cook_lb = _round_half_up(stage2_extra_days * kcal_equiv * 2.0, 1)
        stage2_food = (
            f"Add {stage2_extra_days} additional days (Days 4-{stage2_days_end}) of no-cook food "
            f"(~{stage2_extra_no_cook_lb:.1f} lb added; ~{no_cook_weight_lb:.1f} lb total for "
            f"{no_cook_days} days)."
            if not has_safe_offgrid_cooking
            else (
                f"Stock Days 4-{stage2_days_end} ({stage2_extra_days} additional days) of "
                "shelf-stable staples and verify safe off-grid cooking fuel and ventilation."
            )
        )
        stage2_med_parts: list[str] = []
        if "daily_rx_meds" in med_set:
            stage2_med_parts.append("coordinate prescriber/pharmacist emergency Rx refill")
        if "refrigerated_meds" in med_set:
            stage2_med_parts.append(
                "verify refrigerated med excursion limits & active cooling/refreezing"
            )
        if "powered_medical_device" in med_set:
            stage2_med_parts.append(
                "confirm medical-device Wh/day backup & utility medical-baseline enrollment"
            )
        if "severe_allergies_asthma" in med_set:
            stage2_med_parts.append("audit stored emergency food labels for household allergens")

        stages.append(
            {
                "stage": 2,
                "title": f"Days 4-{stage2_days_end}: Two-Week Home Reserve",
                "actions": [
                    stage2_water,
                    stage2_food,
                    (
                        "Complete hazard-specific shelter readiness, waterless sanitation stock, "
                        "and backup power audit in /emergency/calc#power."
                    ),
                    *(
                        [f"Medical continuity: {'; '.join(stage2_med_parts)}."]
                        if stage2_med_parts
                        else []
                    ),
                ],
            }
        )

    if v_days > 14:
        stage3_med_parts: list[str] = []
        if "refrigerated_meds" in med_set:
            stage3_med_parts.append(
                "cold-chain power or relocation before Day 28 insulin / product excursion ceiling"
            )
        if "powered_medical_device" in med_set:
            stage3_med_parts.append("sustained medical-device power or early relocation")
        if "daily_rx_meds" in med_set:
            stage3_med_parts.append("prescriber/pharmacist refill continuity beyond 14 days")

        stages.append(
            {
                "stage": 3,
                "title": f"Days 15-{v_days}: Extended Sustainability & Replenishment",
                "actions": [
                    (
                        f"Transition from stored water to named refill/treatment source at "
                        f"{sustained_daily_liters:.1f} L/day ({sustained_daily_gal:.1f} gal/day, "
                        f"~{daily_haul_lb:.1f} lb/day) using haul containers, absolute <=1 micron "
                        "or cyst-certified NSF/ANSI 53/58 filter, and bleach "
                        "(/emergency/calc#water) or boiling."
                    ),
                    (
                        f"Maintain {staple_days}-day dry staple rotation "
                        f"({dry_staples['total_weight_lb']:.1f} lb) "
                        "+ micronutrient produce/multivitamins + cooking water & fuel reserves."
                        if (has_safe_offgrid_cooking and dry_staples is not None)
                        else (
                            f"Resolve {uncovered_cooking_days}-day cooking shortfall: verify "
                            "safe outdoor cooking, expand no-cook stock, or relocate by Day 14."
                        )
                    ),
                    *(
                        [
                            f"Arrange verified infant formula & diaper resupply beyond Day 14 "
                            f"(remaining {v_days - 14} days) or relocate."
                        ]
                        if (v_infants > 0 and v_infant_feeding in ("formula", "mixed"))
                        else []
                    ),
                    *(
                        [f"Establish extended medical continuity: {'; '.join(stage3_med_parts)}."]
                        if stage3_med_parts
                        else []
                    ),
                ],
            }
        )

    # --- 9. Shortfalls & What Runs Out First (severity-first, then earliest cliff) ---
    shortfalls: list[dict[str, Any]] = []

    if v_dwelling == "apartment" and "generator" in grid_set:
        shortfalls.append(
            {
                "id": "apartment_generator_conflict",
                "deadline": "Hour 0 (Hard Conflict)",
                "hours_until_cliff": 0,
                "severity": "critical",
                "title": "Portable fuel generator cannot run safely at an apartment",
                "detail": (
                    "Generators require >=20 ft (6 m) outdoor standoff from doors, windows, and "
                    "vents; never operate indoors, in a garage, or on a balcony."
                ),
            }
        )
    if v_dwelling == "apartment" and "outdoor_stove" in grid_set:
        shortfalls.append(
            {
                "id": "apartment_outdoor_stove_conflict",
                "deadline": "Hour 0 (Hard Conflict)",
                "hours_until_cliff": 0,
                "severity": "critical",
                "title": "Apartment outdoor stove/grill cannot run indoors or on any balcony",
                "detail": (
                    "NEVER use camp stoves or grills indoors or on ANY apartment balcony (open or "
                    "enclosed); check lease/fire code for ground-level outdoor cooking."
                    + (
                        " Food plan defaults to no-cook until a safe setup is verified."
                        if not has_safe_offgrid_cooking
                        else ""
                    )
                ),
            }
        )
    if v_dwelling == "apartment" and "wood_stove" in grid_set:
        shortfalls.append(
            {
                "id": "apartment_wood_stove_verify",
                "deadline": "Hour 0 (Verify Flue & Code)",
                "hours_until_cliff": 0,
                "severity": "critical",
                "title": "Apartment wood stove requires inspected flue & code verification",
                "detail": (
                    "Confirm inspected flue/chimney, lease/fire code compliance, and CO alarms "
                    "before counting on an apartment wood stove for heat or cooking."
                ),
            }
        )
    if v_private_well:
        shortfalls.append(
            {
                "id": "private_well_hour_0",
                "deadline": "Hour 0",
                "hours_until_cliff": 0,
                "severity": "warning",
                "title": "Private well pressure stops immediately on grid loss",
                "detail": (
                    "Electric well pumps stop when grid power fails unless backed up by verified "
                    "pump-rated power (a 120 V battery station cannot start a 240 V deep well pump; "
                    "even a fuel generator requires verified 240 V / starting-surge capacity and "
                    f"transfer wiring). Your {stored_days}-day store covers {stored_days} days "
                    "before refill/pump power is needed."
                ),
            }
        )
    if v_private_well and "hurricane_flood" in hazard_set:
        shortfalls.append(
            {
                "id": "flooded_well_contamination",
                "deadline": "Hour 0 / Post-Flood",
                "hours_until_cliff": 0,
                "severity": "critical",
                "title": "DO NOT DRINK from a flooded private well",
                "detail": (
                    "DO NOT DRINK from a flooded private well — keep it out of service until "
                    "inspected, shock-chlorinated, and lab-tested safe (EPA). Bleach and "
                    "household filters do NOT remove fuel, sewage chemicals, or heavy metals; "
                    "switch to an alternate known-safe water source or relocate."
                ),
            }
        )
    if "powered_medical_device" in med_set:
        if not has_usable_backup_power:
            shortfalls.append(
                {
                    "id": "powered_medical_device_zero_backup",
                    "deadline": "Hour 0 (Immediate)",
                    "hours_until_cliff": 0,
                    "severity": "critical",
                    "title": "Powered medical device stops immediately (zero backup power)",
                    "detail": (
                        "Zero backup power selected: powered medical equipment stops immediately "
                        "on grid loss; arrange pre-outage assisted evacuation/powered shelter and "
                        "utility medical-baseline enrollment."
                    ),
                }
            )
        else:
            shortfalls.append(
                {
                    "id": "powered_medical_device_battery",
                    "deadline": "Hours to Days (Backup Power Limit)",
                    "hours_until_cliff": 12,
                    "severity": "warning",
                    "title": "Powered medical device fails when backup power depletes",
                    "detail": (
                        "Verify manufacturer-compatible backup power and exact Wh/day + surge W "
                        "in /emergency/calc#power, enroll in utility medical-baseline alerts, "
                        "and relocate BEFORE backup reserve runs low."
                    ),
                }
            )
    if "wildfire_smoke" in hazard_set and not has_usable_backup_power:
        shortfalls.append(
            {
                "id": "wildfire_smoke_zero_power",
                "deadline": "Hour 0 (No Filtration Power)",
                "hours_until_cliff": 0,
                "severity": "critical",
                "title": "Clean-air room filtration will not run without backup power",
                "detail": (
                    "Clean-air room (HEPA / MERV-13 box fan) requires electricity — with zero "
                    "backup power selected, indoor filtration will NOT run during a blackout; "
                    "plan early relocation, especially with children, infants, or asthma."
                ),
            }
        )
    if "wildfire_smoke" in hazard_set and "extreme_heat" in hazard_set:
        shortfalls.append(
            {
                "id": "smoke_plus_heat_relocation",
                "deadline": "Hour 0 (Smoke + Heat Compounding)",
                "hours_until_cliff": 0,
                "severity": "critical",
                "title": "Wildfire smoke + extreme heat prevents safe window ventilation",
                "detail": (
                    "Closed windows trap lethal heat without AC while open windows admit hazardous "
                    "PM2.5 smoke — set an early relocation trigger to a filtered, cooled shelter."
                ),
            }
        )
    if "extreme_heat" in hazard_set and (
        v_infants > 0
        or v_pregnant > 0
        or "refrigerated_meds" in med_set
        or "powered_medical_device" in med_set
    ):
        shortfalls.append(
            {
                "id": "extreme_heat_vulnerable_relocation",
                "deadline": "Hour 0 (Extreme Heat)",
                "hours_until_cliff": 0,
                "severity": "critical",
                "title": "Extreme heat requires early relocation trigger for vulnerable household",
                "detail": (
                    "Infants, pregnant/nursing adults, refrigerated medications, and powered "
                    "medical devices face rapid heat danger without AC — relocate early to a "
                    "cooled shelter before indoor heat escalates."
                ),
            }
        )
    if "extreme_cold" in hazard_set and ("wood_stove" not in grid_set or v_dwelling == "apartment"):
        shortfalls.append(
            {
                "id": "extreme_cold_no_heat",
                "deadline": "Hours 6-24 (Indoor Freeze Risk)",
                "hours_until_cliff": 6,
                "severity": "critical",
                "title": "No verified grid-down indoor heat source during extreme cold",
                "detail": (
                    "No verified grid-down indoor heat source — if indoor temperature drops "
                    "toward 55 F (13 C), or 65 F (18 C) with infants/elderly, relocate to a "
                    "heated shelter; NEVER heat with a gas oven, camp stove, charcoal, or "
                    "unvented propane."
                ),
            }
        )
    if "refrigerated_meds" in med_set:
        is_critical_cold_chain = v_days > 28 or "extreme_heat" in hazard_set
        shortfalls.append(
            {
                "id": "refrigerated_meds_cold_chain",
                "deadline": (
                    "24-48 h (ice packs / >86 F / non-insulin) to Day 28 (insulin max)"
                    if is_critical_cold_chain
                    else "24-48 h (ice packs) / Day 28 (insulin 59-86 F)"
                ),
                "hours_until_cliff": 24,
                "severity": "critical" if is_critical_cold_chain else "warning",
                "title": "Cold-chain ceiling (insulin 28d at 59-86 F; non-insulin shorter)",
                "detail": (
                    "FDA insulin guidance allows 59-86 F up to 28 days for vials/cartridges "
                    "(pump reservoirs 48 h; pens vary). Other refrigerated meds (biologics, "
                    "antibiotics) often tolerate far less — confirm with pharmacist. Ice packs "
                    "last only ~24-48 h without powered refreezing; arrange active cooling or "
                    "early relocation."
                ),
            }
        )
    if v_infants > 0 and v_infant_feeding in ("formula", "mixed") and v_days > 14:
        shortfalls.append(
            {
                "id": "infant_formula_day_14",
                "deadline": "Day 14",
                "hours_until_cliff": 336,
                "severity": "critical",
                "title": (
                    f"Infant formula & safe feeding coverage ends at Day 14 "
                    f"({v_days - 14} days uncovered)"
                ),
                "detail": (
                    f"Infant formula & safe feeding coverage ends at Day 14 — remaining "
                    f"{v_days - 14} days require verified formula resupply or relocation; "
                    "NEVER dilute formula."
                ),
            }
        )
    if uncovered_cooking_days > 0:
        shortfalls.append(
            {
                "id": "uncovered_cooking_day_14",
                "deadline": "Day 14",
                "hours_until_cliff": 336,
                "severity": "critical",
                "title": f"No safe off-grid cooking for Days {no_cook_days + 1}-{v_days}",
                "detail": (
                    f"{uncovered_cooking_days} extended days cannot safely rely on uncooked dry "
                    "staples without a verified stove — expand no-cook food, verify safe outdoor "
                    "cooking, or plan relocation by Day 14."
                ),
            }
        )
    if v_dwelling == "house" and "outdoor_stove" in grid_set and "wildfire_smoke" in hazard_set:
        shortfalls.append(
            {
                "id": "outdoor_stove_smoke_dependency",
                "deadline": "During Hazardous AQI Smoke",
                "hours_until_cliff": 24,
                "severity": "warning",
                "title": "Wildfire smoke may block outdoor stove cooking",
                "detail": (
                    "Hazardous AQI smoke can make stepping outside to cook unsafe — NEVER bring "
                    "outdoor stoves indoors. Stock extra ready-to-eat no-cook buffer food."
                ),
            }
        )
    if "gas_range" in grid_set and "earthquake" in hazard_set:
        shortfalls.append(
            {
                "id": "gas_range_earthquake_dependency",
                "deadline": "Hour 0 (If Gas Line Ruptures)",
                "hours_until_cliff": 0,
                "severity": "warning",
                "title": "Earthquake may shut off natural gas range supply",
                "detail": (
                    "Keep a non-sparking gas shutoff wrench accessible (shut off gas ONLY if you "
                    "smell gas, hear hissing, or see a spinning meter) and store extra no-cook "
                    "backup food in case gas must be shut off."
                ),
            }
        )
    if "daily_rx_meds" in med_set and v_days >= 14:
        shortfalls.append(
            {
                "id": "daily_rx_refill_cliff",
                "deadline": "Day 7-14",
                "hours_until_cliff": 168,
                "severity": "warning",
                "title": "Prescription supply gap beyond 7-day baseline",
                "detail": (
                    "Ask your prescriber or pharmacist ahead of time about an emergency refill / "
                    "30-to-90-day supply — never invent or self-ration doses."
                ),
            }
        )
    if is_heavy_apartment_water:
        shortfalls.append(
            {
                "id": "apartment_water_weight",
                "deadline": f"Day {stored_days} (or Day 3 if space-limited)",
                "hours_until_cliff": 72,
                "severity": "warning",
                "title": f"Stored water weighs {stored_water_weight_lb:.1f} lb in an apartment",
                "detail": (
                    f"Full {stored_days}-day reserve ({stored_water_gal:.1f} gal) is heavy for "
                    f"small apartments — stage 3 days ({stage1_3d_gal:.1f} gal / "
                    f"{stage1_3d_weight_lb:.1f} lb) plus a verified refill/relocation plan."
                ),
            }
        )
    if needs_water_replenishment:
        apt_space_note = (
            f" (Space-limited apartments staging a 3-day reserve of {stage1_3d_gal:.1f} gal / "
            f"{stage1_3d_weight_lb:.1f} lb must begin refills by Day 3.)"
            if is_heavy_apartment_water
            else ""
        )
        shortfalls.append(
            {
                "id": "water_replenishment_day_14",
                "deadline": f"Day {stored_days}",
                "hours_until_cliff": 336,
                "severity": "warning",
                "title": f"Stored ready water exhausted at Day {stored_days}",
                "detail": (
                    f"Stored water is capped at {stored_days} days ({stored_water_gal:.1f} gal / "
                    f"{stored_water_weight_lb:.1f} lb). Beyond Day 14, switch to a named refill "
                    f"source at {sustained_daily_liters:.1f} L/day ({sustained_daily_gal:.1f} "
                    f"gal/day, ~{daily_haul_lb:.1f} lb/day) with filtration/disinfection or "
                    f"relocate.{apt_space_note}"
                ),
            }
        )
    if needs_water_replenishment and (daily_haul_lb > 60.0 or "powered_medical_device" in med_set):
        shortfalls.append(
            {
                "id": "heavy_daily_water_haul",
                "deadline": f"Days 15-{v_days} (Daily Water Haul)",
                "hours_until_cliff": 336,
                "severity": "warning",
                "title": f"Heavy daily water haul (~{daily_haul_lb:.1f} lb/day before containers)",
                "detail": (
                    f"Sustained water hauling at {sustained_daily_liters:.1f} L/day weighs "
                    f"~{daily_haul_lb:.1f} lb/day before container weight — requires a vehicle, "
                    "wheeled cart, physical helpers, or relocation."
                ),
            }
        )
    if ("solar_battery" in grid_set or "portable_battery" in grid_set) and "extreme_cold" in hazard_set:
        shortfalls.append(
            {
                "id": "subzero_lifepo4_lockout",
                "deadline": "Freezing Temps (<= 0 C / 32 F)",
                "hours_until_cliff": 12,
                "severity": "warning",
                "title": "Sub-zero LiFePO4 solar charging lockout",
                "detail": (
                    "LiFePO4 cells cannot be charged at or below freezing without an internal "
                    "heater — keep battery warm indoors or plan for 0 Wh/day solar recharge."
                ),
            }
        )

    # Sort strictly by severity (critical -> warning -> info), then earliest cliff chronologically
    shortfalls.sort(
        key=lambda item: (
            _SEVERITY_RANK.get(item["severity"], 99),
            int(item.get("hours_until_cliff", 99999)),
        )
    )

    # --- 10. Viability Tier & Headline Verdict ---
    critical_shortfalls = [s for s in shortfalls if s["severity"] == "critical"]
    warning_shortfalls = [s for s in shortfalls if s["severity"] == "warning"]
    if critical_shortfalls or conflicts:
        viability_tier = "not_viable"
        earliest_cliff = (
            critical_shortfalls[0]["deadline"]
            if critical_shortfalls
            else "Hour 0 (Configuration Conflict)"
        )
        if conflicts and v_days > 14:
            action_phrase = (
                "resolve safety conflicts and plan early relocation or verified resupply "
                "before covering extended days."
            )
        elif conflicts:
            action_phrase = (
                "resolve configuration safety conflicts or arrange verified backup/relocation "
                "before an outage."
            )
        elif v_days > 14:
            action_phrase = (
                "plan early relocation or verified resupply before covering extended days."
            )
        else:
            action_phrase = "arrange verified backup or early relocation before an outage."
        viability_verdict = (
            f"SHELTER-IN-PLACE NOT VIABLE FOR {v_days} DAYS AS CONFIGURED: "
            f"critical gaps begin at {earliest_cliff} — {action_phrase}"
        )
    elif warning_shortfalls:
        viability_tier = "verify_and_resupply"
        earliest_warn_cliff = warning_shortfalls[0]["deadline"]
        viability_verdict = (
            f"CAUTION — VERIFY DEPENDENCIES & RESUPPLY ({v_days} DAYS): "
            f"no immediate blocking safety conflicts, but {len(warning_shortfalls)} "
            f"operational dependency/resupply limit(s) begin at {earliest_warn_cliff} — "
            "verify equipment, water refill sources, and triggers before an outage."
        )
    else:
        viability_tier = "viable"
        stage_label = "Stage 1" if len(stages) == 1 else f"Stages 1-{len(stages)}"
        viability_verdict = (
            f"VIABLE WITH STAGED PREP ({v_days} DAYS): follow {stage_label} and verify "
            "local water/refill sources before an outage."
        )

    # --- 11. AI Refinement Handoff Prompt (5-8 crisp lines) ---
    hazards_label = ", ".join(v_hazards) if v_hazards else "none selected"
    meds_label = ", ".join(v_medical) if v_medical else "none selected"
    caps_label = ", ".join(v_grid_down) if v_grid_down else "none confirmed"
    top_shortfalls = "; ".join(s["title"] for s in shortfalls[:3]) if shortfalls else "none flagged"
    cooking_summary = (
        f"{no_cook_days}d no-cook (~{no_cook_weight_lb:.1f} lb) + "
        f"{staple_days}d dry staples ({dry_staples['total_weight_lb']:.1f} lb)"
        if (has_safe_offgrid_cooking and dry_staples is not None)
        else (
            f"{no_cook_days}d no-cook (~{no_cook_weight_lb:.1f} lb), "
            f"{uncovered_cooking_days}d uncovered without safe cooking"
        )
    )
    well_tag = " (private well)" if v_private_well else ""
    ai_refinement_lines = [
        (
            f"Household: {v_adults} adult(s) ({v_pregnant} pregnant/nursing), "
            f"{v_children} child(ren), {v_infants} infant(s) ({v_infant_feeding}), "
            f"{v_dogs} {v_dog_size} dog(s), {v_cats} cat(s); {v_dwelling}{well_tag}; "
            f"target {v_days} days."
        ),
        (
            f"Verified water: {daily_water_gal:.2f} gal/day ({daily_water_liters:.1f} L/day); "
            f"stored reserve capped at {stored_days}d = {stored_water_gal:.1f} gal "
            f"({stored_water_weight_lb:.1f} lb)"
            + (
                f"; Days 15-{v_days} Sphere target = {sustained_daily_liters:.1f} L/day."
                if needs_water_replenishment
                else "."
            )
        ),
        f"Verified food: {daily_kcal:,} kcal/day (ages 1+); plan = {cooking_summary}.",
        f"Hazards: {hazards_label} | Off-grid capabilities: {caps_label} | Medical flags: {meds_label}.",
        f"Verdict: {viability_verdict}",
        f"Top shortfalls/conflicts: {top_shortfalls}.",
        (
            "Keep these verified Stormlamp quantities and safety limits fixed — help me "
            "customize brands, meal ideas, allergies, what I already own, and a phased "
            "shopping budget."
        ),
    ]
    ai_refinement_prompt = "\n".join(ai_refinement_lines)

    # --- 12. Summary & Validated Manifest Source References ---
    summary = (
        f"{v_days}-day {v_dwelling} plan for {total_people} person(s)"
        + (f" and {total_pets} pet(s)" if total_pets > 0 else "")
        + f": {daily_water_gal:.2f} gal/day ({stored_water_gal:.1f} gal / {stored_water_weight_lb:.1f} lb "
        f"stored for {stored_days}d), {daily_kcal:,} kcal/day"
        + (f", {len(conflicts)} conflict(s)" if conflicts else "")
        + (f", {len(shortfalls)} key shortfall(s)." if shortfalls else ".")
    )

    source_refs: list[dict[str, Any]] = [
        {
            "doc_id": "fema-food-water-emergency",
            "page": None,
            "label": "FEMA/Red Cross: Food and Water in an Emergency",
            "search_query": "1 gallon per person per day two week water supply",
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
            "label": "Stormlamp Tier 0 Golden Minute Binder",
            "search_query": "tourniquet CO generator LiFePO4 clean delivery two bucket toilet",
        },
        {
            "doc_id": "jts-pcc-cpg-91",
            "page": None,
            "label": "JTS Prolonged Casualty Care (PCC) Guidelines (CPG ID: 91)",
            "search_query": "tourniquet hemorrhage wound packing prolonged field care",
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
                "search_query": "epinephrine insulin oral rehydration storage temperature",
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
                "hazards": list(v_hazards),
                "grid_down_capabilities": list(v_grid_down),
                "medical_needs": list(v_medical),
            },
            "viability_tier": viability_tier,
            "viability_verdict": viability_verdict,
            "summary": summary,
            "conflicts": conflicts,
            "water": water_section,
            "food": food_section,
            "first_aid": first_aid_section,
            "sanitation": sanitation_section,
            "hazards_and_power": hazards_and_power_section,
            "stages": stages,
            "shortfalls_and_deadlines": shortfalls,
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
        "Generate a deterministic, provenance-tagged offline household emergency preparedness and "
        "supply plan (3, 14, 30, 60, or 90 days). Computes FEMA/Red Cross/WHO/Sphere water "
        "reserves (capped at 14 days stored + Sphere 15 L/day extended treatment), complete "
        "UNHCR/WFP Table 2 2,100-kcal dry-staple vs no-cook food baskets, CoTCCC/Red Cross "
        "tiered first-aid, sanitation, hazard & power safety modules, a top-level viability "
        "verdict, severity-sorted shortfalls/conflicts, and an AI refinement prompt."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "days": {
                "type": "integer",
                "enum": list(ALLOWED_DURATIONS),
                "default": 14,
                "description": "Planning horizon in days (3, 14, 30, 60, or 90).",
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
                "description": "Number of infants (under 12 months; requires >=1 adult or caregiver).",
            },
            "infant_feeding": {
                "type": "string",
                "enum": list(ALLOWED_INFANT_FEEDING),
                "default": "breastfed",
                "description": (
                    "Infant feeding method ('breastfed', 'formula', or 'mixed'; "
                    "normalized to 'none' when infants == 0)."
                ),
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
                "description": "Typical dog size ('small' 15 lb, 'medium' 45 lb, 'large' 80 lb).",
            },
            "cats": {
                "type": "integer",
                "minimum": 0,
                "maximum": 10,
                "default": 0,
                "description": "Number of cats in household (10 lb planning weight each).",
            },
            "dwelling": {
                "type": "string",
                "enum": list(ALLOWED_DWELLINGS),
                "default": "house",
                "description": "Dwelling type ('apartment' or 'house').",
            },
            "private_well": {
                "type": "boolean",
                "default": False,
                "description": "True if household relies on an electrically pumped private well.",
            },
            "hazards": {
                "type": "array",
                "items": {"type": "string", "enum": list(ALLOWED_HAZARDS)},
                "default": [],
                "description": "Relevant regional hazards.",
            },
            "grid_down_capabilities": {
                "type": "array",
                "items": {"type": "string", "enum": list(ALLOWED_GRID_DOWN)},
                "default": [],
                "description": "Verified off-grid cooking or backup power capabilities.",
            },
            "medical_needs": {
                "type": "array",
                "items": {"type": "string", "enum": list(ALLOWED_MEDICAL_NEEDS)},
                "default": [],
                "description": "Household medical continuity needs.",
            },
        },
        "additionalProperties": False,
    },
}
