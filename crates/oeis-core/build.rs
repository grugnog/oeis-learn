use std::{env, path::PathBuf, process::Command};

fn main() {
    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..");
    for input in ["Cargo.toml", "Cargo.lock", "crates/oeis-bigint-guest"] {
        println!("cargo:rerun-if-changed={}", root.join(input).display());
    }
    // A separate target directory avoids taking the enclosing Cargo build's lock.
    let target = PathBuf::from(env::var_os("OUT_DIR").unwrap())
        .ancestors()
        .nth(4)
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
