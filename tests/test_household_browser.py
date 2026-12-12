"""Exercise the public build in Chromium, including reloads, other tabs, and print."""

from __future__ import annotations

import datetime as dt
import shutil
import sys
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlparse

import pytest

from stormlamp.config import repo_root

pw = pytest.importorskip("playwright.sync_api", reason="Install the web extra to run Chromium tests")
ORIGIN = "http://testserver/stormlamp/"


@pytest.fixture(scope="module")
def browser(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[pw.Browser, Path]]:
    site = str(repo_root() / "site")
    if site not in sys.path:
        sys.path.insert(0, site)
    from stormlamp_site.builder import build_public_site

    out = tmp_path_factory.mktemp("public")
    build_public_site(
        repo_root=repo_root(), output_dir=out, base_path="/stormlamp/", env={}, today=dt.date(2026, 12, 3)
    )
    with pw.sync_playwright() as engine:
        executable = (
            shutil.which("chromium") if not Path(engine.chromium.executable_path).exists() else None
        )
        with engine.chromium.launch(executable_path=executable) as chromium:
            yield chromium, out


@pytest.fixture()
def page(browser: tuple[pw.Browser, Path]) -> Iterator[pw.Page]:
    chromium, out = browser

    def serve(route: pw.Route) -> None:
        if route.request.url.startswith(ORIGIN):
            rel = urlparse(route.request.url).path.removeprefix("/stormlamp/")
            path = out / rel
            if path.is_dir():
                path /= "index.html"
            if path.is_file():
                route.fulfill(path=path)
                return
        route.abort()

    with chromium.new_context(viewport={"width": 900, "height": 850}) as context:
        context.route("**/*", serve)
        context.set_default_timeout(5000)
        errors = []
        context.on("page", lambda p: p.on("pageerror", lambda error: errors.append(error)))
        yield context.new_page()
        assert not errors


@pytest.mark.parametrize("returning", [False, True])
def test_weather_changes_update_stay_and_saved_planner(page: pw.Page, returning: bool) -> None:
    if returning:
        page.goto(ORIGIN + "prep/")
        page.click("#more-setup summary")
        page.click("[data-cond=air_bio]")
        page.click("[data-days='14']")
    page.goto(ORIGIN)
    page.click("[data-v=hot]")
    page.click("[data-v=highrise]")
    page.click("#situation .sit-cta a")
    page.reload()
    assert "42 gallons" in page.get_attribute("#f-water_amount", "placeholder")
    page.locator('a[href="/stormlamp/prep/"]').first.click()
    page.click("#more-setup summary")
    assert page.inner_text("#sum-water") == "42 gal"
    assert page.is_visible("[data-cond=extreme_heat].active")
    if returning:
        assert page.is_visible("[data-cond=air_bio].active")
    page.click("[data-cond=extreme_heat]")
    page.goto(ORIGIN)
    assert page.get_attribute("[data-v=hot]", "aria-pressed") == "false"
    assert page.get_attribute("[data-v=highrise]", "aria-pressed") == "true"
    page.click("#situation .sit-cta a")
    assert "28 gallons" in page.get_attribute("#f-water_amount", "placeholder")


