"""Tests for Stormlamp public static site isolation, gear catalog linter, and affiliate invariants."""

from __future__ import annotations

import copy
import datetime as dt
import html
import re
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from stormlamp.binder import render_interactive_binder_html
from stormlamp.calc_ui import render_calculators_page
from stormlamp.config import load_settings, repo_root
from stormlamp.manifest import load_binder_modules_and_cards
from stormlamp.prep_ui import render_prep_planner_page
from stormlamp.server import create_app

_SITE_DIR = repo_root() / "site"
if str(_SITE_DIR) not in sys.path:
    sys.path.insert(0, str(_SITE_DIR))

from stormlamp_site.builder import build_public_site  # noqa: E402
from stormlamp_site.catalog import (  # noqa: E402
    AMAZON_ASSOCIATE_BOILERPLATE,
    AffiliateConfig,
    lint_catalog_file,
    lint_raw_catalog_data,
    load_gear_catalog,
    resolve_catalog_for_surface,
)
from stormlamp_site.sources import SourceResolver  # noqa: E402
from stormlamp_site.templates import compute_script_csp_hashes  # noqa: E402


def _base_valid_raw_catalog() -> dict[str, object]:
    return {
        "schema_version": 1,
        "max_verification_age_days": 180,
        "items": [
            {
                "id": "radio",
                "surfaces": ["prep", "gear"],
                "prep_item_id": "radio",
                "gear_section": "durable_prep",
                "title": "NOAA Radio",
                "risk_class": "standard",
                "summary": "Battery NOAA alert radio.",
                "specs": ["Receives all 7 NOAA channels", "AA battery bay"],
                "components": [
                    {
                        "id": "noaa_radio",
                        "name": "Weather Alert Radio",
                        "spec": "SAME + AA backup",
                        "picks": [
                            {
                                "id": "midland-amz",
                                "label": "Midland WR120B",
                                "merchant": "amazon",
                                "merchant_label": "Amazon",
                                "url": "https://www.amazon.com/dp/B00176T9OY",
                                "evidence": "spec-only",
                                "last_verified": "2026-11-15",
                                "rationale": "Reliable SAME alert receiver.",
                            }
                        ],
                    }
                ],
            },
            {
                "id": "n95_masks",
                "surfaces": ["prep", "gear"],
                "prep_item_id": "n95_masks",
                "gear_section": "durable_prep",
                "title": "NIOSH N95 Respirators",
                "risk_class": "life_safety",
                "summary": "NIOSH-approved particulate respirators.",
                "chain_of_custody_note": (
                    "Buy from authorized industrial distributors for verifiable NIOSH TC approval "
                    "and manufacturer lot traceability."
                ),
                "specs": ["NIOSH TC-84A certified", "Dual headbands"],
                "components": [
                    {
                        "id": "niosh_n95",
                        "name": "NIOSH N95 Box",
                        "spec": "TC-84A-8590",
                        "picks": [
                            {
                                "id": "3m-aura-zoro",
                                "label": "3M Aura 9205+",
                                "merchant": "zoro",
                                "merchant_label": "Zoro",
                                "url": "https://www.zoro.com/3m-9205/i/G004260858/",
                                "evidence": "tested",
                                "last_verified": "2026-11-15",
                                "rationale": "Verified seal and authorized industrial distributor.",
                            }
                        ],
                    }
                ],
            },
        ],
    }


def test_self_hosted_rendered_pages_contain_zero_merchant_or_affiliate_urls(
    tmp_path: Path,
) -> None:
    """Self-hosted pages, the plans and Gear page included, stay 100% link-free."""
    cfg = load_settings(overrides={"CORPUS_ROOT": str(tmp_path / "corpus")})
    app = create_app(cfg)
    client = TestClient(app)

    forbidden_tokens = (
        "amazon.com",
        "rei.com",
        "zoro.com",
        "grainger.com",
        "narescue.com",
        "homedepot.com",
        "bhphotovideo.com",
        "ecoflow.com",
        "anker.com",
        "rel=\"sponsored",
        "amazon associate",
        "earn a commission",
        "tag=",
        "gear_catalog.toml",
    )

    # Check both direct renderers and live FastAPI routes
    binder_mods, binder_cards = load_binder_modules_and_cards(repo_root() / "binder")
    direct_pages = {
        "prep_direct": render_prep_planner_page(),
        "calc_direct": render_calculators_page(),
        "binder_direct": render_interactive_binder_html(
            binder_mods, binder_cards, standalone=False
        ),
    }
    for name, body in direct_pages.items():
        low = body.lower()
        assert "https://" not in low, f"{name} leaked external https URL"
        assert not re.search(r'href\s*=\s*["\']https?://', low), f"{name} leaked external href"
        if name != "binder_direct":
            assert "http://" not in low, f"{name} leaked external http URL"
        for tok in forbidden_tokens:
            assert tok not in low, f"{name} leaked forbidden merchant/affiliate token {tok!r}"

    # Verify link-free buying specs ARE available on self-hosted /emergency/prep
    assert "Buying specs" in direct_pages["prep_direct"]
    assert "PREP_BUYING_SPECS" not in direct_pages["prep_direct"]
    assert "NIOSH-approved N95 only" in direct_pages["prep_direct"]

    for route in (
        "/emergency/prep",
        "/emergency/calc",
        "/emergency/binder",
        "/emergency/plan",
        "/emergency/stay",
        "/emergency/leave",
        "/emergency/gear",
    ):
        resp = client.get(route)
        assert resp.status_code == 200
        low = resp.text.lower()
        # The plan pages link each claim to its source; tests/test_plans_app.py checks those
        # are the only outside addresses there.
        if route not in ("/emergency/plan", "/emergency/stay", "/emergency/leave"):
            assert "https://" not in low, f"Self-hosted {route} leaked https URL"
        for tok in forbidden_tokens:
            assert tok not in low, f"Self-hosted {route} leaked {tok!r}"


