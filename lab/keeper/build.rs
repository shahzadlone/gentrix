fn main() {
    let prefix = std::env::var("GHOSTTY_PREFIX").unwrap_or_else(|_| "/usr".into());
    println!("cargo:rerun-if-env-changed=GHOSTTY_PREFIX");
    println!("cargo:rerun-if-changed=../desktop/terminal/grid.c");
    println!("cargo:rerun-if-changed=bridge.c");
    cc::Build::new()
        .include(format!("{prefix}/include"))
        .files(["../desktop/terminal/grid.c", "bridge.c"])
        .compile("bridge");
    println!("cargo:rustc-link-search=native={prefix}/lib");
    // The private prefix also contains the VT library's transitive dependencies.
    println!("cargo:rustc-link-arg=-Wl,--disable-new-dtags,-rpath,{prefix}/lib");
    println!("cargo:rustc-link-lib=ghostty-vt");
}
