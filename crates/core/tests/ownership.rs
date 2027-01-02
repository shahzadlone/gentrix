use gentrix_core::{Control, Phase, Reservation, layout};
use gentrix_protocol::*;
fn target() -> Target {
    Target {
        instance: Instance {
            keeper: KeeperId::new(5).unwrap(),
            boot: BootId::new(2).unwrap(),
        },
        pane: PaneId::new(3).unwrap(),
        occupant: Revision(1),
        run: RunId::new(4).unwrap(),
        attempt: AttemptId::new(8).unwrap(),
    }
}
fn view(n: u128) -> ViewId {
    ViewId::new(n).unwrap()
}
fn input(n: u128, seq: u64, kind: InputKind) -> Input {
    Input {
        target: target(),
        view: view(n),
        generation: Revision(1),
        sequence: Revision(seq),
        length: 1,
        kind,
    }
}

#[test]
fn only_one_racer_gets_input_and_the_reader_owns_size() {
    for (a, b) in [(1, 2), (2, 1)] {
        let mut c = Control::new(target(), Resource::Terminal);
        for v in [a, b] {
            c.attach(target(), view(v)).unwrap();
        }
        c.change(view(a), Right::Write, Revision(0), true).unwrap();
        assert_eq!(
            c.change(view(b), Right::Write, Revision(0), true),
            Err(Refusal::Stale)
        );
        assert_eq!(
            c.change(view(b), Right::Write, Revision(1), true),
            Err(Refusal::Busy)
        );
        c.change(view(b), Right::Size, Revision(0), true).unwrap();
        assert_eq!(
            c.check(view(a), Right::Size, Revision(1)),
            Err(Refusal::Denied)
        );
        assert_eq!(
            c.begin(&input(b, 1, InputKind::Bytes)),
            Err(Refusal::Denied)
        );
        let first = input(a, 1, InputKind::PasteStart);
        c.begin(&first).unwrap();
        assert_eq!(
            c.change(view(a), Right::Write, Revision(1), false),
            Err(Refusal::Busy)
        );
        c.written();
        assert_eq!(c.begin(&first), Err(Refusal::Gap));
        assert_eq!(
            c.change(view(a), Right::Write, Revision(1), false),
            Err(Refusal::Busy)
        );
        assert_eq!(
            c.begin(&input(a, 2, InputKind::Bytes)),
            Err(Refusal::Conflict)
        );
        assert_eq!(
            c.begin(&input(a, 2, InputKind::Key)),
            Err(Refusal::Conflict)
        );
        assert_eq!(
            c.begin(&input(a, 2, InputKind::Mouse)),
            Err(Refusal::Conflict)
        );
        for kind in [InputKind::PlainSubmit, InputKind::PasteSubmit] {
            assert_eq!(c.begin(&input(a, 2, kind)), Err(Refusal::Conflict));
        }
        let end = if a == 1 {
            InputKind::PasteEnd
        } else {
            InputKind::PasteSubmitEnd
        };
        c.begin(&input(a, 2, end)).unwrap();
        c.written();
        c.change(view(a), Right::Write, Revision(1), false).unwrap();
        c.change(view(b), Right::Write, Revision(2), true).unwrap();
        c.change(view(b), Right::Write, Revision(3), false).unwrap();
        c.change(view(a), Right::Write, Revision(4), true).unwrap();
        assert_eq!(c.begin(&first), Err(Refusal::Stale));
        assert_eq!(c.grants().size.owner, Some(view(b)));
    }
}
#[test]
fn disconnect_mid_fragment_and_reconnect_fences_previous_target() {
    let mut c = Control::new(target(), Resource::Terminal);
    let mut old = target();
    old.instance.keeper = KeeperId::new(10).unwrap();
    assert_eq!(c.attach(old, view(1)), Err(Refusal::Stale));
    c.attach(target(), view(1)).unwrap();
    c.change(view(1), Right::Write, Revision(0), true).unwrap();
    c.begin(&input(1, 1, InputKind::PasteStart)).unwrap();
    c.detach(view(1));
    let g = c.attach(target(), view(2)).unwrap();
    c.change(view(2), Right::Write, g.writer.generation, true)
        .unwrap();
    assert_eq!(
        c.begin(&input(1, 2, InputKind::PasteEnd)),
        Err(Refusal::Stale)
    );
    let mut incomplete = input(2, 1, InputKind::PasteSubmitEnd);
    incomplete.generation = Revision(2);
    assert_eq!(c.begin(&incomplete), Err(Refusal::Conflict));
    let mut fresh = input(2, 1, InputKind::Bytes);
    fresh.generation = Revision(2);
    for stale in [
        old,
        Target {
            occupant: Revision(3),
            ..target()
        },
        Target {
            attempt: AttemptId::new(9).unwrap(),
            ..target()
        },
    ] {
        assert_eq!(
            c.begin(&Input {
                target: stale,
                ..fresh
            }),
            Err(Refusal::Stale)
        );
    }
    c.begin(&fresh).unwrap();
}
#[test]
fn document_is_a_view_without_terminal_authority() {
    let mut c = Control::new(target(), Resource::Document);
    c.attach(target(), view(1)).unwrap();
    for name in ["view.selection", "view.focus", "view.read", "view.location"] {
        assert!(Resource::Document.supports(name));
    }
    for name in [
        "terminal.resize",
        "terminal.input",
        "terminal.key",
        "terminal.mouse",
        "terminal.paste",
        "terminal.submit",
        "terminal.maintain",
        "terminal.clear_prompt",
        "run.signal",
    ] {
        assert!(!Resource::Document.supports(name));
    }
    for right in [Right::Write, Right::Size] {
        assert_eq!(
            c.change(view(1), right, Revision(0), true),
            Err(Refusal::Unsupported)
        );
    }
    assert_eq!(
        c.begin(&input(1, 1, InputKind::Bytes)),
        Err(Refusal::Unsupported)
    );
}
#[test]
fn lost_launch_acknowledgement_cannot_be_replayed_or_cancelled() {
    let t = target();
    let mut op = Reservation::new(t.instance, [1; 32]);
    op.dispatch().unwrap();
    op.lose_receipt().unwrap();
    assert_eq!(op.retry(t.instance, [1; 32]), Ok(Phase::Unknown));
    assert_eq!(op.cancel(), Err(Refusal::Conflict));
    assert_eq!(op.dispatch(), Err(Refusal::Conflict));
    assert_eq!(op.finish(None), Err(Refusal::Conflict));
    assert_eq!(op.inspect(), Phase::Unknown);
}

