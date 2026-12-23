"""Package lock, path dependencies, and git-tag module checks.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import os
import pathlib
import subprocess

from harness import KRAIT, ROOT, assert_ok


def _pkg(
    tmp: pathlib.Path,
    env: dict[str, str] | None = None,
    *args: str,
) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    if env:
        merged.update(env)
    return subprocess.run(
        [KRAIT, "pkg", *args],
        cwd=tmp,
        env=merged,
        text=True,
        capture_output=True,
        check=False,
    )


def _git(repo: pathlib.Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(proc.stderr)
    return proc.stdout.strip()


def _tree_sha256(path: pathlib.Path) -> str:
    archive = subprocess.run(
        ["git", "-C", str(path), "archive", "--format=tar", "HEAD"],
        capture_output=True,
        check=True,
    )
    digest = subprocess.run(
        ["sha256sum"],
        input=archive.stdout,
        capture_output=True,
        check=True,
    )
    return digest.stdout.decode("ascii").split()[0]


def _tagged_repo(path: pathlib.Path, manifest: str, tag: str) -> str:
    path.mkdir(parents=True, exist_ok=True)
    (path / "krait.toml").write_text(manifest, encoding="utf-8")
    _git(path, "init")
    _git(path, "config", "user.email", "krait@example.com")
    _git(path, "config", "user.name", "Krait")
    _git(path, "add", "krait.toml")
    _git(path, "commit", "-m", "package")
    _git(path, "tag", tag)
    return _git(path, "rev-parse", "HEAD")


def test_pkg_writes_name_without_source_version(tmp: pathlib.Path) -> None:
    missing = _pkg(tmp)
    if missing.returncode == 0 or "missing krait.toml" not in missing.stderr:
        raise AssertionError(missing.stderr)
    (tmp / "krait.toml").write_text('name = "demo"\n', encoding="utf-8")
    proc = _pkg(tmp)
    assert_ok(proc, "pkg")
    lock = (tmp / "krait.lock").read_text(encoding="utf-8")
    if 'name = "demo"' not in lock:
        raise AssertionError(lock)
    if 'version = "' in lock:
        raise AssertionError(lock)
    if 'compiler = "' not in lock:
        raise AssertionError(lock)
    if (ROOT / "VERSION").exists():
        raise AssertionError("VERSION should not be committed")


def test_pkg_uses_git_tag_as_package_version(tmp: pathlib.Path) -> None:
    _tagged_repo(tmp, 'name = "demo"\n', "v1.2.3")
    proc = _pkg(tmp)
    assert_ok(proc, "pkg tag")
    lock = (tmp / "krait.lock").read_text(encoding="utf-8")
    if 'version = "v1.2.3"' not in lock:
        raise AssertionError(lock)


def test_pkg_resolves_path_dependencies(tmp: pathlib.Path) -> None:
    core = tmp / "deps" / "core"
    util = tmp / "deps" / "util"
    core.mkdir(parents=True)
    util.mkdir(parents=True)
    (core / "krait.toml").write_text('name = "core"\n', encoding="utf-8")
    (util / "krait.toml").write_text(
        'name = "util"\n\n[dependencies]\ncore = "../core"\n',
        encoding="utf-8",
    )
    (tmp / "krait.toml").write_text(
        'name = "app"\n\n[dependencies]\nutil = "deps/util"\ncore = "deps/core"\n',
        encoding="utf-8",
    )
    proc = _pkg(tmp)
    assert_ok(proc, "pkg deps")
    lock = (tmp / "krait.lock").read_text(encoding="utf-8")
    for needle in (
        'name = "app"',
        'package = "util"',
        'package_path = "deps/util"',
        'package = "core"',
        'package_path = "deps/util/../core"',
    ):
        if needle not in lock:
            raise AssertionError(lock)
    if lock.count('package = "core"') != 1:
        raise AssertionError(lock)

    (util / "krait.toml").write_text(
        'name = "util"\n\n[dependencies]\napp = "../.."\n',
        encoding="utf-8",
    )
    cycle = _pkg(tmp)
    if cycle.returncode == 0 or "dependency cycle" not in cycle.stderr:
        raise AssertionError(cycle.stderr)

    other = tmp / "deps" / "other"
    core2 = tmp / "deps" / "core2"
    _tagged_repo(core, 'name = "core"\n', "v0.3.0")
    _tagged_repo(core2, 'name = "core"\n', "v0.4.0")
    other.mkdir(parents=True)
    (util / "krait.toml").write_text(
        'name = "util"\n\n[dependencies]\ncore = "../core"\n',
        encoding="utf-8",
    )
    (other / "krait.toml").write_text(
        'name = "other"\n\n[dependencies]\ncore = "../core2"\n',
        encoding="utf-8",
    )
    (tmp / "krait.toml").write_text(
        'name = "app"\n\n[dependencies]\nutil = "deps/util"\nother = "deps/other"\n',
        encoding="utf-8",
    )
    conflict = _pkg(tmp)
    if conflict.returncode == 0 or "dependency version conflict" not in conflict.stderr:
        raise AssertionError(conflict.stderr)

    (tmp / "krait.toml").write_text(
        'name = "app"\n\n[dependencies]\nmissing = "deps/missing"\n',
        encoding="utf-8",
    )
    missing = _pkg(tmp)
    if missing.returncode == 0 or "cannot resolve dependencies" not in missing.stderr:
        raise AssertionError(missing.stderr)

    (tmp / "krait.toml").write_text(
        'name = "app"\n\n[dependencies]\ncore = "deps/core"\n',
        encoding="utf-8",
    )
    (core / "README.md").write_text("local edit\n", encoding="utf-8")
    edited = _pkg(tmp)
    assert_ok(edited, "pkg local edit")


def test_pkg_resolves_git_tag_dependencies(tmp: pathlib.Path) -> None:
    repos = tmp / "repos"
    leaf = repos / "github.com" / "example" / "leaf"
    core = repos / "github.com" / "example" / "core"
    util = tmp / "deps" / "util"
    leaf_commit = _tagged_repo(leaf, 'name = "github.com/example/leaf"\n', "v0.1.0")
    core_commit = _tagged_repo(
        core,
        'name = "github.com/example/core"\n\n[dependencies]\n"github.com/example/leaf" = "v0.1.0"\n',
        "v0.3.0",
    )
    util.mkdir(parents=True)
    (util / "krait.toml").write_text(
        'name = "util"\n\n[dependencies]\n"github.com/example/core" = "v0.3.0"\n',
        encoding="utf-8",
    )
    (tmp / "krait.toml").write_text(
        'name = "app"\n\n[dependencies]\nutil = "deps/util"\n'
        '"github.com/example/core" = "v0.3.0"\n',
        encoding="utf-8",
    )
    env = {"KRAIT_PKG_ROOT": str(repos)}
    proc = _pkg(tmp, env)
    assert_ok(proc, "pkg git")
    lock = (tmp / "krait.lock").read_text(encoding="utf-8")
    core_cache = tmp / ".krait-cache" / "pkg" / "github.com" / "example" / "core" / "v0.3.0"
    leaf_cache = tmp / ".krait-cache" / "pkg" / "github.com" / "example" / "leaf" / "v0.1.0"
    for needle in (
        'package = "util"',
        'package = "github.com/example/core"',
        'package_version = "v0.3.0"',
        f'package_commit = "{core_commit}"',
        f'package_sha256 = "{_tree_sha256(core_cache)}"',
        'package = "github.com/example/leaf"',
        'package_version = "v0.1.0"',
        f'package_commit = "{leaf_commit}"',
        f'package_sha256 = "{_tree_sha256(leaf_cache)}"',
    ):
        if needle not in lock:
            raise AssertionError(lock)
    (core_cache / "krait.toml").write_text('name = "github.com/example/core"\n# tampered\n', encoding="utf-8")
    tampered = _pkg(tmp, env)
    if tampered.returncode == 0 or "package checksum mismatch" not in tampered.stderr:
        raise AssertionError(tampered.stderr)
    warned = _pkg(tmp, env, "--warn")
    assert_ok(warned, "pkg warn")
    if "warning: package checksum mismatch" not in warned.stderr:
        raise AssertionError(warned.stderr)
    (core_cache / "krait.toml").write_text(
        'name = "github.com/example/core"\n\n[dependencies]\n"github.com/example/leaf" = "v0.1.0"\n',
        encoding="utf-8",
    )
    if lock.count('package = "github.com/example/core"') != 1:
        raise AssertionError(lock)

    (tmp / "krait.toml").write_text(
        'name = "app"\n\n[dependencies]\n"github.com/example/core" = "v9.9.9"\n',
        encoding="utf-8",
    )
    missing_tag = _pkg(tmp, env)
    if missing_tag.returncode == 0 or "cannot resolve dependencies" not in missing_tag.stderr:
        raise AssertionError(missing_tag.stderr)

    (core / "README.md").write_text("core v0.4.0\n", encoding="utf-8")
    _git(core, "add", "README.md")
    _git(core, "commit", "-m", "next")
    _git(core, "tag", "v0.4.0")
    (util / "krait.toml").write_text(
        'name = "util"\n\n[dependencies]\n"github.com/example/core" = "v0.4.0"\n',
        encoding="utf-8",
    )
    (tmp / "krait.toml").write_text(
        'name = "app"\n\n[dependencies]\nutil = "deps/util"\n'
        '"github.com/example/core" = "v0.3.0"\n',
        encoding="utf-8",
    )
    conflict = _pkg(tmp, env)
    if conflict.returncode == 0 or "dependency version conflict" not in conflict.stderr:
        raise AssertionError(conflict.stderr)


def _check_release_tag(tag: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(ROOT / "scripts" / "check-release-tag.sh")],
        cwd=ROOT,
        env={**os.environ, "KRAIT_RELEASE_TAG": tag},
        text=True,
        capture_output=True,
        check=False,
    )


def test_release_tag_check_does_not_need_version_file(tmp: pathlib.Path) -> None:
    _ = tmp
    if (ROOT / "VERSION").exists():
        raise AssertionError("VERSION should not be committed")
    proc = _check_release_tag("v0.1.11")
    if proc.returncode != 0 or "release tag v0.1.11" not in proc.stdout:
        raise AssertionError(proc.stdout + proc.stderr)


def test_release_tag_accepts_legacy_and_calver(tmp: pathlib.Path) -> None:
    _ = tmp
    for tag in ("v0.1.11", "v26.12.0", "v27.1.0", "v26.12.1rc1", "v26.12.1rc12"):
        proc = _check_release_tag(tag)
        if proc.returncode != 0 or f"release tag {tag}" not in proc.stdout:
            raise AssertionError(f"{tag}: {proc.stdout}{proc.stderr}")


def test_release_tag_rejects_malformed_calver_and_unsafe(tmp: pathlib.Path) -> None:
    _ = tmp
    for tag in (
        "v27.01.0",
        "v26.13.0",
        "v26.0.0",
        "v26.12.0rc0",
        "v1.2.3",
        "v26.12.1rc01",
        "v26.12",
        "v26.12.1-rc1",
        "v26.12.1 rc1",
        "v26.12.1;rm",
        "v26.12.1$(x)",
        "",
    ):
        proc = _check_release_tag(tag)
        if tag == "":
            if proc.returncode != 0:
                raise AssertionError("empty tag should skip with exit 0")
            continue
        if proc.returncode == 0:
            raise AssertionError(f"expected reject for {tag!r}: {proc.stdout}")
        if "release tag must look like" not in proc.stderr:
            raise AssertionError(proc.stderr)


def _multi_tagged_repo(path: pathlib.Path, name: str, tags: list[str]) -> None:
    path.mkdir(parents=True, exist_ok=True)
    (path / "krait.toml").write_text(f'name = "{name}"\n', encoding="utf-8")
    _git(path, "init")
    _git(path, "config", "user.email", "krait@example.com")
    _git(path, "config", "user.name", "Krait")
    _git(path, "add", "krait.toml")
    _git(path, "commit", "-m", "package")
    for tag in tags:
        _git(path, "tag", tag)


def test_pkg_resolves_semver_and_calver_ranges(tmp: pathlib.Path) -> None:
    repos = tmp / "repos"
    core = repos / "github.com" / "example" / "core"
    _multi_tagged_repo(
        core,
        "github.com/example/core",
        ["v0.1.10", "v0.1.11", "v0.2.0", "v1.2.3", "v26.12.0", "v26.12.1rc1", "v26.12.1rc2", "v26.12.1", "v27.1.0"],
    )
    env = {"KRAIT_PKG_ROOT": str(repos)}

    cases = [
        ("=0.1.11", "v0.1.11"),
        ("v0.1.11", "v0.1.11"),
        (">=0.1.11, <0.2.0", "v0.1.11"),
        ("^0.1.10", "v0.1.11"),
        ("~0.1.10", "v0.1.11"),
        (">0.1.11", "v27.1.0"),
        ("^1.2.3", "v1.2.3"),
        (">=26.12.0, <27.0.0", "v26.12.1"),
        ("^26.12.0", "v26.12.1"),
        ("~26.12.0", "v26.12.1"),
        (">=26.12.1rc1, <26.12.1", "v26.12.1rc2"),
        ("=26.12.1rc1", "v26.12.1rc1"),
        (">=26.12.1", "v27.1.0"),
    ]
    for constraint, want in cases:
        (tmp / "krait.toml").write_text(
            'name = "app"\n\n[dependencies]\n'
            f'"github.com/example/core" = "{constraint}"\n',
            encoding="utf-8",
        )
        proc = _pkg(tmp, env)
        assert_ok(proc, f"pkg range {constraint}")
        lock = (tmp / "krait.lock").read_text(encoding="utf-8")
        if f'package_version = "{want}"' not in lock:
            raise AssertionError(f"{constraint} wanted {want}:\n{lock}")
        # Lockfile stays deterministic across repeats.
        again = _pkg(tmp, env)
        assert_ok(again, f"pkg repeat {constraint}")
        if (tmp / "krait.lock").read_text(encoding="utf-8") != lock:
            raise AssertionError(f"lockfile changed for {constraint}")


def test_pkg_range_errors_and_prerelease_exclusion(tmp: pathlib.Path) -> None:
    repos = tmp / "repos"
    core = repos / "github.com" / "example" / "core"
    _multi_tagged_repo(
        core,
        "github.com/example/core",
        ["v26.12.0", "v26.12.1rc1", "v26.12.1"],
    )
    env = {"KRAIT_PKG_ROOT": str(repos)}

    (tmp / "krait.toml").write_text(
        'name = "app"\n\n[dependencies]\n"github.com/example/core" = ">=26.12.0, <26.12.1"\n',
        encoding="utf-8",
    )
    stable = _pkg(tmp, env)
    assert_ok(stable, "exclude prerelease")
    lock = (tmp / "krait.lock").read_text(encoding="utf-8")
    if 'package_version = "v26.12.0"' not in lock:
        raise AssertionError(lock)
    if "rc" in lock.split('package_version = "')[1].split('"', 1)[0]:
        raise AssertionError(lock)

    (tmp / "krait.toml").write_text(
        'name = "app"\n\n[dependencies]\n"github.com/example/core" = ">=99.0.0"\n',
        encoding="utf-8",
    )
    missing = _pkg(tmp, env)
    if missing.returncode == 0 or "unsatisfiable version constraint" not in missing.stderr:
        raise AssertionError(missing.stderr)

    (tmp / "krait.toml").write_text(
        'name = "app"\n\n[dependencies]\n"github.com/example/core" = ">=26.12"\n',
        encoding="utf-8",
    )
    bad_range = _pkg(tmp, env)
    if bad_range.returncode == 0 or "malformed version range" not in bad_range.stderr:
        raise AssertionError(bad_range.stderr)

    (tmp / "krait.toml").write_text(
        'name = "app"\n\n[dependencies]\n"github.com/example/core" = "=26.12.01"\n',
        encoding="utf-8",
    )
    bad_ver = _pkg(tmp, env)
    if bad_ver.returncode == 0 or "malformed version" not in bad_ver.stderr:
        raise AssertionError(bad_ver.stderr)

    (tmp / "krait.toml").write_text(
        'name = "app"\n\n[dependencies]\n"github.com/example/core" = "=99999999999.0.0"\n',
        encoding="utf-8",
    )
    overflow = _pkg(tmp, env)
    if overflow.returncode == 0 or "malformed version" not in overflow.stderr:
        raise AssertionError(overflow.stderr)
    if overflow.returncode == 134 or "overflow" in overflow.stderr.lower():
        raise AssertionError(f"version overflow should be a clean error:\n{overflow.stderr}")

    _git(core, "tag", "v99999999999.0.0")
    (tmp / "krait.toml").write_text(
        'name = "app"\n\n[dependencies]\n"github.com/example/core" = ">=26.12.0"\n',
        encoding="utf-8",
    )
    skip_huge = _pkg(tmp, env)
    assert_ok(skip_huge, "skip oversized tag")
    lock = (tmp / "krait.lock").read_text(encoding="utf-8")
    if 'package_version = "v26.12.1"' not in lock:
        raise AssertionError(lock)


def test_pkg_range_resolves_without_pkg_root(tmp: pathlib.Path) -> None:
    repos = tmp / "repos"
    core = repos / "github.com" / "example" / "core"
    _multi_tagged_repo(
        core,
        "github.com/example/core",
        ["v26.12.0", "v26.12.1", "v27.1.0"],
    )
    home = tmp / "home"
    home.mkdir()
    conf = home / ".gitconfig"
    conf.write_text(
        f'[url "{repos.as_posix()}/"]\n\tinsteadOf = https://\n',
        encoding="utf-8",
    )
    env = {
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": str(conf),
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    env.pop("KRAIT_PKG_ROOT", None)
    # Ensure the child process does not inherit a host KRAIT_PKG_ROOT.
    merged = os.environ.copy()
    merged.update(env)
    merged.pop("KRAIT_PKG_ROOT", None)

    (tmp / "krait.toml").write_text(
        'name = "app"\n\n[dependencies]\n"github.com/example/core" = "^26.12.0"\n',
        encoding="utf-8",
    )
    proc = subprocess.run(
        [KRAIT, "pkg"],
        cwd=tmp,
        env=merged,
        text=True,
        capture_output=True,
        check=False,
    )
    assert_ok(proc, "pkg range without KRAIT_PKG_ROOT")
    lock = (tmp / "krait.lock").read_text(encoding="utf-8")
    if 'package_version = "v26.12.1"' not in lock:
        raise AssertionError(lock)


def test_pkg_diamond_range_intersection_is_order_independent(tmp: pathlib.Path) -> None:
    repos = tmp / "repos"
    core = repos / "github.com" / "example" / "core"
    _multi_tagged_repo(
        core,
        "github.com/example/core",
        ["v26.12.0", "v26.12.1", "v26.13.0", "v27.1.0"],
    )
    env = {"KRAIT_PKG_ROOT": str(repos)}
    util = tmp / "deps" / "util"
    util.mkdir(parents=True)

    def run_diamond(app_toml: str, want: str, label: str) -> None:
        (tmp / "krait.toml").write_text(app_toml, encoding="utf-8")
        proc = _pkg(tmp, env)
        assert_ok(proc, label)
        lock = (tmp / "krait.lock").read_text(encoding="utf-8")
        if f'package_version = "{want}"' not in lock:
            raise AssertionError(f"{label} wanted {want}:\n{lock}")

    (util / "krait.toml").write_text(
        'name = "util"\n\n[dependencies]\n"github.com/example/core" = "^26.12.0"\n',
        encoding="utf-8",
    )
    run_diamond(
        'name = "app"\n\n[dependencies]\nutil = "deps/util"\n'
        '"github.com/example/core" = "=26.12.0"\n',
        "v26.12.0",
        "util-first pin intersection",
    )
    run_diamond(
        'name = "app"\n\n[dependencies]\n'
        '"github.com/example/core" = "=26.12.0"\n'
        "util = \"deps/util\"\n",
        "v26.12.0",
        "app-first pin intersection",
    )
    run_diamond(
        'name = "app"\n\n[dependencies]\nutil = "deps/util"\n'
        '"github.com/example/core" = ">=26.12.1"\n',
        "v26.13.0",
        "util-first lower-bound intersection",
    )
    run_diamond(
        'name = "app"\n\n[dependencies]\n'
        '"github.com/example/core" = ">=26.12.1"\n'
        "util = \"deps/util\"\n",
        "v26.13.0",
        "app-first lower-bound intersection",
    )

    (util / "krait.toml").write_text(
        'name = "util"\n\n[dependencies]\n"github.com/example/core" = "=26.12.0"\n',
        encoding="utf-8",
    )
    for app_toml, label in (
        (
            'name = "app"\n\n[dependencies]\nutil = "deps/util"\n'
            '"github.com/example/core" = "=26.12.1"\n',
            "util-first unsatisfiable",
        ),
        (
            'name = "app"\n\n[dependencies]\n'
            '"github.com/example/core" = "=26.12.1"\n'
            "util = \"deps/util\"\n",
            "app-first unsatisfiable",
        ),
    ):
        (tmp / "krait.toml").write_text(app_toml, encoding="utf-8")
        conflict = _pkg(tmp, env)
        if conflict.returncode == 0:
            raise AssertionError(f"{label} should fail")
        if (
            "dependency version conflict" not in conflict.stderr
            and "unsatisfiable version constraint" not in conflict.stderr
        ):
            raise AssertionError(f"{label}: {conflict.stderr}")
