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
            later: Vec::new(),
            observed_exits: Vec::new(),
            observed_losses: Vec::new(),
            layout: Layout {
                instance,
                space: SpaceId::new(7).unwrap(),
                spaces: vec![],
                renames: None,
                revision: tab.revision,
                tabs: vec![tab],
                retired: None,
                closed: Vec::new(),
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
    let key = Rescue::Tab {
        hold: op(1),
        tab: recover.tab,
    };
    assert_eq!(check(1, Some(recover)), Ok(Some(key)));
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
    let pending = Rescues::from([(key, op(2))]);
    for request in [recover, end] {
        assert_eq!(
            protected(limits(2 * MAX_PANES), Some(&saved), Some(request), &pending),
            Err(Refusal::Busy)
        );
    }
}

#[test]
fn shared_hold_recovers_each_tab_once_and_releases_only_the_refused_attempt() {
    let (mut saved, first) = parked();
    let mut other = saved.layout.tabs[0].clone();
    other.id = TabId::new(9).unwrap();
    other.root.pane = PaneId::new(10).unwrap();
    other.root.run = RunId::new(11).unwrap();
    let second = Edit {
        tab: other.id,
        operation: op(3),
        ..first
    };
    saved.layout.revision.0 += other.revision.0;
    saved.layout.tabs.push(other);
    let check = |edit, pending: &Rescues| protected(limits(2), Some(&saved), Some(edit), pending);
    let mut pending = Rescues::new();
    let first_key = check(first, &pending).unwrap().unwrap();
    pending.insert(first_key, first.operation);
    let second_key = check(second, &pending).unwrap().unwrap();
    pending.insert(second_key, second.operation);
    assert_eq!(check(first, &pending), Err(Refusal::Busy));
    first_key.release(&mut pending, first.operation);
    assert_eq!(check(second, &pending), Err(Refusal::Busy));
    assert_eq!(check(first, &pending), Ok(Some(first_key)));
    pending.insert(first_key, op(4));
    first_key.release(&mut pending, first.operation);
    assert_eq!(check(first, &pending), Err(Refusal::Busy));
}

#[test]
fn previous_single_hold_reservations_still_exclude_duplicate_recovery() {
    let (mut saved, recover) = parked();
    let legacy = serde_json::json!({
        "version": VERSION,
        "instance": recover.instance,
        "digest": digest(&Action::Edit(recover)),
        "rescue": op(1),
    });
    let intent: Intent = decode(legacy.to_string().as_bytes()).unwrap();
    let key = intent.rescue.unwrap();
    let pending = Rescues::from([(key, recover.operation)]);
    assert_eq!(
        protected(limits(1), Some(&saved), Some(recover), &pending),
        Err(Refusal::Busy)
    );
    let tab_key = Rescue::Tab {
        hold: op(1),
        tab: recover.tab,
    };
    assert!(key.occupied(&Rescues::from([(tab_key, op(2))])));
    let mut changed = edit(&mut saved.layout.tabs[0], recover, Revision(1234)).unwrap();
    let read = |c| {
        decode_receipt(
            &serde_json::to_string(&Outcome::Changed(c)).unwrap(),
            &intent,
            recover.operation,
        )
    };
    assert_eq!(
        read(changed.clone()).unwrap(),
        Outcome::Changed(changed.clone())
    );
    changed.tab = TabId::new(9).unwrap();
    assert!(read(changed).is_err());
}

