"""HTML templates, CSP hash builder, public nav, prep drawer enhancer, and /gear products.

Physically isolated under `site/` so self-hosted Stormlamp (`src/stormlamp`)
never imports or bundles merchant picks, disclosures, or affiliate code. The Gear
page itself is drawn by `stormlamp.gear`; this module adds the picks to it.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
from typing import Any

from stormlamp.gear import GearComponent, GearItem, render_gear_page
from stormlamp.plans import PlanSite
from stormlamp_site.catalog import (
    AMAZON_ASSOCIATE_BOILERPLATE,
    FTC_COMMISSION_DISCLOSURE,
    FTC_COMMISSION_DISCLOSURE_PLURAL,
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
        ("stay", f"{b}stay/", "Stay Plan"),
        ("leave", f"{b}leave/", "Leave Plan"),
        ("prep", f"{b}prep/", "Supply Planner"),
        ("binder", f"{b}binder/", "Print Cards"),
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
        "Download offline tools (.zip)</a><br><small>Includes blank planning forms</small>"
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
        ("stay", "stay.html", "Stay Plan"),
        ("leave", "leave.html", "Leave Plan"),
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
# The page is drawn by `stormlamp.gear`, which the self-hosted app shares. What is
# here is what only the hosted site shows: products, and the disclosures they need.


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


def _gear_item_view(item: ResolvedItem) -> GearItem:
    note_html = ""
    if item.has_paid_links:
        note_html = (
            '<div class="item-disclosure">'
            f"Disclosure: {html.escape(FTC_COMMISSION_DISCLOSURE)}"
            + (
                f" {html.escape(AMAZON_ASSOCIATE_BOILERPLATE)}"
                if item.has_amazon_paid_links
                else ""
            )
            + "</div>"
        )
    components: list[GearComponent] = []
    for comp in item.components:
        products_html = ""
        if comp.picks:
            picks_li = "\n".join(_render_gear_pick_html(p) for p in comp.picks)
            products_html = f'<ul class="pick-list">\n{picks_li}\n</ul>'
        components.append(
            GearComponent(
                id=comp.id,
                name=comp.name,
                spec=comp.spec,
                buy_locally_note=comp.buy_locally_note,
                products_html=products_html,
            )
        )
    return GearItem(
        id=item.id,
        title=item.title,
        risk_class=item.risk_class,
        summary=item.summary,
        specs=item.specs,
        components=tuple(components),
        gear_section=item.gear_section,
        chain_of_custody_note=item.chain_of_custody_note,
        idle_watts=item.idle_watts,
        load_watts=item.load_watts,
        tradeoffs=item.tradeoffs,
        note_html=note_html,
    )


def render_gear_guide_page(
    resolved: ResolvedSurfaceCatalog,
    *,
    base_path: str = "/",
) -> str:
    """Render the public `/gear/` Hardware & Gear Guide: `gear/gear.toml` plus the site's picks."""
    b = normalize_base_path(base_path)

    def header(*, title: str, subtitle: str, active: str, right_html: str = "") -> str:
        return render_public_header(
            title=title, subtitle=subtitle, active=active, base_path=b, right_html=right_html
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

    return render_gear_page(
        [_gear_item_view(it) for it in resolved.items],
        PlanSite(header=header, base=b, footer_end=render_offline_download_link(base_path=b)),
        notice_html=disclosure_block,
    )
