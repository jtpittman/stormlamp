#!/usr/bin/env python3
"""CLI entrypoint for building and linting the Stormlamp public static web suite.

Examples:
  uv run python site/build.py
  uv run python site/build.py --out _site --base-path /stormlamp/
  uv run python site/build.py --lint-only
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_SITE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SITE_DIR.parent
for _p in (str(_SITE_DIR), str(_REPO_ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from stormlamp_site.builder import build_public_site  # noqa: E402
from stormlamp_site.catalog import lint_catalog_file  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build or lint the Stormlamp public static web suite (_site/)."
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=_REPO_ROOT / "_site",
        help="Output directory for generated static files (default: _site)",
    )
    parser.add_argument(
        "--base-path",
        default="/",
        help="Deployment URL base path (e.g. '/' or '/stormlamp/')",
    )
    parser.add_argument(
        "--catalog",
        type=Path,
        default=_SITE_DIR / "gear_catalog.toml",
        help="Path to gear_catalog.toml",
    )
    parser.add_argument(
        "--lint-only",
        action="store_true",
        help="Lint site/gear_catalog.toml without writing _site/",
    )
    parser.add_argument(
        "--fail-on-stale",
        action="store_true",
        help="Exit non-zero if any catalog pick has an expired last_verified date",
    )
    args = parser.parse_args(argv)

    lint = lint_catalog_file(args.catalog)
    if not lint.ok:
        for err in lint.errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    if lint.stale_picks:
        for warn in lint.stale_picks:
            print(f"STALE: {warn}", file=sys.stderr)
        if args.fail_on_stale:
            return 1

    if args.lint_only:
        print(f"OK: {args.catalog} passed catalog lint.")
        return 0

    report = build_public_site(
        repo_root=_REPO_ROOT,
        output_dir=args.out,
        base_path=args.base_path,
        catalog_path=args.catalog,
    )
    print(
        f"Built Stormlamp public site -> {report.output_dir} "
        f"(base={report.base_path}, pages={len(report.pages_written)}, "
        f"prep_paid={report.prep_paid_links}, gear_paid={report.gear_paid_links})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
