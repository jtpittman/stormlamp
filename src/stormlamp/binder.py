"""Zero-CDN, zero-LLM interactive printable emergency card builder & cognitive-load linter.

Synthesizes the 3-model blind design consensus:
1. Single TOML source of truth (`binder/cards.toml` + optional `$CORPUS_ROOT/binder/custom_cards.toml`)
   renders both `/emergency/binder` and the standalone `binder/golden-minute-binder.html` with zero drift.
2. High-stress typography & B&W / red-headlamp resilience: pure black text, heavy solid/dashed borders,
   a card code on every card, `FIRST:` action box ABOVE `DO NOT:`, read-aloud verb-first steps,
   and `>=8mm` fill-before-posting Sharpie boxes (also pre-fillable in browser before printing).
3. Zero-LLM customization: 1-click household presets, module toggles, per-card checkboxes, and
   Full-Page Wall/Binder vs. Compact Half-Sheet (2-up) print layout toggle.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from pathlib import Path

from stormlamp.manifest import BinderModule, GoldenMinuteCard, load_binder_modules_and_cards
from stormlamp.ui_theme import BASE_THEME_CSS, render_site_header

PRESET_MODULES: dict[str, tuple[str, tuple[str, ...]]] = {
    "starter": ("Default set (10 cards)", ("core", "home", "grid", "evac", "local")),
    "family": (
        "Family w/ Infant & Kids",
        ("core", "home", "grid", "evac", "infant", "children", "medical", "local"),
    ),
    "expecting": (
        "Expecting / Birth",
        ("core", "home", "grid", "evac", "infant", "children", "birth", "local"),
    ),
    "apartment": (
        "Apartment / High-Rise",
        ("core", "home", "grid", "evac", "housing", "climate", "local"),
    ),
    "offgrid": (
        "Rural / Off-Grid Power",
        ("core", "home", "grid", "evac", "power", "climate", "local"),
    ),
    "pets": (
        "Household w/ Pets",
        ("core", "home", "grid", "evac", "pets", "local"),
    ),
    "all": (
        "All Modules (25 cards)",
        (
            "core",
            "home",
            "grid",
            "infant",
            "children",
            "birth",
            "medical",
            "housing",
            "power",
            "climate",
            "pets",
            "evac",
            "local",
        ),
    ),
}

# The preset the "Reset to ..." button returns to: the cards a fresh page starts with.
RESET_PRESET = "starter"


@dataclass(frozen=True)
class PrefillField:
    """One builder pre-fill input and the exact card write-in labels it may fill."""

    key: str
    label: str
    placeholder: str
    card_labels: tuple[str, ...]


# Each card write-in label belongs to at most one pre-fill input, and an input only fills
# labels listed here. Matching is on the whole label, never a substring: `er` once matched
# "Emergency", "Allergies" and "Shelter" and printed the hospital on the wrong lines.
# Anything not listed stays blank for handwriting.
PREFILL_FIELDS: tuple[PrefillField, ...] = (
    PrefillField(
        key="address",
        label="Home Address & Cross-Street",
        placeholder="e.g. 742 Evergreen Ter (at Oak St)",
        card_labels=(
            "Home Address & Nearest Cross-Street",
            "Building Address, Floor & Unit #",
        ),
    ),
    PrefillField(
        key="emergency",
        label="Local Emergency & Poison #",
        placeholder="e.g. 911 / Poison: 1-800-222-1222",
        card_labels=(
            "Local Emergency # / Poison Control #",
            "Local Emergency #",
            "Poison Control # (US: 1-800-222-1222)",
        ),
    ),
    PrefillField(
        key="er",
        label="Nearest 24/7 Trauma / Burn / Peds ER",
        placeholder="e.g. County General ER — 2.4 mi N",
        card_labels=(
            "Nearest 24/7 Trauma ER & Route",
            "Nearest Burn / Trauma ER",
            "Nearest 24/7 ER",
            "Nearest Pediatric ER",
        ),
    ),
    PrefillField(
        key="shutoffs",
        label="Gas / Water / Breaker Shutoffs",
        placeholder="e.g. Gas: East alley; Breaker: Garage",
        card_labels=(
            "Gas / Water / Main Breaker Locations",
            "Gas Meter & Wrench Location",
            "Main Electrical Breaker Location",
        ),
    ),
    PrefillField(
        key="kit",
        label="First-Aid / Tourniquet / EpiPen Location",
        placeholder="e.g. Hall closet top red pouch",
        card_labels=(
            "First-Aid & Tourniquet Kit Location",
            "Trauma Kit & Backup Tourniquet Location",
            "EpiPen Location(s) & Dose (0.3 mg / 0.15 mg Jr)",
        ),
    ),
    # One box per kind of answer: a combined "vet & radio channel" box once put a vet's
    # phone number on the family meeting-spot line. Radio channels stay handwritten.
    PrefillField(
        key="meeting",
        label="Family Meeting Spot (Outside the Home)",
        placeholder="e.g. Mailbox across the street",
        card_labels=(
            "Family Meeting Spot & Radio Channel",
            "Outdoor Family Meeting Point",
        ),
    ),
    PrefillField(
        key="vet",
        label="24/7 Emergency Vet & Phone #",
        placeholder="e.g. Valley Vet 555-0199",
        card_labels=("24/7 Emergency Vet Hospital & Phone #",),
    ),
)


def _norm_fill_label(label: str) -> str:
    return " ".join(label.split()).casefold()


_PREFILL_KEY_BY_LABEL: dict[str, str] = {
    _norm_fill_label(card_label): field.key
    for field in PREFILL_FIELDS
    for card_label in field.card_labels
}


def prefill_key_for_label(label: str) -> str | None:
    """Return the pre-fill input key that fills this card write-in label, if any."""
    return _PREFILL_KEY_BY_LABEL.get(_norm_fill_label(label))


def _fill_item_html(label: str) -> str:
    key = prefill_key_for_label(label)
    key_attr = f' data-prefill-key="{html.escape(key)}"' if key else ""
    return (
        '<div class="fill-item">'
        f'<span class="fill-lbl">{html.escape(label)}:</span>'
        f'<span class="fill-val"{key_attr}></span>'
        "</div>"
    )


def _prefill_inputs_html() -> str:
    return "\n".join(
        f"          <label>{html.escape(field.label)}\n"
        f'            <input type="text" data-prefill-key="{html.escape(field.key)}" '
        f'placeholder="{html.escape(field.placeholder)}">\n'
        "          </label>"
        for field in PREFILL_FIELDS
    )


_LEAD_VERB_RE = re.compile(r"^([A-Z0-9][A-Z0-9 /()&'<>+.-]{1,42}:|[A-Z]{2,}(?:\s+[A-Z0-9/&+-]+){0,3})")


_SOURCE_LABELS: dict[str, str] = {
    "aap-fever-dose-charts": "AAP dose charts",
    "aap-who-hbb-2e": "AAP / WHO Helping Babies Breathe",
    "dhs-nifog": "DHS NIFOG Radio Guide",
    "cdc-make-water-safe": "CDC Safe Water",
    "red-cross-family-plan": "Red Cross Family Disaster Plan",
    "cdc-mold-cleanup": "CDC Mold Cleanup, p. 4",
    "cpsc-generator-hazards": "CPSC Portable Generator Hazards",
    "phmsa-gas-leaks": "PHMSA Pipeline Leaks",
    "esfi-downed-lines": "ESFI Downed Power Lines & Car Crashes",
    "cdc-chemical-shelter": "CDC Chemical Shelter Guidance",
    "fema-nuclear-detonation-3e": "FEMA Nuclear Detonation Guide",
    "avma-first-aid": "AVMA Pet First Aid",
    "vce-drinking-water-advisories": "Virginia Extension Water Advisories",
    "rdpo-emergency-toilets": "RDPO Emergency Toilet Guidebook",
    "epa-emergency-water": "EPA Emergency Water Disinfection",
    "fema-food-water-emergency": "FEMA Food & Water in an Emergency",
    "hesperian-midwives": "Hesperian A Book for Midwives",
    "hesperian-wtind": "Hesperian Where There Is No Doctor",
    "jts-crush-syndrome": "JTS Crush Syndrome CPG",
    "jts-pcc-cpg-91": "JTS Prolonged Casualty Care",
    "msf-clinical-guidelines": "MSF Clinical Guidelines",
    "fdny-apartment-guide": "FDNY Apartment Building Emergency Preparedness Guide, sections 5C and 6A",
    "msf-eonc": "MSF Essential Obstetric & Newborn Care",
    "msf-essential-drugs": "MSF Essential Drugs",
    "ready-gov-evacuation": "Ready.gov: Evacuation",
    "unicef-ukraine-safety-backpacks": "UNICEF Ukraine: safety backpacks",
    "who-impac-pregnancy": "WHO Managing Complications in Pregnancy",
    "who-pocket-pediatrics": "WHO Pocket Book of Hospital Care for Children",
}


_SOURCE_SLUG_RE = re.compile(r"\[([a-z0-9-]+)\]")


def _format_source_ref(raw: str) -> str:
    return _SOURCE_LABELS.get(raw, raw.replace("-", " ").title())


def _format_deeper_ref(raw: str) -> str:
    return _SOURCE_SLUG_RE.sub(lambda m: _format_source_ref(m.group(1)), raw)


def _bold_lead_phrase(step_text: str) -> str:
    normalized = step_text.replace(" -> ", " \u2192 ")
    escaped = html.escape(normalized)
    m = _LEAD_VERB_RE.match(normalized)
    if m is None:
        return escaped
    lead = html.escape(m.group(1))
    rest = html.escape(normalized[len(m.group(1)) :])
    return f"<strong>{lead}</strong>{rest}"


# A number range with an en dash (the kg column's 10.9 to 15.9) breaks after the dash in a
# narrow Compact column and reads as two numbers; each range is kept on one line.
_NUMBER_RANGE_RE = re.compile(r"\d[\d.,]*(?:%|°F|°C| ?lb| ?kg)?\u2013\d[\d.,]*")


def _table_cell_html(text: str) -> str:
    return _NUMBER_RANGE_RE.sub(
        lambda m: f'<span class="nowrap">{m.group(0)}</span>', html.escape(text)
    )


def render_card_table_html(card: GoldenMinuteCard, *, table_class: str = "ref-table") -> str:
    """Render a card's structured reference table (e.g. Card B1 bleach/boil/ORS doses)."""
    if not (card.table_headers and card.table_rows):
        return ""
    ncol = len(card.table_headers)
    ths = "".join(f"<th>{_table_cell_html(h)}</th>" for h in card.table_headers)
    tr_parts: list[str] = []
    for row in card.table_rows:
        span = ncol - len(row) + 1 if 1 < len(row) < ncol else 1
        tds = "".join(
            f'<td colspan="{span}">{_table_cell_html(cell)}</td>'
            if idx == 1 and span > 1
            else f"<td>{_table_cell_html(cell)}</td>"
            for idx, cell in enumerate(row)
        )
        tr_parts.append(f"<tr>{tds}</tr>")
    trs = "".join(tr_parts)
    cls = html.escape(table_class, quote=True)
    return f'<table class="{cls}"><thead><tr>{ths}</tr></thead><tbody>{trs}</tbody></table>'