#[test]
fn park_set_receipt_must_invert_to_the_exact_ordered_reservation() {
    let (saved, recover) = parked();
    let instance = saved.layout.instance;
    let source = saved.layout.space;
    let hold = saved.layout.tabs[0].hold.unwrap();
    let second = TabId::new(9).unwrap();
    let member = |tab, rev| TabVersion {
        tab,
        revision: Revision(rev),
    };
    let request = ParkTabs {
        operation: hold.operation,
        instance,
        source,
        layout: Revision(4),
        seconds: hold.seconds,
        tabs: vec![member(second, 3), member(recover.tab, 1)],
    };
    let intent = Intent::new(instance, digest(&Action::ParkTabs(request)));
    let parked = ParkedTabs {
        instance,
        source,
        layout: Revision(6),
        hold,
        tabs: vec![member(second, 4), member(recover.tab, 2)],
    };
    let read = |p| {
        decode_receipt(
            &serde_json::to_string(&Outcome::ParkedTabs(p)).unwrap(),
            &intent,
            hold.operation,
        )
    };
    assert_eq!(
        read(parked.clone()).unwrap(),
        Outcome::ParkedTabs(parked.clone())
    );
    let invalid: &[fn(&mut ParkedTabs)] = &[
        |p| p.hold.operation = op(7),
        |p| p.hold.accepted_ms.0 += 1,
        |p| p.hold.deadline_ms = None,
        |p| {
            p.hold.seconds = None;
            p.hold.deadline_ms = None;
        },
        |p| p.layout.0 += 1,
        |p| p.source = SpaceId::new(8).unwrap(),
        |p| p.tabs.swap(0, 1),
        |p| p.tabs[1] = p.tabs[0],
        |p| p.tabs[1].revision.0 += 1,
        |p| p.tabs[1].revision.0 = 1,
    ];
    for mutate in invalid {
        let mut candidate = parked.clone();
        mutate(&mut candidate);
        assert!(read(candidate).is_err());
    }
}

#[test]
fn rename_receipt_cannot_substitute_a_creation_another_space_or_another_cut() {
    let instance = parked().0.layout.instance;
    let operation = op(12);
    let space = SpaceId::new(10).unwrap();
    let expected = Revision(9);
    let action = Action::RenameSpace {
        operation,
        instance,
        space,
        expected,
        name: "Private name".into(),
    };
    let mut intent = Intent {
        rename: Some((space, expected)),
        ..Intent::new(instance, digest(&action))
    };
    let saved = serde_json::to_string(&intent).unwrap();
    assert!(!saved.contains("Private name"));
    let receipt = RenamedSpace {
        instance,
        operation,
        space,
        revision: Revision(10),
    };
    let wire = |r| serde_json::to_string(&Outcome::RenamedSpace(r)).unwrap();
    let original = Intent::parse(&saved).unwrap();
    assert_eq!(
        decode_receipt(&wire(receipt), &original, operation).unwrap(),
        Outcome::RenamedSpace(receipt)
    );
    assert!(decode_receipt(&wire(receipt), &original, op(13)).is_err());
    assert!(
        decode_receipt(
            &wire(RenamedSpace {
                revision: expected,
                ..receipt
            }),
            &original,
            operation
        )
        .is_err()
    );
    assert!(
        decode_receipt(
            &wire(RenamedSpace {
                space: SpaceId::new(11).unwrap(),
                ..receipt
            }),
            &original,
            operation
        )
        .is_err()
    );
    let created = Outcome::CreatedSpace(CreatedSpace {
        instance,
        space,
        revision: receipt.revision,
    });
    assert!(
        decode_receipt(
            &serde_json::to_string(&created).unwrap(),
            &original,
            operation
        )
        .is_err()
    );
    intent.transfer = true;
    assert!(Intent::parse(&serde_json::to_string(&intent).unwrap()).is_err());
    intent.rename = None;
    assert!(decode_receipt(&wire(receipt), &intent, operation).is_err());
}

#[test]
fn promotion_receipts_cannot_substitute_another_tab_project_or_success() {
    let (saved, _) = parked();
    let tab = &saved.layout.tabs[0];
    let request = ScratchPromotion {
        operation: op(11),
        origin: op(12),
        target: tab.root,
        task: TaskId::new(14).unwrap(),
        tab: tab.id,
        space: saved.layout.space,
        expected: tab.revision,
        project: ProjectId::new(15).unwrap(),
        pin: [16; 32],
    };
    let intent = Intent {
        promote: true,
        ..Intent::new(
            saved.layout.instance,
            digest(&Action::PromoteScratch {
                request: Box::new(request),
                check: false,
            }),
        )
    };
    let valid = |r| {
        validate_receipt(
            &Outcome::PromotedScratch(Box::new(r)),
            &intent,
            request.operation,
        )
        .is_ok()
    };
    let receipt = PromotedScratch {
        request,
        revision: request.expected.next().unwrap(),
    };
    assert!(valid(receipt));
    assert!(!valid(PromotedScratch {
        revision: request.expected,
        ..receipt
    }));
    for wrong in [
        ScratchPromotion {
            origin: op(13),
            ..request
        },
        ScratchPromotion {
            tab: TabId::new(14).unwrap(),
            ..request
        },
        ScratchPromotion {
            project: ProjectId::new(16).unwrap(),
            ..request
        },
        ScratchPromotion {
            pin: [17; 32],
            ..request
        },
    ] {
        assert!(!valid(PromotedScratch {
            request: wrong,
            ..receipt
        }));
    }
    assert!(validate_receipt(&Outcome::Opened(tab.root), &intent, request.operation).is_err());
}

