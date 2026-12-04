"""Incremental build behavior using the package's real revision lookup."""

import json
import os
from pathlib import Path
import subprocess


def test_incremental_build_after_packed_branch_advances(tmp_path):
    root = tmp_path / "checkout"
    (root / "src").mkdir(parents=True)
    (root / "Cargo.toml").write_text('[package]\nname="revision-fixture"\nversion="0.1.0"\nedition="2021"\n')
    source = Path(__file__).resolve().parents[1] / "crates/oeis-core/build.rs"
    (root / "build.rs").write_text(
        '#[allow(dead_code)] mod package { include!(' + json.dumps(str(source)) + ');'
        'pub fn record() { build_revision(std::path::Path::new(env!("CARGO_MANIFEST_DIR"))); } }'
        'fn main() { package::record(); }'
    )
    (root / "src/main.rs").write_text('fn main() { println!("{}",env!("OEIS_BUILD_REVISION")); }')
    env = dict(os.environ, CARGO_TARGET_DIR=str(tmp_path / "target"))
    env.pop("OEIS_CODE_REVISION", None)

    def call(*args):
        return subprocess.check_output(args, cwd=root, env=env, text=True).strip()

    call("git", "init", "-q", "-b", "feature")
    call("git", "add", "Cargo.toml", "build.rs", "src/main.rs")
    commit = ("git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm")
    call(*commit, "first")
    call("git", "pack-refs", "--all")
    build = ("cargo", "run", "--quiet", "--offline")
    assert call(*build) == call("git", "rev-parse", "HEAD")
    call(*commit, "next", "--allow-empty")
    assert call(*build) == call("git", "rev-parse", "HEAD")