def render_card_steps_items_html(card: GoldenMinuteCard) -> str:
    """Render `<li>` items for a card's steps with bolded lead verbs and clean arrows."""
    return "\n".join(f"<li>{_bold_lead_phrase(s)}</li>" for s in card.steps)


def render_card_diagram_html(card: GoldenMinuteCard) -> str:
    """Return the monochrome inline SVG diagram for a card (e.g. C2 choking, H1 gas valve)."""
    return _CARD_DIAGRAMS.get(card.id, "")


_CARD_DIAGRAMS: dict[str, str] = {
    "choking": (
        '<div class="card-diagram" role="img" aria-label="Choking body positions: '
        'bend forward for 5 back blows, fist above navel for 5 inward-up thrusts, '
        'and infant face-down along forearm for 5 back blows and heel-of-1-hand chest thrusts">'
        '<div class="diag-box">'
        '<svg width="96" height="44" viewBox="0 0 96 44" aria-hidden="true">'
        '<circle cx="32" cy="14" r="5" fill="none" stroke="#000" stroke-width="2.2"/>'
        '<path d="M32 19 L32 39 M24 26 L32 21" stroke="#000" stroke-width="2.2" fill="none"/>'
        '<circle cx="62" cy="18" r="5" fill="none" stroke="#000" stroke-width="2.2"/>'
        '<path d="M58 21 L44 28 L44 40" stroke="#000" stroke-width="2.2" fill="none"/>'
        '<path d="M37 14 L46 21 M46 16 L47 22 L41 22" stroke="#000" stroke-width="2" fill="none"/>'
        "</svg>"
        '<span class="diag-cap">1. BEND FORWARD:<br>5 FIRM BACK BLOWS</span></div>'
        '<div class="diag-box">'
        '<svg width="96" height="44" viewBox="0 0 96 44" aria-hidden="true">'
        '<circle cx="42" cy="11" r="4.8" fill="none" stroke="#000" stroke-width="2.2"/>'
        '<circle cx="53" cy="12" r="4.8" fill="none" stroke="#000" stroke-width="2.2"/>'
        '<rect x="40" y="18" width="16" height="21" rx="4" fill="none" stroke="#000" stroke-width="2.2"/>'
        '<circle cx="51" cy="29" r="3" fill="#000"/>'
        '<path d="M59 33 L52 26 M52 31 L52 26 L57 26" stroke="#000" stroke-width="2" fill="none"/>'
        "</svg>"
        '<span class="diag-cap">2. FIST ABOVE NAVEL:<br>5 INWARD-UP THRUSTS</span></div>'
        '<div class="diag-box">'
        '<svg width="96" height="44" viewBox="0 0 96 44" aria-hidden="true">'
        '<path d="M20 20 L74 33" stroke="#000" stroke-width="3" stroke-linecap="round"/>'
        '<ellipse cx="48" cy="23" rx="13" ry="5" transform="rotate(14 48 23)" '
        'fill="#fff" stroke="#000" stroke-width="2.2"/>'
        '<circle cx="65" cy="28" r="4.5" fill="#fff" stroke="#000" stroke-width="2.2"/>'
        '<path d="M47 7 L47 16 M43 13 L47 17 L51 13" stroke="#000" stroke-width="2.2" fill="none"/>'
        "</svg>"
        '<span class="diag-cap">INFANT &lt;1 YR: FACE-DOWN<br>5 BACK BLOWS + 1-HAND CHEST</span></div>'
        "</div>"
    ),
    "fire-gas-co": (
        '<div class="card-diagram" role="img" aria-label="Only at utility direction. '
        'Gas meter valve: parallel to pipe is ON, '
        'turn 1/4 turn with wrench until flat bar is crosswise (+) to pipe for OFF">'
        '<div class="diag-box">'
        '<svg width="110" height="42" viewBox="0 0 110 42" aria-hidden="true">'
        '<rect x="48" y="3" width="14" height="36" fill="#fff" stroke="#000" stroke-width="2.2"/>'
        '<rect x="41" y="12" width="28" height="18" rx="2" fill="#fff" stroke="#000" stroke-width="2.2"/>'
        '<rect x="52" y="7" width="6" height="28" fill="#000"/>'
        "</svg>"
        '<span class="diag-cap">GAS ON: Bar in line with pipe</span></div>'
        '<div class="diag-mid">ONLY IF THE GAS<br>COMPANY TELLS YOU<br>1/4 TURN &#8594;</div>'
        '<div class="diag-box">'
        '<svg width="110" height="42" viewBox="0 0 110 42" aria-hidden="true">'
        '<rect x="48" y="3" width="14" height="36" fill="#fff" stroke="#000" stroke-width="2.2"/>'
        '<rect x="41" y="12" width="28" height="18" rx="2" fill="#fff" stroke="#000" stroke-width="2.2"/>'
        '<rect x="35" y="18" width="40" height="6" fill="#000"/>'
        "</svg>"
        '<span class="diag-cap">GAS OFF: Bar CROSSWISE (+) to pipe</span></div>'
        "</div>"
    ),
}