#[test]
fn transfer_receipt_binds_both_cuts_and_the_exact_reserved_action() {
    let (saved, _) = parked();
    let tab = &saved.layout.tabs[0];
    let destination = TabVersion {
        tab: TabId::new(8).unwrap(),
        revision: Revision(3),
    };
    let anchor = PaneId::new(9).unwrap();
    let request = TransferPane {
        operation: op(10),
        instance: saved.layout.instance,
        layout: Revision(5),
        source: TabVersion {
            tab: tab.id,
            revision: tab.revision,
        },
        pane: tab.root.pane,
        retire: true,
        destination: PaneDestination::Beside {
            tab: destination,
            anchor,
            side: Side::Above,
        },
    };
    let mut intent = Intent {
        transfer: true,
        ..Intent::new(request.instance, digest(&Action::TransferPane(request)))
    };
    let outcome = |r| Outcome::TransferredPane(Box::new(r));
    let receipt = request.receipt().unwrap();
    let read = |r, intent: &Intent, id| {
        decode_receipt(&serde_json::to_string(&outcome(r)).unwrap(), intent, id)
    };
    let id = request.operation;
    assert_eq!(read(receipt, &intent, id).unwrap(), outcome(receipt));
    assert!(read(receipt, &intent, op(11)).is_err());
    let wrong_instance = Intent {
        instance: Instance {
            keeper: KeeperId::new(13).unwrap(),
            ..request.instance
        },
        ..intent
    };
    assert!(read(receipt, &wrong_instance, id).is_err());
    assert!(validate_receipt(&Outcome::Opened(tab.root), &intent, id).is_err());
    let invalid: &[fn(&mut TransferredPane)] = &[
        |r| r.layout.0 += 1,
        |r| r.source.revision.0 -= 1,
        |r| r.destination.revision.0 += 1,
        |r| r.destination.tab = r.source.tab,
        |r| r.request.pane = PaneId::new(12).unwrap(),
        |r| r.request.retire = false,
        |r| {
            if let PaneDestination::Beside { side, .. } = &mut r.request.destination {
                *side = Side::Below;
            }
        },
    ];
    for mutate in invalid {
        let mut changed = receipt;
        mutate(&mut changed);
        assert!(read(changed, &intent, id).is_err());
    }
    let detached = TransferPane {
        destination: PaneDestination::New {
            tab: destination.tab,
        },
        retire: false,
        ..request
    };
    let mut fresh = detached.receipt().unwrap();
    assert!(read(fresh, &intent, id).is_err());
    intent.digest = digest(&Action::TransferPane(detached));
    assert_eq!(read(fresh, &intent, id).unwrap(), outcome(fresh));
    fresh.request.retire = true;
    intent.digest = digest(&Action::TransferPane(fresh.request));
    assert!(read(fresh, &intent, id).is_err());
}

struct Temp(PathBuf);

impl Temp {
    fn new() -> Self {
        let path = env::temp_dir().join(format!("gx-journal-{}", gentrix_local::nonce().unwrap()));
        DirBuilder::new().mode(0o700).create(&path).unwrap();
        Self(path)
    }

    fn open(&self, instance: Instance) -> admission::Storage {
        admission::open_at(self.0.clone(), instance, vec![]).unwrap()
    }
}

impl Drop for Temp {
    fn drop(&mut self) {
        fs::remove_dir_all(&self.0).unwrap();
    }
}

fn known(storage: &mut admission::Storage, instance: Instance, tx: Transaction) -> Outcome {
    let Decision::Known(answer) = transact(storage, instance, tx).unwrap() else {
        panic!("unexpected dispatch or keeper reconciliation")
    };
    answer
}

