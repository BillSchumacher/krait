# Packages and version ranges

**Goal.** Lock a package with `krait pkg`, pin dependencies by git tag, and use SemVer version ranges.

## Manifest and lock

**File.** `examples/learn/pkg_app.toml`

`krait.toml` stores the package name. It does not store a version. The version is the git tag on that checkout when one is present.

```toml
name = "app"

[dependencies]
util = "deps/util"
"github.com/example/core" = "^1.2.0"
```

- A path dependency contains `/` or starts with `.`.
- A git module uses the module path as the key and a version constraint as the value.
- `krait pkg` writes `krait.lock` with the package name, compiler, and each resolved dependency tag, commit, and SHA-256.

```bash
krait pkg
```

## Exact pins and ranges

Constraints accept SemVer (`0.1.11`, `1.2.3`, `1.0.0-rc.1`). Tags keep a leading `v`.

| Constraint | Meaning |
|---|---|
| `v0.1.11` or `=0.1.11` | Exact pin |
| `>=0.1.11, <0.2.0` | Inclusive lower and exclusive upper bound |
| `^0.1.10` | Compatible range (`>=0.1.10, <0.2.0` on `0.x`) |
| `~1.2.0` | Patch window (`>=1.2.0, <1.3.0`) |
| `>=1.0.0-rc.1, <1.0.0` | Includes prereleases for that bound |

Prereleases order as `1.0.0-rc.1 < 1.0.0-rc.2 < 1.0.0-rc.10 < 1.0.0`. A stable constraint (`^`, `~`, `>=`, `<=`, `<`, `>`, or an exact pin without `-rc.N`) never selects a `-rc.N` tag. Opt into a prerelease with an exact pin (`=1.0.0-rc.1` or `1.0.0-rc.1`) or a bound that names a `-rc.N` on the same major.minor.patch. Malformed versions, malformed ranges, and unsatisfiable constraints fail with a non-zero exit. A cyclic back-reference (for example `core` `2.0.0` depending on `bad`, which depends on `core <1.2.0`) fails with `dependency cycle` rather than backtracking to another tag.

## Release tags

Krait releases use SemVer `vMAJOR.MINOR.PATCH` with optional `-rc.N`:

- `MAJOR`, `MINOR`, and `PATCH` are non-negative integers
- `-rc.N` is an optional release candidate with `N >= 1` and no leading zero
- `-rc.N` tags are marked prerelease on GitHub Releases

Examples: `v0.1.11`, `v1.0.0`, `v1.0.0-rc.1`, `v1.0.0-rc.10`. Tags such as `v26.12.1rc1`, `v1.0.0-rc.0`, `v1.0.0-rc.01`, and shell-unsafe strings are rejected.
