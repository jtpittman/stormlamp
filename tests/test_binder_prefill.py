"""Printable-card pre-fill: an input fills only the write-in lines it is mapped to."""

from __future__ import annotations

import re

from stormlamp.binder import (
    PREFILL_FIELDS,
    PRESET_MODULES,
    prefill_key_for_label,
    render_interactive_binder_html,
)
from stormlamp.config import repo_root
from stormlamp.manifest import load_binder_modules_and_cards


def _builtin_fill_labels() -> set[str]:
    _, cards = load_binder_modules_and_cards(repo_root() / "binder")
    return {label for card in cards for label in card.fill_in_fields}


def test_prefill_map_is_unambiguous_and_matches_real_card_labels() -> None:
    keys = [field.key for field in PREFILL_FIELDS]
    assert len(keys) == len(set(keys))

    mapped = [label.casefold() for field in PREFILL_FIELDS for label in field.card_labels]
    assert len(mapped) == len(set(mapped)), "a card label is claimed by two pre-fill inputs"

    card_labels = _builtin_fill_labels()
    for field in PREFILL_FIELDS:
        for label in field.card_labels:
            assert label in card_labels, f"{field.key}: no card has a write-in line {label!r}"


def test_prefill_never_fills_lookalike_labels() -> None:
    # Each of these received another field's value under substring matching.
    for label in (
        "Known Household Allergies",
        "Designated Shelter Room in Our Home",
        "Where We'll Meet if We Can't Reach Each Other",
        "Midwife / OB Emergency #",
        "Electric Utility Emergency #",
        "Local Emergency Repeater (Freq / Offset / Tone)",
        "Inverter Max Solar Voc Limit",
        "Stored Water & Unscented Bleach Location",
        "Nearest AED Location",
        "Naloxone Kit Location",
        "Household Channel & Tone",
        "Battery AM/FM/NOAA Radio Location",
        "24/7 Labor & Delivery Hospital",
        "ASPCA Animal Poison # (888-426-4435)",
    ):
        assert label in _builtin_fill_labels()
        assert prefill_key_for_label(label) is None, label

    assert prefill_key_for_label("Local Emergency #") == "emergency"
    assert prefill_key_for_label("  local   emergency #") == "emergency"
    assert prefill_key_for_label("Nearest Pediatric ER") == "er"


def test_vet_and_meeting_spot_are_separate_boxes() -> None:
    by_key = {field.key: field for field in PREFILL_FIELDS}
    assert "vet_radio" not in by_key
    assert by_key["vet"].card_labels == ("24/7 Emergency Vet Hospital & Phone #",)
    assert "Radio" not in by_key["vet"].label

    assert prefill_key_for_label("Family Meeting Spot & Radio Channel") == "meeting"
    assert prefill_key_for_label("Outdoor Family Meeting Point") == "meeting"
    assert "Meeting Spot" in by_key["meeting"].label
    # No box asks for a radio channel, so no radio line is pre-filled.
    assert not any("radio" in field.label.casefold() for field in PREFILL_FIELDS)
    assert prefill_key_for_label("Household Channel & Tone") is None


def test_rendered_binder_tags_only_mapped_write_in_lines() -> None:
    modules, cards = load_binder_modules_and_cards(repo_root() / "binder")
    page = render_interactive_binder_html(modules, cards)

    items = re.findall(
        r'<span class="fill-lbl">(.*?):</span><span class="fill-val"([^>]*)></span>', page
    )
    assert len(items) == sum(len(card.fill_in_fields) for card in cards)
    by_label: dict[str, set[str]] = {}
    for label_html, attrs in items:
        by_label.setdefault(label_html, set()).add(attrs.strip())

    assert by_label["Local Emergency #"] == {'data-prefill-key="emergency"'}
    assert by_label["Nearest 24/7 ER"] == {'data-prefill-key="er"'}
    assert by_label["Known Household Allergies"] == {""}
    assert by_label["Nearest AED Location"] == {""}

    for field in PREFILL_FIELDS:
        assert page.count(f'<input type="text" data-prefill-key="{field.key}"') == 1
    assert "data-fill-label" not in page
    assert "indexOf" not in page


