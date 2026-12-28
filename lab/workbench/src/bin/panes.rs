#[path = "../provider.rs"]
mod provider;

fn main() -> Result<(), String> {
    let root = std::env::args_os().nth(1).ok_or("expected a study root")?;
    provider::run(std::path::Path::new(&root))
}
