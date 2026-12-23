"""Learning-guide examples, lesson index, and training corpus.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import json
import pathlib
import subprocess

from harness import (
    ROOT,
    assert_err_contains,
    assert_ok,
    build_and_run,
    run_krait,
)


def _index() -> dict:
    return json.loads((ROOT / "docs" / "learn" / "lessons.json").read_text(encoding="utf-8"))


def _examples() -> list[dict]:
    found: dict[str, dict] = {}
    for lesson in _index()["lessons"]:
        for example in lesson["examples"]:
            found[example["file"]] = example
    return [found[name] for name in sorted(found)]


def test_learn_docs_and_index(tmp: pathlib.Path) -> None:
    _ = tmp
    index = _index()
    if index.get("format") != "krait-learn-v1":
        raise AssertionError(index.get("format"))
    for doc in index["docs"]:
        path = ROOT / doc
        if not path.is_file():
            raise AssertionError(f"missing lesson doc {doc}")
        text = path.read_text(encoding="utf-8")
        if "krait check" not in text and doc.endswith("10-for-models.md"):
            raise AssertionError(f"{doc} should name krait check")
    readme = (ROOT / "docs" / "learn" / "README.md").read_text(encoding="utf-8")
    for phrase in ["train.jsonl", "lessons.json", "examples/learn/", "krait prove"]:
        if phrase not in readme:
            raise AssertionError(f"learn README missing {phrase}")
    for lesson in index["lessons"]:
        doc = (ROOT / lesson["doc"]).read_text(encoding="utf-8")
        for example in lesson["examples"]:
            name = pathlib.Path(example["file"]).name
            if name not in doc and lesson["id"] != "10-for-models":
                raise AssertionError(f"{lesson['doc']} does not name {name}")
            if not (ROOT / example["file"]).is_file():
                raise AssertionError(f"missing {example['file']}")


def _check_example(example: dict) -> None:
    path = example["file"]
    checked = run_krait("check", path)
    expect = example["check"]
    if expect == "ok":
        assert_ok(checked, f"check {path}")
        if f"ok: {path}" not in checked.stdout:
            raise AssertionError(checked.stdout)
    else:
        assert_err_contains(checked, expect, label=path)
    if example.get("prove"):
        proved = run_krait("prove", path)
        assert_ok(proved, f"prove {path}")
        if f"proved: {path}" not in proved.stdout:
            raise AssertionError(proved.stdout)


def _assert_stdout(bin_path: pathlib.Path, path: str, want: str) -> None:
    ran = subprocess.run([str(bin_path)], capture_output=True, text=True, check=False)
    if ran.returncode != 0:
        raise AssertionError(f"{path} exited {ran.returncode}\n{ran.stderr}")
    if ran.stdout != want:
        raise AssertionError(f"{path} stdout {ran.stdout!r} != {want!r}")


def _learn_test(example: dict):
    def test(tmp: pathlib.Path) -> None:
        _check_example(example)
        if not example.get("run"):
            return
        path = example["file"]
        name = pathlib.Path(path).stem
        build_and_run(tmp, f"learn_{name}", path)
        if "stdout" in example:
            _assert_stdout(tmp / f"learn_{name}-bin", path, example["stdout"])

    stem = pathlib.Path(example["file"]).stem
    test.__name__ = f"test_learn_example_{stem}"
    return test


for _example in _examples():
    _fn = _learn_test(_example)
    globals()[_fn.__name__] = _fn


def test_learn_json_diagnostics(tmp: pathlib.Path) -> None:
    _ = tmp
    missing = run_krait("check", "examples/learn/missing_bounds.kr", "--json")
    if missing.returncode != 1:
        raise AssertionError(missing.stderr)
    goal = next(d for d in json.loads(missing.stdout) if d.get("code") == "K0301")
    if goal.get("status") != "unknown" or not goal.get("suggested_fixes"):
        raise AssertionError(goal)

    oob = run_krait("check", "examples/learn/oob.kr", "--json")
    if oob.returncode != 1:
        raise AssertionError(oob.stderr)
    diag = next(d for d in json.loads(oob.stdout) if d.get("code") == "K0301")
    counter = diag.get("counterexample") or {}
    if diag.get("status") != "false" or counter.get("index") != 4 or counter.get("len") != 4:
        raise AssertionError(diag)


def test_learn_train_corpus(tmp: pathlib.Path) -> None:
    _ = tmp
    rows = [
        json.loads(line)
        for line in (ROOT / "docs" / "learn" / "train.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if len(rows) < 20:
        raise AssertionError(f"train.jsonl should keep a lesson-sized corpus, got {len(rows)}")
    ids = [row["id"] for row in rows]
    if len(ids) != len(set(ids)):
        raise AssertionError("train.jsonl ids must be unique")
    lesson_ids = {lesson["id"] for lesson in _index()["lessons"]}
    for row in rows:
        if row["lesson"] not in lesson_ids:
            raise AssertionError(f"unknown lesson {row['lesson']}")
        if not row.get("prompt"):
            raise AssertionError(f"{row['id']} missing prompt")
        _assert_train_row(row)


def _assert_train_row(row: dict) -> None:
    expect = row.get("expect", {}).get("check")
    if row.get("completion_kind") == "diagnostic":
        if row.get("completion") != expect:
            raise AssertionError(f"{row['id']} diagnostic completion mismatch")
        path = row["file"]
        assert_err_contains(run_krait("check", path), expect, label=row["id"])
        return
    if row.get("completion_kind") == "manifest":
        path = row["file"]
        got = (ROOT / path).read_text(encoding="utf-8")
        if row.get("completion") != got:
            raise AssertionError(f"{row['id']} completion drifted from {path}")
        return
    if "files" in row:
        for path, text in row["completion"].items():
            got = (ROOT / path).read_text(encoding="utf-8")
            if got != text:
                raise AssertionError(f"{row['id']} completion drifted from {path}")
        entry = row["expect"]["entry"]
        assert_ok(run_krait("check", entry), row["id"])
        return
    path = row["file"]
    got = (ROOT / path).read_text(encoding="utf-8")
    if row.get("completion") != got:
        raise AssertionError(f"{row['id']} completion drifted from {path}")
    checked = run_krait("check", path)
    if expect == "ok":
        assert_ok(checked, row["id"])
    else:
        assert_err_contains(checked, expect, label=row["id"])
    if "source" in row:
        source = (ROOT / row["source"]).read_text(encoding="utf-8")
        if row.get("source_text") != source:
            raise AssertionError(f"{row['id']} source drifted from {row['source']}")