#[test]
fn terminal_evidence_is_bound_to_the_action_and_cannot_turn_partial_delivery_into_end() {
    let (mut saved, mut request) = parked();
    let tab = &saved.layout.tabs[0];
    let target = tab.root;
    let hold = tab.hold.unwrap();
    request.change = Change::End {
        hold: hold.operation,
        review: ReviewId::new(123).unwrap(),
    };
    let intent = Intent {
        retirement: retirement::Scope::from_edit(request),
        ..Intent::new(request.instance, digest(&Action::Edit(request)))
    };
    let op = request.operation;
    let mut changed = Changed {
        instance: target.instance,
        tab: tab.id,
        revision: tab.revision.next().unwrap(),
        hold: Some(hold),
        destination: None,
        closed: None,
        stops: vec![Stop {
            pane: target.pane,
            state: StopState::Unknown,
        }],
    };
    let observe = |c: &Changed, effect| {
        let mut history = retirement::History::default();
        history.observe(&saved.layout, op, c, effect).unwrap();
        history.finish()[0].effect
    };
    let partial = Outcome::Changed(changed.clone());
    let json = retirement::seal(op, &intent, &partial, Some(&saved.layout)).unwrap();
    let (reply, terminal) = retirement::read(&json, &intent, op).unwrap();
    assert_eq!(reply, partial);
    assert_eq!(
        observe(&changed, terminal),
        LaterEffect::Signal(StopState::Unknown)
    );
    changed.stops[0].state = StopState::Requested;
    changed.hold = None;
    let reply = Outcome::Changed(changed.clone());
    assert!(retirement::seal(op, &intent, &reply, Some(&saved.layout)).is_err());
    // Legacy one-member receipts are only conclusive immediately after a hold.
    assert_eq!(observe(&changed, None), LaterEffect::Ended);
    changed.revision.0 += 2;
    assert_eq!(
        observe(&changed, None),
        LaterEffect::Signal(StopState::Requested)
    );
    changed.revision.0 -= 2;
    let mut older = saved.layout.clone();
    older.tabs[0].id = TabId::new(66).unwrap();
    older.tabs[0].hold = None;
    edit(&mut saved.layout.tabs[0], request, Revision(946)).unwrap();
    let json = retirement::seal(op, &intent, &reply, Some(&saved.layout)).unwrap();
    assert!(decode_receipt(&json, &intent, hold.operation).is_err());
    assert!(decode_receipt(&json, &Intent::new(target.instance, [0; 32]), op).is_err());
    let (retry, terminal) = retirement::read(&json, &intent, op).unwrap();
    assert_eq!(retry, reply);
    let mut history = retirement::History::default();
    history.observe(&older, op, &changed, terminal).unwrap();
    assert_eq!(
        history.finish(),
        vec![LaterDecision {
            target,
            operation: op,
            effect: LaterEffect::Ended
        }]
    );
    let mut bad: serde_json::Value = serde_json::from_str(&json).unwrap();
    bad["changed"]["stops"][0]["state"] = "unknown".into();
    assert!(decode_receipt(&bad.to_string(), &intent, op).is_err());
}

#[test]
fn interrupted_lookup_refuses_an_address_reused_by_another_keeper() {
    use earlier::Lookup;
    let (mut first, _) = parked();
    let task = TaskId::new(19).unwrap();
    first.layout.tasks.push(Binding {
        task,
        run: first.layout.tabs[0].root.run,
        project: None,
    });
    let current = Instance {
        keeper: KeeperId::new(10).unwrap(),
        ..first.layout.instance
    };
    let dir = Temp::new();
    let mut storage = dir.open(current);
    let original = first.layout.tabs[0].root;
    storage.earlier.retain(first).unwrap();
    let (mut next, _) = parked();
    next.serial = Revision(3);
    next.layout.instance.keeper = KeeperId::new(11).unwrap();
    next.layout.tabs[0].root.instance = next.layout.instance;
    next.layout.tabs[0].root.run = RunId::new(12).unwrap();
    next.layout.tasks.push(Binding {
        task,
        run: next.layout.tabs[0].root.run,
        project: None,
    });
    for address in [
        Lookup::Task(task),
        Lookup::Target(RecoveryTarget::Pane(original.pane)),
    ] {
        assert!(matches!(
            storage.earlier.find(current, address, Some(&next)).unwrap(),
            Outcome::Refused(Refusal::Ambiguous)
        ));
    }
    let by_run = || Lookup::Target(RecoveryTarget::Run(original.run));
    assert!(matches!(
        storage.earlier.find(current, by_run(), Some(&next)).unwrap(),
        Outcome::RecoveryMatch { key, earlier: true, .. } if key.target == original
    ));
    storage.earlier.retain(next).unwrap();
    assert!(matches!(
        storage
            .earlier
            .find(current, Lookup::Task(task), None)
            .unwrap(),
        Outcome::Refused(Refusal::Ambiguous)
    ));
    let (mut reused, _) = parked();
    reused.serial = Revision(4);
    reused.layout.instance.keeper = KeeperId::new(13).unwrap();
    reused.layout.tabs[0].root.instance = reused.layout.instance;
    reused.layout.tabs[0].root.pane = PaneId::new(14).unwrap();
    reused.layout.tasks.push(Binding {
        task: TaskId::new(20).unwrap(),
        run: original.run,
        project: None,
    });
    assert!(matches!(
        storage
            .earlier
            .find(current, by_run(), Some(&reused))
            .unwrap(),
        Outcome::Refused(Refusal::Ambiguous)
    ));
}