def test_builder_saves_and_restores_selection_layout_and_prefill() -> None:
    modules, cards = load_binder_modules_and_cards(repo_root() / "binder")
    page = render_interactive_binder_html(modules, cards)

    assert "const STORAGE_KEY = 'stormlamp_binder_v1';" in page
    assert "localStorage.setItem(STORAGE_KEY" in page
    assert "localStorage.getItem(STORAGE_KEY" in page
    # Every control that changes the printout saves: modules, cards, presets, reset, size,
    # pre-fill, and the missing infant cards action.
    assert page.count("saveState();") == 7
    # Restore runs before the first paint of the selection; the public site build appends
    # its print wiring before this exact tail, so the tail must stay last.
    assert page.count("  restoreState();\n  showLinkedCard();\n  syncCardsFromUI();\n})();") == 1
    assert "(saved on this device only)" in page
    assert "stays in browser" not in page


def test_presets_add_modules_and_only_the_reset_replaces() -> None:
    modules, cards = load_binder_modules_and_cards(repo_root() / "binder")
    page = render_interactive_binder_html(modules, cards)

    assert '<span class="preset-lbl">Add cards for:</span>' in page
    # The starter preset is the reset, not one of the additive buttons.
    assert page.count('class="preset-btn"') == len(PRESET_MODULES) - 1
    assert 'class="preset-btn" data-preset="starter"' not in page
    assert page.count('class="preset-reset" data-preset="starter"') == 1
    assert "Reset to Default set (10 cards)</button>" in page

    add_handler = page.split("document.querySelectorAll('.preset-btn')) {\n    btn.addEventListener")[1]
    add_handler = add_handler.split("saveState();")[0]
    # Adding never unticks: the handler only ever sets checked = true.
    assert "if (!mods.has(mb.value) || (mb.checked && !everything)) continue;" in add_handler
    assert "checked = true" in add_handler
    assert "mods.has(mb.value);" not in add_handler
    assert "syncPresetButtons();" in page


def test_compact_mode_prints_two_cards_side_by_side_on_a_landscape_sheet() -> None:
    modules, cards = load_binder_modules_and_cards(repo_root() / "binder")
    full = render_interactive_binder_html(modules, cards)
    half = render_interactive_binder_html(modules, cards, layout="half")

    # The compact sheet is off until Compact is chosen, so Full-Page stays portrait.
    assert '<style id="compact-print" media="not all">' in full
    assert '<style id="compact-print" media="print">' in half
    assert "compactPrint.media = mode === 'half' ? 'print' : 'not all';" in full

    main_css, compact_css = full.split('<style id="compact-print"')
    compact_css = compact_css.split("</style>")[0]
    assert "@page" not in main_css
    assert "@page { size: landscape; margin: 0.4in; }" in compact_css
    assert "grid-template-columns: 1fr 1fr;" in compact_css
    # Text scale and line spacing were measured against the longest built-in card on
    # Letter and A4; a larger scale spills that card onto a second sheet.
    assert "html { font-size: 80%; }" in compact_css
    assert "body { line-height: 1.3; }" in compact_css

    assert "(2 cards per sheet, sideways, smaller text)" in full


def test_card_header_wraps_on_phone_screens_only() -> None:
    modules, cards = load_binder_modules_and_cards(repo_root() / "binder")
    page = render_interactive_binder_html(modules, cards)

    phone_rule = page.split("@media screen and (max-width: 640px) {")[1].split("\n  }\n")[0]
    assert ".card-hdr { flex-wrap: wrap; }" in phone_rule
    assert ".hdr-right { flex-shrink: 1; min-width: 0; }" in phone_rule
    # The printed header keeps its one-line layout: the rule is screen-only.
    print_rule = page.split("@media print {")[1].split("</style>")[0]
    assert ".card-hdr" not in print_rule and ".hdr-right" not in print_rule


def test_write_in_lines_are_bottom_aligned_within_a_row() -> None:
    modules, cards = load_binder_modules_and_cards(repo_root() / "binder")
    page = render_interactive_binder_html(modules, cards)

    # A two-line label next to a one-line label once left the two write-in lines at
    # different heights (seen on the printed generator card).
    fill_val_rule = page.split("  .fill-val {")[1].split("}")[0]
    assert "margin-top: auto;" in fill_val_rule
    fill_item_rule = page.split("  .fill-item {")[1].split("}")[0]
    assert "flex-direction: column;" in fill_item_rule


