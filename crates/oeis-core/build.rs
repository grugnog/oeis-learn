use std::{
    env,
    path::{Path, PathBuf},
    process::Command,
};

fn git(root: &Path, args: &[&str]) -> Option<String> {
    let out = Command::new("git")
        .current_dir(root)
        .args(args)
        .output()
        .ok()?;
    out.status
        .success()
        .then(|| String::from_utf8_lossy(&out.stdout).trim().to_owned())
}

fn build_revision(root: &Path) {
    println!("cargo:rerun-if-env-changed=OEIS_CODE_REVISION");
    let explicit = env::var("OEIS_CODE_REVISION")
        .ok()
        .filter(|s| !s.trim().is_empty());
    let revision = explicit.or_else(|| {
        if !root.join(".git").exists() {
            return None;
        }
        let mut paths = vec!["HEAD".to_owned(), "packed-refs".to_owned()];
        if let Some(reference) = git(root, &["symbolic-ref", "-q", "HEAD"]) {
            paths.push(reference);
        }
        for name in paths {
            if let Some(path) = git(
                root,
                &["rev-parse", "--path-format=absolute", "--git-path", &name],
            ) {
                let path = Path::new(&path);
                // Updating a packed branch creates a loose ref without changing
                // HEAD or packed-refs. Watch its directory until that ref exists.
                let watch = if name.starts_with("refs/") {
                    path.ancestors().find(|candidate| candidate.exists())
                } else {
                    path.exists().then_some(path)
                };
                if let Some(watch) = watch {
                    println!("cargo:rerun-if-changed={}", watch.display());
                }
            }
        }
        git(root, &["rev-parse", "--verify", "HEAD"])
    });
    if let Some(revision) = revision {
        println!("cargo:rustc-env=OEIS_BUILD_REVISION={}", revision.trim());
    }
}

fn main() {
    println!("cargo:rerun-if-env-changed=Z3_LIBRARY_PATH_OVERRIDE");
    if env::var_os("Z3_LIBRARY_PATH_OVERRIDE").is_none() {
        let python = env::var_os("PYO3_PYTHON").unwrap_or_else(|| "python3".into());
        if let Ok(found)=Command::new(python).args(["-c","import importlib.util, pathlib; print(pathlib.Path(importlib.util.find_spec('z3').origin).parent/'lib')"]).output(){
            if found.status.success(){println!("cargo:rustc-link-search=native={}",String::from_utf8_lossy(&found.stdout).trim());}
        }
    }
    if env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("linux") {
        println!("cargo:rustc-link-arg-cdylib=-Wl,-rpath,$ORIGIN/../z3/lib");
    }
    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..");
    build_revision(&root);
    for input in ["Cargo.toml", "Cargo.lock", "crates/oeis-bigint-guest"] {
        println!("cargo:rerun-if-changed={}", root.join(input).display());
    }
    // A separate target directory avoids taking the enclosing Cargo build's lock.
    let target = PathBuf::from(env::var_os("OUT_DIR").unwrap())
        .ancestors()
        .find(|p| p.file_name().is_some_and(|n| n == "build"))
        .and_then(|p| p.parent())
        .and_then(|p| p.parent())
        .unwrap()
        .join("guest");
    let result = Command::new(env::var_os("CARGO").unwrap())
        .current_dir(&root)
        .env_remove("CARGO_ENCODED_RUSTFLAGS")
        .args([
            "build",
            "--locked",
            "--release",
            "-p",
            "oeis-bigint-guest",
            "--target",
            "wasm32-unknown-unknown",
            "--target-dir",
        ])
        .arg(&target)
        .status()
        .expect("build the bigint guest");
    assert!(
        result.success(),
        "install the Rust wasm32-unknown-unknown target"
    );
    println!(
        "cargo:rustc-env=OEIS_GUEST_WASM={}",
        target
            .join("wasm32-unknown-unknown/release/oeis_bigint_guest.wasm")
            .display()
    );
}
