"""HTML templates, CSP hash builder, public nav, prep drawer enhancer, and /gear guide.

Physically isolated under `site/` so self-hosted Stormlamp (`src/stormlamp`)
never imports or bundles merchant picks, disclosures, or affiliate code.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
from typing import Any

from stormlamp.ui_theme import BASE_THEME_CSS
from stormlamp_site.catalog import (
    AMAZON_ASSOCIATE_BOILERPLATE,
    FTC_COMMISSION_DISCLOSURE,
    FTC_COMMISSION_DISCLOSURE_PLURAL,
    ResolvedComponent,
    ResolvedItem,
    ResolvedPick,
    ResolvedSurfaceCatalog,
)
from stormlamp_site.sources import normalize_base_path

GITHUB_REPO_URL = "https://github.com/jtpittman/stormlamp"

_SCRIPT_TAG_RE = re.compile(r"<script(?:\s[^>]*)?>(.*?)</script>", re.DOTALL | re.IGNORECASE)


def compute_script_csp_hashes(html_doc: str) -> list[str]:
    """Compute `'sha256-...'` CSP source tokens for every inline `<script>` in `html_doc`."""
    hashes: list[str] = []
    for match in _SCRIPT_TAG_RE.finditer(html_doc):
        body = match.group(1)
        digest = hashlib.sha256(body.encode("utf-8")).digest()
        b64 = base64.b64encode(digest).decode("ascii")
        hashes.append(f"'sha256-{b64}'")
    return hashes


def build_csp_policy(
    script_hashes: list[str],
    *,
    include_frame_ancestors: bool = False,
) -> str:
    """Build a strict zero-CDN CSP string (omitting frame-ancestors in <meta> tags)."""
    script_src = " ".join(script_hashes) if script_hashes else "'none'"
    parts = [
        "default-src 'none'",
        "style-src 'unsafe-inline'",
        f"script-src {script_src}",
        "img-src 'self' data:",
        "font-src 'self'",
        "connect-src 'none'",
        "base-uri 'self'",
        "form-action 'none'",
    ]
    if include_frame_ancestors:
        parts.append("frame-ancestors 'none'")
    return "; ".join(parts)


def build_security_head_tags(
    *,
    base_path: str,
    csp_policy: str,
    description: str = "",
    favicon_href: str | None = None,
) -> str:
    """Render `<meta>` CSP, Referrer-Policy, favicon, and optional description tags."""
    base = normalize_base_path(base_path)
    icon_href = favicon_href if favicon_href is not None else (base + "favicon.svg")
    # Escape double quotes/angle brackets while keeping single-quoted CSP tokens ('sha256-...') legible.
    safe_csp = csp_policy.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
    lines = [
        f'<meta http-equiv="Content-Security-Policy" content="{safe_csp}">',
        '<meta name="referrer" content="strict-origin-when-cross-origin">',
        f'<link rel="icon" type="image/svg+xml" href="{html.escape(icon_href, quote=True)}">',
    ]
    if description:
        lines.append(
            f'<meta name="description" content="{html.escape(description, quote=True)}">'
        )
    return "\n".join(lines)


def inject_csp_and_security_meta(
    html_doc: str,
    *,
    base_path: str,
    description: str = "",
    favicon_href: str | None = None,
) -> tuple[str, str]:
    """Compute exact inline script hashes for `html_doc` and inject security `<meta>` tags."""
    hashes = compute_script_csp_hashes(html_doc)
    meta_csp = build_csp_policy(hashes, include_frame_ancestors=False)
    header_csp = build_csp_policy(hashes, include_frame_ancestors=True)
    tags = build_security_head_tags(
        base_path=base_path,
        csp_policy=meta_csp,
        description=description,
        favicon_href=favicon_href,
    )
    marker = '<meta name="viewport" content="width=device-width, initial-scale=1">'
    if marker in html_doc:
        updated = html_doc.replace(marker, f"{marker}\n{tags}", 1)
    else:
        updated = html_doc.replace("<head>", f"<head>\n{tags}", 1)
    return updated, header_csp


def render_public_nav_links(*, active: str, base_path: str = "/") -> str:
    """Render base-path-aware navigation links for the public static Stormlamp suite."""
    b = normalize_base_path(base_path)
    nav_entries: tuple[tuple[str, str, str], ...] = (
        ("home", b, "Home"),
        ("binder", f"{b}binder/", "Print Cards"),
        ("prep", f"{b}prep/", "Supply Planner"),
        ("calc", f"{b}calc/", "Calculators"),
        ("gear", f"{b}gear/", "Hardware & Gear"),
    )
    items: list[str] = []
    for key, href, label in nav_entries:
        if key == active:
            items.append(
                f'<a href="{html.escape(href, quote=True)}" class="active" '
                f'aria-current="page">{html.escape(label)}</a>'
            )
        else:
            items.append(
                f'<a href="{html.escape(href, quote=True)}">{html.escape(label)}</a>'
            )
    items.append(
        f'<a href="{html.escape(GITHUB_REPO_URL, quote=True)}" '
        'target="_blank" rel="noopener">Self-Host (GitHub)</a>'
    )
    return "\n      ".join(items)


def render_offline_download_link(*, base_path: str = "/", style: str = "") -> str:
    """Footer link to the offline bundle; every public page carries one."""
    b = normalize_base_path(base_path)
    style_attr = f' style="{html.escape(style, quote=True)}"' if style else ""
    return (
        f'<a href="{html.escape(b + "stormlamp-offline.zip", quote=True)}"{style_attr} download>'
        "Download offline copy (.zip)</a>"
    )


def render_public_binder_footer(*, base_path: str = "/") -> str:
    """Screen-only footer for the public cards page (never printed with the cards)."""
    link_style = "color:var(--accent);text-decoration:none;font-weight:600;"
    return (
        '<footer class="screen-only" style="max-width:880px;margin:0 auto 1.5rem;'
        'padding:0 1rem;font-size:0.8rem;color:var(--muted);text-align:center;">'
        "Use these cards with no internet: "
        f"{render_offline_download_link(base_path=base_path, style=link_style)}"
        "</footer>"
    )


def render_offline_nav_links(*, active: str) -> str:
    """Render purely local relative navigation links for the downloadable offline zip bundle."""
    entries: tuple[tuple[str, str, str], ...] = (
        ("binder", "cards.html", "Print Cards"),
        ("prep", "supply-planner.html", "Supply Planner"),
        ("calc", "calculators.html", "Calculators"),
    )
    items: list[str] = []
    for key, href, label in entries:
        if key == active:
            items.append(
                f'<a href="{html.escape(href, quote=True)}" class="active" '
                f'aria-current="page">{html.escape(label)}</a>'
            )
        else:
            items.append(
                f'<a href="{html.escape(href, quote=True)}">{html.escape(label)}</a>'
            )
    return "\n      ".join(items)


def render_offline_header(
    *,
    title: str,
    subtitle: str,
    active: str,
    right_html: str = "",
    extra_class: str = "",
) -> str:
    """Render the warm-stone Stormlamp header card for standalone offline bundle HTML files."""
    cls = f"site-hdr {extra_class}".strip()
    right_block = f"\n      {right_html}" if right_html else ""
    nav_html = render_offline_nav_links(active=active)
    return (
        f'<header class="{html.escape(cls, quote=True)}">\n'
        f'    <div class="hdr-top">\n'
        f"      <h1>{html.escape(title)}</h1>{right_block}\n"
        f"    </div>\n"
        f'    <p class="subtitle">{html.escape(subtitle)}</p>\n'
        f'    <nav class="navlinks" aria-label="Stormlamp offline navigation">\n'
        f"      {nav_html}\n"
        f"    </nav>\n"
        f"  </header>"
    )


def render_public_header(
    *,
    title: str,
    subtitle: str,
    active: str,
    base_path: str = "/",
    right_html: str = "",
    extra_class: str = "",
) -> str:
    """Render the shared warm-stone Stormlamp header card with public base-path nav."""
    cls = f"site-hdr {extra_class}".strip()
    right_block = f"\n      {right_html}" if right_html else ""
    nav_html = render_public_nav_links(active=active, base_path=base_path)
    return (
        f'<header class="{html.escape(cls, quote=True)}">\n'
        f'    <div class="hdr-top">\n'
        f"      <h1>{html.escape(title)}</h1>{right_block}\n"
        f"    </div>\n"
        f'    <p class="subtitle">{html.escape(subtitle)}</p>\n'
        f'    <nav class="navlinks" aria-label="Stormlamp public site navigation">\n'
        f"      {nav_html}\n"
        f"    </nav>\n"
        f"  </header>"
    )


# ---------------------------------------------------------------------------
# Landing Page (/)
# ---------------------------------------------------------------------------

_LANDING_CSS = (
    BASE_THEME_CSS
    + """
  .hero-panel {
    background: var(--card);
    border: 1px solid var(--line);
    border-left: 4px solid var(--brand);
    border-radius: var(--radius);
    padding: 1.15rem 1.25rem;
    margin-bottom: 0.95rem;
  }
  .hero-kicker {
    font-size: 0.75rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--brand);
    margin: 0 0 0.3rem;
  }
  .hero-title {
    margin: 0 0 0.45rem;
    font-size: 1.45rem;
    line-height: 1.22;
    letter-spacing: -0.015em;
    color: var(--ink);
  }
  .hero-lead {
    margin: 0 0 0.9rem;
    font-size: 0.94rem;
    color: var(--muted);
    max-width: 68ch;
  }
  .hero-actions, .path-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
    align-items: center;
  }
  /* The two ways to use Stormlamp, side by side at the top of the page. */
  .path-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.75rem;
  }
  .path-box {
    background: var(--subtle);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 0.8rem 0.9rem;
  }
  .path-box h3 { margin: 0 0 0.25rem; font-size: 1rem; color: var(--ink); }
  .path-box p { margin: 0 0 0.7rem; font-size: 0.87rem; color: var(--muted); }
  .sec-title {
    margin: 1.3rem 0.1rem 0.55rem;
    font-size: 1.08rem;
    color: var(--ink);
    scroll-margin-top: 0.75rem;
  }
  .tool-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.85rem;
    margin-bottom: 0.95rem;
  }
  .tool-card {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 1rem 1.1rem;
    display: flex;
    flex-direction: column;
    gap: 0.45rem;
  }
  .tool-card.featured {
    border-color: #cbd9ec;
    background: linear-gradient(180deg, #ffffff 0%, #f8fafd 100%);
  }
  .tool-card-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    flex-wrap: wrap;
  }
  .tool-card h2 {
    margin: 0;
    font-size: 1.05rem;
    color: var(--ink);
  }
  .tool-card p {
    margin: 0;
    font-size: 0.87rem;
    color: var(--muted);
    flex: 1;
  }
  .tool-card-actions {
    margin-top: 0.35rem;
    display: flex;
    gap: 0.45rem;
    flex-wrap: wrap;
  }
  .ladder {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 0.6rem;
    margin-top: 0.65rem;
  }
  .ladder-step {
    background: var(--subtle);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 0.65rem 0.75rem;
  }
  .ladder-step strong {
    display: block;
    font-size: 0.84rem;
    color: var(--ink);
    margin-bottom: 0.2rem;
  }
  .ladder-step span {
    display: block;
    font-size: 0.79rem;
    color: var(--muted);
    line-height: 1.38;
  }
  .code-block {
    margin: 0.55rem 0 0;
    padding: 0.7rem 0.85rem;
    background: #18181b;
    color: #f4f4f5;
    border-radius: 8px;
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    font-size: 0.81rem;
    overflow-x: auto;
    line-height: 1.5;
  }
  .site-ftr {
    margin-top: 1rem;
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
    .tool-grid, .path-grid { grid-template-columns: 1fr; }
    .ladder { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .hero-title { font-size: 1.24rem; }
  }
  @media (max-width: 460px) {
    .ladder { grid-template-columns: 1fr; }
  }
"""
)


def render_landing_page(*, base_path: str = "/") -> str:
    """Render the public static Stormlamp landing page with 1-click entry to the printable cards."""
    b = normalize_base_path(base_path)
    hdr = render_public_header(
        title="Stormlamp",
        subtitle=(
            "Offline emergency prep cards, household supply planning, life-safety calculators, "
            "and a self-hosted blackout library."
        ),
        active="home",
        base_path=b,
        right_html=(
            f'<a class="btn danger" href="{html.escape(b + "binder/", quote=True)}">'
            "Print Cards</a>"
        ),
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Stormlamp — Offline Emergency Tools &amp; Printable Emergency Cards</title>
<style>{_LANDING_CSS}</style>
</head>
<body>
<div class="wrap">
  {hdr}

  <main>
  <section class="hero-panel" aria-label="Two ways to use Stormlamp">
    <p class="hero-kicker">Paper first: it works with no power</p>
    <h2 class="hero-title">Print your emergency cards before the power goes out.</h2>
    <p class="hero-lead">
      There are two ways to use Stormlamp: free tools that run in this browser right now, or an
      offline library you set up on a computer at home.
    </p>
    <div class="path-grid">
      <div class="path-box">
        <h3>Use it now, in this browser</h3>
        <p>
          Nothing to install. These tools are free, have no accounts and no tracking, and work
          offline once downloaded.
        </p>
        <div class="hero-actions">
          <a class="btn primary" href="{html.escape(b + "binder/", quote=True)}">
            Print Cards &rarr;
          </a>
          <a class="btn" href="{html.escape(b + "prep/", quote=True)}">
            Supply Planner
          </a>
          <a class="btn" href="{html.escape(b + "calc/", quote=True)}">
            Calculators
          </a>
          <a class="btn" href="{html.escape(b + "stormlamp-offline.zip", quote=True)}" download>
            Download offline copy (.zip)
          </a>
        </div>
      </div>
      <div class="path-box">
        <h3>Set up your own offline library</h3>
        <p>
          Medical manuals, maps and an encyclopedia on a spare laptop, mini-PC or Raspberry Pi.
          Any phone on your home Wi-Fi can open it when the internet is down. Takes some setup.
        </p>
        <div class="path-actions">
          <a class="btn" href="#self-host">How to set it up</a>
          <a class="btn" href="{html.escape(b + "gear/#library-host", quote=True)}">
            What hardware you need
          </a>
        </div>
      </div>
    </div>
  </section>

  <h2 class="sec-title" id="browser-tools">Free tools in your browser</h2>
  <section class="tool-grid" aria-label="Public Stormlamp tools">
    <article class="tool-card featured">
      <div class="tool-card-top">
        <h2>1. Printable Emergency Cards</h2>
        <span class="pill-tag danger">No Power Needed</span>
      </div>
      <p>
        24 modular, pure black-and-white / red-headlamp-safe emergency cards across 11 household
        modules (trauma, shutoffs, water/CO, infant/child, birth, power, pets, 5-minute evacuation).
        Pick a preset, pre-fill local numbers in your browser, and print on any monochrome laser printer.
      </p>
      <div class="tool-card-actions">
        <a class="btn primary" href="{html.escape(b + "binder/", quote=True)}">
          Print Cards
        </a>
      </div>
    </article>

    <article class="tool-card">
      <div class="tool-card-top">
        <h2>2. Household Supply Planner</h2>
        <span class="pill-tag accent">1&ndash;365 Days</span>
      </div>
      <p>
        Water, food, sanitation, health, outage, and 5-minute evacuation checklists tuned to your
        household size, pets, dwelling, cooking gear, and conditions &mdash; with optional buying
        guides for key gear.
      </p>
      <div class="tool-card-actions">
        <a class="btn" href="{html.escape(b + "prep/", quote=True)}">Open Supply Planner</a>
      </div>
    </article>

    <article class="tool-card">
      <div class="tool-card-top">
        <h2>3. Offline Emergency Calculators</h2>
        <span class="pill-tag accent">EPA / WHO / USDA</span>
      </div>
      <p>
        Deterministic client-side calculators for EPA water bleach disinfection (+ contact timer),
        WHO oral rehydration solution, weight-based <code>mg/kg</code> dosing math, USDA pressure
        canning altitude PSI, LiFePO4 battery/solar autonomy, and instant unit conversion.
      </p>
      <div class="tool-card-actions">
        <a class="btn" href="{html.escape(b + "calc/", quote=True)}">Open Calculators</a>
      </div>
    </article>

    <article class="tool-card">
      <div class="tool-card-top">
        <h2>4. Hardware &amp; Gear Guide</h2>
        <span class="pill-tag">Buying Guide</span>
      </div>
      <p>
        Start with hardware you already own. What to run the offline library on, from a Raspberry
        Pi to a spare laptop, how much power each option draws, battery and solar sizing, and
        durable prep gear.
      </p>
      <div class="tool-card-actions">
        <a class="btn" href="{html.escape(b + "gear/", quote=True)}">Read Hardware Guide</a>
      </div>
    </article>
  </section>

  <h2 class="sec-title" id="self-host">Your own offline library</h2>

  <section class="panel" aria-label="What still works as things fail">
    <h2 style="margin:0 0 0.25rem; font-size:1.05rem;">It keeps working as things fail</h2>
    <p style="margin:0; font-size:0.86rem; color:var(--muted);">
      A Stormlamp library you run at home steps down from an online AI, to an AI on your own
      computer, to a plain offline library, to paper.
    </p>
    <div class="ladder">
      <div class="ladder-step">
        <strong>1. Internet working</strong>
        <span>An online AI answers from your manuals and shows its sources. If the internet
          drops, Stormlamp switches over within a few seconds.</span>
      </div>
      <div class="ladder-step">
        <strong>2. Internet down</strong>
        <span>Optional: an AI running on your own computer (Ollama, LM Studio or llama.cpp)
          answers with the source page beside it.</span>
      </div>
      <div class="ladder-step">
        <strong>3. No AI at all</strong>
        <span>The library still works: manuals, page scans, maps and the encyclopedia, on a
          computer as small as a Raspberry Pi.</span>
      </div>
      <div class="ladder-step">
        <strong>4. No power</strong>
        <span>Printed cards posted at your shutoffs, fridge and first-aid kits.</span>
      </div>
    </div>
  </section>

  <section class="panel" aria-label="Set up your own offline library">
    <div class="hdr-top">
      <div style="flex:1; min-width:240px;">
        <h2 style="margin:0; font-size:1.02rem;">Set it up (needs Docker and a terminal)</h2>
        <p style="margin:0.2rem 0 0; font-size:0.85rem; color:var(--muted);">
          More than 20 medical and survival manuals, a medical encyclopedia, repair guides and
          offline maps, on a Raspberry Pi 5, mini-PC, Mac or old laptop. Phones and laptops on
          your home network then open it in a browser.
        </p>
      </div>
      <a class="btn" href="{html.escape(GITHUB_REPO_URL, quote=True)}"
        target="_blank" rel="noopener">Full instructions on GitHub</a>
    </div>
    <pre class="code-block">git clone https://github.com/jtpittman/stormlamp.git &amp;&amp; cd stormlamp
./stormlamp fetch --preset starter --trust-first-use
./stormlamp ingest
./stormlamp up</pre>
  </section>
  </main>

  <footer class="site-ftr">
    Stormlamp &middot; Runs in your browser &middot; No accounts, no tracking &middot;
    <a href="{html.escape(b + "binder/", quote=True)}">Print Cards</a> &middot;
    <a href="{html.escape(b + "prep/", quote=True)}">Supply Planner</a> &middot;
    <a href="{html.escape(b + "calc/", quote=True)}">Calculators</a> &middot;
    <a href="{html.escape(b + "gear/", quote=True)}">Hardware &amp; Gear</a> &middot;
    {render_offline_download_link(base_path=b)}
  </footer>
</div>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Public /prep/ Drawer Enhancer (CSS + JS + Footer)
# ---------------------------------------------------------------------------

PUBLIC_PREP_EXTRA_CSS = """
  .drawer-coc-note {
    background: var(--warn-bg);
    border: 1px solid #f5d87d;
    border-left: 3px solid var(--warn-line);
    border-radius: 6px;
    padding: 0.45rem 0.65rem;
    margin: 0.45rem 0;
    font-size: 0.8rem;
    color: var(--warn-ink);
  }
  .drawer-coc-note strong { color: var(--warn-ink); }
  .drawer-comp {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: 7px;
    padding: 0.55rem 0.7rem;
    margin-top: 0.45rem;
  }
  .drawer-comp-name {
    font-weight: 700;
    font-size: 0.83rem;
    color: var(--ink);
  }
  .drawer-comp-spec {
    font-size: 0.78rem;
    color: var(--muted);
    margin-top: 0.12rem;
  }
  .drawer-buy-local {
    margin-top: 0.35rem;
    padding: 0.38rem 0.55rem;
    border-radius: 6px;
    background: var(--subtle);
    border: 1px dashed var(--line-strong);
    font-size: 0.79rem;
    color: var(--ink);
  }
  .drawer-pick-list {
    list-style: none;
    margin: 0.42rem 0 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
  }
  .drawer-pick {
    border-top: 1px solid var(--line);
    padding-top: 0.38rem;
  }
  .drawer-pick:first-child { border-top: 0; padding-top: 0; }
  .drawer-pick-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.45rem;
    flex-wrap: wrap;
  }
  .drawer-pick-link {
    color: var(--accent);
    font-weight: 600;
    font-size: 0.82rem;
    text-decoration: none;
  }
  .drawer-pick-link:hover { text-decoration: underline; }
  .drawer-badges {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    flex-wrap: wrap;
  }
  .ev-badge {
    display: inline-block;
    font-size: 0.69rem;
    font-weight: 700;
    padding: 0.08rem 0.38rem;
    border-radius: 4px;
    border: 1px solid var(--line);
    background: var(--subtle);
    color: var(--muted);
    white-space: nowrap;
  }
  .ev-badge.merchant {
    background: var(--accent-soft);
    border-color: #cbd9ec;
    color: var(--accent);
  }
  .drawer-pick-rat {
    margin: 0.18rem 0 0;
    font-size: 0.78rem;
    color: var(--muted);
    line-height: 1.38;
  }
  .drawer-foot {
    margin-top: 0.55rem;
    padding-top: 0.45rem;
    border-top: 1px solid var(--line);
    display: flex;
    flex-direction: column;
    gap: 0.28rem;
    font-size: 0.76rem;
    color: var(--muted);
  }
  .drawer-disclosure {
    color: var(--muted);
  }
  .drawer-guide-link {
    color: var(--accent);
    font-weight: 600;
    text-decoration: none;
    align-self: flex-start;
  }
  .drawer-guide-link:hover { text-decoration: underline; }
  .prep-public-ftr {
    margin-top: 0.85rem;
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.75rem 1rem;
    font-size: 0.8rem;
    color: var(--muted);
  }
  .prep-public-ftr a {
    color: var(--accent);
    text-decoration: none;
    font-weight: 600;
  }
  .prep-public-ftr a:hover { text-decoration: underline; }
