"""The planning pages as the hosted site and its offline .zip show them.

The pages themselves are drawn by `stormlamp.plans`, which the self-hosted app
shares. This module says how the two hosted copies frame them: the public
navigation and offline download link, or the files of the offline .zip.
"""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from stormlamp import plans as _plans
from stormlamp.plans import (
    PlanSite,
    home_blocks,
    iter_plan_items,
    load_plans,
    part_note_claims,
    texts_needing_sources,
)
from stormlamp_site.sources import normalize_base_path
from stormlamp_site.templates import (
    GITHUB_REPO_URL,
    render_offline_download_link,
    render_offline_header,
    render_public_header,
)

__all__ = [
    "OFFLINE_FILES",
    "home_blocks",
    "iter_plan_items",
    "load_plans",
    "part_note_claims",
    "render_home_page",
    "render_leave_page",
    "render_stay_page",
    "texts_needing_sources",
]

# Pages of the offline .zip, keyed by their path on the public site.
OFFLINE_FILES: dict[str, str] = {
    "stay/": "stay.html",
    "leave/": "leave.html",
    "prep/": "supply-planner.html",
    "calc/": "calculators.html",
    "binder/": "cards.html",
}

_SELF_HOST_HTML = (Path(__file__).resolve().parent / "assets" / "home_self_host.html").read_text(
    encoding="utf-8"
)


def _site(base_path: str, offline: bool) -> PlanSite:
    if offline:
        # The .zip has no home page, so each plan page carries the situation questions itself.
        return PlanSite(
            header=render_offline_header,
            pages=OFFLINE_FILES,
            plain_sources=True,
            footer_end="Offline copy",
        )
    base = normalize_base_path(base_path)
    download = render_offline_download_link(base_path=base)

    def header(*, title: str, subtitle: str, active: str) -> str:
        return render_public_header(title=title, subtitle=subtitle, active=active, base_path=base)

    return PlanSite(
        header=header,
        base=base,
        questions_href=base,
        download_html=download,
        footer_end=download,
    )


def render_stay_page(plans: dict[str, Any], *, base_path: str = "/", offline: bool = False) -> str:
    """Render the stay plan. `offline=True` renders `stay.html` for the offline .zip."""
    return _plans.render_stay_page(plans, _site(base_path, offline))


def render_leave_page(plans: dict[str, Any], *, base_path: str = "/", offline: bool = False) -> str:
    """Render the leave plan. `offline=True` renders `leave.html` for the offline .zip."""
    return _plans.render_leave_page(plans, _site(base_path, offline))


def render_home_page(plans: dict[str, Any], *, base_path: str = "/") -> str:
    site = _site(base_path, offline=False)
    self_host = _SELF_HOST_HTML.format(
        github=html.escape(GITHUB_REPO_URL, quote=True),
        gear=html.escape(site.href("gear/"), quote=True),
        download=site.download_html.replace("<a ", '<a class="btn" ', 1),
    )
    return _plans.render_home_page(
        plans,
        site,
        page_title="Stormlamp | Prepare your household for months without power, water, or stores",
        header_title="Stormlamp",
        header_subtitle=(
            "Free household planning tools, and an offline library for when the internet is down."
        ),
        self_host_html=self_host,
    )
