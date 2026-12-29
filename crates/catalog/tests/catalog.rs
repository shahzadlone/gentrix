use gentrix_catalog::{Catalog, Record};
use std::env;
use std::fs::{self, DirBuilder};
use std::io::ErrorKind;
use std::os::unix::fs::{DirBuilderExt, PermissionsExt, symlink};
use std::path::PathBuf;
use std::process::{self, Command};
use std::sync::atomic::{AtomicUsize, Ordering};

const FIRST: &str = "00000000000000000000000000000002";
const SECOND: &str = "00000000000000000000000000000001";
const INTENT: &str = r#"{"digest":"A","place":"峰\n\u0000\"}) { _docID } }"}"#;
const RECEIPT: &str = r#"{"opened":{"pane":"left","revision":"1"}}"#;

struct Private(PathBuf);

impl Private {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let path = env::temp_dir().join(format!(
            "gentrix-catalog-{}-{}",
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
fn publication_is_immutable_and_queries_use_exact_bytes() {
    let dir = Private::new();
    let mut catalog = Catalog::open(&dir.0).unwrap();
    assert!(catalog.inspect(FIRST).unwrap().is_none());
    assert_eq!(
        catalog.publish(FIRST, INTENT, RECEIPT).unwrap_err().kind(),
        ErrorKind::NotFound
    );
    assert!(catalog.reserve(FIRST, INTENT).unwrap());
    assert!(catalog.reserve(SECOND, INTENT).unwrap());
    assert!(!catalog.reserve(FIRST, INTENT).unwrap());
    let changed = format!(" {INTENT}");
    assert_eq!(
        catalog.reserve(FIRST, &changed).unwrap_err().kind(),
        ErrorKind::AlreadyExists
    );
    assert_eq!(
        catalog
            .publish(FIRST, &changed, RECEIPT)
            .unwrap_err()
            .kind(),
        ErrorKind::AlreadyExists
    );
    assert_eq!(catalog.inspect(FIRST).unwrap().unwrap().receipt, None);
    catalog.publish(FIRST, INTENT, RECEIPT).unwrap();
    drop(catalog);

    let mut catalog = Catalog::open(&dir.0).unwrap();
    assert!(!catalog.reserve(FIRST, INTENT).unwrap());
    catalog.publish(FIRST, INTENT, RECEIPT).unwrap();
    assert_eq!(
        catalog.publish(FIRST, INTENT, "{}").unwrap_err().kind(),
        ErrorKind::AlreadyExists
    );
    assert_eq!(
        catalog.records().unwrap(),
        [
            Record {
                operation: FIRST.into(),
                intent: INTENT.into(),
                receipt: Some(RECEIPT.into())
            },
            Record {
                operation: SECOND.into(),
                intent: INTENT.into(),
                receipt: None
            },
        ]
    );
}

#[test]
fn catalog_only_decisions_cannot_replace_a_pending_or_committed_effect() {
    let dir = Private::new();
    let mut catalog = Catalog::open(&dir.0).unwrap();
    catalog.reserve(FIRST, INTENT).unwrap();
    assert_eq!(
        catalog.decide(FIRST, INTENT, RECEIPT).unwrap_err().kind(),
        ErrorKind::AlreadyExists
    );
    assert!(catalog.decide(SECOND, INTENT, RECEIPT).unwrap());
    drop(catalog);
    let mut catalog = Catalog::open(&dir.0).unwrap();
    assert!(!catalog.decide(SECOND, INTENT, RECEIPT).unwrap());
    assert_eq!(
        catalog.decide(SECOND, INTENT, "{}").unwrap_err().kind(),
        ErrorKind::AlreadyExists
    );
    assert_eq!(catalog.inspect(FIRST).unwrap().unwrap().receipt, None);
    assert_eq!(
        catalog.inspect(SECOND).unwrap().unwrap().receipt.as_deref(),
        Some(RECEIPT)
    );
}

#[test]
fn one_writer_and_no_redispatch_after_process_exit() {
    const CHILD: &str = "GENTRIX_CATALOG_TEST_CHILD";
    if let Some(path) = env::var_os(CHILD) {
        let path = PathBuf::from(path);
        match env::var("GENTRIX_CATALOG_TEST_PHASE").unwrap().as_str() {
            "locked" => assert_eq!(
                Catalog::open(&path).err().unwrap().kind(),
                ErrorKind::WouldBlock
            ),
            "reserved" => {
                let mut catalog = Catalog::open(&path).unwrap();
                assert!(catalog.reserve(FIRST, INTENT).unwrap());
                process::exit(0); // No Rust drops / node_close after commit.
            }
            "published" => {
                let mut catalog = Catalog::open(&path).unwrap();
                catalog.publish(FIRST, INTENT, RECEIPT).unwrap();
                process::exit(0);
            }
            _ => unreachable!(),
        }
        return;
    }
    let dir = Private::new();
    let child = |phase: &str| {
        let status = Command::new(env::current_exe().unwrap())
            .args(["--exact", "one_writer_and_no_redispatch_after_process_exit"])
            .env(CHILD, &dir.0)
            .env("GENTRIX_CATALOG_TEST_PHASE", phase)
            .status()
            .unwrap();
        assert!(status.success());
    };
    let owner = Catalog::open(&dir.0).unwrap();
    child("locked");
    drop(owner);
    child("reserved");
    let mut catalog = Catalog::open(&dir.0).unwrap();
    assert!(!catalog.reserve(FIRST, INTENT).unwrap());
    assert_eq!(catalog.inspect(FIRST).unwrap().unwrap().receipt, None);
    drop(catalog);
    child("published");
    let mut catalog = Catalog::open(&dir.0).unwrap();
    assert_eq!(
        catalog.inspect(FIRST).unwrap().unwrap().receipt.as_deref(),
        Some(RECEIPT)
    );
    assert!(!catalog.reserve(FIRST, INTENT).unwrap());
}

#[test]
fn invalid_input_never_claims_a_key_or_overwrites_a_reservation() {
    let dir = Private::new();
    let mut catalog = Catalog::open(&dir.0).unwrap();
    for key in [
        "",
        "bad",
        "00000000000000000000000000000000",
        "\"}) { _docID }",
    ] {
        assert_eq!(
            catalog.reserve(key, INTENT).unwrap_err().kind(),
            ErrorKind::InvalidInput
        );
    }
    let max = format!("{{\"x\":\"{}\"}}", "a".repeat(16 * 1024 - 8));
    let oversized = format!("{max} ");
    let invalid = [
        "",
        "{",
        "null",
        "[]",
        r#"{"nested":{"x":1,"\u0078":2}}"#,
        r#"{"args":["test"]}"#,
        r#"{"nested":[{"token":"test"}]}"#,
        &oversized,
    ];
    for text in invalid {
        assert_eq!(
            catalog.reserve(FIRST, text).unwrap_err().kind(),
            ErrorKind::InvalidInput
        );
    }
    assert!(catalog.reserve(FIRST, &max).unwrap());
    for text in invalid {
        assert_eq!(
            catalog.publish(FIRST, &max, text).unwrap_err().kind(),
            ErrorKind::InvalidInput
        );
    }
    assert_eq!(catalog.inspect(FIRST).unwrap().unwrap().receipt, None);
}

#[test]
fn partial_unknown_or_public_state_is_not_an_empty_install() {
    let dir = Private::new();
    let path = dir.0.join("catalog");
    let link = dir.0.join("link");
    let mut catalog = Catalog::open(&path).unwrap();
    catalog.reserve(FIRST, INTENT).unwrap();
    drop(catalog);
    symlink(&path, &link).unwrap();
    assert!(Catalog::open(&link).is_err());
    fs::set_permissions(&path, fs::Permissions::from_mode(0o755)).unwrap();
    assert_eq!(
        Catalog::open(&path).err().unwrap().kind(),
        ErrorKind::PermissionDenied
    );
    fs::set_permissions(&path, fs::Permissions::from_mode(0o700)).unwrap();
    fs::rename(path.join("store"), dir.0.join("away")).unwrap();
    assert_eq!(
        Catalog::open(&path).err().unwrap().kind(),
        ErrorKind::InvalidData
    );
    assert!(!path.join("store").exists());
    fs::rename(dir.0.join("away"), path.join("store")).unwrap();
    assert_eq!(
        Catalog::open(&path)
            .unwrap()
            .inspect(FIRST)
            .unwrap()
            .unwrap()
            .intent,
        INTENT
    );
    fs::write(path.join("format"), b"future-version").unwrap();
    assert_eq!(
        Catalog::open(&path).err().unwrap().kind(),
        ErrorKind::InvalidData
    );
    assert_eq!(fs::read(path.join("format")).unwrap(), b"future-version");
}
