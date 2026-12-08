"""The Gear page: what to buy, in order, and what makes a good one.

The list lives in `gear/gear.toml`: sizes, ratings, and what to avoid, with no shop
names or product links. The self-hosted app shows it as written. The hosted site
draws the same page and fills two slots this module leaves empty: products under a
component, and a note on an item or above the list.
"""

from __future__ import annotations

import html
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from stormlamp.plans import PlanSite
from stormlamp.ui_theme import BASE_THEME_CSS


@dataclass(frozen=True, slots=True)
class GearComponent:
    """One thing to buy for an item, and what to look for."""

    id: str
    name: str
    spec: str
    buy_locally_note: str = ""
    # Filled by the hosted site only.
    products_html: str = ""


@dataclass(frozen=True, slots=True)
class GearItem:
    id: str
    title: str
    risk_class: str
    summary: str
    specs: tuple[str, ...]
    components: tuple[GearComponent, ...]
    gear_section: str = "durable_prep"
    chain_of_custody_note: str = ""
    idle_watts: str = ""
    load_watts: str = ""
    tradeoffs: tuple[str, ...] = ()
    # Filled by the hosted site only.
    note_html: str = ""


def _text(table: dict[str, Any], key: str, where: str, *, required: bool = True) -> str:
    value = table.get(key, "")
    if not isinstance(value, str) or (required and not value.strip()):
        raise ValueError(f"gear.toml: {where} needs a text value for `{key}`")
    return value.strip()


def _texts(table: dict[str, Any], key: str, where: str, *, required: bool = True) -> tuple[str, ...]:
    value = table.get(key, [])
    if not isinstance(value, list) or (required and not value):
        raise ValueError(f"gear.toml: {where} needs a list of lines for `{key}`")
    return tuple(str(v).strip() for v in value)


def load_gear_items(path: Path) -> tuple[GearItem, ...]:
    """Load the Gear page's items from `gear.toml`, in the order written."""
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    if raw.get("schema_version") != 1:
        raise ValueError(f"gear.toml: expected schema_version = 1, got {raw.get('schema_version')!r}")
    raw_items = raw.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError("gear.toml: needs at least one [[items]] table")
    items: list[GearItem] = []
    for n, it in enumerate(raw_items):
        where = f"item {it.get('id', n)!r}"
        if "gear" not in it.get("surfaces", []):
            continue
        components = tuple(
            GearComponent(
                id=_text(c, "id", where),
                name=_text(c, "name", where),
                spec=_text(c, "spec", where),
                buy_locally_note=_text(c, "buy_locally_note", where, required=False),
            )
            for c in it.get("components", [])
        )
        if not components:
            raise ValueError(f"gear.toml: {where} needs at least one [[items.components]] table")
        items.append(
            GearItem(
                id=_text(it, "id", where),
                title=_text(it, "title", where),
                risk_class=_text(it, "risk_class", where),
                summary=_text(it, "summary", where),
                specs=_texts(it, "specs", where),
                components=components,
                gear_section=_text(it, "gear_section", where, required=False) or "durable_prep",
                chain_of_custody_note=_text(it, "chain_of_custody_note", where, required=False),
                idle_watts=_text(it, "idle_watts", where, required=False),
                load_watts=_text(it, "load_watts", where, required=False),
                tradeoffs=_texts(it, "tradeoffs", where, required=False),
            )
        )
    return tuple(items)


