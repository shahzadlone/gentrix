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
        c.begin(&input(a, 2, InputKind::PasteEnd)).unwrap();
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
        revision: Revision(1),
        tabs: Vec::new(),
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