def lint_binder_cards(cards: list[GoldenMinuteCard]) -> list[str]:
    """Validate cognitive-load limits on built-in printable emergency cards."""
    issues: list[str] = []
    for card in cards:
        if card.origin != "builtin":
            continue
        if len(card.title.split()) > 12:
            issues.append(f"{card.id}: title exceeds 12 words ({len(card.title.split())})")
        if len(card.first_action.split()) > 22:
            issues.append(
                f"{card.id}: first_action exceeds 22 words ({len(card.first_action.split())})"
            )
        if len(card.steps) > 7:
            issues.append(f"{card.id}: has {len(card.steps)} steps (max 7)")
        if len(card.never_do) > 4:
            issues.append(f"{card.id}: has {len(card.never_do)} DO NOT bullets (max 4)")
    return issues


def render_interactive_binder_html(
    modules: list[BinderModule],
    cards: list[GoldenMinuteCard],
    *,
    preset: str = "",
    selected_modules: set[str] | None = None,
    layout: str = "full",
    standalone: bool = True,
    show_ai_chat: bool = True,
) -> str:
    """Render self-contained zero-CDN printable HTML binder with interactive zero-LLM selector."""
    clean_preset = preset.strip().lower()
    if selected_modules is not None:
        active_mods = set(selected_modules)
    elif clean_preset in PRESET_MODULES:
        active_mods = set(PRESET_MODULES[clean_preset][1])
    else:
        active_mods = {m.id for m in modules if m.default_on}

    clean_layout = "half" if layout.strip().lower() == "half" else "full"

    # Preset buttons add their modules to whatever is already ticked, so a household with a
    # baby and a dog clicks both. The starter preset is the one way back, shown as a reset.
    preset_buttons_html = "\n".join(
        f'<button type="button" class="preset-btn" data-preset="{html.escape(pid)}" '
        f'data-mods="{html.escape(",".join(mids))}" aria-pressed="false">'
        f"{html.escape(plabel)}</button>"
        for pid, (plabel, mids) in PRESET_MODULES.items()
        if pid != RESET_PRESET
    )
    preset_reset_html = (
        f'<button type="button" class="preset-reset" data-preset="{RESET_PRESET}">'
        f"Reset to {html.escape(PRESET_MODULES[RESET_PRESET][0])}</button>"
    )

    module_checks_html: list[str] = []
    for mod in modules:
        mod_count = sum(1 for c in cards if c.module == mod.id)
        if mod_count == 0:
            continue
        checked_attr = " checked" if mod.id in active_mods else ""
        module_checks_html.append(
            f'<label class="mod-chip">'
            f'<input type="checkbox" class="mod-toggle" value="{html.escape(mod.id)}"{checked_attr}> '
            f'{html.escape(mod.label)} <span class="mod-cnt">({mod_count})</span>'
            f"</label>"
        )

    card_toggles_html: list[str] = []
    cards_html: list[str] = []

    selected_ids = {
        card.id for card in cards
        if card.module in active_mods
        or (selected_modules is None and clean_preset not in PRESET_MODULES and card.default_selected)
    }
    for card in cards:
        is_on = card.id in selected_ids
        chk = " checked" if is_on else ""
        hidden_cls = "" if is_on else " card-hidden"
        origin_badge = (
            '<span class="origin-badge">HOUSEHOLD PLAN</span>'
            if card.origin == "household"
            else ""
        )

        card_toggles_html.append(
            f'<label class="card-pick" data-mod="{html.escape(card.module)}">'
            f'<input type="checkbox" class="card-toggle" value="{html.escape(card.id)}" '
            f'data-mod="{html.escape(card.module)}"{chk}> '
            f"<strong>{html.escape(card.code)}</strong> {html.escape(card.title)} "
            f'<span class="pick-place">[{html.escape(card.placement)}]</span>'
            f"</label>"
        )

        table_block = render_card_table_html(card, table_class="ref-table")

        steps_li = render_card_steps_items_html(card)
        steps_block = f'<ol class="step-list">{steps_li}</ol>'
        if card.id == "household-emergency-sheet":
            entries = []
            for other in cards:
                if other.id == card.id:
                    continue
                hidden = "" if other.id in selected_ids else " hidden"
                entries.append(
                    f'<li data-index-card="{html.escape(other.id)}"{hidden}>'
                    f'<b>{html.escape(other.code)}</b> {html.escape(other.title)}</li>'
                )
            steps_block = '<ul class="packet-index">' + "".join(entries) + '</ul>'
        dont_block = ""
        if card.never_do:
            dont_li = "\n".join(f"<li>{html.escape(n)}</li>" for n in card.never_do)
            dont_block = (
                '<div class="dont-box">'
                '<div class="dont-hdr">&#10005; DO NOT:</div>'
                f"<ul>{dont_li}</ul>"
                "</div>"
            )

        diagram_block = render_card_diagram_html(card)

        fill_block = ""
        if card.fill_in_fields:
            boxes = "".join(_fill_item_html(flbl) for flbl in card.fill_in_fields)
            fill_block = (
                '<div class="fill-grid">'
                '<div class="fill-hdr">WRITE IN BEFORE POSTING'
                '<span class="screen-only"> (OR PRE-FILL ABOVE)</span>:</div>'
                f"{boxes}</div>"
            )

        ref_parts = [_format_source_ref(s) for s in card.sources]
        for ref in card.deeper_refs:
            if standalone and "stormlamp.local" in ref:
                continue
            ref_parts.append(_format_deeper_ref(ref))
        footer_txt = " · ".join(ref_parts) if ref_parts else "Household Reference"

        cards_html.append(
            f'<section class="prep-card{hidden_cls}" id="card-{html.escape(card.id)}" '
            f'data-card-id="{html.escape(card.id)}" data-mod="{html.escape(card.module)}">'
            f'<header class="card-hdr">'
            f'<div class="hdr-left">'
            f'<span class="code-badge">{html.escape(card.code)}</span>'
            f"<h2>{html.escape(card.title)}</h2>"
            f"</div>"
            f'<div class="hdr-right">{origin_badge}'
            f'<span class="place-badge">POST AT: {html.escape(card.placement)}</span>'
            f"</div>"
            f"</header>"
            f'<p class="use-when"><strong>USE WHEN:</strong> {html.escape(card.use_when)}</p>'
            f'<div class="first-box"><span class="first-tag">FIRST:</span> '
            f"{html.escape(card.first_action)}</div>"
            f"{table_block}"
            f"{steps_block}"
            f"{diagram_block}"
            f"{dont_block}"
            f"{fill_block}"
            f'<footer class="card-ftr">'
            f"<span>Sources &amp; deeper manuals: {html.escape(footer_txt)}</span>"
            f"<span>Emergency Reference Card · Verify local numbers yearly</span>"
            f"</footer>"
            f"</section>"
        )

    full_chk = " checked" if clean_layout == "full" else ""
    half_chk = " checked" if clean_layout == "half" else ""
    compact_media = "print" if clean_layout == "half" else "not all"
    presets_json = json.dumps({k: list(v[1]) for k, v in PRESET_MODULES.items()})
    site_hdr = render_site_header(
        title="Printable Emergency Cards",
        subtitle=(
            "Pick the modules that fit your household, pre-fill local numbers "
            "and shutoffs, and print on any black-and-white printer."
        ),
        active="binder",
        right_html='<button type="button" id="btn-print-binder" class="btn primary print-btn">'
        "Print / Save PDF</button>",
        show_ai_chat=show_ai_chat,
        extra_class="screen-only",
        static_site=standalone,
        static_prefix="./",
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Printable Emergency Cards</title>
<style>
{BASE_THEME_CSS}
  :root {{
    --fg: #000000;
    --ui-border: var(--line);
  }}
  /* Screen-only builder toolbar (never printed) */
  .binder-shell {{
    max-width: 1040px;
    margin: 0 auto;
    padding: 1rem 1rem 0 1rem;
  }}
  .builder-bar {{
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.95rem 1.1rem;
    margin-bottom: 1rem;
  }}
  .builder-meta {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 0.5rem;
    padding-bottom: 0.65rem;
    margin-bottom: 0.7rem;
    border-bottom: 1px solid var(--line);
    font-size: 0.86rem;
    color: var(--muted);
  }}
  .builder-meta strong {{ color: var(--ink); }}
  .print-btn {{
    padding: 0.45rem 0.95rem;
    font-size: 0.88rem;
  }}
  /* The print button is repeated where the choices end. The one in the header is about
     1,400px above the first card on a phone. */
  .print-row {{ margin-top: 0.8rem; }}
  .print-row .print-btn {{ min-height: 44px; padding: 0.55rem 1.2rem; font-size: 0.95rem; }}
  #infant-reminder {{
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 0.45rem;
    margin: 0.65rem 0 0;
    padding: 0.5rem 0.7rem;
    border-radius: 7px;
    background: var(--warn-bg);
    border: 1px solid var(--warn-line);
    color: var(--warn-ink);
    font-size: 0.85rem;
  }}
  #infant-reminder[hidden] {{ display: none; }}
  #include-infant {{
    min-height: 36px;
    padding: 0.3rem 0.7rem;
    border-radius: 6px;
    border: 1px solid var(--accent);
    background: var(--card);
    color: var(--accent);
    font-size: 0.83rem;
    font-weight: 600;
    cursor: pointer;
  }}
  #include-infant:hover {{ background: var(--accent-soft); }}
  @media (max-width: 640px) {{
    .print-row .print-btn {{ width: 100%; }}
  }}
  .preset-row {{ display: flex; flex-wrap: wrap; gap: 0.4rem; margin-bottom: 0.75rem; }}
  .preset-btn {{
    background: var(--card);
    color: var(--ink);
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    padding: 0.32rem 0.7rem;
    font-size: 0.83rem;
    font-weight: 600;
    cursor: pointer;
    min-height: 34px;
  }}
  .preset-btn:hover {{
    border-color: var(--accent);
    color: var(--accent);
    background: var(--accent-soft);
  }}
  .preset-lbl {{
    align-self: center;
    font-size: 0.85rem;
    font-weight: 700;
    color: var(--ink);
  }}
  .preset-btn[aria-pressed="true"] {{
    border-color: var(--accent);
    color: var(--accent);
    background: var(--accent-soft);
  }}
  .preset-btn[aria-pressed="true"]::before {{ content: "\\2713\\00a0"; }}
  .preset-reset {{
    background: none;
    border: none;
    color: var(--accent);
    font-size: 0.83rem;
    font-weight: 600;
    text-decoration: underline;
    cursor: pointer;
    min-height: 34px;
    padding: 0.32rem 0.4rem;
  }}
  .mod-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(255px, 1fr));
    gap: 0.45rem;
    margin-bottom: 0.75rem;
  }}
  .mod-chip {{
    display: flex;
    align-items: center;
    gap: 0.45rem;
    font-size: 0.84rem;
    padding: 0.38rem 0.55rem;
    border: 1px solid var(--line);
    border-radius: 7px;
    background: var(--subtle);
    cursor: pointer;
    color: var(--ink);
  }}
  .mod-chip:hover {{ border-color: var(--accent); background: var(--accent-soft); }}
  .mod-chip input {{ accent-color: var(--accent); }}
  .mod-cnt {{ color: var(--muted); font-size: 0.78rem; margin-left: auto; }}
  .layout-row {{
    display: flex;
    flex-wrap: wrap;
    gap: 0.65rem 1.1rem;
    align-items: center;
    font-size: 0.85rem;
    padding: 0.6rem 0;
    border-top: 1px solid var(--line);
    color: var(--ink);
  }}
  .layout-row input {{ accent-color: var(--accent); }}
  details.adv-panel {{
    margin-top: 0.45rem;
    border-top: 1px solid var(--line);
    padding-top: 0.55rem;
    font-size: 0.85rem;
  }}
  details.adv-panel summary {{
    cursor: pointer;
    font-weight: 600;
    color: var(--accent);
  }}
  .card-pick-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(270px, 1fr));
    gap: 0.35rem;
    margin-top: 0.5rem;
  }}
  .card-pick {{ font-size: 0.82rem; display: block; color: var(--ink); }}
  .pick-place {{ color: var(--muted); font-size: 0.76rem; }}
  .prefill-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(245px, 1fr));
    gap: 0.55rem;
    margin-top: 0.55rem;
  }}
  .prefill-grid label {{
    display: flex;
    flex-direction: column;
    font-size: 0.78rem;
    font-weight: 600;
    color: var(--muted);
  }}
  .prefill-grid input {{
    margin-top: 0.22rem;
    padding: 0.4rem 0.55rem;
    border: 1px solid var(--line-strong);
    border-radius: 6px;
    font-size: 0.86rem;
    color: var(--ink);
    background: var(--card);
  }}
  .prefill-grid input:focus {{
    outline: none;
    border-color: var(--accent);
    box-shadow: 0 0 0 2px rgba(29, 53, 87, 0.14);
  }}

  /* Printable Card Container — Pure Black & White / Red-Headlamp Safe */
  .binder-sheet-wrap {{
    max-width: 880px;
    margin: 0 auto 2.5rem;
    padding: 0 1rem;
  }}
  .prep-card {{
    background: #ffffff;
    color: #000000;
    border: 3px solid #000000;
    padding: 0.9rem 1.05rem;
    margin-bottom: 1.1rem;
    page-break-inside: avoid;
    break-inside: avoid;
  }}
  .card-hidden {{ display: none !important; }}
  .card-hdr {{
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 0.6rem;
    border-bottom: 3px solid #000000;
    padding-bottom: 0.4rem;
    margin-bottom: 0.45rem;
  }}
  /* The title sits beside the card code and wraps in its own column. It used to drop to a
     line of its own under the code on most cards, which cost a line of height on paper. */
  .hdr-left {{ display: flex; align-items: flex-start; gap: 0.5rem; min-width: 0; }}
  .code-badge {{ flex-shrink: 0; }}
  .code-badge {{
    background: #000000;
    color: #ffffff;
    font-weight: 900;
    font-size: 1.2rem;
    padding: 0.12rem 0.5rem;
    letter-spacing: 0.03em;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }}
  .card-hdr h2 {{
    min-width: 0;
    margin: 0;
    font-size: 1.35rem;
    line-height: 1.15;
    font-weight: 900;
  }}
  .hdr-right {{ display: flex; gap: 0.35rem; align-items: center; flex-shrink: 0; }}
  .place-badge, .origin-badge {{
    border: 1.5px solid #000000;
    font-size: 0.76rem;
    font-weight: 800;
    padding: 0.12rem 0.4rem;
    text-transform: uppercase;
  }}
  .use-when {{
    margin: 0.35rem 0 0.45rem;
    font-size: 0.95rem;
  }}
  .first-box {{
    border: 3px solid #000000;
    padding: 0.48rem 0.65rem;
    font-size: 1.12rem;
    font-weight: 800;
    margin-bottom: 0.55rem;
  }}
  .first-tag {{
    background: #000000;
    color: #ffffff;
    padding: 0.08rem 0.38rem;
    margin-right: 0.35rem;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }}
  .ref-table {{
    width: 100%;
    border-collapse: collapse;
    margin: 0.45rem 0 0.55rem;
    font-size: 0.92rem;
  }}
  .ref-table th, .ref-table td {{
    border: 1.5px solid #000000;
    padding: 0.28rem 0.45rem;
    text-align: left;
  }}
  .ref-table th {{ font-weight: 800; }}
  .ref-table .nowrap {{ white-space: nowrap; }}
  .step-list {{
    margin: 0.4rem 0 0.55rem;
    padding-left: 1.45rem;
    font-size: 0.98rem;
  }}
  .packet-index {{ columns: 2; column-gap: 1rem; list-style: none; padding: 0; font-size: .83em; }}
  .packet-index li {{ break-inside: avoid; margin-bottom: .2em; }}
  .step-list li {{ margin-bottom: 0.34rem; }}
  .card-diagram {{
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 0.45rem;
    margin: 0.35rem 0 0.45rem;
    text-align: center;
  }}
  .card-diagram .diag-box {{
    border: 1.5px solid #000000;
    padding: 0.25rem 0.3rem;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
  }}
  .card-diagram .diag-mid {{
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    font-weight: 900;
    font-size: 0.76rem;
    line-height: 1.2;
  }}
  .card-diagram svg {{ display: block; margin: 0 auto 0.14rem; }}
  .card-diagram .diag-cap {{ font-size: 0.71rem; font-weight: 800; line-height: 1.18; }}
  .dont-box {{
    border: 2.5px dashed #000000;
    padding: 0.4rem 0.65rem;
    margin-top: 0.45rem;
    font-size: 0.92rem;
  }}
  .dont-hdr {{ font-weight: 900; margin-bottom: 0.18rem; letter-spacing: 0.02em; }}
  .dont-box ul {{ margin: 0; padding-left: 1.2rem; }}
  .dont-box li {{ margin-bottom: 0.16rem; font-weight: 600; }}
  .fill-grid {{
    margin-top: 0.5rem;
    border-top: 1.5px solid #000000;
    padding-top: 0.35rem;
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 0.35rem 0.7rem;
  }}
  .fill-hdr {{
    grid-column: 1 / -1;
    font-size: 0.74rem;
    font-weight: 800;
    letter-spacing: 0.03em;
  }}
  .fill-item {{
    display: flex;
    flex-direction: column;
    font-size: 0.78rem;
  }}
  .fill-lbl {{ font-weight: 700; margin-bottom: 0.1rem; }}
  .fill-val {{
    /* Sit at the bottom of the row, so side-by-side write-in lines stay level when one
       label wraps onto a second line. */
    margin-top: auto;
    min-height: 8.5mm;
    border-bottom: 1.5px solid #000000;
    background: #fafafa;
    padding: 0.15rem 0.3rem;
    font-weight: 700;
    font-size: 0.88rem;
  }}
  .card-ftr {{
    margin-top: 0.45rem;
    padding-top: 0.25rem;
    border-top: 1px solid #000000;
    display: flex;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 0.4rem;
    font-size: 0.73rem;
    color: #222222;
  }}

  /* Compact kit mode (on-screen preview; the printed sheet is #compact-print below) */
  body.layout-half .prep-card {{
    padding: 0.58rem 0.72rem;
    margin-bottom: 0.55rem;
  }}
  body.layout-half .card-hdr h2 {{ font-size: 1.05rem; }}
  body.layout-half .first-box {{ font-size: 0.94rem; padding: 0.32rem 0.48rem; }}
  body.layout-half .step-list {{ font-size: 0.84rem; }}
  body.layout-half .dont-box {{ font-size: 0.8rem; }}
  body.layout-half .fill-val {{ min-height: 6mm; }}
  body.layout-half .card-diagram {{ display: none; }}

  @media (max-width: 640px) {{
    .binder-shell {{ padding: 0.6rem 0.6rem 0 0.6rem; }}
    .binder-sheet-wrap {{ padding: 0 0.6rem; }}
  }}
  /* Phone preview only: a long "POST AT" badge drops under the title and may wrap, so the
     card never pushes the page sideways. Print is untouched. */
  @media screen and (max-width: 640px) {{
    .card-hdr {{ flex-wrap: wrap; }}
    .hdr-right {{ flex-shrink: 1; min-width: 0; }}
    .ref-table {{ font-size: 0.78rem; }}
    .ref-table th, .ref-table td {{ padding: 0.22rem 0.28rem; }}
    .card-diagram {{ gap: 0.25rem; }}
    .card-diagram svg {{ max-width: 100%; height: auto; }}
  }}

  @media print {{
    body {{ background: #ffffff; padding: 0; }}
    .screen-only, .builder-bar, .binder-shell {{ display: none !important; }}
    .binder-sheet-wrap {{ max-width: none; margin: 0; padding: 0; }}
    body.layout-full .prep-card {{
      page-break-after: always;
      break-after: page;
      margin-bottom: 0;
    }}
    body.layout-full .prep-card:last-of-type {{
      page-break-after: auto;
      break-after: auto;
    }}
    .fill-val {{ background: transparent; }}
  }}
</style>
<style id="compact-print" media="{compact_media}">
  /* Compact mode on paper: two cards side by side on a landscape sheet, cut down the
     middle. This sheet is switched on only while Compact is selected (its media attribute
     is "print" or "not all"), because @page cannot be scoped to a body class.
     The text scale is set by the longest built-in cards: at 80% with 1.3 line spacing,
     Card B1 and Card C0 with every card in its index fill about 97% of a Letter or A4
     column. Stacking two cards on a portrait sheet instead would need about 65%.
     Re-measure before raising the scale or adding a card. */
  @page {{ size: landscape; margin: 0.4in; }}
  html {{ font-size: 80%; }}
  body {{ line-height: 1.3; }}
  .binder-sheet-wrap {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    column-gap: 0.3in;
    row-gap: 0;
  }}
  /* Taller than half a landscape sheet, so a page never takes a second row of cards. */
  body.layout-half .prep-card {{ margin: 0; min-height: 4in; }}
  /* Card C0's index grows with each card; without the gaps it still fits its half sheet. */
  .packet-index li {{ margin-bottom: 0; }}
</style>
</head>
<body class="layout-{clean_layout}">
  <div class="binder-shell screen-only">
    {site_hdr}
    <div class="builder-bar">
      <div class="builder-meta">
        <span>
          <strong id="sel-count">0</strong> cards selected &middot; Pure black &amp; white print
          layout for laser printers and red headlamps
        </span>
      </div>

      <div class="preset-row">
        <span class="preset-lbl">Add cards for:</span>
        {preset_buttons_html}
        {preset_reset_html}
      </div>

      <div class="mod-grid">
        {"".join(module_checks_html)}
      </div>

      <div class="layout-row">
        <strong>Print Size:</strong>
        <label><input type="radio" name="layout_mode" value="full"{full_chk}>
          Full-Page Wall / Fridge / Binder (1 card per sheet, largest text)</label>
        <label><input type="radio" name="layout_mode" value="half"{half_chk}>
          Compact Kit / Go-Bag Mode (2 cards per sheet, sideways, smaller text)</label>
      </div>

      <details class="adv-panel">
        <summary>Pre-fill household numbers &amp; shutoffs before printing
          (saved on this device only)</summary>
        <div class="prefill-grid">
{_prefill_inputs_html()}
        </div>
      </details>

      <details class="adv-panel">
        <summary>Pick or exclude individual cards</summary>
        <div class="card-pick-grid">
          {"".join(card_toggles_html)}
        </div>
      </details>

      <p id="infant-reminder" hidden>Some infant emergency cards are missing from this packet.
        <button type="button" id="include-infant">Add missing infant cards</button>
      </p>
      <div class="print-row">
        <button type="button" class="btn primary print-btn" id="print-selected">
          Print / Save PDF</button>
      </div>
    </div>
  </div>

  <main class="binder-sheet-wrap">
    {"".join(cards_html)}
  </main>

<script>
(function() {{
  const PRESETS = {presets_json};
  const modBoxes = Array.from(document.querySelectorAll('.mod-toggle'));
  const cardBoxes = Array.from(document.querySelectorAll('.card-toggle'));
  const countEl = document.getElementById('sel-count');
  const headerPrintBtn = document.getElementById('btn-print-binder');
  if (headerPrintBtn) headerPrintBtn.addEventListener('click', () => window.print());
  const printSelectedBtn = document.getElementById('print-selected');
  if (printSelectedBtn) printSelectedBtn.addEventListener('click', () => window.print());

  const infantModule = modBoxes.find(box => box.value === 'infant');
  const infantCards = cardBoxes.filter(box => box.dataset.mod === 'infant');
  let infantHousehold = {json.dumps(clean_preset in ("family", "expecting"))};
  function plansIncludeInfant() {{
    try {{
      const supplies = JSON.parse(localStorage.getItem('stormlamp_prep_v2'));
      const situation = JSON.parse(localStorage.getItem('stormlamp-situation'));
      return supplies?.infants > 0 || situation?.household?.includes('baby');
    }} catch (_) {{ return false; }}
  }}
  document.getElementById('include-infant').addEventListener('click', () => {{
    infantCards.forEach(box => box.checked = true);
    if (infantModule) infantModule.checked = true;
    syncCardsFromUI();
    saveState();
  }});

  function syncCardsFromUI() {{
    let visible = 0;
    for (const cb of cardBoxes) {{
      const el = document.getElementById('card-' + cb.value);
      if (!el) continue;
      if (cb.checked) {{
        el.classList.remove('card-hidden');
        visible += 1;
      }} else {{
        el.classList.add('card-hidden');
      }}
    }}
    const selected = new Set(cardBoxes.filter(cb => cb.checked).map(cb => cb.value));
    for (const entry of document.querySelectorAll('[data-index-card]')) {{
      entry.hidden = !selected.has(entry.dataset.indexCard);
    }}
    document.getElementById('infant-reminder').hidden =
      !(infantHousehold || plansIncludeInfant()) || infantCards.every(cb => cb.checked);
    if (countEl) countEl.textContent = String(visible);
    if (printSelectedBtn) {{
      printSelectedBtn.textContent = visible === 1
        ? 'Print 1 card / Save PDF'
        : 'Print ' + visible + ' cards / Save PDF';
      printSelectedBtn.disabled = visible === 0;
    }}
    syncPresetButtons();
  }}

  // A preset button shows a tick while every module it adds is switched on.
  function syncPresetButtons() {{
    const have = new Set(modBoxes.map(mb => mb.value));
    const on = new Set(modBoxes.filter(mb => mb.checked).map(mb => mb.value));
    for (const btn of document.querySelectorAll('.preset-btn')) {{
      const mods = (PRESETS[btn.dataset.preset] || []).filter(m => have.has(m));
      const all = mods.length > 0 && mods.every(m => on.has(m));
      btn.setAttribute('aria-pressed', all ? 'true' : 'false');
    }}
  }}

  // Remember the builder on this device so a reload or a return visit keeps the household's
  // card selection, print size and pre-filled lines. Nothing is sent anywhere.
  const STORAGE_KEY = 'stormlamp_binder_v1';
  const layoutRadios = Array.from(document.querySelectorAll('input[name="layout_mode"]'));
  const prefillInputs = Array.from(document.querySelectorAll('input[data-prefill-key]'));
  const urlParams = new URLSearchParams(window.location.search);

  const compactPrint = document.getElementById('compact-print');

  function applyLayout(mode) {{
    document.body.classList.toggle('layout-half', mode === 'half');
    document.body.classList.toggle('layout-full', mode !== 'half');
    if (compactPrint) compactPrint.media = mode === 'half' ? 'print' : 'not all';
  }}

  function applyPrefill(inp) {{
    const key = inp.dataset.prefillKey;
    for (const span of document.querySelectorAll('.fill-val[data-prefill-key]')) {{
      if (span.dataset.prefillKey === key) span.textContent = inp.value;
    }}
  }}

  function saveState() {{
    const saved = {{ infantHousehold, mods: {{}}, cards: {{}}, layout: 'full', prefill: {{}} }};
    for (const mb of modBoxes) saved.mods[mb.value] = mb.checked;
    for (const cb of cardBoxes) saved.cards[cb.value] = cb.checked;
    for (const rb of layoutRadios) if (rb.checked) saved.layout = rb.value;
    for (const inp of prefillInputs) saved.prefill[inp.dataset.prefillKey] = inp.value;
    try {{
      localStorage.setItem(STORAGE_KEY, JSON.stringify(saved));
    }} catch (_) {{}}
  }}

  function applySituationDefaults() {{
    try {{
      const sit = JSON.parse(localStorage.getItem('stormlamp-situation') || 'null');
      const supplies = JSON.parse(localStorage.getItem('stormlamp_prep_v2') || 'null');
      const addMods = new Set();
      if (sit && typeof sit === 'object') {{
        if (sit.home === 'highrise') addMods.add('housing');
        const wx = Array.isArray(sit.weather) ? sit.weather : [];
        if (wx.includes('cold') || wx.includes('hot')) addMods.add('climate');
        const hh = Array.isArray(sit.household) ? sit.household : [];
        if (hh.includes('baby') || hh.includes('infant')) {{
          addMods.add('birth');
          addMods.add('infant');
          addMods.add('children');
          infantHousehold = true;
        }}
        if (hh.includes('children')) addMods.add('children');
        if (hh.includes('pets') || hh.includes('pet')) addMods.add('pets');
        if (hh.includes('medical') || hh.includes('frail')) addMods.add('medical');
      }}
      if (supplies && typeof supplies === 'object') {{
        if (supplies.pregnantOrNursing) addMods.add('birth');
        if (Number(supplies.infants) > 0) {{
          addMods.add('infant');
          addMods.add('children');
          infantHousehold = true;
        }}
        if (Number(supplies.children) > 0) addMods.add('children');
        if (Number(supplies.dogs) > 0 || Number(supplies.cats) > 0) addMods.add('pets');
        if (Array.isArray(supplies.meds) && supplies.meds.length > 0) addMods.add('medical');
        if (
          Array.isArray(supplies.conds) &&
          (supplies.conds.includes('extreme_cold') || supplies.conds.includes('extreme_heat'))
        ) {{
          addMods.add('climate');
        }}
        if (
          Array.isArray(supplies.gear) &&
          (supplies.gear.includes('generator') || supplies.gear.includes('power_station'))
        ) {{
          addMods.add('power');
        }}
      }}
      if (addMods.size === 0) return;
      for (const mb of modBoxes) {{
        if (!addMods.has(mb.value)) continue;
        mb.checked = true;
        for (const cb of cardBoxes) {{
          if (cb.dataset.mod === mb.value) cb.checked = true;
        }}
      }}
    }} catch (_) {{}}
  }}

  function restoreState() {{
    let saved = null;
    try {{
      saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null');
    }} catch (_) {{}}
    if (!saved || typeof saved !== 'object') {{
      if (!urlParams.has('preset')) applySituationDefaults();
      return;
    }}
    // A link that names a preset or print size wins over what was saved.
    if (!urlParams.has('preset')) {{
      infantHousehold = saved.infantHousehold === true;
      const mods = saved.mods && typeof saved.mods === 'object' ? saved.mods : {{}};
      const cards = saved.cards && typeof saved.cards === 'object' ? saved.cards : {{}};
      for (const mb of modBoxes) {{
        if (typeof mods[mb.value] === 'boolean') mb.checked = mods[mb.value];
      }}
      for (const cb of cardBoxes) {{
        if (typeof cards[cb.value] === 'boolean') cb.checked = cards[cb.value];
      }}
    }}
    if (!urlParams.has('layout') && (saved.layout === 'half' || saved.layout === 'full')) {{
      for (const rb of layoutRadios) rb.checked = rb.value === saved.layout;
      applyLayout(saved.layout);
    }}
    const prefill = saved.prefill && typeof saved.prefill === 'object' ? saved.prefill : {{}};
    for (const inp of prefillInputs) {{
      const val = prefill[inp.dataset.prefillKey];
      if (typeof val === 'string') {{
        inp.value = val;
        applyPrefill(inp);
      }}
    }}
  }}

  // A link to one card (#card-...) must show that card even if it was unticked earlier.
  function showLinkedCard() {{
    const hash = window.location.hash || '';
    if (!hash.startsWith('#card-')) return;
    const cardId = decodeURIComponent(hash.slice('#card-'.length));
    for (const cb of cardBoxes) {{
      if (cb.value === cardId) cb.checked = true;
    }}
    syncCardsFromUI();
    const el = document.getElementById('card-' + cardId);
    if (el) el.scrollIntoView();
  }}

  for (const mb of modBoxes) {{
    mb.addEventListener('change', function() {{
      if (mb === infantModule && mb.checked) infantHousehold = true;
      for (const cb of cardBoxes) {{
        if (cb.dataset.mod === mb.value) cb.checked = mb.checked;
      }}
      syncCardsFromUI();
      saveState();
    }});
  }}

  for (const cb of cardBoxes) {{
    cb.addEventListener('change', function() {{
      if (cb.dataset.mod === 'infant' && cb.checked) infantHousehold = true;
      syncCardsFromUI();
      saveState();
    }});
  }}

  // Presets add. A module that is already on keeps any cards unticked one by one, except
  // under the preset that names every module: "All Modules" must mean every card.
  for (const btn of document.querySelectorAll('.preset-btn')) {{
    btn.addEventListener('click', function() {{
      const mods = new Set(PRESETS[btn.dataset.preset] || []);
      if (['family', 'expecting'].includes(btn.dataset.preset)) infantHousehold = true;
      const everything = modBoxes.every(mb => mods.has(mb.value));
      for (const mb of modBoxes) {{
        if (!mods.has(mb.value) || (mb.checked && !everything)) continue;
        mb.checked = true;
        for (const cb of cardBoxes) {{
          if (cb.dataset.mod === mb.value) cb.checked = true;
        }}
      }}
      syncCardsFromUI();
      saveState();
    }});
  }}

  // The reset is the only control that switches modules off in bulk.
  for (const btn of document.querySelectorAll('.preset-reset')) {{
    btn.addEventListener('click', function() {{
      const mods = new Set(PRESETS[btn.dataset.preset] || []);
      infantHousehold = false;
      for (const mb of modBoxes) mb.checked = mods.has(mb.value);
      for (const cb of cardBoxes) cb.checked = mods.has(cb.dataset.mod);
      syncCardsFromUI();
      saveState();
    }});
  }}

  for (const rb of layoutRadios) {{
    rb.addEventListener('change', function() {{
      applyLayout(rb.value);
      saveState();
    }});
  }}

  for (const inp of prefillInputs) {{
    inp.addEventListener('input', function() {{
      applyPrefill(inp);
      saveState();
    }});
  }}

  restoreState();
  showLinkedCard();
  syncCardsFromUI();
}})();
</script>
</body>
</html>
"""


def write_static_binder_html(
    binder_dir: Path,
    *,
    output_path: Path | None = None,
    custom_binder_dir: Path | None = None,
) -> Path:
    """Regenerate `binder/golden-minute-binder.html` (or `output_path`) from `cards.toml`."""
    modules, cards = load_binder_modules_and_cards(
        binder_dir, custom_binder_dir=custom_binder_dir
    )
    issues = lint_binder_cards(cards)
    if issues:
        raise ValueError("Binder lint failed:\n" + "\n".join(issues))
    out_path = output_path if output_path is not None else (binder_dir / "golden-minute-binder.html")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_interactive_binder_html(modules, cards), encoding="utf-8")
    return out_path
