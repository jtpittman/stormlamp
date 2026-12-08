"""Gear catalog loader, strict linter, stale auto-degrader, and deploy-time affiliate rewriter.

Physically isolated in top-level `site/` so self-hosted Stormlamp (`src/stormlamp`
and `Dockerfile.tool-server`) never ships merchant picks or affiliate logic.

The catalog is two files. `gear/gear.toml` says what to buy and what to look for, and
every copy of Stormlamp shows it. `site/gear_catalog.toml` lists current products for
the hosted site, each naming the item and component it belongs to. They are joined
here, then linted and resolved as one catalog.
"""

from __future__ import annotations

import copy
import datetime as dt
import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

RiskClass = Literal["life_safety", "standard"]
EvidenceLevel = Literal["owned", "tested", "spec-only"]
SurfaceName = Literal["prep", "gear"]

ALLOWED_RISK_CLASSES: frozenset[str] = frozenset({"life_safety", "standard"})
ALLOWED_EVIDENCE: frozenset[str] = frozenset({"owned", "tested", "spec-only"})
ALLOWED_SURFACES: frozenset[str] = frozenset({"prep", "gear"})

# Amazon FTC verbatim boilerplate required whenever Amazon affiliate tags are active.
AMAZON_ASSOCIATE_BOILERPLATE = "As an Amazon Associate I earn from qualifying purchases."
FTC_COMMISSION_DISCLOSURE = "We may earn a commission if you buy through this link."
FTC_COMMISSION_DISCLOSURE_PLURAL = (
    "We may earn a commission if you buy through marked links. "
    "Picks are chosen by technical spec first — removing affiliate tags does not change picks or order."
)

# Forbidden query parameter keys (lowercase) in canonical catalog URLs.
FORBIDDEN_QUERY_PARAMS: frozenset[str] = frozenset(
    {
        "tag",
        "ref",
        "ref_",
        "ascsubtag",
        "linkcode",
        "camp",
        "creative",
        "creativeasin",
        "aff_id",
        "affid",
        "affiliate",
        "irclickid",
        "awc",
        "fbclid",
        "gclid",
        "mc_cid",
        "mc_eid",
    }
)

# Forbidden URL shortener / redirector hosts.
URL_SHORTENER_HOSTS: frozenset[str] = frozenset(
    {
        "amzn.to",
        "a.co",
        "bit.ly",
        "tinyurl.com",
        "t.co",
        "goo.gl",
        "ow.ly",
        "rb.gy",
        "shorturl.at",
        "geni.us",
        "shrsl.com",
        "rstyle.me",
        "howl.me",
        "go.skimresources.com",
        "dpbolvw.net",
        "tkqlhce.com",
        "jdoqocy.com",
        "anrdoezrs.net",
    }
)

# Marketplace hosts forbidden on risk_class = "life_safety" items.
MARKETPLACE_HOSTS: frozenset[str] = frozenset(
    {
        "amazon.com",
        "amazon.co.uk",
        "amazon.ca",
        "amazon.de",
        "amazon.fr",
        "amazon.es",
        "amazon.it",
        "amazon.co.jp",
        "ebay.com",
        "aliexpress.com",
        "temu.com",
        "wish.com",
        "shein.com",
        "dhgate.com",
        "walmart.com",
        "etsy.com",
        "mercari.com",
        "poshmark.com",
        "newegg.com",
    }
)

MARKETPLACE_MERCHANT_KEYS: frozenset[str] = frozenset(
    {"amazon", "ebay", "aliexpress", "temu", "wish", "walmart", "etsy", "newegg"}
)

AMAZON_HOSTS: frozenset[str] = frozenset(
    {
        "amazon.com",
        "amazon.co.uk",
        "amazon.ca",
        "amazon.de",
        "amazon.fr",
        "amazon.es",
        "amazon.it",
        "amazon.co.jp",
    }
)

# Forbidden field names anywhere in gear_catalog.toml (no prices, ratings, merchant images, pre-tags).
FORBIDDEN_FIELD_RE = re.compile(
    r"(^|_)(price|cost|msrp|rating|stars?|reviews?|image|img|thumbnail|affiliate|tag)(_|$)",
    re.IGNORECASE,
)

# Disallowed Amazon path-embedded tracking segments like /ref=sr_1_1
AMAZON_PATH_REF_RE = re.compile(r"(^|/)ref=", re.IGNORECASE)

