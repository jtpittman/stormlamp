"""Reviewed destinations for household questions where similar pages differ in meaning."""

from __future__ import annotations

import re

Page = tuple[str, int]
HEALTH = "stormlamp-household-health"
HAZARDS = "stormlamp-household-hazards"
FOOD = "foodsafety-outage-charts"
FIRST_AID = "stormlamp-household-first-aid"

# Pages with more than one passage or a scan-only table need a specific anchor.
# Never promote the previous table on the same page, or stale, broken table text.
PASSAGE_ANCHORS = {
    ("hesperian-wwhnd", 102): "what to do for a breech birth",
    ("jts-crush-syndrome", 2): "crush syndrome is a reperfusion injury",
    ("jts-crush-syndrome", 3): "before extrication",
    (FIRST_AID, 1): "remove the weight",
    (FIRST_AID, 2): "vented chest seal",
    (FIRST_AID, 3): "tourniquet",
    ("hesperian-wwhnd", 96): "pull on the cord",
    ("hesperian-wwhnd", 484): "do not use doxycycline",
    ("hesperian-dentist", 107): "permanent tooth is worth saving",
    ("who-impac-pregnancy", 194): "if eclampsia is diagnosed",
    ("who-impac-pregnancy", 320): "kangaroo mother care",
    ("msf-eonc", 176): "uterine massage",
    ("jts-pcc-cpg-91", 18): "convert tourniquets",
    ("jts-pcc-cpg-91", 11): "tourniquet conversion",
    ("jts-burn-care", 10): "oral rehydration",
    ("jts-burn-care", 30): "rule of tens",
    ("epa-emergency-water", 1): "8 drops",
    ("dhs-nifog", 112): "146.520",
    ("msf-eonc", 217): "neonatal resuscitation",
    ("who-impac-pregnancy", 243): "stuck shoulders",
    ("msf-eonc", 125): "lovset",
    ("msf-eonc", 128): "mauriceau",
    ("msf-eonc", 242): "postpartum endometritis",
    ("msf-essential-drugs", 37): "pneumonia with no signs",
    ("msf-essential-drugs", 38): "penicillin-allergic",
    ("msf-essential-drugs", 41): "penicillin-allergic",
    ("msf-essential-drugs", 398): "administer undiluted solution",
    ("msf-clinical-guidelines", 95): "signs of severity",
    ("dod-sof-medical-obgyn", 126): "open fractures should be cleaned",
    ("dod-sof-medical-obgyn", 282): "ludwig",
    ("dod-sof-medical-obgyn", 539): "jaw thrust technique",
    ("usphs-ships-medicine-chest", 53): "unlabeled bottles",
    ("usda-home-canning-539", 37): "do not taste food",
    ("usda-home-canning-539", 38): "all suspect containers",
    (FOOD, 6): "full freezer",
    ("usda-home-canning-539", 118): "top two tables",
    ("usda-home-canning-539", 117): "snap and italian",
    ("who-pocket-pediatrics", 152): "severity category",
    ("msf-clinical-guidelines", 228): "wound type together",
    ("fda-home-devices", 9): "back-up system",
    ("fda-food-floods", 3): "damaged cans",
    ("rdpo-emergency-toilets", 5): "double-bag",
    ("indiana-sewer-backups", 1): "sewer backups",
    ("cdc-mold-cleanup", 3): "ammonia",
    ("dhs-nifog", 44): "162.4000",
    ("cdc-mold-cleanup", 4): "20 feet",
    ("cpsc-generator-hazards", 1): "exhaust away",
}

_CHEMICAL = re.compile(
    r"\b(?:chemicals?|toxins?|toxic|fuel|gasoline|petrol|diesel|pesticides?|solvents?|"
    r"heavy metals?|arsenic|benzene|lead|radioactive)\b"
)
_NOTICE = re.compile(
    r"\b(?:water (?:quality )?(?:advisories|advisory|notice|warning|order)|"
    r"boil (?:the )?(?:tap )?water (?:alert|ban)|"
    r"do not (?:drink|use) (?:advisory|order|notice|alert))\b"
)


def _normalized(query: str) -> str:
    return re.sub(
        r"[\s\u2010-\u2015-]+",
        " ",
        query.lower().replace("don\u2019t", "do not").replace("don't", "do not"),
    )


def cleaner_warning(query: str) -> str:
    q = _normalized(query)
    if re.search(r"\bbleach\b", q) and re.search(
        r"\b(?:ammonia|vinegar|acids?|other cleaners?|toilet (?:bowl )?cleaner|glass cleaner)\b", q
    ):
        return (
            "Never mix bleach with ammonia, vinegar, or other cleaners. This can release toxic gas. "
            "If you already mixed them indoors, leave the building and get fresh air."
        )
    return ""