"""


def _serialize_prep_catalog_payload(
    resolved: ResolvedSurfaceCatalog,
    *,
    base_path: str,
) -> dict[str, Any]:
    b = normalize_base_path(base_path)
    by_prep_id: dict[str, dict[str, Any]] = {}
    for item in resolved.items:
        if not item.prep_item_id:
            continue
        by_prep_id[item.prep_item_id] = {
            "id": item.id,
            "title": item.title,
            "risk_class": item.risk_class,
            "summary": item.summary,
            "specs": list(item.specs),
            "chain_of_custody_note": item.chain_of_custody_note,
            "has_paid_links": item.has_paid_links,
            "has_amazon_paid_links": item.has_amazon_paid_links,
            "gear_href": f"{b}gear/#item-{item.id}",
            "components": [
                {
                    "id": comp.id,
                    "name": comp.name,
                    "spec": comp.spec,
                    "buy_locally_note": comp.buy_locally_note,
                    "picks": [
                        {
                            "id": p.id,
                            "label": p.label,
                            "merchant_label": p.merchant_label,
                            "url": p.url,
                            "rationale": p.rationale,
                            "is_paid_link": p.is_paid_link,
                            "rel": p.rel,
                        }
                        for p in comp.picks
                    ],
                }
                for comp in item.components
            ],
        }
    return {
        "has_paid_links": resolved.has_paid_links,
        "has_amazon_paid_links": resolved.has_amazon_paid_links,
        "ftc_disclosure": FTC_COMMISSION_DISCLOSURE,
        "amazon_boilerplate": AMAZON_ASSOCIATE_BOILERPLATE if resolved.has_amazon_paid_links else "",
        "items": by_prep_id,
    }


_PUBLIC_PREP_ENHANCER_JS = r"""(function () {
  "use strict";
  if (!window.StormlampPrep || typeof window.StormlampPrep.setDrawerRenderer !== "function") return;
  var DATA = __STORMLAMP_PUBLIC_PREP_DATA__;
  var ITEMS = DATA.items || {};

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  window.StormlampPrep.setDrawerRenderer(function (item) {
    var entry = ITEMS[item.id];
    if (!entry) return null;

    var totalPicks = 0;
    (entry.components || []).forEach(function (c) {
      totalPicks += (c.picks || []).length;
    });

    var wrap = el("div", "spec-drawer-inner");
    if (entry.summary) {
      wrap.appendChild(el("p", "spec-drawer-summary", entry.summary));
    }

    if (entry.chain_of_custody_note) {
      var coc = el("div", "drawer-coc-note");
      var lead = el("strong", "", "Buy from an authorized dealer: ");
      coc.appendChild(lead);
      coc.appendChild(document.createTextNode(entry.chain_of_custody_note));
      wrap.appendChild(coc);
    }

    if (entry.specs && entry.specs.length) {
      wrap.appendChild(el("div", "spec-drawer-heading", "What to look for"));
      var ulSpec = el("ul", "spec-list");
      entry.specs.forEach(function (line) {
        ulSpec.appendChild(el("li", "", line));
      });
      wrap.appendChild(ulSpec);
    }

    if (entry.components && entry.components.length) {
      var compHeading = totalPicks > 0 ? "Options" : "Local options";
      wrap.appendChild(el("div", "spec-drawer-heading", compHeading));
      entry.components.forEach(function (comp) {
        var box = el("div", "drawer-comp");
        box.appendChild(el("div", "drawer-comp-name", comp.name));
        if (comp.spec) {
          box.appendChild(el("div", "drawer-comp-spec", "Spec: " + comp.spec));
        }
        if (comp.picks && comp.picks.length) {
          var plist = el("ul", "drawer-pick-list");
          comp.picks.forEach(function (p) {
            var pli = el("li", "drawer-pick");
            var top = el("div", "drawer-pick-top");
            var a = document.createElement("a");
            a.className = "drawer-pick-link";
            a.href = p.url;
            a.target = "_blank";
            a.rel = p.rel;
            a.textContent = p.label + " \u2197";
            top.appendChild(a);

            var badges = el("span", "drawer-badges");
            badges.appendChild(el("span", "ev-badge merchant", p.merchant_label));
            if (p.is_paid_link) {
              badges.appendChild(el("span", "ev-badge", "Affiliate"));
            }
            top.appendChild(badges);
            pli.appendChild(top);

            if (p.rationale) {
              pli.appendChild(el("p", "drawer-pick-rat", p.rationale));
            }
            plist.appendChild(pli);
          });
          box.appendChild(plist);
        } else if (comp.buy_locally_note) {
          var localBox = el("div", "drawer-buy-local");
          localBox.appendChild(el("strong", "", "Buy locally: "));
          localBox.appendChild(document.createTextNode(comp.buy_locally_note));
          box.appendChild(localBox);
        }
        wrap.appendChild(box);
      });
    }

    if (entry.has_paid_links || entry.gear_href) {
      var foot = el("div", "drawer-foot");
      if (entry.has_paid_links) {
        var disc = el("div", "drawer-disclosure");
        var discText = "Disclosure: " + DATA.ftc_disclosure;
        if (entry.has_amazon_paid_links && DATA.amazon_boilerplate) {
          discText += " " + DATA.amazon_boilerplate;
        }
        disc.textContent = discText;
        foot.appendChild(disc);
      }
      if (entry.gear_href) {
        var glink = document.createElement("a");
        glink.className = "drawer-guide-link";
        glink.href = entry.gear_href;
        glink.textContent = "Full specs & tradeoffs in Hardware & Gear Guide \u2192";
        foot.appendChild(glink);
      }
      wrap.appendChild(foot);
    }

    return {
      buttonLabel: totalPicks > 0 ? "Buying specs & options" : "Buying specs",
      bodyNode: wrap
    };
  });
})();"""


def render_public_prep_body_end_html(
    resolved: ResolvedSurfaceCatalog,
    *,
    base_path: str = "/",
) -> str:
    """Render public-only `/prep/` disclosure footer and inline drawer enhancer script."""
    b = normalize_base_path(base_path)
    payload = _serialize_prep_catalog_payload(resolved, base_path=b)
    data_json = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    js_body = _PUBLIC_PREP_ENHANCER_JS.replace("__STORMLAMP_PUBLIC_PREP_DATA__", data_json)

    disc_block = ""
    if resolved.has_paid_links:
        disc_parts = [f"<strong>Disclosure:</strong> {html.escape(FTC_COMMISSION_DISCLOSURE_PLURAL)}"]
        if resolved.has_amazon_paid_links:
            disc_parts.append(html.escape(AMAZON_ASSOCIATE_BOILERPLATE))
        disc_parts.append(
            "Life-safety items (N95s, trauma care, water filters, CO/smoke alarms, lithium power) "
            "link strictly to manufacturers or authorized distributors with zero marketplace links."
        )
        disc_block = f'    <div style="margin-bottom:0.35rem;">{" ".join(disc_parts)}</div>\n'

    return (
        '<div class="wrap" style="padding-top:0;">\n'
        '  <footer class="prep-public-ftr public-print-hide">\n'
        f"{disc_block}"
        "    <div>"
        f'<a href="{html.escape(b + "gear/", quote=True)}">'
        "Read the full Hardware &amp; Gear Guide &rarr;</a> &middot; "
        f'<a href="{html.escape(b + "binder/", quote=True)}">Print Cards</a>'
        f" &middot; {render_offline_download_link(base_path=b)}"
        "</div>\n"
        "  </footer>\n"
        "</div>\n"
        f'<script id="stormlamp-public-gear">{js_body}</script>'
    )


# ---------------------------------------------------------------------------
# Public /gear/ Hardware & Gear Guide
# ---------------------------------------------------------------------------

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
  .lead-own h2 {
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


def _render_gear_pick_html(pick: ResolvedPick) -> str:
    link_label = f"View at {pick.merchant_label} \u2197"
    meta_html = (
        '  <div class="pick-meta"><span class="pill-tag">Affiliate link</span></div>\n'
        if pick.is_paid_link
        else ""
    )
    return (
        '<li class="pick-row">\n'
        '  <div class="pick-row-top">\n'
        f'    <span class="pick-title">{html.escape(pick.label)}</span>\n'
        '    <span class="pick-links-wrap">'
        f'<a class="pick-link" href="{html.escape(pick.url, quote=True)}" '
        f'target="_blank" rel="{html.escape(pick.rel, quote=True)}">'
        f"{html.escape(link_label)}</a></span>\n"
        "  </div>\n"
        f"{meta_html}"
        f'  <p class="pick-rat">{html.escape(pick.rationale)}</p>\n'
        "</li>"
    )


def _render_gear_component_html(comp: ResolvedComponent) -> str:
    body_parts = [
        f'<div class="comp-name">{html.escape(comp.name)}</div>',
        f'<div class="comp-spec">Spec: {html.escape(comp.spec)}</div>',
    ]
    if comp.picks:
        picks_li = "\n".join(_render_gear_pick_html(p) for p in comp.picks)
        body_parts.append(f'<ul class="pick-list">\n{picks_li}\n</ul>')
    elif comp.buy_locally_note:
        body_parts.append(
            '<div class="buy-local-box">'
            f"<strong>Buy locally:</strong> {html.escape(comp.buy_locally_note)}"
            "</div>"
        )
    return '<div class="comp-card">\n' + "\n".join(body_parts) + "\n</div>"


def _render_gear_item_card(item: ResolvedItem, *, order_no: int = 0, heading: str = "h3") -> str:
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

    comps_html = "\n".join(_render_gear_component_html(c) for c in item.components)

    if item.has_paid_links:
        item_disc = (
            '<div class="item-disclosure">'
            f"Disclosure: {html.escape(FTC_COMMISSION_DISCLOSURE)}"
            + (
                f" {html.escape(AMAZON_ASSOCIATE_BOILERPLATE)}"
                if item.has_amazon_paid_links
                else ""
            )
            + "</div>"
        )
    else:
        item_disc = ""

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
        f"  {item_disc}\n"
        "  </div>\n"
        "</details>"
    )


def render_gear_guide_page(
    resolved: ResolvedSurfaceCatalog,
    *,
    base_path: str = "/",
) -> str:
    """Render the public `/gear/` Hardware & Gear Guide from `site/gear_catalog.toml`."""
    b = normalize_base_path(base_path)
    hdr = render_public_header(
        title="Hardware & Gear Guide",
        subtitle=(
            "What to buy first, what to run the offline library on, and how to keep it "
            "powered, starting with what you already own."
        ),
        active="gear",
        base_path=b,
        right_html=(
            f'<a class="btn gear-print-hide" href="{html.escape(b + "prep/", quote=True)}">'
            "Open Supply Planner</a>"
        ),
    )

    disclosure_block = ""
    if resolved.has_paid_links:
        disc_parts = [f"<strong>Disclosure:</strong> {html.escape(FTC_COMMISSION_DISCLOSURE_PLURAL)}"]
        if resolved.has_amazon_paid_links:
            disc_parts.append(html.escape(AMAZON_ASSOCIATE_BOILERPLATE))
        disc_parts.append(
            "Life-safety categories (NIOSH N95 respirators, trauma/wound care, CO/smoke alarms, "
            "water microfilters, and lithium power) never use marketplace affiliate links and "
            "point strictly to manufacturer direct or authorized distributors."
        )
        disclosure_block = (
            f'  <div class="disclosure-box" role="note">\n    {" ".join(disc_parts)}\n  </div>\n'
        )

    # Prep gear is grouped, not ranked in one list. The core group is what every kind of
    # emergency needs, in buying order. The rest are add-ons by scenario, in the owner's
    # priority order: conflict and evacuation, a severe pandemic, a long outage or cyber
    # attack, earthquakes and fires, then gear that only matters if you burn fuel. One
    # ranking cannot serve all of those: the right fourth item for a pandemic is useless in
    # an evacuation.
    prep_groups: tuple[tuple[str, str, str, str, tuple[str, ...]], ...] = (
        (
            "core",
            "prep-core",
            "Core: needed in every kind of emergency",
            "Buy these first, in this order.",
            ("stored_water", "water_treatment", "power_banks", "lighting", "radio", "wound_care"),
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
            ("battery_station", "optional_offgrid_comms"),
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
    )
    grouped_ids = {item_id for *_, ids in prep_groups for item_id in ids}
    by_id = {it.id: it for it in resolved.items}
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
            _render_gear_item_card(it, order_no=(n if key == "core" else 0), heading="h4")
            for n, it in enumerate(members, start=1)
        )
        prep_parts.append(_group_html(anchor, title, desc, cards))
    # Nothing in the catalog may drop off the page because it is missing from a group above.
    ungrouped = [
        it
        for it in resolved.items
        if it.gear_section in ("durable_prep", "power_ups")
        and it.id not in grouped_ids
        and it.id not in with_library_host
    ]
    if ungrouped:
        cards = "\n".join(_render_gear_item_card(it, heading="h4") for it in ungrouped)
        prep_parts.append(_group_html("prep-more", "More gear", "Other durable gear.", cards))

    go_bag_html = (
        '  <div class="go-bag-box">\n'
        "    <strong>Start with your go bag.</strong> If you may have to leave in a hurry, most "
        "of what you need is not gear: documents, cash, medicines, food and a plan. Use the "
        f'<a href="{html.escape(b + "prep/#sec-evac", quote=True)}">Grab-and-Go checklist</a> '
        "in the Supply Planner and print the "
        f'<a href="{html.escape(b + "binder/#card-evacuation-grab-and-go", quote=True)}">'
        "5-minute evacuation card</a>.\n"
        "  </div>\n"
    )
    # Rough figures in the page's own words. The catalog itself carries no prices: merchant
    # prices go stale and do not belong beside affiliate links.
    first_100_html = (
        '  <div class="first-100" id="first-100">\n'
        "    <h3>Your first $100</h3>\n"
        "    <ul>\n"
        "      <li>Two 5&ndash;7 gallon water jugs <span>$30&ndash;40</span></li>\n"
        "      <li>Plain bleach and a dropper <span>$5</span></li>\n"
        "      <li>A power bank for your phone <span>$25&ndash;40</span></li>\n"
        "      <li>Two headlamps <span>$20&ndash;30</span></li>\n"
        "    </ul>\n"
        '    <p><strong>The next $100:</strong> a battery AM/FM radio ($25&ndash;35), a water '
        "filter ($25&ndash;40), and wound-care and bleeding-control basics ($30&ndash;50).</p>\n"
        '    <p class="first-100-note">Rough US prices, to show the order of spending. Check '
        "before you buy.</p>\n"
        "  </div>\n"
    )
    prep_section_html = (
        '<section id="durable-prep">\n'
        '  <div class="section-hdr">\n'
        "    <h2>1. Prep gear</h2>\n"
        "    <p>Any version of these is better than none. Tap an item to see what makes a "
        "good one and where to buy it.</p>\n"
        "  </div>\n"
        f"{go_bag_html}{first_100_html}"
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
            "4. Optional: a computer for AI at home",
            (
                "Most households can skip this. Keep it separate from the library computer, "
                "so you can switch it off in an outage to save battery."
            ),
        ),
    )

    rendered_sections: list[str] = [prep_section_html]
    for sec_key, anchor_id, heading, desc in sections_order:
        sec_items = [it for it in resolved.items if it.gear_section == sec_key]
        if sec_key == "library_host":
            sec_items += [by_id[i] for i in with_library_host if i in by_id]
        if not sec_items:
            continue
        cards = "\n".join(_render_gear_item_card(it) for it in sec_items)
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
        rendered_sections.append(
            f'<section id="{html.escape(anchor_id, quote=True)}">\n'
            '  <div class="section-hdr">\n'
            f"    <h2>{html.escape(heading)}</h2>\n"
            f"    <p>{html.escape(desc)}</p>\n"
            "  </div>\n"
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
  <section class="lead-own" aria-label="Start with hardware you already own">
    <h2>Start with what you already own (or a used mini-PC)</h2>
    <p>
      Do not buy new hardware before checking your closet. An old laptop (with a built-in battery
      and screen), a spare Raspberry Pi, an existing NAS, or a used $80&ndash;$150 corporate 1L
      mini-PC (Lenovo Tiny / Dell OptiPlex Micro / HP EliteDesk) runs Stormlamp's full offline
      library, maps and encyclopedia effortlessly. Spend your budget on a go bag, water, light
      and phone power before buying a computer for AI.
    </p>
  </section>

{disclosure_block}
  <nav class="jump-bar" aria-label="Gear guide sections">
    <a class="jump-link" href="#durable-prep">Prep gear</a>
    <a class="jump-link" href="#first-100">First $100</a>
    <a class="jump-link" href="#power-ups">Backup power</a>
    <a class="jump-link" href="#library-host">Library computer</a>
    <a class="jump-link" href="#storage">Storage</a>
    <a class="jump-link" href="#inference-server">AI computer (optional)</a>
    <a class="jump-link" href="#setup-details">Setup details</a>
  </nav>

  {"".join(rendered_sections)}

  <details class="fold-sec" id="setup-details">
    <summary>
      <h2>Setup details for the person installing it</h2>
      <p>How the library, its storage and the optional AI computer fit together, with power
        figures for each kind of hardware.</p>
    </summary>
    <div class="fold-body">
  <section class="panel" id="roles">
    <h2 style="margin:0 0 0.25rem; font-size:1.08rem;">
      Separate Library Host, Corpus Storage &amp; Optional /v1 Inference
    </h2>
    <p style="margin:0; font-size:0.86rem; color:var(--muted);">
      Stormlamp decouples CPU library serving from optional AI inference over a single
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
        <h3>Optional /v1 Inference</h3>
        <div class="watt-strip">
          <span class="watt-pill">Idle: 5&ndash;45 W</span>
          <span class="watt-pill load">Load: 35&ndash;240 W</span>
        </div>
        <p>
          Optional Ollama / LM Studio / llama.cpp host. Power off or idle-suspend during grid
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
      in the <a href="{html.escape(b + "calc/#power", quote=True)}"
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
              mini-PCs/routers over DC/USB-C whenever possible and respect the 0&deg;C LiFePO4
              charge cutoff.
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
    <a href="{html.escape(b, quote=True)}">Home</a> &middot;
    <a href="{html.escape(b + "binder/", quote=True)}">Print Cards</a> &middot;
    <a href="{html.escape(b + "prep/", quote=True)}">Supply Planner</a> &middot;
    <a href="{html.escape(b + "calc/", quote=True)}">Calculators</a> &middot;
    {render_offline_download_link(base_path=b)}
  </footer>
</div>
<script>{_GEAR_JS}</script>
</body>
</html>
"""
