"""Public static site generator (`_site/`) for Stormlamp.

Outputs:
  _site/index.html        — Home page: what to expect, your situation, the two plans, the tools
  _site/stay/index.html   — Stay plan, from plans/plans.toml
  _site/leave/index.html  — Leave plan, from plans/plans.toml
  _site/binder/index.html — Built strictly from tracked binder/cards.toml (never custom_cards.toml)
  _site/prep/index.html   — Public Supply Planner with collapsed inline gear drawers
  _site/calc/index.html   — Public Emergency Calculators with upstream manifest.toml source links
  _site/gear/index.html        — Hardware & Gear Guide: gear/gear.toml plus site/gear_catalog.toml
  _site/stormlamp-offline.zip  — Standalone offline bundle (both plans, cards, planner, calculators)
  _site/favicon.svg            — Inline Stormlamp SVG favicon
  _site/.nojekyll              — GitHub Pages marker
  _site/_headers               — Cloudflare Pages / Netlify security headers with matching CSP hashes
"""

from __future__ import annotations

import base64
import datetime as dt
import html
import re
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from stormlamp.binder import lint_binder_cards, render_interactive_binder_html
from stormlamp.calc_ui import render_calculators_page
from stormlamp.manifest import load_binder_modules_and_cards
from stormlamp.prep_ui import render_prep_planner_page
from stormlamp.ui_theme import STORMLAMP_FAVICON_SVG
from stormlamp_site.catalog import (
    AffiliateConfig,
    LintResult,
    load_gear_catalog,
    resolve_catalog_for_surface,
)
from stormlamp_site.plans import (
    load_plans,
    render_home_page,
    render_leave_page,
    render_stay_page,
)
from stormlamp_site.sources import (
    SourceResolver,
    build_prep_go_bag_sources_html,
    build_public_calc_reference_bars,
    build_public_prep_reference_bars,
    normalize_base_path,
)
from stormlamp_site.templates import (
    PUBLIC_PREP_EXTRA_CSS,
    inject_csp_and_security_meta,
    render_gear_guide_page,
    render_offline_download_link,
    render_offline_header,
    render_offline_nav_links,
    render_public_binder_footer,
    render_public_header,
    render_public_nav_links,
    render_public_prep_body_end_html,
)

_SITE_HEADER_RE = re.compile(
    r'<header class="site-hdr screen-only">.*?</header>',
    re.DOTALL,
)


@dataclass(frozen=True, slots=True)
class BuildReport:
    output_dir: Path
    base_path: str
    pages_written: tuple[str, ...]
    catalog_lint: LintResult
    prep_paid_links: bool
    gear_paid_links: bool
    stale_degraded_prep: tuple[str, ...]
    stale_degraded_gear: tuple[str, ...]


def _render_binder_with_header(
    repo_root: Path, *, header_html: str, footer_html: str = ""
) -> str:
    """Render tracked `binder/cards.toml` with a custom header and CSP-clean print button."""
    binder_dir = repo_root / "binder"
    # Explicitly pass custom_binder_dir=None so private $CORPUS_ROOT/binder/custom_cards.toml
    # can NEVER leak into the public static build.
    modules, cards = load_binder_modules_and_cards(binder_dir, custom_binder_dir=None)
    issues = lint_binder_cards(cards)
    if issues:
        raise ValueError("Binder lint failed:\n" + "\n".join(issues))

    raw_html = render_interactive_binder_html(modules, cards)

    replaced, count = _SITE_HEADER_RE.subn(header_html, raw_html, count=1)
    if count != 1:
        raise RuntimeError("Failed to replace binder site header for public static build")

    # Wire print button via addEventListener inside the inline script so strict hash-based
    # CSP works without 'unsafe-inline' or inline onclick attributes.
    anchor = "\n  syncCardsFromUI();\n})();"
    if anchor not in replaced:
        raise RuntimeError("Expected top-level syncCardsFromUI() anchor in binder inline script")
    print_wire = (
        "\n  const printBtn = document.getElementById('btn-print-binder');\n"
        "  if (printBtn) printBtn.addEventListener('click', function() { window.print(); });\n\n"
        "  syncCardsFromUI();\n})();"
    )
    replaced = replaced.replace(anchor, print_wire, 1)

    if footer_html:
        main_end = "\n  </main>\n"
        if replaced.count(main_end) != 1:
            raise RuntimeError("Expected exactly one </main> in binder HTML for the public footer")
        replaced = replaced.replace(main_end, f"{main_end}\n  {footer_html}\n", 1)

    if 'onclick="' in replaced:
        raise RuntimeError("Public binder HTML still contains an inline onclick attribute")
    return replaced


