use std::{env, fs, os::unix::fs::symlink, path::PathBuf};

fn main() {
    // The production host and client install separately. Only the keeper loads
    // the VT. Keep the local debug/release build runnable without a global install.
    println!("cargo::rerun-if-env-changed=GHOSTTY_PREFIX");
    if let Ok(prefix) = std::env::var("GHOSTTY_PREFIX") {
        println!("cargo::rustc-link-arg=-Wl,-rpath,{prefix}/lib");
    } else {
        println!("cargo::rustc-link-arg=-Wl,-rpath,$ORIGIN/../native/ghostty/lib");
        // The bin's unit-test harness lives deeper in Cargo's build tree.
        // Give Cargo a search directory inside OUT_DIR so `cargo test` can
        // load the same DSO without extra paths in the installed runpath.
        let out = PathBuf::from(env::var_os("OUT_DIR").unwrap());
        let library = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("../../target/native/ghostty/lib/libghostty-vt.so.1");
        let link = out.join("libghostty-vt.so.1");
        if fs::read_link(&link).as_ref().ok() != Some(&library) {
            if link.is_symlink() {
                fs::remove_file(&link).unwrap();
            }
            symlink(library, link).unwrap();
        }
        println!("cargo::rustc-link-search=native={}", out.display());
    }
}
