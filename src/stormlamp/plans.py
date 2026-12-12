"""The planning pages: what to expect, the stay plan, and the leave plan.

Plan content lives in `plans/plans.toml`. The same pages are drawn for the hosted
site, its offline .zip, and the self-hosted app; a `PlanSite` says where a copy
runs, so where its links point and what frames each page. The pages are static
HTML with one inline script each: answers, ticks, and the household's situation
are kept in the browser's localStorage and never leave the device.
"""

from __future__ import annotations

import html
import json
import re
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from stormlamp.ui_theme import BASE_THEME_CSS, render_site_header

# Answers to "Your situation". Keys are stored in the browser and used in
# plans.toml `show_if`.
SITUATION_QUESTIONS: tuple[tuple[str, str, bool, tuple[tuple[str, str], ...]], ...] = (
    (
        "weather",
        "1. Your weather (pick any)",
        True,
        (("cold", "Cold winters"), ("hot", "Hot summers"), ("mild", "Neither gets extreme")),
    ),
    (
        "home",
        "2. Your home",
        False,
        (("house", "House"), ("apartment", "Low-rise apartment"), ("highrise", "High-rise (floor 5+)")),
    ),
    (
        "travel",
        "3. Could you leave?",
        False,
        (
            ("car_place", "Car and somewhere to go"),
            ("car_noplace", "Car, nowhere yet"),
            ("no_car", "No car"),
        ),
    ),
    (
        "household",
        "4. Who's at home (pick any)",
        True,
        (
            ("children", "Children"),
            ("baby", "A baby on the way"),
            ("pets", "Pets"),
            ("medical", "Someone on daily medicine or a medical device"),
            ("frail", "Someone frail or elderly"),
        ),
    ),
)

SITUATION_LABELS: dict[str, str] = {
    key: label for _q, _t, _m, opts in SITUATION_QUESTIONS for key, label in opts
}

_FIGURE_RE = re.compile(r"\d")
_ASSETS = Path(__file__).resolve().parent / "static" / "plans"


def _asset(name: str) -> str:
    return (_ASSETS / name).read_text(encoding="utf-8")


