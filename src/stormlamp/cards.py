"""Quick card selection and presentation for the library, chat, CLI, and evaluations."""

from __future__ import annotations

import html
import re

from stormlamp.binder import (
    render_card_diagram_html,
    render_card_steps_items_html,
    render_card_table_html,
)
from stormlamp.incident_search import POSTPARTUM_BLEEDING, SHOULDER_EMERGENCY, UNKNOWN_MEDICINE_RE
from stormlamp.manifest import GoldenMinuteCard
from stormlamp.search import (
    detect_patient_species,
    expand_query_tokens,
    focus_search_tokens,
    is_veterinary_doc,
    reference_pages,
)

MEDICAL_CATEGORIES = ("obstetrics", "pharmacology_peds", "trauma_pcc")

_GENERIC_TITLE_WORDS = frozenset(
    {
        "adult",
        "age",
        "air",
        "big",
        "car",
        "care",
        "check",
        "clean",
        "close",
        "come",
        "coming",
        "day",
        "direct",
        "door",
        "emergency",
        "first",
        "floor",
        "give",
        "guide",
        "handle",
        "high",
        "home",
        "hour",
        "inside",
        "keep",
        "kit",
        "last",
        "leave",
        "line",
        "lines",
        "local",
        "low",
        "major",
        "make",
        "minute",
        "open",
        "outside",
        "over",
        "place",
        "plan",
        "quick",
        "rise",
        "room",
        "run",
        "safe",
        "safety",
        "severe",
        "sheet",
        "stay",
        "time",
        "turn",
        "under",
        "use",
        "wide",
        "year",
    }
)

_NON_SPECIFIC_CARD_TOKENS = frozenset(
    {
        "adult",
        "air",
        "apartment",
        "away",
        "baby",
        "back",
        "bag",
        "being",
        "body",
        "box",
        "building",
        "call",
        "car",
        "care",
        "child",
        "clean",
        "clear",
        "close",
        "closed",
        "cover",
        "crush",
        "day",
        "days",
        "decon",
        "decontaminate",
        "decontamination",
        "door",
        "doors",
        "dry",
        "fan",
        "fans",
        "fast",
        "feet",
        "filter",
        "filters",
        "first",
        "flat",
        "floor",
        "fresh",
        "front",
        "full",
        "hand",
        "hands",
        "head",
        "heavy",
        "help",
        "high",
        "hold",
        "home",
        "hour",
        "hours",
        "house",
        "illness",
        "indoor",
        "indoors",
        "infant",
        "inside",
        "isolation",
        "keep",
        "line",
        "lines",
        "long",
        "low",
        "mask",
        "mouth",
        "move",
        "nose",
        "off",
        "open",
        "outdoor",
        "outdoors",
        "outside",
        "over",
        "people",
        "person",
        "place",
        "plastic",
        "pull",
        "push",
        "put",
        "remove",
        "reuse",
        "rise",
        "roll",
        "room",
        "rotate",
        "rule",
        "rules",
        "safe",
        "safely",
        "seal",
        "second",
        "seconds",
        "set",
        "severe",
        "should",
        "shut",
        "side",
        "skin",
        "slow",
        "small",
        "stay",
        "stop",
        "strip",
        "tape",
        "time",
        "top",
        "total",
        "touch",
        "turn",
        "turning",
        "two",
        "under",
        "unit",
        "vent",
        "vents",
        "wait",
        "walk",
        "wall",
        "warm",
        "wash",
        "wet",
        "window",
        "windows",
        "wrap",
    }
)

_PAGE_CARDS = {
    ("jts-pcc-cpg-91", 18): "severe-bleeding",
    ("dhs-nifog", 112): "blackout-radio-distress",
    ("epa-emergency-water", 1): "water-ors",
    ("dhs-nifog", 44): "blackout-radio-distress",
    ("cdc-mold-cleanup", 4): "generator-battery-safety",
}

_CARD_SUPPLEMENTAL_TERMS: dict[str, str] = {
    "air-radiation-shelter": (
        "airborne pandemic respirator n95 p100 elastomeric hepa merv corsi "
        "airlock biohazard pathogen aerosol plume"
    ),
}

