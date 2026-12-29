use std::{env, path::PathBuf};

fn main() {
    println!("cargo::rerun-if-env-changed=GHOSTTY_PREFIX");
    println!("cargo::rerun-if-changed=src/bridge.c");
    println!("cargo::rerun-if-changed=src/images.c");
    println!("cargo::rerun-if-changed=src/keyboard.c");
    println!("cargo::rerun-if-changed=src/mouse.c");
    let prefix = env::var_os("GHOSTTY_PREFIX")
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../target/native/ghostty")
        });
    let include = prefix.join("include");
    let lib = prefix.join("lib");
    let library = lib.join("libghostty-vt.so");
    assert!(
        include.join("ghostty/vt.h").is_file() && library.is_file(),
        "missing libghostty-vt 1.1.0 under {}; run tools/bootstrap-vt.sh or set GHOSTTY_PREFIX",
        prefix.display()
    );
    println!(
        "cargo::rerun-if-changed={}",
        include.join("ghostty").display()
    );
    println!("cargo::rerun-if-changed={}", library.display());
    cc::Build::new()
        .file("src/bridge.c")
        .file("src/images.c")
        .file("src/keyboard.c")
        .file("src/mouse.c")
        .include(include)
        .std("c11")
        .compile("gentrix_vt_bridge");
    // Stock non-SIMD 1.1.0's static archive exports weak calloc/free stubs
    // which interpose on Rust's allocator. The DSO exports only ghostty_*.
    let lib = lib.canonicalize().expect("resolve libghostty-vt directory");
    println!("cargo::rustc-link-search=native={}", lib.display());
    println!("cargo::rustc-link-lib=dylib=ghostty-vt");
    // This covers the crate's own test harness. Binaries set their own runpath.
    println!("cargo::rustc-link-arg=-Wl,-rpath,{}", lib.display());
}