def _split_sit_keys(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [k.strip() for k in raw.split(",") if k.strip()]


def _picked_tag(show_if: str | None) -> str:
    keys = _split_sit_keys(show_if)
    if not keys:
        return ""
    return "You picked " + " or ".join(SITUATION_LABELS[k].lower() for k in keys)


def load_plans(path: Path) -> dict[str, Any]:
    """Load `plans.toml` and check every `show_if` / `hide_if` names a known situation answer."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    for item in iter_plan_items(data):
        for attr in ("show_if", "hide_if"):
            for key in _split_sit_keys(item.get(attr)):
                if key not in SITUATION_LABELS:
                    raise ValueError(f"plans.toml: unknown {attr} {key!r} on {item.get('id')!r}")
    return data


def iter_plan_items(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Every item, trigger, and household section in both plans (for checks and tests)."""
    out: list[dict[str, Any]] = []
    stay = data["stay"]
    for part in stay["parts"]:
        out.extend(part["items"])
    for sec in stay.get("household", []):
        out.append(sec)
        out.extend(sec["items"])
    leave = data["leave"]
    out.extend(leave["when"]["triggers"])
    out.extend(leave["how"]["items"])
    for sec in leave.get("household", []):
        out.append(sec)
        out.extend(sec["items"])
    return out


def texts_needing_sources(data: dict[str, Any]) -> list[tuple[str, str, list[dict[str, str]]]]:
    """(name, text, sources) for every evidence text that states a figure."""
    out: list[tuple[str, str, list[dict[str, str]]]] = []
    stay, leave = data["stay"], data["leave"]
    out.append(("stay.note", stay["note"], stay.get("note_sources", [])))
    for part in stay["parts"]:
        if "intro_sources" in part:
            out.append((f"stay.{part['id']}.intro", part["intro"], part["intro_sources"]))
    out.append(("stay.never", stay["never"]["why"], stay["never"].get("sources", [])))
    out.append(("leave.warn", leave["warn"], leave.get("warn_sources", [])))
    if "stay_put" in leave:
        out.append(("leave.stay_put", leave["stay_put"]["text"], leave["stay_put"].get("sources", [])))
    if "intro_sources" in leave["when"]:
        out.append(("leave.when.intro", leave["when"]["intro"], leave["when"]["intro_sources"]))
    out.append(
        ("leave.where.evidence", leave["where"]["evidence"], leave["where"].get("evidence_sources", []))
    )
    for item in iter_plan_items(data):
        if "why" in item:
            out.append((item["id"], item["why"], item.get("sources", [])))
    out.extend(part_note_claims(data))
    return [row for row in out if _FIGURE_RE.search(row[1])] + home_blocks(data)


def part_note_claims(data: dict[str, Any]) -> list[tuple[str, str, list[dict[str, str]]]]:
    """(name, text, sources) for each claim in a stay part's closing note."""
    out: list[tuple[str, str, list[dict[str, str]]]] = []
    for part in data["stay"]["parts"]:
        for n, claim in enumerate(part.get("note", {}).get("claims", []), start=1):
            out.append((f"stay.{part['id']}.note.{n}", claim["text"], claim.get("sources", [])))
    return out


def home_blocks(data: dict[str, Any]) -> list[tuple[str, str, list[dict[str, str]]]]:
    """(name, text, sources) for the heat note and each "What to expect" line; every one needs sources."""
    home = data["home"]
    out = [("home.heat", home["heat"]["text"], home["heat"].get("sources", []))]
    for col in home["expect"]:
        for n, line in enumerate(col["lines"], start=1):
            out.append((f"home.expect.{col['heading']}.{n}", line["text"], line.get("sources", [])))
    for part in home["kills"]:
        out.append((f"home.kills.{part['text']}", part["text"], part.get("sources", [])))
    return out


# ---------------------------------------------------------------------------
# Shared pieces
# ---------------------------------------------------------------------------

_e = html.escape


@dataclass(frozen=True)
class PlanSite:
    """Where a copy of the pages runs: where its links point and what frames each page."""

    # Draws the page header: header(title=..., subtitle=..., active=...), and for a page
    # with a button beside its title, right_html=... as well.
    header: Callable[..., str]
    # Links are `base` + path, unless `pages` gives each page a fixed address.
    base: str = "/"
    pages: Mapping[str, str] | None = None
    # Show a link to another website as its name and address, for copies read without internet.
    plain_sources: bool = False
    # The page with the situation questions. None: each plan page carries the questions itself.
    questions_href: str | None = None
    # A link to the offline download, where there is one.
    download_html: str = ""
    # The last entry of the footer.
    footer_end: str = ""

    def has(self, path: str) -> bool:
        return self.pages is None or path in self.pages

    def href(self, path: str) -> str:
        if path.startswith(("http://", "https://", "#")):
            return path
        if self.pages is None:
            return self.base + path
        page, _, frag = path.partition("#")
        if page not in self.pages:
            raise ValueError(f"No page for link {path!r} in this copy; add it to its `pages`")
        return self.pages[page] + ("#" + frag if frag else "")

    def ext(self, label: str, url: str, *, cls: str = "") -> str:
        """A link to another website, or its name and address as text to look up later."""
        if self.plain_sources:
            bare = re.sub(r"^https?://(www\.)?", "", url)
            return f'<span class="ref">{_e(label)} <span class="url">{_e(bare)}</span></span>'
        cls_attr = f' class="{cls}"' if cls else ""
        return f'<a{cls_attr} href="{_e(url, quote=True)}" target="_blank" rel="noopener">{_e(label)}</a>'


class _Notes:
    """Numbered source notes, for a block that cites four or more sources (AGENTS.md).

    `mark()` returns the superscript for one claim; `list_html()` the folded, numbered list.
    """

    def __init__(self, site: PlanSite, prefix: str) -> None:
        self.site = site
        self.prefix = prefix
        self.order: list[dict[str, str]] = []
        self.number: dict[str, int] = {}
        self.backrefs: dict[int, list[str]] = {}
        self.claims = 0

    def mark(self, sources: list[dict[str, str]]) -> str:
        self.claims += 1
        ref = f"{self.prefix}-ref-{self.claims}"
        links: list[str] = []
        for src in sources:
            if src["url"] not in self.number:
                self.order.append(src)
                self.number[src["url"]] = len(self.order)
            n = self.number[src["url"]]
            self.backrefs.setdefault(n, []).append(ref)
            links.append(f'<a href="#{self.prefix}-src-{n}" aria-label="Source {n}">{n}</a>')
        return f'<sup class="fn" id="{ref}">' + ",".join(links) + "</sup>"

    def attach(self, text: str, sources: list[dict[str, str]]) -> str:
        """Escaped `text` with its note, kept on one line with the last word."""
        head, _, last = text.rpartition(" ")
        lead = f"{_e(head)} " if head else ""
        return f'{lead}<span class="nw">{_e(last)}{self.mark(sources)}</span>'

    def list_html(self) -> str:
        items = "".join(
            f'<li id="{self.prefix}-src-{n}">{self.site.ext(src["label"], src["url"])}'
            + "".join(
                f' <a class="back" href="#{ref}" aria-label="Back to the text">&#8617;</a>'
                for ref in self.backrefs[n]
            )
            + "</li>"
            for n, src in enumerate(self.order, start=1)
        )
        return (
            f'<details class="srclist" id="{self.prefix}-sources">'
            f"<summary>Sources ({len(self.order)})</summary><ol>{items}</ol></details>"
        )


def _sources_html(
    site: PlanSite, sources: list[dict[str, str]], links: list[dict[str, str]] | None = None
) -> str:
    """Tool links on their own line, then the "Sources:" line, so a tool never reads as a source."""
    extra = [
        site.ext(ln["text"], ln["href"], cls="tool-link")
        if ln["href"].startswith(("http://", "https://"))
        else f'<a class="tool-link" href="{_e(site.href(ln["href"]), quote=True)}">{_e(ln["text"])}</a>'
        for ln in (links or [])
    ]
    tools = f'<p class="src tools">{" &middot; ".join(extra)}</p>' if extra else ""
    parts = [site.ext(src["label"], src["url"]) for src in sources]
    cited = f'<p class="src">Sources: {" &middot; ".join(parts)}</p>' if parts else ""
    return tools + cited


def _field_html(field: dict[str, str]) -> str:
    fid = _e(field["id"], quote=True)
    return (
        f'<div class="fld"><label for="f-{fid}">{_e(field["label"])}</label>'
        f'<input id="f-{fid}" type="text" data-f="{fid}" autocomplete="off" '
        f'placeholder="{_e(field.get("placeholder", ""), quote=True)}">'
        f'<span class="pv" data-pv="{fid}">Not decided</span></div>'
    )


def _agree_html(agree: dict[str, str]) -> str:
    aid = _e(agree["id"], quote=True)
    return (
        f'<label class="agree"><input type="checkbox" data-k="{aid}" data-count="1">'
        f"<span>{_e(agree['text'])}</span></label>"
    )


def _show_attr(obj: dict[str, Any]) -> str:
    out = ""
    if obj.get("show_if"):
        out += f' data-show="{_e(obj["show_if"], quote=True)}"'
    if obj.get("hide_if"):
        out += f' data-hide="{_e(obj["hide_if"], quote=True)}"'
    return out


def _item_html(site: PlanSite, item: dict[str, Any], *, group_tag: str = "") -> str:
    kind = item.get("kind", "check")
    iid = _e(item["id"], quote=True)
    head = ""
    if kind == "check":
        head = (
            f'<input class="box" type="checkbox" id="k-{iid}" data-k="{iid}" data-count="1" '
            f'aria-labelledby="t-{iid}">'
        )
    tag = ""
    if kind == "habit":
        tag = '<span class="tag">Ongoing habit</span>'
    elif group_tag:
        tag = f'<span class="tag pick">{_e(group_tag)}</span>'
    title = f'<p class="t" id="t-{iid}">{_e(item["title"])}</p>'
    if kind == "check":
        title = f'<label class="t" id="t-{iid}" for="k-{iid}">{_e(item["title"])}</label>'
    target = f'<p class="act">{_e(item["target"])}</p>' if item.get("target") else ""
    why = f'<p class="w">{_e(item["why"])}</p>' if item.get("why") else ""
    fields = "".join(_field_html(f) for f in item.get("fields", []))
    agree = _agree_html(item["agree"]) if item.get("agree") else ""
    src = _sources_html(site, item.get("sources", []), item.get("links"))
    return (
        f'<div class="item {kind}" data-item="{iid}"{_show_attr(item)}>'
        f'<div class="ib">{head}</div><div class="ic">'
        f'{tag}{title}{target}{why}{src}{fields}{agree}</div></div>'
    )


def _part_note_html(site: PlanSite, part_id: str, note: dict[str, Any]) -> str:
    """A note closing a plan part. Its claims cite many sources, so each gets a numbered note."""
    notes = _Notes(site, f"{part_id}-note")
    paras: list[list[str]] = []
    for claim in note["claims"]:
        if not paras or claim.get("new_paragraph"):
            paras.append([])
        sources = claim.get("sources", [])
        paras[-1].append(notes.attach(claim["text"], sources) if sources else _e(claim["text"]))
    body = "".join(f'<p class="w">{" ".join(p)}</p>' for p in paras)
    return f'<div class="note"><p class="t">{_e(note["title"])}</p>{body}{notes.list_html()}</div>'


def situation_questions_html(plans: dict[str, Any], site: PlanSite) -> str:
    """The four situation questions, as toggle buttons that home.js saves."""
    heat = plans["home"]["heat"]
    questions: list[str] = []
    for qid, label, multi, opts in SITUATION_QUESTIONS:
        buttons = "".join(
            f'<button type="button" class="opt" data-q="{qid}" data-v="{key}" '
            f'data-multi="{1 if multi else 0}" '
            f'aria-pressed="false">{_e(text)}</button>'
            for key, text in opts
        )
        hint = ""
        if qid == "weather":
            hint = (
                '<div class="heat-note hidden-by-sit" data-sit-show="hot">'
                f'<p class="hint">{_e(heat["text"])}</p>'
                + _sources_html(site, heat["sources"])
                + "</div>"
            )
        elif qid == "household":
            hint = (
                '<p class="hint" id="pet-count-note" role="status" hidden>'
                "Your Supply Planner includes cats. Set Cats to 0 there to clear Pets.</p>"
            )
        questions.append(
            f'<div class="q" role="group" aria-label="{_e(label, quote=True)}"><p>{_e(label)}</p>'
            f'<div class="opts">{buttons}</div>{hint}</div>'
        )
    questions.append(
        '<div class="q" role="group" aria-label="5. How many of you?">'
        '<p>5. How many of you? <span class="q-sub">(sets food &amp; water totals)</span></p>'
        '<div class="cnt-row">'
        '<label class="cnt-box"><span>Adults</span>'
        '<input type="number" min="1" max="20" value="2" inputmode="numeric" data-cnt="adults">'
        "</label>"
        '<label class="cnt-box"><span>Kids</span>'
        '<input type="number" min="0" max="20" value="0" inputmode="numeric" data-cnt="children">'
        "</label>"
        '<label class="cnt-box"><span>Dogs</span>'
        '<input type="number" min="0" max="10" value="0" inputmode="numeric" data-cnt="dogs">'
        "</label>"
        "</div></div>"
    )
    return "".join(questions)


def _situation_bar(plans: dict[str, Any], site: PlanSite) -> str:
    # A copy with no page for the questions carries them on each plan page.
    if site.questions_href is None:
        change = ""
        picker = (
            '<details class="sitpick screen-only" id="sitpick"><summary>Answer the five questions</summary>'
            + situation_questions_html(plans, site)
            + '<p class="saved" id="sit-saved" role="status"></p></details>'
        )
    else:
        change = f'<a href="{_e(site.questions_href, quote=True)}#situation">Change your situation</a>'
        picker = ""
    return (
        '<div class="sitbar screen-only" id="sitbar">'
        '<span class="sit-none">'
        "Answer five questions about your household to see the parts that fit it.</span>"
        '<span class="sit-some">Shown for: <span id="sit-chips"></span></span>'
        f"{change}"
        '<button type="button" class="linkbtn" id="show-all" aria-pressed="false">'
        "Show every section</button>"
        "</div>" + picker
    )


PLAN_CSS = BASE_THEME_CSS + _asset("plan.css")


HOUSEHOLD_JS = _asset("household.js")
SUPPLIES_JS = _asset("supplies.js")
_PLAN_JS = _asset("plan.js").rstrip("\n")

_PRINT_NOTE = (
    'The printout has your answers, the date, and "Not decided" for anything you haven\'t answered.'
)


def _plan_js(site: PlanSite, *, water_example: bool) -> str:
    js = _PLAN_JS.replace("__LABELS__", json.dumps(SITUATION_LABELS, ensure_ascii=False))
    home = _HOME_JS + "\n" if site.questions_href is None else ""
    return HOUSEHOLD_JS + (SUPPLIES_JS if water_example else "") + home + js


def _page(
    *, title: str, header: str, body: str, footer: str, plan: str = "", css: str = PLAN_CSS, js: str = ""
) -> str:
    plan_attr = f' data-plan="{plan}"' if plan else ""
    script = f"<script>{js}</script>" if js else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(title)}</title>
