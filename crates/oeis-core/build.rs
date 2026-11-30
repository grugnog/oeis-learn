use std::{env, path::PathBuf, process::Command};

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
