#!/usr/bin/env python3
"""Build the GitHub Pages live demo into docs/.

GitHub Pages only serves static files, so the public demo runs the same SPA
with ``static/js/local-backend.js`` loaded in front of the normal API layer.
That module keeps the box office state in the visitor's browser (localStorage)
and mirrors the Python server's REST contract.

Usage:
    python3 scripts/build_pages.py
    python3 scripts/build_pages.py --check
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = ROOT / "static"
DOCS_DIR = ROOT / "docs"
SITE_DIR = DOCS_DIR / "static"


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:10]


def build_index() -> str:
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")

    css_hash = file_hash(STATIC_DIR / "css" / "styles.css")
    app_hash = file_hash(STATIC_DIR / "js" / "app.js")
    local_hash = file_hash(STATIC_DIR / "js" / "local-backend.js")

    html = html.replace(
        'href="static/css/styles.css"',
        f'href="static/css/styles.css?v={css_hash}"',
    )
    html = html.replace(
        '<script src="static/js/app.js" defer></script>',
        f'<script src="static/js/local-backend.js?v={local_hash}" defer></script>\n'
        f'  <script src="static/js/app.js?v={app_hash}" defer></script>',
    )
    # Make it explicit that this public build stores data in each visitor's browser.
    html = html.replace(
        "<span>Python + SQLite, zero dependencies</span>",
        "<span>Live demo · data stays in your browser</span>",
    )
    return html


def write_site(html: str) -> None:
    if SITE_DIR.exists():
        shutil.rmtree(SITE_DIR)
    SITE_DIR.mkdir(parents=True, exist_ok=True)
    for folder in ("css", "js", "fonts"):
        shutil.copytree(STATIC_DIR / folder, SITE_DIR / folder)
    shutil.copy2(STATIC_DIR / "favicon.svg", SITE_DIR / "favicon.svg")
    (DOCS_DIR / "index.html").write_text(html, encoding="utf-8")
    (DOCS_DIR / ".nojekyll").write_text("", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the GitHub Pages live demo into docs/")
    parser.add_argument("--check", action="store_true", help="Verify docs/ is up to date without writing")
    args = parser.parse_args(argv)

    html = build_index()
    expected_assets = {}
    for folder in ("css", "js", "fonts"):
        for source in sorted((STATIC_DIR / folder).rglob("*")):
            if source.is_file():
                expected_assets[source.relative_to(STATIC_DIR)] = file_hash(source)
    expected_assets[Path("favicon.svg")] = file_hash(STATIC_DIR / "favicon.svg")

    if args.check:
        problems: list[str] = []
        index_path = DOCS_DIR / "index.html"
        if not index_path.exists() or index_path.read_text(encoding="utf-8") != html:
            problems.append("docs/index.html is out of date")
        actual_files = {}
        if SITE_DIR.exists():
            for path in sorted(SITE_DIR.rglob("*")):
                if path.is_file():
                    actual_files[path.relative_to(SITE_DIR)] = file_hash(path)
        if actual_files != expected_assets:
            problems.append("docs/static/ is out of date")
        if problems:
            for problem in problems:
                print(f"pages check: {problem}", file=sys.stderr)
            print("Run: python3 scripts/build_pages.py", file=sys.stderr)
            return 1
        print(f"pages check: OK ({len(expected_assets)} assets, {len(html)} bytes of HTML)")
        return 0

    write_site(html)
    print(f"Built GitHub Pages demo → {DOCS_DIR / 'index.html'}")
    print(f"  assets: {len(expected_assets)} files in {SITE_DIR.relative_to(ROOT)}")
    print("  mode  : browser-side backend (localStorage + BroadcastChannel)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