#[test]
fn interrupted_receipt_requires_a_unique_published_exact_opening() {
    let (mut saved, _) = parked();
    let target = saved.layout.tabs[0].root;
    let task = TaskId::new(19).unwrap();
    saved.layout.tasks.push(Binding {
        task,
        run: target.run,
        project: None,
    });
    let current = Instance {
        keeper: KeeperId::new(10).unwrap(),
        ..target.instance
    };
    for count in 0..=2 {
        let dir = Temp::new();
        let mut store = dir.open(target.instance);
        let generation = store
            .store
            .publish(&serde_json::to_string(&saved.layout).unwrap())
            .unwrap();
        let key = InterruptedKey {
            task,
            target,
            serial: Revision(generation.serial),
        };
        let intent = serde_json::to_string(&Intent::new(target.instance, [5; 32])).unwrap();
        assert!(store.db.reserve(&op(8).to_string(), &intent).unwrap());
        for n in 0..count {
            let receipt = serde_json::to_string(&Outcome::Opened(target)).unwrap();
            assert!(
                store
                    .db
                    .decide(&op(9 + n).to_string(), &intent, &receipt)
                    .unwrap()
            );
        }
        drop(store);
        let mut store = dir.open(current);
        let before = known(&mut store, current, Transaction::Pending);
        let Outcome::Interrupted(facts) = known(&mut store, current, Transaction::Interrupted(key))
        else {
            panic!("lost interrupted placement")
        };
        assert_eq!(facts.key, key);
        assert_eq!(facts.launch_operation, (count == 1).then_some(op(9)));
        assert_eq!(facts.placement, InterruptedPlacement::Parked(op(1)));
        assert_eq!(known(&mut store, current, Transaction::Pending), before);
        assert_eq!(
            known(&mut store, current, Transaction::Inspect(op(8))),
            Outcome::Refused(Refusal::Stale)
        );
    }
}

#[test]
fn interrupted_references_reject_a_different_occupant_or_project_even_on_the_same_task() {
    use ReferenceState::*;
    use history_link::{Index, Kind};
    let (saved, _) = parked();
    let tab = &saved.layout.tabs[0];
    let task = TaskId::new(19).unwrap();
    let target = tab.root;
    let mut index = Index::default();
    let link = TaskLink {
        operation: op(3),
        task,
        target,
        project: None,
        space: saved.layout.space,
        tab: tab.id,
        tab_revision: tab.revision,
        entry: Kind::Gents,
    };
    index.remember(&link, link.entry).unwrap();
    let replaced = Target {
        occupant: Revision(2),
        ..target
    };
    assert_eq!(
        index.references(task, replaced, None),
        RecoveryReferences {
            gents: Mismatch,
            folder: Missing
        }
    );
    assert_eq!(
        index.references(task, target, ProjectId::new(2)).gents,
        Mismatch
    );
    assert_eq!(
        index
            .references(TaskId::new(20).unwrap(), target, None)
            .gents,
        Missing
    );
}

