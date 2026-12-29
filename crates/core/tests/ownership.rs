use gentrix_core::{Control, Phase, Reservation};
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