#[test]
fn cancellation_has_no_authority_after_dispatch() {
    let t = target();
    for cancel_first in [true, false] {
        let mut op = Reservation::new(t.instance, [1; 32]);
        if cancel_first {
            op.cancel().unwrap();
            assert_eq!(op.dispatch(), Err(Refusal::Cancelled));
        } else {
            op.dispatch().unwrap();
            assert_eq!(op.cancel(), Err(Refusal::Conflict));
            op.finish(Some(t)).unwrap();
        }
        let expected = if cancel_first {
            Phase::Cancelled
        } else {
            Phase::Opened(t)
        };
        assert_eq!(op.retry(t.instance, [1; 32]), Ok(expected));
        assert_eq!(op.retry(t.instance, [2; 32]), Err(Refusal::Conflict));
        assert_eq!(op.finish(None), Err(Refusal::Conflict));
        assert_eq!(op.inspect(), expected);
    }
}

fn move_selection(count: u128) -> (Layout, MoveTabs) {
    let instance = target().instance;
    let source = SpaceId::new(1).unwrap();
    let destination = SpaceId::new(2).unwrap();
    let mut desk = Layout {
        instance,
        space: source,
        spaces: vec![Space {
            id: destination,
            name: "Work".into(),
        }],
        renames: None,
        revision: Revision(1),
        tabs: Vec::new(),
        retired: None,
        closed: Vec::new(),
        tasks: Vec::new(),
    };
    for n in 1..=count {
        desk.tabs.push(Tab {
            id: TabId::new(n).unwrap(),
            space: None,
            revision: Revision(n as u64),
            root: Target {
                pane: PaneId::new(n).unwrap(),
                run: RunId::new(n).unwrap(),
                ..target()
            },
            splits: Vec::new(),
            hold: None,
            end: None,
        });
        desk.revision.0 += n as u64;
    }
    let request = MoveTabs {
        operation: OperationId::new(1).unwrap(),
        instance,
        source,
        destination,
        layout: desk.revision,
        tabs: desk
            .tabs
            .iter()
            .rev()
            .map(|t| TabVersion {
                tab: t.id,
                revision: t.revision,
            })
            .collect(),
    };
    (desk, request)
}