#[test]
fn immediate_exit_waits_for_its_launch_and_survives_drain_and_replacement() {
    let (mut saved, _) = parked();
    let target = saved.layout.tabs[0].root;
    let task = TaskId::new(19).unwrap();
    saved.layout.tasks.push(Binding {
        task,
        run: target.run,
        project: None,
    });
    let current = Instance {
        keeper: KeeperId::new(10).unwrap(),
        ..target.instance
    };
    let dir = Temp::new();
    let mut store = dir.open(target.instance);
    let intent = serde_json::to_string(&Intent::new(target.instance, [5; 32])).unwrap();
    let op = op(9);
    store.db.reserve(&op.to_string(), &intent).unwrap();
    let fact = RunObservation {
        target,
        code: Some(19),
        drained: false,
        workload_oom: None,
        owner_loss: None,
    };
    store.exits.record(&mut store.db, fact).unwrap();
    assert!(
        store
            .db
            .inspect(&op.to_string())
            .unwrap()
            .unwrap()
            .receipt
            .is_none()
    );
    let tx = Transaction::Publish(
        op,
        intent,
        Box::new(Outcome::Opened(target)),
        Some(saved.layout),
    );
    assert_eq!(
        known(&mut store, target.instance, tx),
        Outcome::Opened(target)
    );
    let lost = RunObservation {
        code: None,
        owner_loss: Some(OwnerLoss {
            last_contact_ms: Some(Revision(2)),
            observed_ms: Some(Revision(3)),
            owner_oom: None,
        }),
        ..fact
    };
    store.exits.record(&mut store.db, lost).unwrap();
    let done = RunObservation {
        drained: true,
        ..fact
    };
    store.exits.record(&mut store.db, done).unwrap();
    store.exits.record(&mut store.db, lost).unwrap();
    assert!(
        store
            .exits
            .record(
                &mut store.db,
                RunObservation {
                    code: Some(0),
                    ..fact
                }
            )
            .is_err()
    );
    let serial = store.head.unwrap();
    drop(store);
    let mut store = dir.open(current);
    let key = InterruptedKey {
        task,
        target,
        serial,
    };
    let Outcome::Interrupted(evidence) = known(&mut store, current, Transaction::Interrupted(key))
    else {
        panic!()
    };
    assert_eq!(evidence.observed_exit, done.exit());
    assert_eq!(
        evidence.observed_loss,
        RunObservation {
            drained: true,
            ..lost
        }
        .loss()
    );
    let switched = Target {
        occupant: Revision(2),
        ..target
    };
    assert_eq!(
        known(
            &mut store,
            current,
            Transaction::Interrupted(InterruptedKey {
                target: switched,
                ..key
            })
        ),
        Outcome::Refused(Refusal::Stale)
    );
}

#[test]
fn interrupted_file_creation_remains_unknown_without_a_keeper_or_a_layout() {
    use NativePhase::{Lookup, Reserve};
    let dir = Temp::new();
    let instance = parked().1.instance;
    let mut storage = dir.open(instance);
    let (review, identity) =
        gentrix_local::project::review(dir.0.to_string_lossy().into_owned()).unwrap();
    let id = ProjectId::new(23).unwrap();
    let saved = Project {
        id,
        root: review.root,
        identity,
    };
    let adopt = Transaction::Adopt(op(1), [1; 32], Ok(saved));
    assert!(matches!(
        known(&mut storage, instance, adopt),
        Outcome::Adopted(_)
    ));
    let file = |phase| Transaction::FileCreate(op(2), [7; 32], id, phase);
    assert!(matches!(
        transact(&mut storage, instance, file(Reserve)).unwrap(),
        Decision::Dispatch(_)
    ));
    drop(storage);
    let mut reopened = dir.open(instance);
    for tx in [file(Lookup), file(Reserve), Transaction::Inspect(op(2))] {
        assert_eq!(
            known(&mut reopened, instance, tx),
            Outcome::Refused(Refusal::Unknown)
        );
    }
    let different = Transaction::FileCreate(op(2), [8; 32], id, Lookup);
    assert_eq!(
        known(&mut reopened, instance, different),
        Outcome::Refused(Refusal::Conflict)
    );
    assert_eq!(reopened.pending.len(), 1);
    assert_eq!(reopened.db.remaining(), CAPACITY - 2);
}