_GEAR_CSS = (
    BASE_THEME_CSS
    + """
  .lead-own {
    background: var(--ok-bg);
    border: 1px solid var(--ok-line);
    border-left: 4px solid var(--ok);
    border-radius: var(--radius);
    padding: 0.9rem 1.05rem;
    margin-bottom: 0.85rem;
    font-size: 0.89rem;
    color: var(--ink);
  }
  .lead-own h3 {
    margin: 0 0 0.3rem;
    font-size: 1.05rem;
    color: var(--ok);
  }
  .lead-own p { margin: 0; }
  .disclosure-box {
    background: var(--card);
    border: 1px solid var(--line);
    border-left: 3px solid var(--muted);
    border-radius: 8px;
    padding: 0.65rem 0.9rem;
    margin-bottom: 0.85rem;
    font-size: 0.82rem;
    color: var(--muted);
  }
  .disclosure-box strong { color: var(--ink); }
  .jump-bar {
    display: flex;
    gap: 0.35rem;
    flex-wrap: wrap;
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.45rem 0.55rem;
    margin-bottom: 0.9rem;
  }
  .jump-link {
    display: inline-flex;
    align-items: center;
    min-height: 32px;
    padding: 0.22rem 0.6rem;
    border-radius: 7px;
    border: 1px solid var(--line);
    background: var(--subtle);
    color: var(--ink);
    text-decoration: none;
    font-weight: 600;
    font-size: 0.81rem;
  }
  .jump-link:hover {
    border-color: var(--accent);
    color: var(--accent);
    background: var(--accent-soft);
  }
  .roles-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 0.7rem;
    margin-top: 0.65rem;
  }
  .role-card {
    background: var(--subtle);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 0.75rem 0.85rem;
  }
  .role-card h3 {
    margin: 0 0 0.25rem;
    font-size: 0.94rem;
    color: var(--ink);
  }
  .watt-strip {
    display: flex;
    flex-wrap: wrap;
    gap: 0.3rem;
    margin: 0.35rem 0 0.45rem;
  }
  .watt-pill {
    display: inline-block;
    font-size: 0.73rem;
    font-weight: 700;
    padding: 0.12rem 0.45rem;
    border-radius: 5px;
    background: var(--accent-soft);
    color: var(--accent);
    border: 1px solid #cbd9ec;
    white-space: nowrap;
  }
  .watt-pill.load {
    background: var(--warn-bg);
    color: var(--warn-ink);
    border-color: #f5d87d;
  }
  .role-card p {
    margin: 0;
    font-size: 0.82rem;
    color: var(--muted);
  }
  .table-scroll {
    overflow-x: auto;
    margin-top: 0.55rem;
    border: 1px solid var(--line);
    border-radius: 8px;
  }
  .col-watts { white-space: nowrap; }
  @media (max-width: 680px) {
    .table-scroll { border: 0; overflow-x: visible; }
    table.tier-table thead { display: none; }
    table.tier-table,
    table.tier-table tbody,
    table.tier-table tr,
    table.tier-table td {
      display: block;
      width: 100%;
    }
    table.tier-table tr {
      background: var(--subtle);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 0.55rem 0.7rem;
      margin-bottom: 0.55rem;
    }
    table.tier-table tr:last-child { margin-bottom: 0; }
    table.tier-table td {
      border-bottom: 0;
      padding: 0.2rem 0;
      font-size: 0.84rem;
    }
    table.tier-table td::before {
      content: attr(data-label) ": ";
      font-size: 0.72rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.03em;
      color: var(--muted);
    }
    table.tier-table td.tier-head-cell::before { content: ""; }
    table.tier-table td.tier-head-cell {
      padding-bottom: 0.3rem;
      margin-bottom: 0.25rem;
      border-bottom: 1px solid var(--line);
    }
    .col-watts { white-space: normal; }
  }
  .section-hdr {
    margin: 2.2rem 0 0.7rem;
    padding-top: 1.1rem;
    border-top: 3px solid var(--ink);
    scroll-margin-top: 1rem;
  }
  .section-hdr h2 {
    margin: 0;
    font-size: 1.5rem;
    line-height: 1.2;
    letter-spacing: -0.015em;
    color: var(--ink);
  }
  .section-hdr p {
    margin: 0.2rem 0 0;
    font-size: 0.86rem;
    color: var(--muted);
  }
  details.gear-item, details.fold-sec {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    margin-bottom: 0.5rem;
    scroll-margin-top: 1rem;
  }
  details.fold-sec { margin: 2rem 0 0.85rem; }
  details.fold-sec + details.fold-sec { margin-top: 0.85rem; }
  details.gear-item:target, details.gear-item[open] {
    border-color: var(--accent);
  }
  details.gear-item:target { box-shadow: 0 0 0 2px rgba(29, 53, 87, 0.14); }
  /* A folded row: name, one-line summary, and a plus sign that says it opens. */
  details.gear-item > summary, details.fold-sec > summary {
    display: block;
    position: relative;
    list-style: none;
    cursor: pointer;
    padding: 0.7rem 2.6rem 0.7rem 1rem;
    min-height: 44px;
  }
  details.gear-item > summary::-webkit-details-marker,
  details.fold-sec > summary::-webkit-details-marker { display: none; }
  details.gear-item > summary::after, details.fold-sec > summary::after {
    content: "+";
    position: absolute;
    right: 0.95rem;
    top: 0.55rem;
    font-size: 1.35rem;
    line-height: 1;
    font-weight: 600;
    color: var(--accent);
  }
  details.gear-item[open] > summary::after, details.fold-sec[open] > summary::after {
    content: "\\2212";
  }
  details.gear-item > summary:hover .gear-title,
  details.fold-sec > summary:hover h2 { color: var(--accent); }
  .gear-item-top {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    flex-wrap: wrap;
  }
  .gear-item .gear-title {
    margin: 0;
    font-size: 1.02rem;
    color: var(--ink);
  }
  /* Each group must read as a new section at a glance, not as more rows of one list: a rule
     above it, a heading clearly larger than an item name, and a coloured bar beside it. */
  .gear-group {
    margin-top: 1.9rem;
    padding-top: 1rem;
    border-top: 2px solid var(--line-strong);
    scroll-margin-top: 1rem;
  }
  .gear-group > h3 {
    margin: 0;
    padding-left: 0.6rem;
    border-left: 5px solid var(--brand);
    font-size: 1.3rem;
    line-height: 1.2;
    letter-spacing: -0.01em;
    color: var(--ink);
  }
  .gear-group > p { margin: 0.3rem 0 0.7rem; font-size: 0.9rem; color: var(--muted); }
  .go-bag-box, .first-100 {
    border: 1px solid var(--line);
    border-left: 4px solid var(--brand);
    border-radius: var(--radius);
    background: var(--card);
    padding: 0.75rem 1rem;
    margin-bottom: 0.6rem;
    font-size: 0.9rem;
    color: var(--ink);
    scroll-margin-top: 1rem;
  }
  .go-bag-box a { color: var(--accent); font-weight: 700; }
  .first-100 { border-left-color: var(--ok); }
  .start-pair { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.6rem;
    margin-bottom: 0.6rem; }
  .start-pair > div { margin-bottom: 0; }
  .weeks-months { border: 1px solid var(--line); border-left: 4px solid var(--accent);
    border-radius: var(--radius); background: var(--card); padding: 0.75rem 1rem;
    font-size: 0.9rem; scroll-margin-top: 1rem; }
  .weeks-months h3 { margin: 0 0 0.35rem; font-size: 1rem; }
  .weeks-months p { margin: 0.3rem 0 0; }
  .weeks-months ul { margin: 0.4rem 0 0; padding-left: 1.1rem; }
  .weeks-months li { margin: 0.2rem 0; }
  .weeks-months a { color: var(--accent); font-weight: 600; }
  @media (max-width: 760px) { .start-pair { grid-template-columns: minmax(0, 1fr); } }
  .first-100 h3 { margin: 0 0 0.35rem; font-size: 1rem; }
  .first-100 ul { margin: 0 0 0.5rem; padding: 0; list-style: none; max-width: 30rem; }
  .first-100 li {
    display: flex;
    justify-content: space-between;
    gap: 1rem;
    padding: 0.22rem 0;
    border-bottom: 1px dotted var(--line);
  }
  .first-100 li span { font-weight: 700; white-space: nowrap; }
  .first-100 p { margin: 0.3rem 0 0; font-size: 0.87rem; }
  .first-100 .first-100-note { color: var(--muted); font-size: 0.8rem; }
  .gear-no { color: var(--muted); font-weight: 700; }
  .gear-summary {
    display: block;
    margin: 0.2rem 0 0;
    font-size: 0.87rem;
    color: var(--muted);
  }
  .gear-body {
    padding: 0.75rem 1rem 0.9rem;
    border-top: 1px solid var(--line);
  }
  details.fold-sec > summary h2 { margin: 0; font-size: 1.3rem; line-height: 1.2; color: var(--ink); }
  details.fold-sec > summary p { margin: 0.2rem 0 0; font-size: 0.87rem; color: var(--muted); }
  .fold-body { padding: 0.85rem 0.85rem 0.4rem; border-top: 1px solid var(--line); }
  .gear-subhead {
    font-size: 0.74rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted);
    margin: 0.65rem 0 0.3rem;
  }
  .gear-ul {
    margin: 0 0 0.45rem;
    padding-left: 1.2rem;
    font-size: 0.86rem;
  }
  .gear-ul li { margin-bottom: 0.24rem; }
  .comp-card {
    background: var(--subtle);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 0.65rem 0.8rem;
    margin-top: 0.5rem;
  }
  .comp-name {
    font-weight: 700;
    font-size: 0.88rem;
    color: var(--ink);
  }
  .comp-spec {
    font-size: 0.81rem;
    color: var(--muted);
    margin-top: 0.12rem;
  }
  .buy-local-box {
    margin-top: 0.4rem;
    padding: 0.42rem 0.6rem;
    border-radius: 6px;
    background: var(--card);
    border: 1px dashed var(--line-strong);
    font-size: 0.82rem;
    color: var(--ink);
  }
  .pick-list {
    list-style: none;
    margin: 0.45rem 0 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 0.45rem;
  }
  .pick-row {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: 7px;
    padding: 0.55rem 0.7rem;
  }
  .pick-row-top {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 0.5rem;
    flex-wrap: wrap;
  }
  .pick-title {
    font-weight: 600;
    font-size: 0.87rem;
    color: var(--ink);
  }
  .pick-link {
    display: inline-flex;
    align-items: center;
    gap: 0.25rem;
    padding: 0.22rem 0.58rem;
    border-radius: 6px;
    border: 1px solid var(--accent);
    background: var(--accent-soft);
    color: var(--accent);
    text-decoration: none;
    font-size: 0.8rem;
    font-weight: 600;
    white-space: nowrap;
  }
  .pick-link:hover {
    background: var(--accent);
    color: #ffffff;
  }
  .pick-meta {
    display: flex;
    gap: 0.35rem;
    flex-wrap: wrap;
    margin-top: 0.28rem;
  }
  .pick-rat {
    margin: 0.28rem 0 0;
    font-size: 0.81rem;
    color: var(--muted);
  }
  .item-disclosure {
    margin-top: 0.5rem;
    font-size: 0.76rem;
    color: var(--muted);
  }
  .site-ftr {
    margin-top: 1.1rem;
    padding: 0.65rem 0.2rem;
    font-size: 0.8rem;
    color: var(--muted);
    text-align: center;
  }
  .site-ftr a {
    color: var(--accent);
    text-decoration: none;
    font-weight: 500;
  }
  .site-ftr a:hover { text-decoration: underline; }
  @media (max-width: 720px) {
    .section-hdr h2 { font-size: 1.32rem; }
    .gear-group > h3, details.fold-sec > summary h2 { font-size: 1.18rem; }
    .roles-grid { grid-template-columns: 1fr; }
    .gear-body { padding: 0.7rem 0.85rem 0.8rem; }
    .fold-body { padding: 0.7rem 0.5rem 0.3rem; }
  }
  @media print {
    body { background: #ffffff; padding: 0; font-size: 10pt; color: #000000; }
    .wrap { max-width: none; padding: 0; }
    header.site-hdr .navlinks,
    .jump-bar,
    .disclosure-box,
    .pick-links-wrap,
    .pick-link,
    .item-disclosure,
    .gear-print-hide,
    footer.site-ftr {
      display: none !important;
    }
    details.gear-item, .panel, .lead-own {
      border: 1px solid #888888;
      break-inside: avoid;
      background: #ffffff;
    }
    details.gear-item > summary::after, details.fold-sec > summary::after { display: none; }
    .comp-card, .pick-row {
      background: #ffffff;
      border: 1px solid #bbbbbb;
    }
  }
"""
)