def water_warning(query: str) -> str:
    q = _normalized(query)
    water = re.search(
        r"\b(?:water|tap|(?:my|our|the|private) well|well water|drinking|shower|bathe|boiling)\b", q
    )
    chemical = water and _CHEMICAL.search(q)
    notice = _NOTICE.search(q) or (water and re.search(r"\bdo not (?:use|drink)\b", q))
    if not (chemical or notice):
        return ""
    hazard = (
        "Boiling, disinfecting, and filtering cannot make water with fuel or toxic chemicals safe. "
        "Use bottled water and follow local instructions."
    )
    if not notice:
        return hazard
    return (
        "“Do not use” means avoid all contact, including showers. "
        "“Do not drink” means use bottled water for drinking and cooking. "
        "Under a boil water advisory, use bottled or properly boiled water for drinking. " + hazard
    )


def household_pages(query: str) -> tuple[Page, ...]:
    """Ordered PDF pages in the pinned editions. An absent guide contributes no results."""
    q = _normalized(query)

    def has(pattern: str) -> bool:
        return bool(re.search(r"\b(?:" + pattern + r")\b", q))

    # A loss of services can be background to an immediate emergency, e.g.
    # "the roads are flooded and the baby's head is crowning".
    if has(
        r"crowning|labou?r|birth|deliver the baby|urge to push|not breathing|no pulse|"
        r"choking|unresponsive|severe bleeding|bleeding heavily|chest pain|stroke|seizure|"
        r"heat ?stroke|hypothermia|frostbite|low blood sugar|hypoglycemi\w*|overdose"
    ):
        return ()
    if cleaner_warning(q):
        return (("cdc-mold-cleanup", 3),)
    if water_warning(q):
        safe = ("cdc-make-water-safe", 1)
        notice = ("vce-drinking-water-advisories", 1)
        if has(r"do not (?:drink|use)"):
            return notice, safe
        if _CHEMICAL.search(q):
            return safe, notice
        if has(r"bottles?|infants?|baby|formula"):
            return ("cdc-use-safe-water", 1), notice
        return (notice,)
    if has(r"baby bottles?|infant feeding") and has(r"safe water|tap water"):
        return (("cdc-use-safe-water", 1),)
    if has(r"buckets?") and has(r"toilets?|sewer|sanitation|waste"):
        return ("rdpo-emergency-toilets", 3), ("rdpo-emergency-toilets", 5)
    if has(r"sewage|sewer") and has(r"back\w*|clean\w*|basement|spill\w*"):
        return (("indiana-sewer-backups", 1),)
    if has(r"canned|canning|jars?") and has(r"bulg\w*|swollen|spurt\w*|spoiled|botulism"):
        return ("usda-home-canning-539", 37), ("usda-home-canning-539", 38)
    if has(r"canning|canner|pressure can") and has(r"(?:snap|green|wax|italian|string) beans?"):
        return ("usda-home-canning-539", 118), ("usda-home-canning-539", 117)

    flood = has(r"flood\w*|unsafe water")
    outage = has(r"outages?|blackout|power|electricity|without refrigeration|no fridge")
    medicine = has(r"pills?|medicines?|medications?|meds?|drugs?|prescriptions?|insulin")
    if flood and medicine:
        return ((HEALTH, 2),)
    if has("medicare") and has(r"disaster|emergency|pharmacy|dialysis"):
        return (("cms-disaster-care", 3 if has("dialysis") else 1),)
    if has("insulin") and (outage or has(r"fridge|refrigerat\w*|storage|store|warm|frozen|temperature")):
        return ((HEALTH, 3),)
    if has(r"refills?|pharmac(?:y|ies|ist)") and (medicine or has(r"emergency|clos\w*|disaster")):
        return ((HEALTH, 1),)
    if has("dialysis") and (outage or has(r"clos\w*|emergency|disaster|miss\w*|hurricane|alternate")):
        return ((HEALTH, 4),)
    if (outage or has(r"batter\w*|backup|runtime")) and has(
        r"cpap|bipap|oxygen|concentrator|ventilator|medical (?:device|equipment)s?"
    ):
        return (HEALTH, 5), ("fda-home-devices", 9)
    if has(r"respiratory (?:infection|illness|virus)") and has(r"home|house\w*|spread|prevent\w*"):
        return ((HEALTH, 6),)
    if (
        has(r"dehydrat\w*")
        and has(r"child\w*|kids?|baby|infant\w*|toddler|\d+ year old")
        and has(r"signs?|symptoms?|tell|recognize|assess\w*")
    ):
        return (("who-pocket-pediatrics", 152),)
    if has(r"tetanus") and (flood or has(r"wounds?|cut|puncture\w*|injur\w*")):
        return (HEALTH, 7), ("msf-clinical-guidelines", 228)
    if flood and has(r"food\w*|pantry|cans|packages?|groceries"):
        return ("fda-food-floods", 3), ("fda-food-floods", 4)
    if flood and has(r"well|wells") and has(r"testing|test|private|drinking"):
        return (("epa-flooded-wells", 3),)
    if flood and has(r"mold|reentry|electrical|go back"):
        return (("cdc-mold-cleanup", 2),)
    if has("cisterns?") and has(r"flood\w*|disinfect\w*|clean\w*"):
        return (("cdc-cisterns-after-floods", 1),)
    if has(r"diarrhea") and has(r"prevent\w*") and has(r"flood\w*|disaster"):
        return (("cdc-prevent-diarrhea", 1),)
    if flood and has(r"drive|driving|turn around|cross\w*|flooded roads?|road safety"):
        return ((HAZARDS, 1),)
    if has(r"earthquakes?|earth quake") and has(r"shak\w*|cover|indoors?|drop|hold|during"):
        return ((HAZARDS, 2),)
    if has(r"tornado(?:es)?") and has(r"basement|shelter|safe room|warning|cover|during"):
        return ((HAZARDS, 3),)
    if has(r"pipes?") and has(r"freez\w*|frozen|thaw\w*"):
        return ((HAZARDS, 4),)
    if has("generators?") and has(r"distance|how far|where|outdoors?|garage|placement"):
        return ("cdc-mold-cleanup", 4), ("cpsc-generator-hazards", 1)
    if has("simplex") and has(r"ham|amateur|vhf|2 meter\w*|calling"):
        return (("dhs-nifog", 112),)
    if has("bleach") and has(r"drops?") and has(r"gallons?|liters?|litres?"):
        return (("epa-emergency-water", 1),)
    if has("weather radio|noaa radio") or (
        has("emergency alerts?") and has(r"phones?|internet|cell|radio")
    ):
        return (("dhs-nifog", 44),)
    if (
        has(r"refreez\w*|freezer|frozen food\w*")
        and not medicine
        and (outage or has(r"thaw\w*|refreez\w*|half full|stay cold"))
    ):
        return (FOOD, 6), (FOOD, 7)
    if (
        not medicine
        and (outage or has(r"overnight|discard|throw away|stopped working|broke|warm"))
        and has(r"fridge|refrigerator|refrigerated food\w*|eggs?|cheese\w*|leftovers?")
    ):
        pages = [(FOOD, 1)]
        if has(r"cheese\w*|meat|leftovers?"):
            pages.append((FOOD, 2))
        if has(r"eggs?|dairy|milk|formula"):
            pages.append((FOOD, 3))
        return tuple(pages)
    return ()


