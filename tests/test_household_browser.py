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


def test_food_goals_ignore_gear_and_sync_between_tabs(page: pw.Page) -> None:
    page.goto(ORIGIN + "prep/")
    page.fill("#food-duration", "180")
    assert page.input_value("#custom-days") == "180"
    assert page.inner_text("#sum-water") == "360 gal"
    pw.expect(page.locator("#food-no-cook")).to_have_value("68")
    pw.expect(page.locator("#food-coldFull")).to_have_text("68 days")
    pw.expect(page.locator("#food-notes")).to_contain_text("No stove selected")
    page.click("#food-mode-nocook")
    other = page.context.new_page()
    other.goto(ORIGIN + "prep/")
    other.click("#more-setup summary")
    other.click("[data-gear=gas_range]")
    other.click("[data-gear=battery_solar]")
    pw.expect(page.locator("#food-mode-nocook.active")).to_be_visible()
    page.click("[data-days='30']")
    pw.expect(other.locator("#food-no-cook")).to_have_value("30")
    pw.expect(other.locator("#food-duration")).to_have_value("30")
    other.click("#food-mode-mix")
    pw.expect(page.locator("#food-no-cook")).to_have_value("19")
    pw.expect(page.locator("#food-notes")).not_to_contain_text("No stove selected")
    page.fill("#food-no-cook", "12")
    pw.expect(other.locator("#food-no-cook")).to_have_value("12")
    other.reload()
    assert other.input_value("#food-mix") == "12"


def capture_clipboard(page: pw.Page) -> None:
    page.add_init_script(
        "Object.defineProperty(navigator, 'clipboard', "
        "{value: {writeText: async text => {window.copied = text;}}});"
    )


def test_regular_can_example_survives_copy_and_print(page: pw.Page) -> None:
    capture_clipboard(page)
    page.goto(ORIGIN + "prep/")
    page.click("#food-mode-mix")
    example = page.locator('[data-item-id="can_opener"] .item-note')
    pw.expect(example).to_contain_text("15 oz (425 g) can of beans")
    page.click("#btn-copy-top")
    assert example.inner_text() in page.evaluate("window.copied")
    page.click("#btn-prompt")
    assert "regular cans by size and count" in page.evaluate("window.copied")
    page.emulate_media(media="print")
    pw.expect(example).to_be_visible()


def test_groceries_count_surplus_keep_edits_and_save_locally(page: pw.Page) -> None:
    page.goto(ORIGIN + "prep/")
    page.click("[data-days='180']")
    rice = page.get_by_role("group", name="White rice", exact=True)
    beans = page.get_by_role("group", name="Canned beans", exact=True)
    assert rice.locator(".buy").inner_text() == "6 bags"
    beans_plan = beans.locator(".plan input").input_value()
    rice.locator(".plan input").fill("4")
    rice.locator(".have input").fill("3")
    assert rice.locator(".buy").inner_text() == "1 bag"
    assert beans.locator(".plan input").input_value() == beans_plan
    pw.expect(page.locator("#food-short")).to_contain_text("short overall")
    rice.locator(".have input").fill("7")
    pw.expect(rice.locator(".buy")).to_have_attribute("aria-label", "Stocked")
    pw.expect(page.locator("#food-hand")).to_have_text("55 days")
    pw.expect(page.locator("#food-full")).to_have_text("187 days")
    pw.expect(page.locator("#food-coldHand")).to_have_text("0 days")
    pw.expect(page.locator("#food-short")).to_be_hidden()

    page.fill("#food-no-cook", "100")
    pw.expect(page.locator("#food-proposal")).to_be_visible()
    assert beans.locator(".plan input").input_value() == beans_plan
    page.click("#food-keep")
    pw.expect(page.locator("#food-short")).to_contain_text("short without cooking")
    page.reload()
    pw.expect(page.locator("#food-proposal")).to_be_hidden()
    home = page.context.new_page()
    home.goto(ORIGIN)
    home.fill("[data-cnt=adults]", "3")
    pw.expect(page.locator("#food-proposal")).to_be_visible()
    assert beans.locator(".plan input").input_value() == beans_plan
    page.click("#food-apply")
    assert beans.locator(".plan input").input_value() != beans_plan
    assert rice.locator(".plan input").input_value() == "4"
    assert rice.locator(".have input").input_value() == "7"
    pw.expect(page.locator("#food-short")).to_be_hidden()
    page.click("#unit-metric")
    pw.expect(rice.locator(".pack")).to_have_text("9.07 kg bag")


