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
