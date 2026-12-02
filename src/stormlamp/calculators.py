"""Deterministic offline emergency calculators with life-safety guardrails.

Every calculator is pure-Python, requires zero network or LLM access, validates all
inputs strictly (rejecting NaN, +/-inf, booleans passed as numbers, unknown units,
and out-of-range values with clear ``ValueError`` messages), verifies all numeric
outputs are finite, and returns a uniform JSON-serializable envelope with
authoritative manual source references.
"""

from __future__ import annotations

import math
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

CALCULATOR_NAMES: tuple[str, ...] = (
    "water_chlorination",
    "ors_recipe",
    "weight_dosing",
    "unit_conversion",
    "canning_altitude",
    "battery_autonomy",
)

# Exact physical conversion constants
LITERS_PER_US_GALLON = 3.785411784
LITERS_PER_US_QUART = LITERS_PER_US_GALLON / 4.0  # 0.946352946
LITERS_PER_US_CUP = LITERS_PER_US_GALLON / 16.0  # 0.2365882365
ML_PER_DROP = 0.05
ML_PER_US_TSP = 4.92892159375
KG_PER_LB = 0.45359237
METERS_PER_FOOT = 0.3048
FEET_PER_METER = 1.0 / METERS_PER_FOOT

# WHO/UNICEF Annex 12 homemade ORS constants per 1.0 L safe water (5.0 g per level tsp)
ORS_SUGAR_TSP_PER_LITER = 6.0
ORS_SUGAR_GRAMS_PER_LITER = 30.0
ORS_SALT_TSP_PER_LITER = 0.5
ORS_SALT_GRAMS_PER_LITER = 2.5

_WATER_VOLUME_UNIT_MAP: dict[str, str] = {
    "l": "L",
    "ml": "mL",
    "qt": "qt",
    "gal": "gal",
}

_ORS_VOLUME_UNIT_MAP: dict[str, str] = {
    "l": "L",
    "ml": "mL",
    "qt": "qt",
    "gal": "gal",
    "cup": "cup",
}

_VOLUME_TO_LITERS: dict[str, float] = {
    "L": 1.0,
    "mL": 0.001,
    "qt": LITERS_PER_US_QUART,
    "gal": LITERS_PER_US_GALLON,
    "cup": LITERS_PER_US_CUP,
}

_WEIGHT_UNIT_MAP: dict[str, str] = {
    "kg": "kg",
    "lb": "lb",
}

_ALTITUDE_UNIT_MAP: dict[str, str] = {
    "ft": "ft",
    "m": "m",
}

_CANNING_METHOD_MAP: dict[str, str] = {
    "pressure_dial": "pressure_dial",
    "pressure_weighted": "pressure_weighted",
    "water_bath": "water_bath",
}

_CONVERT_UNIT_MAP: dict[str, str] = {
    "lb": "lb",
    "kg": "kg",
    "f": "F",
    "c": "C",
}

_KITCHEN_SPOON_FRACTIONS: tuple[tuple[float, str], ...] = (
    (0.0, ""),
    (0.125, "1/8"),
    (0.25, "1/4"),
    (1.0 / 3.0, "1/3"),
    (0.5, "1/2"),
    (2.0 / 3.0, "2/3"),
    (0.75, "3/4"),
    (1.0, "1"),
)

_EIGHTH_FRACTION_LABELS: dict[int, str] = {
    0: "",
    1: "1/8",
    2: "1/4",
    3: "3/8",
    4: "1/2",
    5: "5/8",
    6: "3/4",
    7: "7/8",
}

_EPS = 1e-9


# ---------------------------------------------------------------------------
# Strict input validation & finite-output helpers
# ---------------------------------------------------------------------------


def _require_finite_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{name} must be a finite number (got {type(value).__name__})")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError(f"{name} must be finite (NaN and infinity are not allowed)")
    return num


def _require_positive_number(value: Any, name: str) -> float:
    num = _require_finite_number(value, name)
    if num <= 0.0:
        raise ValueError(f"{name} must be greater than 0 (got {num})")
    return num


def _require_range(
    value: Any,
    name: str,
    *,
    lo: float,
    hi: float,
    inclusive_lo: bool = True,
    inclusive_hi: bool = True,
) -> float:
    num = _require_finite_number(value, name)
    low_ok = num >= lo if inclusive_lo else num > lo
    high_ok = num <= hi if inclusive_hi else num < hi
    if not (low_ok and high_ok):
        lb = "[" if inclusive_lo else "("
        rb = "]" if inclusive_hi else ")"
        raise ValueError(f"{name} must be within {lb}{lo}, {hi}{rb} (got {num})")
    return num


def _require_int_range(value: Any, name: str, *, lo: int, hi: int) -> int:
    """Require an int or exact integral float (e.g. 4.0) within [lo, hi]; reject bools."""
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


def _normalize_choice(value: Any, mapping: dict[str, str], name: str) -> str:
    if not isinstance(value, str):
        allowed = ", ".join(sorted(set(mapping.values())))
        raise ValueError(f"{name} must be a string; allowed values: {allowed}")
    key = value.strip().lower()
    if key not in mapping:
        allowed = ", ".join(sorted(set(mapping.values())))
        raise ValueError(f"Unsupported {name} '{value}'. Allowed values: {allowed}")
    return mapping[key]


def _validate_finite_outputs(payload: dict[str, Any]) -> dict[str, Any]:
    """Recursively verify every numeric output in a calculator envelope is finite."""

    def _check(obj: Any, path: str) -> None:
        if isinstance(obj, bool) or obj is None or isinstance(obj, str):
            return
        if isinstance(obj, float):
            if not math.isfinite(obj):
                raise ValueError(f"Calculator produced non-finite output at '{path}': {obj}")
            return
        if isinstance(obj, int):
            return
        if isinstance(obj, dict):
            for k, v in obj.items():
                _check(v, f"{path}.{k}")
            return
        if isinstance(obj, list | tuple):
            for idx, item in enumerate(obj):
                _check(item, f"{path}[{idx}]")

    _check(payload, "payload")
    return payload


def _round_or_floor_value(
    val: float,
    *,
    min_decimals: int = 2,
    sigfigs: int = 3,
    round_down: bool = False,
) -> float:
    """Round or floor a number while preserving at least ``sigfigs`` for values < 1."""
    if not math.isfinite(val):
        raise ValueError(f"Non-finite numeric value encountered: {val}")
    if val == 0.0:
        return 0.0
    abs_v = abs(val)
    if abs_v >= 1.0:
        decimals = min_decimals
    else:
        exp = math.floor(math.log10(abs_v))
        decimals = max(min_decimals, sigfigs - 1 - exp)
    dec = Decimal(str(val))
    quant = Decimal(1).scaleb(-decimals)
    rounding = ROUND_FLOOR if round_down else ROUND_HALF_UP
    try:
        result = float(dec.quantize(quant, rounding=rounding))
    except InvalidOperation as exc:
        raise ValueError(f"Numeric value out of representable precision range: {val}") from exc
    if not math.isfinite(result):
        raise ValueError(f"Numeric rounding overflowed for value {val}")
    return result


