fn main() {
    println!("cargo:rerun-if-env-changed=DEFRA_KIT");
    let dir = std::env::var("DEFRA_KIT").expect("set DEFRA_KIT to the pinned DefraDB.rs kit");
    println!("cargo:rustc-link-search=native={dir}");
    println!("cargo:rustc-link-lib=dylib=defra_ffi");
}