def _render_public_binder_html(repo_root: Path, *, base_path: str) -> str:
    """Render public `/binder/` strictly from tracked `binder/cards.toml` with CSP-clean print."""
    public_hdr = render_public_header(
        title="Printable Emergency Cards",
        subtitle=(
            "Pick the modules that fit your household, optionally pre-fill local numbers "
            "and shutoffs, and print on any monochrome printer."
        ),
        active="binder",
        base_path=base_path,
        right_html=(
            '<button type="button" id="btn-print-binder" class="btn primary print-btn">'
            "Print / Save PDF</button>"
        ),
        extra_class="screen-only",
    )
    return _render_binder_with_header(
        repo_root,
        header_html=public_hdr,
        footer_html=render_public_binder_footer(base_path=base_path),
    )


_OFFLINE_README_TXT = """Stormlamp Offline Bundle
========================

Open any of these files directly in your browser (no internet required):

  - stay.html            Our stay plan: fill it out, then print it
  - leave.html           Our leave plan: when we'll go, where, and how
  - cards.html           24 printable emergency cards (print before an outage)
  - supply-planner.html  Household water, food, medical, outage & evacuation checklist
  - calculators.html     EPA bleach, WHO ORS, mg/kg dosing, USDA canning, battery & units

Everything runs locally in your browser with zero external requests.
Sources on the plans are listed by name and web address, to look up when you're online.
"""