_ACUTE_CHAT_CARD_TRIGGERS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("birth-emergencies", SHOULDER_EMERGENCY),
    ("birth-emergencies", POSTPARTUM_BLEEDING),
    (
        "birth-emergencies",
        re.compile(
            r"\bcord (?:is )?(?:prolapse\w*|coming out|hanging out|visible|ahead of|before)\b",
            re.I,
        ),
    ),
    (
        "severe-bleeding",
        re.compile(
            r"\b(?:blood .{0,16}spurt\w*|spurt\w* .{0,25}(?:blood|bleed\w*|artery|cut|laceration)|"
            r"arterial\s+bleed\w*|gushing\s+blood|bleeding\s+(?:heavily|out|profusely)|"
            r"(?:heavy|massive|severe|uncontrolled)\s+bleed\w*|severed\s+(?:artery|limb|arm|leg|finger)|"
            r"amputat\w*|deep\s+(?:laceration|gash|cut)\s+.*bleed\w*)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "cpr-aed",
        re.compile(
            r"\b(not\s+breathing|isn[\x27\u2019]?t breathing|stopped\s+breathing|no\s+pulse|"
            r"cardiac\s+arrest|cpr|chest\s+compressions?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "anaphylaxis-epipen",
        re.compile(
            r"\b(anaphyla\w*|epipen|(?:tongue|throat) (?:is )?(?:swelling|swollen|closing))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "choking",
        re.compile(
            r"\b(chok(?:ing|ed)|gagging silently|cannot\s+speak\s+or\s+cough|"
            r"can'?t\s+breathe.*throat|stuck .{0,24}(?:no sound|isn.t making any sound)|"
            r"airway\s+blocked|heimlich)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "burns-scalds",
        re.compile(
            r"\b(burn\w* .{0,22}(?:tbsa|percent|% of)|"
            r"(?:major|severe|deep|third[- ]degree|2nd[- ]degree|second[- ]degree|chemical|boiling)\s+"
            r"(?:burn\w*|scald\w*)|scald\w*\s+burn\w*|boiling\s+water\s+(?:spill\w*|splash\w*|burn\w*)|"
            r"chemical\s+splash\w*\s+(?:in\s+eye|on\s+skin))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "opioid-naloxone",
        re.compile(
            r"\b(opioid\s+overdose|fentanyl\s+overdose|heroin\s+overdose|\bnaloxone\b|\bnarcan\b|"
            r"pinpoint\s+pupils.*breathing)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "poisoning",
        re.compile(
            r"\b(swallowed (?:\w+ ){0,3}(?:poison|bleach|cleaner|chemical|pills?|tablets?|capsules?|"
            r"button battery|battery)|(?:ate|took|ingested) (?:\w+ ){0,2}unknown (?:pills?|tablets?)|"
            r"pill\s+overdose|drank\s+(?:bleach|cleaner|chemical|antifreeze))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "fire-gas-co",
        re.compile(
            r"\b(smell\s+(?:natural\s+)?gas|(?:natural )?gas (?:smell|odor|leak)|"
            r"rotten[- ]egg\s+(?:gas|smell|odor)|"
            r"co\s+alarm\s+(?:beeping|going\s+off|sounding)|(?<!prevent\s)carbon\s+monoxide\s+poison\w*|"
            r"lithium\s+battery\s+fire|grease\s+fire)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "downed-lines-electrical",
        re.compile(
            r"\b(downed\s+(?:power\s+)?(?:line|lines|wire|wires)|wire\s+on\s+(?:car|vehicle)|"
            r"(?:snapped|fallen|live) (?:a )?(?:utility |power )?(?:wire|line)|electrocut\w*)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "air-radiation-shelter",
        re.compile(
            r"\b(nuclear\s+(?:blast|flash|fallout|detonation)|fallout\s+(?:cloud|dust|shelter\s+now)|"
            r"blinding\s+flash|chemical\s+(?:plume|cloud|leak)\s+(?:outside|order|alert))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "heatstroke-hypothermia",
        re.compile(
            r"\b(heat ?stroke|(?:heat ?wave|hot skin|overheated).{0,60}(?:collaps\w*|confus\w*)|"
            r"(?:collaps\w*|confus\w*).{0,45}hot skin|shivering (?:has )?stopped|stopped shivering)\b",
            re.I,
        ),
    ),
)


def _stem_lite(tok: str) -> str:
    """Lightweight English stemmer for quick-card matching (e.g. evacuate/evacuation -> evacu)."""
    t = tok.lower()
    for suf in ("ation", "ition", "ings", "ing", "ions", "ion", "ies", "ate", "ed", "es", "er", "ly", "s"):
        if t.endswith(suf) and len(t) - len(suf) >= 4:
            return t[: -len(suf)]
    return t


def _token_forms(text: str) -> tuple[set[str], set[str]]:
    raw = {t.lower() for t in re.findall(r"[A-Za-z0-9]+", text) if len(t) >= 2}
    stems = {_stem_lite(t) for t in raw}
    return raw, stems


_NON_SPECIFIC_CARD_STEMS = frozenset(_stem_lite(w) for w in _NON_SPECIFIC_CARD_TOKENS)


_BREATHING_SUBJECT = re.compile(
    r"\b(?:(?P<adult>adult|woman|man|mother|mom|mum|wife|father|dad|husband)|"
    r"(?P<infant>baby|infant|new[- ]?born|(?:[1-9]|1[01])[- ](?:months?|mo)(?:[- ]old)?|"
    r"\d{1,2}[- ]days?[- ]old|(?:[1-9]|[1-4]\d|5[01])[- ]weeks?[- ]old))\b",
    re.I,
)
_AT_BIRTH = re.compile(
    r"\b(?:new[- ]?born|just[- ](?:been )?born|at birth|born (?:limp|blue|silent|breech))\b", re.I
)
_DELIVERY = re.compile(r"\b(?:just (?:delivered|gave birth)|after (?:birth|delivery))\b", re.I)
_BREATHING = re.compile(r"\b(?:(?:not|isn[\x27\u2019]?t|stopped) breathing|no breaths?|cpr)\b", re.I)


def _subject_at(text: str, trigger: re.Match[str]) -> str | None:
    """Prefer the last subject before the symptom, then the first one after it."""
    subjects = list(_BREATHING_SUBJECT.finditer(text))
    subject = next((m for m in reversed(subjects) if m.end() <= trigger.start()), None)
    if not subject and subjects:
        subject = subjects[0]
    return subject.lastgroup if subject else None


def _breathing_card(query: str) -> str | None:
    """Use the age and event in the question, independent of cross-references in card text."""
    # A short follow-up like "Not breathing!" continues the preceding subject.
    query = re.sub(
        r"[.!?;\n]+\s*(?=(?:(?:s?he|it) )?(?:not (?:breathing|crying)|isn.t breathing|"
        r"stopped breathing|no breaths?)\b)",
        " ",
        query,
        flags=re.I,
    )
    for text in re.split(r"[.!?;\n]+", query):
        text = " ".join(text.split())
        breathing = _BREATHING.search(text)
        trigger = breathing or re.search(r"\b(?:limp|blue|gasping|not crying)\b", text, re.I)
        if not trigger:
            continue
        subject = _subject_at(text, trigger)
        if subject == "adult":
            if breathing:
                return "cpr-aed"
            continue
        if _AT_BIRTH.search(text) or (subject and _DELIVERY.search(text)):
            return "newborn-breathing"
        if subject and breathing:
            return "infant-cpr"
    return None


def _match_acute_chat_quick_cards(
    cards: list[GoldenMinuteCard],
    query: str,
) -> list[GoldenMinuteCard]:
    """Return unmistakable 60-second life-safety cards for `<50 ms` preview above AI chat."""
    cleaned = query.strip()
    if not cleaned:
        return []
    by_id = {c.id: c for c in cards}
    species = detect_patient_species(cleaned)
    preferred = _breathing_card(cleaned) if species == "human" else None
    out = [by_id[preferred]] if preferred in by_id else []
    # Do not infer bleeding from a proposed treatment (e.g. a snakebite tourniquet)
    # or from an explicit denial. Keep any separate emergency in the same question.
    cleaned = re.sub(r"\b(?:no|without|not) (?:heavy |severe )?bleeding\b", "", cleaned, flags=re.I)
    for card_id, pattern in _ACUTE_CHAT_CARD_TRIGGERS:
        trigger = pattern.search(cleaned)
        if not trigger:
            continue
        if card_id == "choking":
            if any(c.id == "anaphylaxis-epipen" for c in out):
                continue
            if _subject_at(cleaned, trigger) == "infant":
                card_id = "infant-choking"
        if card_id == "severe-bleeding" and any(c.id == "birth-emergencies" for c in out):
            continue
        if (
            card_id == "anaphylaxis-epipen"
            and re.search(
                r"\b(?:in the past|history of|previous\w*|concentration|dosing error)\b", cleaned, re.I
            )
            and not re.search(
                r"\b(?:wheez\w*|swelling|swollen|hives|throat (?:is )?closing)\b", cleaned, re.I
            )
        ):
            continue
        if species == "pet" and card_id in {"birth-emergencies", "choking", "infant-choking", "cpr-aed"}:
            continue
        if preferred and card_id == "cpr-aed":
            continue
        if card_id in by_id and by_id[card_id] not in out:
            out.append(by_id[card_id])
            if len(out) >= 2:
                break
    return out


def _specific_card(query: str) -> str | None:
    """Strong subject cues for cards whose titles or instructions overlap other cards."""
    q = query.lower()
    if re.search(
        r"\b(?:crowning|urge to push|deliver the baby|umbilical cord|nuchal cord|cut the cord)\b", q
    ):
        return "birth-imminent"
    if "pushing" in q and re.search(r"\b(?:baby.s head|head .{0,8}visible)\b", q):
        return "birth-imminent"
    if re.search(r"\b(?:chest pain|(?:crushing|severe) pain in (?:my|the|his|her) chest)\b", q):
        return "stroke-chest-seizure-glucose"
    if re.search(
        r"\b(?:tylenol|motrin|advil|paracetamol|acetaminophen|ibuprofen|fever)\b", q
    ) and re.search(r"\b(?:child\w*|toddler|baby|infant|kids?)\b", q):
        return "child-fever-doses"
    if re.search(r"\btourniquets?\b", q) and not re.search(r"\b(?:snake\w*|venom|rattlesnake)\b", q):
        return "severe-bleeding"
    if re.search(r"\b(?:ors|rehydration|rolling boil)\b|\bbleach\b.*\b(?:drops?|gallons?|liters?)\b", q):
        return "water-ors"
    if re.search(r"\b(?:lifepo4|lithium iron phosphate)\b", q):
        return "generator-battery-safety"
    if re.search(r"\b(?:simplex|frs|gmrs|ham radio|mayday)\b", q):
        return "blackout-radio-distress"
    return None


def _match_golden_cards(
    cards: list[GoldenMinuteCard],
    query: str,
    *,
    categories: tuple[str, ...] | None = None,
) -> list[GoldenMinuteCard]:
    raw_core, extra = expand_query_tokens(query)
    core = focus_search_tokens(raw_core)
    if not core and not extra:
        return []
    specific_core = [t for t in core if _stem_lite(t) not in _NON_SPECIFIC_CARD_STEMS]
    core_stems = {_stem_lite(t) for t in core}
    extra_only = [
        t
        for t in extra
        if _stem_lite(t) not in core_stems and _stem_lite(t) not in _NON_SPECIFIC_CARD_STEMS
    ]
    extra_stems = {_stem_lite(t) for t in extra_only}
    species = detect_patient_species(query)
    # "Pressure" in a canning chart and "chemical" in drinking water do not
    # identify injuries. Keep explicit emergencies and household additions.
    pages = reference_pages(query)
    manual_topic = bool(pages) and not re.search(r"\b(?:n95|respirators?|fallout)\b", query, re.I)
    # A preparation or repair query can mention a pill, a battery, or a shock
    # without describing an exposure. Still show explicit acute emergencies.
    if (
        species == "human"
        and "chest pain" not in query.lower()
        and re.search(
            r"\bcrush(?:ing|ed)? (?:[\w\x27\u2019]+ ){0,2}(?:pills?|medications?|tablets?|medicines?)\b|"
            r"\binverter\b.{0,90}\b(?:fuses?|repair|multimeter|mosfets?)\b",
            query,
            re.I,
        )
    ):
        manual_topic = True
    acute = _match_acute_chat_quick_cards(cards, query) if species == "human" else []
    companion = _PAGE_CARDS.get(pages[0]) if pages else None
    preferred = _specific_card(query) if not manual_topic and species == "human" else None
    # Preserve emergency order across search and chat, independent of binder order.
    priority = [c.id for c in acute]
    if not priority and (primary := companion or preferred):
        priority.append(primary)
    first: list[GoldenMinuteCard] = []
    scored: list[tuple[tuple[int, int, int, int, int], GoldenMinuteCard]] = []
    for card in cards:
        card_is_pet = (
            card.module == "pets" or card.category == "pets" or is_veterinary_doc(card.id, card.title)
        )
        if species == "human" and card_is_pet:
            continue
        if (
            categories is not None
            and card.category not in categories
            and not (species == "pet" and card_is_pet and categories == MEDICAL_CATEGORIES)
        ):
            continue
        if card.id in priority:
            first.append(card)
            continue
        if (manual_topic or acute or preferred) and not card.id.startswith("local-"):
            continue
        # A pet birth and a fall into water can share subjects with the injury
        # and drinking-water cards without having any of their indications.
        if (
            card.id == "pet-emergency"
            and re.search(r"\b(?:breech|birth|labou?r|whelp\w*|dystocia)\b", query, re.I)
            and not re.search(r"\b(?:bleed\w*|injur\w*|poison\w*|overheat\w*|collaps\w*)\b", query, re.I)
        ):
            continue
        if card.id == "water-ors" and re.search(
            r"\b(?:fell|jumped|landed|dived|dove)\b.{0,45}\b(?:in|into) (?:\w+ ){0,2}water\b", query, re.I
        ):
            continue
        if card.id == "birth-emergencies" and not re.search(
            r"\b(?:birth|labou?r|baby|pregnan\w*|cord|shoulders?|postpartum|dystocia|delivery)\b",
            query,
            re.I,
        ):
            continue
        if card.id == "child-fever-doses" and (
            UNKNOWN_MEDICINE_RE.search(query)
            or not re.search(
                r"\b(?:fever|tylenol|motrin|advil|paracetamol|acetaminophen|ibuprofen)\b", query, re.I
            )
        ):
            continue
        supp = _CARD_SUPPLEMENTAL_TERMS.get(card.id, "")
        title_raw, title_stems = _token_forms(card.title)
        use_raw, use_stems = _token_forms(f"{card.summary} {card.use_when} {supp}")
        table_text = " ".join(
            [
                " ".join(card.table_headers),
                *(" ".join(row) for row in card.table_rows),
            ]
        )
        body_text = " ".join(
            [
                card.title,
                card.summary,
                card.use_when,
                card.first_action,
                " ".join(card.never_do),
                " ".join(card.steps),
                table_text,
                supp,
            ]
        )
        all_raw, all_stems = _token_forms(body_text)

        def _matches(tok: str, raw_set: set[str], stem_set: set[str]) -> bool:
            if tok in raw_set:
                return True
            return len(tok) >= 4 and _stem_lite(tok) in stem_set

        title_hit = any(
            tok not in _GENERIC_TITLE_WORDS and _matches(tok, title_raw, title_stems)
            for tok in specific_core
        )
        use_hit = any(_matches(tok, use_raw, use_stems) for tok in specific_core if len(tok) >= 3)
        specific_core_hits = len(
            {_stem_lite(tok) for tok in specific_core if _matches(tok, all_raw, all_stems)}
        )
        extra_hits = len({st for st in extra_stems if st in all_stems or st in all_raw})
        pet_card_match = (
            species == "pet" and card_is_pet and (specific_core_hits >= 1 or use_hit or extra_hits >= 1)
        )
        matched_card = (
            title_hit
            or specific_core_hits >= 2
            or (specific_core_hits >= 1 and (extra_hits >= 2 or (use_hit and len(core) <= 2)))
            or extra_hits >= 3
            or pet_card_match
        )
        if matched_card:
            if species == "pet":
                if card_is_pet:
                    species_rank = 2
                elif card.module in ("birth", "infant") or card.id == "cpr-aed":
                    continue
                else:
                    species_rank = 1
            else:
                species_rank = 0 if card_is_pet else 1
            scored.append(
                (
                    (species_rank, int(title_hit), specific_core_hits, int(use_hit), extra_hits),
                    card,
                )
            )
    if len(specific_core) >= 2 and any(item[0][2] >= 2 for item in scored):
        scored = [item for item in scored if item[0][1] or item[0][2] >= 2]
    scored.sort(key=lambda item: item[0], reverse=True)
    first.sort(key=lambda c: priority.index(c.id))
    return (first + [c for _, c in scored[:3]])[:3]


def card_text(card: GoldenMinuteCard, *, markdown: bool = False) -> str:
    """Keep the same conditions, first action, warnings, and tables in text and tool answers."""

    def label(name: str) -> str:
        return f"**{name}:**" if markdown else f"{name}:"

    parts = []
    if card.use_when and card.use_when != card.summary:
        parts.append(f"{label('USE WHEN')} {card.use_when}")
    parts.append(card.summary if markdown else f"SUMMARY: {card.summary}")
    if card.first_action:
        parts.append(f"{label('FIRST' if markdown else 'FIRST ACTION')} {card.first_action}")
    if card.never_do:
        parts.append(label("NEVER DO") + "\n" + "\n".join(f"- {item}" for item in card.never_do))
    if card.steps:
        steps = "\n".join(f"{i}. {step}" for i, step in enumerate(card.steps, 1))
        parts.append(label("STEPS") + "\n" + steps)
    if card.table_headers and card.table_rows:
        rows = [card.table_headers, *card.table_rows]
        if markdown:
            rows.insert(1, ("---",) * len(card.table_headers))
            parts.append("\n".join("| " + " | ".join(row) + " |" for row in rows))
        else:
            parts.append("REFERENCE TABLE:\n" + "\n".join(" | ".join(row) for row in rows))
    return ("\n\n" if markdown else "\n").join(parts)


def render_card_article(c: GoldenMinuteCard) -> str:
    use_when = (
        f'<p class="card-summary"><strong>Use when:</strong> {html.escape(c.use_when)}</p>'
        if c.use_when and c.use_when != c.summary
        else ""
    )
    first_txt = html.escape(c.first_action.replace(" -> ", " → "))
    first_html = (
        f'<div class="first-act"><strong>First:</strong> {first_txt}</div>' if c.first_action else ""
    )
    diagram_html = render_card_diagram_html(c)
    raw_table = render_card_table_html(c, table_class="card-ref-table")
    table_html = f'<div class="card-table-wrap">{raw_table}</div>' if raw_table else ""
    step_items = render_card_steps_items_html(c)
    never_items = "".join(f"<li>{html.escape(n.replace(' -> ', ' → '))}</li>" for n in c.never_do)
    never_html = (
        f'  <div class="never"><strong>Do not:</strong><ul>{never_items}</ul></div>\n' if c.never_do else ""
    )
    steps_html = f'  <ol class="card-steps">{step_items}</ol>\n' if step_items else ""
    code_txt = html.escape(c.code or c.urgency.upper())
    return (
        f'<article class="emerg-card" id="{html.escape(c.id)}">\n'
        f'  <div class="card-head">\n'
        f'    <span class="code-pill">{code_txt}</span>\n'
        f"    <h3>{html.escape(c.title)}</h3>\n"
        f"  </div>\n"
        f"  {use_when}\n"
        f'  <p class="card-summary">{html.escape(c.summary)}</p>\n'
        f"  {first_html}\n"
        f"  {diagram_html}\n"
        f"{steps_html}"
        f"  {table_html}\n"
        f"{never_html}"
        f"</article>"
    )
