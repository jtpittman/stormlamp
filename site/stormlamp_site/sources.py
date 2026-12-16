"""Primary-source doc_id resolver for the public static Stormlamp site.

Maps `doc_id` references from `prep_ui.py` and `calc_ui.py` to upstream official
primary-source URLs declared in `manifest.toml` (with `#page=N` anchors) so the
public static build never ships dead `/emergency/reader/...` or `/emergency/search`
links. Calculators without an upstream PDF source are handled explicitly.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from stormlamp.manifest import ManifestArtifact, load_manifest


def normalize_base_path(base_path: str) -> str:
    """Normalize a site base path to always start and end with '/'."""
    cleaned = base_path.strip()
    if not cleaned or cleaned == "/":
        return "/"
    if not cleaned.startswith("/"):
        cleaned = "/" + cleaned
    if not cleaned.endswith("/"):
        cleaned = cleaned + "/"
    return cleaned


@dataclass(frozen=True, slots=True)
class ResolvedSource:
    doc_id: str
    title: str
    href: str
    page: int | None
    is_external: bool


class SourceResolver:
    """Resolve Stormlamp `doc_id` entries to upstream primary-source URLs in `manifest.toml`."""

    def __init__(self, manifest_path: Path, *, base_path: str = "/") -> None:
        self.base_path = normalize_base_path(base_path)
        manifest = load_manifest(manifest_path)
        self._artifacts: dict[str, ManifestArtifact] = {}
        for pack in manifest.packs:
            for art in pack.artifacts:
                self._artifacts[art.doc_id] = art

    def resolve_doc(self, doc_id: str, *, page: int | None = None) -> ResolvedSource:
        if doc_id == "golden-minute-binder":
            return ResolvedSource(
                doc_id=doc_id,
                title="Stormlamp Printable Emergency Cards",
                href=f"{self.base_path}binder/",
                page=None,
                is_external=False,
            )

        art = self._artifacts.get(doc_id)
        if art is None:
            raise KeyError(f"Unknown doc_id {doc_id!r} not found in manifest.toml")
        if not art.url.startswith("https://"):
            raise ValueError(
                f"doc_id {doc_id!r} has non-HTTPS upstream URL {art.url!r}; "
                "cannot link directly on public static site"
            )
        href = f"{art.url}#page={page}" if (page is not None and page >= 1) else art.url
        return ResolvedSource(
            doc_id=doc_id,
            title=art.title or doc_id,
            href=href,
            page=page,
            is_external=True,
        )

    def link_html(
        self,
        href: str,
        label: str,
        *,
        css_class: str = "",
        external: bool = False,
    ) -> str:
        cls_attr = f' class="{html.escape(css_class, quote=True)}"' if css_class else ""
        if external:
            return (
                f'<a{cls_attr} href="{html.escape(href, quote=True)}" '
                f'target="_blank" rel="noopener">{html.escape(label)}</a>'
            )
        return f'<a{cls_attr} href="{html.escape(href, quote=True)}">{html.escape(label)}</a>'

    def doc_link_html(
        self,
        doc_id: str,
        label: str,
        *,
        page: int | None = None,
        css_class: str = "",
    ) -> str:
        resolved = self.resolve_doc(doc_id, page=page)
        return self.link_html(
            resolved.href,
            label,
            css_class=css_class,
            external=resolved.is_external,
        )


def build_public_prep_reference_bars(resolver: SourceResolver) -> dict[str, str]:
    """Build upstream primary-source and base-path-aware reference bars for public `/prep/`."""
    b = resolver.base_path
    water_links = [
        resolver.link_html(f"{b}calc/#water", "Water Chlorination Calculator"),
        resolver.doc_link_html(
            "epa-emergency-water",
            "EPA Water Disinfection Table (PDF, p. 2)",
            page=2,
        ),
        resolver.doc_link_html(
            "fema-food-water-emergency",
            "FEMA/Red Cross Water Guide (PDF)",
            page=1,
        ),
    ]
    food_links = [
        resolver.doc_link_html(
            "fema-food-water-emergency",
            "FEMA/Red Cross Food Guide (PDF)",
            page=1,
        ),
        resolver.doc_link_html(
            "usda-home-canning-539",
            "USDA Complete Guide to Home Canning (PDF)",
            page=1,
        ),
    ]
    health_links = [
        resolver.link_html(f"{b}calc/#ors", "ORS Rehydration Calculator"),
        resolver.link_html(f"{b}calc/#dosing", "mg/kg Dosing Calculator"),
        resolver.link_html(f"{b}binder/", "Printable Emergency Cards"),
        resolver.doc_link_html(
            "who-pocket-pediatrics",
            "WHO Pocket Book of Pediatrics (PDF)",
            page=1,
        ),
        resolver.doc_link_html(
            "msf-essential-drugs",
            "MSF Essential Drugs (PDF)",
            page=1,
        ),
    ]
    power_links = [
        resolver.link_html(f"{b}calc/#power", "Battery & Solar Calculator"),
        resolver.link_html(f"{b}binder/", "Printable Prep Cards"),
        resolver.link_html(f"{b}gear/#power-ups", "LiFePO4 & Hardware Guide"),
        resolver.doc_link_html(
            "dhs-nifog",
            "DHS CISA NIFOG Radio Guide (PDF)",
            page=1,
        ),
    ]
    sep = " &middot; "
    return {
        "water": sep.join(water_links),
        "food": sep.join(food_links),
        "calories": " and ".join(
            [
                resolver.link_html("https://fdc.nal.usda.gov/", "USDA FoodData Central", external=True),
                resolver.link_html(
                    "https://www.fda.gov/food/nutrition-facts-label/how-understand-and-use-nutrition-facts-label",
                    "the FDA Nutrition Facts label guide",
                    external=True,
                ),
            ]
        ),
        "can_sizes": " and ".join(
            [
                resolver.link_html(
                    "https://spendsmart.extension.iastate.edu/pantry-picks/beans/",
                    "Iowa State Extension on beans",
                    external=True,
                ),
                resolver.link_html(
                    "https://extension.uga.edu/content/dam/extension/topic-areas/timely-topics/"
                    "emergencies-and-disasters/Storing%20Food%20For%20Emergencies.pdf#page=1",
                    "UGA Extension on emergency food storage",
                    external=True,
                ),
            ]
        ),
        "health": sep.join(health_links),
        "power": sep.join(power_links),
    }


def build_public_calc_reference_bars(resolver: SourceResolver) -> dict[str, str]:
    """Build upstream primary-source reference bars for public `/calc/`.

    Every calculator with a `manifest.toml` PDF resolves to its direct upstream
    URL (`#page=N`). Calculator 5 (LiFePO4 Power) has no single upstream agency
    PDF and is surfaced explicitly alongside Printable Prep Cards (Card O1) and
    the Hardware & Power Guide.
    """
    b = resolver.base_path
    sep = " &middot; "

    water_links = [
        resolver.doc_link_html(
            "epa-emergency-water",
            "EPA Emergency Water Disinfection Table (PDF, p. 2)",
            page=2,
            css_class="ref-link",
        ),
    ]
    ors_links = [
        resolver.doc_link_html(
            "who-pocket-pediatrics",
            "WHO Pocket Book of Hospital Care for Children (PDF)",
            page=1,
            css_class="ref-link",
        ),
    ]
    dosing_links = [
        resolver.doc_link_html(
            "msf-essential-drugs",
            "MSF Essential Drugs Practical Guidelines (PDF)",
            page=1,
            css_class="ref-link",
        ),
        resolver.doc_link_html(
            "who-pocket-pediatrics",
            "WHO Pocket Book of Pediatrics (PDF)",
            page=1,
            css_class="ref-link",
        ),
    ]
    canning_links = [
        resolver.doc_link_html(
            "usda-home-canning-539",
            "USDA Canning Altitude Table (PDF, p. 35)",
            page=35,
            css_class="ref-link",
        ),
        resolver.doc_link_html(
            "usda-home-canning-539",
            "USDA Botulism Safety Boil (PDF, p. 5)",
            page=5,
            css_class="ref-link",
        ),
    ]
    # Explicit handling for LiFePO4 Power calculator (no single upstream agency PDF).
    power_links = [
        resolver.link_html(
            f"{b}binder/",
            "Printable Prep Cards (Card O1: Power & LiFePO4)",
            css_class="ref-link",
        ),
        resolver.link_html(
            f"{b}gear/#power-ups",
            "LiFePO4 UPS & Solar Specs",
            css_class="ref-link",
        ),
        (
            '<span class="ref-note">'
            "Based on standard battery math (Wh, depth of discharge, inverter efficiency, "
            "32&deg;F (0&deg;C) LiFePO4 charge cutoff); verify against your battery and inverter manuals."
            "</span>"
        ),
    ]
    return {
        "water": sep.join(water_links),
        "ors": sep.join(ors_links),
        "dosing": sep.join(dosing_links),
        "canning": sep.join(canning_links),
        "power": sep.join(power_links),
    }


# Sources behind the Supply Planner's go bag notes, by their label in `plans/plans.toml`.
# The planner itself stays link-free (it also ships in the air-gapped app), so the public site
# and the offline bundle pass this list in through the page's reference slots.
PREP_GO_BAG_SOURCE_LABELS: tuple[str, ...] = (
    "Human Rights Watch: Mariupol report",
    "UNICEF Ukraine: safety backpacks",
    "AJPH 2006: Katrina evacuees in Houston shelters",
    "Banco de Espa\u00f1a: 2025 blackout and payments",
    "France 24: Sudanese flee to Egypt (2023)",
    "Tribun: what displaced Ukrainians regret leaving",
    "NPR: leaving Ukraine by train (2022)",
    "Ready.gov: Evacuation",
    "Otago Daily Times: Christchurch phone data (2011)",
    "ICRC: information for people affected by the conflict in Ukraine",
)


def _plan_source_urls(node: Any, found: dict[str, str]) -> dict[str, str]:
    """Collect every `{label, url}` pair in the plans data."""
    if isinstance(node, dict):
        if isinstance(node.get("label"), str) and isinstance(node.get("url"), str):
            found.setdefault(node["label"], node["url"])
        for value in node.values():
            _plan_source_urls(value, found)
    elif isinstance(node, list):
        for value in node:
            _plan_source_urls(value, found)
    return found


def build_prep_go_bag_sources_html(plans: dict[str, Any], *, offline: bool = False) -> str:
    """The folded "Sources" list under the Supply Planner's go bag checklist.

    Offline, each address is shown as text to look up later, as on the plan pages.
    """
    urls = _plan_source_urls(plans, {})
    missing = [label for label in PREP_GO_BAG_SOURCE_LABELS if label not in urls]
    if missing:
        raise KeyError(f"Go bag sources not found in plans/plans.toml: {missing}")
    items = []
    for label in PREP_GO_BAG_SOURCE_LABELS:
        url = urls[label]
        if offline:
            bare = re.sub(r"^https?://(www\.)?", "", url)
            items.append(f"<li>{html.escape(label)} <span>{html.escape(bare)}</span></li>")
        else:
            items.append(
                f'<li><a href="{html.escape(url, quote=True)}" target="_blank" '
                f'rel="noopener">{html.escape(label)}</a></li>'
            )
    return (
        f'<details class="sources"><summary>Sources ({len(items)})</summary>'
        f"<ul>{''.join(items)}</ul></details>"
    )