#[test]
fn pending_reorder_is_never_dispatched_twice_or_reconciled() {
    use NativePhase::*;
    let dir = Temp::new();
    let instance = parked().1.instance;
    let operation = op(8);
    let binding = [11; 32];
    let native = |phase| Transaction::Native(operation, binding, phase);
    let mut storage = dir.open(instance);
    assert_eq!(
        known(&mut storage, instance, native(Lookup)),
        Outcome::Refused(Refusal::Missing)
    );
    assert_eq!(
        known(&mut storage, instance, native(Check)),
        Outcome::Unreserved {
            operation,
            instance,
        }
    );
    assert_eq!(storage.db.remaining(), CAPACITY);
    assert!(matches!(
        transact(&mut storage, instance, native(Reserve)).unwrap(),
        Decision::Dispatch(_)
    ));
    let pending = Outcome::Pending(vec![PendingOperation {
        operation,
        instance,
        same_keeper: true,
    }]);
    assert_eq!(known(&mut storage, instance, Transaction::Pending), pending);
    drop(storage);

    let mut storage = dir.open(instance);
    for tx in [
        native(Lookup),
        native(Reserve),
        Transaction::Inspect(operation),
    ] {
        assert_eq!(
            known(&mut storage, instance, tx),
            Outcome::Refused(Refusal::Unknown)
        );
    }
    for tx in [
        native(Check),
        Transaction::Native(operation, [12; 32], Lookup),
        Transaction::Native(operation, [12; 32], Reserve),
        Transaction::Reserve {
            operation,
            digest: binding,
            transfer: false,
            promote: false,
            rename: None,
            initial: false,
            check_only: false,
            project: None,
            edit: None,
        },
    ] {
        assert_eq!(
            known(&mut storage, instance, tx),
            Outcome::Refused(Refusal::Conflict)
        );
    }
    assert_eq!(storage.db.remaining(), CAPACITY - 1);
    assert_eq!(known(&mut storage, instance, Transaction::Pending), pending);
    drop(storage);

    // A matching keeper witness is itself contradictory for this operation.
    assert!(matches!(
        admission::open_at(dir.0.clone(), instance, vec![(operation, binding)]),
        Err(e) if e.kind() == io::ErrorKind::InvalidData
    ));
}

fn reordered(instance: Instance, operation: OperationId, binding: [u8; 32]) -> Outcome {
    Outcome::GentsReordered(Box::new(GentsReordered {
        instance,
        operation,
        binding,
        command_id: "fixture-op".into(),
        command_digest: format!("sha256:{}", "a".repeat(64)),
        replacements: (1..=2)
            .map(|i| GentsReplacement {
                request_id: format!("r{i}"),
                document_id: format!("bae-{i}"),
            })
            .collect(),
    }))
}

#[test]
fn reorder_decisions_survive_without_a_checkpoint_or_the_original_keeper() {
    let dir = Temp::new();
    let instance = parked().1.instance;
    let binding = [5; 32];
    let native = |id, phase| Transaction::Native(id, binding, phase);
    let mut storage = dir.open(instance);
    for (operation, outcome) in [
        (op(1), reordered(instance, op(1), binding)),
        (op(2), Outcome::Refused(Refusal::Conflict)),
    ] {
        let tx = native(operation, NativePhase::Reserve);
        let Decision::Dispatch(intent) = transact(&mut storage, instance, tx).unwrap() else {
            panic!("fresh reservation refused")
        };
        let tx = Transaction::Publish(operation, intent, Box::new(outcome), None);
        let receipt = known(&mut storage, instance, tx);
        assert_eq!(
            known(
                &mut storage,
                instance,
                native(operation, NativePhase::Reserve)
            ),
            receipt
        );
    }
    assert!(storage.snapshot().unwrap().is_none());
    drop(storage);
    let next = Instance {
        keeper: KeeperId::new(9).unwrap(),
        ..instance
    };
    let mut storage = dir.open(next);
    assert_eq!(
        known(&mut storage, next, Transaction::Pending),
        Outcome::Pending(vec![])
    );
    assert_eq!(
        known(&mut storage, next, Transaction::Inspect(op(1))),
        reordered(instance, op(1), binding)
    );
    assert_eq!(
        known(&mut storage, next, Transaction::Inspect(op(2))),
        Outcome::Refused(Refusal::Conflict)
    );
    for phase in [NativePhase::Lookup, NativePhase::Reserve] {
        assert_eq!(
            known(&mut storage, next, native(op(1), phase)),
            Outcome::Refused(Refusal::Conflict)
        );
    }
}