def test_builder_has_no_group_badges_and_repeats_the_print_button() -> None:
    modules, cards = load_binder_modules_and_cards(repo_root() / "binder")
    page = render_interactive_binder_html(modules, cards)
    # The letter-and-shape badge ("C ●") is gone from the builder and from the cards: the card
    # code already carries the group letter, and the cards refer to each other by code.
    assert "mod-tab" not in page and "mod-shape" not in page and "mod-hint" not in page
    assert not re.search(r"[●▲■◆✚★▮⚡◎▸✎]", page)
    assert '<span class="code-badge">C0</span><h2>' in page
    # The title wraps beside the code instead of dropping to its own line under it.
    assert ".hdr-left { display: flex; align-items: flex-start; gap: 0.5rem; min-width: 0; }" in page
    assert "flex-wrap: wrap" not in page.split(".hdr-left {")[1].split("}")[0]
    # A group checkbox is the checkbox and the group's name.
    assert re.search(r'class="mod-toggle" value="core"[^>]*> Everyday emergencies', page)
    # A second print button sits where the choices end, and says how many cards will print.
    bar_end = page[page.index('<div class="print-row">') : page.index('<main class="binder-sheet-wrap">')]
    assert 'id="print-selected"' in bar_end and "onclick" not in bar_end
    assert "printSelectedBtn.addEventListener('click', () => window.print());" in page
    assert "'Print ' + visible + ' cards / Save PDF'" in page
    assert "printSelectedBtn.disabled = visible === 0;" in page
    # It never reaches paper: the whole builder bar is screen-only.
    assert ".screen-only, .builder-bar, .binder-shell { display: none !important; }" in page


def test_default_cards_lead_with_staying_alive_and_leaving() -> None:
    """AGENTS.md: staying alive and being ready to leave come first; first aid supports them."""
    from pathlib import Path

    from stormlamp.manifest import load_binder_modules_and_cards

    root = Path(__file__).resolve().parents[1]
    modules, cards = load_binder_modules_and_cards(root / "binder")
    on = {m.id for m in modules if m.default_on}
    defaults = [c.id for c in cards if c.default_selected or c.module in on]
    assert defaults == [
        "household-emergency-sheet",
        "water-ors",
        "fire-gas-co",
        "downed-lines-electrical",
        "evacuation-grab-and-go",
        "cpr-aed",
        "choking",
        "severe-bleeding",
        "burns-scalds",
        "poisoning",
    ]
    evac = next(c for c in cards if c.id == "evacuation-grab-and-go")
    text = " ".join([evac.title, evac.first_action, *evac.steps, *evac.never_do]).lower()
    assert "72 hours" not in text and "two routes" not in text
    assert "a month of medicines" in text and "backpack" in text and "leave early" in text


def test_infant_2025_guidelines_water_table_and_diagrams() -> None:
    modules, cards = load_binder_modules_and_cards(repo_root() / "binder")
    page = render_interactive_binder_html(modules, cards)

    # October 2025 AHA/AAP BLS update: 2-finger infant technique removed; C1/C2 include <1 yr inline.
    assert "2 fingers" not in page.lower() and "two-finger" not in page.lower()
    by_id = {c.id: c for c in cards}
    assert "HEEL OF 1 HAND" in " ".join(by_id["infant-choking"].steps)
    assert "2 THUMBS" in " ".join(by_id["infant-cpr"].steps)
    assert "HEEL OF 1 HAND" in " ".join(by_id["infant-cpr"].steps)
    # A just-born baby gets breaths before compressions, even where the birth cards aren't printed.
    assert "breaths before any compressions (Card OB2)" in by_id["infant-cpr"].use_when
    assert any("INFANT UNDER 1 YEAR:" in s for s in by_id["cpr-aed"].steps)
    assert any("INFANT UNDER 1 YEAR:" in s for s in by_id["choking"].steps)

    # B1 unified 4-column water/ORS table + apartment sanitation.
    b1 = by_id["water-ors"]
    assert len(b1.table_headers) == 4
    b1_table = " ".join(" ".join(r) for r in b1.table_rows)
    assert "5,000 ft" in b1_table and "<50\u00b0F / 10\u00b0C" in b1_table
    assert b1.table_rows[1][:3] == ("8.25% plain bleach (EPA)", "2 drops", "6 drops")
    assert "including 6%" in b1.table_rows[2][0] and b1.table_rows[2][2] == "8 drops"
    assert "toxic chemicals" in b1.first_action and "do-not-use" in b1.first_action
    assert "Don't bury bags" in " ".join(b1.steps)
    assert "double-bag in heavy trash bags" in " ".join(b1.steps)

    # C2 and H1 carry monochrome inline SVG diagrams, hidden in compact 2-up mode.
    assert page.count('class="card-diagram"') == 2
    assert "GAS OFF: Bar CROSSWISE (+) to pipe" in page
    assert "body.layout-half .card-diagram { display: none; }" in page
    assert 'WRITE IN BEFORE POSTING<span class="screen-only"> (OR PRE-FILL ABOVE)</span>:' in page