def test_shopping_list_copies_only_packages_still_needed(page: pw.Page) -> None:
    capture_clipboard(page)
    page.goto(ORIGIN + "prep/")
    page.fill("#food-duration", "180")
    for row in page.locator("#food-list .food-row").all():
        row.locator(".have input").fill(row.locator(".plan input").input_value())
    page.get_by_label("Rolled oats, Have", exact=True).fill("9")
    page.get_by_label("White rice, Have", exact=True).fill("2")
    page.get_by_label("Pasta, Have", exact=True).fill("22")
    page.get_by_label("Canned beans, Have", exact=True).fill("51")
    grains = page.get_by_role("button", name="Grains & pasta")
    grains.click()
    copy = page.get_by_role("button", name="Copy shopping list")
    copy.click()
    expected = (
        "Grains & pasta\n"
        "☐ White rice — 80 lb (4 \u00d7 20 lb bags)\n"
        "☐ Pasta — 2 lb (2 \u00d7 1 lb boxes)\n\n"
        "Beans, meat & fish\n☐ Canned beans — 1 \u00d7 15 oz can"
    )
    assert page.evaluate("window.copied") == expected
    status = page.locator(".food-copy-action > [role=status]")
    pw.expect(status).to_have_text("List copied.")
    pw.expect(copy).to_have_accessible_name("Copy shopping list")
    pw.expect(grains).to_have_attribute("aria-expanded", "false")
    page.click("#unit-metric")
    copy.press("Enter")
    assert "☐ White rice — 36.29 kg (4 \u00d7 9.07 kg bags)" in page.evaluate("window.copied")

    grains.click()
    page.get_by_label("White rice, Have", exact=True).fill("6")
    page.get_by_label("Pasta, Have", exact=True).fill("24")
    page.get_by_label("Canned beans, Have", exact=True).fill("52")
    page.evaluate("window.copied = 'previous clipboard contents'")
    copy.click()
    pw.expect(status).to_have_text("Nothing to buy.")
    assert page.evaluate("window.copied") == "previous clipboard contents"
    page.emulate_media(media="print")
    pw.expect(page.locator("#food-copy")).to_be_hidden()
    pw.expect(status).to_be_hidden()


def test_shopping_list_without_clipboard_api(page: pw.Page) -> None:
    page.goto(ORIGIN + "prep/")
    page.click("#food-add")
    page.fill("#food-name", "Flatbread")
    page.click("#food-save")
    page.get_by_label("Flatbread, Plan", exact=True).fill("3")
    page.evaluate("""() => {
        Object.defineProperty(navigator, 'clipboard', {value: undefined});
        document.execCommand = command => {
            window.copied = document.activeElement.value;
            return command === 'copy';
        };
    }""")
    copy = page.locator("#food-copy")
    copy.click()
    assert page.evaluate("window.copied").endswith("\n\nOther foods\n☐ Flatbread — 3 packages")
    pw.expect(copy).to_be_focused()
    pw.expect(page.locator("#food-copy-status")).to_have_text("List copied.")
    page.evaluate("document.execCommand = () => false")
    copy.click()
    pw.expect(page.locator("#food-copy-status")).to_have_text("Could not copy.")
    pw.expect(copy).to_be_focused()


