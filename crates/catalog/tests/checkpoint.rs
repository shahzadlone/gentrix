use gentrix_catalog::checkpoint::Store;
use std::env;
use std::fs::{self, DirBuilder, OpenOptions};
use std::io::ErrorKind;
use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt, PermissionsExt, symlink};
use std::path::PathBuf;
use std::process;
use std::sync::atomic::{AtomicUsize, Ordering};

const FIRST: &str = " {\"layout\": [\"峰\", 1]}\n";
const NEXT: &str = r#"{"layout":[2]}"#;

struct Private(PathBuf);

impl Private {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let path = env::temp_dir().join(format!(
            "gentrix-checkpoint-{}-{}",
            process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        DirBuilder::new().mode(0o700).create(&path).unwrap();
        Self(path)
    }
}

impl Drop for Private {
    fn drop(&mut self) {
        fs::remove_dir_all(&self.0).unwrap();
    }
}

#[test]
fn cold_return_preserves_exact_layout_and_bounds_generation_retention() {
    let dir = Private::new();
    let root = dir.0.join("layouts");
    let mut store = Store::open(&root).unwrap();
    assert!(store.load().unwrap().is_none());
    let first = store.publish(FIRST).unwrap();
    assert_eq!(first.json, FIRST);
    assert!(!first.fallback);
    drop(store);

    let mut store = Store::open(&root).unwrap();
    assert_eq!(store.load().unwrap().unwrap(), first);
    for n in 2..=12 {
        store.publish(&format!(r#"{{"revision":{n}}}"#)).unwrap();
    }
    drop(store);
    assert_eq!(
        fs::metadata(&root).unwrap().permissions().mode() & 0o777,
        0o700
    );
    let mut entries: Vec<_> = fs::read_dir(&root)
        .unwrap()
        .map(|e| {
            let e = e.unwrap();
            assert_eq!(e.metadata().unwrap().permissions().mode() & 0o777, 0o600);
            e.file_name().into_string().unwrap()
        })
        .collect();
    entries.sort();
    assert_eq!(
        entries,
        ["v1-11.json", "v1-11.seal", "v1-12.json", "v1-12.seal"]
    );
    fs::remove_file(root.join("v1-12.json")).unwrap();
    let old = Store::open(&root).unwrap().load().unwrap().unwrap();
    assert!(old.fallback);
    assert_eq!(old.serial, 11);
    assert_eq!(old.json, r#"{"revision":11}"#);
}

#[test]
fn tears_swaps_and_uncommitted_data_never_replace_the_last_good_layout() {
    for damage in [
        "missing seal",
        "torn seal",
        "date",
        "swapped seal",
        "truncated",
        "edited",
        "staged",
    ] {
        let dir = Private::new();
        let mut store = Store::open(&dir.0).unwrap();
        let mut prior = store.publish(FIRST).unwrap();
        let bad = store.publish(NEXT).unwrap();
        drop(store);
        let data = dir.0.join("v1-2.json");
        let seal = dir.0.join("v1-2.seal");
        match damage {
            "missing seal" => fs::remove_file(&seal).unwrap(),
            "torn seal" => fs::write(&seal, b"broken").unwrap(),
            "date" => {
                let mut bytes = fs::read(&seal).unwrap();
                bytes[0] ^= 1;
                fs::write(&seal, bytes).unwrap();
            }
            "swapped seal" => {
                fs::copy(dir.0.join("v1-1.seal"), &seal).unwrap();
                fs::write(&data, FIRST).unwrap();
            }
            "truncated" => fs::write(&data, b"{").unwrap(),
            "edited" => fs::write(&data, r#"{"layout":[3]}"#).unwrap(),
            "staged" => fs::rename(&seal, seal.with_extension("stage")).unwrap(),
            _ => unreachable!(),
        }
        let mut store = Store::open(&dir.0).unwrap();
        prior.fallback = true;
        assert_eq!(store.load().unwrap().unwrap(), prior, "{damage}");
        let replacement = store.publish(NEXT).unwrap();
        assert!(replacement.serial > bad.serial);
        assert_eq!(store.load().unwrap().unwrap(), replacement);
        fs::remove_file(dir.0.join(format!("v1-{}.json", replacement.serial))).unwrap();
        assert_eq!(store.load().unwrap().unwrap(), prior, "{damage}");
    }
}

#[test]
fn staged_only_is_not_a_first_run_and_interrupted_pruning_is_resumable() {
    let dir = Private::new();
    let mut store = Store::open(&dir.0).unwrap();
    let mut first = store.publish(FIRST).unwrap();
    let seal = dir.0.join("v1-1.seal");
    let stage = seal.with_extension("stage");
    fs::rename(&seal, &stage).unwrap();
    assert_eq!(store.load().unwrap_err().kind(), ErrorKind::InvalidData);
    assert!(store.publish(NEXT).is_err());
    fs::rename(&stage, &seal).unwrap();
    store.publish(NEXT).unwrap();
    // Another interrupted publication has left three generations, two torn.
    fs::remove_file(dir.0.join("v1-2.seal")).unwrap();
    OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(dir.0.join("v1-3.json"))
        .unwrap();
    first.fallback = true;
    assert_eq!(store.load().unwrap().unwrap(), first);
    assert_eq!(store.publish(NEXT).unwrap().serial, 4);
    fs::remove_file(dir.0.join("v1-4.seal")).unwrap();
    assert_eq!(store.load().unwrap().unwrap(), first);
}

#[test]
fn invalid_or_private_payloads_do_not_reserve_a_generation() {
    let dir = Private::new();
    let mut store = Store::open(&dir.0).unwrap();
    let max = format!("{{\"x\":\"{}\"}}", "a".repeat(512 * 1024 - 8));
    for json in [
        "",
        "null",
        "[]",
        "{}{}",
        "{",
        r#"{"pane":[{"id":1,"\u0069d":2}]}"#,
        r#"{"pane":{"CommandLine":"private"}}"#,
        r#"{"pane":[{"e\u006ev":{}}]}"#,
        r#"{"environment":{}}"#,
        r#"{"pane":{"text":"private"}}"#,
        r#"{"history":[]}"#,
        r#"{"access_token":"private"}"#,
        &format!("{max} "),
    ] {
        assert_eq!(
            store.publish(json).unwrap_err().kind(),
            ErrorKind::InvalidInput
        );
    }
    assert!(store.load().unwrap().is_none());
    assert_eq!(store.publish(&max).unwrap().serial, 1);
    assert_eq!(store.load().unwrap().unwrap().json, max);
}

#[test]
fn unsafe_unknown_and_unreadable_state_block_fallback_and_publication() {
    let dir = Private::new();
    let root = dir.0.join("layouts");
    let mut store = Store::open(&root).unwrap();
    store.publish(FIRST).unwrap();
    let latest = store.publish(NEXT).unwrap();
    let alias = dir.0.join("alias");
    symlink(&root, &alias).unwrap();
    assert!(Store::open(&alias).is_err());
    fs::set_permissions(&root, fs::Permissions::from_mode(0o755)).unwrap();
    assert!(Store::open(&root).is_err());
    assert!(store.publish(FIRST).is_err());
    fs::set_permissions(&root, fs::Permissions::from_mode(0o700)).unwrap();

    let blocked = |store: &mut Store| {
        assert!(store.load().is_err());
        assert!(store.publish(FIRST).is_err());
    };
    let data = root.join("v1-2.json");
    for mode in [0o644, 0o000] {
        fs::set_permissions(&data, fs::Permissions::from_mode(mode)).unwrap();
        blocked(&mut store);
    }
    fs::set_permissions(&data, fs::Permissions::from_mode(0o600)).unwrap();
    let outside = dir.0.join("outside");
    fs::rename(&data, &outside).unwrap();
    symlink(&outside, &data).unwrap();
    blocked(&mut store);
    fs::remove_file(&data).unwrap();
    fs::hard_link(&outside, &data).unwrap();
    blocked(&mut store);
    fs::remove_file(&data).unwrap();
    fs::rename(&outside, &data).unwrap();

    let newer = root.join("v2-2.json");
    fs::rename(&data, &newer).unwrap();
    blocked(&mut store);
    fs::rename(&newer, &data).unwrap();
    assert_eq!(store.load().unwrap().unwrap(), latest);
    let file = OpenOptions::new().write(true).open(&data).unwrap();
    file.set_len(512 * 1024 + 1).unwrap();
    blocked(&mut store);
    assert_eq!(file.metadata().unwrap().len(), 512 * 1024 + 1);
}
