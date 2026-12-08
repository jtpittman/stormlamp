"""Link-free technical buying specifications for durable prep checklist items.

Shared across both self-hosted Stormlamp (/emergency/prep) and the public static
site (/prep/). Contains strictly link-free, merchant-free technical criteria so
self-hosted containers and wheels never ship merchant picks or affiliate logic.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any, NotRequired, TypedDict


class PrepComponentSpec(TypedDict):
    """Link-free component entry for a durable prep item."""

    id: str
    name: str
    spec: str
    buy_locally_note: str


class PrepBuyingSpec(TypedDict):
    """Link-free technical buying spec for a single durable prep checklist row."""

    title: str
    risk_class: str
    summary: str
    specs: tuple[str, ...]
    safety_note: str
    components: NotRequired[tuple[PrepComponentSpec, ...]]


# Keyed by checklist item ID emitted by stormlamp.prep_planner / stormlamp.prep_ui.
# Used directly when `gear/gear.toml` is not adjacent (for example in an isolated wheel).
PREP_BUYING_SPECS: dict[str, PrepBuyingSpec] = {
    "stored_water": {
        "title": "Water Storage Containers",
        "risk_class": "standard",
        "summary": "Sturdy food-safe jugs or drums, in a size your household can lift and store.",
        "specs": (
            "Food-grade HDPE (recycling #2), BPA-free, stored out of direct sunlight to prevent algae.",
            (
                "5-7 gal rigid jugs (42-58 lb full) for houses/garages, or carryable <=10 L "
                "(2.5-3 gal) jugs / stackable bricks for stairs and apartments."
            ),
            "55-gal drums for 30+ day storage require a bung wrench and dedicated manual siphon pump.",
        ),
        "safety_note": "",
        "components": (
            {
                "id": "rigid_jug",
                "name": "Rigid 7-Gallon Food-Grade Water Container",
                "spec": "BPA-free HDPE #2, integrated carry handle and ventable spigot",
                "buy_locally_note": "",
            },
            {
                "id": "bathtub_bladder",
                "name": "Apartment Option: Food-Grade Bathtub Water Bladder",
                "spec": "Single-use BPA-free food-grade LDPE liner (60-100 gal) + hand siphon",
                "buy_locally_note": (
                    "Pre-storm backup for apartments while tap water still flows; store flat "
                    "next to your tub and fill ahead of incoming storms."
                ),
            },
        ),
    },
    "water_treatment": {
        "title": "Water Filter & Bleach",
        "risk_class": "life_safety",
        "summary": "A water filter, plus plain unscented bleach and a dropper to disinfect water.",
        "specs": (
            (
                "Hollow-fiber or ceramic filter rated <=0.2 micron absolute (removes bacteria "
                "and Cryptosporidium/Giardia cysts) or NSF/ANSI 53 cyst-certified."
            ),
            (
                "Backflushable design with standard 28 mm bottle/bag threads; protect wet filters "
                "from freezing (freezing cracks fibers silently)."
            ),
            (
                "Pair with plain unscented household bleach (5.25-8.25% NaOCl, <1 year old) + 1 mL "
                "dropper for viral inactivation."
            ),
        ),
        "safety_note": (
            "Buy water filters strictly from the manufacturer or authorized outdoor dealers so "
            "hollow-fiber membranes arrive with intact factory seals, lot traceability, and "
            "warranty support."
        ),
        "components": (
            {
                "id": "microfilter",
                "name": "Hollow-Fiber Squeeze / Gravity Microfilter",
                "spec": "<=0.2 micron absolute, backflushable, standard bottle threads",
                "buy_locally_note": "",
            },
            {
                "id": "bleach_dropper",
                "name": "Plain Unscented Bleach (5.25-8.25% NaOCl) & Dropper",
                "spec": "Regular unscented liquid NaOCl (no splashless/scents/gel) + 1 mL dropper",
                "buy_locally_note": (
                    "Buy fresh plain unscented household bleach at a local grocery or hardware "
                    "store (check manufacture date; degrades after ~1 year) plus a 1 mL dropper "
                    "from any pharmacy."
                ),
            },
        ),
    },
    "n95_masks": {
        "title": "N95 & Elastomeric Half-Mask Respirators",
        "risk_class": "life_safety",
        "summary": (
            "Head-strap N95 respirators for airborne illness, smoke, and dust, plus a wipe-clean "
            "elastomeric half-mask for long shortages."
        ),
        "specs": (
            (
                "NIOSH-approved N95 only (TC-84A-XXXX printed on each respirator; dual head straps, "
                "never ear loops)."
            ),
            "Moldable metal nose clip with interior foam pad for a tight nose-bridge seal.",
            (
                "Long-shortage backup: NIOSH-approved silicone elastomeric half-mask (e.g. 3M 6500 "
                "or 7500 series) with enclosed hard-case P100 particulate cartridges (7093) that "
                "can be wiped clean."
            ),
            (
                "Try one on before an emergency to check seal; store unopened boxes cool, dry, "
                "and out of UV light."
            ),
        ),
        "safety_note": (
            "Source NIOSH-approved N95 and elastomeric P100 respirators strictly from authorized "
            "industrial or medical distributors so every box carries verifiable NIOSH TC-84A "
            "approval numbers, manufacturer lot codes, and fresh straps/valves."
        ),
        "components": (
            {
                "id": "niosh_n95",
                "name": "NIOSH-Approved Particulate N95 Respirators (Box of 20)",
                "spec": "NIOSH TC-84A certified, dual headband straps, foam nose bridge",
                "buy_locally_note": "",
            },
            {
                "id": "elastomeric_p100",
                "name": "NIOSH Silicone Elastomeric Half-Mask + Hard-Case P100 Cartridges",
                "spec": (
                    "NIOSH-approved silicone half-mask facepiece + enclosed P100 particulate "
                    "cartridges (wipe-clean exterior)"
                ),
                "buy_locally_note": (
                    "Buy a NIOSH-approved silicone half-mask facepiece (check adult size fit) and "
                    "enclosed hard-case P100 particulate cartridges at a local industrial safety "
                    "or welding supply distributor."
                ),
            },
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
                "Everyday basics: nitrile gloves, sterile 4x4 gauze, roller gauze, medical tape, "
                "irrigation syringe, tweezers, and a fast-read digital thermometer."
            ),
            (
                "Serious bleeding kit: CoTCCC-recommended tourniquet "
                "(CAT Gen 7 or SOFTT-W), compressed sterile gauze, and pressure dressing."
            ),
            (
                "Audit sterile expiration dates yearly; take a free local Stop the Bleed class "
                "before you ever need a tourniquet."
            ),
        ),
        "safety_note": (
            "Purchase tourniquets, hemostatic agents, and sterile trauma dressings strictly from "
            "the manufacturer or authorized medical distributors for verified CoTCCC windlass strength "
            "and sterile lot dates."
        ),
        "components": (
            {
                "id": "trauma_add_on",
                "name": "CoTCCC Hemorrhage-Control Trauma Kit",
                "spec": (
                    "CoTCCC-recommended windlass tourniquet + compressed sterile gauze + "
                    "pressure bandage"
                ),
                "buy_locally_note": "",
            },
            {
                "id": "basic_pharmacy_kit",
                "name": "Everyday Bandages, Gauze, Gloves & Digital Thermometer",
                "spec": (
                    "Nitrile gloves, sterile gauze pads, paper/cloth tape, antiseptic wipes, "
                    "digital thermometer"
                ),
                "buy_locally_note": (
                    "Assemble the everyday wound-care kit at your local pharmacy so supplies match "
                    "family sensitivities and are easy to restock."
                ),
            },
        ),
    },
    "lighting": {
        "title": "Headlamps",
        "risk_class": "standard",
        "summary": "Hands-free light for each person, so nobody relies on candles.",
        "specs": (
            (
                "Dedicated red-light mode preserves night vision and keeps B&W prep cards "
                "readable without glare."
            ),
            "Regulated low mode (~10-50 lumens) running 20+ hours per battery set.",
            (
                "Dual-fuel (USB-C rechargeable pack or standard AAA/AA cells) with lockout "
                "switch and IPX4+ rain resistance."
            ),
        ),
        "safety_note": "",
        "components": (
            {
                "id": "headlamp",
                "name": "Dual-Fuel LED Headlamp with Red-Light Mode",
                "spec": "Red LED mode, lockout switch, accepts AAA/AA or rechargeable pack",
                "buy_locally_note": "",
            },
        ),
    },
    "power_banks": {
        "title": "Power Banks for Phones",
        "risk_class": "life_safety",
        "summary": "USB-C battery packs that recharge a phone two to four times. Keep them charged.",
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
            "Lithium-ion packs require verified cell protection and BMS cutoffs to avoid thermal "
            "runaway. Purchase UL 2056 / ETL listed packs directly from the manufacturer or authorized "
            "electronics retailers with serial-number recall tracking."
        ),
        "components": (
            {
                "id": "usb_c_bank",
                "name": "UL-Certified USB-C PD Power Bank (10,000-20,000 mAh)",
                "spec": (
                    "UL 2056 listed, bidirectional USB-C PD >=20 W, low-current mode helpful "
                    "for small gear"
                ),
                "buy_locally_note": "",
            },
        ),
    },
    "radio": {
        "title": "Battery AM/FM & Weather Alert Radio",
        "risk_class": "standard",
        "summary": (
            "AA-powered AM/FM radio that keeps receiving news and instructions when cell towers "
            "and internet fail. Weather alerts are a useful extra in the US."
        ),
        "specs": (
            (
                "Receives AM/FM broadcast bands plus your region's weather/alert band "
                "(e.g. all 7 NOAA VHF channels 162.400-162.550 MHz with SAME county filtering "
                "in North America, or DAB / shortwave where used)."
            ),
            (
                "Standard AA or AAA battery bay required; treat hand-crank and miniature solar cells "
                "as backup only."
            ),
            (
                "Simple physical tuning dial or pre-programmed local stations so anyone in the "
                "household can use it in the dark."
            ),
        ),
        "safety_note": "",
        "components": (
            {
                "id": "noaa_radio",
                "name": "NOAA Weather Alert Radio (SAME + AA Backup)",
                "spec": "All 7 NOAA channels, SAME county alert filtering, AA battery backup",
                "buy_locally_note": "",
            },
        ),
    },
    "co_smoke": {
        "title": "Battery-Powered CO & Smoke Alarms",
        "risk_class": "life_safety",
        "summary": "Carbon monoxide and smoke alarms that keep working when the power is out.",
        "specs": (
            (
                "UL 2034 listed carbon monoxide alarm with digital ppm peak display "
                "(catches low-level CO buildup early)."
            ),
            (
                "Battery-powered (10-year sealed lithium or replaceable AA); AC-only alarms "
                "go silent in blackouts."
            ),
            (
                "UL 217 listed photoelectric smoke alarms on every floor; check manufacture "
                "date on the back cover."
            ),
        ),
        "safety_note": (
            "Electrochemical CO sensors have finite 7-10 year lifespans. Buy UL 2034 / UL 217 listed "
            "alarms directly from the manufacturer or major authorized hardware distributors so "
            "manufacture dates, certifications, and recall notices are verifiable."
        ),
        "components": (
            {
                "id": "co_alarm",
                "name": "Battery-Powered Digital Carbon Monoxide Alarm (UL 2034)",
                "spec": "UL 2034 listed, digital ppm readout, battery operation during grid loss",
                "buy_locally_note": "",
            },
        ),
    },
    "battery_station": {
        "title": "Portable Power Station & Solar Panel",
        "risk_class": "life_safety",
        "summary": (
            "A large rechargeable battery with a folding solar panel, for medical devices, a fridge, "
            "and the library computer."
        ),
        "specs": (
            "LiFePO4 (LFP) chemistry ONLY (3,000+ cycles, safer thermal profile than NMC).",
            (
                "UL 2743 / CE safety listing, pure sine wave AC output matched to local voltage "
                "(120V/230V), and verified 32°F (0°C) low-temperature charging cutoff."
            ),
            (
                "Fast AC wall recharge rate (0-80% in ~1 hour) helps during rolling blackouts "
                "when grid power only returns for 1-2 hours at a time."
            ),
            (
                "Keep AC inverter OFF when powering only DC/USB-C loads; AC inverters burn "
                "10-25 W idle continuously."
            ),
            (
                "Standard MC4 / XT60 solar input; check cold-weather panel Voc against the "
                "station's MPPT voltage ceiling."
            ),
        ),
        "safety_note": (
            "Purchase UL 2743 listed LiFePO4 stations directly from the manufacturer or authorized "
            "distributors for verified BMS firmware, 32°F (0°C) charge lockout, and warranty "
            "or recall support."
        ),
        "components": (
            {
                "id": "lfp_station",
                "name": "1 kWh Class LiFePO4 Power Station (UL 2743)",
                "spec": "LiFePO4, UL 2743, pure sine wave, 100 W USB-C DC + 12V DC ports, MPPT solar input",
                "buy_locally_note": "",
            },
            {
                "id": "solar_panel",
                "name": "100W-200W Portable Folding Monocrystalline Solar Panel",
                "spec": "MC4 output, ETFE weatherproof lamination, Voc verified below station MPPT limit",
                "buy_locally_note": "",
            },
        ),
    },
    "air_filter": {
        "title": "Air Purifier (Low-Watt HEPA or Box-Fan MERV-13)",
        "risk_class": "standard",
        "summary": (
            "Clears smoke and fine airborne particles in one closed room on low battery draw "
            "(~15 W), with a hardware-store MERV-13 box-fan backup when grid power is on."
        ),
        "specs": (
            (
                "True HEPA (99.97% at 0.3 micron) with CARB zero-ozone certification; avoid "
                "ionizers or disable them."
            ),
            (
                "OR DIY Corsi-Rosenthal box: post-2012 UL-listed 20-inch box fan + four "
                "20x20x2 inch MERV-13 filters + duct tape."
            ),
            "Keep sealed spare filters on hand; heavy wildfire smoke loads filters in days.",
        ),
        "safety_note": "",
        "components": (
            {
                "id": "hepa_purifier",
                "name": "Low-Watt True HEPA Room Purifier (Non-Ionizing)",
                "spec": "True HEPA, CARB zero-ozone, low-speed draw <15 W for battery compatibility",
                "buy_locally_note": "",
            },
            {
                "id": "corsi_rosenthal",
                "name": 'DIY Corsi-Rosenthal Box (20" Box Fan + 4x MERV-13 Filters)',
                "spec": (
                    "UL-listed post-2012 20-inch box fan + four 20x20x2 inch MERV-13 filters "
                    "+ duct tape"
                ),
                "buy_locally_note": (
                    "Buy a standard 20-inch UL-listed box fan, four 20x20x2 inch MERV-13 pleated "
                    "HVAC filters, and duct tape at your local hardware store."
                ),
            },
        ),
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
                "Sleeping bags with ISO/EN comfort rating matched to unheated winter indoor lows "
                "(synthetic fill handles dampness better than down)."
            ),
            "Closed-cell foam sleeping pad (R-value >= 2.0) underneath to stop heat loss into cold floors.",
            (
                "Vacuum thermos (boil water once during power/stove windows) and rubber "
                "hot-water bottle (fill with hot, not boiling, water; never pair with an electric blanket)."
            ),
        ),
        "safety_note": "",
        "components": (
            {
                "id": "sleeping_bag",
                "name": "ISO-Rated Synthetic Sleeping Bag",
                "spec": "ISO/EN comfort rated (~20°F / -6°C for cold climates), synthetic insulation",
                "buy_locally_note": "",
            },
        ),
    },
}


def _default_gear_toml_path() -> Path:
    return Path(__file__).resolve().parents[2] / "gear" / "gear.toml"


def _load_prep_specs_from_gear_toml(path: Path) -> dict[str, dict[str, Any]]:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    out: dict[str, dict[str, Any]] = {}
    for it in raw.get("items", []):
        if not isinstance(it, dict) or "prep" not in it.get("surfaces", []):
            continue
        prep_id = str(it.get("prep_item_id") or it.get("id") or "").strip()
        if not prep_id:
            continue
        comps: list[dict[str, str]] = []
        for comp in it.get("components", []):
            if not isinstance(comp, dict):
                continue
            comps.append(
                {
                    "id": str(comp.get("id", "")).strip(),
                    "name": str(comp.get("name", "")).strip(),
                    "spec": str(comp.get("spec", "")).strip(),
                    "buy_locally_note": str(comp.get("buy_locally_note", "")).strip(),
                }
            )
        out[prep_id] = {
            "id": str(it.get("id") or prep_id).strip(),
            "title": str(it.get("title", "")).strip(),
            "risk_class": str(it.get("risk_class", "standard")).strip(),
            "summary": str(it.get("summary", "")).strip(),
            "specs": [str(s).strip() for s in it.get("specs", []) if str(s).strip()],
            "safety_note": str(it.get("chain_of_custody_note", "")).strip(),
            "components": comps,
        }
    return out


def get_prep_buying_specs_payload(
    *,
    gear_path: Path | None = None,
    gear_href_prefix: str = "",
) -> dict[str, dict[str, object]]:
    """Return a JSON-serializable copy of link-free buying specs for prep_ui."""
    resolved_path = gear_path if gear_path is not None else _default_gear_toml_path()
    loaded: dict[str, dict[str, Any]] = {}
    if resolved_path.is_file():
        try:
            loaded = _load_prep_specs_from_gear_toml(resolved_path)
        except Exception:
            loaded = {}

    if not loaded:
        for item_id, spec in PREP_BUYING_SPECS.items():
            loaded[item_id] = {
                "id": item_id,
                "title": spec["title"],
                "risk_class": spec["risk_class"],
                "summary": spec["summary"],
                "specs": list(spec["specs"]),
                "safety_note": spec["safety_note"],
                "components": [dict(c) for c in spec.get("components", ())],
            }

    payload: dict[str, dict[str, object]] = {}
    for item_id, entry in loaded.items():
        item_out: dict[str, object] = {
            "title": entry["title"],
            "risk_class": entry["risk_class"],
            "summary": entry["summary"],
            "specs": list(entry["specs"]),
            "safety_note": entry["safety_note"],
            "components": list(entry.get("components", [])),
        }
        if gear_href_prefix:
            gear_item_id = str(entry.get("id") or item_id)
            item_out["gear_href"] = f"{gear_href_prefix}#item-{gear_item_id}"
        payload[item_id] = item_out
    return payload