# Disallowed wording anywhere in catalog prose (framing & FTC rules).
FORBIDDEN_PROSE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "commingling framing (use verifiable chain-of-custody/lot traceability instead)",
        re.compile(r"\bcommingl(?:e|ed|ing)\b", re.IGNORECASE),
    ),
    (
        "charity/support-by-shopping wording",
        re.compile(r"support\s+stormlamp\s+by\s+shopping", re.IGNORECASE),
    ),
)

SAFE_TAG_RE = re.compile(r"^[A-Za-z0-9._-]{2,64}$")


@dataclass(frozen=True, slots=True)
class GearPick:
    id: str
    label: str
    merchant: str
    merchant_label: str
    url: str
    evidence: EvidenceLevel
    last_verified: dt.date
    rationale: str


@dataclass(frozen=True, slots=True)
class GearComponent:
    id: str
    name: str
    spec: str
    buy_locally_note: str = ""
    picks: tuple[GearPick, ...] = ()


@dataclass(frozen=True, slots=True)
class GearItem:
    id: str
    surfaces: tuple[SurfaceName, ...]
    title: str
    risk_class: RiskClass
    summary: str
    specs: tuple[str, ...]
    components: tuple[GearComponent, ...]
    prep_item_id: str | None = None
    gear_section: str = "durable_prep"
    chain_of_custody_note: str = ""
    idle_watts: str = ""
    load_watts: str = ""
    stormlamp_mode: str = ""
    tradeoffs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class GearCatalog:
    schema_version: int
    max_verification_age_days: int
    items: tuple[GearItem, ...]


@dataclass(frozen=True, slots=True)
class LintResult:
    errors: tuple[str, ...] = ()
    stale_picks: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.errors


@dataclass(frozen=True, slots=True)
class AffiliateConfig:
    """Deploy-time affiliate tracking configuration read from environment variables."""

    amazon_tag_prep: str = ""
    amazon_tag_gear: str = ""

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> AffiliateConfig:
        source = os.environ if env is None else env
        fallback = source.get("STORMLAMP_AMAZON_TAG", "").strip()
        prep_tag = source.get("STORMLAMP_AMAZON_TAG_PREP", "").strip() or fallback
        gear_tag = source.get("STORMLAMP_AMAZON_TAG_GEAR", "").strip() or fallback
        for name, val in (
            ("STORMLAMP_AMAZON_TAG_PREP", prep_tag),
            ("STORMLAMP_AMAZON_TAG_GEAR", gear_tag),
        ):
            if val and not SAFE_TAG_RE.match(val):
                raise ValueError(f"Invalid affiliate tag syntax in {name}: {val!r}")
        return cls(amazon_tag_prep=prep_tag, amazon_tag_gear=gear_tag)

    def amazon_tag_for(self, surface: SurfaceName) -> str:
        return self.amazon_tag_prep if surface == "prep" else self.amazon_tag_gear

    @property
    def any_amazon_active(self) -> bool:
        return bool(self.amazon_tag_prep or self.amazon_tag_gear)


@dataclass(frozen=True, slots=True)
class ResolvedPick:
    id: str
    label: str
    merchant: str
    merchant_label: str
    url: str
    canonical_url: str
    evidence: EvidenceLevel
    last_verified: str
    rationale: str
    is_paid_link: bool
    affiliate_network: str | None
    rel: str


@dataclass(frozen=True, slots=True)
class ResolvedComponent:
    id: str
    name: str
    spec: str
    buy_locally_note: str
    picks: tuple[ResolvedPick, ...]
    degraded_stale_count: int = 0

    @property
    def is_specs_only(self) -> bool:
        return len(self.picks) == 0


@dataclass(frozen=True, slots=True)
class ResolvedItem:
    id: str
    surfaces: tuple[SurfaceName, ...]
    title: str
    risk_class: RiskClass
    summary: str
    specs: tuple[str, ...]
    components: tuple[ResolvedComponent, ...]
    prep_item_id: str | None
    gear_section: str
    chain_of_custody_note: str
    idle_watts: str
    load_watts: str
    stormlamp_mode: str
    tradeoffs: tuple[str, ...]
    has_paid_links: bool = False
    has_amazon_paid_links: bool = False
    degraded_stale_count: int = 0

    @property
    def total_picks(self) -> int:
        return sum(len(c.picks) for c in self.components)