def _write_offline_zip_bundle(repo_root: Path, zip_path: Path) -> None:
    """Build deterministic `stormlamp-offline.zip`: the two plans and 3 tools, as standalone HTML."""
    icon_b64 = base64.b64encode(STORMLAMP_FAVICON_SVG.encode("utf-8")).decode("ascii")
    inline_icon = f"data:image/svg+xml;base64,{icon_b64}"
    plans = load_plans(repo_root / "plans" / "plans.toml")

    # 1. cards.html
    cards_hdr = render_offline_header(
        title="Printable Emergency Cards",
        subtitle=(
            "Pick the modules that fit your household, optionally pre-fill local numbers "
            "and shutoffs, and print on any monochrome printer."
        ),
        active="binder",
        right_html=(
            '<button type="button" id="btn-print-binder" class="btn primary print-btn">'
            "Print / Save PDF</button>"
        ),
        extra_class="screen-only",
    )
    cards_raw = _render_binder_with_header(repo_root, header_html=cards_hdr)
    cards_html, _ = inject_csp_and_security_meta(
        cards_raw,
        base_path="/",
        description="Stormlamp printable emergency cards (offline bundle).",
        favicon_href=inline_icon,
    )

    # 2. supply-planner.html (strictly link-free buying specs, zero merchant URLs)
    offline_prep_refs = {
        "evac": build_prep_go_bag_sources_html(plans, offline=True),
        "water": (
            '<a href="calculators.html#water">Water Chlorination Calculator</a> &middot; '
            '<a href="cards.html">Printable Emergency Cards</a>'
        ),
        "food": '<a href="calculators.html#canning">USDA Pressure Canning Calculator</a>',
        "health": (
            '<a href="calculators.html#ors">ORS Rehydration Calculator</a> &middot; '
            '<a href="calculators.html#dosing">mg/kg Dosing Calculator</a> &middot; '
            '<a href="cards.html">Printable Emergency Cards</a>'
        ),
        "power": (
            '<a href="calculators.html#power">Battery &amp; Solar Calculator</a> &middot; '
            '<a href="cards.html">Printable Prep Cards</a>'
        ),
    }
    prep_raw = render_prep_planner_page(
        nav_html=render_offline_nav_links(active="prep"),
        reference_bars=offline_prep_refs,
        export_hint=(
            "Works 100% offline. Copy or print your checklist anytime. “Copy for AI "
            "Assistant” copies a ready-made request you can paste into an AI chat later."
        ),
    )
    prep_html, _ = inject_csp_and_security_meta(
        prep_raw,
        base_path="/",
        description="Stormlamp offline household supply planner.",
        favicon_href=inline_icon,
    )

    # 3. calculators.html
    calc_hdr = render_offline_header(
        title="Emergency Calculators",
        subtitle=(
            "Offline water disinfection, oral rehydration, weight-based dosing, "
            "pressure canning, battery runtime, and unit conversion."
        ),
        active="calc",
    )
    offline_calc_refs = {
        "water": (
            '<a class="ref-link" href="cards.html">Printable Prep Cards (Card B1)</a> &middot; '
            '<span class="ref-note">EPA Emergency Disinfection of Drinking Water table.</span>'
        ),
        "ors": (
            '<a class="ref-link" href="cards.html">Printable Prep Cards (Card B1)</a> &middot; '
            '<span class="ref-note">WHO reduced-osmolarity homemade ORS formula.</span>'
        ),
        "dosing": (
            '<span class="ref-note">'
            "Weight-based mg/kg arithmetic helper &mdash; verify dose range against your "
            "drug label or medical reference."
            "</span>"
        ),
        "canning": (
            '<span class="ref-note">'
            "USDA Complete Guide to Home Canning altitude PSI adjustments &amp; botulism safety boil."
            "</span>"
        ),
        "power": (
            '<a class="ref-link" href="cards.html">Printable Prep Cards (Card O1)</a> &middot; '
            '<span class="ref-note">'
            "Based on standard battery math &mdash; verify against your battery and inverter manuals."
            "</span>"
        ),
    }
    calc_raw = render_calculators_page(
        header_html=calc_hdr,
        reference_bars=offline_calc_refs,
        noscript_html=(
            'Static reference tables remain available in <a href="cards.html">Print Cards</a> '
            'and <a href="supply-planner.html">Household Supply Planner</a>.'
        ),
        footer_html=(
            'Stormlamp Offline Calculators &middot; <a href="cards.html" '
            'style="color:var(--accent);text-decoration:none;font-weight:600;">Print Cards</a>'
        ),
    )
    calc_html, _ = inject_csp_and_security_meta(
        calc_raw,
        base_path="/",
        description="Stormlamp offline emergency calculators.",
        favicon_href=inline_icon,
    )

    # 4. stay.html and leave.html
    stay_html, _ = inject_csp_and_security_meta(
        render_stay_page(plans, offline=True),
        base_path="/",
        description="Stormlamp stay plan (offline copy).",
        favicon_href=inline_icon,
    )
    leave_html, _ = inject_csp_and_security_meta(
        render_leave_page(plans, offline=True),
        base_path="/",
        description="Stormlamp leave plan (offline copy).",
        favicon_href=inline_icon,
    )

    # Guard: offline bundle HTML files must have zero dead /emergency/ or external http(s) hrefs
    external_or_dead_href_re = re.compile(r'href\s*=\s*["\'](?:https?:|/emergency)', re.IGNORECASE)
    offline_pages = {
        "stormlamp-offline/stay.html": stay_html,
        "stormlamp-offline/leave.html": leave_html,
        "stormlamp-offline/cards.html": cards_html,
        "stormlamp-offline/supply-planner.html": prep_html,
        "stormlamp-offline/calculators.html": calc_html,
    }
    for name, content in offline_pages.items():
        if external_or_dead_href_re.search(content):
            raise RuntimeError(f"Offline bundle {name} contains an external or /emergency href")

    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for arcname, text in [
            ("stormlamp-offline/README.txt", _OFFLINE_README_TXT),
            *offline_pages.items(),
        ]:
            info = zipfile.ZipInfo(arcname, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, text.encode("utf-8"))


