"""Shared zero-CDN Stormlamp web UI theme and navigation shell.

Provides the unified warm-stone design tokens, site header card, and
consistent navigation bar shared across all plain-HTTP Stormlamp pages:
/emergency, /emergency/search, /emergency/prep, /emergency/calc,
/emergency/binder, /emergency/manuals, /emergency/reader, and
/emergency/upload.
"""

from __future__ import annotations

import html

STORMLAMP_FAVICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    '<rect width="64" height="64" rx="14" fill="#1d3557"/>'
    '<path d="M22 18h20l-2 5H24z" fill="#991b1b"/>'
    '<path d="M24 23h16l3 21H21z" fill="#f6f5f2"/>'
    '<path d="M32 27c3.2 3.8 5 6.4 5 9.2a5 5 0 1 1-10 0c0-2.8 1.8-5.4 5-9.2z" fill="#d97706"/>'
    '<rect x="19" y="44" width="26" height="6" rx="3" fill="#991b1b"/>'
    '<path d="M26 18a6 6 0 0 1 12 0" fill="none" stroke="#f6f5f2" stroke-width="2.5"/>'
    "</svg>"
)

# Ordered primary navigation entries: (key, href, label)
NAV_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("emergency", "/emergency", "Library"),
    ("plan", "/emergency/plan", "Plan"),
    ("prep", "/emergency/prep", "Supply Planner"),
    ("binder", "/emergency/binder", "Print Cards"),
    ("calc", "/emergency/calc", "Calculators"),
    ("gear", "/emergency/gear", "Gear"),
    ("maps", "/emergency/maps", "Maps"),
)

_NAV_GROUP_FOR_ACTIVE: dict[str, str] = {
    "home": "plan",
    "stay": "plan",
    "leave": "plan",
    "manuals": "emergency",
    "upload": "emergency",
    "reader": "emergency",
    "kiwix": "emergency",
    "admin": "chat",
}

