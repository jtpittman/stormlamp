"""Narrow first-aid and clinical lookups in the editions shipped with the starter pack."""

from __future__ import annotations

import re

from stormlamp.household_search import FIRST_AID, Page

BREECH = ("hesperian-wwhnd", 102)
CRUSH = (FIRST_AID, 1)
CRUSH_PROTOCOL = ("jts-crush-syndrome", 2)
UNKNOWN_MEDICINE = ("usphs-ships-medicine-chest", 53)

_MEDICINE = r"(?:pill|tablet|capsule|medicine|medication|drug)s?"
UNKNOWN_MEDICINE_RE = re.compile(
    rf"\b(?:unlabelled|unlabeled|unmarked|unidentified|unknown)\b[^.!?]{{0,40}}\b{_MEDICINE}\b|"
    rf"\b{_MEDICINE}\b[^.!?]{{0,40}}\b(?:no markings|no label|unlabelled|unlabeled|unmarked)\b",
    re.IGNORECASE,
)


SHOULDER_EMERGENCY = re.compile(
    r"\b(?:shoulder dystocia|shoulders? (?:are |is )?(?:stuck|won.t come out)|turtle sign)\b", re.I
)
POSTPARTUM_BLEEDING = re.compile(
    r"\b(?:postpartum (?:ha?emorrhage|bleeding)|heavy bleeding after (?:birth|delivery)|"
    r"(?:gave birth|delivered|after birth).{0,55}(?:soaking|bleeding heavily|heavy bleeding))\b",
    re.I,
)
_INGESTED = re.compile(r"\b(?:swallowed|ate|took|ingested|overdos\w*)\b", re.I)


def _has(text: str, pattern: str) -> bool:
    return bool(re.search(r"\b(?:" + pattern + r")\b", text))


def equipment_trapped(query: str) -> bool:
    """Separate a recovery question from a crushed or trapped occupant."""
    q = query.lower()
    return _has(
        q,
        r"(?:truck|car|vehicle|van|bike|equipment|tools?) (?:is |are |was |were |being )?"
        r"(?:pinned|trapped|buried|stuck|crushed)",
    ) and not _has(
        q,
        r"injur\w*|hurt|bleed\w*|crush syndrome|legs?|arms?|limbs?|inside|underneath|"
        r"driver|passengers?|occupants?|someone|victim|patient|person|child|"
        r"(?:he|she|i|we|they) (?:is |are |am |was |were )?(?:trapped|pinned|stuck)",
    )


def _crush(q: str) -> bool:
    if _has(
        q,
        r"(?:prevent\w*|avoid|make sure) .{0,45}(?:trapped|crushed|pinned|crush injur\w*)|"
        r"splinter|fingernail",
    ):
        return False
    if _has(q, r"crush (?:syndrome|injur(?:y|ies))"):
        return True
    if equipment_trapped(q):
        return False
    if not _has(
        q,
        r"legs?|arms?|limbs?|thighs?|pelvis|someone|somebody|person|neighbou?r|man|woman|child|"
        r"friend|victim|patient|brother|sister|daughter|son|mom|dad|husband|wife|him|her|me|"
        r"(?:he|she|i)(?:[\x27\u2019](?:m|s))? (?:is |am |was )?(?:pinned|trapped|stuck)",
    ):
        return False
    return _has(
        q,
        r"(?:pinned|trapped|crushed|buried|stuck|caught) (?:under|beneath|between)|"
        r"(?:pinned|trapped|crushed|buried) (?:in|by) .{0,32}(?:rubble|debris|slab|wall|beam|tree)|"
        r"(?:wall|beam|tree|slab|roof|building) .{0,32}(?:fell|collapsed|lying|resting) (?:on|onto|across)|"
        r"collapsed (?:a )?(?:\w+ ){0,2}wall (?:on|onto|across)|"
        r"(?:lift|got|get|remove) (?:a |the )?(?:slab|beam|wall|car|truck|bookshelf|tree|weight) "
        r"off (?:her|him|me|them|my|his)",
    )


def _breech(q: str) -> bool:
    if _has(
        q,
        r"after (?:a )?breech|baby was born|just born|fell|fall\w*|jump\w*|landed|dived|"
        r"turn(?:ing|ed)?|before labou?r|prenatal|previous|last pregnancy",
    ):
        return False
    labor = _has(q, r"birth|childbirth|delivery|labou?r|pushing|contractions")
    if labor and _has(
        q, r"breech|(?:feet|foot|toes) (?:is |are )?(?:sticking out|showing)|see .{0,20}(?:foot|feet|toes)"
    ):
        return True
    return (labor or _has(q, "baby")) and _has(
        q,
        r"(?:feet|foot|bottom|butt|bum|buttocks?) (?:is |are )?(?:coming |come )?(?:out )?first|"
        r"(?:feet|foot|bottom|buttocks?) instead of (?:a |the )?head",
    )