def _render_cloudflare_headers(route_csps: dict[str, str]) -> str:
    """Generate Cloudflare Pages / Netlify `_headers` with per-route strict CSP."""
    blocks: list[str] = [
        "# Stormlamp Public Static Site Security Headers (Cloudflare Pages / Netlify)",
        "/*",
        "  Referrer-Policy: strict-origin-when-cross-origin",
        "  X-Content-Type-Options: nosniff",
        "  X-Frame-Options: DENY",
        "  Permissions-Policy: camera=(), microphone=(), geolocation=(), interest-cohort=()",
        "",
    ]
    for route, csp in route_csps.items():
        blocks.append(route)
        blocks.append(f"  Content-Security-Policy: {csp}")
        blocks.append("")
    return "\n".join(blocks)


def build_public_site(
    *,
    repo_root: Path,
    output_dir: Path,
    base_path: str = "/",
    env: Mapping[str, str] | None = None,
    today: dt.date | None = None,
    catalog_path: Path | None = None,
) -> BuildReport:
    """Build the complete static Stormlamp public web suite into `output_dir`."""
    norm_base = normalize_base_path(base_path)
    cat_file = catalog_path if catalog_path is not None else (repo_root / "site" / "gear_catalog.toml")
    catalog, lint = load_gear_catalog(
        cat_file,
        specs_path=repo_root / "gear" / "gear.toml",
        today=today,
        strict_freshness=False,
    )
    affiliate = AffiliateConfig.from_env(env)
    resolver = SourceResolver(repo_root / "manifest.toml", base_path=norm_base)

    prep_resolved = resolve_catalog_for_surface(
        catalog, surface="prep", affiliate=affiliate, today=today
    )
    gear_resolved = resolve_catalog_for_surface(
        catalog, surface="gear", affiliate=affiliate, today=today
    )

    # 1. Home page (/), and the stay and leave plans (/stay/, /leave/)
    plans = load_plans(repo_root / "plans" / "plans.toml")
    landing_html, landing_csp = inject_csp_and_security_meta(
        render_home_page(plans, base_path=norm_base),
        base_path=norm_base,
        description=(
            "Prepare your household for months without power, water, or stores: a plan to stay, "
            "a plan to leave, a supply planner, and printable cards."
        ),
    )
    stay_html, stay_csp = inject_csp_and_security_meta(
        render_stay_page(plans, base_path=norm_base),
        base_path=norm_base,
        description="Make your household's plan to stay home through weeks or months without services.",
    )
    leave_html, leave_csp = inject_csp_and_security_meta(
        render_leave_page(plans, base_path=norm_base),
        base_path=norm_base,
        description="Make your household's plan to leave: when you'll go, where, and how.",
    )

    # 2. Public Binder (/binder/) — tracked binder/cards.toml only
    binder_raw = _render_public_binder_html(repo_root, base_path=norm_base)
    binder_html, binder_csp = inject_csp_and_security_meta(
        binder_raw,
        base_path=norm_base,
        description=(
            "Stormlamp printable emergency cards: 24 pure black-and-white household cards "
            "with presets and browser pre-fill."
        ),
    )

    # 3. Public Prep Planner (/prep/)
    prep_raw = render_prep_planner_page(
        nav_html=render_public_nav_links(active="prep", base_path=norm_base),
        reference_bars={
            **build_public_prep_reference_bars(resolver),
            "evac": build_prep_go_bag_sources_html(plans),
        },
        extra_css=PUBLIC_PREP_EXTRA_CSS,
        extra_body_end_html=render_public_prep_body_end_html(prep_resolved, base_path=norm_base),
        export_hint=(
            "“Copy for AI Assistant” copies a ready-made request you can paste into "
            "Stormlamp or any AI assistant to tailor this list for dietary preferences, "
            "allergies, budget, or specific stores. Stays on your device until pasted."
        ),
    )
    prep_html, prep_csp = inject_csp_and_security_meta(
        prep_raw,
        base_path=norm_base,
        description=(
            "Uncapped offline household water, food, sanitation, health, and outage supply "
            "planner with optional buying specs for durable gear."
        ),
    )

    # 4. Public Calculators (/calc/)
    calc_hdr = render_public_header(
        title="Emergency Calculators",
        subtitle=(
            "Offline water disinfection, oral rehydration, weight-based dosing, "
            "pressure canning, battery runtime, and unit conversion."
        ),
        active="calc",
        base_path=norm_base,
    )
    calc_noscript = (
        "Static reference tables remain available in "
        f'<a href="{html.escape(norm_base + "binder/", quote=True)}">Print Cards</a> '
        f'and <a href="{html.escape(norm_base + "prep/", quote=True)}">Household Supply Planner</a>.'
    )
    calc_footer = (
        "Stormlamp Emergency Calculators &middot; Runs locally in your browser &middot; "
        f'<a href="{html.escape(norm_base + "binder/", quote=True)}" '
        'style="color:var(--accent);text-decoration:none;font-weight:600;">Print Cards</a>'
        " &middot; "
        + render_offline_download_link(
            base_path=norm_base,
            style="color:var(--accent);text-decoration:none;font-weight:600;",
        )
    )
    calc_raw = render_calculators_page(
        header_html=calc_hdr,
        reference_bars=build_public_calc_reference_bars(resolver),
        noscript_html=calc_noscript,
        footer_html=calc_footer,
    )
    calc_html, calc_csp = inject_csp_and_security_meta(
        calc_raw,
        base_path=norm_base,
        description=(
            "Offline emergency calculators: EPA water bleach disinfection, WHO ORS, weight-based "
            "mg/kg dosing, USDA pressure canning PSI, and LiFePO4 battery autonomy."
        ),
    )

    # 5. Public Hardware & Gear Guide (/gear/)
    gear_raw = render_gear_guide_page(gear_resolved, base_path=norm_base)
    gear_html, gear_csp = inject_csp_and_security_meta(
        gear_raw,
        base_path=norm_base,
        description=(
            "Stormlamp hardware and gear guide: prep gear in buying order, backup power, and "
            "what to run the offline library on, starting with what you already own."
        ),
    )

    # Sanity guard: public static pages must never emit dead /emergency/ paths
    page_outputs: dict[str, str] = {
        "index.html": landing_html,
        "stay/index.html": stay_html,
        "leave/index.html": leave_html,
        "binder/index.html": binder_html,
        "prep/index.html": prep_html,
        "calc/index.html": calc_html,
        "gear/index.html": gear_html,
    }
    # Sanity guard: public static pages must never emit dead <a href="/emergency..."> links
    dead_href_re = re.compile(r'href\s*=\s*["\']/emergency', re.IGNORECASE)
    for rel_path, content in page_outputs.items():
        if dead_href_re.search(content):
            raise RuntimeError(f"Dead self-hosted /emergency link leaked into public {rel_path}")

    # Write static files
    output_dir.mkdir(parents=True, exist_ok=True)
    for rel_path, content in page_outputs.items():
        dest = output_dir / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")

    (output_dir / "favicon.svg").write_text(STORMLAMP_FAVICON_SVG, encoding="utf-8")
    (output_dir / ".nojekyll").write_text("", encoding="utf-8")
    _write_offline_zip_bundle(repo_root, output_dir / "stormlamp-offline.zip")

    route_csps = {
        "/": landing_csp,
        "/index.html": landing_csp,
        "/stay/*": stay_csp,
        "/leave/*": leave_csp,
        "/binder/*": binder_csp,
        "/prep/*": prep_csp,
        "/calc/*": calc_csp,
        "/gear/*": gear_csp,
    }
    (output_dir / "_headers").write_text(_render_cloudflare_headers(route_csps), encoding="utf-8")

    return BuildReport(
        output_dir=output_dir,
        base_path=norm_base,
        pages_written=tuple(page_outputs.keys()),
        catalog_lint=lint,
        prep_paid_links=prep_resolved.has_paid_links,
        gear_paid_links=gear_resolved.has_paid_links,
        stale_degraded_prep=prep_resolved.stale_degraded_picks,
        stale_degraded_gear=gear_resolved.stale_degraded_picks,
    )