#[test]
fn space_name_edits_conserve_the_layout_counter_without_touching_tab_versions() {
    let (mut desk, request) = move_selection(2);
    let rename = |desk: &mut Layout| {
        layout::rename_space(
            desk,
            request.operation,
            request.destination,
            desk.revision,
            "Research".into(),
        )
    };
    let tabs = desk.tabs.clone();
    let receipt = rename(&mut desk).unwrap();
    assert_eq!(desk.tabs, tabs);
    assert_eq!(receipt.revision, request.layout.next().unwrap());
    assert_eq!(layout::validate(&desk), Ok(()));
    for bad in [
        None,
        Some(Revision(0)),
        Some(Revision(2)),
        Some(Revision(u64::MAX)),
    ] {
        desk.renames = bad;
        assert_eq!(layout::validate(&desk), Err(Refusal::Invalid));
    }
    desk.spaces[0].name = "Other".into();
    desk.renames = Some(Revision(1));
    desk.revision = Revision(u64::MAX);
    let before = desk.clone();
    assert_eq!(rename(&mut desk), Err(Refusal::Exhausted));
    assert_eq!(desk, before);
}

fn transfer_selection() -> (Layout, TransferPane) {
    let (mut desk, selection) = move_selection(2);
    for tab in &mut desk.tabs {
        tab.space = Some(selection.destination);
    }
    for (index, anchor, pane) in [(0, 1, 3), (0, 1, 4), (0, 4, 5), (1, 2, 6)] {
        let tab = &mut desk.tabs[index];
        tab.splits.push(Branch {
            anchor: PaneId::new(anchor).unwrap(),
            side: Side::Right,
            target: Target {
                pane: PaneId::new(pane).unwrap(),
                run: RunId::new(pane).unwrap(),
                ..target()
            },
            fork: None,
        });
        tab.revision.0 += 1;
        desk.revision.0 += 1;
    }
    desk.tasks = (1..=6)
        .map(|n| Binding {
            task: TaskId::new(n).unwrap(),
            run: RunId::new(n).unwrap(),
            project: ProjectId::new(1),
        })
        .collect();
    let version = |tab: &Tab| TabVersion {
        tab: tab.id,
        revision: tab.revision,
    };
    let request = TransferPane {
        instance: desk.instance,
        operation: selection.operation,
        layout: desk.revision,
        source: version(&desk.tabs[0]),
        pane: desk.tabs[0].root.pane,
        retire: false,
        destination: PaneDestination::Beside {
            tab: version(&desk.tabs[1]),
            anchor: desk.tabs[1].splits[0].target.pane,
            side: Side::Above,
        },
    };
    (desk, request)
}

#[test]
fn close_promotes_the_sibling_without_reusing_a_task_or_removal() {
    let (mut desk, source) = transfer_selection();
    let before = desk.clone();
    let request = Edit {
        instance: desk.instance,
        operation: source.operation,
        tab: source.source.tab,
        expected: source.source.revision,
        change: Change::Close {
            pane: source.pane,
            review: ReviewId::new(1).unwrap(),
        },
    };
    desk.revision = Revision(u64::MAX);
    assert_eq!(
        layout::close_pane(&mut desk, request, 42),
        Err(Refusal::Exhausted)
    );
    desk.revision = before.revision;
    assert_eq!(desk, before);
    let receipt = layout::close_pane(&mut desk, request, 42).unwrap();
    assert_eq!(receipt.closed, Some(source.pane));
    assert_eq!(desk.tabs[0].root, before.tabs[0].splits[1].target);
    assert_eq!(desk.tabs[0].splits[0].anchor, desk.tabs[0].root.pane);
    assert_eq!(desk.tabs[0].splits[1].fork, Some(Revision(4)));
    assert_eq!(desk.tabs[1], before.tabs[1]);
    assert_eq!(desk.tasks, before.tasks);
    assert_eq!(desk.closed[0].target, before.tabs[0].root);
    assert_eq!(desk.closed[0].exit, 42);
    layout::validate(&desk).unwrap();
    let good = desk.clone();
    assert_eq!(
        layout::close_pane(&mut desk, request, 42),
        Err(Refusal::Stale)
    );
    assert_eq!(desk, good);
    desk.closed[0].target = desk.tabs[0].root;
    assert_eq!(layout::validate(&desk), Err(Refusal::Invalid));
    desk = good.clone();
    desk.closed[0].revision = receipt.revision.next().unwrap();
    assert_eq!(layout::validate(&desk), Err(Refusal::Invalid));
    desk = good;
    desk.tasks.remove(0);
    assert_eq!(layout::validate(&desk), Err(Refusal::Invalid));
}

