# Packages and version ranges

**Goal.** Lock a package with `krait pkg`, pin dependencies by git tag, and use SemVer or CalVer version ranges.

## Manifest and lock

**File.** `examples/learn/pkg_app.toml`

`krait.toml` stores the package name. It does not store a version. The version is the git tag on that checkout when one is present.

```toml
name = "app"

[dependencies]
util = "deps/util"
"github.com/example/core" = "^26.12.0"
```

- A path dependency contains `/` or starts with `.`.
- A git module uses the module path as the key and a version constraint as the value.
- `krait pkg` writes `krait.lock` with the package name, compiler, and each resolved dependency tag, commit, and SHA-256.

```bash
krait pkg
```

## Exact pins and ranges

Constraints accept SemVer (`0.1.11`, `1.2.3`) and CalVer (`26.12.0`, `27.1.0`, `26.12.1rc1`). Tags keep a leading `v`.

| Constraint | Meaning |
|---|---|
| `v0.1.11` or `=0.1.11` | Exact pin |
| `>=0.1.11, <0.2.0` | Inclusive lower and exclusive upper bound |
| `^0.1.10` | Compatible range (`>=0.1.10, <0.2.0` on `0.x`) |
| `~26.12.0` | Patch/release window (`>=26.12.0, <26.13.0`) |
| `>=26.12.1rc1` | Includes prereleases for that bound |

Prereleases order as `26.12.1rc1 < 26.12.1rc2 < 26.12.1`. A requirement without an `rc` does not select prereleases. Malformed versions, malformed ranges, and unsatisfiable constraints fail with a non-zero exit.

## Release tags

Krait releases accept legacy `v0.x.y` and CalVer `vYY.M.N` or `vYY.M.NrcX`:

- `YY` is a two-digit year
- `M` is month `1`–`12` with no leading zero
- `N` is the 0-based release counter
- `rcX` is an optional release candidate with `X >= 1`

Examples: `v0.1.11`, `v26.12.0`, `v27.1.0`, `v26.12.1rc1`. Tags such as `v27.01.0`, `v26.13.0`, `v26.0.0`, and `v26.12.0rc0` are rejected.