BASE_THEME_CSS = """
  :root {
    --bg: #f6f5f2;
    --card: #ffffff;
    --subtle: #f1efe9;
    --ink: #18181b;
    --muted: #57534e;
    --line: #e4e1d9;
    --line-strong: #c9c4b8;
    --accent: #1d3557;
    --accent-soft: #eef3f9;
    --brand: #991b1b;
    --ok: #166534;
    --ok-bg: #f0fdf4;
    --ok-line: #86efac;
    --warn-bg: #fffbeb;
    --warn-line: #eab308;
    --warn-ink: #713f12;
    --danger-bg: #fef2f2;
    --danger-line: #dc2626;
    --danger-ink: #7f1d1d;
    --radius: 10px;
  }

  * { box-sizing: border-box; }
  html { scroll-behavior: smooth; }
  body {
    margin: 0;
    padding: 0 0 2.5rem 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    background: var(--bg);
    color: var(--ink);
    line-height: 1.48;
    -webkit-font-smoothing: antialiased;
    font-variant-numeric: tabular-nums;
  }

  .wrap {
    max-width: 1040px;
    margin: 0 auto;
    padding: 1rem;
  }

  header.site-hdr {
    background: var(--card);
    border: 1px solid var(--line);
    border-top: 3px solid var(--brand);
    border-radius: var(--radius);
    padding: 0.9rem 1.1rem 0.75rem;
    margin-bottom: 0.9rem;
  }
  .hdr-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.75rem;
    flex-wrap: wrap;
  }
  header.site-hdr h1 {
    margin: 0;
    font-size: 1.35rem;
    font-weight: 700;
    letter-spacing: -0.015em;
    color: var(--ink);
    line-height: 1.2;
  }
  .subtitle {
    margin: 0.25rem 0 0;
    font-size: 0.88rem;
    color: var(--muted);
  }
  .navlinks {
    display: flex;
    gap: 0.25rem 0.35rem;
    flex-wrap: wrap;
    align-items: center;
    margin-top: 0.65rem;
    padding-top: 0.55rem;
    border-top: 1px solid var(--line);
    font-size: 0.82rem;
  }
  .navlinks a {
    color: var(--muted);
    text-decoration: none;
    font-weight: 500;
    padding: 0.22rem 0.5rem;
    border-radius: 6px;
    transition: background 0.1s, color 0.1s;
    white-space: nowrap;
  }
  .navlinks a:hover {
    color: var(--accent);
    background: var(--subtle);
  }
  .navlinks a.active {
    color: var(--accent);
    background: var(--accent-soft);
    font-weight: 700;
  }
  .nav-toggle-chk,
  .nav-toggle-lbl {
    display: none;
  }
  .subnav {
    display: flex;
    gap: 0.25rem 0.4rem;
    flex-wrap: wrap;
    align-items: center;
    margin-top: 0.45rem;
    padding-top: 0.45rem;
    border-top: 1px dashed var(--line);
    font-size: 0.8rem;
  }
  .subnav-lbl {
    color: var(--muted);
    font-weight: 600;
    font-size: 0.76rem;
    margin-right: 0.15rem;
  }
  .subnav a {
    color: var(--muted);
    text-decoration: none;
    font-weight: 500;
    padding: 0.18rem 0.5rem;
    border-radius: 6px;
    border: 1px solid transparent;
    white-space: nowrap;
  }
  .subnav a:hover {
    color: var(--accent);
    background: var(--subtle);
  }
  .subnav a.active {
    color: var(--accent);
    background: var(--subtle);
    border-color: var(--line-strong);
    font-weight: 700;
  }

  .panel {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 0.95rem 1.1rem;
    margin-bottom: 0.85rem;
  }

  .btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 0.35rem;
    min-height: 36px;
    padding: 0.4rem 0.8rem;
    border-radius: 7px;
    border: 1px solid var(--line-strong);
    background: var(--card);
    color: var(--ink);
    font-size: 0.86rem;
    font-weight: 600;
    text-decoration: none;
    cursor: pointer;
    transition: background 0.1s, border-color 0.1s;
  }
  .btn:hover {
    border-color: var(--accent);
    background: var(--accent-soft);
    color: var(--accent);
  }
  .btn.primary {
    background: var(--accent);
    border-color: var(--accent);
    color: #ffffff;
  }
  .btn.primary:hover {
    background: #162a45;
    border-color: #162a45;
    color: #ffffff;
  }
  .btn.danger {
    background: var(--brand);
    border-color: var(--brand);
    color: #ffffff;
  }
  .btn.danger:hover {
    background: #7f1d1d;
    border-color: #7f1d1d;
    color: #ffffff;
  }
  .btn.disabled {
    background: var(--subtle);
    border-color: var(--line);
    color: var(--muted);
    opacity: 0.65;
    pointer-events: none;
  }

  .pill-tag {
    display: inline-block;
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: 0.03em;
    padding: 0.14rem 0.48rem;
    border-radius: 5px;
    background: var(--subtle);
    color: var(--muted);
    border: 1px solid var(--line);
    white-space: nowrap;
  }
  .pill-tag.accent {
    background: var(--accent-soft);
    color: var(--accent);
    border-color: #cbd9ec;
  }
  .pill-tag.danger {
    background: var(--danger-bg);
    color: var(--brand);
    border-color: #fecaca;
  }

  .callout-note {
    background: var(--subtle);
    border: 1px solid var(--line);
    border-left: 3px solid var(--accent);
    border-radius: 8px;
    padding: 0.65rem 0.85rem;
    font-size: 0.86rem;
    color: var(--ink);
    margin-bottom: 0.85rem;
  }
  .callout-warn {
    background: var(--warn-bg);
    border: 1px solid #f5d87d;
    border-left: 3px solid var(--warn-line);
    border-radius: 8px;
    padding: 0.65rem 0.85rem;
    font-size: 0.86rem;
    color: var(--warn-ink);
    margin-bottom: 0.85rem;
  }
  .callout-danger {
    background: var(--danger-bg);
    border: 1px solid #fecaca;
    border-left: 3px solid var(--danger-line);
    border-radius: 8px;
    padding: 0.65rem 0.85rem;
    font-size: 0.86rem;
    color: var(--danger-ink);
    margin-bottom: 0.85rem;
  }

  code {
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    font-size: 0.86em;
    background: var(--subtle);
    border: 1px solid var(--line);
    padding: 0.08rem 0.32rem;
    border-radius: 4px;
    color: var(--ink);
  }

  table.data-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.88rem;
  }
  table.data-table th,
  table.data-table td {
    border-bottom: 1px solid var(--line);
    padding: 0.5rem 0.6rem;
    text-align: left;
    vertical-align: top;
  }
  table.data-table th {
    font-size: 0.74rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted);
    background: var(--subtle);
  }
  table.data-table tbody tr:last-child td {
    border-bottom: 0;
  }

  @media (max-width: 640px) {
    .wrap { padding: 0.6rem; }
    header.site-hdr { padding: 0.75rem 0.85rem 0.65rem; }
    header.site-hdr h1 { font-size: 1.18rem; }
    .panel { padding: 0.8rem 0.85rem; }
    .navlinks { position: relative; gap: 0.25rem 0.3rem; font-size: 0.8rem; }
    /* Thumb-sized on phones: these links were 27px tall. */
    .navlinks a {
      display: inline-flex;
      align-items: center;
      min-height: 40px;
      padding: 0 0.55rem;
    }
    .nav-toggle-chk {
      display: block;
      position: absolute;
      opacity: 0;
      width: 1px;
      height: 1px;
      pointer-events: none;
    }
    .nav-toggle-lbl {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-height: 40px;
      margin-left: auto;
      padding: 0 0.65rem;
      border-radius: 6px;
      border: 1px solid var(--line-strong);
      background: var(--subtle);
      color: var(--ink);
      font-weight: 600;
      cursor: pointer;
      user-select: none;
    }
    .nav-toggle-lbl .nav-lbl-close { display: none; }
    .nav-toggle-chk:not(:checked) ~ a:not(.active):not([data-nav-pin]) {
      display: none;
    }
    .nav-toggle-chk:checked ~ .nav-toggle-lbl {
      background: var(--accent-soft);
      border-color: var(--accent);
      color: var(--accent);
    }
    .nav-toggle-chk:checked ~ .nav-toggle-lbl .nav-lbl-open { display: none; }
    .nav-toggle-chk:checked ~ .nav-toggle-lbl .nav-lbl-close { display: inline; }
    .nav-toggle-chk:focus-visible ~ .nav-toggle-lbl {
      outline: 2px solid var(--accent);
      outline-offset: 2px;
    }
    .subnav {
      flex-wrap: nowrap;
      gap: 0.18rem;
      overflow-x: auto;
      -webkit-overflow-scrolling: touch;
      scrollbar-width: none;
      font-size: 0.75rem;
    }
    .subnav::-webkit-scrollbar { display: none; }
    .subnav-lbl { display: none; }
    .subnav a {
      display: inline-flex;
      align-items: center;
      min-height: 36px;
      padding: 0 0.42rem;
    }
  }
"""