<style>{css}</style>
</head>
<body{plan_attr}>
<div class="wrap">
  {header}
  <main>
{body}
  </main>
  {footer}
</div>
{script}
</body>
</html>
"""


def _footer(site: PlanSite) -> str:
    def a(path: str, text: str) -> str:
        return f'<a href="{_e(site.href(path), quote=True)}">{text}</a> &middot; '

    return (
        '<footer class="site-ftr">Stormlamp &middot; Runs in your browser &middot; '
        "No accounts, no tracking &middot; "
        + a("stay/", "Stay plan")
        + a("leave/", "Leave plan")
        + a("prep/", "Supply Planner")
        + a("binder/", "Print Cards")
        + f"{site.footer_end}</footer>"
    )


def _toc(title: str, entries: list[tuple[str, str]], other: tuple[str, str]) -> tuple[str, str]:
    links = "".join(
        f'<a href="#{_e(sid, quote=True)}"><span>{_e(label)}</span>'
        f'<span class="st" data-status="{_e(sid, quote=True)}"></span></a>'
        for sid, label in entries
    )
    return (
        f'<nav class="toc" aria-label="{_e(title)}"><h2>{_e(title)}</h2>{links}'
        '<button type="button" class="btn primary" data-print>Print or save your plan as PDF</button>'
        f'<a class="btn" href="{_e(other[1], quote=True)}">{_e(other[0])}</a></nav>',
        f'<details class="jump"><summary>Jump to a section</summary>{links}</details>',
    )


def _print_head(title: str) -> str:
    return (
        f'<div class="print-only print-head"><h1>{_e(title)}</h1>'
        '<p>Printed <span id="print-date"></span>. '
        '"Not decided" marks anything we haven\'t answered yet.</p></div>'
    )


# ---------------------------------------------------------------------------
# /stay/
# ---------------------------------------------------------------------------


def render_stay_page(plans: dict[str, Any], site: PlanSite) -> str:
    """Render the stay plan for one copy of the pages."""
    stay = plans["stay"]
    header = site.header(title=stay["heading"], subtitle=stay["lead"], active="stay")

    entries: list[tuple[str, str]] = [(p["id"], p["nav"]) for p in stay["parts"]]
    entries += [(f"h-{h['id']}", h["heading"]) for h in stay.get("household", [])]
    toc, jump = _toc(stay["title"], entries, ("Plan 2: Leaving →", site.href("leave/")))

    sections: list[str] = []
    for n, part in enumerate(stay["parts"], start=1):
        items_html: list[str] = []
        current_group = None
        for item in part["items"]:
            group = item.get("group")
            if group and group != current_group:
                shown = _show_attr(item) if item.get("show_if") else ""
                items_html.append(f'<p class="grp"{shown}>{_e(group)}</p>')
                current_group = group
            tag = _picked_tag(item.get("show_if"))
            items_html.append(_item_html(site, item, group_tag=tag))
        intro_src = _sources_html(site, part.get("intro_sources", []))
        link = ""
        if part.get("link"):
            href = _e(site.href(part["link"]["href"]), quote=True)
            link = (
                f'<p class="screen-only"><a class="btn" href="{href}">'
                f'{_e(part["link"]["text"])}</a></p>'
            )
        note = _part_note_html(site, part["id"], part["note"]) if part.get("note") else ""
        sections.append(
            f'<section class="part" id="{_e(part["id"], quote=True)}"><p class="eyebrow">Part {n}</p>'
            f'<h2>{_e(part["heading"])}</h2><p class="intro">{_e(part["intro"])}</p>{intro_src}'
            f'{"".join(items_html)}{note}{link}</section>'
        )
    for sec in stay.get("household", []):
        items = "".join(_item_html(site, it) for it in sec["items"])
        sections.append(
            f'<section class="part" id="h-{_e(sec["id"], quote=True)}"{_show_attr(sec)}>'
            f'<p class="eyebrow">For your household</p><h2>{_e(sec["heading"])}</h2>{items}</section>'
        )

    never = stay["never"]
    switch = stay["switch"]
    body = (
        _print_head(stay["title"])
        + f'<div class="plan-grid">{toc}<div>{jump}{_situation_bar(plans, site)}'
        + f'<div class="note"><p class="t">{_e(stay["note_title"])}</p>'
        + f'<p class="w" style="margin:0">{_e(stay["note"])}</p>'
        + _sources_html(site, stay.get("note_sources", []))
        + "</div>"
        + "".join(sections)
        + f'<div class="never"><p class="t">{_e(never["title"])}</p>'
        + f'<p class="w" style="margin:0">{_e(never["why"])}</p>'
        + _sources_html(site, never.get("sources", []))
        + "</div>"
        + f'<div class="next"><div><p class="t">{_e(switch["title"])}</p>'
        + f'<p class="w">{_e(switch["text"])}</p></div>'
        + f'<a class="btn primary" href="{_e(site.href("leave/"), quote=True)}">'
        + "Plan 2: Leaving &rarr;</a></div>"
        + '<div class="next screen-only"><div><p class="t">Print our plan</p><p class="w">'
        + _PRINT_NOTE
        + " Keep a copy with your supplies.</p></div>"
        + '<button type="button" class="btn primary" data-print>Print or save your plan as PDF</button>'
        + (f"<div>{site.download_html}</div>" if site.download_html else "")
        + "</div>"
        + "</div></div>"
    )
    return _page(
        title="Our stay plan | Stormlamp",
        header=header,
        body=body,
        footer=_footer(site),
        plan="stay",
        js=_plan_js(site, water_example=True),
    )


# ---------------------------------------------------------------------------
# /leave/
# ---------------------------------------------------------------------------


def render_leave_page(plans: dict[str, Any], site: PlanSite) -> str:
    """Render the leave plan for one copy of the pages."""
    lv = plans["leave"]
    header = site.header(title=lv["heading"], subtitle=lv["lead"], active="leave")
    entries = [("when", "1. When"), ("where", "2. Where"), ("how", "3. How")]
    entries += [(f"h-{h['id']}", h["heading"]) for h in lv.get("household", [])]
    toc, jump = _toc(lv["title"], entries, ("← Plan 1: Staying home", site.href("stay/")))

    when = lv["when"]
    templates: list[str] = []
    sugs: list[str] = []
    for trig in when["triggers"]:
        tid = _e(trig["id"], quote=True)
        if trig.get("field"):
            templates.append(f'<template id="field-{tid}">{_field_html(trig["field"])}</template>')
        sugs.append(
            f'<div class="sug" data-trigger="{tid}" data-title="{_e(trig["title"], quote=True)}">'
            f'<div><p class="t">{_e(trig["suggest"])}</p><p class="w">{_e(trig["why"])}</p>'
            f'{_sources_html(site, trig.get("sources", []))}</div>'
            f'<button type="button" class="btn small add" aria-pressed="false">Add</button></div>'
        )
    when_html = (
        '<section class="part" id="when"><p class="eyebrow">Part 1</p>'
        f'<h2>{_e(when["heading"])}</h2><p class="intro">{_e(when["intro"])}</p>'
        + _sources_html(site, when.get("intro_sources", []))
        + '<div class="box-card"><p class="k">Our triggers</p><ol class="trig" id="our-triggers"></ol>'
        f"{_agree_html(when['agree'])}</div>"
        '<div class="sug-list" id="suggested"><p class="grp">Triggers to choose from</p>'
        + "".join(sugs)
        + '<div class="sug"><div><p class="t">Something else</p>'
        '<div class="row"><input type="text" id="own-trigger" aria-label="Write your own trigger" '
        'placeholder="For example: the bridge we use is closed"></div>'
        '<p class="own-msg screen-only" id="own-trigger-msg" role="status" aria-live="polite"></p></div>'
        '<button type="button" class="btn small" id="own-trigger-add">Add</button></div></div>'
        + "".join(templates)
        + "</section>"
    )

    where = lv["where"]
    first = [
        {"id": "first_who", "label": "Who", "placeholder": "Name"},
        {"id": "first_where", "label": "Where", "placeholder": "Town, and how long it takes to get there"},
        {"id": "first_phone", "label": "Phone", "placeholder": "Plus a backup number on paper"},
        {
            "id": "first_coming",
            "label": "Who's coming (including pets)",
            "placeholder": "For example: 2 adults and 1 dog",
        },
        {"id": "first_howlong", "label": "How long we can stay", "placeholder": "For example: 3 months"},
    ]
    second = [
        {"id": "second_who", "label": "Who", "placeholder": "Name"},
        {"id": "second_where", "label": "Where", "placeholder": "In a different direction from the first"},
        {"id": "second_phone", "label": "Phone", "placeholder": "Phone number"},
    ]
    where_html = (
        '<section class="part" id="where"><p class="eyebrow">Part 2</p>'
        f'<h2>{_e(where["heading"])}</h2><p class="intro">{_e(where["intro"])}</p>'
        '<div class="box-card"><p class="k">Our first choice</p>'
        + "".join(_field_html(f) for f in first)
        + '</div><div class="box-card"><p class="k">Backup place</p>'
        + "".join(_field_html(f) for f in second)
        + '<p class="hint">In case the road, bridge, or border toward the first one is closed.</p>'
        + f'</div><p class="w intro">{_e(where["evidence"])}</p>'
        + _sources_html(site, where.get("evidence_sources", []))
        + "</section>"
    )

    how = lv["how"]
    routes_card = (
        '<div class="box-card"><p class="k">Our routes and transport</p>'
        + _field_html(
            {
                "id": "travel_how",
                "label": "How we'll travel",
                "placeholder": "For example: our car, or ride with Sam",
            }
        )
        + _field_html(
            {
                "id": "route_main",
                "label": "Main route out",
                "placeholder": "Primary highway or road toward our hosts",
            }
        )
        + _field_html(
            {
                "id": "route_backup",
                "label": "Backup route or crossing",
                "placeholder": "Surface roads, ferry landing, or bike/foot route if bridges jam",
            }
        )
        + "</div>"
    )
    how_html = (
        '<section class="part" id="how"><p class="eyebrow">Part 3</p>'
        f'<h2>{_e(how["heading"])}</h2><p class="intro">{_e(how["intro"])}</p>'
        + routes_card
        + "".join(_item_html(site, it) for it in how["items"])
        + '<div class="box-card"><p class="k">If we can\'t reach each other</p>'
        + _field_html(
            {"id": "meet_place", "label": "Where we'll meet", "placeholder": "A place everyone knows"}
        )
        + _field_html({"id": "contact_away", "label": "Out-of-area contact", "placeholder": "Name, phone"})
        + '<p class="hint">Pick someone far away. Long-distance calls and texts often get through '
        + "when local ones don't.</p>"
        + "</div></section>"
    )

    household = "".join(
        f'<section class="part" id="h-{_e(sec["id"], quote=True)}"{_show_attr(sec)}>'
        f'<p class="eyebrow">For your household</p><h2>{_e(sec["heading"])}</h2>'
        + "".join(_item_html(site, it) for it in sec["items"])
        + "</section>"
        for sec in lv.get("household", [])
    )

    stay_put_html = ""
    if lv.get("stay_put"):
        sp = lv["stay_put"]
        stay_put_html = (
            f'<div class="note" id="stay-put"><p class="t">{_e(sp["title"])}</p>'
            f'<p class="w" style="margin:0">{_e(sp["text"])}</p>'
            + _sources_html(site, sp.get("sources", []))
            + "</div>"
        )

    body = (
        _print_head(lv["title"])
        + f'<div class="plan-grid">{toc}<div>{jump}{_situation_bar(plans, site)}'
        + f'<div class="warn"><p class="t">{_e(lv["warn_title"])}</p>'
        + f'<p class="w" style="margin:0">{_e(lv["warn"])}</p>'
        + _sources_html(site, lv.get("warn_sources", []))
        + "</div>"
        + stay_put_html
        + when_html
        + where_html
        + how_html
        + household
        + '<div class="next screen-only"><div><p class="t">Print our plan</p><p class="w">'
        + _PRINT_NOTE
        + " Keep a copy in the go bag and send one to your first-choice hosts.</p></div>"
        + '<button type="button" class="btn primary" data-print>Print or save your plan as PDF</button>'
        + (f"<div>{site.download_html}</div>" if site.download_html else "")
        + "</div>"
        + "</div></div>"
    )
    return _page(
        title="Our leave plan | Stormlamp",
        header=header,
        body=body,
        footer=_footer(site),
        plan="leave",
        js=_plan_js(site, water_example=False),
    )


# ---------------------------------------------------------------------------
# Home page (/)
# ---------------------------------------------------------------------------

HOME_CSS = BASE_THEME_CSS + _asset("home.css")

_HOME_JS = _asset("home.js").rstrip("\n")


def render_home_page(
    plans: dict[str, Any],
    site: PlanSite,
    *,
    page_title: str,
    header_title: str,
    header_subtitle: str,
    self_host_html: str = "",
) -> str:
    """Render the page with the situation questions, what to expect, and the two plans.

    `self_host_html` is the hosted site's closing section about running your own copy.
    """
    home = plans["home"]
    header = site.header(title=header_title, subtitle=header_subtitle, active="home")

    def link(path: str) -> str:
        return _e(site.href(path), quote=True)

    notes = _Notes(site, "expect")
    expect_cols = "".join(
        f'<div><h3>{_e(col["heading"])}</h3><ul>'
        + "".join(f'<li>{notes.attach(line["text"], line["sources"])}</li>' for line in col["lines"])
        + "</ul></div>"
        for col in home["expect"]
    )
    parts = [notes.attach(part["text"], part["sources"]) for part in home["kills"]]
    kills = ", ".join(parts[:-1]) + ", and " + parts[-1] + "."
    gear_tile = ""
    if site.has("gear/"):
        gear_tile = (
            f'\n    <a href="{link("gear/")}"><b>Gear guide</b><span>What to buy, in order</span></a>'
        )

    body = _asset("home.html").format(
        prep=link("prep/"),
        binder=link("binder/"),
        calc=link("calc/"),
        gear_tile=gear_tile,
        stay=link("stay/"),
        leave=link("leave/"),
        questions=situation_questions_html(plans, site),
        expect_cols=expect_cols,
        kills=kills,
        expect_sources=notes.list_html(),
        self_host=self_host_html,
    )
    return _page(
        title=page_title,
        header=header,
        body=body,
        footer=_footer(site),
        css=HOME_CSS,
        js=HOUSEHOLD_JS + _HOME_JS,
    )


# ---------------------------------------------------------------------------
# The self-hosted app's copy
# ---------------------------------------------------------------------------

APP_PAGES: dict[str, str] = {
    "": "/emergency",
    "stay/": "/emergency/stay",
    "leave/": "/emergency/leave",
    "prep/": "/emergency/prep",
    "calc/": "/emergency/calc",
    "binder/": "/emergency/binder",
    "gear/": "/emergency/gear",
}

APP_PLAN_HREF = "/emergency/plan"


def app_plan_site(*, show_ai_chat: bool = True) -> PlanSite:
    """The copy served by the self-hosted app, under /emergency."""

    def header(*, title: str, subtitle: str, active: str, right_html: str = "") -> str:
        return render_site_header(
            title=title,
            subtitle=subtitle,
            active="plan" if active == "home" else active,
            right_html=right_html,
            show_ai_chat=show_ai_chat,
        )

    # Sources are links, as on the hosted site. They are the only addresses outside the box
    # on these pages, and nothing is fetched from them unless the reader follows one.
    return PlanSite(
        header=header,
        pages=APP_PAGES,
        questions_href=APP_PLAN_HREF,
        footer_end="Self-hosted copy",
    )