#[test]
fn group_placement_preserves_the_promoted_fork_and_rejects_ambiguous_identities() {
    let (mut desk, selection) = transfer_selection();
    let original = desk.tabs[0].clone();
    let place = |fork, side| Arrangement::PlaceGroup {
        pane: selection.pane,
        fork: Revision(fork),
        side,
    };
    // The root is already left of the last group. Its parent is recorded
    // as a right split, with the source on the anchor side.
    for (action, reason) in [
        (place(4, Side::Left), Refusal::Invalid),
        (place(2, Side::Right), Refusal::Invalid),
        (place(0, Side::Below), Refusal::Invalid),
        (place(9, Side::Left), Refusal::Stale),
    ] {
        assert_eq!(
            layout::arrange(&mut desk.tabs[0], original.revision, action),
            Err(reason)
        );
        assert_eq!(desk.tabs[0], original);
    }
    layout::arrange(&mut desk.tabs[0], original.revision, place(4, Side::Above)).unwrap();
    desk.revision.0 += 1;
    layout::validate(&desk).unwrap();
    let promoted = original.splits[1].target;
    let tab = &desk.tabs[0];
    assert_eq!(tab.root, promoted);
    assert_eq!(
        tab.splits,
        [
            Branch {
                anchor: promoted.pane,
                fork: Some(Revision(2)),
                ..original.splits[0]
            },
            Branch {
                anchor: promoted.pane,
                side: Side::Above,
                fork: Some(Revision(5)),
                target: original.root
            },
            Branch {
                fork: Some(Revision(4)),
                ..original.splits[2]
            },
        ]
    );
    for bad in [
        None,
        Some(Revision(1)),
        Some(Revision(2)),
        Some(Revision(6)),
    ] {
        desk.tabs[0].splits[2].fork = bad;
        assert_eq!(layout::validate(&desk), Err(Refusal::Invalid));
    }
}

#[test]
fn transfer_promotes_a_whole_subtree_and_preserves_surviving_forks() {
    let (mut desk, request) = transfer_selection();
    let before = desk.clone();
    let moved = layout::transfer_pane(&mut desk, request).unwrap();
    let promoted = before.tabs[0].splits[1].target;
    let source = &desk.tabs[0];
    assert_eq!(source.root, promoted);
    assert_eq!(
        source.splits,
        [
            Branch {
                anchor: promoted.pane,
                fork: Some(Revision(2)),
                ..before.tabs[0].splits[0]
            },
            Branch {
                fork: Some(Revision(4)),
                ..before.tabs[0].splits[2]
            },
        ]
    );
    assert_eq!(
        desk.tabs[1].splits,
        [
            Branch {
                fork: Some(Revision(2)),
                ..before.tabs[1].splits[0]
            },
            Branch {
                anchor: before.tabs[1].splits[0].target.pane,
                side: Side::Above,
                target: before.tabs[0].root,
                fork: Some(Revision(4)),
            },
        ]
    );
    assert_eq!(source.revision, Revision(5));
    assert_eq!(desk.tabs[1].revision, Revision(4));
    assert_eq!(desk.revision, Revision(before.revision.0 + 2));
    assert_eq!(moved.layout, desk.revision);
    assert_eq!(desk.tasks, before.tasks);
    assert_eq!(desk.retired, Some(Vec::new()));
    layout::validate(&desk).unwrap();
}

