"""The self-hosted app serves the plan pages from the same code and content as the hosted site."""

from __future__ import annotations

import html
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from stormlamp.config import load_settings, repo_root
from stormlamp.plans import (
    APP_PAGES,
    PlanSite,
    app_plan_site,
    iter_plan_items,
    load_plans,
    render_stay_page,
)
from stormlamp.server import create_app


def _client(tmp_path: Path, **overrides: str) -> TestClient:
    cfg = load_settings(overrides={"CORPUS_ROOT": str(tmp_path / "corpus"), **overrides})
    return TestClient(create_app(cfg))


def test_app_serves_plan_stay_and_leave_pages_with_app_links(tmp_path: Path) -> None:
    client = _client(tmp_path)
    plans = load_plans(repo_root() / "plans" / "plans.toml")
    plans_text = (repo_root() / "plans" / "plans.toml").read_text("utf-8")
    source_urls = set(re.findall(r"""https?://[^\s"']+""", plans_text))

    pages = {}
    for route in ("/emergency/plan", "/emergency/stay", "/emergency/leave"):
        resp = client.get(route)
        assert resp.status_code == 200, route
        pages[route] = resp.text
        # Inline script is allowed by its hash only; nothing loads from another site.
        csp = resp.headers["Content-Security-Policy"]
        assert "default-src 'none'" in csp and "script-src 'sha256-" in csp
        # The only addresses outside the box are source links from plans.toml, opened in a
        # new tab. Nothing is loaded from another site.
        outside = re.findall(r"""https?://[^\s"'<>]+""", html.unescape(resp.text))
        assert outside and set(outside) <= source_urls, sorted(set(outside) - source_urls)
        assert resp.text.count("https://") == resp.text.count(
            '" target="_blank" rel="noopener">'
        ), route
        assert not re.search(r"""(?:src|action)\s*=\s*["']?https?:""", resp.text)
        hrefs = set(re.findall(r'href="([^"]*)"', resp.text))
        inside = {h for h in hrefs if not h.startswith("https://")}
        assert all(h.startswith(("/emergency", "/kiwix/", "#")) for h in inside), sorted(inside)

    plan, stay, leave = (pages[r] for r in ("/emergency/plan", "/emergency/stay", "/emergency/leave"))

    # The Plan page: the hosted home page's questions, what to expect, and the two plans.
    assert 'aria-current="page">Plan</a>' in plan
    assert 'id="situation"' in plan and 'id="expect"' in plan and 'id="plans"' in plan
    assert 'href="/emergency/stay"' in plan and 'href="/emergency/leave"' in plan
    assert 'href="/emergency/gear"><b>Gear guide</b>' in plan
    # Setting up your own copy is the hosted site's pitch; this is that copy.
    assert 'id="self-host"' not in plan

    # The stay and leave plans carry every item of plans.toml.
    assert 'aria-current="page">Stay Plan</a>' in stay
    assert 'aria-current="page">Leave Plan</a>' in leave
    both = stay + leave
    for item in iter_plan_items(plans):
        label = item.get("title") or item["heading"]
        assert html.escape(label) in both, item["id"]
    # They send you to the Plan page to change your answers, and don't repeat the questions.
    assert 'href="/emergency/plan#situation">Change your situation</a>' in stay
    assert 'class="opt"' not in stay
    # A source is its name, linked, as on the hosted site; the address is not spelled out.
    assert '<span class="url">' not in stay
    link = r'<a href="https://[^"]+" target="_blank" rel="noopener">'
    assert re.search(r'<p class="src">Sources: ' + link, stay)


