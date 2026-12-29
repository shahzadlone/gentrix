fn main() {
    // The production host and client install separately. Only the keeper loads
    // the VT. Keep the local debug/release build runnable without a global install.
    println!("cargo::rerun-if-env-changed=GHOSTTY_PREFIX");
    if let Ok(prefix) = std::env::var("GHOSTTY_PREFIX") {
        println!("cargo::rustc-link-arg=-Wl,-rpath,{prefix}/lib");
    } else {
        println!("cargo::rustc-link-arg=-Wl,-rpath,$ORIGIN/../native/ghostty/lib");
    }
}