#[test]
fn transfer_retirement_keeps_the_revision_and_permanently_reserves_the_id() {
    let (mut desk, request) = transfer_selection();
    let tab = TabId::new(3).unwrap();
    let detach = TransferPane {
        destination: PaneDestination::New { tab },
        ..request
    };
    let original = desk.tabs[0].root;
    let first = layout::transfer_pane(&mut desk, detach).unwrap();
    let new = &desk.tabs[2];
    assert_eq!(new.root, original);
    assert_eq!(new.revision, Revision(1));
    assert_eq!(new.space, desk.tabs[0].space);
    assert_eq!(desk.retired, Some(Vec::new()));
    layout::validate(&desk).unwrap();

    let merge = TransferPane {
        operation: OperationId::new(2).unwrap(),
        source: first.destination,
        layout: first.layout,
        retire: true,
        ..request
    };
    let before = desk.clone();
    for invalid in [
        TransferPane {
            retire: false,
            ..merge
        },
        TransferPane {
            destination: PaneDestination::New {
                tab: TabId::new(4).unwrap(),
            },
            ..merge
        },
    ] {
        assert!(layout::transfer_pane(&mut desk, invalid).is_err());
        assert_eq!(desk, before);
    }
    let second = layout::transfer_pane(&mut desk, merge).unwrap();
    assert_eq!(desk.tabs.len(), 2);
    assert_eq!(desk.tabs[1].splits.last().unwrap().target, original);
    assert_eq!(second.source.revision, Revision(2));
    assert_eq!(desk.retired, Some(vec![second.source]));
    assert_eq!(desk.revision, Revision(first.layout.0 + 2));
    layout::validate(&desk).unwrap();

    let before = desk.clone();
    let reuse = TransferPane {
        operation: OperationId::new(3).unwrap(),
        layout: second.layout,
        source: second.destination,
        ..detach
    };
    assert_eq!(
        layout::transfer_pane(&mut desk, reuse),
        Err(Refusal::Conflict)
    );
    assert_eq!(desk, before);
    desk.retired = None;
    assert_eq!(layout::validate(&desk), Err(Refusal::Invalid));
    desk.retired = Some(vec![TabVersion {
        tab: desk.tabs[0].id,
        ..second.source
    }]);
    assert_eq!(layout::validate(&desk), Err(Refusal::Invalid));
    desk.retired = Some(vec![second.source, second.source]);
    desk.revision.0 += second.source.revision.0;
    assert_eq!(layout::validate(&desk), Err(Refusal::Invalid));
    desk.retired = Some(vec![TabVersion {
        revision: Revision(1),
        ..second.source
    }]);
    desk.revision = Revision(second.layout.0 - 1);
    assert_eq!(layout::validate(&desk), Err(Refusal::Invalid));
}

#[test]
fn transfer_retirement_cannot_overrun_the_keeper_history() {
    let (mut desk, request) = transfer_selection();
    let first = layout::transfer_pane(
        &mut desk,
        TransferPane {
            destination: PaneDestination::New {
                tab: TabId::new(3).unwrap(),
            },
            ..request
        },
    )
    .unwrap();
    let retired = |n| TabVersion {
        tab: TabId::new(4 + n as u128).unwrap(),
        revision: Revision(2),
    };
    desk.retired = Some((0..layout::MAX_OPERATIONS).map(retired).collect());
    desk.revision.0 += 2 * layout::MAX_OPERATIONS as u64;
    layout::validate(&desk).unwrap();
    let before = desk.clone();
    let merge = TransferPane {
        operation: OperationId::new(2).unwrap(),
        layout: desk.revision,
        source: first.destination,
        retire: true,
        ..request
    };
    assert_eq!(
        layout::transfer_pane(&mut desk, merge),
        Err(Refusal::Exhausted)
    );
    assert_eq!(desk, before);
    desk.retired
        .as_mut()
        .unwrap()
        .push(retired(layout::MAX_OPERATIONS));
    desk.revision.0 += 2;
    assert_eq!(layout::validate(&desk), Err(Refusal::Invalid));
}

