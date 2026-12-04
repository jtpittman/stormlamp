"""Link-free technical buying specifications for durable prep checklist items.

Shared across both self-hosted Stormlamp (/emergency/prep) and the public static
site (/prep/). Contains strictly link-free, merchant-free technical criteria so
self-hosted containers and wheels never ship merchant picks or affiliate logic.
"""

from __future__ import annotations

from typing import TypedDict


class PrepBuyingSpec(TypedDict):
    """Link-free technical buying spec for a single durable prep checklist row."""

    title: str
    risk_class: str
    summary: str
    specs: tuple[str, ...]
    safety_note: str


# Keyed by checklist item ID emitted by stormlamp.prep_planner / stormlamp.prep_ui.
# Commodity grocery/household items are intentionally omitted.
PREP_BUYING_SPECS: dict[str, PrepBuyingSpec] = {
    "stored_water": {
        "title": "Water Storage Containers",
        "risk_class": "standard",
        "summary": (
            "Sturdy food-safe jugs or drums, in a size your household can lift."
        ),
        "specs": (
            "Food-grade HDPE (recycling #2), BPA-free, stored out of direct sunlight.",
            (
                "5-7 gal rigid jugs (42-58 lb full) for houses, or carryable <=10 L "
                "(2.5-3 gal) jugs / stackable bricks for stairs and apartments."
            ),
            "55-gal drums for 30+ day storage require a bung wrench and dedicated manual siphon pump.",
        ),
        "safety_note": "",
    },
    "water_treatment": {
        "title": "Water Filter & Bleach",
        "risk_class": "life_safety",
        "summary": (
            "A water filter, plus plain unscented bleach and a dropper to disinfect water."
        ),
        "specs": (
            (
                "Hollow-fiber or ceramic filter rated <=0.2 micron absolute (removes bacteria "
                "and Cryptosporidium/Giardia cysts) or NSF/ANSI 53 cyst-certified."
            ),
            "Backflushable design with standard bottle/bag threads; protect wet filters from freezing.",
            (
                "Plain unscented household bleach (5.25-8.25% NaOCl, <1 year old) + 1 mL "
                "dropper for viral inactivation."
            ),
        ),
        "safety_note": (
            "Life-safety chain of custody: source filters from the manufacturer or authorized "
            "dealers for intact factory seals, lot traceability, and warranty support."
        ),
    },
    "n95_masks": {
        "title": "N95 Masks",
        "risk_class": "life_safety",
        "summary": (
            "Close-fitting N95 masks for airborne illness. They also filter smoke and dust."
        ),
        "specs": (
            (
                "NIOSH-approved N95 only (TC-84A-XXXX printed on each mask; dual head straps, "
                "not ear loops)."
            ),
            "Moldable metal nose clip with interior foam strip for a tight bridge seal.",
            "Test-fit one mask ahead of time; store unopened boxes cool, dry, and away from UV.",
        ),
        "safety_note": (
            "Life-safety chain of custody: buy NIOSH respirators from authorized industrial or "
            "medical distributors so TC approval numbers and manufacturer lot codes are verifiable."
        ),
    },
    "wound_care": {
        "title": "Wound Care & Bleeding Control",
        "risk_class": "life_safety",
        "summary": (
            "Everyday first-aid basics from a pharmacy, plus a tourniquet and pressure "
            "bandage for serious bleeding."
        ),
        "specs": (
            (
                "Basics: nitrile gloves, sterile 4x4 gauze, roller gauze, medical tape, "
                "irrigation syringe, tweezers, and a fast-read digital thermometer."
            ),
            (
                "Optional Stop-the-Bleed add-on: CoTCCC-recommended tourniquet "
                "(CAT Gen 7 or SOFTT-W), compressed sterile gauze, and pressure bandage."
            ),
            "Check sterile expiration dates yearly and practice tourniquet placement ahead of time.",
        ),
        "safety_note": (
            "Life-safety chain of custody: source tourniquets and sterile trauma dressings from "
            "manufacturer direct or authorized medical distributors for verified hardware and lot codes."
        ),
    },
    "lighting": {
        "title": "Headlamps",
        "risk_class": "standard",
        "summary": (
            "Hands-free light for each person, so nobody relies on candles."
        ),
        "specs": (
            "Dedicated red-light mode to preserve night vision and read B&W prep cards without glare.",
            "Regulated low mode (~10-50 lumens) running 20+ hours per battery set.",
            (
                "Dual-fuel (USB-C rechargeable pack or standard AAA/AA cells) with lockout "
                "switch and IPX4+ rain resistance."
            ),
        ),
        "safety_note": "",
    },
    "power_banks": {
        "title": "Power Banks for Phones",
        "risk_class": "life_safety",
        "summary": (
            "USB-C battery packs that recharge a phone two to four times. Keep them "
            "charged."
        ),
        "specs": (
            "10,000-20,000 mAh (37-74 Wh) capacity for 2-4 full phone charges per bank.",
            (
                "Bidirectional USB-C Power Delivery (>=20 W) for fast recharge during brief "
                "generator or vehicle runs."
            ),
            (
                "UL 2056 / ETL safety listing; recharge every 6 months and retire swollen "
                "or drop-damaged packs."
            ),
        ),
        "safety_note": (
            "Life-safety chain of custody: buy lithium power banks from manufacturer direct or "
            "authorized electronics retailers for certified cells, BMS protection, and recall lookup."
        ),
    },
    "radio": {
        "title": "Battery AM/FM Radio (weather alerts optional)",
        "risk_class": "standard",
        "summary": (
            "AA-powered AM/FM radio that keeps receiving news when cell networks fail. "
            "Weather alerts are a useful extra in the US."
        ),
        "specs": (
            (
                "Receives AM/FM broadcast bands plus your region's weather/alert band "
                "(e.g. all 7 NOAA VHF channels 162.400-162.550 MHz with SAME county filtering "
                "in North America, or DAB / shortwave where used)."
            ),
            (
                "Standard AA or AAA battery bay required (treat hand-crank / tiny solar panels "
                "as last-resort backup only)."
            ),
            (
                "Simple physical tuning dial or pre-programmed local stations so anyone in the "
                "household can use it in the dark."
            ),
        ),
        "safety_note": "",
    },
    "co_smoke": {
        "title": "Battery-Powered CO & Smoke Alarms",
        "risk_class": "life_safety",
        "summary": (
            "Carbon monoxide and smoke alarms that keep working when the power is out."
        ),
        "specs": (
            (
                "UL 2034 listed carbon monoxide alarm with digital ppm readout to catch "
                "low-level leaks early."
            ),
            (
                "Battery-powered (10-year sealed lithium or replaceable AA) — AC-only alarms "
                "go silent in blackouts."
            ),
            (
                "UL 217 listed photoelectric smoke alarms on every floor; verify manufacture "
                "and end-of-life dates."
            ),
        ),
        "safety_note": (
            "Life-safety chain of custody: buy UL 2034 / UL 217 alarms from manufacturer direct or "
            "major authorized hardware distributors so manufacture dates and recalls are verifiable."
        ),
    },
    "battery_station": {
        "title": "Portable Power Station & Solar Panel",
        "risk_class": "life_safety",
        "summary": (
            "A large rechargeable battery with a folding solar panel, sized to the devices "
            "you need to run."
        ),
        "specs": (
            "LiFePO4 (LFP) chemistry (3,000+ cycles, higher thermal stability than NMC).",
            (
                "UL 2743 / CE safety listing, pure sine wave AC output matched to local voltage "
                "(120V/230V), and verified 0 C (32 F) low-temp charge cutoff."
            ),
            (
                "Fast AC wall recharge rate (0-80% in ~1 hour) matters during rolling blackouts "
                "when grid power only returns for 1-2 hours at a time."
            ),
            (
                "Use direct DC / USB-C ports when possible (AC inverters draw 10-25 W idle "
                "even with tiny loads)."
            ),
            (
                "Standard MC4 / XT60 solar input; check panel cold-weather Voc against station "
                "MPPT voltage limit."
            ),
        ),
        "safety_note": (
            "Life-safety chain of custody: purchase high-capacity LiFePO4 stations from manufacturer "
            "direct or authorized distributors for verified BMS firmware and warranty support."
        ),
    },
    "air_filter": {
        "title": "Air Purifier (HEPA or box-fan filter)",
        "risk_class": "standard",
        "summary": (
            "Filters the air in one room, including the fine particles that carry viruses. "
            "It also clears smoke."
        ),
        "specs": (
            (
                "True HEPA (99.97% at 0.3 micron) with CARB zero-ozone certification "
                "(disable or avoid ionizers)."
            ),
            (
                "OR DIY Corsi-Rosenthal box: post-2012 UL-listed 20-inch box fan + four "
                "20x20x2 inch MERV-13 filters + duct tape."
            ),
            "Keep sealed spare filters on hand — heavy smoke saturates filters in days.",
        ),
        "safety_note": "",
    },
    "cold_gear": {
        "title": "Cold-Weather Sleeping Gear & Thermos",
        "risk_class": "standard",
        "summary": (
            "Warm sleeping bags, insulated pads, and a thermos or hot-water bottle for "
            "nights without heating."
        ),
        "specs": (
            (
                "Sleeping bags with ISO/EN comfort rating matched to unheated indoor winter lows "
                "(synthetic handles dampness well)."
            ),
            "Closed-cell foam sleeping pad (R-value >= 2.0) to stop heat loss into cold floors.",
            (
                "Vacuum thermos (boil water once during power/stove windows) and rubber "
                "hot-water bottle (fill with hot, not boiling, water; never pair with an electric blanket)."
            ),
        ),
        "safety_note": "",
    },
}


def get_prep_buying_specs_payload() -> dict[str, dict[str, object]]:
    """Return a JSON-serializable copy of link-free buying specs for prep_ui."""
    return {
        item_id: {
            "title": spec["title"],
            "risk_class": spec["risk_class"],
            "summary": spec["summary"],
            "specs": list(spec["specs"]),
            "safety_note": spec["safety_note"],
        }
        for item_id, spec in PREP_BUYING_SPECS.items()
    }
