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
