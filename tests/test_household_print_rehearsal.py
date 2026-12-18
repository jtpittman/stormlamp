"""Automate the December 11 offline household print rehearsal in Chromium.

Builds and extracts `stormlamp-offline.zip`, blocks external network access,
opens the extracted local HTML files over `file://`, fills the ten fictional
answers from `docs/household-print-test.md`, reloads both plans, prints US
Letter PDFs, and verifies the extracted PDF text against field labels and
same-page grouping.

Run with:
    uv run --extra web pytest tests/test_household_print_rehearsal.py
"""

from __future__ import annotations

import datetime as dt
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from stormlamp.config import repo_root

pw = pytest.importorskip("playwright.sync_api", reason="Install the web extra to run Chromium tests")

STAY_ANSWERS: tuple[tuple[str, str, str], ...] = (
    ("water_amount", "How much we have", "12 gallons"),
    ("meds_where", "Medicines and doses", "Hall cabinet"),
    ("checkin_who", "Who needs a check-in", "Morgan"),
    ("checkin_by", "Who will check", "Alex by text at 6 p.m."),
)

# Keep travel_how distinct from driver_who ("Sam") so a missing driver cannot
# pass by matching another field.
LEAVE_ANSWERS: tuple[tuple[str, str, str], ...] = (
    ("first_who", "Who", "Casey"),
    ("first_where", "Where", "12 Birch Street"),
    ("travel_how", "How we'll travel", "Friend's car"),
    ("driver_who", "Who'll drive us", "Sam"),
    ("driver_pickup", "Where they'll pick us up", "Library entrance"),
    ("driver_backup", "Backup if they can't", "Bus 4"),
)

RIDE_GROUP_FIELDS: tuple[tuple[str, str], ...] = (
    ("Who'll drive us", "Sam"),
    ("Where they'll pick us up", "Library entrance"),
    ("Backup if they can't", "Bus 4"),
)


def _extract_pdf_pages(pdf_path: Path) -> list[str]:
    """Return layout-preserving text for each page of `pdf_path` via pdftotext."""
    pdftotext = shutil.which("pdftotext")
    assert pdftotext is not None, "pdftotext (poppler-utils) is required to inspect printed PDFs"
    result = subprocess.run(
        [pdftotext, "-layout", str(pdf_path), "-"],
        check=True,
        capture_output=True,
        text=True,
    )
    pages = [page for page in result.stdout.split("\x0c") if page.strip()]
    assert pages, f"No text extracted from {pdf_path}"
    return pages


def _label_value_pattern(label: str, value: str) -> re.Pattern[str]:
    return re.compile(rf"^\s*{re.escape(label)}\s{{2,}}{re.escape(value)}\s*$", re.MULTILINE)


def _find_labeled_answer_page(pages: list[str], label: str, value: str) -> int:
    """Return the 1-based page number containing `label` paired with `value`."""
    pattern = _label_value_pattern(label, value)
    matches = [idx for idx, text in enumerate(pages, start=1) if pattern.search(text)]
    assert matches, (
        f"Expected printed label {label!r} with answer {value!r} in PDF text, "
        f"but it was missing across all {len(pages)} pages"
    )
    return matches[0]


def _slice_section(text: str, start_heading: str, end_heading: str | None = None) -> str:
    start = text.find(start_heading)
    assert start != -1, f"Missing section heading {start_heading!r} in PDF text"
    if end_heading is None:
        return text[start:]
    end = text.find(end_heading, start + len(start_heading))
    assert end != -1, f"Missing following heading {end_heading!r} in PDF text"
    return text[start:end]


def _build_and_extract_offline_bundle(tmp_path: Path) -> Path:
    site_dir = str(repo_root() / "site")
    if site_dir not in sys.path:
        sys.path.insert(0, site_dir)
    from stormlamp_site.builder import build_public_site

    site_out = tmp_path / "public-site"
    build_public_site(
        repo_root=repo_root(),
        output_dir=site_out,
        base_path="/",
        env={},
        today=dt.date(2026, 12, 11),
    )
    zip_path = site_out / "stormlamp-offline.zip"
    assert zip_path.is_file(), "build_public_site did not produce stormlamp-offline.zip"

    extracted = tmp_path / "extracted"
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(extracted)

    bundle_dir = extracted / "stormlamp-offline"
    assert (bundle_dir / "stay.html").is_file()
    assert (bundle_dir / "leave.html").is_file()
    return bundle_dir