STATIC_REPO_URL = "https://github.com/jtpittman/stormlamp"


def render_nav_links(
    *,
    active: str,
    show_ai_chat: bool = True,
    static_site: bool = False,
    static_prefix: str = "./",
) -> str:
    """Render the unified Stormlamp navigation bar with active-page highlight."""
    items: list[str] = []
    if static_site:
        prefix = static_prefix if static_prefix.endswith("/") else f"{static_prefix}/"
        static_entries: tuple[tuple[str, str, str], ...] = (
            ("binder", prefix, "Print Cards"),
            ("prep", f"{prefix}prep/", "Supply Planner"),
            ("calc", f"{prefix}calc/", "Calculators"),
        )
        for key, href, label in static_entries:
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
            f'<a href="{html.escape(STATIC_REPO_URL, quote=True)}" '
            'target="_blank" rel="noopener">Source on GitHub</a>'
        )
        return "\n      ".join(items)

    top_active = _NAV_GROUP_FOR_ACTIVE.get(active, active)
    items.append(
        '<input type="checkbox" id="nav-menu-toggle" class="nav-toggle-chk" '
        'aria-label="Toggle navigation menu">'
    )
    for key, href, label in NAV_ITEMS:
        pin_attr = ' data-nav-pin="1"' if key == "emergency" else ""
        is_exact = key == active or (key == "plan" and active == "home")
        if key == top_active:
            curr_attr = ' aria-current="page"' if is_exact else ""
            items.append(
                f'<a{pin_attr} class="active" href="{html.escape(href, quote=True)}"{curr_attr}>'
                f"{html.escape(label)}</a>"
            )
        else:
            items.append(
                f'<a{pin_attr} href="{html.escape(href, quote=True)}">{html.escape(label)}</a>'
            )
    if show_ai_chat:
        chat_cls = ' class="active"' if top_active == "chat" else ""
        chat_curr = ' aria-current="page"' if active == "chat" else ""
        items.append(f'<a data-nav-pin="1"{chat_cls} href="/emergency/chat"{chat_curr}>AI Chat</a>')
    items.append(
        '<label for="nav-menu-toggle" class="nav-toggle-lbl">'
        '<span class="nav-lbl-open">Menu &#9662;</span>'
        '<span class="nav-lbl-close">Close &#9652;</span>'
        "</label>"
    )
    return "\n      ".join(items)


