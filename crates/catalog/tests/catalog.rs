use gentrix_catalog::{Catalog, Record, RunObservation};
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
                receipt: Some(RECEIPT.into()),
                observation: None,
            },
            Record {
                operation: SECOND.into(),
                intent: INTENT.into(),
                receipt: None,
                observation: None,
            },
        ]
    );
}

#[test]
fn exit_and_drain_only_advance_the_matching_published_opening() {
    use gentrix_protocol::*;
    let dir = Private::new();
    let mut db = Catalog::open(&dir.0).unwrap();
    let op = FIRST.parse().unwrap();
    let target = Target {
        instance: Instance {
            boot: BootId::new(1).unwrap(),
            keeper: KeeperId::new(2).unwrap(),
        },
        run: RunId::new(3).unwrap(),
        attempt: AttemptId::new(4).unwrap(),
        pane: PaneId::new(5).unwrap(),
        occupant: Revision(1),
    };
    let opening = serde_json::to_string(&Outcome::Opened(target)).unwrap();
    let fact = RunObservation {
        target,
        code: Some(-libc::SIGKILL),
        owner_loss: None,
        drained: false,
        workload_oom: None,
    };
    let done = RunObservation {
        drained: true,
        ..fact
    };
    db.reserve(FIRST, INTENT).unwrap();
    assert!(db.observe(op, fact).is_err());
    assert!(db.inspect(FIRST).unwrap().unwrap().receipt.is_none());
    db.publish(FIRST, INTENT, &opening).unwrap();
    let left = db.remaining();
    let changed = Target {
        occupant: Revision(2),
        ..target
    };
    assert!(
        db.observe(
            op,
            RunObservation {
                target: changed,
                ..fact
            }
        )
        .is_err()
    );
    db.observe(op, fact).unwrap();
    assert_eq!(db.inspect(FIRST).unwrap().unwrap().observation, Some(fact));
    db.observe(op, done).unwrap();
    let loss = OwnerLoss {
        last_contact_ms: Some(Revision(2)),
        observed_ms: Some(Revision(4)),
        owner_oom: None,
    };
    let lost = RunObservation {
        code: None,
        owner_loss: Some(loss),
        ..fact
    };
    assert!(
        db.observe(
            op,
            RunObservation {
                owner_loss: None,
                ..lost
            }
        )
        .is_err()
    );
    assert!(
        db.observe(
            op,
            RunObservation {
                owner_loss: Some(OwnerLoss {
                    observed_ms: Some(Revision(1)),
                    ..loss
                }),
                ..lost
            }
        )
        .is_err()
    );
    db.observe(op, lost).unwrap();
    assert!(
        db.observe(
            op,
            RunObservation {
                owner_loss: Some(OwnerLoss {
                    observed_ms: Some(Revision(5)),
                    ..loss
                }),
                ..lost
            }
        )
        .is_err()
    );
    let scope = ScopeOom {
        invocation: InvocationId::new(6).unwrap(),
        device: Revision(1),
        inode: Revision(42),
        since_ms: Revision(1),
        observed_ms: Revision(2),
        kills: Some(Revision(1)),
        oomd: None,
    };
    let scoped = |event| RunObservation {
        workload_oom: Some(event),
        ..fact
    };
    for invalid in [
        ScopeOom {
            kills: Some(Revision(0)),
            ..scope
        },
        ScopeOom {
            since_ms: Revision(3),
            ..scope
        },
    ] {
        assert!(db.observe(op, scoped(invalid)).is_err());
    }
    let report = OomdReport {
        received_ms: Revision(2),
        reason: OomdReason::MemoryPressure,
    };
    for (at, end) in [(0, 2), (3, 2), (2, 5003)] {
        let stale = ScopeOom {
            kills: None,
            oomd: Some(OomdReport {
                received_ms: Revision(at),
                ..report
            }),
            observed_ms: Revision(end),
            ..scope
        };
        assert!(db.observe(op, scoped(stale)).is_err());
    }
    assert!(
        db.observe(
            op,
            scoped(ScopeOom {
                kills: None,
                ..scope
            })
        )
        .is_err()
    );
    let scope = ScopeOom {
        oomd: Some(report),
        ..scope
    };
    db.observe(op, scoped(scope)).unwrap();
    assert!(
        db.observe(
            op,
            scoped(ScopeOom {
                invocation: InvocationId::new(7).unwrap(),
                ..scope
            })
        )
        .is_err()
    );
    db.observe(op, fact).unwrap();
    assert!(
        db.observe(
            op,
            RunObservation {
                code: Some(0),
                ..done
            }
        )
        .is_err()
    );
    drop(db);
    let mut db = Catalog::open(&dir.0).unwrap();
    assert_eq!(db.remaining(), left);
    db.publish(FIRST, INTENT, &opening).unwrap();
    let restored = db.inspect(FIRST).unwrap().unwrap();
    assert_eq!(restored.receipt, Some(opening));
    assert_eq!(
        restored.observation,
        Some(RunObservation {
            workload_oom: Some(scope),
            owner_loss: Some(loss),
            ..done
        })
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