# Opens a folded item or section when a link points at it (the Supply Planner links to
# `gear/#item-...`), and unfolds everything before printing.
_GEAR_JS = r"""(function () {
  function openFor(id) {
    var el = id && document.getElementById(id);
    if (!el) return;
    for (var n = el; n; n = n.parentElement) {
      if (n.tagName === "DETAILS") n.open = true;
    }
    el.scrollIntoView();
  }
  function fromHash() {
    var id = "";
    try { id = decodeURIComponent(window.location.hash.slice(1)); } catch (err) { id = ""; }
    openFor(id);
  }
  window.addEventListener("hashchange", fromHash);
  fromHash();
  window.addEventListener("beforeprint", function () {
    document.querySelectorAll("details").forEach(function (d) { d.open = true; });
  });
})();"""


def _component_html(comp: GearComponent) -> str:
    body_parts = [
        f'<div class="comp-name">{html.escape(comp.name)}</div>',
        f'<div class="comp-spec">Spec: {html.escape(comp.spec)}</div>',
    ]
    if comp.products_html:
        body_parts.append(comp.products_html)
    elif comp.buy_locally_note:
        body_parts.append(
            '<div class="buy-local-box">'
            f"<strong>Buy locally:</strong> {html.escape(comp.buy_locally_note)}"
            "</div>"
        )
    return '<div class="comp-card">\n' + "\n".join(body_parts) + "\n</div>"