def test_food_groups_fold_independently_without_changing_the_list(page: pw.Page) -> None:
    capture_clipboard(page)
    page.goto(ORIGIN + "prep/")
    starters = page.get_by_role("button", name="Other starter foods")
    assert page.locator('#food-list [aria-expanded="false"]').count() == 0
    pw.expect(starters).to_have_attribute("aria-expanded", "true")
    starters.press("Enter")
    pw.expect(starters).to_have_attribute("aria-expanded", "false")
    starters.press("Enter")
    pw.expect(page.get_by_label("White rice, Plan", exact=True)).to_be_visible()
    page.fill("#food-duration", "180")
    grains = page.get_by_role("button", name="Grains & pasta")
    rice = page.get_by_label("White rice, Have", exact=True)
    rice.fill("6")
    before = page.locator(".food-summary").inner_text()
    grains.press("Space")
    pw.expect(grains).to_have_attribute("aria-expanded", "false")
    pw.expect(grains).to_contain_text("1 of 3 stocked")
    pw.expect(rice).to_be_hidden()
    pw.expect(page.get_by_label("Canned beans, Have", exact=True)).to_be_visible()
    assert page.locator(".food-summary").inner_text() == before
    page.click("#btn-copy-top")
    assert "White rice (20 lb bag) — Plan 6 · Have 6 · Buy 0" in page.evaluate("window.copied")
    page.emulate_media(media="print")
    pw.expect(page.locator("#food-list .product").filter(has_text="White rice")).to_be_visible()
    page.emulate_media(media="screen")
    page.click("#unit-metric")
    pw.expect(grains).to_have_attribute("aria-expanded", "false")
    grains.click()
    assert rice.input_value() == "6"
    grains.click()
    page.reload()
    pw.expect(grains).to_have_attribute("aria-expanded", "true")
    assert rice.input_value() == "6"


def test_food_editor_and_copy_work_on_a_phone(page: pw.Page) -> None:
    page.set_viewport_size({"width": 360, "height": 740})
    capture_clipboard(page)
    page.goto(ORIGIN + "prep/")
    page.locator("#food-list .product").filter(has_text="Canned fruit").click()
    page.fill("#food-name", "Peaches")
    page.click("#food-save")
    page.locator("#food-list .product").filter(has_text="Peaches").click()
    page.click("#food-duplicate")
    page.fill("#food-name", "Pears")
    page.click("#food-save")
    assert page.get_by_label("Pears, Plan", exact=True).input_value() == "0"
    assert page.get_by_label("Pears, Have", exact=True).input_value() == "0"
    page.get_by_label("Pears, Plan", exact=True).fill("10")
    page.get_by_label("Pears, Have", exact=True).fill("2")
    group = page.get_by_role("button", name="Beans, meat & fish")
    group.click()
    page.click("#food-add")
    page.fill("#food-name", "Stew <sample>")
    page.select_option("#food-similar", "meals")
    assert page.is_checked("#food-ready")
    assert page.is_visible("#food-source")
    assert page.input_value("#food-energy") == "420"
    page.fill("#food-size", "16 oz")
    assert not page.input_value("#food-energy")
    page.click("#food-save")
    pw.expect(group).to_have_attribute("aria-expanded", "true")
    pw.expect(page.get_by_label("Stew <sample>, Plan", exact=True)).to_be_focused()
    before = page.inner_text("#food-full")
    page.get_by_label("Stew <sample>, Plan", exact=True).fill("20")
    assert page.inner_text("#food-full") == before
    pw.expect(page.locator("#food-missing")).to_be_visible()
    page.click("#food-copy")
    shopping = page.evaluate("window.copied")
    assert "☐ Pears — 7.5 lb (8 \u00d7 15 oz cans)" in shopping
    assert "☐ Stew <sample> — 20 lb (20 \u00d7 16 oz cans)" in shopping
    page.reload()
    page.locator("#food-list .product").filter(has_text="Stew <sample>").click()
    page.fill("#food-energy", "420")
    page.uncheck("#food-ready")
    page.click("#food-save")
    assert page.inner_text("#food-full") != before
    assert page.inner_text("#food-coldFull") == before
    assert page.is_hidden("#food-missing")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.click("#btn-copy-top")
    copied = page.evaluate("window.copied")
    assert "Pears (15 oz can, ready to eat) — Plan 10 · Have 2 · Buy 8" in copied
    assert "Stew <sample>" in copied
    page.click("#btn-prompt")
    assert "Stew <sample>" not in page.evaluate("window.copied")
    assert "Stew <sample>" not in page.evaluate("localStorage.getItem('stormlamp-situation')")
    page.locator("#food-list .product").filter(has_text="Pears").click()
    page.click("#food-remove")
    page.click("#food-cancel")
    page.click("#food-remove")
    page.click("#food-confirm-remove")
    page.reload()
    assert "Pears" not in page.inner_text("#food-list")
    assert "Peaches" in page.inner_text("#food-list")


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
