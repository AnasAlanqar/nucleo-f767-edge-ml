fn main() {
    // Our memory.x (DTCM only), not the HAL's.
    let out = std::path::PathBuf::from(std::env::var_os("OUT_DIR").unwrap());
    std::fs::copy("memory.x", out.join("memory.x")).unwrap();
    println!("cargo:rustc-link-search={}", out.display());
    println!("cargo:rerun-if-changed=memory.x");
    println!("cargo:rustc-link-arg-bins=--nmagic");
    println!("cargo:rustc-link-arg-bins=-Tlink.x");
    println!("cargo:rustc-link-arg-bins=-Tdefmt.x");
    // A path that never exists makes Cargo rerun this script on every build,
    // so the hash is never stale. Same "-dirty" rule as the C build.
    println!("cargo:rerun-if-changed=ALWAYS_RERUN");
    let git = |args: &[&str]| {
        std::process::Command::new("git")
            .args(args)
            .output()
            .ok()
            .filter(|o| o.status.success())
            .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
    };
    let mut hash = git(&["rev-parse", "--short=8", "HEAD"]).unwrap_or_else(|| "nogit".into());
    let changes = git(&["-C", "..", "status", "--porcelain", "--", ".", ":!results", ":!*.md", ":!docs"]);
    if changes.is_some_and(|c| !c.is_empty()) {
        hash.push_str("-dirty");
    }
    println!("cargo:rustc-env=GIT_HASH={hash}");
}