def render_section_subnav(*, active: str) -> str:
    """Render a contextual sub-navigation bar for grouped Library, Plan, and AI Chat sections."""
    if active in ("plan", "home", "stay", "leave"):
        norm = "plan" if active == "home" else active
        entries: tuple[tuple[str, str, str], ...] = (
            ("plan", "/emergency/plan", "Situation & Overview"),
            ("stay", "/emergency/stay", "Stay Plan"),
            ("leave", "/emergency/leave", "Leave Plan"),
        )
        label = "Plan sections"
        prefix = "Plans:"
    elif active in ("emergency", "manuals", "upload", "reader"):
        norm = "manuals" if active == "reader" else active
        entries = (
            ("emergency", "/emergency", "Search & Quick Cards"),
            ("manuals", "/emergency/manuals", "Manuals"),
            ("upload", "/emergency/upload", "Add Manuals"),
            # Labelled for what it is. "Kiwix" is the software that serves it; address stays /kiwix/.
            ("kiwix", "/kiwix/", "Encyclopedia"),
        )
        label = "Library sections"
        prefix = "Library:"
    elif active in ("chat", "admin"):
        norm = active
        entries = (
            ("chat", "/emergency/chat", "AI Chat"),
            ("admin", "/emergency/admin", "Profiles & Appliance"),
        )
        label = "AI Chat and appliance settings"
        prefix = "Chat:"
    else:
        return ""

    links: list[str] = [f'<span class="subnav-lbl">{html.escape(prefix)}</span>']
    for key, href, text in entries:
        if key == norm:
            is_exact_sub = key == active or (key == "plan" and active == "home")
            curr = ' aria-current="page"' if is_exact_sub else ""
            links.append(
                f'<a href="{html.escape(href, quote=True)}" class="active"{curr}>'
                f"{html.escape(text)}</a>"
            )
        else:
            links.append(f'<a href="{html.escape(href, quote=True)}">{html.escape(text)}</a>')
    joined = "\n      ".join(links)
    return (
        f'\n    <nav class="subnav" aria-label="{html.escape(label, quote=True)}">\n'
        f"      {joined}\n"
        f"    </nav>"
    )


def render_site_header(
    *,
    title: str,
    subtitle: str,
    active: str,
    right_html: str = "",
    show_ai_chat: bool = True,
    extra_class: str = "",
    nav_label: str = "Stormlamp navigation",
    static_site: bool = False,
    static_prefix: str = "./",
) -> str:
    """Render the shared warm-stone Stormlamp header card."""
    cls = f"site-hdr {extra_class}".strip()
    right_block = f"\n      {right_html}" if right_html else ""
    nav_html = render_nav_links(
        active=active,
        show_ai_chat=show_ai_chat,
        static_site=static_site,
        static_prefix=static_prefix,
    )
    subnav_html = "" if static_site else render_section_subnav(active=active)
    return (
        f'<header class="{html.escape(cls, quote=True)}">\n'
        f'    <div class="hdr-top">\n'
        f"      <h1>{html.escape(title)}</h1>{right_block}\n"
        f"    </div>\n"
        f'    <p class="subtitle">{html.escape(subtitle)}</p>\n'
        f'    <nav class="navlinks" aria-label="{html.escape(nav_label, quote=True)}">\n'
        f"      {nav_html}\n"
        f"    </nav>{subnav_html}\n"
        f"  </header>"
    )
