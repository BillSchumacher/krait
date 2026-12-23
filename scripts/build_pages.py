#!/usr/bin/env python3
"""Build the GitHub Pages site for the Krait learning guide.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import argparse
import html
import pathlib
import re
import shutil

ROOT = pathlib.Path(__file__).resolve().parents[1]
LEARN = ROOT / "docs" / "learn"
EXAMPLES = ROOT / "examples" / "learn"
STYLE = ROOT / "pages" / "style.css"
REPO = "https://github.com/BillSchumacher/krait/blob/main"

LESSONS = [
    ("index.html", "Learn Krait", LEARN / "README.md"),
    ("01-first-program.html", "Your first program", LEARN / "01-first-program.md"),
    ("02-values-and-functions.html", "Values, functions, and branches", LEARN / "02-values-and-functions.md"),
    ("03-contracts.html", "Contracts and proofs", LEARN / "03-contracts.md"),
    ("04-arrays.html", "Arrays and bounds", LEARN / "04-arrays.md"),
    ("05-structs-enums-loops.html", "Structs, enums, and loops", LEARN / "05-structs-enums-loops.md"),
    ("06-ownership.html", "Ownership and buffers", LEARN / "06-ownership.md"),
    ("07-numbers.html", "Numbers", LEARN / "07-numbers.md"),
    ("08-diagnostics.html", "Diagnostics", LEARN / "08-diagnostics.md"),
    ("09-modules-generics-async.html", "Modules, generics, and async", LEARN / "09-modules-generics-async.md"),
    ("10-for-models.html", "Writing Krait with a model", LEARN / "10-for-models.md"),
    ("11-packages.html", "Packages and version ranges", LEARN / "11-packages.md"),
]


def rewrite_href(href: str) -> str:
    if href.startswith(("http://", "https://", "#")):
        return href
    path, frag = href, ""
    if "#" in href:
        path, frag = href.split("#", 1)
        frag = "#" + frag
    name = pathlib.PurePosixPath(path).name
    if path.endswith("docs/learn/README.md") or name == "README.md":
        return "index.html" + frag
    if name.endswith(".md") and (LEARN / name).is_file():
        return name[:-3] + ".html" + frag
    if path.rstrip("/").endswith("examples/learn") or path.rstrip("/").endswith("examples"):
        return "examples.html" + frag
    norm = path.replace("\\", "/")
    if "examples/learn/" in norm and name.endswith(".kr"):
        rel = norm.split("examples/learn/", 1)[1]
        return "examples/" + rel + ".html" + frag
    if "examples/" in norm and name.endswith(".kr"):
        return "examples/" + name + ".html" + frag
    if name in {"lessons.json", "train.jsonl"}:
        return name + frag
    if path.endswith("LICENSE") or name == "LICENSE":
        return REPO + "/LICENSE" + frag
    if name in {"SPEC.md", "REMAINING.md", "RETIRING_RUST.md", "RELATED_WORK.md"}:
        return REPO + "/docs/" + name + frag
    # Only rewrite hrefs that clearly target docs/specs/, and only when the file exists.
    specs_rel: str | None = None
    if "docs/specs/" in norm:
        specs_rel = norm.split("docs/specs/", 1)[1]
    elif "/specs/" in f"/{norm}" or norm.startswith("specs/"):
        specs_rel = norm.rsplit("specs/", 1)[1]
    if specs_rel is not None and specs_rel.endswith(".md"):
        specs_path = pathlib.PurePosixPath(specs_rel)
        if ".." not in specs_path.parts and (ROOT / "docs" / "specs" / specs_path).is_file():
            return REPO + "/docs/specs/" + specs_rel + frag
    return href


def inline(text: str) -> str:
    parts: list[str] = []
    pattern = re.compile(r"`([^`]+)`|\[([^\]]+)\]\(([^)]+)\)|\*\*([^*]+)\*\*")
    pos = 0
    for match in pattern.finditer(text):
        parts.append(html.escape(text[pos : match.start()]))
        if match.group(1) is not None:
            parts.append("<code>" + html.escape(match.group(1)) + "</code>")
        elif match.group(2) is not None:
            href = html.escape(rewrite_href(match.group(3)), quote=True)
            parts.append(f'<a href="{href}">{inline(match.group(2))}</a>')
        else:
            parts.append("<strong>" + html.escape(match.group(4)) + "</strong>")
        pos = match.end()
    parts.append(html.escape(text[pos:]))
    return "".join(parts)


def render_table(rows: list[str]) -> str:
    body = ["<table>"]
    for index, row in enumerate(rows):
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        if cells and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
            continue
        tag = "th" if index == 0 else "td"
        body.append("<tr>" + "".join(f"<{tag}>{inline(cell)}</{tag}>" for cell in cells) + "</tr>")
    body.append("</table>")
    return '<div class="table-wrap">' + "\n".join(body) + "</div>"


def render_list(lines: list[str], ordered: bool) -> str:
    tag = "ol" if ordered else "ul"
    items = []
    for line in lines:
        text = re.sub(r"^\s*(?:\d+\.|[-*])\s+", "", line)
        items.append("<li>" + inline(text) + "</li>")
    return f"<{tag}>" + "".join(items) + f"</{tag}>"


def render_markdown(source: str) -> str:
    lines = source.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            fence = [line]
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                fence.append(lines[i])
                i += 1
            code = html.escape("\n".join(fence[1:]))
            out.append(f"<pre><code>{code}</code></pre>")
            i += 1
            continue
        if line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(lines[i])
                i += 1
            out.append(render_table(rows))
            continue
        if re.match(r"^\d+\.\s+", line):
            block = []
            while i < len(lines) and re.match(r"^\d+\.\s+", lines[i]):
                block.append(lines[i])
                i += 1
            out.append(render_list(block, True))
            continue
        if re.match(r"^[-*]\s+", line):
            block = []
            while i < len(lines) and re.match(r"^[-*]\s+", lines[i]):
                block.append(lines[i])
                i += 1
            out.append(render_list(block, False))
            continue
        heading = re.match(r"^(#{1,3})\s+(.*)$", line)
        if heading:
            level = len(heading.group(1))
            out.append(f"<h{level}>{inline(heading.group(2))}</h{level}>")
            i += 1
            continue
        if not line.strip():
            i += 1
            continue
        para = [line]
        i += 1
        while i < len(lines) and lines[i].strip() and not lines[i].startswith(("#", "```", "|", "-", "*")) and not re.match(r"^\d+\.\s+", lines[i]):
            para.append(lines[i])
            i += 1
        out.append("<p>" + inline(" ".join(para)) + "</p>")
    return "\n".join(out)


def nav_html(current: str, prefix: str = "") -> str:
    items = []
    for href, title, _src in LESSONS:
        label = html.escape(title)
        target = prefix + href
        if href == current:
            items.append(f"<li><strong>{label}</strong></li>")
        else:
            items.append(f'<li><a href="{target}">{label}</a></li>')
    return (
        f"<nav><h1><a href=\"{prefix}index.html\">Krait</a></h1>"
        "<p>How-to guide</p><ol>"
        + "".join(items)
        + "</ol></nav>"
    )


def page_html(href: str, title: str, body: str, prefix: str = "") -> str:
    return (
        "<!DOCTYPE html>\n<html lang=\"en\"><head>"
        "<meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{html.escape(title)} · Krait</title>"
        f"<link rel=\"stylesheet\" href=\"{prefix}style.css\">"
        "</head><body><div class=\"wrap\">"
        + nav_html(href, prefix)
        + "<main>"
        + body
        + "</main></div></body></html>\n"
    )


def example_page_html(name: str, body: str, prefix: str = "../") -> str:
    return page_html("examples.html", name, body, prefix=prefix)


def copy_examples(out: pathlib.Path) -> None:
    dest = out / "examples"
    dest.mkdir(parents=True, exist_ok=True)
    links = []
    # Tree examples first; learn examples (including nested directory modules)
    # overwrite same basename so Pages stay aligned with prior flat publishing.
    published: list[tuple[pathlib.Path, str]] = []
    for src in sorted((ROOT / "examples").glob("*.kr")):
        published.append((src, src.name))
    for src in sorted(EXAMPLES.rglob("*.kr")):
        published.append((src, src.relative_to(EXAMPLES).as_posix()))
    links_by_rel: dict[str, str] = {}
    for src, rel in published:
        out_file = dest / rel
        out_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, out_file)
        code = html.escape(src.read_text(encoding="utf-8"))
        download = pathlib.PurePosixPath(rel).name
        body = (
            f"<h1>{html.escape(rel)}</h1>"
            f'<p><a href="{html.escape(download)}">Download {html.escape(download)}</a></p>'
            f"<pre><code>{code}</code></pre>"
        )
        prefix = "../" * len(pathlib.PurePosixPath(rel).parts)
        (dest / f"{rel}.html").write_text(
            example_page_html(rel, body, prefix=prefix),
            encoding="utf-8",
        )
        links_by_rel[rel] = (
            f'<a href="examples/{html.escape(rel)}.html">{html.escape(rel)}</a>'
        )
    links.extend(links_by_rel[rel] for rel in sorted(links_by_rel))
    body = "<h1>Learning examples</h1><p class=\"examples\">" + "".join(links) + "</p>"
    (out / "examples.html").write_text(page_html("examples.html", "Learning examples", body), encoding="utf-8")


def build(out: pathlib.Path) -> None:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    shutil.copy2(STYLE, out / "style.css")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    shutil.copy2(LEARN / "lessons.json", out / "lessons.json")
    shutil.copy2(LEARN / "train.jsonl", out / "train.jsonl")
    copy_examples(out)
    for href, title, src in LESSONS:
        body = render_markdown(src.read_text(encoding="utf-8"))
        (out / href).write_text(page_html(href, title, body), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the Krait learning guide for GitHub Pages")
    parser.add_argument("--out", default=str(ROOT / "site"), help="output directory")
    args = parser.parse_args()
    build(pathlib.Path(args.out))
    print(f"built {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