# These slugs identify the English pages. Look them up only in an installed
# Ready.gov archive, where title search alone misses e.g. "no air conditioning".
_READY_TOPICS = (
    ("earthquakes", r"earthquakes?|earth quake"),
    ("tornadoes", r"tornado(?:es)?"),
    ("wildfires", r"wildfires?|wildfire smoke|smoke (?:in|from) (?:the )?wildfires?"),
    ("heat", r"extreme heat|heat wave|heatwave|no air conditioning|without (?:ac|air conditioning)"),
    ("winter-weather", r"winter (?:storm|power|outage)|without (?:a furnace|heat)|frozen pipes?"),
    ("floods", r"flooded (?:home|house|road)|(?:drive|road|turn around|return).*flood\w*"),
    ("hazmat", r"chemical(?:s| spill)? (?:shelter|release|leak|plume)|spilled chemicals"),
    ("people-disabilities", r"wheelchair|mobility aid|dialysis"),
    ("pets", r"(?:evacuat\w*|shelter).*\b(?:dog|cat|pets?)|(?:dog|cat|pets?).*(?:evacuat\w*|shelter)"),
    ("evacuation", r"evacuat\w*|go bags?"),
    ("plan", r"family (?:meet\w*|reuni\w*|communication)|meeting place"),
    ("financial-preparedness", r"(?:emergency|important) documents|documents.*(?:copies|paper)"),
    ("alerts", r"emergency alerts?|(?:noaa|weather) radio"),
    ("get-tech-ready", r"(?:save|conserve) (?:phone )?battery|emergency texting"),
    ("water", r"(?:water|taps?).*(?:per person|stor\w*|containers?)|stor\w* (?:drinking )?water"),
    ("food", r"no cook|shelf stable|charcoal|emergency food|food suppl\w*"),
    ("power-outages", r"power outage\w*|outage\w*|backup power|blackouts?"),
)


def ready_article(query: str) -> str | None:
    q = _normalized(query)
    for slug, pattern in _READY_TOPICS:
        if re.search(r"\b(?:" + pattern + r")\b", q):
            return f"www.ready.gov/{slug}"
    return None