#[test]
fn relocation_requires_a_complete_bound_receipt_and_an_unbroken_project_history() {
    let instance = parked().1.instance;
    for case in [
        "pending",
        "mixed",
        "unbound",
        "wrong key",
        "wrong prior",
        "wrong root",
        "duplicate root",
    ] {
        let dir = Temp::new();
        let mut storage = dir.open(instance);
        let (review, identity) =
            gentrix_local::project::review(dir.0.to_string_lossy().into_owned()).unwrap();
        let project = Project {
            id: ProjectId::new(23).unwrap(),
            root: review.root,
            identity,
        };
        assert!(matches!(
            known(
                &mut storage,
                instance,
                Transaction::Adopt(op(1), [1; 32], Ok(project.clone()))
            ),
            Outcome::Adopted(_)
        ));
        let mut change = Box::new(ProjectRelocation {
            instance,
            operation: op(3),
            previous: op(1),
            project,
            root: "/moved".into(),
        });
        match case {
            "wrong key" => change.operation = op(4),
            "wrong prior" => change.previous = op(2),
            "wrong root" => change.project.root = "/substituted".into(),
            "duplicate root" => {
                let other = Project {
                    id: ProjectId::new(24).unwrap(),
                    root: change.root.clone(),
                    identity: DirectoryIdentity {
                        inode: Revision(identity.inode.0 + 1),
                        ..identity
                    },
                };
                assert!(matches!(
                    known(
                        &mut storage,
                        instance,
                        Transaction::Adopt(op(2), [2; 32], Ok(other))
                    ),
                    Outcome::Adopted(_)
                ));
            }
            _ => (),
        }
        let intent = serde_json::to_string(&Intent {
            relocation: true,
            transfer: case == "mixed",
            ..Intent::new(
                instance,
                gentrix_local::project::relocation_binding(&change),
            )
        })
        .unwrap();
        if case == "unbound" {
            change.root = "/different".into();
        }
        let key = op(3).to_string();
        if case == "pending" {
            assert!(storage.db.reserve(&key, &intent).unwrap());
        } else {
            let receipt = serde_json::to_string(&Outcome::ProjectRelocated(change)).unwrap();
            assert!(storage.db.decide(&key, &intent, &receipt).unwrap());
        }
        drop(storage);
        assert!(
            matches!(admission::open_at(dir.0.clone(), instance, vec![]), Err(e) if e.kind() == io::ErrorKind::InvalidData),
            "{case}"
        );
    }
}

#[test]
fn reopen_rejects_mixed_intents_and_unbound_or_ambiguous_native_receipts() {
    let (layout, request) = parked();
    let instance = request.instance;
    let operation = op(1);
    let binding = [7; 32];
    let native = || Intent {
        gents_reorder: true,
        ..Intent::new(instance, binding)
    };
    let mixed = Intent {
        transfer: true,
        ..native()
    };
    for (intent, receipt) in [
        (mixed, Outcome::Refused(Refusal::Conflict)),
        (native(), Outcome::Refused(Refusal::Unknown)),
        (native(), Outcome::Refused(Refusal::Stale)),
        (native(), Outcome::Opened(layout.layout.tabs[0].root)),
        (native(), reordered(instance, op(2), binding)),
        (native(), reordered(instance, operation, [8; 32])),
        (
            Intent::new(instance, binding),
            reordered(instance, operation, binding),
        ),
    ] {
        let dir = Temp::new();
        let mut storage = dir.open(instance);
        assert!(
            storage
                .db
                .decide(
                    &operation.to_string(),
                    &serde_json::to_string(&intent).unwrap(),
                    &serde_json::to_string(&receipt).unwrap(),
                )
                .unwrap()
        );
        drop(storage);
        assert!(matches!(
            admission::open_at(dir.0.clone(), instance, vec![]),
            Err(e) if e.kind() == io::ErrorKind::InvalidData
        ));
    }
}

#[test]
fn last_reservation_survives_restart_and_can_still_publish() {
    let dir = Temp::new();
    let mut db = Catalog::open(&dir.0).unwrap();
    let (mut saved, request) = parked();
    let intent = || Intent::new(request.instance, digest(&Action::Edit(request)));
    let mut rescues = Rescues::new();
    for n in 1..CAPACITY {
        assert!(db.reserve(&op(n).to_string(), "{}").unwrap());
    }
    let native = Intent {
        gents_reorder: true,
        ..intent()
    };
    assert!(matches!(
        reserve(&mut db, &mut rescues, None, request.operation, native, None).unwrap(),
        Decision::Known(Outcome::Refused(Refusal::Exhausted))
    ));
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
