"""Wording checks for the bundled offline map viewer."""

from __future__ import annotations

from stormlamp.config import repo_root


def _viewer() -> str:
    path = repo_root() / "src" / "stormlamp" / "static" / "maps" / "viewer.html"
    return path.read_text(encoding="utf-8")


def test_measure_readouts_spell_out_minutes() -> None:
    viewer = _viewer()
    # "Walk ~144m" read as metres; both the status bar and the Directory readout say "min".
    assert viewer.count('Walk ~" + walkMin + " min') == 2
    assert 'walkMin + "m"' not in viewer


def test_directory_search_says_when_nothing_matches() -> None:
    viewer = _viewer()
    assert "if (filtered.length === 0 && !coordMatch) {" in viewer
    assert '"No saved places match \\u201c" + rawQ + "\\u201d."' in viewer
    assert "This list only searches the places saved on this map, not every address." in viewer
    # The query is shown with textContent, never concatenated into innerHTML.
    block = viewer[viewer.index("if (filtered.length === 0 && !coordMatch) {") :]
    block = block[: block.index("filtered.forEach")]
    assert "innerHTML" not in block


def test_my_gps_is_offered_only_where_the_browser_allows_location() -> None:
    viewer = _viewer()
    # Stormlamp serves plain http on the household network, where browsers never share
    # location. The button starts hidden and appears only in a secure context (https or
    # the machine itself), so nobody presses something that cannot work.
    assert '<button id="btn-gps" class="btn-ctrl" type="button" hidden>My GPS</button>' in viewer
    assert "gpsBtn.hidden = !(window.isSecureContext && navigator.geolocation);" in viewer
    assert ".btn-ctrl[hidden] { display: none; }" in viewer
    # No message sends people to a self-signed https address.
    assert "certificate" not in viewer
    assert "8443" not in viewer
    assert "https://" not in viewer


def test_gps_problems_are_explained_on_the_page_not_in_an_alert() -> None:
    viewer = _viewer()
    assert "alert(" not in viewer
    assert 'id="gps-note" role="status" hidden' in viewer
    # Refused permission and no fix get their own plain messages.
    assert "Location permission was refused." in viewer
    assert "No GPS fix." in viewer
    assert "GPS fix failed" not in viewer
    # The dismiss control is a small corner button outside the text, so it cannot stretch a
    # line.
    assert '<button id="gps-note-close" type="button" aria-label="Dismiss this message">&times;' in viewer
    assert "#gps-note { display: flex; align-items: flex-start;" in viewer
    # Messages are set with textContent, never innerHTML.
    block = viewer[viewer.index("function showGpsNote(") : viewer.index("function hideGpsNote(")]
    assert "innerHTML" not in block