def test_members_and_pet_sizes_follow_planner_edits_in_open_tabs(page: pw.Page) -> None:
    page.goto(ORIGIN + "prep/")
    home = page.context.new_page()
    home.goto(ORIGIN)
    stay = page.context.new_page()
    stay.goto(ORIGIN + "stay/")
    assert not stay.is_visible("#h-children")
    assert not stay.is_visible("#h-pets")
    page.click('button[aria-label="Increase children"]')
    page.click('button[aria-label="Increase dogs"]')
    page.click("[data-dogsize=large]")
    for name in ("children", "pets"):
        pw.expect(home.locator(f"[data-v={name}]")).to_have_attribute("aria-pressed", "true")
        pw.expect(stay.locator(f"#h-{name}")).to_be_visible()
    gallons = page.inner_text("#sum-water").split()[0]
    pw.expect(stay.locator("#f-water_amount")).to_have_attribute(
        "placeholder", f"For example: {gallons} gallons (14 days for us)"
    )
    home.fill("[data-cnt=children]", "0")
    pw.expect(stay.locator("#h-children")).to_be_hidden()
    pw.expect(page.locator("#val-children")).to_have_text("0")
    page.reload()
    assert page.is_visible("[data-dogsize=large].active")
    page.click('button[aria-label="Increase cats"]')
    page.click('button[aria-label="Decrease dogs"]')
    home.reload()
    assert home.input_value("[data-cnt=dogs]") == "0"
    assert home.get_attribute("[data-v=pets]", "aria-pressed") == "true"
    home.click("[data-v=pets]")
    assert home.is_visible("#pet-count-note")
    assert home.get_attribute("[data-v=pets]", "aria-pressed") == "true"
    page.reload()
    assert page.inner_text("#val-cats") == "1"


def test_planner_tabs_follow_a_cleared_food_choice(page: pw.Page) -> None:
    page.goto(ORIGIN + "prep/")
    page.click("#food-mode-nocook")
    other = page.context.new_page()
    other.goto(ORIGIN + "prep/")
    other.click("#more-setup summary")
    other.click("[data-gear=gas_range]")
    # Changing cooking equipment clears the manual choice and recomputes the default.
    pw.expect(other.locator("#food-mode-mix.active")).to_be_visible()
    pw.expect(page.locator("#food-mode-mix.active")).to_be_visible()
    page.click("[data-days='30']")
    other.reload()
    assert other.is_visible("#food-mode-mix.active")


def test_pickup_answer_survives_changing_travel_and_printing(page: pw.Page, tmp_path: Path) -> None:
    page.goto(ORIGIN)
    page.locator('a[href="/stormlamp/leave/"]').first.click()
    assert not page.is_visible("#h-no-car")
    page.goto(ORIGIN)
    page.click("[data-v=no_car]")
    page.locator('a[href="/stormlamp/leave/"]').first.click()
    page.fill("#f-driver_pickup", "Corner of Elm and Pine")
    page.check("[data-k=driver_agreed]")
    page.locator('a[href="/stormlamp/#situation"]').first.click()
    page.click("[data-v=car_place]")
    page.locator('a[href="/stormlamp/leave/"]').first.click()
    page.reload()
    assert page.is_visible("#f-driver_pickup")
    assert page.is_checked("[data-k=driver_agreed]")
    page.emulate_media(media="print")
    assert page.is_visible("[data-pv=driver_pickup]")
    assert page.inner_text("[data-pv=driver_pickup]") == "Corner of Elm and Pine"
    assert page.pdf(path=tmp_path / "leave.pdf", format="Letter").startswith(b"%PDF")


def test_previously_saved_counts_and_weather_override_stale_planner_settings(page: pw.Page) -> None:
    page.goto(ORIGIN)
    page.evaluate("""() => {
        localStorage.setItem("stormlamp-situation", JSON.stringify({
            weather: ["hot"], household: ["frail"], counts: {adults: 2, children: 1, dogs: 1}
        }));
        localStorage.setItem("stormlamp_prep_v2", JSON.stringify({
            days: 14, adults: 2, children: 1, dogs: 1, conds: ["air_bio"],
            dogSize: "small", checked: {example: true}
        }));
    }""")
    page.reload()
    for name in ("frail", "children", "pets", "hot"):
        assert page.get_attribute(f"[data-v={name}]", "aria-pressed") == "true"
    page.goto(ORIGIN + "prep/")
    page.click("#more-setup summary")
    assert page.is_visible("[data-cond=extreme_heat].active")
    assert page.is_visible("[data-cond=air_bio].active")
    page.click("[data-days='14']")
    saved = page.evaluate('JSON.parse(localStorage.getItem("stormlamp_prep_v2"))')
    assert saved["checked"] == {"example": True}
    assert saved["dogSize"] == "small"
    page.goto(ORIGIN + "stay/")
    assert page.is_visible("#h-children") and page.is_visible("#h-pets")
