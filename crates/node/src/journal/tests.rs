use super::*;
use gentrix_core::layout::edit;
use std::fs::{self, DirBuilder};
use std::os::unix::fs::DirBuilderExt;

fn op(n: usize) -> OperationId {
    OperationId::new(n as u128).unwrap()
}

fn parked() -> (SavedLayout, Edit) {
    let instance = Instance {
        keeper: KeeperId::new(1).unwrap(),
        boot: BootId::new(2).unwrap(),
    };
    let mut tab = Tab {
        id: TabId::new(3).unwrap(),
        space: None,
        revision: Revision(1),
        root: Target {
            instance,
            pane: PaneId::new(4).unwrap(),
            occupant: Revision(1),
            run: RunId::new(5).unwrap(),
            attempt: AttemptId::new(6).unwrap(),
        },
        splits: vec![],
        hold: None,
        end: None,
    };
    let park = Edit {
        instance,
        tab: tab.id,
        operation: op(1),
        expected: tab.revision,
        change: Change::Park { seconds: Some(600) },
    };
    edit(&mut tab, park, Revision(916)).unwrap();
    let recover = Edit {
        expected: tab.revision,
        operation: op(CAPACITY),
        change: Change::Recover {
            hold: park.operation,
        },
        ..park
    };
    (
        SavedLayout {
            serial: Revision(2),
            saved_unix_ms: Revision(12),
            fallback: false,
            layout: Layout {
                instance,
                space: SpaceId::new(7).unwrap(),
                spaces: vec![],
                revision: tab.revision,
                tabs: vec![tab],
                tasks: vec![],
            },
        },
        recover,
    )
}

#[test]
fn review_threshold_does_not_end_or_change_the_hold() {
    for (elapsed, due) in [
        (599_000, false),
        (599_999, false),
        (600_000, true),
        (601_000, true),
    ] {
        let (mut saved, recover) = parked();
        let tab = &mut saved.layout.tabs[0];
        let hold = tab.hold.unwrap();
        let now = Revision(hold.accepted_ms.0 + elapsed);
        assert_eq!(hold.needs_review(now), due);
        let root = tab.root;
        let result = edit(tab, recover, now).unwrap();
        assert_eq!(tab.root, root);
        assert!(result.stops.is_empty() && tab.hold.is_none() && tab.end.is_none());
        let next = Edit {
            operation: op(2),
            expected: tab.revision,
            change: Change::Park { seconds: None },
            ..recover
        };
        edit(tab, next, now).unwrap();
        assert!(!tab.hold.unwrap().needs_review(Revision(u64::MAX)));
        assert_eq!(
            edit(
                tab,
                Edit {
                    expected: tab.revision,
                    ..recover
                },
                now
            ),
            Err(Refusal::Conflict)
        );
    }
}

#[test]
fn overlapping_budgets_never_admit_an_unrelated_or_duplicate_effect() {
    let (saved, recover) = parked();
    let end = Edit {
        change: Change::End {
            hold: op(1),
            review: ReviewId::new(1).unwrap(),
        },
        ..recover
    };
    let check = |left, edit| protected(limits(left), Some(&saved), edit, &Rescues::new());
    assert_eq!(check(2 * MAX_PANES + 1, None), Ok(None));
    assert_eq!(check(2 * MAX_PANES, None), Err(Refusal::Exhausted));
    assert_eq!(check(MAX_PANES + 1, Some(end)), Ok(None));
    assert_eq!(check(MAX_PANES, Some(end)), Err(Refusal::Exhausted));
    assert_eq!(check(0, Some(recover)), Err(Refusal::Exhausted));
    assert_eq!(check(1, Some(recover)), Ok(Some(op(1))));
    assert_eq!(
        check(
            1,
            Some(Edit {
                tab: TabId::new(10).unwrap(),
                ..recover
            })
        ),
        Err(Refusal::Stale)
    );
    assert_eq!(
        protected(limits(1), None, Some(recover), &Rescues::new()),
        Err(Refusal::Stale)
    );
    let pending = Rescues::from([(op(1), op(2))]);
    for request in [recover, end] {
        assert_eq!(
            protected(limits(2 * MAX_PANES), Some(&saved), Some(request), &pending),
            Err(Refusal::Busy)
        );
    }
}

#[test]
fn last_reservation_survives_restart_and_can_still_publish() {
    struct Temp(PathBuf);
    impl Drop for Temp {
        fn drop(&mut self) {
            fs::remove_dir_all(&self.0).unwrap();
        }
    }
    let path = env::temp_dir().join(format!("gx-journal-{}", gentrix_local::nonce().unwrap()));
    DirBuilder::new().mode(0o700).create(&path).unwrap();
    let dir = Temp(path);
    let mut db = Catalog::open(&dir.0).unwrap();
    let (mut saved, request) = parked();
    let intent = || Intent {
        version: VERSION,
        instance: request.instance,
        digest: digest(&Action::Edit(request)),
        adoption: None,
        rescue: None,
    };
    let mut rescues = Rescues::new();
    for n in 1..CAPACITY {
        assert!(db.reserve(&op(n).to_string(), "{}").unwrap());
    }
    let Decision::Dispatch(json) = reserve(
        &mut db,
        &mut rescues,
        Some(&saved),
        request.operation,
        intent(),
        Some(request),
    )
    .unwrap() else {
        panic!("last recovery refused")
    };
    let changed =
        Outcome::Changed(edit(&mut saved.layout.tabs[0], request, Revision(1234)).unwrap());
    drop(db);
    let mut db = Catalog::open(&dir.0).unwrap();
    assert_eq!(db.remaining(), 0);
    let retry = |db: &mut Catalog, rescues: &mut Rescues, intent| {
        reserve(db, rescues, None, request.operation, intent, Some(request)).unwrap()
    };
    assert!(
        matches!(retry(&mut db, &mut rescues, intent()), Decision::Reconcile(id, ref body) if id == request.operation && body == &json)
    );
    assert!(matches!(
        reserve(
            &mut db,
            &mut rescues,
            None,
            op(CAPACITY + 1),
            intent(),
            None
        )
        .unwrap(),
        Decision::Known(Outcome::Refused(Refusal::Exhausted))
    ));
    db.publish(
        &request.operation.to_string(),
        &json,
        &serde_json::to_string(&changed).unwrap(),
    )
    .unwrap();
    assert!(
        matches!(retry(&mut db, &mut rescues, intent()), Decision::Known(result) if result == changed)
    );
    assert!(matches!(
        retry(
            &mut db,
            &mut rescues,
            Intent {
                digest: [0; 32],
                ..intent()
            }
        ),
        Decision::Known(Outcome::Refused(Refusal::Conflict))
    ));
}