def incident_pages(query: str) -> tuple[Page, ...]:
    """Select a passage only for a recognizable problem. Keep professional protocols distinct."""
    q = re.sub(r"[\s\u2010-\u2015-]+", " ", query.lower()).strip()

    def has(pattern: str) -> bool:
        return _has(q, pattern)

    if SHOULDER_EMERGENCY.search(q):
        return (("who-impac-pregnancy", 243),)
    if POSTPARTUM_BLEEDING.search(q):
        return (("msf-eonc", 176),)
    if (
        has(r"newborn|just born|at birth")
        and has(r"not breathing|isn.t breathing|not crying|limp")
        and not has(r"(?:mom|mother|wife|woman) (?:is )?(?:not breathing|isn.t breathing)")
    ):
        return (("msf-eonc", 217),)
    if has(r"not breathing|isn.t breathing|stopped breathing|no pulse|drills?"):
        return ()
    if has(r"pregnant|pregnancy|eclampsia") and has(r"seizures?|convuls\w*|eclampsia"):
        return (("who-impac-pregnancy", 194),)
    if has("unresponsive"):
        return ()
    if UNKNOWN_MEDICINE_RE.search(q):
        return () if _INGESTED.search(q) else (UNKNOWN_MEDICINE,)
    if has(r"lovset|mauriceau") and has(r"breech|delivery"):
        return ("msf-eonc", 125), ("msf-eonc", 128)
    if _breech(q):
        return (BREECH,)
    if _crush(q):
        if has(r"jts|pfc|clinician|paramedic|medic|crush syndrome protocol"):
            return CRUSH_PROTOCOL, ("jts-crush-syndrome", 3)
        return (CRUSH,)
    if has(r"placenta|afterbirth") and has(r"stuck|retained|pull|won.t come|hasn.t come"):
        return (("hesperian-wwhnd", 96),)
    if has(r"postpartum|after (?:\w+ ){0,2}(?:birth|delivery)|gave birth|lochia") and has(
        r"fever|chills|foul smelling|endometritis"
    ):
        return (("msf-eonc", 242),)
    if has(r"premature|preterm|preemie|low birth weight") and has(r"warm\w*|hypothermia|kangaroo|cold"):
        return (("who-impac-pregnancy", 320),)
    if has(r"rattlesnake|copperhead|cottonmouth") and has(r"bit\w*|venom|fang\w*"):
        return ((FIRST_AID, 3),)
    if has(r"snake\w*|venom\w*"):
        return ()
    if has(r"tourniquet") and has(r"hours?|hrs?|convert\w*|all night|remove|take .{0,20}off"):
        return ("jts-pcc-cpg-91", 18), ("jts-pcc-cpg-91", 11)
    if has(r"burns?|burned|burnt") and has(r"tbsa|iv fluids?|oral resuscitation"):
        return ("jts-burn-care", 10), ("jts-burn-care", 30)
    if (
        has("chest")
        and has(r"indrawing|sucking in|pulling in")
        and has(r"baby|child|toddler|infant|(?:he|she).s [1-4]|[1-4] year old")
    ):
        return (("msf-clinical-guidelines", 95),)
    if (
        has("chest")
        and has(r"puncture|penetrating|chest seal|wound|hole|stabbed|gunshot")
        and has(r"puncture|penetrating|chest seal|open|sucking|bubbling|hole|stabbed|gunshot")
    ):
        return ((FIRST_AID, 2),)
    if has(r"ludwig\w*") or (
        has(r"tooth\w*|molar|dental|abscess") and has(r"swallow\w*|drooling|floor of the mouth|airway")
    ):
        return (("dod-sof-medical-obgyn", 282),)
    if has(r"jaw thrust") or (
        has("airway") and has(r"neck|spine|spinal|cervical") and has(r"fall|fell|fracture|broken|injur\w*")
    ):
        return (("dod-sof-medical-obgyn", 539),)
    if has(r"open fracture|compound fracture|bone .{0,30}(?:through|poking|sticking out|exposed)"):
        return (("dod-sof-medical-obgyn", 126),)
    if has(r"amoxicillin|amoxil|augmentin|co amoxiclav"):
        if has(r"allerg\w*|anaphyla\w*"):
            combo = has(r"clavulan\w*|augmentin|amoxiclav")
            return (("msf-essential-drugs", 41 if combo else 38),)
        if has(r"pneumonia") and has(r"child\w*|p[ae]+diatric|toddler|baby"):
            # The oral monograph explicitly excludes severe pneumonia.
            return ("msf-clinical-guidelines", 95), ("msf-essential-drugs", 37)
    if has(r"epinephrine|adrenaline") and has(r"ampou?les?|concentration|mg/ml|1:1000|1:1,000"):
        return (("msf-essential-drugs", 398),)
    if has(r"tetracycline|doxycycline") and has(r"old|expir\w*|degraded|discolored"):
        return (("hesperian-wwhnd", 484),)
    if has(r"tooth|teeth") and has(r"knocked|avulsed|replant\w*|fell out"):
        return (("hesperian-dentist", 107),)
    return ()