#[test]
fn transfer_checks_both_live_ends_and_the_entire_counter_before_writing() {
    let (mut desk, request) = transfer_selection();
    let PaneDestination::Beside { tab, anchor, side } = request.destination else {
        unreachable!()
    };
    let refused = |desk: &mut Layout, request, reason| {
        let before = desk.clone();
        assert_eq!(layout::transfer_pane(desk, request), Err(reason));
        assert_eq!(*desk, before);
    };
    for stale in [
        TransferPane {
            layout: Revision(1),
            ..request
        },
        TransferPane {
            source: TabVersion {
                revision: Revision(1),
                ..request.source
            },
            ..request
        },
        TransferPane {
            pane: desk.tabs[1].root.pane,
            ..request
        },
        TransferPane {
            destination: PaneDestination::Beside {
                tab: TabVersion {
                    revision: Revision(1),
                    ..tab
                },
                anchor,
                side,
            },
            ..request
        },
        TransferPane {
            destination: PaneDestination::Beside {
                tab,
                anchor: PaneId::new(3).unwrap(),
                side,
            },
            ..request
        },
    ] {
        refused(&mut desk, stale, Refusal::Stale);
    }
    let mut bad = request;
    bad.retire = true;
    refused(&mut desk, bad, Refusal::Conflict);
    bad.retire = false;
    bad.destination = PaneDestination::New { tab: tab.tab };
    refused(&mut desk, bad, Refusal::Conflict);
    for index in 0..2 {
        desk.tabs[index].hold = Some(Hold {
            operation: request.operation,
            accepted_ms: Revision(1),
            seconds: None,
            deadline_ms: None,
        });
        refused(&mut desk, request, Refusal::Conflict);
        desk.tabs[index].hold = None;
        desk.tabs[index].end = Some(request.operation);
        refused(&mut desk, request, Refusal::Exited);
        desk.tabs[index].end = None;
    }
    desk.tabs[1].space = None;
    refused(&mut desk, request, Refusal::Conflict);
    desk.tabs[1].space = desk.tabs[0].space;
    for i in [1, 5] {
        desk.tasks[i].project = None;
    }
    refused(&mut desk, request, Refusal::Conflict);
    desk.tasks[5].project = desk.tasks[0].project;
    refused(&mut desk, request, Refusal::Conflict);
    desk.tasks[1].project = desk.tasks[0].project;

    let mut overflow = request;
    desk.tabs[0].revision.0 += u64::MAX - 1 - desk.revision.0;
    desk.revision = Revision(u64::MAX - 1);
    overflow.layout = desk.revision;
    overflow.source.revision = desk.tabs[0].revision;
    layout::validate(&desk).unwrap();
    refused(&mut desk, overflow, Refusal::Exhausted);
}

#[test]
fn a_full_desk_moves_in_request_order_without_reordering_the_layout() {
    let (mut desk, request) = move_selection(128);
    let mut expected = desk.clone();
    expected.revision.0 += 128;
    for tab in &mut expected.tabs {
        tab.space = Some(request.destination);
        tab.revision.0 += 1;
    }
    let moved = layout::move_tabs(&mut desk, request).unwrap();
    assert_eq!(desk, expected);
    layout::validate(&desk).unwrap();
    assert_eq!(moved.layout, desk.revision);
    assert!(
        moved
            .tabs
            .iter()
            .copied()
            .eq(desk.tabs.iter().rev().map(|tab| TabVersion {
                tab: tab.id,
                revision: tab.revision,
            }))
    );
}

#[test]
fn the_last_member_or_the_total_revision_can_refuse_the_entire_move() {
    let (mut desk, mut request) = move_selection(2);
    let refused = |desk: &mut Layout, request: &MoveTabs, reason| {
        let before = desk.clone();
        assert_eq!(layout::move_tabs(desk, request.clone()), Err(reason));
        assert_eq!(*desk, before);
    };
    request.tabs[1] = request.tabs[0];
    refused(&mut desk, &request, Refusal::Invalid);
    request.tabs[1].tab = desk.tabs[0].id;
    refused(&mut desk, &request, Refusal::Stale);
    request.tabs[1].revision = desk.tabs[0].revision;
    desk.tabs[0].space = Some(request.destination);
    refused(&mut desk, &request, Refusal::Stale);
    desk.tabs[0].space = None;
    desk.tabs[0].end = Some(request.operation);
    refused(&mut desk, &request, Refusal::Exited);
    desk.tabs[0].end = None;
    desk.tabs[0].hold = Some(Hold {
        operation: request.operation,
        accepted_ms: Revision(1),
        seconds: None,
        deadline_ms: None,
    });
    refused(&mut desk, &request, Refusal::Conflict);
    desk.tabs[0].hold = None;

    // Both tab increments fit and one layout increment would fit, but two do not.
    desk.tabs[0].revision = Revision(u64::MAX - 4);
    request.tabs[1].revision = desk.tabs[0].revision;
    desk.revision = Revision(u64::MAX - 1);
    request.layout = desk.revision;
    layout::validate(&desk).unwrap();
    refused(&mut desk, &request, Refusal::Exhausted);
}