_LB_PER_KG = 2.20462


def _mg_per_kg_at_band_edges(ml: float, mg_per_ml: float, lo_lb: int, hi_lb: int) -> list[float]:
    return [ml * mg_per_ml / (lb / _LB_PER_KG) for lb in (lo_lb, hi_lb)]


def test_child_fever_card_doses_stay_in_mg_per_kg_range() -> None:
    """Card F1: at both ends of every weight band, each dose stays inside the usual single
    dose (acetaminophen 10-15 mg/kg, ibuprofen 5-10 mg/kg), and the kg column matches."""
    _, cards = load_binder_modules_and_cards(repo_root() / "binder")
    f1 = next(c for c in cards if c.id == "child-fever-doses")
    assert f1.table_headers[2] == "Acetaminophen 160 mg/5 mL"
    assert f1.table_headers[3] == "Ibuprofen 100 mg/5 mL (6 months+)"
    limits = {"acetaminophen": (10.0, 15.0), "ibuprofen": (5.0, 10.0)}
    strength = {"acetaminophen": 160 / 5, "ibuprofen": 100 / 5}
    prev_hi: int | None = None
    for weight, kg, acetaminophen, ibuprofen in f1.table_rows:
        band = re.fullmatch(r"(\d+)\u2013(\d+) lb", weight)
        assert band is not None, weight
        lo_lb, hi_lb = int(band.group(1)), int(band.group(2))
        assert prev_hi is None or lo_lb == prev_hi + 1, f"gap or overlap before {weight}"
        prev_hi = hi_lb
        assert kg == f"{lo_lb / _LB_PER_KG:.1f}\u2013{hi_lb / _LB_PER_KG:.1f}", weight
        for drug, cell in (("acetaminophen", acetaminophen), ("ibuprofen", ibuprofen)):
            dose = re.match(r"([\d.]+) mL", cell)
            assert dose is not None, cell
            lo, hi = limits[drug]
            for mg_kg in _mg_per_kg_at_band_edges(float(dose.group(1)), strength[drug], lo_lb, hi_lb):
                assert lo <= mg_kg <= hi, f"{drug} {cell} at {weight}: {mg_kg:.1f} mg/kg"
    assert "6 months+ only" in f1.table_rows[0][3]

    # Infant ibuprofen drops are twice as strong; the step gives their own doses.
    drops = next(s for s in f1.steps if s.startswith("OTHER BOTTLES:"))
    assert "infant ibuprofen drops (50 mg/1.25 mL)" in drops
    drop_doses = re.findall(r"([\d.]+) mL for (\d+)\u2013(\d+) lb", drops)
    assert len(drop_doses) == 2
    for ml, lo_lb, hi_lb in drop_doses:
        for mg_kg in _mg_per_kg_at_band_edges(float(ml), 50 / 1.25, int(lo_lb), int(hi_lb)):
            assert 5.0 <= mg_kg <= 10.0, f"drops {ml} mL at {lo_lb}-{hi_lb} lb"


def test_child_fever_card_is_found_by_brand_names_and_picked_for_children() -> None:
    from stormlamp.server import _match_golden_cards

    modules, cards = load_binder_modules_and_cards(repo_root() / "binder")
    for query in ("infant tylenol dose", "motrin dose", "baby fever", "how much tylenol for my toddler"):
        hits = _match_golden_cards(cards, query)
        assert hits and hits[0].id == "child-fever-doses", query

    # "All Modules" names every module, and its label counts every card.
    all_label, all_mods = PRESET_MODULES["all"]
    assert {m.id for m in modules} <= set(all_mods)
    assert all_label == f"All Modules ({len(cards)} cards)"
    assert "children" in PRESET_MODULES["family"][1] and "children" in PRESET_MODULES["expecting"][1]

    # A household that lists a child or a baby gets the card switched on.
    page = render_interactive_binder_html(modules, cards)
    assert "if (hh.includes('children')) addMods.add('children');" in page
    assert "if (Number(supplies.children) > 0) addMods.add('children');" in page
    # Ranges in a narrow print column stay on one line.
    assert '<td><span class="nowrap">5.4\u20137.7</span></td>' in page
    assert ".ref-table .nowrap { white-space: nowrap; }" in page
