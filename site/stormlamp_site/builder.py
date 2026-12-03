"""Public static site generator (`_site/`) for Stormlamp.

Outputs:
  _site/index.html        — Landing page with prominent 1-click entry to 0-watt cards
  _site/binder/index.html — Built strictly from tracked binder/cards.toml (never custom_cards.toml)
  _site/prep/index.html   — Public Supply Planner with collapsed inline gear drawers
  _site/calc/index.html   — Public Emergency Calculators with upstream manifest.toml source links
  _site/gear/index.html   — Hardware & Gear Guide driven by site/gear_catalog.toml
  _site/favicon.svg       — Inline Stormlamp SVG favicon
  _site/.nojekyll         — GitHub Pages marker
  _site/_headers          — Cloudflare Pages / Netlify security headers with matching CSP hashes
"""

from __future__ import annotations

import datetime as dt
import html
import re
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
from stormlamp_site.sources import (
    SourceResolver,
    build_public_calc_reference_bars,
    build_public_prep_reference_bars,
    normalize_base_path,
)
from stormlamp_site.templates import (
    PUBLIC_PREP_EXTRA_CSS,
    inject_csp_and_security_meta,
    render_gear_guide_page,
    render_landing_page,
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


def _render_public_binder_html(repo_root: Path, *, base_path: str) -> str:
    """Render public `/binder/` strictly from tracked `binder/cards.toml` with CSP-clean print."""
    binder_dir = repo_root / "binder"
    # Explicitly pass custom_binder_dir=None so private $CORPUS_ROOT/binder/custom_cards.toml
    # can NEVER leak into the public static build.
    modules, cards = load_binder_modules_and_cards(binder_dir, custom_binder_dir=None)
    issues = lint_binder_cards(cards)
    if issues:
        raise ValueError("Binder lint failed:\n" + "\n".join(issues))

    raw_html = render_interactive_binder_html(modules, cards)

    public_hdr = render_public_header(
        title="Stormlamp Zero-Watt Printable Prep Cards",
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
    replaced, count = _SITE_HEADER_RE.subn(public_hdr, raw_html, count=1)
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

    if 'onclick="' in replaced:
        raise RuntimeError("Public binder HTML still contains an inline onclick attribute")
    return replaced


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
    catalog, lint = load_gear_catalog(cat_file, today=today, strict_freshness=False)
    affiliate = AffiliateConfig.from_env(env)
    resolver = SourceResolver(repo_root / "manifest.toml", base_path=norm_base)

    prep_resolved = resolve_catalog_for_surface(
        catalog, surface="prep", affiliate=affiliate, today=today
    )
    gear_resolved = resolve_catalog_for_surface(
        catalog, surface="gear", affiliate=affiliate, today=today
    )

    # 1. Landing page (/)
    landing_raw = render_landing_page(base_path=norm_base)
    landing_html, landing_csp = inject_csp_and_security_meta(
        landing_raw,
        base_path=norm_base,
        description=(
            "Stormlamp offline emergency tools: 0-watt printable prep cards, household supply "
            "planner, deterministic calculators, and hardware guide."
        ),
    )

    # 2. Public Binder (/binder/) — tracked binder/cards.toml only
    binder_raw = _render_public_binder_html(repo_root, base_path=norm_base)
    binder_html, binder_csp = inject_csp_and_security_meta(
        binder_raw,
        base_path=norm_base,
        description=(
            "Stormlamp 0-watt printable emergency cards: 23 pure black-and-white household cards "
            "with presets and browser pre-fill."
        ),
    )

    # 3. Public Prep Planner (/prep/)
    prep_raw = render_prep_planner_page(
        nav_html=render_public_nav_links(active="prep", base_path=norm_base),
        reference_bars=build_public_prep_reference_bars(resolver),
        extra_css=PUBLIC_PREP_EXTRA_CSS,
        extra_body_end_html=render_public_prep_body_end_html(prep_resolved, base_path=norm_base),
        export_hint=(
            "Paste the chat prompt into Stormlamp or any AI assistant to tailor this list for "
            "dietary preferences, allergies, budget, or specific stores. Stays on your device until pasted."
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
        f'<a href="{html.escape(norm_base + "binder/", quote=True)}">0-Watt Printable Prep Cards</a> '
        f'and <a href="{html.escape(norm_base + "prep/", quote=True)}">Household Supply Planner</a>.'
    )
    calc_footer = (
        "Stormlamp Emergency Calculators &middot; Runs locally in your browser offline &middot; "
        f'<a href="{html.escape(norm_base + "binder/", quote=True)}" '
        'style="color:var(--accent);text-decoration:none;font-weight:600;">0-Watt Cards</a>'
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
            "Watts-first Stormlamp self-hosting hardware guide (Pi 5/N100 to Mac Mini & DGX Spark), "
            "LiFePO4 UPS/solar sizing, and durable emergency prep gear specs."
        ),
    )

    # Sanity guard: public static pages must never emit dead /emergency/ paths
    page_outputs: dict[str, str] = {
        "index.html": landing_html,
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

    route_csps = {
        "/": landing_csp,
        "/index.html": landing_csp,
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