def _item_card(item: GearItem, *, order_no: int = 0, heading: str = "h3") -> str:
    """Render one gear item as a folded row: its name and one-line summary, details on tap.

    The page used to show every item fully expanded and ran to 26 phone screens.
    """
    badge_html = (
        '      <span class="pill-tag danger">Life-Safety</span>\n'
        if item.risk_class == "life_safety"
        else ""
    )
    number_html = f'<span class="gear-no">{order_no}.</span> ' if order_no else ""

    watts_html = ""
    if item.idle_watts or item.load_watts:
        w_parts: list[str] = []
        if item.idle_watts:
            w_parts.append(f'<span class="watt-pill">Idle: {html.escape(item.idle_watts)}</span>')
        if item.load_watts:
            w_parts.append(
                f'<span class="watt-pill load">Load: {html.escape(item.load_watts)}</span>'
            )
        watts_html = '<div class="watt-strip">' + " ".join(w_parts) + "</div>"

    coc_html = ""
    if item.chain_of_custody_note:
        coc_html = (
            '<div class="callout-warn" style="margin:0.5rem 0;">'
            "<strong>Buy from an authorized dealer:</strong> "
            f"{html.escape(item.chain_of_custody_note)}"
            "</div>"
        )

    specs_li = "".join(f"<li>{html.escape(s)}</li>" for s in item.specs)
    tradeoffs_html = ""
    if item.tradeoffs:
        t_li = "".join(f"<li>{html.escape(t)}</li>" for t in item.tradeoffs)
        tradeoffs_html = (
            '<div class="gear-subhead">Tradeoffs</div>'
            f'<ul class="gear-ul">{t_li}</ul>'
        )

    comps_html = "\n".join(_component_html(c) for c in item.components)

    return (
        f'<details class="gear-item" id="item-{html.escape(item.id, quote=True)}">\n'
        "  <summary>\n"
        '    <span class="gear-item-top">\n'
        f'      <{heading} class="gear-title">{number_html}{html.escape(item.title)}</{heading}>\n'
        f"{badge_html}"
        "    </span>\n"
        f'    <span class="gear-summary">{html.escape(item.summary)}</span>\n'
        "  </summary>\n"
        '  <div class="gear-body">\n'
        f"  {watts_html}\n"
        f"  {coc_html}\n"
        '  <div class="gear-subhead">What to look for</div>\n'
        f'  <ul class="gear-ul">{specs_li}</ul>\n'
        f"  {tradeoffs_html}\n"
        '  <div class="gear-subhead">Options</div>\n'
        f"  {comps_html}\n"
        f"  {item.note_html}\n"
        "  </div>\n"
        "</details>"
    )