fn park_selection(count: u128) -> (Layout, ParkTabs) {
    let (desk, request) = move_selection(count);
    (
        desk,
        ParkTabs {
            operation: request.operation,
            instance: request.instance,
            source: request.source,
            layout: request.layout,
            tabs: request.tabs,
            seconds: Some(layout::MAX_SECONDS),
        },
    )
}

#[test]
fn park_group_shares_one_clock_cut_and_preserves_selection_order() {
    let (mut desk, mut request) = park_selection(3);
    request.tabs.truncate(2);
    let mut expected = desk.clone();
    let now = Revision(u64::MAX - u64::from(layout::MAX_SECONDS) * 1000);
    let hold = Hold {
        operation: request.operation,
        accepted_ms: now,
        seconds: request.seconds,
        deadline_ms: Some(Revision(u64::MAX)),
    };
    expected.revision.0 += 2;
    for tab in &mut expected.tabs[1..] {
        tab.revision.0 += 1;
        tab.hold = Some(hold);
    }
    let parked = layout::park_tabs(&mut desk, request, now).unwrap();
    assert_eq!(desk, expected);
    layout::validate(&desk).unwrap();
    assert_eq!(parked.hold, hold);
    assert_eq!(parked.layout, desk.revision);
    assert!(
        parked
            .tabs
            .iter()
            .copied()
            .eq(desk.tabs[1..].iter().rev().map(|tab| TabVersion {
                tab: tab.id,
                revision: tab.revision,
            }))
    );
}

#[test]
fn park_group_rejects_the_last_invalid_member_before_reservation_and_at_commit() {
    let (mut desk, mut request) = park_selection(2);
    let refused = |desk: &mut Layout, request: &ParkTabs, reason| {
        let before = desk.clone();
        assert_eq!(layout::check_park_tabs(desk, request).err(), Some(reason));
        assert_eq!(
            layout::park_tabs(desk, request.clone(), Revision(1)),
            Err(reason)
        );
        assert_eq!(*desk, before);
    };
    request.tabs[1] = request.tabs[0];
    refused(&mut desk, &request, Refusal::Invalid);
    request.tabs[1].tab = desk.tabs[0].id;
    refused(&mut desk, &request, Refusal::Stale);
    request.tabs[1].revision = desk.tabs[0].revision;
    desk.tabs[0].space = Some(desk.spaces[0].id);
    refused(&mut desk, &request, Refusal::Stale);
    desk.tabs[0].space = None;
    desk.tabs[0].end = Some(request.operation);
    refused(&mut desk, &request, Refusal::Exited);
    desk.tabs[0].end = None;
    desk.tabs[0].hold = Some(Hold {
        operation: request.operation,
        accepted_ms: Revision(1),
        seconds: None,
        deadline_ms: None,
    });
    refused(&mut desk, &request, Refusal::Conflict);
    desk.tabs[0].hold = None;
    desk.tabs[0].revision = Revision(u64::MAX);
    request.tabs[1].revision = desk.tabs[0].revision;
    refused(&mut desk, &request, Refusal::Exhausted);

    desk.tabs[0].revision = Revision(u64::MAX - 4);
    request.tabs[1].revision = desk.tabs[0].revision;
    desk.revision = Revision(u64::MAX - 1);
    request.layout = desk.revision;
    layout::validate(&desk).unwrap();
    refused(&mut desk, &request, Refusal::Exhausted);
}

#[test]
fn park_group_rejects_invalid_or_overflowing_deadlines_without_partial_holds() {
    let (mut desk, mut request) = park_selection(2);
    let before = desk.clone();
    let now = Revision(u64::MAX);
    for seconds in [0, layout::MAX_SECONDS + 1] {
        request.seconds = Some(seconds);
        assert_eq!(
            layout::check_park_tabs(&desk, &request).err(),
            Some(Refusal::Invalid)
        );
        assert_eq!(
            layout::park_tabs(&mut desk, request.clone(), now),
            Err(Refusal::Invalid)
        );
    }
    request.seconds = Some(1);
    assert_eq!(
        layout::park_tabs(&mut desk, request.clone(), now),
        Err(Refusal::Exhausted)
    );
    assert_eq!(desk, before);
    request.seconds = None;
    let parked = layout::park_tabs(&mut desk, request, now).unwrap();
    assert_eq!(parked.hold.accepted_ms, now);
    assert_eq!(parked.hold.deadline_ms, None);
    layout::validate(&desk).unwrap();
}
