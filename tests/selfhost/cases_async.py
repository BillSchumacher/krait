"""Async parameter and result tests that no longer fit in cases_deferred.py.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import pathlib

from harness import build_and_run, write_file


def test_async_mapped_slice_params_and_results(tmp: pathlib.Path) -> None:
    mapped = tmp / "async_slice.bin"
    mapped.write_bytes(b"hello-map")
    src = write_file(
        tmp / "async_mapped.kr",
        "async fn echo(s: MappedSlice) -> MappedSlice { s }\n"
        "async fn seal(s: MappedSlice) -> SealedSlice { slice_seal(s) }\n"
        "async fn first(s: SealedSlice) -> i32 { s[0] }\n"
        "fn main() -> i32 {\n"
        f"    let path: str = \"{mapped}\";\n"
        "    if map_open(path) == 0 { return 1; }\n"
        "    let slice: MappedSlice = map_slice();\n"
        "    let echoed: Future = echo(slice);\n"
        "    let got: MappedSlice = block_on(pin(echoed));\n"
        "    if slice_try_u8(got, 0) != 104 { return 2; }\n"
        "    let sealed_fut: Future = seal(got);\n"
        "    let sealed: SealedSlice = block_on(pin(sealed_fut));\n"
        "    if sealed[0] != 104 { return 3; }\n"
        "    let first_fut: Future = first(sealed);\n"
        "    if block_on(pin(first_fut)) != 104 { return 4; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "async_mapped", src, extra=["--unproved"])