def test_app_navigation_lists_the_planning_pages(tmp_path: Path) -> None:
    client = _client(tmp_path)
    expected_primary = [
        "Library",
        "Plan",
        "Supply Planner",
        "Print Cards",
        "Calculators",
        "Gear",
        "Maps",
    ]
    for route in ("/emergency", "/emergency/prep", "/emergency/calc", "/emergency/binder"):
        body = client.get(route).text
        nav = re.search(r'<nav class="navlinks".*?</nav>', body, re.DOTALL)
        assert nav is not None, route
        labels = re.findall(r">([^<]+)</a>", nav.group(0))
        assert labels[:7] == expected_primary, route

    for plan_route in ("/emergency/plan", "/emergency/stay", "/emergency/leave"):
        subnav = re.search(r'<nav class="subnav".*?</nav>', client.get(plan_route).text, re.DOTALL)
        assert subnav is not None, plan_route
        sub_labels = re.findall(r">([^<]+)</a>", subnav.group(0))
        assert sub_labels == ["Situation &amp; Overview", "Stay Plan", "Leave Plan"], plan_route

    lib_subnav = re.search(r'<nav class="subnav".*?</nav>', client.get("/emergency").text, re.DOTALL)
    assert lib_subnav is not None
    assert re.findall(r">([^<]+)</a>", lib_subnav.group(0)) == [
        "Search &amp; Quick Cards",
        "Manuals",
        "Add Manuals",
        "Encyclopedia",
    ]


def test_missing_plans_file_says_what_to_restore(tmp_path: Path) -> None:
    client = _client(tmp_path, STORMLAMP_PLANS=str(tmp_path / "nowhere" / "plans.toml"))
    resp = client.get("/emergency/stay")
    assert resp.status_code == 503
    assert "plans/plans.toml" in resp.text and "STORMLAMP_PLANS" in resp.text
    # The rest of the library keeps working.
    assert client.get("/emergency/binder").status_code == 200


def test_missing_gear_file_says_what_to_restore(tmp_path: Path) -> None:
    client = _client(tmp_path, STORMLAMP_GEAR=str(tmp_path / "nowhere" / "gear.toml"))
    resp = client.get("/emergency/gear")
    assert resp.status_code == 503
    assert "gear/gear.toml" in resp.text and "STORMLAMP_GEAR" in resp.text
    assert client.get("/emergency/plan").status_code == 200


def test_plan_site_refuses_a_link_it_has_no_page_for() -> None:
    plans = load_plans(repo_root() / "plans" / "plans.toml")
    site = app_plan_site()
    assert site.href("stay/#months") == "/emergency/stay#months"
    assert site.href("#situation") == "#situation"
    assert set(APP_PAGES.values()) >= {"/emergency/stay", "/emergency/leave", "/emergency/gear"}

    def header(*, title: str, subtitle: str, active: str) -> str:
        return f"<header>{title}</header>"

    # A copy that leaves out a page the plans link to fails loudly instead of printing a dead link.
    with pytest.raises(ValueError, match="No page for link"):
        render_stay_page(plans, PlanSite(header=header, pages={"stay/": "stay.html"}))


def test_plan_pages_include_clean_air_fallout_apartment_and_peninsula_updates(tmp_path: Path) -> None:
    client = _client(tmp_path)
    plan_html = client.get("/emergency/plan").text
    stay_html = client.get("/emergency/stay").text
    leave_html = client.get("/emergency/leave").text

    # 1. Home #situation hides the hot-weather callout until "hot" is chosen
    assert 'class="heat-note hidden-by-sit" data-sit-show="hot"' in plan_html

    # 2. Stay Plan: clean air + fallout + apartment cooking/water + highrise pantry swap
    assert 'data-item="clean-air"' in stay_html
    assert 'data-item="fallout-shelter"' in stay_html
    assert 'data-item="cooking" data-hide="apartment,highrise"' in stay_html
    assert 'data-item="apartment-cooking" data-show="apartment,highrise"' in stay_html
    assert "Instant Pot" in stay_html
    assert 'data-item="pantry" data-hide="highrise"' in stay_html
    assert 'data-item="pantry-highrise" data-show="highrise"' in stay_html
    assert "unit breaker box" in stay_html
    # Performative/failed-RCT items omitted per QALYs-per-pixel bar
    assert "oximeter" not in stay_html.lower()
    assert "manual release cord" not in stay_html.lower()

    # 3. Leave Plan: stay-put box + waterborne ferry & bike/foot backup route guidance
    assert 'id="stay-put"' in leave_html
    assert "When staying put beats leaving" in leave_html
    assert "ferry landings, and bike or foot routes" in leave_html