def test_docker_build_context_and_wheel_exclude_site_catalog_and_affiliate_logic(
    tmp_path: Path,
) -> None:
    """Docker build context, src/, and built Python wheel contain zero site/ or affiliate logic."""
    root = repo_root()

    dockerfile = (root / "Dockerfile.tool-server").read_text(encoding="utf-8")
    assert "COPY site" not in dockerfile
    assert "gear_catalog" not in dockerfile
    # The plans and the link-free gear list ship with the app; the products do not.
    assert "COPY plans ./plans" in dockerfile
    assert "COPY gear ./gear" in dockerfile
    gear_list = (root / "gear" / "gear.toml").read_text(encoding="utf-8").lower()
    for term in ("http://", "https://", "picks", "merchant", "last_verified"):
        assert term not in gear_list.split("# ====")[-1], f"gear/gear.toml must not contain {term!r}"

    dockerignore = (root / ".dockerignore").read_text(encoding="utf-8")
    assert "site/" in dockerignore
    assert "_site/" in dockerignore

    # Ensure no Python file in src/stormlamp/ references site/, gear_catalog, or affiliate terms
    forbidden_src_terms = (
        "gear_catalog",
        "stormlamp_site",
        "STORMLAMP_AMAZON_TAG",
        "Amazon Associate",
        "sponsored nofollow",
        "earn a commission",
    )
    for py_file in (root / "src" / "stormlamp").rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        for term in forbidden_src_terms:
            assert term not in text, f"{py_file.name} must not contain {term!r}"

    # Build an actual wheel via uv build and inspect every archive member
    wheel_dir = tmp_path / "wheelhouse"
    wheel_dir.mkdir()
    uv_bin = shutil.which("uv")
    assert uv_bin is not None, "uv binary required to verify built wheel"
    subprocess.run(
        [
            uv_bin,
            "build",
            "--wheel",
            "--offline",
            "--out-dir",
            str(wheel_dir),
            str(root),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    wheels = list(wheel_dir.glob("stormlamp-*.whl"))
    assert len(wheels) == 1
    with zipfile.ZipFile(wheels[0]) as zf:
        names = zf.namelist()
        assert any(n.endswith("stormlamp/prep_specs.py") for n in names)
        for shared in ("plans.py", "gear.py", "static/plans/plan.js", "static/plans/home.html"):
            assert any(n.endswith(f"stormlamp/{shared}") for n in names), shared
        for member in names:
            low_name = member.lower()
            assert "gear_catalog" not in low_name
            assert "stormlamp_site" not in low_name
            assert not low_name.startswith("site/")
            if member.endswith(".py"):
                body = zf.read(member).decode("utf-8", errors="ignore")
                for term in forbidden_src_terms:
                    assert term not in body, f"Wheel member {member} leaked {term!r}"


def test_catalog_linter_catches_forbidden_params_shorteners_prices_marketplace_and_stale() -> None:
    """Linter rejects tracking params, shorteners, prices, life_safety marketplaces, and stale dates."""
    # Real tracked catalog must pass cleanly
    real_lint = lint_catalog_file(repo_root() / "site" / "gear_catalog.toml", today=dt.date(2026, 12, 3))
    assert real_lint.ok, real_lint.errors
    assert real_lint.stale_picks == ()

    base = _base_valid_raw_catalog()
    assert lint_raw_catalog_data(base, today=dt.date(2026, 12, 3)).ok

    # 1. Forbidden query params (tag=, ref=, utm_*, /ref=)
    for bad_url in (
        "https://www.amazon.com/dp/B00176T9OY?tag=evil-20",
        "https://www.amazon.com/dp/B00176T9OY?ref=sr_1_1",
        "https://www.amazon.com/dp/B00176T9OY/ref=sr_1_1",
        "https://www.rei.com/product/123?utm_source=stormlamp",
    ):
        mut = copy.deepcopy(base)
        mut["items"][0]["components"][0]["picks"][0]["url"] = bad_url  # type: ignore[index]
        res = lint_raw_catalog_data(mut, today=dt.date(2026, 12, 3))
        assert not res.ok, f"Expected lint error for {bad_url}"

    # 2. Forbidden URL shorteners
    for short_url in ("https://amzn.to/3abc123", "https://bit.ly/stormlamp", "https://a.co/d/xyz"):
        mut = copy.deepcopy(base)
        mut["items"][0]["components"][0]["picks"][0]["url"] = short_url  # type: ignore[index]
        res = lint_raw_catalog_data(mut, today=dt.date(2026, 12, 3))
        assert not res.ok, f"Expected shortener rejection for {short_url}"

    # 3. Forbidden price, rating, and image fields
    for field_name, field_val in (
        ("price", 49.99),
        ("price_usd", 49.99),
        ("rating", 4.8),
        ("image_url", "https://m.media-amazon.com/images/I/example.jpg"),
    ):
        mut = copy.deepcopy(base)
        mut["items"][0]["components"][0]["picks"][0][field_name] = field_val  # type: ignore[index]
        res = lint_raw_catalog_data(mut, today=dt.date(2026, 12, 3))
        assert not res.ok, f"Expected forbidden field rejection for {field_name}"

    # 4. Marketplace URL or merchant on risk_class = "life_safety"
    for bad_host in (
        "https://www.amazon.com/dp/B095FJ36H2",
        "https://www.ebay.com/itm/12345",
        "https://www.walmart.com/ip/12345",
    ):
        mut = copy.deepcopy(base)
        mut["items"][1]["components"][0]["picks"][0]["url"] = bad_host  # type: ignore[index]
        res = lint_raw_catalog_data(mut, today=dt.date(2026, 12, 3))
        assert not res.ok, f"Expected life_safety marketplace rejection for {bad_host}"
        assert any("life_safety" in e for e in res.errors)

    # 5. Disallowed "commingling" and "support Stormlamp by shopping" phrasing
    mut_commingle = copy.deepcopy(base)
    mut_commingle["items"][1]["chain_of_custody_note"] = "Avoid Amazon commingling risk."  # type: ignore[index]
    res_commingle = lint_raw_catalog_data(mut_commingle, today=dt.date(2026, 12, 3))
    assert not res_commingle.ok

    mut_charity = copy.deepcopy(base)
    mut_charity["items"][0]["summary"] = "Support Stormlamp by shopping here."  # type: ignore[index]
    res_charity = lint_raw_catalog_data(mut_charity, today=dt.date(2026, 12, 3))
    assert not res_charity.ok

    # 6. Stale entries flagged by linter AND auto-degraded to specs-only at build time
    mut_stale = copy.deepcopy(base)
    mut_stale["items"][0]["components"][0]["picks"][0]["last_verified"] = "2025-01-01"  # type: ignore[index]
    res_stale = lint_raw_catalog_data(mut_stale, today=dt.date(2026, 12, 3))
    assert res_stale.ok  # Structural lint passes; freshness flagged in stale_picks
    assert len(res_stale.stale_picks) == 1
    assert "midland-amz" in res_stale.stale_picks[0]


def test_stale_picks_auto_degrade_to_specs_only_at_build_time(tmp_path: Path) -> None:
    """Expired picks are stripped cleanly to specs-only without emitting expired merchant links."""
    cat_path = repo_root() / "site" / "gear_catalog.toml"
    catalog, _ = load_gear_catalog(cat_path, today=dt.date(2026, 12, 3))

    # Simulate building 1 year in the future so every pick is expired (>180 days)
    future_today = dt.date(2027, 12, 3)
    resolved_prep = resolve_catalog_for_surface(
        catalog,
        surface="prep",
        affiliate=AffiliateConfig(amazon_tag_prep="stormlampprep-20"),
        today=future_today,
    )
    assert len(resolved_prep.stale_degraded_picks) > 0
    assert resolved_prep.has_paid_links is False
    for item in resolved_prep.items:
        assert item.total_picks == 0
        for comp in item.components:
            assert comp.is_specs_only
            assert comp.buy_locally_note  # Auto-populated specs-only guidance

    # Build full site at future date and verify zero stale merchant links appear
    out = tmp_path / "stale-site"
    report = build_public_site(
        repo_root=repo_root(),
        output_dir=out,
        env={"STORMLAMP_AMAZON_TAG_PREP": "stormlampprep-20"},
        today=future_today,
    )
    assert report.prep_paid_links is False
    assert report.gear_paid_links is False
    assert "stormlampprep-20" not in (out / "prep" / "index.html").read_text("utf-8")


def test_clearing_affiliate_env_preserves_exact_picks_merchants_and_order(tmp_path: Path) -> None:
    """Clearing affiliate env vars keeps identical picks, merchants, and ordering."""
    cat_path = repo_root() / "site" / "gear_catalog.toml"
    catalog, _ = load_gear_catalog(cat_path, today=dt.date(2026, 12, 3))

    tagged_cfg = AffiliateConfig.from_env(
        {
            "STORMLAMP_AMAZON_TAG_PREP": "stormlampprep-20",
            "STORMLAMP_AMAZON_TAG_GEAR": "stormlampgear-20",
        }
    )
    untagged_cfg = AffiliateConfig.from_env({})

    for surface, expected_tag in (("prep", "stormlampprep-20"), ("gear", "stormlampgear-20")):
        res_tagged = resolve_catalog_for_surface(
            catalog,
            surface=surface,  # type: ignore[arg-type]
            affiliate=tagged_cfg,
            today=dt.date(2026, 12, 3),
        )
        res_untagged = resolve_catalog_for_surface(
            catalog,
            surface=surface,  # type: ignore[arg-type]
            affiliate=untagged_cfg,
            today=dt.date(2026, 12, 3),
        )
        assert res_tagged.has_paid_links is True
        assert res_tagged.has_amazon_paid_links is True
        assert res_untagged.has_paid_links is False
        assert res_untagged.has_amazon_paid_links is False

        # Exact item, component, pick, merchant, and order parity
        assert [i.id for i in res_tagged.items] == [i.id for i in res_untagged.items]
        for it_t, it_u in zip(res_tagged.items, res_untagged.items, strict=True):
            assert [c.id for c in it_t.components] == [c.id for c in it_u.components]
            for c_t, c_u in zip(it_t.components, it_u.components, strict=True):
                sig_t = [
                    (p.id, p.label, p.merchant, p.merchant_label, p.canonical_url) for p in c_t.picks
                ]
                sig_u = [
                    (p.id, p.label, p.merchant, p.merchant_label, p.canonical_url) for p in c_u.picks
                ]
                assert sig_t == sig_u
                for p_t, p_u in zip(c_t.picks, c_u.picks, strict=True):
                    assert "noreferrer" not in p_t.rel
                    assert "noreferrer" not in p_u.rel
                    if p_t.merchant == "amazon":
                        assert f"tag={expected_tag}" in p_t.url
                        assert "tag=" not in p_u.url
                        assert p_t.rel == "sponsored nofollow noopener"
                        assert p_u.rel == "nofollow noopener"
                    else:
                        assert p_t.url == p_u.url
                        assert p_t.is_paid_link is False

    # Verify full HTML builds reflect separate tracking IDs and disclosure state cleanly
    out_tagged = tmp_path / "site-tagged"
    out_untagged = tmp_path / "site-untagged"
    build_public_site(
        repo_root=repo_root(),
        output_dir=out_tagged,
        env={
            "STORMLAMP_AMAZON_TAG_PREP": "stormlampprep-20",
            "STORMLAMP_AMAZON_TAG_GEAR": "stormlampgear-20",
        },
        today=dt.date(2026, 12, 3),
    )
    build_public_site(
        repo_root=repo_root(),
        output_dir=out_untagged,
        env={},
        today=dt.date(2026, 12, 3),
    )

    prep_tagged = (out_tagged / "prep" / "index.html").read_text("utf-8")
    prep_untagged = (out_untagged / "prep" / "index.html").read_text("utf-8")
    gear_tagged = (out_tagged / "gear" / "index.html").read_text("utf-8")
    gear_untagged = (out_untagged / "gear" / "index.html").read_text("utf-8")

    assert "tag=stormlampprep-20" in prep_tagged
    assert "tag=stormlampgear-20" not in prep_tagged
    assert "tag=stormlampgear-20" in gear_tagged
    assert "tag=stormlampprep-20" not in gear_tagged

    assert "tag=" not in prep_untagged
    assert "tag=" not in gear_untagged
    assert AMAZON_ASSOCIATE_BOILERPLATE in prep_tagged
    assert AMAZON_ASSOCIATE_BOILERPLATE in gear_tagged
    assert AMAZON_ASSOCIATE_BOILERPLATE not in prep_untagged
    assert AMAZON_ASSOCIATE_BOILERPLATE not in gear_untagged

    for html_doc in (prep_tagged, prep_untagged, gear_tagged, gear_untagged):
        assert "noreferrer" not in html_doc.lower()
        assert "support stormlamp by shopping" not in html_doc.lower()
        assert "Spec-only" not in html_doc
        assert "Evidence:" not in html_doc
        assert "Verified 2026-" not in html_doc

    for untagged_doc in (prep_untagged, gear_untagged):
        assert "no affiliate tags" not in untagged_doc.lower()
        assert "direct canonical" not in untagged_doc.lower()


def test_binder_zero_drift_public_ignores_custom_cards_and_csp_clean(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Checked-in golden-minute-binder.html stays byte-identical; public binder ignores custom_cards."""
    root = repo_root()
    mods, cards = load_binder_modules_and_cards(root / "binder")
    expected_checked_in = render_interactive_binder_html(mods, cards)
    actual_checked_in = (root / "binder" / "golden-minute-binder.html").read_text(encoding="utf-8")
    assert actual_checked_in == expected_checked_in

    # Create a fake CORPUS_ROOT with a private custom_cards.toml and ensure public build ignores it
    fake_corpus = tmp_path / "private-corpus"
    (fake_corpus / "binder").mkdir(parents=True)
    (fake_corpus / "binder" / "custom_cards.toml").write_text(
        '[[cards]]\n'
        'id = "local-secret-gate-code"\n'
        'code = "L9"\n'
        'module = "local"\n'
        'category = "comms_power"\n'
        'urgency = "immediate"\n'
        'title = "SECRET GATE CODE 9942"\n'
        'use_when = "Private household test"\n'
        'first_action = "DO NOT LEAK"\n'
        'summary = "Private"\n'
        'steps = ["Private step"]\n'
        'never_do = ["Leak"]\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("CORPUS_ROOT", str(fake_corpus))

    out = tmp_path / "public-site"
    build_public_site(
        repo_root=root,
        output_dir=out,
        base_path="/stormlamp/",
        env={},
        today=dt.date(2026, 12, 3),
    )

    binder_html = (out / "binder" / "index.html").read_text("utf-8")
    assert "SECRET GATE CODE 9942" not in binder_html
    assert "onclick=" not in binder_html
    assert 'id="btn-print-binder"' in binder_html
    assert 'href="/stormlamp/binder/"' in binder_html
    assert 'href="/stormlamp/prep/"' in binder_html
    assert 'href="/stormlamp/calc/"' in binder_html
    assert 'href="/stormlamp/gear/"' in binder_html

    # Verify CSP hash in <meta> matches every inline <script> on every built page
    for rel in (
        "index.html",
        "binder/index.html",
        "prep/index.html",
        "calc/index.html",
        "gear/index.html",
    ):
        page_text = (out / rel).read_text("utf-8")
        assert '<meta name="referrer" content="strict-origin-when-cross-origin">' in page_text
        assert 'http-equiv="Content-Security-Policy"' in page_text
        assert "frame-ancestors" not in page_text  # Meta CSP must omit frame-ancestors
        assert not re.search(r'href\s*=\s*["\']/emergency', page_text)
        for h in compute_script_csp_hashes(page_text):
            assert h in page_text, f"Missing CSP script hash {h} in {rel}"

    # Verify checked-in binder is STILL byte-identical after build
    assert (root / "binder" / "golden-minute-binder.html").read_text(encoding="utf-8") == actual_checked_in


def test_source_resolver_maps_manifest_docs_and_handles_missing_calc_source(tmp_path: Path) -> None:
    """SourceResolver maps manifest.toml doc_ids with #page=N and surfaces missing calc source."""
    root = repo_root()
    resolver = SourceResolver(root / "manifest.toml", base_path="/stormlamp/")

    epa = resolver.resolve_doc("epa-emergency-water", page=2)
    assert epa.href.startswith("https://www.epa.gov/")
    assert epa.href.endswith("#page=2")
    assert epa.is_external is True

    usda = resolver.resolve_doc("usda-home-canning-539", page=35)
    assert usda.href.endswith("#page=35")

    binder_src = resolver.resolve_doc("golden-minute-binder")
    assert binder_src.href == "/stormlamp/binder/"
    assert binder_src.is_external is False

    with pytest.raises(KeyError):
        resolver.resolve_doc("nonexistent-doc-id")

    out = tmp_path / "calc-check"
    build_public_site(repo_root=root, output_dir=out, base_path="/", env={}, today=dt.date(2026, 12, 3))
    calc_html = (out / "calc" / "index.html").read_text("utf-8")
    assert "emergency_disinfection_of_drinking_water_sept2017.pdf#page=2" in calc_html
    assert "USDA-Complete-Guide-to-Home-Canning-2015-revision.pdf#page=35" in calc_html
    assert "Based on standard battery math" in calc_html
    assert "/emergency/reader/" not in calc_html
    assert "/emergency/search" not in calc_html


def test_catalog_toml_has_no_duplicate_or_unknown_prep_ids() -> None:
    """Every prep_item_id in gear/gear.toml aligns with link-free PREP_BUYING_SPECS."""
    from stormlamp.prep_specs import PREP_BUYING_SPECS

    raw = tomllib.loads((repo_root() / "gear" / "gear.toml").read_text("utf-8"))
    catalog_prep_ids = {
        str(item["prep_item_id"])
        for item in raw["items"]
        if "prep" in item.get("surfaces", [])
    }
    assert catalog_prep_ids == set(PREP_BUYING_SPECS.keys())


def test_products_file_joins_to_the_gear_list_and_rejects_strays() -> None:
    """Each pick names an item and component in gear/gear.toml; anything else is an error."""
    from stormlamp_site.catalog import join_picks_to_gear, read_catalog_raw

    joined = read_catalog_raw(repo_root() / "site" / "gear_catalog.toml")
    picks_raw = tomllib.loads((repo_root() / "site" / "gear_catalog.toml").read_text("utf-8"))
    nested = [p for it in joined["items"] for c in it["components"] for p in c.get("picks", [])]
    assert len(nested) == len(picks_raw["picks"]) > 0
    assert all("item" not in p and "component" not in p for p in nested)
    assert joined["max_verification_age_days"] == picks_raw["max_verification_age_days"]

    gear_raw = tomllib.loads((repo_root() / "gear" / "gear.toml").read_text("utf-8"))
    stray = {"schema_version": 1, "picks": [{"item": "no_such_item", "component": "x", "id": "p1"}]}
    with pytest.raises(ValueError, match="no item 'no_such_item'"):
        join_picks_to_gear(gear_raw, stray)
    # The layout from before the split, with items in the products file, says where they go.
    with pytest.raises(ValueError, match=r"belong in gear/gear\.toml"):
        join_picks_to_gear(gear_raw, {"schema_version": 1, "items": []})


def test_self_hosted_gear_page_shows_the_same_list_without_products(tmp_path: Path) -> None:
    """The app's Gear page lists every item the hosted page does, with no products or links out."""
    from stormlamp_site.builder import build_public_site

    from stormlamp.gear import load_gear_items

    cfg = load_settings(overrides={"CORPUS_ROOT": str(tmp_path / "corpus")})
    app_html = TestClient(create_app(cfg)).get("/emergency/gear").text
    out = tmp_path / "_site"
    build_public_site(repo_root=repo_root(), output_dir=out, today=dt.date(2026, 12, 3), env={})
    public_html = (out / "gear" / "index.html").read_text("utf-8")

    items = load_gear_items(repo_root() / "gear" / "gear.toml")
    assert len(items) >= 18
    for item in items:
        anchor = f'id="item-{item.id}"'
        assert anchor in app_html, item.id
        assert anchor in public_html, item.id
        assert html.escape(item.specs[0]) in app_html
    assert 'class="pick-row"' in public_html and "where to buy it" in public_html
    assert 'class="pick-row"' not in app_html and "where to buy it" not in app_html
    assert "Tap an item to see what makes a good one." in app_html
    assert "Buy locally:" in app_html
    assert 'href="/emergency/prep#sec-evac"' in app_html
    assert 'href="/emergency/stay#months"' in app_html
    assert 'aria-current="page">Gear</a>' in app_html


def test_public_site_builds_standalone_offline_zip_bundle(tmp_path: Path) -> None:
    """build_public_site packages a deterministic, zero-external-link stormlamp-offline.zip."""
    import zipfile

    from stormlamp_site.builder import build_public_site

    out = tmp_path / "offline-zip-site"
    build_public_site(
        repo_root=repo_root(),
        output_dir=out,
        base_path="/stormlamp/",
        env={"STORMLAMP_AMAZON_TAG_PREP": "prep-tag-20"},
        today=dt.date(2026, 12, 3),
    )

    landing_html = (out / "index.html").read_text("utf-8")
    assert 'href="/stormlamp/stormlamp-offline.zip"' in landing_html

    zip_path = out / "stormlamp-offline.zip"
    assert zip_path.is_file()
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        assert names == {
            "stormlamp-offline/README.txt",
            "stormlamp-offline/stay.html",
            "stormlamp-offline/leave.html",
            "stormlamp-offline/cards.html",
            "stormlamp-offline/supply-planner.html",
            "stormlamp-offline/calculators.html",
        }
        for html_name in (
            "stormlamp-offline/stay.html",
            "stormlamp-offline/leave.html",
            "stormlamp-offline/cards.html",
            "stormlamp-offline/supply-planner.html",
            "stormlamp-offline/calculators.html",
        ):
            content = zf.read(html_name).decode("utf-8")
            assert not re.search(r'href\s*=\s*["\'](?:https?:|/emergency)', content, re.I)
            assert "amazon.com" not in content.lower()
            assert "prep-tag-20" not in content
            assert "data:image/svg+xml;base64," in content
            assert 'href="cards.html"' in content
            assert 'href="supply-planner.html"' in content
            assert 'href="calculators.html"' in content
            assert 'href="stay.html"' in content
            assert 'href="leave.html"' in content


def test_offline_plans_carry_their_own_situation_questions_and_name_their_sources(
    tmp_path: Path,
) -> None:
    """The zip has no home page, and its pages can't link out, so sources are named in text."""
    import zipfile

    from stormlamp_site.builder import build_public_site
    from stormlamp_site.plans import load_plans

    out = tmp_path / "offline-plans-site"
    build_public_site(
        repo_root=repo_root(), output_dir=out, base_path="/", env={}, today=dt.date(2026, 12, 3)
    )
    plans = load_plans(repo_root() / "plans" / "plans.toml")
    with zipfile.ZipFile(out / "stormlamp-offline.zip") as zf:
        pages = {n: zf.read(f"stormlamp-offline/{n}").decode("utf-8") for n in ("stay.html", "leave.html")}
    for name, page in pages.items():
        assert 'id="sitpick"' in page, name
        assert page.count('class="opt"') == 14, name
        assert 'href="/#situation"' not in page, name
        assert "stormlamp-situation" in page and "dispatchEvent" in page, name
    stay = plans["stay"]
    stay_items = [it for part in stay["parts"] for it in part["items"]]
    stay_items += [it for sec in stay.get("household", []) for it in sec["items"]]
    stay_urls = {src["url"] for item in stay_items for src in item.get("sources", [])}
    assert stay_urls
    for url in stay_urls:
        bare = re.sub(r"^https?://(www\.)?", "", url)
        assert html.escape(bare) in pages["stay.html"], url
    assert 'href="supply-planner.html#sec-evac"' in pages["leave.html"]



_PUBLIC_PAGES = (
    "index.html",
    "stay/index.html",
    "leave/index.html",
    "binder/index.html",
    "prep/index.html",
    "calc/index.html",
    "gear/index.html",
)


def _build_site_pages(tmp_path: Path) -> dict[str, str]:
    from stormlamp_site.builder import build_public_site

    out = tmp_path / "usability-site"
    build_public_site(
        repo_root=repo_root(),
        output_dir=out,
        base_path="/stormlamp/",
        env={},
        today=dt.date(2026, 12, 3),
    )
    return {rel: (out / rel).read_text("utf-8") for rel in _PUBLIC_PAGES}


def test_public_pages_do_not_promise_offline_use_without_the_download(tmp_path: Path) -> None:
    """The hosted pages have no service worker, so a reload with no network fails."""
    pages = _build_site_pages(tmp_path)
    for rel, page in pages.items():
        flat = " ".join(page.split())
        assert "100% offline in your browser" not in flat, rel
        assert "Runs offline in your browser" not in flat, rel
        assert "in your browser offline" not in flat, rel
        assert "disruption. Works offline. " not in flat, rel
    assert "Works offline once this page is open." in " ".join(pages["prep/index.html"].split())


def test_every_public_page_footer_links_the_offline_download(tmp_path: Path) -> None:
    pages = _build_site_pages(tmp_path)
    link = '<a href="/stormlamp/stormlamp-offline.zip"'
    for rel, page in pages.items():
        footers = re.findall(r"<footer\b.*?</footer>", page, flags=re.S)
        hits = [f for f in footers if link in f and "Download offline tools (.zip)</a>" in f]
        assert len(hits) == 1, f"{rel}: expected one footer download link, found {len(hits)}"
    # On the cards page the footer is screen-only so it never prints with the cards.
    assert '<footer class="screen-only"' in pages["binder/index.html"]


def test_offline_bundle_pages_do_not_link_the_download_they_came_from(tmp_path: Path) -> None:
    import zipfile

    from stormlamp_site.builder import build_public_site

    out = tmp_path / "bundle-site"
    build_public_site(
        repo_root=repo_root(), output_dir=out, base_path="/", env={}, today=dt.date(2026, 12, 3)
    )
    with zipfile.ZipFile(out / "stormlamp-offline.zip") as zf:
        for name in zf.namelist():
            assert "stormlamp-offline.zip" not in zf.read(name).decode("utf-8"), name


def test_public_site_calls_the_cards_one_thing_and_never_zero_watt(tmp_path: Path) -> None:
    """"0-Watt" was never explained, and five differently worded links led to the cards."""
    pages = _build_site_pages(tmp_path)
    for rel, page in pages.items():
        assert not re.search(r"0-watt|zero-watt|0 watts", page, flags=re.I), rel
    # On the landing page, every link to the cards reads the same (tool tiles add a description).
    labels = {
        " ".join(re.sub(r"&rarr;|<span>.*?</span>|<[^>]+>", "", m.group(1)).split())
        for m in re.finditer(
            r'<a\b[^>]*href="/stormlamp/binder/"[^>]*>(.*?)</a>', pages["index.html"], flags=re.S
        )
    }
    assert labels == {"Print Cards"}


def test_home_page_leads_with_months_and_offers_both_plans(tmp_path: Path) -> None:
    """Catastrophe planning first: the headline is months, and every household makes both plans."""
    flat = " ".join(_build_site_pages(tmp_path)["index.html"].split())
    main = flat[flat.index("<main>") : flat.index("</main>")]
    assert "Prepare your household for months without power, water, or stores." in main
    assert "Government guides like Ready.gov tell you to store three days to two weeks" in main
    # Tools sit right under the headline, before the situation questions.
    assert main.index('id="tools"') < main.index('id="situation"') < main.index('id="expect"')
    assert main.index('id="expect"') < main.index('id="plans"') < main.index('id="self-host"')
    assert "Make two plans: one to stay, one to leave" in main
    assert 'href="/stormlamp/stay/">Make your stay plan</a>' in main
    assert 'href="/stormlamp/leave/">Make your leave plan</a>' in main
    # Situation answers cover weather, home, leaving, and who's at home, with no "optional" labels.
    for key in ("cold", "hot", "highrise", "no_car", "children", "baby", "pets", "medical", "frail"):
        assert f'data-v="{key}"' in main, key
    assert not re.search(r"optional|add-on", main, flags=re.I)
    # No setup jargon in the copy a first-time visitor reads.
    for word in ("/v1", ":8081", "MiB", "ZIM", "WAN", "LLM", "Kiwix", "Library Host", "DGX"):
        assert word not in main, word


def test_stay_and_leave_plans_are_in_the_nav_before_the_tools(tmp_path: Path) -> None:
    pages = _build_site_pages(tmp_path)
    for rel, page in pages.items():
        nav = page[page.index('<nav class="navlinks"') :]
        nav = nav[: nav.index("</nav>")]
        order = [nav.index(f"/stormlamp/{p}/") for p in ("stay", "leave", "prep")]
        assert order == sorted(order), rel


def test_plan_pages_keep_answers_in_the_browser_under_a_strict_csp(tmp_path: Path) -> None:
    pages = _build_site_pages(tmp_path)
    for rel in ("index.html", "stay/index.html", "leave/index.html"):
        page = pages[rel]
        # One inline script, hashed into the CSP; no inline handlers; no network calls.
        assert page.count("<script>") == 1, rel
        assert "connect-src 'none'" in page and "script-src 'sha256-" in page, rel
        assert not re.search(r"\son(click|change|input|load)=", page), rel
        assert "fetch(" not in page and "XMLHttpRequest" not in page, rel
        assert "localStorage" in page, rel
    leave = pages["leave/index.html"]
    assert 'id="our-triggers"' in leave and 'data-trigger="experts"' in leave
    assert "We&#x27;ve talked these over and agreed on them" in leave
    assert 'data-print' in leave and "Not decided" in leave
    assert "first_agreed" not in leave and "second_agreed" not in leave
    assert "We\u2019ll leave when\u2026" in leave
    assert "At least 1 gallon per person per day." in pages["stay/index.html"]
    assert "Includes blank planning forms" in leave


def test_household_sections_show_only_for_matching_situations(tmp_path: Path) -> None:
    pages = _build_site_pages(tmp_path)
    stay, leave = pages["stay/index.html"], pages["leave/index.html"]
    assert re.search(r'<section class="part" id="h-pets" data-show="pets">', stay)
    assert re.search(r'<section class="part" id="h-no-car" data-show="no_car">', leave)
    assert 'data-item="cool" data-show="hot"' in stay
    assert 'data-item="warm" data-show="cold"' in stay


def test_plans_toml_rejects_unknown_situation_answers(tmp_path: Path) -> None:
    from stormlamp_site.plans import load_plans

    src = (repo_root() / "plans" / "plans.toml").read_text("utf-8")
    bad = tmp_path / "plans.toml"
    bad.write_text(src.replace('show_if = "pets"', 'show_if = "petz"', 1), "utf-8")
    with pytest.raises(ValueError, match="petz"):
        load_plans(bad)


def test_every_plan_figure_links_its_source() -> None:
    """AGENTS.md: recommend what helped in real catastrophes, and link the evidence."""
    from stormlamp_site.plans import load_plans, texts_needing_sources

    plans = load_plans(repo_root() / "plans" / "plans.toml")
    missing = [name for name, _text, sources in texts_needing_sources(plans) if not sources]
    assert not missing, f"figures without sources: {missing}"
    for _name, _text, sources in texts_needing_sources(plans):
        for src in sources:
            assert src["url"].startswith(("https://", "http://")), src
            assert src["label"].strip(), src


def test_home_page_claims_show_their_sources(tmp_path: Path) -> None:
    """Each "What to expect" line and "What kills people" phrase cites its own sources.

    Those blocks cite many sources, so they use numbered notes and a folded list (AGENTS.md).
    """
    from stormlamp_site.plans import home_blocks, load_plans

    plans = load_plans(repo_root() / "plans" / "plans.toml")
    blocks = home_blocks(plans)
    assert all(sources for _name, _text, sources in blocks), blocks
    noted = [b for b in blocks if b[0] != "home.heat"]
    urls = {src["url"] for _name, _text, sources in noted for src in sources}

    home = _build_site_pages(tmp_path)["index.html"]
    expect = home[home.index('id="expect"') : home.index('id="plans"')]
    assert '<p class="src">' not in expect
    assert expect.count('<sup class="fn"') == len(noted)
    assert '<details class="srclist" id="expect-sources">' in expect
    assert f"<summary>Sources ({len(urls)})</summary>" in expect
    targets = set(re.findall(r'href="#(expect-src-\d+)"', expect))
    ids = set(re.findall(r'<li id="(expect-src-\d+)"', expect))
    assert targets == ids and len(ids) == len(urls)
    situation = home[home.index('id="situation"') : home.index('id="expect"')]
    assert 'href="https://www.nejm.org/doi/full/10.1056/NEJM199607113350203"' in situation
    assert "most of them alone at home" not in home


def test_stay_part_notes_number_their_sources(tmp_path: Path) -> None:
    """A part's closing note cites many sources, so each sourced claim gets a numbered note."""
    from stormlamp_site.plans import load_plans, part_note_claims

    plans = load_plans(repo_root() / "plans" / "plans.toml")
    claims = part_note_claims(plans)
    assert claims, "expected at least one part note"
    stay = _build_site_pages(tmp_path)["stay/index.html"]
    for part in plans["stay"]["parts"]:
        if "note" not in part:
            continue
        sourced = [c for c in part["note"]["claims"] if c.get("sources")]
        urls = {src["url"] for c in sourced for src in c["sources"]}
        section = stay[stay.index(f'<section class="part" id="{part["id"]}"') :]
        section = section[: section.index("</section>")]
        assert section.count('<sup class="fn"') == len(sourced)
        assert f'<details class="srclist" id="{part["id"]}-note-sources">' in section
        assert f"<summary>Sources ({len(urls)})</summary>" in section
        targets = set(re.findall(rf'href="#({part["id"]}-note-src-\d+)"', section))
        ids = set(re.findall(rf'<li id="({part["id"]}-note-src-\d+)"', section))
        assert targets == ids and len(ids) == len(urls)


def test_plan_blocks_keep_to_three_sources_for_the_inline_line() -> None:
    """AGENTS.md: four or more sources on one block call for numbered notes instead."""
    from stormlamp_site.plans import iter_plan_items, load_plans, texts_needing_sources

    plans = load_plans(repo_root() / "plans" / "plans.toml")
    blocks = [(name, sources) for name, _text, sources in texts_needing_sources(plans)]
    blocks += [(item.get("id", "?"), item.get("sources", [])) for item in iter_plan_items(plans)]
    crowded = [(name, len(s)) for name, s in blocks if not name.startswith("home.") and len(s) > 3]
    assert not crowded, crowded


def test_plan_copy_follows_the_style_rules() -> None:
    """AGENTS.md "Writing Copy": American English, no reassurance lines, no em dashes."""
    text = (repo_root() / "plans" / "plans.toml").read_text("utf-8")
    copy = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    for word in ("neighbour", "litre", "organis", "colour", "centre", "petrol", "rubbish", "portaloo"):
        assert word not in copy.lower(), word
    assert "\u2014" not in copy
    assert "doesn't mean" not in copy and "does not mean" not in copy
    assert "agree them" not in copy and "fill in your" not in copy.lower()
    assert not re.search(r"\b(optional|add-on|crucial|vital|pivotal|robust)\b", copy, flags=re.I)


def test_gear_page_puts_prep_gear_first_and_folds_the_rest(tmp_path: Path) -> None:
    gear = _build_site_pages(tmp_path)["gear/index.html"]
    flat = " ".join(gear.split())
    main = flat[flat.index("<main>") : flat.index("</main>")]
    # Order follows the page's own advice: prep gear, then computers, AI last.
    order = [
        'id="durable-prep"',
        'id="first-100"',
        'id="weeks-to-months"',
        'class="go-bag-box"',
        'id="prep-core"',
        'id="prep-conflict"',
        'id="prep-pandemic"',
        'id="power-ups"',
        'id="prep-fuel"',
        'id="library-host"',
        'class="lead-own"',
        'id="storage"',
        'id="inference-server"',
        'id="setup-details"',
    ]
    positions = [main.index(marker) for marker in order]
    assert positions == sorted(positions)
    # Every item is a folded row, and the AI section and the setup tables are folded whole.
    assert main.count('<details class="gear-item"') == main.count('class="gear-item-top"') >= 15
    assert '<article class="gear-item"' not in main
    assert not re.search(r"<details[^>]*\sopen", main)
    assert '<details class="fold-sec" id="inference-server">' in main
    setup = main[main.index('<details class="fold-sec" id="setup-details">') :]
    assert 'id="roles"' in setup and 'id="tier-ladder"' in setup
    # Nothing a first-time reader sees before opening a fold is setup jargon.
    folded = re.sub(r'<div class="(?:gear-body|fold-body)">.*?</details>', "</details>", main)
    jargon = ("/v1", "LLM_BASE_URL", ":8081", ":ro", "MiB", "Library Host", "Corpus", "Inference")
    for word in jargon:
        assert word not in folded, word
    # Links from the Supply Planner and the calculators still land, and open what they point at.
    assert 'id="item-co_smoke"' in main
    assert 'n.tagName === "DETAILS"' in gear and '"beforeprint"' in gear


def test_gear_page_puts_survival_needs_before_communications_and_first_aid(tmp_path: Path) -> None:
    pages = _build_site_pages(tmp_path)
    flat = " ".join(pages["gear/index.html"].split())
    prep = flat[flat.index('<section id="durable-prep">') : flat.index('<section id="library-host">')]
    groups = re.findall(r'<div class="gear-group" id="([^"]+)"> <h3>(.*?)</h3>', prep)
    assert groups == [
        ("prep-core", "Water storage and treatment"),
        ("prep-conflict", "Add for conflict or evacuation"),
        ("prep-pandemic", "Add for a severe pandemic"),
        ("power-ups", "Add for a long outage or a cyber attack"),
        ("prep-quake", "Add for earthquakes, fires and storms"),
        ("prep-fuel", "Add if you burn fuel"),
        ("prep-comms", "Light, phone charging, and radio"),
        ("prep-first-aid", "Everyday emergencies"),
    ]
    # Only the core is a numbered buying order; add-ons are picked by scenario.
    core = prep[prep.index('id="prep-core"') : prep.index('id="prep-conflict"')]
    numbered = re.findall(r'<h4 class="gear-title"><span class="gear-no">(\d)\.</span> ([^<]+)</h4>', core)
    assert [n for n, _ in numbered] == ["1", "2"]
    # Titles say what the thing is; certifications stay under "What to look for".
    assert [title for _, title in numbered] == [
        "Water Storage Containers",
        "Water Filter &amp; Bleach",
    ]
    titles = " ".join(re.findall(r'<h4 class="gear-title">(.*?)</h4>', prep))
    for word in ("UL-", "NIOSH", "LiFePO4", "Regulated", "Add-On", "Meshtastic", "Corsi"):
        assert word not in titles, word
    pandemic = prep[prep.index('id="prep-pandemic"') : prep.index('id="power-ups"')]
    assert "wildfire" not in re.sub(r'<div class="gear-body">.*?</details>', "", pandemic)
    assert prep.index('id="item-radio"') < prep.index('id="item-wound_care"')
    assert 'class="gear-no"' not in prep[prep.index('id="prep-conflict"') :]
    # CO and smoke alarms are an add-on for people who burn fuel, not a top pick.
    fuel = prep[prep.index('id="prep-fuel"') :]
    assert "Battery-Powered CO &amp; Smoke Alarms" in fuel and "Only if you will run a generator" in fuel
    # No catalog item is dropped by the grouping.
    assert "More gear" not in prep and prep.count('<details class="gear-item"') == 13
    # Shutoff tools are their own item for building damage, not part of the cold-weather gear.
    quake = prep[prep.index('id="prep-quake"') : prep.index('id="prep-fuel"')]
    assert "Gas &amp; Water Shutoff Tools" in quake
    assert "Leave turning it back on to the gas company" in quake
    conflict = prep[prep.index('id="prep-conflict"') : prep.index('id="prep-pandemic"')]
    assert "Cold-Weather Sleeping Gear &amp; Thermos</h4>" in conflict
    assert "wrench" not in conflict.lower() and "shutoff" not in conflict.lower()
    assert "shutoff wrench" not in pages["prep/index.html"].lower()
    # The go bag points at the checklist and the card.
    go_bag = prep[prep.index('class="go-bag-box"') : prep.index('id="prep-core"')]
    assert 'href="/stormlamp/prep/#sec-evac">go bag list</a>' in go_bag
    assert 'href="/stormlamp/binder/#card-evacuation-grab-and-go">5-minute evacuation card</a>' in go_bag
    assert 'id="sec-evac"' in pages["prep/index.html"]
    assert "hashTarget.scrollIntoView()" in pages["prep/index.html"]
    # The starting checklist covers household needs before communications gear.
    box = prep[prep.index('id="first-100"') : prep.index('id="weeks-to-months"')]
    assert "Regular medicines and backup power for medical devices" in box
    assert not re.search(r"\$\d", prep[prep.index('id="prep-core"') :])
    # The next step for a household that already has a few weeks links to the stay plan and
    # to catalog items that exist on the page.
    months = prep[prep.index('id="weeks-to-months"') : prep.index('id="prep-core"')]
    assert 'href="/stormlamp/stay/#months"' in months
    for target in re.findall(r'href="#(item-[\w-]+)"', months):
        assert f'id="{target}"' in prep, target
    # Computer advice sits with the library computer, not at the top of the page.
    assert 'class="lead-own"' not in prep
    assert flat.index('class="lead-own"') > flat.index('<section id="library-host">')


def test_ux_review_home_headcounts_apartment_item_and_leave_routes(tmp_path: Path) -> None:
    pages = _build_site_pages(tmp_path)
    home = pages["index.html"]
    stay = pages["stay/index.html"]
    leave = pages["leave/index.html"]

    sit = home[home.index('id="situation"') : home.index('id="expect"')]
    assert "5. How many of you?" in sit
    for cnt in ("adults", "children", "dogs"):
        assert f'data-cnt="{cnt}"' in sit
    assert 'href="/stormlamp/stay/">Make your stay plan &rarr;</a>' in sit
    assert 'id="sit-saved"' not in sit

    assert 'data-item="apartment-water" data-show="apartment"' in stay
    assert 'class="act"' in stay
    assert 'data-f="meds_where"' in stay and 'data-f="gear_where"' in stay
    jump = stay[stay.index('<details class="jump">') : stay.index("</details>")]
    assert 'data-status="first-weeks"' in jump and 'data-status="h-baby"' in jump

    assert "Our routes and transport" in leave
    for fid in ("travel_how", "route_main", "route_backup"):
        assert f'data-f="{fid}"' in leave
    assert "wt-line" in leave and "wt-ex" in leave