@dataclass(frozen=True, slots=True)
class ResolvedSurfaceCatalog:
    surface: SurfaceName
    items: tuple[ResolvedItem, ...]
    has_paid_links: bool
    has_amazon_paid_links: bool
    stale_degraded_picks: tuple[str, ...] = field(default_factory=tuple)


def _normalize_host(hostname: str | None) -> str:
    if not hostname:
        return ""
    host = hostname.strip().lower().rstrip(".")
    for prefix in ("www.", "m.", "smile."):
        if host.startswith(prefix):
            host = host[len(prefix) :]
    return host


def _check_forbidden_keys(obj: Any, path: str, errors: list[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_str = str(k)
            if FORBIDDEN_FIELD_RE.search(key_str):
                errors.append(
                    f"{path}.{key_str}: forbidden catalog field "
                    "(prices, ratings, merchant images, and pre-tagged affiliate fields are disallowed)"
                )
            _check_forbidden_keys(v, f"{path}.{key_str}", errors)
    elif isinstance(obj, list):
        for idx, elem in enumerate(obj):
            _check_forbidden_keys(elem, f"{path}[{idx}]", errors)


def _check_forbidden_prose(text: str, path: str, errors: list[str]) -> None:
    for label, pattern in FORBIDDEN_PROSE_PATTERNS:
        if pattern.search(text):
            errors.append(f"{path}: disallowed {label}")


def _validate_canonical_url(
    url: str,
    *,
    risk_class: str,
    merchant: str,
    path: str,
    errors: list[str],
) -> None:
    raw = url.strip()
    if not raw:
        errors.append(f"{path}: pick url cannot be empty")
        return
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https":
        errors.append(f"{path}: pick url must use https:// (got {raw!r})")
        return
    host = _normalize_host(parsed.hostname)
    if not host or "." not in host:
        errors.append(f"{path}: pick url must have a valid hostname (got {raw!r})")
        return
    if host in URL_SHORTENER_HOSTS:
        errors.append(f"{path}: URL shortener/redirector host '{host}' is forbidden")
    if AMAZON_PATH_REF_RE.search(parsed.path):
        errors.append(f"{path}: tracking path segment '/ref=' is forbidden in canonical catalog URLs")
    for qk, _qv in parse_qsl(parsed.query, keep_blank_values=True):
        kl = qk.strip().lower()
        if kl in FORBIDDEN_QUERY_PARAMS or kl.startswith("utm_"):
            errors.append(f"{path}: forbidden tracking/affiliate query parameter '{qk}' in catalog URL")
    if risk_class == "life_safety":
        if host in MARKETPLACE_HOSTS or any(host.endswith("." + mh) for mh in MARKETPLACE_HOSTS):
            errors.append(
                f"{path}: marketplace URL '{host}' is forbidden on risk_class='life_safety' items "
                "(use manufacturer direct or authorized distributors for verifiable chain-of-custody)"
            )
        if merchant.strip().lower() in MARKETPLACE_MERCHANT_KEYS:
            errors.append(
                f"{path}: marketplace merchant '{merchant}' is forbidden on risk_class='life_safety' items"
            )


def lint_raw_catalog_data(
    raw: dict[str, Any],
    *,
    today: dt.date | None = None,
) -> LintResult:
    """Validate raw parsed TOML catalog structure, URL hygiene, safety rules, and freshness."""
    errors: list[str] = []
    stale_picks: list[str] = []
    ref_today = today if today is not None else dt.date.today()

    _check_forbidden_keys(raw, "catalog", errors)

    schema_version = raw.get("schema_version")
    if schema_version != 1:
        errors.append(f"catalog.schema_version: expected 1, got {schema_version!r}")

    max_age_raw = raw.get("max_verification_age_days", 180)
    if isinstance(max_age_raw, bool) or not isinstance(max_age_raw, int) or max_age_raw < 1:
        errors.append(
            f"catalog.max_verification_age_days: must be a positive integer (got {max_age_raw!r})"
        )
        max_age = 180
    else:
        max_age = max_age_raw

    raw_items = raw.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        errors.append("catalog.items: must be a non-empty list of [[items]] tables")
        return LintResult(errors=tuple(errors), stale_picks=tuple(stale_picks))

    seen_item_ids: set[str] = set()
    seen_prep_ids: set[str] = set()

    for idx, item in enumerate(raw_items):
        ipath = f"items[{idx}]"
        if not isinstance(item, dict):
            errors.append(f"{ipath}: must be a table")
            continue
        item_id = str(item.get("id", "")).strip()
        if not item_id:
            errors.append(f"{ipath}.id: required")
        elif item_id in seen_item_ids:
            errors.append(f"{ipath}.id: duplicate item id {item_id!r}")
        else:
            seen_item_ids.add(item_id)
            ipath = f"items[{item_id}]"

        surfaces = item.get("surfaces")
        if not isinstance(surfaces, list) or not surfaces:
            errors.append(f"{ipath}.surfaces: must be a non-empty list of 'prep'/'gear'")
            norm_surfaces: list[str] = []
        else:
            norm_surfaces = [str(s).strip().lower() for s in surfaces]
            for s in norm_surfaces:
                if s not in ALLOWED_SURFACES:
                    errors.append(f"{ipath}.surfaces: invalid surface {s!r}")

        prep_item_id = item.get("prep_item_id")
        if "prep" in norm_surfaces:
            if not isinstance(prep_item_id, str) or not prep_item_id.strip():
                errors.append(f"{ipath}.prep_item_id: required when 'prep' is in surfaces")
            else:
                pid = prep_item_id.strip()
                if pid in seen_prep_ids:
                    errors.append(f"{ipath}.prep_item_id: duplicate prep_item_id {pid!r}")
                seen_prep_ids.add(pid)

        risk_class = str(item.get("risk_class", "")).strip().lower()
        if risk_class not in ALLOWED_RISK_CLASSES:
            errors.append(f"{ipath}.risk_class: must be 'life_safety' or 'standard' (got {risk_class!r})")

        title = str(item.get("title", "")).strip()
        summary = str(item.get("summary", "")).strip()
        if not title:
            errors.append(f"{ipath}.title: required")
        if not summary:
            errors.append(f"{ipath}.summary: required")
        _check_forbidden_prose(title, f"{ipath}.title", errors)
        _check_forbidden_prose(summary, f"{ipath}.summary", errors)

        specs = item.get("specs")
        if (
            not isinstance(specs, list)
            or not specs
            or not all(isinstance(s, str) and s.strip() for s in specs)
        ):
            errors.append(f"{ipath}.specs: must be a non-empty list of technical spec strings")
        else:
            for s_idx, s_txt in enumerate(specs):
                _check_forbidden_prose(s_txt, f"{ipath}.specs[{s_idx}]", errors)

        coc_note = str(item.get("chain_of_custody_note", "")).strip()
        if risk_class == "life_safety" and not coc_note:
            errors.append(
                f"{ipath}.chain_of_custody_note: required on risk_class='life_safety' items"
            )
        if coc_note:
            _check_forbidden_prose(coc_note, f"{ipath}.chain_of_custody_note", errors)

        tradeoffs = item.get("tradeoffs", [])
        if isinstance(tradeoffs, list):
            for t_idx, t_txt in enumerate(tradeoffs):
                _check_forbidden_prose(str(t_txt), f"{ipath}.tradeoffs[{t_idx}]", errors)

        components = item.get("components")
        if not isinstance(components, list) or not components:
            errors.append(f"{ipath}.components: must be a non-empty list of components")
            continue

        seen_comp_ids: set[str] = set()
        for c_idx, comp in enumerate(components):
            cpath = f"{ipath}.components[{c_idx}]"
            if not isinstance(comp, dict):
                errors.append(f"{cpath}: must be a table")
                continue
            cid = str(comp.get("id", "")).strip()
            if not cid:
                errors.append(f"{cpath}.id: required")
            elif cid in seen_comp_ids:
                errors.append(f"{cpath}.id: duplicate component id {cid!r}")
            else:
                seen_comp_ids.add(cid)
                cpath = f"{ipath}.components[{cid}]"

            cname = str(comp.get("name", "")).strip()
            cspec = str(comp.get("spec", "")).strip()
            buy_locally = str(comp.get("buy_locally_note", "")).strip()
            if not cname:
                errors.append(f"{cpath}.name: required")
            if not cspec:
                errors.append(f"{cpath}.spec: required")
            _check_forbidden_prose(cname, f"{cpath}.name", errors)
            _check_forbidden_prose(cspec, f"{cpath}.spec", errors)
            _check_forbidden_prose(buy_locally, f"{cpath}.buy_locally_note", errors)

            picks = comp.get("picks", [])
            if not isinstance(picks, list):
                errors.append(f"{cpath}.picks: must be a list")
                continue
            if not picks and not buy_locally:
                errors.append(
                    f"{cpath}: zero-pick component must include a buy_locally_note "
                    "explaining local sourcing"
                )

            seen_pick_ids: set[str] = set()
            for p_idx, pick in enumerate(picks):
                ppath = f"{cpath}.picks[{p_idx}]"
                if not isinstance(pick, dict):
                    errors.append(f"{ppath}: must be a table")
                    continue
                pid = str(pick.get("id", "")).strip()
                if not pid:
                    errors.append(f"{ppath}.id: required")
                elif pid in seen_pick_ids:
                    errors.append(f"{ppath}.id: duplicate pick id {pid!r}")
                else:
                    seen_pick_ids.add(pid)
                    ppath = f"{cpath}.picks[{pid}]"

                label = str(pick.get("label", "")).strip()
                merchant = str(pick.get("merchant", "")).strip().lower()
                merchant_label = str(pick.get("merchant_label", "")).strip()
                url = str(pick.get("url", "")).strip()
                evidence = str(pick.get("evidence", "")).strip().lower()
                last_verified_raw = str(pick.get("last_verified", "")).strip()
                rationale = str(pick.get("rationale", "")).strip()

                if not label:
                    errors.append(f"{ppath}.label: required")
                if not merchant:
                    errors.append(f"{ppath}.merchant: required")
                if not merchant_label:
                    errors.append(f"{ppath}.merchant_label: required")
                if not rationale:
                    errors.append(f"{ppath}.rationale: required")
                _check_forbidden_prose(label, f"{ppath}.label", errors)
                _check_forbidden_prose(rationale, f"{ppath}.rationale", errors)

                if evidence not in ALLOWED_EVIDENCE:
                    errors.append(
                        f"{ppath}.evidence: must be one of {sorted(ALLOWED_EVIDENCE)} (got {evidence!r})"
                    )

                try:
                    verified_date = dt.date.fromisoformat(last_verified_raw)
                except ValueError:
                    errors.append(
                        f"{ppath}.last_verified: must be ISO YYYY-MM-DD (got {last_verified_raw!r})"
                    )
                else:
                    age_days = (ref_today - verified_date).days
                    if age_days > max_age:
                        stale_picks.append(
                            f"{ppath}: last_verified {last_verified_raw} is {age_days} days old "
                            f"(exceeds max {max_age} days; auto-degrades to specs-only)"
                        )

                _validate_canonical_url(
                    url,
                    risk_class=risk_class,
                    merchant=merchant,
                    path=f"{ppath}.url",
                    errors=errors,
                )

    return LintResult(errors=tuple(errors), stale_picks=tuple(stale_picks))


DEFAULT_GEAR_SPECS_PATH = Path(__file__).resolve().parents[2] / "gear" / "gear.toml"


def join_picks_to_gear(gear_raw: dict[str, Any], picks_raw: dict[str, Any]) -> dict[str, Any]:
    """Join the products in `gear_catalog.toml` to the items in `gear.toml`.

    Returns one catalog with each component's `picks` nested under it, in the order written.
    """
    if "items" in picks_raw:
        raise ValueError(
            "gear_catalog.toml: [[items]] tables belong in gear/gear.toml. This file lists "
            "[[picks]] only, each with the `item` and `component` it belongs to."
        )
    items = copy.deepcopy(gear_raw.get("items", []))
    components = {
        (item.get("id"), comp.get("id")): comp
        for item in items
        if isinstance(item, dict)
        for comp in item.get("components", [])
        if isinstance(comp, dict)
    }
    errors: list[str] = []
    for n, pick_raw in enumerate(picks_raw.get("picks", [])):
        pick = dict(pick_raw)
        key = (pick.pop("item", None), pick.pop("component", None))
        if key not in components:
            errors.append(
                f"picks[{n}] ({pick.get('id', '?')}): no item {key[0]!r} with component "
                f"{key[1]!r} in gear/gear.toml"
            )
            continue
        components[key].setdefault("picks", []).append(pick)
    if errors:
        raise ValueError("gear_catalog.toml does not match gear/gear.toml:\n- " + "\n- ".join(errors))
    joined = {k: v for k, v in picks_raw.items() if k != "picks"}
    joined["items"] = items
    return joined


def read_catalog_raw(catalog_path: Path, *, specs_path: Path | None = None) -> dict[str, Any]:
    """Read `gear_catalog.toml` and the gear list it adds products to, joined as one catalog."""
    picks_raw = tomllib.loads(catalog_path.read_text(encoding="utf-8"))
    gear_path = specs_path if specs_path is not None else DEFAULT_GEAR_SPECS_PATH
    gear_raw = tomllib.loads(gear_path.read_text(encoding="utf-8"))
    return join_picks_to_gear(gear_raw, picks_raw)


def lint_catalog_file(
    catalog_path: Path,
    *,
    specs_path: Path | None = None,
    today: dt.date | None = None,
) -> LintResult:
    """Parse and lint a gear_catalog.toml file, joined to the gear list."""
    return lint_raw_catalog_data(read_catalog_raw(catalog_path, specs_path=specs_path), today=today)


def load_gear_catalog(
    catalog_path: Path,
    *,
    specs_path: Path | None = None,
    today: dt.date | None = None,
    strict_freshness: bool = False,
) -> tuple[GearCatalog, LintResult]:
    """Load `site/gear_catalog.toml` joined to `gear/gear.toml`, raising ValueError on lint errors."""
    raw = read_catalog_raw(catalog_path, specs_path=specs_path)
    lint = lint_raw_catalog_data(raw, today=today)
    if not lint.ok:
        raise ValueError("Gear catalog lint failed:\n- " + "\n- ".join(lint.errors))
    if strict_freshness and lint.stale_picks:
        raise ValueError("Gear catalog has stale picks:\n- " + "\n- ".join(lint.stale_picks))

    items: list[GearItem] = []
    for item_raw in raw["items"]:
        components: list[GearComponent] = []
        for comp_raw in item_raw["components"]:
            picks: list[GearPick] = []
            for p_raw in comp_raw.get("picks", []):
                ev_str = str(p_raw["evidence"]).strip().lower()
                evidence: EvidenceLevel = ev_str  # type: ignore[assignment]
                picks.append(
                    GearPick(
                        id=str(p_raw["id"]).strip(),
                        label=str(p_raw["label"]).strip(),
                        merchant=str(p_raw["merchant"]).strip().lower(),
                        merchant_label=str(p_raw["merchant_label"]).strip(),
                        url=str(p_raw["url"]).strip(),
                        evidence=evidence,
                        last_verified=dt.date.fromisoformat(str(p_raw["last_verified"]).strip()),
                        rationale=str(p_raw["rationale"]).strip(),
                    )
                )
            components.append(
                GearComponent(
                    id=str(comp_raw["id"]).strip(),
                    name=str(comp_raw["name"]).strip(),
                    spec=str(comp_raw["spec"]).strip(),
                    buy_locally_note=str(comp_raw.get("buy_locally_note", "")).strip(),
                    picks=tuple(picks),
                )
            )
        rc_str = str(item_raw["risk_class"]).strip().lower()
        risk_class: RiskClass = rc_str  # type: ignore[assignment]
        surfaces_list: list[SurfaceName] = [
            str(s).strip().lower()  # type: ignore[misc]
            for s in item_raw["surfaces"]
        ]
        prep_id_raw = item_raw.get("prep_item_id")
        prep_item_id = (
            str(prep_id_raw).strip()
            if isinstance(prep_id_raw, str) and prep_id_raw.strip()
            else None
        )
        items.append(
            GearItem(
                id=str(item_raw["id"]).strip(),
                surfaces=tuple(surfaces_list),
                title=str(item_raw["title"]).strip(),
                risk_class=risk_class,
                summary=str(item_raw["summary"]).strip(),
                specs=tuple(str(s).strip() for s in item_raw["specs"]),
                components=tuple(components),
                prep_item_id=prep_item_id,
                gear_section=str(item_raw.get("gear_section", "durable_prep")).strip(),
                chain_of_custody_note=str(item_raw.get("chain_of_custody_note", "")).strip(),
                idle_watts=str(item_raw.get("idle_watts", "")).strip(),
                load_watts=str(item_raw.get("load_watts", "")).strip(),
                stormlamp_mode=str(item_raw.get("stormlamp_mode", "")).strip(),
                tradeoffs=tuple(str(t).strip() for t in item_raw.get("tradeoffs", [])),
            )
        )

    catalog = GearCatalog(
        schema_version=int(raw["schema_version"]),
        max_verification_age_days=int(raw.get("max_verification_age_days", 180)),
        items=tuple(items),
    )
    return catalog, lint


def rewrite_pick_url(
    pick: GearPick,
    *,
    surface: SurfaceName,
    affiliate: AffiliateConfig,
) -> ResolvedPick:
    """Apply deploy-time merchant affiliate rewriting without changing picks or order."""
    parsed = urlparse(pick.url)
    host = _normalize_host(parsed.hostname)
    amazon_tag = affiliate.amazon_tag_for(surface)

    if amazon_tag and (pick.merchant == "amazon" or host in AMAZON_HOSTS):
        params = parse_qsl(parsed.query, keep_blank_values=True)
        params.append(("tag", amazon_tag))
        tagged_url = urlunparse(parsed._replace(query=urlencode(params)))
        return ResolvedPick(
            id=pick.id,
            label=pick.label,
            merchant=pick.merchant,
            merchant_label=pick.merchant_label,
            url=tagged_url,
            canonical_url=pick.url,
            evidence=pick.evidence,
            last_verified=pick.last_verified.isoformat(),
            rationale=pick.rationale,
            is_paid_link=True,
            affiliate_network="amazon",
            rel="sponsored nofollow noopener",
        )

    return ResolvedPick(
        id=pick.id,
        label=pick.label,
        merchant=pick.merchant,
        merchant_label=pick.merchant_label,
        url=pick.url,
        canonical_url=pick.url,
        evidence=pick.evidence,
        last_verified=pick.last_verified.isoformat(),
        rationale=pick.rationale,
        is_paid_link=False,
        affiliate_network=None,
        rel="nofollow noopener",
    )


def resolve_catalog_for_surface(
    catalog: GearCatalog,
    *,
    surface: SurfaceName,
    affiliate: AffiliateConfig,
    today: dt.date | None = None,
) -> ResolvedSurfaceCatalog:
    """Resolve catalog items for a public surface, auto-degrading stale picks to specs-only."""
    ref_today = today if today is not None else dt.date.today()
    resolved_items: list[ResolvedItem] = []
    degraded_paths: list[str] = []
    any_paid = False
    any_amazon_paid = False

    for item in catalog.items:
        if surface not in item.surfaces:
            continue
        resolved_components: list[ResolvedComponent] = []
        item_paid = False
        item_amazon_paid = False
        item_stale_count = 0

        for comp in item.components:
            fresh_picks: list[ResolvedPick] = []
            comp_stale = 0
            for pick in comp.picks:
                age_days = (ref_today - pick.last_verified).days
                if age_days > catalog.max_verification_age_days:
                    comp_stale += 1
                    item_stale_count += 1
                    degraded_paths.append(f"{item.id}.{comp.id}.{pick.id}")
                    continue
                rpick = rewrite_pick_url(pick, surface=surface, affiliate=affiliate)
                if rpick.is_paid_link:
                    item_paid = True
                    any_paid = True
                    if rpick.affiliate_network == "amazon":
                        item_amazon_paid = True
                        any_amazon_paid = True
                fresh_picks.append(rpick)

            buy_note = comp.buy_locally_note
            if not fresh_picks and comp_stale > 0 and not buy_note:
                buy_note = (
                    "Specs-only while product verification is refreshed — "
                    "match the technical criteria above locally or from an authorized dealer."
                )

            resolved_components.append(
                ResolvedComponent(
                    id=comp.id,
                    name=comp.name,
                    spec=comp.spec,
                    buy_locally_note=buy_note,
                    picks=tuple(fresh_picks),
                    degraded_stale_count=comp_stale,
                )
            )

        resolved_items.append(
            ResolvedItem(
                id=item.id,
                surfaces=item.surfaces,
                title=item.title,
                risk_class=item.risk_class,
                summary=item.summary,
                specs=item.specs,
                components=tuple(resolved_components),
                prep_item_id=item.prep_item_id,
                gear_section=item.gear_section,
                chain_of_custody_note=item.chain_of_custody_note,
                idle_watts=item.idle_watts,
                load_watts=item.load_watts,
                stormlamp_mode=item.stormlamp_mode,
                tradeoffs=item.tradeoffs,
                has_paid_links=item_paid,
                has_amazon_paid_links=item_amazon_paid,
                degraded_stale_count=item_stale_count,
            )
        )

    return ResolvedSurfaceCatalog(
        surface=surface,
        items=tuple(resolved_items),
        has_paid_links=any_paid,
        has_amazon_paid_links=any_amazon_paid,
        stale_degraded_picks=tuple(degraded_paths),
    )
