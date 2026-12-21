use std::fs;
use std::path::PathBuf;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn read(rel: &str) -> String {
    fs::read_to_string(repo_root().join(rel)).unwrap_or_else(|err| panic!("read {rel}: {err}"))
}

#[test]
fn related_work_cites_rattle_and_the_research_rattle_published() {
    let related = read("docs/RELATED_WORK.md");
    for needle in [
        "https://github.com/anthropics/rattle",
        "3237c1496",
        "RELATED_WORK.md",
        "NOTICE",
        "Apache-2.0",
        "Polonius",
        "RFC 2094",
        "RustBelt",
        "Jung",
        "Iris",
        "CompCert",
        "Leroy",
        "Swift",
        "Pestov",
        "IEEE 754",
        "AnTT",
        "RFC 1211",
        "FIPS 180-4",
        "Intel",
        "Angiuli",
    ] {
        assert!(
            related.contains(needle),
            "docs/RELATED_WORK.md must cite Rattle-published research {needle}"
        );
    }
}

#[test]
fn related_work_cites_research_rattle_omitted_that_krait_uses() {
    let related = read("docs/RELATED_WORK.md");
    for needle in [
        "Z3",
        "de Moura",
        "cvc5",
        "Barbosa",
        "LLVM",
        "Lattner",
        "Dijkstra",
        "weakest precondition",
        "Pnueli",
        "Necula",
        "Alive2",
        "SMT-LIB",
        "bfloat16",
        "Kalamkar",
        "Burgess",
        "FP8",
        "Micikevicius",
        "safetensors",
        "mmap",
        "SIGBUS",
        "MXCSR",
        "Baydin",
        "musl",
        "Hoare",
        "Barrett",
        "QF_LIA",
        "OCP",
        "PTX",
        "Metal",
        "C11",
        "Boehm",
        "GOARCH",
        "ARM",
    ] {
        assert!(
            related.contains(needle),
            "docs/RELATED_WORK.md must cite omitted research that Krait uses: {needle}"
        );
    }
    assert!(
        related.contains("omitted")
            || related.contains("does not cite")
            || related.contains("not listed"),
        "related work must say which sources Rattle omitted"
    );
}

#[test]
fn public_docs_point_at_related_work_and_third_party_rattle_audits() {
    let readme = read("README.md");
    let spec = read("docs/SPEC.md");
    assert!(
        readme.contains("docs/RELATED_WORK.md"),
        "README must link the related-work citations"
    );
    assert!(
        spec.contains("docs/RELATED_WORK.md"),
        "SPEC must point at docs/RELATED_WORK.md"
    );
    assert!(
        spec.contains("https://macintog.github.io/rattle-ml-audit/"),
        "SPEC must keep the third-party ML audit citation"
    );
    assert!(
        spec.contains("https://github.com/ZW471/ml-with-rattle"),
        "SPEC must keep the community ML library citation"
    );
    assert!(
        !spec.contains(&format!("/{}/rattle-research.md", "workspace")),
        "SPEC must not cite a missing local research brief"
    );
    assert!(
        !spec.contains("plus the research brief"),
        "SPEC must not refer to an unpublished local research brief"
    );
}