def _format_clean_number(val: float) -> str:
    """Format a rounded float without trailing zeroes or awkward scientific notation."""
    if val == 0.0:
        return "0"
    dec = Decimal(str(val)).normalize()
    if -6 <= dec.adjusted() <= 12:
        text = format(dec, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text
    return f"{val:.3g}"


def _format_dose_sigfigs(val: float, *, round_down: bool = False) -> str:
    """Format mg doses preserving 3+ significant figures, with (X mcg) when 0 < mg < 1."""
    mg_val = _round_or_floor_value(val, min_decimals=2, sigfigs=3, round_down=round_down)
    mg_str = _format_clean_number(mg_val)
    if 0.0 < val < 1.0:
        mcg_val = _round_or_floor_value(
            mg_val * 1000.0,
            min_decimals=2,
            sigfigs=3,
            round_down=round_down,
        )
        mcg_str = _format_clean_number(mcg_val)
        return f"{mg_str} mg ({mcg_str} mcg)"
    return f"{mg_str} mg"


def _format_mixed_fraction(whole: int, frac_label: str) -> str:
    if whole > 0 and frac_label:
        return f"{whole} {frac_label}"
    if whole > 0:
        return str(whole)
    return frac_label or "0"


def _format_kitchen_tsp_ceil(tsp: float) -> str | None:
    """Format teaspoon volume rounded UP to the next practical US measuring spoon.

    Never rounds a tablespoon parenthetical DOWN below the teaspoon quantity.
    """
    if tsp < 0.10 - _EPS:
        return None
    whole = int(tsp + _EPS)
    rem = max(0.0, tsp - whole)
    chosen_frac = ""
    chosen_val = 0.0
    for val, label in _KITCHEN_SPOON_FRACTIONS:
        if val >= rem - _EPS:
            if val >= 1.0 - _EPS:
                whole += 1
                chosen_frac = ""
                chosen_val = 0.0
            else:
                chosen_frac = label
                chosen_val = val
            break
    tsp_str = f"{_format_mixed_fraction(whole, chosen_frac)} tsp"
    rounded_tsp = whole + chosen_val
    if rounded_tsp >= 3.0 - _EPS:
        whole_tbsp = int((rounded_tsp + _EPS) // 3.0)
        rem_tsp = max(0.0, rounded_tsp - whole_tbsp * 3.0)
        if rem_tsp <= _EPS:
            tsp_str += f" ({whole_tbsp} Tbsp)"
        else:
            rem_whole = int(rem_tsp + _EPS)
            rem_frac_num = max(0.0, rem_tsp - rem_whole)
            rem_frac_label = ""
            for val, label in _KITCHEN_SPOON_FRACTIONS:
                if val >= rem_frac_num - _EPS:
                    if val >= 1.0 - _EPS:
                        rem_whole += 1
                        rem_frac_label = ""
                    else:
                        rem_frac_label = label
                    break
            rem_str = f"{_format_mixed_fraction(rem_whole, rem_frac_label)} tsp"
            tsp_str += f" ({whole_tbsp} Tbsp + {rem_str})"
    return tsp_str


def _format_ors_sugar_spoon(tsp: float) -> str:
    """Format level teaspoon display for ORS sugar without duplicating ingredient name."""
    whole = int(tsp)
    rem = tsp - whole
    best_val, best_label = min(_KITCHEN_SPOON_FRACTIONS, key=lambda pair: abs(pair[0] - rem))
    adj_whole = whole
    if best_val >= 1.0 - _EPS:
        adj_whole += 1
        best_label = ""
        best_val = 0.0
    rounded_tsp = adj_whole + best_val
    spoon_core = f"{_format_mixed_fraction(adj_whole, best_label)} level tsp"
    tbsp_note = ""
    if rounded_tsp >= 3.0 - _EPS:
        whole_tbsp = int((rounded_tsp + _EPS) // 3.0)
        rem_tsp = max(0.0, rounded_tsp - whole_tbsp * 3.0)
        if rem_tsp <= 0.02:
            tbsp_note = f" ({whole_tbsp} level Tbsp)"
        else:
            tbsp = rounded_tsp / 3.0
            tbsp_note = f" (~{tbsp:.1f} level Tbsp)"
    if abs(tsp - rounded_tsp) <= 0.02:
        return f"{spoon_core}{tbsp_note}"
    return f"{tsp:.2f} level tsp (~{spoon_core}{tbsp_note})"


def _format_ors_salt_spoon_floor(tsp: float) -> str | None:
    """Floor salt volume DOWN to nearest 1/8 level tsp; return None below 1/8 tsp.

    NEVER rounds salt up, preventing accidental hypernatremia in small ORS batches.
    """
    if tsp < 0.125 - _EPS:
        return None
    eighths = math.floor((tsp + _EPS) * 8.0)
    if eighths <= 0:
        return None
    whole = eighths // 8
    frac_label = _EIGHTH_FRACTION_LABELS[eighths % 8]
    spoon_core = f"{_format_mixed_fraction(whole, frac_label)} level tsp"
    if eighths >= 24:
        whole_tbsp = eighths // 24
        rem_eighths = eighths % 24
        if rem_eighths == 0:
            spoon_core += f" ({whole_tbsp} level Tbsp)"
        else:
            rw = rem_eighths // 8
            rf = _EIGHTH_FRACTION_LABELS[rem_eighths % 8]
            spoon_core += f" ({whole_tbsp} level Tbsp + {_format_mixed_fraction(rw, rf)} level tsp)"
    return spoon_core


# ---------------------------------------------------------------------------
# 1. Water Chlorination (EPA Emergency Disinfection of Drinking Water)
# ---------------------------------------------------------------------------


def calc_water_chlorination(
    volume: float,
    volume_unit: str = "gal",
    bleach_percent: float = 6.0,
    cloudy: bool = False,
    cold_water: bool = False,
) -> dict[str, Any]:
    """Calculate emergency liquid household bleach dosing per EPA disinfection table."""
    vol = _require_positive_number(volume, "volume")
    unit = _normalize_choice(volume_unit, _WATER_VOLUME_UNIT_MAP, "volume_unit")
    pct = _require_range(bleach_percent, "bleach_percent", lo=1.0, hi=12.5)
    is_cloudy = _require_bool(cloudy, "cloudy")
    is_cold = _require_bool(cold_water, "cold_water")

    liters = vol * _VOLUME_TO_LITERS[unit]
    if not math.isfinite(liters):
        raise ValueError(f"volume overflowed when converted to liters (got {vol} {unit})")
    if liters < 0.25 - _EPS:
        raise ValueError(
            f"volume ({vol:g} {unit} = {liters:.4f} L) is below the 0.25 L (250 mL) safety minimum. "
            "Disinfect at least 1 quart / 1 liter (or >= 0.25 L) at a time to avoid dangerous "
            ">100 ppm single-drop over-chlorination."
        )
    if liters > 1000.0 + _EPS:
        raise ValueError(
            f"volume ({vol:g} {unit} = {liters:,.1f} L) exceeds the 1,000 L household batch "
            "disinfection table limit."
        )

    gallons = liters / LITERS_PER_US_GALLON

    # EPA 816-F-15-003 p. 1-2: compute clear drops FIRST, round UP (min 1), THEN double
    # once if water is cloudy/colored OR very cold.
    multiplier = 2 if (is_cloudy or is_cold) else 1
    clear_exact_drops = liters * 2.0 * (6.0 / pct)
    clear_drops = max(1, math.ceil(clear_exact_drops - _EPS))
    drops_recommended = clear_drops * multiplier
    exact_drops = clear_exact_drops * multiplier

    ml_recommended = round(drops_recommended * ML_PER_DROP, 2)
    tsp_recommended = round(ml_recommended / ML_PER_US_TSP, 3)
    kitchen_measure = _format_kitchen_tsp_ceil(ml_recommended / ML_PER_US_TSP)

    # Nominal applied chlorine dose assuming 0.05 mL/drop (1% NaOCl ~= 10 mg/mL),
    # NOT measured free chlorine residual after organic/turbidity water demand.
    nominal_applied_chlorine_mg_per_l = (ml_recommended * (pct * 10.0)) / liters
    wait_minutes = 60 if is_cold else 30

    measure_bits = f"{drops_recommended} drops ({ml_recommended:.2f} mL"
    if kitchen_measure is not None:
        measure_bits += f", ~{kitchen_measure}"
    measure_bits += ")"
    condition_parts: list[str] = []
    if is_cloudy:
        condition_parts.append("cloudy (pre-filtered)")
    else:
        condition_parts.append("clear")
    if is_cold:
        condition_parts.append("cold")
    condition_label = ", ".join(condition_parts)

    wait_note = (
        f"{wait_minutes} minutes (conservative cold-water safety margin beyond EPA's 30-min baseline)"
        if is_cold
        else f"{wait_minutes} minutes"
    )
    summary = (
        f"Add {measure_bits} of {pct:g}% unscented bleach to {vol:g} {unit} of {condition_label} "
        f"water (nominal applied chlorine ~{nominal_applied_chlorine_mg_per_l:.1f} mg/L assuming "
        f"0.05 mL/drop, not measured free residual), stir well, and wait {wait_note}."
    )

    steps: list[str] = []
    if is_cloudy:
        steps.append(
            "Filter cloudy water through a clean cloth, paper towel, or coffee filter FIRST and "
            "let sediment settle before adding bleach."
        )
    steps.extend(
        [
            (
                f"Verify bottle label states {pct:g}% sodium hypochlorite "
                "(plain, unscented liquid bleach only) and follow bottle drinking-water "
                "instructions if printed."
            ),
            (
                f"Measure and add {measure_bits} to {vol:g} {unit} ({liters:.2f} L) of water "
                f"(nominal applied dose ~{nominal_applied_chlorine_mg_per_l:.1f} mg/L assuming "
                "0.05 mL/drop; actual free residual is lower after water demand)."
            ),
            "Stir or shake thoroughly to mix completely.",
            (
                f"Let stand undisturbed for at least {wait_minutes} minutes before drinking"
                + (
                    " (60 min is a conservative cold-water safety margin beyond EPA's 30-min baseline)."
                    if is_cold
                    else "."
                )
            ),
            (
                "Check for a faint chlorine odor after waiting. If absent, repeat the dose once "
                "and wait 15 minutes — if still no chlorine odor after the repeat dose, DO NOT "
                "DRINK (use another water source or boil)."
            ),
        ]
    )

    warnings: list[str] = []
    if is_cloudy:
        warnings.append(
            "CLOUDY WATER: Pre-filter through a clean cloth, paper towel, or coffee filter FIRST "
            "before adding bleach; dose has been doubled (2x) per EPA 816-F-15-003. Cloth "
            "prefiltration and chlorine do NOT remove Cryptosporidium (boil or use an NSF 53/58 "
            "or <=1 micron filter if Cryptosporidium is suspected) and do NOT remove chemical, "
            "fuel, or heavy-metal contamination."
        )
    else:
        warnings.append(
            "CLOUDY / PATHOGEN / CHEMICAL LIMITS: If water is cloudy or colored, pre-filter "
            "through a clean cloth or coffee filter FIRST and double the bleach dose. Cloth "
            "prefiltration and chlorine do NOT remove Cryptosporidium (boil or use an NSF 53/58 "
            "or <=1 micron filter if suspected) and do NOT remove chemical, fuel, or heavy-metal "
            "contamination."
        )
    if is_cold:
        if is_cloudy:
            warnings.append(
                "COLD + CLOUDY WATER: EPA 816-F-15-003 doubles bleach once (2x) for cloudy, "
                "colored, or very cold water; wait time is extended to 60 minutes as a "
                "conservative cold-water safety margin beyond EPA's 30-minute baseline."
            )
        else:
            warnings.append(
                "COLD WATER: Bleach dose has been doubled (2x) per EPA 816-F-15-003 ('cloudy, "
                "colored, or very cold'), and wait time is extended to 60 minutes as a "
                "conservative cold-water safety margin beyond EPA's 30-minute baseline."
            )
    warnings.extend(
        [
            (
                "Use ONLY plain, unscented liquid sodium hypochlorite (NaOCl) bleach (never "
                "scented, splashless, gel, or color-safe bleach). NEVER mix bleach with ammonia, "
                "vinegar, or other acids/cleaners — doing so releases lethal chloramine or "
                "chlorine gas."
            ),
            (
                "FAINT CHLORINE ODOR CHECK: After waiting, water should have a faint chlorine "
                "odor. If absent, repeat the dose once and wait 15 minutes — if STILL no chlorine "
                "odor after the repeat dose, DO NOT DRINK (use another source or boil)."
            ),
            (
                "POTENCY & CONCENTRATION: Household bleach degrades after ~6-12 months in storage; "
                "follow bottle drinking-water instructions if printed. Non-EPA table strengths "
                "(e.g. 5.25%, 7.5%) use a concentration-scaled drop count (CDC lists 8 drops/gal "
                "across 5%-9% bleach for clear water)."
            ),
            (
                "BOILING IS PREFERRED whenever fuel is available: per EPA 816-F-15-003 p. 1, "
                "bring water to a rolling boil for 1 minute (3 minutes above 5,000 ft / 1,524 m; "
                "note CDC uses 6,500 ft / 2,000 m)."
            ),
        ]
    )

    return _validate_finite_outputs(
        {
            "calculator": "water_chlorination",
            "inputs": {
                "volume": vol,
                "volume_unit": unit,
                "bleach_percent": pct,
                "cloudy": is_cloudy,
                "cold_water": is_cold,
            },
            "results": {
                "volume_liters": round(liters, 4),
                "volume_gallons": round(gallons, 4),
                "clear_drops": clear_drops,
                "dose_multiplier": multiplier,
                "exact_drops": round(exact_drops, 3),
                "drops_recommended": drops_recommended,
                "ml_recommended": ml_recommended,
                "tsp_recommended": tsp_recommended,
                "kitchen_measure": kitchen_measure,
                "nominal_applied_chlorine_mg_per_l": round(nominal_applied_chlorine_mg_per_l, 2),
                "wait_minutes": wait_minutes,
            },
            "summary": summary,
            "steps": steps,
            "warnings": warnings,
            "source_refs": [
                {
                    "doc_id": "epa-emergency-water",
                    "page": 2,
                    "label": "EPA Emergency Disinfection of Drinking Water (p. 2 bleach table)",
                    "search_query": "bleach drops gallon 6% 8.25%",
                },
                {
                    "doc_id": "fema-food-water-emergency",
                    "page": None,
                    "label": "FEMA / Red Cross Food and Water in an Emergency",
                    "search_query": "disinfect water bleach",
                },
            ],
            "calc_url": "/emergency/calc#water",
        }
    )


# ---------------------------------------------------------------------------
# 2. WHO / UNICEF Homemade Oral Rehydration Solution (ORS)
# ---------------------------------------------------------------------------


def calc_ors_recipe(
    volume: float = 1.0,
    volume_unit: str = "L",
) -> dict[str, Any]:
    """Calculate WHO/UNICEF Annex 12 homemade ORS sugar and salt ratios for safe water."""
    vol = _require_positive_number(volume, "volume")
    unit = _normalize_choice(volume_unit, _ORS_VOLUME_UNIT_MAP, "volume_unit")

    liters = vol * _VOLUME_TO_LITERS[unit]
    if not math.isfinite(liters):
        raise ValueError(f"volume overflowed when converted to liters (got {vol} {unit})")
    if liters < 0.25 - _EPS:
        raise ValueError(
            f"volume ({vol:g} {unit} = {liters:.4f} L) is below the 0.25 L (250 mL) safety minimum "
            "for homemade ORS. Mix a full 1-liter batch and discard unused solution after 24 hours "
            "rather than risking dangerous salt over-measurement (hypernatremia)."
        )
    if liters > 100.0 + _EPS:
        raise ValueError(
            f"volume ({vol:g} {unit} = {liters:,.1f} L) exceeds the 100 L ORS batch limit "
            "(homemade ORS must be discarded after 24 hours)."
        )

    water_ml = liters * 1000.0
    sugar_tsp = ORS_SUGAR_TSP_PER_LITER * liters
    sugar_grams = ORS_SUGAR_GRAMS_PER_LITER * liters
    sugar_ml = sugar_tsp * 5.0
    salt_tsp = ORS_SALT_TSP_PER_LITER * liters
    salt_grams = ORS_SALT_GRAMS_PER_LITER * liters
    salt_ml = salt_tsp * 5.0

    sugar_display = _format_ors_sugar_spoon(sugar_tsp)
    salt_practical_spoon = _format_ors_salt_spoon_floor(salt_tsp)
    if salt_practical_spoon is None:
        salt_display = f"{salt_tsp:.2f} level tsp"
    else:
        floored_salt_tsp = math.floor((salt_tsp + _EPS) * 8.0) / 8.0
        if abs(salt_tsp - floored_salt_tsp) <= 0.005:
            salt_display = salt_practical_spoon
        else:
            salt_display = f"{salt_tsp:.2f} level tsp (round down to {salt_practical_spoon})"

    summary = (
        f"For {vol:g} {unit} ({liters:.2f} L) safe water: mix {sugar_display} white sugar "
        f"({sugar_grams:.1f} g) + {salt_display} table salt ({salt_grams:.1f} g)."
    )

    steps = [
        (
            f"Start with {vol:g} {unit} ({liters:.2f} L / {water_ml:.0f} mL) "
            "of boiled or disinfected safe water."
        ),
        f"Add {sugar_display} ({sugar_grams:.1f} g) of plain white granulated sugar (level spoon).",
        (
            f"Add {salt_display} ({salt_grams:.1f} g) of plain table salt, scraped flat "
            "(LEVEL spoon only — never round salt up)."
        ),
        "Stir until all sugar and salt dissolve completely.",
        (
            "Secondary safety cross-check — TASTE BEFORE GIVING: confirm the drink is NO saltier "
            "than tears (never rely on taste alone instead of exact level-spoon measurement), then "
            "give frequent small sips."
        ),
    ]

    warnings: list[str] = []
    if liters < 0.5 - _EPS:
        warnings.append(
            "SMALL BATCH WARNING (0.25-0.5 L): Measuring less than 1/4 level teaspoon of salt "
            "accurately is error-prone. Prefer mixing a full 1-liter batch and discarding any "
            "unused portion after 24 hours rather than risking over-salting."
        )
    if liters > 10.0 + _EPS:
        warnings.append(
            "LARGE BATCH WARNING (> 10 L): Discard unrefrigerated ORS after 24 hours. Only mix "
            "the amount that will be consumed within 24 hours."
        )
    warnings.extend(
        [
            (
                "LEVEL TEASPOONS ONLY: Scrape off each spoon flat — NEVER use heaped teaspoons, "
                "and NEVER round salt measurements up."
            ),
            (
                "SECONDARY SAFETY CROSS-CHECK — TASTE BEFORE GIVING: After exact level-spoon "
                "measurement, taste to confirm the solution is NO saltier than tears (never rely "
                "on taste alone in place of accurate level-spoon measurement). Excess salt can "
                "cause life-threatening hypernatremia (especially in infants and children)."
            ),
            "NEVER give honey to infants under 12 months (infant botulism risk); use plain sugar.",
            "Use boiled or properly disinfected safe drinking water only.",
            "Discard unused ORS after 24 hours at room temperature and mix a fresh batch.",
        ]
    )

    return _validate_finite_outputs(
        {
            "calculator": "ors_recipe",
            "inputs": {
                "volume": vol,
                "volume_unit": unit,
            },
            "results": {
                "water_liters": round(liters, 4),
                "water_ml": round(water_ml, 1),
                "sugar_tsp": round(sugar_tsp, 3),
                "sugar_grams": round(sugar_grams, 2),
                "sugar_ml": round(sugar_ml, 2),
                "salt_tsp": round(salt_tsp, 3),
                "salt_grams": round(salt_grams, 2),
                "salt_ml": round(salt_ml, 2),
                "sugar_display": sugar_display,
                "salt_display": salt_display,
                "salt_practical_spoon": salt_practical_spoon,
            },
            "summary": summary,
            "steps": steps,
            "warnings": warnings,
            "source_refs": [
                {
                    "doc_id": "who-pocket-pediatrics",
                    "page": None,
                    "label": "WHO Pocket Book of Hospital Care for Children (ORS preparation)",
                    "search_query": "homemade ORS 6 teaspoons sugar half teaspoon salt",
                },
                {
                    "doc_id": "msf-clinical-guidelines",
                    "page": None,
                    "label": "MSF Clinical Guidelines (Oral Rehydration Solution)",
                    "search_query": "oral rehydration solution ORS dehydration",
                },
                {
                    "doc_id": "hesperian-wtind",
                    "page": None,
                    "label": "Where There Is No Doctor (Rehydration Drink)",
                    "search_query": "rehydration drink sugar salt tears",
                },
            ],
            "calc_url": "/emergency/calc#ors",
        }
    )


# ---------------------------------------------------------------------------
# 3. Weight-Based Dosing Arithmetic Helper & Unit Converter
# ---------------------------------------------------------------------------


def calc_weight_dosing(
    weight: float,
    weight_unit: str = "kg",
    dose_mg_per_kg: float = 0.0,
    max_single_dose_mg: float | None = None,
    suspension_mg: float | None = None,
    suspension_ml: float | None = None,
    doses_per_day: int | float | None = None,
    max_daily_dose_mg: float | None = None,
) -> dict[str, Any]:
    """Pure mg/kg arithmetic multiplier and liquid suspension volume converter (not a prescriber)."""
    wt = _require_positive_number(weight, "weight")
    unit = _normalize_choice(weight_unit, _WEIGHT_UNIT_MAP, "weight_unit")
    mg_per_kg = _require_range(
        dose_mg_per_kg, "dose_mg_per_kg", lo=0.0, hi=10_000.0, inclusive_lo=False
    )

    max_single = (
        _require_range(
            max_single_dose_mg, "max_single_dose_mg", lo=0.0, hi=1e7, inclusive_lo=False
        )
        if max_single_dose_mg is not None
        else None
    )
    if (suspension_mg is None) != (suspension_ml is None):
        raise ValueError(
            "suspension_mg and suspension_ml must both be provided together (e.g., 160 mg per 5 mL)"
        )
    susp_mg = (
        _require_range(suspension_mg, "suspension_mg", lo=0.0, hi=1e6, inclusive_lo=False)
        if suspension_mg is not None
        else None
    )
    susp_ml = (
        _require_range(suspension_ml, "suspension_ml", lo=0.0, hi=1e4, inclusive_lo=False)
        if suspension_ml is not None
        else None
    )
    freq = (
        _require_int_range(doses_per_day, "doses_per_day", lo=1, hi=24)
        if doses_per_day is not None
        else None
    )
    max_daily = (
        _require_range(max_daily_dose_mg, "max_daily_dose_mg", lo=0.0, hi=1e7, inclusive_lo=False)
        if max_daily_dose_mg is not None
        else None
    )

    weight_kg = wt if unit == "kg" else wt * KG_PER_LB
    if not math.isfinite(weight_kg):
        raise ValueError(f"weight overflowed when converted to kg (got {wt} {unit})")
    if weight_kg < 0.5 - _EPS or weight_kg > 500.0 + _EPS:
        raise ValueError(
            f"weight must be between 0.5 kg (1.1 lb) and 500.0 kg (1,102.3 lb) "
            f"(got {weight_kg:.3f} kg)"
        )
    weight_lb = weight_kg / KG_PER_LB

    raw_single_dose_mg_exact = weight_kg * mg_per_kg
    if not math.isfinite(raw_single_dose_mg_exact):
        raise ValueError("Calculated single dose overflowed")

    if max_single is not None and raw_single_dose_mg_exact > max_single + _EPS:
        single_dose_mg_exact = max_single
        single_dose_cap_applied = True
    else:
        single_dose_mg_exact = raw_single_dose_mg_exact
        single_dose_cap_applied = False

    raw_single_dose_mg = _round_or_floor_value(
        raw_single_dose_mg_exact, min_decimals=2, sigfigs=3, round_down=False
    )
    single_dose_mg = _round_or_floor_value(
        single_dose_mg_exact,
        min_decimals=2,
        sigfigs=3,
        round_down=single_dose_cap_applied,
    )

    concentration_mg_per_ml: float | None = None
    single_dose_ml_exact: float | None = None
    single_dose_ml: float | None = None
    measurable_with_standard_syringe: bool | None = None
    if susp_mg is not None and susp_ml is not None:
        concentration_mg_per_ml = susp_mg / susp_ml
        if (
            not math.isfinite(concentration_mg_per_ml)
            or concentration_mg_per_ml < 1e-9
            or concentration_mg_per_ml > 1e9
        ):
            raise ValueError(
                f"Invalid suspension concentration from {susp_mg} mg / {susp_ml} mL "
                f"(must be within [1e-9, 1e9] mg/mL)"
            )
        single_dose_ml_exact = single_dose_mg_exact / concentration_mg_per_ml
        if not math.isfinite(single_dose_ml_exact) or single_dose_ml_exact > 1e9:
            raise ValueError("Calculated liquid suspension volume overflowed")
        single_dose_ml = _round_or_floor_value(
            single_dose_ml_exact,
            min_decimals=2 if single_dose_cap_applied else 3,
            sigfigs=3,
            round_down=single_dose_cap_applied,
        )
        measurable_with_standard_syringe = single_dose_ml_exact >= 0.1 - _EPS

    daily_total_mg_exact: float | None = None
    daily_total_mg: float | None = None
    daily_cap_exceeded = False
    max_per_dose_within_daily_cap_mg_exact: float | None = None
    max_per_dose_within_daily_cap_mg: float | None = None

    if freq is not None:
        daily_total_mg_exact = single_dose_mg_exact * freq
        if not math.isfinite(daily_total_mg_exact):
            raise ValueError("Calculated daily total dose overflowed")
        daily_total_mg = _round_or_floor_value(
            daily_total_mg_exact, min_decimals=2, sigfigs=3, round_down=False
        )
        if max_daily is not None and daily_total_mg_exact > max_daily + _EPS:
            daily_cap_exceeded = True
            max_per_dose_within_daily_cap_mg_exact = max_daily / freq
            max_per_dose_within_daily_cap_mg = _round_or_floor_value(
                max_per_dose_within_daily_cap_mg_exact,
                min_decimals=2,
                sigfigs=3,
                round_down=True,
            )
    elif max_daily is not None and single_dose_mg_exact > max_daily + _EPS:
        daily_cap_exceeded = True

    schedule_valid = not daily_cap_exceeded

    raw_dose_text = _format_dose_sigfigs(raw_single_dose_mg_exact, round_down=False)
    single_dose_text = _format_dose_sigfigs(
        single_dose_mg_exact, round_down=single_dose_cap_applied
    )
    ml_text = f"{_format_clean_number(single_dose_ml)} mL" if single_dose_ml is not None else None

    summary_parts = [f"Weight {weight_kg:.2f} kg ({weight_lb:.1f} lb) x {mg_per_kg:g} mg/kg = "]
    if single_dose_cap_applied:
        summary_parts.append(f"{single_dose_text}/dose (capped from {raw_dose_text})")
    else:
        summary_parts.append(f"{single_dose_text}/dose")
    if ml_text is not None and susp_mg is not None and susp_ml is not None:
        summary_parts.append(f" ({ml_text} at {susp_mg:g} mg/{susp_ml:g} mL)")
    if daily_total_mg_exact is not None and freq is not None:
        daily_text = _format_dose_sigfigs(daily_total_mg_exact, round_down=False)
        summary_parts.append(f"; {freq}x/day = {daily_text}/day")
        if daily_cap_exceeded and max_daily is not None:
            summary_parts.append(
                f" [INVALID SCHEDULE: EXCEEDS {_format_dose_sigfigs(max_daily)}/day MAX]"
            )
    elif daily_cap_exceeded and max_daily is not None:
        summary_parts.append(
            f" [INVALID SCHEDULE: EXCEEDS {_format_dose_sigfigs(max_daily)}/day MAX]"
        )
    summary = "".join(summary_parts) + "."

    steps: list[str] = [
        f"Convert weight: {wt:g} {unit} = {weight_kg:.2f} kg ({weight_lb:.1f} lb).",
        f"Multiply: {weight_kg:.2f} kg x {mg_per_kg:g} mg/kg = {raw_dose_text}.",
    ]
    if single_dose_cap_applied and max_single is not None:
        steps.append(
            f"Apply single-dose cap: min({raw_dose_text}, {_format_dose_sigfigs(max_single)}) "
            f"= {single_dose_text}."
        )
    if (
        concentration_mg_per_ml is not None
        and ml_text is not None
        and susp_mg is not None
        and susp_ml is not None
    ):
        conc_text = _format_clean_number(
            _round_or_floor_value(concentration_mg_per_ml, min_decimals=2, sigfigs=4)
        )
        steps.append(
            f"Convert to liquid volume ({susp_mg:g} mg / {susp_ml:g} mL = {conc_text} mg/mL): "
            f"{single_dose_text} / {conc_text} mg/mL = {ml_text} (measure ONLY with a marked mL "
            "oral syringe)."
        )
    if daily_total_mg_exact is not None and freq is not None:
        daily_text = _format_dose_sigfigs(daily_total_mg_exact, round_down=False)
        steps.append(f"Daily total ({freq} doses/day): {single_dose_text} x {freq} = {daily_text}/day.")

    warnings: list[str] = []
    if weight_kg < 1.5 or weight_kg > 200.0:
        warnings.append(
            f"EXTREME WEIGHT ALERT: Converted weight is {weight_kg:.2f} kg ({weight_lb:.1f} lb). "
            "Double-check kg vs lb unit selection before giving any medication!"
        )
    if single_dose_cap_applied and max_single is not None:
        warnings.append(
            f"SINGLE-DOSE CAP APPLIED: Uncapped calculation ({raw_dose_text}) exceeded "
            f"max_single_dose_mg ({_format_dose_sigfigs(max_single)}) and was capped at "
            f"{single_dose_text}."
        )
    if daily_cap_exceeded and max_daily is not None:
        if (
            freq is not None
            and daily_total_mg_exact is not None
            and max_per_dose_within_daily_cap_mg_exact is not None
        ):
            max_per_dose_text = _format_dose_sigfigs(
                max_per_dose_within_daily_cap_mg_exact, round_down=True
            )
            daily_text = _format_dose_sigfigs(daily_total_mg_exact, round_down=False)
            warnings.append(
                f"INVALID SCHEDULE — DAILY MAXIMUM EXCEEDED: {freq} doses/day totals "
                f"{daily_text}/day, exceeding max_daily_dose_mg ({_format_dose_sigfigs(max_daily)}"
                f"/day)! Do NOT administer this schedule — reduce individual dose "
                f"(<= {max_per_dose_text}/dose) or frequency and re-verify directly on the "
                "manual page."
            )
        else:
            warnings.append(
                f"INVALID SCHEDULE — DAILY MAXIMUM EXCEEDED: Even a single dose "
                f"({single_dose_text}) exceeds max_daily_dose_mg "
                f"({_format_dose_sigfigs(max_daily)}/day)! Do NOT administer — re-verify dose "
                "and weight immediately on the manual page."
            )
    if single_dose_ml_exact is not None and ml_text is not None:
        if single_dose_ml_exact > 30.0:
            warnings.append(
                f"UNUSUALLY LARGE LIQUID DOSE (> 30 mL): Calculated volume is {ml_text}. "
                "Double-check mg/kg, weight unit (lb vs kg), and bottle concentration (mg per mL)!"
            )
        elif single_dose_ml_exact < 0.1 - _EPS:
            warnings.append(
                f"SUB-MEASURABLE LIQUID VOLUME (< 0.1 mL): Calculated volume is {ml_text}, which "
                "cannot be reliably measured with a standard oral syringe — verify bottle "
                "concentration/dilution or use a 1 mL tuberculin syringe ONLY if clinically verified!"
            )
        elif single_dose_ml_exact < 0.2 - _EPS:
            warnings.append(
                f"VERY SMALL LIQUID VOLUME (< 0.2 mL): Calculated volume is {ml_text}. "
                "Requires a 1 mL oral/tuberculin syringe; verify bottle concentration!"
            )
    warnings.extend(
        [
            (
                "ARITHMETIC HELPER ONLY — NOT A PRESCRIBER: Verify drug indication, exact mg/kg, "
                "age/renal/hepatic contraindications, and max daily limit directly on the manual "
                "page (msf-essential-drugs / who-pocket-pediatrics)."
            ),
            (
                "Check the bottle label concentration (mg per mL) carefully — infant drops and "
                "children's suspensions frequently have different strengths."
            ),
            (
                "ALWAYS measure oral liquid medications ONLY in mL using a marked oral syringe — "
                "NEVER use teaspoons or household spoons (AAP dosing safety standard)."
            ),
        ]
    )

    return _validate_finite_outputs(
        {
            "calculator": "weight_dosing",
            "inputs": {
                "weight": wt,
                "weight_unit": unit,
                "dose_mg_per_kg": mg_per_kg,
                "max_single_dose_mg": max_single,
                "suspension_mg": susp_mg,
                "suspension_ml": susp_ml,
                "doses_per_day": freq,
                "max_daily_dose_mg": max_daily,
            },
            "results": {
                "weight_kg": round(weight_kg, 3),
                "weight_lb": round(weight_lb, 2),
                "raw_single_dose_mg": raw_single_dose_mg,
                "single_dose_mg": single_dose_mg,
                "single_dose_display": single_dose_text,
                "single_dose_cap_applied": single_dose_cap_applied,
                "concentration_mg_per_ml": (
                    _round_or_floor_value(concentration_mg_per_ml, min_decimals=4, sigfigs=4)
                    if concentration_mg_per_ml is not None
                    else None
                ),
                "single_dose_ml": single_dose_ml,
                "measurable_with_standard_syringe": measurable_with_standard_syringe,
                "daily_total_mg": daily_total_mg,
                "daily_cap_exceeded": daily_cap_exceeded,
                "schedule_valid": schedule_valid,
                "max_per_dose_within_daily_cap_mg": max_per_dose_within_daily_cap_mg,
            },
            "summary": summary,
            "steps": steps,
            "warnings": warnings,
            "source_refs": [
                {
                    "doc_id": "msf-essential-drugs",
                    "page": None,
                    "label": "MSF Essential Drugs Practical Guidelines",
                    "search_query": "dosage mg/kg pediatric weight suspension",
                },
                {
                    "doc_id": "who-pocket-pediatrics",
                    "page": None,
                    "label": "WHO Pocket Book of Hospital Care for Children (Drug Dosages)",
                    "search_query": "drug dosages mg/kg weight children",
                },
                {
                    "doc_id": "msf-clinical-guidelines",
                    "page": None,
                    "label": "MSF Clinical Guidelines",
                    "search_query": "pediatric dosing mg/kg",
                },
            ],
            "calc_url": "/emergency/calc#dosing",
        }
    )


def convert_units(
    value: float,
    from_unit: str,
    to_unit: str,
) -> dict[str, Any]:
    """Convert weight (lb <-> kg) or temperature (F <-> C) with strict dimension checks."""
    val = _require_finite_number(value, "value")
    src = _normalize_choice(from_unit, _CONVERT_UNIT_MAP, "from_unit")
    dst = _normalize_choice(to_unit, _CONVERT_UNIT_MAP, "to_unit")

    weight_units = {"lb", "kg"}
    temp_units = {"F", "C"}
    same_dim = (src in weight_units and dst in weight_units) or (
        src in temp_units and dst in temp_units
    )
    if not same_dim:
        raise ValueError(
            f"Incompatible units: cannot convert '{src}' to '{dst}' "
            "(supported pairs: lb <-> kg, F <-> C)"
        )

    if src in weight_units:
        if val < 0.0 or val > 1e6:
            raise ValueError(f"Weight value must be within [0, 1000000] {src} (got {val} {src})")
    elif src == "C":
        if val < -273.15 - _EPS or val > 1000.0 + _EPS:
            raise ValueError(
                f"Temperature in C must be within [-273.15, 1000.0] C (got {val} C)"
            )
    else:  # src == "F"
        if val < -459.67 - _EPS or val > 1832.0 + _EPS:
            raise ValueError(
                f"Temperature in F must be within [-459.67, 1832.0] F (got {val} F)"
            )

    if src == dst:
        converted = val
        formula = f"{val:g} {src} = {converted:g} {dst}"
    elif src == "lb" and dst == "kg":
        converted = val * KG_PER_LB
        formula = f"{val:g} lb x {KG_PER_LB} = {converted:.3f} kg"
    elif src == "kg" and dst == "lb":
        converted = val / KG_PER_LB
        formula = f"{val:g} kg / {KG_PER_LB} = {converted:.3f} lb"
    elif src == "F" and dst == "C":
        converted = (val - 32.0) * (5.0 / 9.0)
        formula = f"({val:g} F - 32) x 5/9 = {converted:.2f} C"
    else:  # src == "C" and dst == "F"
        converted = (val * (9.0 / 5.0)) + 32.0
        formula = f"({val:g} C x 9/5) + 32 = {converted:.2f} F"

    rounded = round(converted, 3 if src in weight_units else 2)
    warnings: list[str] = []
    if src in weight_units:
        warnings.append(
            "Always confirm kg vs lb on dosing tables — confusing pounds for kilograms causes a "
            "2.2x dosing error."
        )
    else:
        temp_c = val if src == "C" else (val - 32.0) * (5.0 / 9.0)
        if temp_c >= 38.0 - _EPS:
            warnings.append(
                f"Fever range ({temp_c:.1f} C / {(temp_c * 9.0 / 5.0 + 32.0):.1f} F): "
                "check fever danger signs (especially in infants < 3 months)."
            )
        elif temp_c <= 35.0 + _EPS:
            warnings.append(
                f"Hypothermia range if measuring body temperature ({temp_c:.1f} C / "
                f"{(temp_c * 9.0 / 5.0 + 32.0):.1f} F)."
            )

    return _validate_finite_outputs(
        {
            "calculator": "unit_conversion",
            "inputs": {
                "value": val,
                "from_unit": src,
                "to_unit": dst,
            },
            "results": {
                "value": val,
                "from_unit": src,
                "to_unit": dst,
                "converted_value": rounded,
            },
            "summary": f"{val:g} {src} = {rounded:g} {dst}",
            "steps": [formula],
            "warnings": warnings,
            "source_refs": [
                {
                    "doc_id": "who-pocket-pediatrics",
                    "page": None,
                    "label": "WHO Pocket Book of Hospital Care for Children (Metric Clinical Reference)",
                    "search_query": "weight kg temperature fever hypothermia",
                },
                {
                    "doc_id": "msf-essential-drugs",
                    "page": None,
                    "label": "MSF Essential Drugs Practical Guidelines (Metric Dosing & Weights)",
                    "search_query": "weight kg dosing conversion",
                },
            ],
            "calc_url": "/emergency/calc#units",
        }
    )


# ---------------------------------------------------------------------------
# 4. USDA AIB 539 Canning Altitude & EPA Altitude Boiling
# ---------------------------------------------------------------------------


def calc_canning_altitude(
    altitude: float,
    altitude_unit: str = "ft",
    canning_method: str = "pressure_dial",
    base_water_bath_minutes: int | float | None = None,
) -> dict[str, Any]:
    """Calculate USDA AIB 539 altitude canning adjustments and EPA/USDA boiling times."""
    alt = _require_finite_number(altitude, "altitude")
    unit = _normalize_choice(altitude_unit, _ALTITUDE_UNIT_MAP, "altitude_unit")
    method = _normalize_choice(canning_method, _CANNING_METHOD_MAP, "canning_method")

    altitude_ft = alt if unit == "ft" else alt * FEET_PER_METER
    altitude_m = alt if unit == "m" else alt * METERS_PER_FOOT
    if not math.isfinite(altitude_ft) or not math.isfinite(altitude_m):
        raise ValueError(f"altitude overflowed during unit conversion (got {alt} {unit})")

    if altitude_ft < -300.0 - _EPS or altitude_ft > 20_000.0 + _EPS:
        raise ValueError(
            f"altitude must be between -300 ft (-91.4 m) and 20,000 ft (6,096 m) "
            f"(got {altitude_ft:.1f} ft)"
        )

    base_wb_min: int | None = None
    if method == "water_bath":
        if base_water_bath_minutes is None:
            raise ValueError(
                "base_water_bath_minutes is required when canning_method is 'water_bath'"
            )
        base_wb_min = _require_int_range(
            base_water_bath_minutes, "base_water_bath_minutes", lo=1, hi=600
        )
    elif base_water_bath_minutes is not None:
        base_wb_min = _require_int_range(
            base_water_bath_minutes, "base_water_bath_minutes", lo=1, hi=600
        )

    pressure_psi: int | None = None
    water_bath_added_minutes: int | None = None
    adjusted_water_bath_minutes: int | None = None
    exceeds_usda_table = altitude_ft > 10_000.0 + _EPS

    if method == "pressure_dial":
        if altitude_ft <= 2_000.0 + _EPS:
            pressure_psi, band = 11, "0-2,000 ft"
        elif altitude_ft <= 4_000.0 + _EPS:
            pressure_psi, band = 12, "2,001-4,000 ft"
        elif altitude_ft <= 6_000.0 + _EPS:
            pressure_psi, band = 13, "4,001-6,000 ft"
        elif altitude_ft <= 8_000.0 + _EPS:
            pressure_psi, band = 14, "6,001-8,000 ft"
        elif altitude_ft <= 10_000.0 + _EPS:
            pressure_psi, band = 15, "8,001-10,000 ft"
        else:
            band = "> 10,000 ft (exceeds calculator & USDA table limit)"
    elif method == "pressure_weighted":
        if altitude_ft <= 1_000.0 + _EPS:
            pressure_psi, band = 10, "0-1,000 ft"
        elif altitude_ft <= 10_000.0 + _EPS:
            pressure_psi, band = 15, "1,001-10,000 ft"
        else:
            band = "> 10,000 ft (exceeds calculator & USDA table limit)"
    else:  # water_bath (HIGH-ACID ONLY)
        if altitude_ft <= 1_000.0 + _EPS:
            water_bath_added_minutes, band = 0, "0-1,000 ft"
        elif altitude_ft <= 3_000.0 + _EPS:
            water_bath_added_minutes, band = 5, "1,001-3,000 ft"
        elif altitude_ft <= 6_000.0 + _EPS:
            water_bath_added_minutes, band = 10, "3,001-6,000 ft"
        elif altitude_ft <= 8_000.0 + _EPS:
            water_bath_added_minutes, band = 15, "6,001-8,000 ft"
        elif altitude_ft <= 10_000.0 + _EPS:
            water_bath_added_minutes, band = 20, "8,001-10,000 ft"
        else:
            band = "> 10,000 ft (exceeds calculator & USDA table limit)"
        if water_bath_added_minutes is not None and base_wb_min is not None:
            adjusted_water_bath_minutes = base_wb_min + water_bath_added_minutes

    # EPA 816-F-15-003 p. 1: 1 min rolling boil; 3 min above 5,000 ft (1,524 m)
    # (more conservative than CDC's 6,500 ft / 2,000 m threshold).
    epa_boil_min = 3 if altitude_ft > 5_000.0 + _EPS else 1

    # USDA AIB 539 p. 5: 10 min below 1,000 ft; +1 min per 1,000 ft at and above 1,000 ft
    usda_suspect_boil_min = (
        10 if altitude_ft < 1_000.0 - _EPS else 10 + int((altitude_ft + _EPS) // 1_000.0)
    )

    if exceeds_usda_table:
        summary = (
            f"At {altitude_ft:,.0f} ft ({altitude_m:,.0f} m): EXCEEDS 10,000 ft (3,048 m) "
            f"calculator/USDA AIB 539 canning table limit. Drinking-water rolling boil: "
            f"{epa_boil_min} min."
        )
    elif method == "pressure_dial" and pressure_psi is not None:
        summary = (
            f"At {altitude_ft:,.0f} ft ({band}): dial-gauge pressure canner = {pressure_psi} PSI "
            f"(low-acid foods). Drinking-water boil: {epa_boil_min} min."
        )
    elif method == "pressure_weighted" and pressure_psi is not None:
        summary = (
            f"At {altitude_ft:,.0f} ft ({band}): weighted-gauge pressure canner = {pressure_psi} PSI "
            f"(low-acid foods). Drinking-water boil: {epa_boil_min} min."
        )
    else:
        summary = (
            f"At {altitude_ft:,.0f} ft ({band}): high-acid water bath = "
            f"{adjusted_water_bath_minutes} min (base {base_wb_min} + "
            f"{water_bath_added_minutes} min). Drinking-water boil: {epa_boil_min} min."
        )

    steps: list[str] = [
        f"Elevation: {altitude_ft:,.0f} ft ({altitude_m:,.0f} m) -> USDA band: {band}.",
    ]
    if method in ("pressure_dial", "pressure_weighted"):
        if pressure_psi is not None:
            steps.extend(
                [
                    "Vent a steady stream of steam from the open pressure canner vent for 10 full minutes.",
                    (
                        f"Close petcock / apply weight and maintain at least {pressure_psi} PSI "
                        "for the entire USDA recipe processing time. If pressure drops below "
                        f"{pressure_psi} PSI at any point, bring back to target pressure and "
                        "restart the full processing time from zero."
                    ),
                    "Turn off heat and let the canner depressurize naturally to 0 PSI before opening.",
                ]
            )
    elif adjusted_water_bath_minutes is not None and water_bath_added_minutes is not None:
        steps.extend(
            [
                "Confirm recipe is a tested USDA HIGH-ACID food (pH <= 4.6).",
                (
                    "Start timing only when water returns to a full rolling boil; process for "
                    f"{adjusted_water_bath_minutes} minutes "
                    f"(base {base_wb_min} + {water_bath_added_minutes} min)."
                ),
            ]
        )
    steps.append(
        f"EPA 816-F-15-003 drinking-water disinfection boil at this elevation: {epa_boil_min} "
        "minute(s) at a full rolling boil (EPA uses 3 min above 5,000 ft / 1,524 m; CDC uses "
        "6,500 ft / 2,000 m)."
    )

    warnings: list[str] = []
    if altitude_ft <= 0.0:
        warnings.append(
            "Elevation is at or below sea level; sea-level USDA table band has been applied."
        )
    if exceeds_usda_table:
        warnings.append(
            "EXCEEDS 10,000 FT (3,048 m) SUPPORT LIMIT: 10,000 ft (3,048 m) is this calculator's "
            "support limit and USDA AIB 539 does not publish standard canning settings above "
            "10,000 ft. Do NOT extrapolate; consult a cooperative extension specialist and verify "
            "tables directly in usda-home-canning-539."
        )
    else:
        warnings.append(
            "TABLE VERIFICATION (10,000 ft / 3,048 m support limit): Always verify exact "
            "food-, jar-size-, and pack-specific processing times and headspace directly in "
            "usda-home-canning-539."
        )
    if method == "water_bath":
        warnings.append(
            "HIGH-ACID FOODS ONLY (pH <= 4.6): Boiling-water-bath canning is safe only for fruits, "
            "jams/jellies, pickles, and properly acidified tomatoes."
        )
    if method == "pressure_dial":
        warnings.append(
            "Have dial pressure gauges tested annually; gauges off by more than 2 PSI must be replaced."
        )
    warnings.extend(
        [
            (
                "PRESSURE-DROP RESTART RULE: If pressure drops below target PSI at any point "
                "during pressure canning, bring the canner back up to target pressure and "
                "RESTART the full processing time from zero."
            ),
            (
                "NEVER boiling-water-bath can low-acid foods (vegetables, meat, poultry, seafood, "
                "soups, stews) — Clostridium botulinum spores survive boiling water and produce "
                "lethal botulinum toxin."
            ),
            (
                "Vent pressure canners for 10 full minutes before pressurizing and always allow "
                "natural depressurization (never force-cool under cold water)."
            ),
            (
                "WHEN IN DOUBT, DISCARD — NEVER taste bulging, foaming, spurting, leaking, or "
                "off-odor jars (discard safely). CDC recommends discarding home-canned food "
                "whenever safe processing cannot be verified. USDA AIB 539 p. 5 precautionary "
                f"boiling ({usda_suspect_boil_min} min at this elevation) applies ONLY to "
                "low-acid or tomato foods showing ZERO signs of spoilage when minor processing "
                "doubt exists, and is NOT a guarantee against significant underprocessing."
            ),
        ]
    )

    return _validate_finite_outputs(
        {
            "calculator": "canning_altitude",
            "inputs": {
                "altitude": alt,
                "altitude_unit": unit,
                "canning_method": method,
                "base_water_bath_minutes": base_wb_min,
            },
            "results": {
                "altitude_ft": round(altitude_ft, 1),
                "altitude_m": round(altitude_m, 1),
                "canning_method": method,
                "altitude_band": band,
                "exceeds_usda_table": exceeds_usda_table,
                "pressure_psi": pressure_psi,
                "water_bath_added_minutes": water_bath_added_minutes,
                "adjusted_water_bath_minutes": adjusted_water_bath_minutes,
                "epa_drinking_water_boil_minutes": epa_boil_min,
                "usda_suspect_low_acid_boil_minutes": usda_suspect_boil_min,
            },
            "summary": summary,
            "steps": steps,
            "warnings": warnings,
            "source_refs": [
                {
                    "doc_id": "usda-home-canning-539",
                    "page": 35,
                    "label": "USDA Complete Guide to Home Canning AIB 539 (p. 35 altitude PSI/time tables)",
                    "search_query": "altitude adjustment pressure canner dial weighted gauge",
                },
                {
                    "doc_id": "usda-home-canning-539",
                    "page": 5,
                    "label": "USDA Complete Guide to Home Canning AIB 539 (p. 5 botulism & boiling)",
                    "search_query": "botulinum boiling food 10 minutes altitudes below 1,000",
                },
                {
                    "doc_id": "epa-emergency-water",
                    "page": 1,
                    "label": "EPA Emergency Disinfection of Drinking Water (p. 1 boiling at altitude)",
                    "search_query": "rolling boil 1 minute 3 minutes 5,000",
                },
            ],
            "calc_url": "/emergency/calc#canning",
        }
    )


# ---------------------------------------------------------------------------
# 5. Off-Grid Battery & Solar Autonomy Calculator
# ---------------------------------------------------------------------------


def calc_battery_autonomy(
    battery_wh: float | None = None,
    battery_volts: float | None = None,
    battery_ah: float | None = None,
    usable_dod_pct: float = 80.0,
    starting_soc_pct: float = 100.0,
    inverter_efficiency_pct: float = 85.0,
    daily_load_wh: float | None = None,
    load_watts: float | None = None,
    hours_per_day: float = 24.0,
    solar_panel_watts: float = 0.0,
    peak_sun_hours: float = 0.0,
    solar_derate_pct: float = 75.0,
    ambient_temp_c: float | None = None,
) -> dict[str, Any]:
    """Calculate off-grid battery runtime and solar energy balance with sub-zero LiFePO4 lockout."""
    has_wh = battery_wh is not None
    has_v = battery_volts is not None
    has_ah = battery_ah is not None
    if has_wh and (has_v or has_ah):
        raise ValueError(
            "Provide either battery_wh OR (battery_volts and battery_ah), not both"
        )
    if not has_wh and not (has_v and has_ah):
        raise ValueError(
            "Provide either battery_wh OR both battery_volts and battery_ah"
        )

    if has_wh:
        total_battery_wh = _require_range(battery_wh, "battery_wh", lo=1.0, hi=1e7)
        b_volts: float | None = None
        b_ah: float | None = None
    else:
        b_volts = _require_range(battery_volts, "battery_volts", lo=0.0, hi=1e6, inclusive_lo=False)
        b_ah = _require_range(battery_ah, "battery_ah", lo=0.0, hi=1e7, inclusive_lo=False)
        total_battery_wh = b_volts * b_ah
        if not math.isfinite(total_battery_wh) or not (1.0 <= total_battery_wh <= 1e7):
            raise ValueError(
                f"total_battery_wh (battery_volts x battery_ah) must be within [1.0, 1e7] Wh "
                f"(got {total_battery_wh})"
            )

    dod = _require_range(usable_dod_pct, "usable_dod_pct", lo=10.0, hi=100.0)
    soc = _require_range(starting_soc_pct, "starting_soc_pct", lo=0.0, hi=100.0)
    inv_eff = _require_range(inverter_efficiency_pct, "inverter_efficiency_pct", lo=50.0, hi=100.0)
    hrs = _require_range(hours_per_day, "hours_per_day", lo=0.0, hi=24.0, inclusive_lo=False)

    if (daily_load_wh is not None) and (load_watts is not None):
        raise ValueError("Provide either daily_load_wh OR load_watts, not both")
    if daily_load_wh is None and load_watts is None:
        raise ValueError("Provide either daily_load_wh OR load_watts")

    if daily_load_wh is not None:
        raw_daily_load_wh = _require_range(daily_load_wh, "daily_load_wh", lo=1.0, hi=1e7)
        watts_in: float | None = None
    else:
        watts_in = _require_range(load_watts, "load_watts", lo=0.0, hi=1e7, inclusive_lo=False)
        raw_daily_load_wh = watts_in * hrs
        if not math.isfinite(raw_daily_load_wh) or not (1.0 <= raw_daily_load_wh <= 1e7):
            raise ValueError(
                f"raw_daily_load_wh (load_watts x hours_per_day) must be within [1.0, 1e7] Wh "
                f"(got {raw_daily_load_wh})"
            )

    solar_w = _require_range(solar_panel_watts, "solar_panel_watts", lo=0.0, hi=1e6)
    sun_hrs = _require_range(peak_sun_hours, "peak_sun_hours", lo=0.0, hi=16.0)
    derate = _require_range(solar_derate_pct, "solar_derate_pct", lo=10.0, hi=100.0)
    temp_c = (
        _require_range(ambient_temp_c, "ambient_temp_c", lo=-50.0, hi=80.0)
        if ambient_temp_c is not None
        else None
    )

    reserve_floor_pct = 100.0 - dod
    available_soc_pct = max(0.0, soc - reserve_floor_pct)
    usable_battery_wh = total_battery_wh * (available_soc_pct / 100.0)
    effective_daily_draw_wh = raw_daily_load_wh / (inv_eff / 100.0)

    daily_solar_wh = solar_w * sun_hrs * (derate / 100.0)
    lifepo4_charging_blocked = temp_c is not None and temp_c <= 0.0
    near_freezing_caution = temp_c is not None and temp_c <= 5.0
    solar_temperature_unconfirmed = temp_c is None and solar_w > 0.0
    effective_solar_wh_with_temp = 0.0 if lifepo4_charging_blocked else daily_solar_wh

    runtime_no_solar_days = usable_battery_wh / effective_daily_draw_wh
    runtime_no_solar_hours = runtime_no_solar_days * 24.0

    net_daily_balance_wh = effective_solar_wh_with_temp - effective_daily_draw_wh
    runtime_with_solar_days: float | None
    runtime_with_solar_hours: float | None
    if usable_battery_wh <= 0.0:
        self_sustaining = False
        energy_balance_status = "depleted_reserve"
        runtime_with_solar_days = 0.0
        runtime_with_solar_hours = 0.0
    elif net_daily_balance_wh > 1e-6:
        self_sustaining = True
        energy_balance_status = "surplus"
        runtime_with_solar_days = None
        runtime_with_solar_hours = None
    elif abs(net_daily_balance_wh) <= 1e-6:
        self_sustaining = True
        energy_balance_status = "break_even"
        runtime_with_solar_days = None
        runtime_with_solar_hours = None
    else:
        self_sustaining = False
        energy_balance_status = "deficit"
        runtime_with_solar_days = usable_battery_wh / abs(net_daily_balance_wh)
        runtime_with_solar_hours = runtime_with_solar_days * 24.0

    if energy_balance_status == "depleted_reserve":
        summary = (
            f"DEPLETED RESERVE (0 Wh usable battery; start SoC {soc:g}% <= reserve floor "
            f"{reserve_floor_pct:g}%): 0.00 days runtime — zero usable storage cannot bridge "
            "overnight or no-sun periods."
        )
    elif self_sustaining:
        balance_label = (
            f"+{net_daily_balance_wh:.0f} Wh/day surplus"
            if energy_balance_status == "surplus"
            else "0 Wh/day break-even"
        )
        summary = (
            f"Usable battery: {usable_battery_wh:.0f} Wh ({runtime_no_solar_days:.2f} days / "
            f"{runtime_no_solar_hours:.1f} h with no solar). Average-day solar energy balance "
            f"({effective_solar_wh_with_temp:.0f} Wh/day vs {effective_daily_draw_wh:.0f} Wh/day "
            f"draw): SELF-SUSTAINING ({balance_label}; requires sufficient usable storage to "
            "bridge overnight/cloudy windows)."
        )
    elif lifepo4_charging_blocked and temp_c is not None:
        summary = (
            f"SUB-ZERO LiFePO4 CHARGING BLOCKED ({temp_c:.1f} C): effective solar = 0 Wh/day. "
            f"Usable battery: {usable_battery_wh:.0f} Wh -> {runtime_no_solar_days:.2f} days "
            f"({runtime_no_solar_hours:.1f} h) runtime."
        )
    elif solar_w > 0.0 and sun_hrs > 0.0:
        assert runtime_with_solar_days is not None and runtime_with_solar_hours is not None
        summary = (
            f"Usable battery: {usable_battery_wh:.0f} Wh -> {runtime_no_solar_days:.2f} days no-solar, "
            f"{runtime_with_solar_days:.2f} days ({runtime_with_solar_hours:.1f} h) with solar "
            f"(net {net_daily_balance_wh:+.0f} Wh/day)."
        )
    else:
        summary = (
            f"Usable battery: {usable_battery_wh:.0f} Wh at {effective_daily_draw_wh:.0f} Wh/day draw "
            f"-> {runtime_no_solar_days:.2f} days ({runtime_no_solar_hours:.1f} h) runtime."
        )

    steps: list[str] = [
        (
            f"Battery usable energy: {total_battery_wh:.0f} Wh total x {available_soc_pct:.1f}% "
            f"available SoC (start {soc:g}% - reserve floor {reserve_floor_pct:g}%) = "
            f"{usable_battery_wh:.1f} Wh."
        ),
        (
            f"Effective daily DC draw: {raw_daily_load_wh:.1f} Wh load / {inv_eff:g}% inverter "
            f"efficiency = {effective_daily_draw_wh:.1f} Wh/day."
        ),
        (
            f"No-solar autonomy: {usable_battery_wh:.1f} / {effective_daily_draw_wh:.1f} = "
            f"{runtime_no_solar_days:.2f} days ({runtime_no_solar_hours:.1f} hours)."
        ),
    ]
    if solar_w > 0.0 or sun_hrs > 0.0:
        steps.append(
            f"Nominal daily solar harvest: {solar_w:g} W x {sun_hrs:g} peak sun h x {derate:g}% "
            f"derate = {daily_solar_wh:.1f} Wh/day."
        )
        if lifepo4_charging_blocked and temp_c is not None:
            steps.append(
                f"Sub-zero LiFePO4 lockout ({temp_c:.1f} C <= 0 C): effective solar recharge "
                "forced to 0 Wh/day."
            )
        elif energy_balance_status == "depleted_reserve":
            steps.append(
                "Zero usable battery reserve: cannot bridge overnight or no-sun periods despite "
                f"nominal solar balance ({net_daily_balance_wh:+.1f} Wh/day)."
            )
        elif self_sustaining:
            steps.append(
                f"Average-day energy balance ({energy_balance_status}): "
                f"{net_daily_balance_wh:+.1f} Wh/day — self-sustaining on average sun days "
                "provided usable storage bridges overnight and cloudy intervals."
            )
        elif runtime_with_solar_days is not None and runtime_with_solar_hours is not None:
            steps.append(
                f"Net daily deficit: {net_daily_balance_wh:.1f} Wh/day -> "
                f"{runtime_with_solar_days:.2f} days ({runtime_with_solar_hours:.1f} hours) with solar."
            )

    warnings: list[str] = []
    if lifepo4_charging_blocked and temp_c is not None:
        warnings.append(
            f"RED LOCKOUT — SUB-ZERO LiFePO4 CHARGING PROHIBITED ({temp_c:.1f} C <= 0 C / 32 F): "
            "NEVER charge LiFePO4 batteries at or below freezing without a built-in internal "
            "battery heater — lithium plating permanently destroys cells and creates a fire "
            "hazard. Verify internal cell core temperature is safely above BMS/manufacturer "
            "charge cutoff (>0 C, often >5 C) before resuming charging. Effective solar recharge "
            "has been forced to 0 Wh/day."
        )
    elif near_freezing_caution and temp_c is not None:
        warnings.append(
            f"NEAR-FREEZING CAUTION ({temp_c:.1f} C <= 5 C): Verify internal LiFePO4 cell core "
            "temperature is safely above the BMS/manufacturer charge cutoff (>0 C, often >5 C per "
            "Victron/manufacturer spec) before charging."
        )
    if solar_temperature_unconfirmed:
        warnings.append(
            "SOLAR TEMPERATURE UNCONFIRMED: ambient_temp_c was not provided; solar harvest "
            "assumes LiFePO4 cell core temperature is safely above 0 C (32 F) — verify battery "
            "temperature before charging in cold weather!"
        )
    if available_soc_pct <= 0.0:
        warnings.append(
            f"AT OR BELOW RESERVE FLOOR: Starting SoC ({soc:g}%) is at or below reserve floor "
            f"({reserve_floor_pct:g}%); 0 Wh usable storage remains and cannot bridge overnight "
            "or no-sun periods."
        )
    if dod > 80.0:
        warnings.append(
            f"HIGH DEPTH OF DISCHARGE ({dod:g}%): Lead-acid/AGM banks suffer severe cycle-life loss "
            "beyond 50% DoD; even LiFePO4 benefits from keeping a 10-20% emergency reserve."
        )
    if solar_w > 0.0 and sun_hrs == 0.0:
        warnings.append(
            f"Solar panels ({solar_w:g} W) entered with 0 peak sun hours — estimated daily solar "
            "harvest is 0 Wh/day."
        )
    warnings.extend(
        [
            (
                "NEVER operate fuel generators indoors, in garages, or near windows/vents — fatal "
                "carbon monoxide risk (place >= 20 ft / 6 m downwind of buildings)."
            ),
            (
                "Account for continuous inverter idle tare draw (typically 10-40 W) and multi-day "
                "storm/winter cloud cover when sizing life-critical medical loads (CPAP, oxygen "
                "concentrator, insulin refrigeration)."
            ),
        ]
    )

    return _validate_finite_outputs(
        {
            "calculator": "battery_autonomy",
            "inputs": {
                "battery_wh": round(total_battery_wh, 2),
                "battery_volts": b_volts,
                "battery_ah": b_ah,
                "usable_dod_pct": dod,
                "starting_soc_pct": soc,
                "inverter_efficiency_pct": inv_eff,
                "daily_load_wh": round(raw_daily_load_wh, 2),
                "load_watts": watts_in,
                "hours_per_day": hrs,
                "solar_panel_watts": solar_w,
                "peak_sun_hours": sun_hrs,
                "solar_derate_pct": derate,
                "ambient_temp_c": temp_c,
            },
            "results": {
                "total_battery_wh": round(total_battery_wh, 2),
                "reserve_floor_pct": round(reserve_floor_pct, 2),
                "available_soc_pct": round(available_soc_pct, 2),
                "usable_battery_wh": round(usable_battery_wh, 2),
                "raw_daily_load_wh": round(raw_daily_load_wh, 2),
                "effective_daily_draw_wh": round(effective_daily_draw_wh, 2),
                "daily_solar_wh": round(daily_solar_wh, 2),
                "lifepo4_charging_blocked": lifepo4_charging_blocked,
                "near_freezing_caution": near_freezing_caution,
                "solar_temperature_unconfirmed": solar_temperature_unconfirmed,
                "effective_solar_wh_with_temp": round(effective_solar_wh_with_temp, 2),
                "net_daily_balance_wh": round(net_daily_balance_wh, 2),
                "energy_balance_status": energy_balance_status,
                "self_sustaining": self_sustaining,
                "runtime_no_solar_days": round(runtime_no_solar_days, 2),
                "runtime_no_solar_hours": round(runtime_no_solar_hours, 1),
                "runtime_with_solar_days": (
                    round(runtime_with_solar_days, 2)
                    if runtime_with_solar_days is not None
                    else None
                ),
                "runtime_with_solar_hours": (
                    round(runtime_with_solar_hours, 1)
                    if runtime_with_solar_hours is not None
                    else None
                ),
            },
            "summary": summary,
            "steps": steps,
            "warnings": warnings,
            "source_refs": [
                {
                    "doc_id": "golden-minute-binder",
                    "page": 1,
                    "label": "Stormlamp Card O1: Generator & Sub-Zero LiFePO4 Rules",
                    "search_query": "LiFePO4 sub-zero charging battery",
                },
            ],
            "calc_url": "/emergency/calc#power",
        }
    )


# ---------------------------------------------------------------------------
# 6. Dispatcher & Tool Schema
# ---------------------------------------------------------------------------

_CALCULATOR_PARAMS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "water_chlorination": (
        frozenset({"volume", "volume_unit"}),
        frozenset({"volume", "volume_unit", "bleach_percent", "cloudy", "cold_water"}),
    ),
    "ors_recipe": (
        frozenset({"volume", "volume_unit"}),
        frozenset({"volume", "volume_unit"}),
    ),
    "weight_dosing": (
        frozenset({"weight", "weight_unit", "dose_mg_per_kg"}),
        frozenset(
            {
                "weight",
                "weight_unit",
                "dose_mg_per_kg",
                "max_single_dose_mg",
                "suspension_mg",
                "suspension_ml",
                "doses_per_day",
                "max_daily_dose_mg",
            }
        ),
    ),
    "unit_conversion": (
        frozenset({"value", "from_unit", "to_unit"}),
        frozenset({"value", "from_unit", "to_unit"}),
    ),
    "canning_altitude": (
        frozenset({"altitude", "altitude_unit", "canning_method"}),
        frozenset({"altitude", "altitude_unit", "canning_method", "base_water_bath_minutes"}),
    ),
    "battery_autonomy": (
        frozenset(),
        frozenset(
            {
                "battery_wh",
                "battery_volts",
                "battery_ah",
                "usable_dod_pct",
                "starting_soc_pct",
                "inverter_efficiency_pct",
                "daily_load_wh",
                "load_watts",
                "hours_per_day",
                "solar_panel_watts",
                "peak_sun_hours",
                "solar_derate_pct",
                "ambient_temp_c",
            }
        ),
    ),
}

CALCULATOR_TOOL_SCHEMA: dict[str, Any] = {
    "name": "run_emergency_calculator",
    "description": (
        "Run deterministic offline emergency calculations with life-safety guardrails. "
        "Explicit units are REQUIRED on every call (never rely on silent unit defaults). "
        "IMPORTANT: For weight_dosing, drug mg/kg doses, maximum caps, and bottle concentrations "
        "MUST be read from a verified manual page (e.g. msf-essential-drugs, who-pocket-pediatrics) "
        "before calling this tool — this is an arithmetic helper only, not a prescriber. "
        "Calculators: water_chlorination (EPA bleach drops/mL/tsp table), ors_recipe "
        "(WHO/UNICEF Annex 12 sugar & salt), weight_dosing (mg/kg arithmetic & oral-syringe mL "
        "converter), unit_conversion (lb <-> kg, F <-> C), canning_altitude (USDA AIB 539 PSI/time "
        "& EPA >5,000 ft boiling altitude), and battery_autonomy (off-grid battery/solar runtime "
        "with sub-zero LiFePO4 lockout)."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "calculator": {
                "type": "string",
                "enum": list(CALCULATOR_NAMES),
                "description": "Name of the deterministic emergency calculator to run.",
            },
            "params": {
                "type": "object",
                "description": (
                    "Explicit parameters for the selected calculator (all units required): "
                    "water_chlorination{volume (0.25-1000 L eq), volume_unit ('L'|'mL'|'qt'|'gal'), "
                    "bleach_percent? (1.0-12.5, default 6.0), cloudy?, cold_water?}; "
                    "ors_recipe{volume (0.25-100 L eq), volume_unit ('L'|'mL'|'qt'|'gal'|'cup')}; "
                    "weight_dosing{weight (0.5-500 kg eq), weight_unit ('kg'|'lb'), "
                    "dose_mg_per_kg (0-10000; MUST come from verified manual), "
                    "max_single_dose_mg?, suspension_mg?, suspension_ml?, doses_per_day? (1-24), "
                    "max_daily_dose_mg?}; "
                    "unit_conversion{value, from_unit ('lb'|'kg'|'F'|'C'), "
                    "to_unit ('lb'|'kg'|'F'|'C')}; "
                    "canning_altitude{altitude (-300 to 20000 ft eq), altitude_unit ('ft'|'m'), "
                    "canning_method ('pressure_dial'|'pressure_weighted'|'water_bath'), "
                    "base_water_bath_minutes? (1-600, required for water_bath)}; "
                    "battery_autonomy{battery_wh? | (battery_volts, battery_ah) (1-1e7 Wh), "
                    "daily_load_wh? | (load_watts, hours_per_day?) (1-1e7 Wh), usable_dod_pct? "
                    "(10-100), starting_soc_pct? (0-100), inverter_efficiency_pct? (50-100), "
                    "solar_panel_watts? (0-1e6), peak_sun_hours? (0-16), solar_derate_pct? "
                    "(10-100), ambient_temp_c? (-50 to 80)}."
                ),
            },
        },
        "required": ["calculator", "params"],
        "additionalProperties": False,
    },
}


def run_calculator(calculator: str, params: dict[str, Any]) -> dict[str, Any]:
    """Validate and dispatch a named emergency calculator."""
    if not isinstance(calculator, str):
        raise ValueError(
            f"calculator must be a string; supported calculators: {', '.join(CALCULATOR_NAMES)}"
        )
    calc_key = calculator.strip().lower()
    if calc_key not in _CALCULATOR_PARAMS:
        raise ValueError(
            f"Unknown calculator '{calculator}'. Supported calculators: {', '.join(CALCULATOR_NAMES)}"
        )
    if not isinstance(params, dict):
        raise ValueError(f"params must be a dict/object (got {type(params).__name__})")

    required_keys, allowed_keys = _CALCULATOR_PARAMS[calc_key]
    unknown = sorted(k for k in params if k not in allowed_keys)
    if unknown:
        raise ValueError(
            f"Unknown parameter(s) for '{calc_key}': {', '.join(unknown)}. "
            f"Allowed: {', '.join(sorted(allowed_keys))}"
        )
    missing = sorted(k for k in required_keys if k not in params)
    if missing:
        raise ValueError(f"Missing required parameter(s) for '{calc_key}': {', '.join(missing)}")

    if calc_key == "water_chlorination":
        return calc_water_chlorination(**params)
    if calc_key == "ors_recipe":
        return calc_ors_recipe(**params)
    if calc_key == "weight_dosing":
        return calc_weight_dosing(**params)
    if calc_key == "unit_conversion":
        return convert_units(**params)
    if calc_key == "canning_altitude":
        return calc_canning_altitude(**params)
    return calc_battery_autonomy(**params)
