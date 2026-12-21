use std::fs;
use std::path::PathBuf;
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn read(rel: &str) -> String {
    fs::read_to_string(repo_root().join(rel)).unwrap_or_else(|err| panic!("read {rel}: {err}"))
}

#[test]
fn release_workflow_publishes_tagged_binaries_to_github() {
    let workflow = read(".github/workflows/release.yml");
    let triggers = workflow.split("jobs:").next().expect("workflow triggers");
    assert!(
        triggers.contains("tags:") && triggers.contains("v*"),
        "release workflow must run when a v* tag is pushed"
    );
    assert!(
        !triggers.contains("pull_request:"),
        "release workflow must not run on every pull request"
    );
    assert!(
        workflow.contains("contents: write"),
        "publishing a GitHub Release needs contents: write"
    );
    assert!(
        workflow.contains("gh release create") || workflow.contains("gh release upload"),
        "release workflow must publish archives to the GitHub Release"
    );
    assert!(
        workflow.contains("scripts/check-release-tag.sh"),
        "release workflow must reject a tag that does not match Cargo.toml"
    );
    for target in ["linux-amd64", "linux-arm64", "darwin-arm64"] {
        assert!(
            workflow.contains(target),
            "release workflow must build {target}"
        );
    }
    assert!(
        workflow.contains("SHA256SUMS"),
        "release workflow must publish SHA256SUMS"
    );
}

#[test]
fn docs_point_at_the_active_release_workflow() {
    let retiring = read("docs/RETIRING_RUST.md");
    let readme = read("README.md");
    assert!(
        retiring.contains(".github/workflows/release.yml"),
        "RETIRING_RUST.md must point at the active release workflow"
    );
    assert!(
        !retiring.contains("Copy `docs/workflows/release.yml`"),
        "release workflow is active; docs must not tell people to copy a template"
    );
    assert!(
        readme.contains(".github/workflows/release.yml"),
        "README must document the tag release workflow"
    );
}

#[test]
fn release_tag_must_match_workspace_version() {
    let script = repo_root().join("scripts/check-release-tag.sh");
    assert!(script.exists(), "scripts/check-release-tag.sh must exist");
    let version = fs::read_to_string(repo_root().join("Cargo.toml")).expect("Cargo.toml");
    let version = version
        .lines()
        .find_map(|line| {
            line.strip_prefix("version = \"")
                .and_then(|rest| rest.strip_suffix('"'))
        })
        .expect("workspace version");
    let good = Command::new("bash")
        .arg(&script)
        .current_dir(repo_root())
        .env("KRAIT_RELEASE_TAG", format!("v{version}"))
        .output()
        .expect("run tag check");
    assert!(
        good.status.success(),
        "matching tag should pass: {}",
        String::from_utf8_lossy(&good.stderr)
    );
    let bad = Command::new("bash")
        .arg(&script)
        .current_dir(repo_root())
        .env("KRAIT_RELEASE_TAG", "v9.9.9")
        .output()
        .expect("run mismatched tag check");
    assert!(!bad.status.success(), "mismatched tag must fail");
    let malformed = Command::new("bash")
        .arg(&script)
        .current_dir(repo_root())
        .env("KRAIT_RELEASE_TAG", "release-1")
        .output()
        .expect("run malformed tag check");
    assert!(
        !malformed.status.success(),
        "tag without a vX.Y.Z form must fail"
    );
    let dispatch = Command::new("bash")
        .arg(&script)
        .current_dir(repo_root())
        .env_remove("KRAIT_RELEASE_TAG")
        .env("GITHUB_REF_TYPE", "branch")
        .env("GITHUB_REF_NAME", "main")
        .output()
        .expect("run branch dispatch tag check");
    assert!(
        dispatch.status.success(),
        "workflow_dispatch on a branch should skip the tag check: {}",
        String::from_utf8_lossy(&dispatch.stderr)
    );
    let tagged = Command::new("bash")
        .arg(&script)
        .current_dir(repo_root())
        .env_remove("KRAIT_RELEASE_TAG")
        .env("GITHUB_REF_TYPE", "tag")
        .env("GITHUB_REF_NAME", format!("v{version}"))
        .output()
        .expect("run tag ref check");
    assert!(
        tagged.status.success(),
        "tag ref should pass: {}",
        String::from_utf8_lossy(&tagged.stderr)
    );
}