def test_offline_household_print_rehearsal(tmp_path: Path) -> None:
    """Run the offline ZIP household print rehearsal and verify printed PDFs."""
    bundle_dir = _build_and_extract_offline_bundle(tmp_path)
    bundle_uri_prefix = bundle_dir.resolve().as_uri().rstrip("/") + "/"
    stay_file = bundle_dir / "stay.html"
    leave_file = bundle_dir / "leave.html"

    attempted_external_requests: list[str] = []
    page_errors: list[object] = []

    def is_allowed_local_url(url: str) -> bool:
        return url.startswith(bundle_uri_prefix) or url.startswith("data:")

    def block_external_network(route: pw.Route) -> None:
        url = route.request.url
        if is_allowed_local_url(url):
            route.continue_()
            return
        attempted_external_requests.append(url)
        route.abort()

    def record_non_local_request(request: pw.Request) -> None:
        if not is_allowed_local_url(request.url) and request.url not in attempted_external_requests:
            attempted_external_requests.append(request.url)

    stay_pdf = tmp_path / "stay.pdf"
    leave_pdf = tmp_path / "leave.pdf"

    with pw.sync_playwright() as engine:
        executable = (
            shutil.which("chromium") if not Path(engine.chromium.executable_path).exists() else None
        )
        with (
            engine.chromium.launch(executable_path=executable) as chromium,
            chromium.new_context(offline=True, viewport={"width": 1280, "height": 900}) as context,
        ):
            context.set_default_timeout(5000)
            context.route("**/*", block_external_network)
            context.on("request", record_non_local_request)
            context.on("page", lambda p: p.on("pageerror", lambda error: page_errors.append(error)))
            context.add_init_script(
                "window.__printCalls = 0; window.print = () => { window.__printCalls += 1; };"
            )

            page = context.new_page()

            # 1. Open local Stay plan, pick apartment + no-car, fill Stay answers, reload, print.
            page.goto(stay_file.resolve().as_uri())
            page.click("#sitpick summary")
            assert page.input_value('input[data-cnt="adults"]') == "2"
            page.click('[data-v="apartment"]')
            page.click('[data-v="no_car"]')
            pw.expect(page.locator("#sit-chips")).to_contain_text("Low-rise apartment")
            pw.expect(page.locator("#sit-chips")).to_contain_text("No car")

            for field_id, _label, value in STAY_ANSWERS:
                page.fill(f"#f-{field_id}", value)

            page.reload()
            pw.expect(page.locator("#sit-chips")).to_contain_text("Low-rise apartment")
            pw.expect(page.locator("#sit-chips")).to_contain_text("No car")
            for field_id, _label, value in STAY_ANSWERS:
                assert page.input_value(f"#f-{field_id}") == value

            stay_print_btn = page.locator("[data-print]").first
            pw.expect(stay_print_btn).to_be_visible()
            stay_print_btn.click()
            assert page.evaluate("window.__printCalls") == 1

            stay_pdf_bytes = page.pdf(path=stay_pdf, format="Letter")
            assert stay_pdf_bytes.startswith(b"%PDF")

            # 2. Open local Leave plan, check carried-over situation, fill Leave answers, reload, print.
            page.locator('a[href="leave.html"]').first.click()
            page.wait_for_load_state("load")
            assert page.url == leave_file.resolve().as_uri()
            pw.expect(page.locator("#sit-chips")).to_contain_text("Low-rise apartment")
            pw.expect(page.locator("#sit-chips")).to_contain_text("No car")
            pw.expect(page.locator("#h-no-car")).to_be_visible()

            for field_id, _label, value in LEAVE_ANSWERS:
                page.fill(f"#f-{field_id}", value)
            page.check('[data-k="driver_agreed"]')

            page.reload()
            pw.expect(page.locator("#h-no-car")).to_be_visible()
            for field_id, _label, value in LEAVE_ANSWERS:
                assert page.input_value(f"#f-{field_id}") == value
            assert page.is_checked('[data-k="driver_agreed"]')

            leave_print_btn = page.locator("[data-print]").first
            pw.expect(leave_print_btn).to_be_visible()
            leave_print_btn.click()
            assert page.evaluate("window.__printCalls") == 1

            leave_pdf_bytes = page.pdf(path=leave_pdf, format="Letter")
            assert leave_pdf_bytes.startswith(b"%PDF")

    assert not attempted_external_requests, (
        f"Offline rehearsal attempted external requests: {attempted_external_requests}"
    )
    assert not page_errors, f"Page errors during offline rehearsal: {page_errors}"

    # 3. Verify Stay PDF text: 2 pages, apartment guidance, and all 4 labeled answers.
    stay_pages = _extract_pdf_pages(stay_pdf)
    assert len(stay_pages) == 2
    assert "YOU PICKED LOW-RISE APARTMENT" in "\n".join(stay_pages)
    for _field_id, label, value in STAY_ANSWERS:
        _find_labeled_answer_page(stay_pages, label, value)

    # 4. Verify Leave PDF text: 2 pages, all 6 labeled answers under their sections,
    #    and driver + pickup point + backup grouped on the same page.
    leave_pages = _extract_pdf_pages(leave_pdf)
    assert len(leave_pages) == 2
    leave_all = "\n".join(leave_pages)

    first_choice_section = _slice_section(leave_all, "Our first choice", "Backup place")
    assert _label_value_pattern("Who", "Casey").search(first_choice_section)
    assert _label_value_pattern("Where", "12 Birch Street").search(first_choice_section)

    routes_section = _slice_section(leave_all, "Our routes and transport", "A go bag by the door")
    assert _label_value_pattern("How we'll travel", "Friend's car").search(routes_section)

    ride_pages: dict[str, int] = {}
    for label, value in RIDE_GROUP_FIELDS:
        ride_pages[label] = _find_labeled_answer_page(leave_pages, label, value)

    assert len(set(ride_pages.values())) == 1, (
        f"Expected driver, pickup point, and backup on the same Leave PDF page, got: {ride_pages}"
    )
    ride_page_num = next(iter(ride_pages.values()))
    ride_page_text = leave_pages[ride_page_num - 1]
    no_car_section = _slice_section(ride_page_text, "Leaving without a car")
    for label, value in RIDE_GROUP_FIELDS:
        assert _label_value_pattern(label, value).search(no_car_section), (
            f"Expected {label!r} -> {value!r} under 'Leaving without a car' on page {ride_page_num}"
        )
    assert "Our driver has said yes" in no_car_section