# Shown at the top of the library-computer section, not the page: buying supplies comes first.
_LEAD_OWN_HTML = """  <div class="lead-own" aria-label="Start with hardware you already own">
    <h3>Start with what you already own</h3>
    <p>
      Check your closet before buying a computer. An old laptop (with a built-in battery and
      screen), a spare Raspberry Pi, an existing NAS, or a used $80&ndash;$150 office mini-PC
      (Lenovo Tiny, Dell OptiPlex Micro, HP EliteDesk) runs the full offline library, maps, and
      encyclopedia. Spend on water, light, and phone power before buying a computer for AI.
    </p>
  </div>
"""


def render_gear_page(
    items: Sequence[GearItem],
    site: PlanSite,
    *,
    notice_html: str = "",
) -> str:
    """Render the Gear page: what to buy, in order, and what to look for.

    `notice_html` goes above the list; the hosted site uses it for its disclosure.
    """
    lists_products = any(c.products_html for it in items for c in it.components)

    def link(path: str) -> str:
        return html.escape(site.href(path), quote=True)

    hdr = site.header(
        title="Hardware & Gear Guide",
        subtitle=(
            "What to buy for the first weeks, what to add to last for months, and what to run "
            "the offline library on."
        ),
        active="gear",
        right_html=f'<a class="btn gear-print-hide" href="{link("prep/")}">Open Supply Planner</a>',
    )

    prep_groups: tuple[tuple[str, str, str, str, tuple[str, ...]], ...] = (
        (
            "core",
            "prep-core",
            "Water storage and treatment",
            "Start with containers you can fill, carry, and store.",
            ("stored_water", "water_treatment"),
        ),
        (
            "conflict",
            "prep-conflict",
            "Add for conflict or evacuation",
            "After the go bag above: for sleeping somewhere unheated, at home or away.",
            ("cold_gear",),
        ),
        (
            "pandemic",
            "prep-pandemic",
            "Add for a severe pandemic",
            "For weeks at home and for breathing filtered air.",
            ("n95_masks", "air_filter"),
        ),
        (
            "outage",
            "power-ups",
            "Add for a long outage or a cyber attack",
            "For days or weeks without grid power or phone networks.",
            ("battery_station",),
        ),
        (
            "quake",
            "prep-quake",
            "Add for earthquakes, fires and storms",
            "For damage to the building itself: a broken gas or water line.",
            ("shutoff_tools",),
        ),
        (
            "fuel",
            "prep-fuel",
            "Add if you burn fuel",
            (
                "Only if you will run a generator, stove or heater. These guard against carbon "
                "monoxide and fire from your own equipment."
            ),
            ("co_smoke",),
        ),
        (
            "comms", "prep-comms", "Light, phone charging, and radio",
            "Keep in touch and get local updates.",
            ("lighting", "power_banks", "radio", "optional_offgrid_comms"),
        ),
        (
            "first-aid", "prep-first-aid", "Everyday emergencies",
            "Keep first-aid supplies where everyone can find them.", ("wound_care",),
        ),
    )
    grouped_ids = {item_id for *_, ids in prep_groups for item_id in ids}
    by_id = {it.id: it for it in items}
    # The small battery backup is for the library computer, so it is listed with it.
    with_library_host = ("hw_dc_ups",)

    def _group_html(anchor: str, title: str, desc: str, cards: str) -> str:
        return (
            f'<div class="gear-group" id="{html.escape(anchor, quote=True)}">\n'
            f"  <h3>{html.escape(title)}</h3>\n"
            f"  <p>{html.escape(desc)}</p>\n"
            f"  {cards}\n"
            "</div>"
        )

    prep_parts: list[str] = []
    for key, anchor, title, desc, ids in prep_groups:
        members = [by_id[i] for i in ids if i in by_id]
        if not members:
            continue
        cards = "\n".join(
            _item_card(it, order_no=(n if key == "core" else 0), heading="h4")
            for n, it in enumerate(members, start=1)
        )
        prep_parts.append(_group_html(anchor, title, desc, cards))
    # Nothing in the catalog may drop off the page because it is missing from a group above.
    ungrouped = [
        it
        for it in items
        if it.gear_section in ("durable_prep", "power_ups")
        and it.id not in grouped_ids
        and it.id not in with_library_host
    ]
    if ungrouped:
        cards = "\n".join(_item_card(it, heading="h4") for it in ungrouped)
        prep_parts.append(_group_html("prep-more", "More gear", "Other durable gear.", cards))

    go_bag_html = (
        '  <div class="go-bag-box">\n'
        "    <strong>Start with your go bag.</strong> If you may have to leave in a hurry, most "
        "of what you need is not gear: documents, cash, medicines, food and a plan. Use the "
        f'<a href="{link("prep/#sec-evac")}">go bag list</a> '
        "in the Supply Planner and print the "
        f'<a href="{link("binder/#card-evacuation-grab-and-go")}">'
        "5-minute evacuation card</a>.\n"
        "  </div>\n"
    )
    first_weeks_html = (
        '<div class="first-100" id="first-100"><h3>What to get ready first</h3>'
        '<ul><li>Drinking water and containers you can carry.</li>'
        '<li>Food you can eat and a way to cook if the power goes out.</li>'
        '<li>Regular medicines and backup power for medical devices.</li>'
        '<li>Warm bedding and a toilet you can use without running water.</li>'
        '<li>A bag you can carry if you have to leave.</li></ul>'
        f'<p><a href="{link("prep/")}">Plan your household supplies</a></p>'
        '<details><summary>Example US gear prices</summary>'
        '<p>Two water jugs (5 to 7 gallons): $30 to $40. Bleach and a dropper: $5.</p>'
        '<p>A water filter: $25 to $40.</p>'
        '<p>Two headlamps: $20 to $30. A phone power bank: $25 to $40. A radio: $25 to $35.</p>'
        '<p>Wound care and bleeding-control supplies: $30 to $50. Check local prices before buying.</p>'
        '</details></div>'
    )

    def _item_link(item_id: str, text: str) -> str:
        if item_id not in by_id:
            raise ValueError(f"Gear page links to missing catalog item {item_id!r}")
        return f'<a href="#item-{html.escape(item_id, quote=True)}">{html.escape(text)}</a>'

    stay_months = link("stay/#months")
    months_html = (
        '  <div class="weeks-months" id="weeks-to-months">\n'
        "    <h3>Already have a few weeks? Add what lasts for months</h3>\n"
        "    <p>In long breakdowns, stored supplies run down and power comes and goes. These "
        "are what people relied on, in the order of the stay plan.</p>\n"
        "    <ul>\n"
        "      <li>A cart or wagon and containers for hauling water, and "
        + _item_link("water_treatment", "a filter and bleach")
        + " to treat it</li>\n"
        "      <li>A second way to cook that doesn't need electricity, with stored fuel. "
        "Use it outdoors only.</li>\n"
        "      <li>" + _item_link("battery_station", "A battery that solar can refill") + "</li>\n"
        "      <li>A bucket toilet: heavy bags, absorbent, and a lid</li>\n"
        "      <li>" + _item_link("co_smoke", "Battery carbon monoxide alarms") + "</li>\n"
        "      <li>" + _item_link("cold_gear", "Warm sleeping gear") + " for cold winters, or a "
        "battery fan for hot summers</li>\n"
        "    </ul>\n"
        f'    <p><a href="{stay_months}">Why these, with the evidence, in the stay plan</a></p>\n'
        "  </div>\n"
    )
    prep_section_html = (
        '<section id="durable-prep">\n'
        '  <div class="section-hdr">\n'
        "    <h2>1. Prep gear</h2>\n"
        "    <p>Any version of these is better than none. Tap an item to see what makes a "
        f"good one{' and where to buy it' if lists_products else ''}.</p>\n"
        "  </div>\n"
        f'<div class="start-pair">{first_weeks_html}{months_html}</div>{go_bag_html}\n'
        + "\n".join(prep_parts)
        + "\n</section>"
    )

    sections_order: tuple[tuple[str, str, str, str], ...] = (
        (
            "library_host",
            "library-host",
            "2. A computer to run the offline library",
            (
                "An old laptop is enough. It serves the manuals, maps and encyclopedia to "
                "phones on your Wi-Fi, and needs no AI."
            ),
        ),
        (
            "storage",
            "storage",
            "3. Storage for the library",
            (
                "About 1 GB for the starter set, 35 GB for the standard set, and 170 GB or "
                "more with full Wikipedia and maps."
            ),
        ),
        (
            "inference_server",
            "inference-server",
            "4. A computer for AI at home",
            (
                "Skip this if you only want the manuals, maps, and checklists. Keep it separate "
                "from the library computer, so you can switch it off in an outage to save battery."
            ),
        ),
    )

    rendered_sections: list[str] = [prep_section_html]
    for sec_key, anchor_id, heading, desc in sections_order:
        sec_items = [it for it in items if it.gear_section == sec_key]
        if sec_key == "library_host":
            sec_items += [by_id[i] for i in with_library_host if i in by_id]
        if not sec_items:
            continue
        cards = "\n".join(_item_card(it) for it in sec_items)
        if sec_key == "inference_server":
            # Folded as a whole: the largest machines cost thousands and most readers skip them.
            rendered_sections.append(
                f'<details class="fold-sec" id="{html.escape(anchor_id, quote=True)}">\n'
                "  <summary>\n"
                f"    <h2>{html.escape(heading)}</h2>\n"
                f"    <p>{html.escape(desc)}</p>\n"
                "  </summary>\n"
                f'  <div class="fold-body">\n  {cards}\n  </div>\n'
                "</details>"
            )
            continue
        own = _LEAD_OWN_HTML if sec_key == "library_host" else ""
        rendered_sections.append(
            f'<section id="{html.escape(anchor_id, quote=True)}">\n'
            '  <div class="section-hdr">\n'
            f"    <h2>{html.escape(heading)}</h2>\n"
            f"    <p>{html.escape(desc)}</p>\n"
            "  </div>\n"
            f"{own}"
            f"  {cards}\n"
            "</section>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Hardware &amp; Gear Guide — Stormlamp</title>
<style>{_GEAR_CSS}</style>
</head>
<body>
<div class="wrap">
  {hdr}

  <main>
{notice_html}
  <nav class="jump-bar" aria-label="Gear guide sections">
    <a class="jump-link" href="#durable-prep">Prep gear</a>
    <a class="jump-link" href="#first-100">Starting out</a>
    <a class="jump-link" href="#weeks-to-months">Weeks to months</a>
    <a class="jump-link" href="#power-ups">Backup power</a>
    <a class="jump-link" href="#library-host">Library computer</a>
    <a class="jump-link" href="#storage">Storage</a>
    <a class="jump-link" href="#inference-server">AI computer</a>
    <a class="jump-link" href="#setup-details">Setup details</a>
  </nav>

  {"".join(rendered_sections)}

  <details class="fold-sec" id="setup-details">
    <summary>
      <h2>Setup details for the person installing it</h2>
      <p>How the library, its storage, and an AI computer fit together, with power
        figures for each kind of hardware.</p>
    </summary>
    <div class="fold-body">
  <section class="panel" id="roles">
    <h2 style="margin:0 0 0.25rem; font-size:1.08rem;">
      Separate Library Host, Corpus Storage &amp; Local /v1 Inference
    </h2>
    <p style="margin:0; font-size:0.86rem; color:var(--muted);">
      Stormlamp decouples CPU library serving from AI inference over a single
      <code>LLM_BASE_URL</code>. Keeping these roles separate lets you shut down high-watt GPUs
      during a multi-day power outage while phones still reach <code>:8081/emergency</code>.
    </p>
    <div class="roles-grid">
      <div class="role-card">
        <h3>Library Host</h3>
        <div class="watt-strip">
          <span class="watt-pill">Idle: 3&ndash;8 W</span>
          <span class="watt-pill load">Load: 10&ndash;25 W</span>
        </div>
        <p>
          Always-on CPU node (Pi 5, N100, or used mini-PC). Runs PDFs, 200-DPI scans, maps,
          calculators, and Kiwix at ~73 MiB RAM in Lite mode.
        </p>
      </div>
      <div class="role-card">
        <h3>Corpus Storage</h3>
        <div class="watt-strip">
          <span class="watt-pill">Idle: 0.5&ndash;2 W</span>
          <span class="watt-pill load">Active: 3&ndash;6 W</span>
        </div>
        <p>
          Immutable read-only (<code>:ro</code>) NVMe or rugged USB-C SSD. Starter ~1 GB,
          Standard ~35 GB, Full Wikipedia + maps ~170+ GB.
        </p>
      </div>
      <div class="role-card">
        <h3>Local /v1 Inference</h3>
        <div class="watt-strip">
          <span class="watt-pill">Idle: 5&ndash;45 W</span>
          <span class="watt-pill load">Load: 35&ndash;240 W</span>
        </div>
        <p>
          Dedicated Ollama / LM Studio / llama.cpp host. Power off or idle-suspend during grid
          outages; Stormlamp automatically falls back to offline search.
        </p>
      </div>
    </div>
  </section>

  <section class="panel" id="tier-ladder">
    <h2 style="margin:0 0 0.25rem; font-size:1.08rem;">Full Stormlamp Hardware &amp; Power Tier Ladder</h2>
    <p style="margin:0; font-size:0.86rem; color:var(--muted);">
      Idle and load watts are first-class specs because battery autonomy equals
      <code>usable Wh &divide; average watts</code>.<span class="gear-print-hide"> Check runtime
      in the <a href="{link("calc/#power")}"
        style="color:var(--accent);font-weight:600;text-decoration:none;">LiFePO4 Battery
        Calculator</a>.</span>
    </p>
    <div class="table-scroll">
      <table class="data-table tier-table">
        <thead>
          <tr>
            <th>Tier &amp; Mode</th>
            <th>Representative Hardware</th>
            <th>Idle Watts</th>
            <th>Load Watts</th>
            <th>Cost, Power &amp; Tradeoffs</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td class="tier-head-cell" data-label="Tier">
              <strong>Tier 0</strong><br><code>paper cards</code>
            </td>
            <td data-label="Hardware">Printed &amp; laminated binder</td>
            <td class="col-watts" data-label="Idle">0 W</td>
            <td class="col-watts" data-label="Load">0 W</td>
            <td data-label="Tradeoffs">
              Zero battery draw, instant under stress; covers immediate 60-second emergencies only.
            </td>
          </tr>
          <tr>
            <td class="tier-head-cell" data-label="Tier">
              <strong>Tier 1</strong><br><code>LLM_MODE=none</code> or <code>hybrid</code>
            </td>
            <td data-label="Hardware">
              Old laptop, used 8th-gen mini-PC, Intel N100, or Raspberry Pi 5
            </td>
            <td class="col-watts" data-label="Idle">3&ndash;8 W</td>
            <td class="col-watts" data-label="Load">10&ndash;25 W</td>
            <td data-label="Tradeoffs">
              Best dollar-per-resilience ratio. Runs full PDFs, maps, Kiwix &amp; search for days
              on a small LiFePO4 pack; no local LLM chat without a separate /v1 server.
            </td>
          </tr>
          <tr>
            <td class="tier-head-cell" data-label="Tier">
              <strong>Tier 2</strong><br><code>navigator</code> / compact <code>local</code>
            </td>
            <td data-label="Hardware">Mac Mini (M4, 24&ndash;32 GB+) or Apple Silicon MacBook</td>
            <td class="col-watts" data-label="Idle">5&ndash;10 W</td>
            <td class="col-watts" data-label="Load">35&ndash;65 W</td>
            <td data-label="Tradeoffs">
              Quiet, strong tokens/watt for 8B&ndash;27B quantized models on battery in short
              bursts. Soldered RAM limits upgrades; 70B models won't fit.
            </td>
          </tr>
          <tr>
            <td class="tier-head-cell" data-label="Tier">
              <strong>Tier 3</strong><br>Heavy <code>local</code>
            </td>
            <td data-label="Hardware">
              Mac Studio (64&ndash;128 GB+) or <strong>NVIDIA DGX Spark</strong> (GB10, 128 GB)
            </td>
            <td class="col-watts" data-label="Idle">15&ndash;45 W</td>
            <td class="col-watts" data-label="Load">140&ndash;240 W</td>
            <td data-label="Tradeoffs">
              Runs 30B&ndash;70B+ and large MoE/vision checkpoints locally, but expensive
              (~$3k&ndash;$4k+ class) and drains a 1 kWh battery in ~4&ndash;6 h under load
              unless idle-suspended.
            </td>
          </tr>
          <tr>
            <td class="tier-head-cell" data-label="Tier">
              <strong>Backup Power</strong><br><code>UPS + Solar</code>
            </td>
            <td data-label="Hardware">
              Compact LiFePO4 UPS + 1&ndash;2 kWh LiFePO4 station + 100&ndash;200 W solar
            </td>
            <td class="col-watts" data-label="Idle">1&ndash;3 W DC<br>10&ndash;25 W AC tare</td>
            <td class="col-watts" data-label="Load">15&ndash;2,000 W</td>
            <td data-label="Tradeoffs">
              Leaving an AC inverter ON burns 10&ndash;25 W even at zero load; power
              mini-PCs/routers over DC/USB-C whenever possible and respect the 32&deg;F (0&deg;C)
              LiFePO4 charge cutoff.
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>

    </div>
  </details>
  </main>

  <footer class="site-ftr">
    Stormlamp Hardware &amp; Gear Guide &middot;
    <a href="{link("")}">{"Library" if site.href("") == "/emergency" else "Home"}</a> &middot;
    <a href="{link("binder/")}">Print Cards</a> &middot;
    <a href="{link("prep/")}">Supply Planner</a> &middot;
    <a href="{link("calc/")}">Calculators</a> &middot;
    {site.footer_end}
  </footer>
</div>
<script>{_GEAR_JS}</script>
</body>
</html>
"""
