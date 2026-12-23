"""GitHub Pages build for the learning guide.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys

from harness import ROOT

_ATTR_HREF_SRC = re.compile(r"""\b(?:href|src)=["']([^"']+)["']""", re.IGNORECASE)
_ABS_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)


def _audit_relative_links(out: pathlib.Path) -> tuple[int, list[str]]:
    """Return (checked_count, broken descriptions) for relative href/src targets."""
    root = out.resolve()
    broken: list[str] = []
    checked = 0
    for page in sorted(out.rglob("*.html")):
        text = page.read_text(encoding="utf-8")
        for match in _ATTR_HREF_SRC.finditer(text):
            href = match.group(1)
            if href.startswith("#") or _ABS_SCHEME.match(href):
                continue
            target = href.split("#", 1)[0].split("?", 1)[0]
            if not target:
                continue
            checked += 1
            resolved = (page.parent / target).resolve()
            try:
                resolved.relative_to(root)
            except ValueError:
                broken.append(f"{page.relative_to(out)} -> {href!r} escapes site root")
                continue
            if not resolved.is_file():
                broken.append(f"{page.relative_to(out)} -> {href!r} missing {resolved.relative_to(root)}")
    return checked, broken


def test_pages_site_builds_learning_guide(tmp: pathlib.Path) -> None:
    out = tmp / "site"
    built = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_pages.py"), "--out", str(out)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if built.returncode != 0:
        raise AssertionError(built.stderr or built.stdout)

    index = json.loads((ROOT / "docs" / "learn" / "lessons.json").read_text(encoding="utf-8"))
    home = (out / "index.html").read_text(encoding="utf-8")
    if "Learn Krait" not in home or "01-first-program.html" not in home:
        raise AssertionError("Pages index should link the first lesson")
    if (out / ".nojekyll").exists() is False or not (out / "style.css").is_file():
        raise AssertionError("Pages site should include .nojekyll and style.css")

    for doc in index["docs"]:
        name = pathlib.Path(doc).name
        href = "index.html" if name == "README.md" else name[:-3] + ".html"
        page = out / href
        if not page.is_file():
            raise AssertionError(f"missing Pages file {href}")
        text = page.read_text(encoding="utf-8")
        if "<main>" not in text or "style.css" not in text:
            raise AssertionError(f"{href} is missing the site chrome")
        if 'href="../' in text or 'href="../../' in text:
            raise AssertionError(f"{href} still has a repository-relative lesson link")

    first = (out / "01-first-program.html").read_text(encoding="utf-8")
    if 'href="examples/first.kr.html"' not in first:
        raise AssertionError("first lesson should link the published example page")
    if not (out / "examples" / "first.kr").is_file() or not (out / "examples" / "first.kr.html").is_file():
        raise AssertionError("Pages site should publish examples/learn/first.kr and its HTML view")
    if not (out / "examples.html").is_file() or not (out / "examples" / "add.kr").is_file():
        raise AssertionError("Pages site should publish the example index and tree examples")
    # Nested learn directory-module members keep their relative path under examples/.
    for nested in ("parity/even.kr", "parity/odd.kr"):
        if not (out / "examples" / nested).is_file() or not (out / "examples" / f"{nested}.html").is_file():
            raise AssertionError(f"Pages site should publish nested learn example {nested}")
    modules = (out / "09-modules-generics-async.html").read_text(encoding="utf-8")
    for href in (
        'href="examples/grouped_use.kr.html"',
        'href="examples/glob_use.kr.html"',
        'href="examples/parity_main.kr.html"',
        'href="examples/ambiguous_import.kr.html"',
        'href="examples/parity/even.kr.html"',
        'href="examples/parity/odd.kr.html"',
    ):
        if href not in modules:
            raise AssertionError(f"modules lesson should link published example {href}")
    specs_url = (
        "https://github.com/BillSchumacher/krait/blob/main/"
        "docs/specs/modules-and-imports.md"
    )
    if f'href="{specs_url}"' not in modules:
        raise AssertionError("modules lesson should rewrite docs/specs/ to the GitHub blob URL")
    if 'href="../specs/' in modules:
        raise AssertionError("modules lesson must not keep a broken relative docs/specs/ href")
    if not (out / "train.jsonl").is_file() or not (out / "lessons.json").is_file():
        raise AssertionError("Pages site should publish the training index")

    checked, broken = _audit_relative_links(out)
    if checked < 1:
        raise AssertionError("Pages site should expose relative href/src links to audit")
    if broken:
        sample = "\n".join(broken[:40])
        raise AssertionError(
            f"Pages site has {len(broken)} broken relative link(s) "
            f"(checked {checked}):\n{sample}"
        )

    workflow = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    for phrase in ["scripts/build_pages.py", "actions/deploy-pages@v4", "actions/upload-pages-artifact@v3"]:
        if phrase not in workflow:
            raise AssertionError(f"pages workflow missing {phrase}")
