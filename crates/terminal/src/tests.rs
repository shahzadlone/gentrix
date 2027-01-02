use super::*;

#[test]
fn split_utf8_and_queries_stay_with_their_owner() -> io::Result<()> {
    let mut vt = Terminal::new(12, 2)?;
    let mut other = Terminal::new(12, 2)?;
    vt.feed(b"a\xe7\x95")?;
    assert_eq!(vt.capture()?, "a\n");
    vt.feed(b"\x8c\x1b[?2026")?;
    assert!(!vt.synchronized()?);
    vt.feed(b"h\x1b[6")?;
    assert!(vt.synchronized()?);
    other.feed(b"\x1b[6n")?;
    assert_eq!(other.take_replies(), b"\x1b[1;1R");
    assert!(vt.take_replies().is_empty());
    vt.feed(b"n\x1b[?2026")?;
    assert!(vt.synchronized()?);
    assert_eq!(vt.take_replies(), b"\x1b[1;4R");
    vt.feed(b"l\x1b[5n")?;
    assert!(!vt.synchronized()?);
    assert_eq!(vt.capture()?, "a界\n");
    assert_eq!(vt.take_replies(), b"\x1b[0n");
    assert!(vt.take_replies().is_empty());
    Ok(())
}

#[test]
fn bells_are_parser_effects_not_osc_terminators_or_repaint_commands() -> io::Result<()> {
    let mut vt = Terminal::new(20, 3)?;
    for &byte in b"\x1b]0;one\x07\x1b]133;A\x07\x1b]7501;state=idle\x07\x1b]8;;https://example.org\x07link\x1b]8;;\x07" {
        vt.feed(&[byte])?;
    }
    assert_eq!(vt.bells(), 0);
    vt.feed(b"\x07\x07\x1b[?1049h\x1b[?2026h\x07")?;
    assert!(vt.synchronized()? && vt.modes()?.alternate);
    assert_eq!(vt.bells(), 3);
    vt.feed(b"\x1b[?2026l\x1b[?1049l")?;
    assert_eq!(vt.capture()?, "link\n\n");
    vt.resize(24, 6)?;
    vt.clear_view()?;
    vt.purge_history()?;
    vt.feed(b"\x1bc")?;
    vt.reset()?;
    assert_eq!(vt.bells(), 3);
    vt.feed(b"\x07\x1b[5n")?;
    assert_eq!(vt.take_replies(), b"\x1b[0n");
    assert_eq!(vt.bells(), 4);
    Ok(())
}

#[test]
fn program_reports_are_scoped_replaced_and_never_read_back() -> io::Result<()> {
    use gentrix_protocol::{ReportedNeed, ReportedState};
    let mut vt = Terminal::new(20, 3)?;
    let other = Terminal::new(20, 3)?;
    for &byte in b"\x1b]7501;state=idle:app=build\x07\x1b]7501;state=blocked:kind=auth:kind=question:id=a/b/c:progress=0:title=UmV2aWV3IGJ1aWxk:msg=UHJpdmF0ZTogPHllcz7igaY=\x1b\\" {
        vt.feed(&[byte])?;
    }
    assert!(vt.take_replies().is_empty());
    assert!(other.reports().0.is_empty());
    assert_eq!(other.blocked_reports(), (0, None, false));
    assert!(matches!(vt.blocked_reports(), (1, Some(_), false)));
    assert_eq!(vt.capture()?, "\n\n");
    let (records, evicted) = vt.reports();
    assert!(!evicted);
    let [child, root] = records.as_slice() else {
        panic!("missing report")
    };
    assert_eq!(root.state, ReportedState::Idle);
    assert_eq!(child.state, ReportedState::Blocked);
    assert_eq!(child.kind, Some(ReportedNeed::Question));
    assert_eq!(child.progress, Some(0));
    assert_eq!(child.title, "Review build");
    assert_eq!(child.message, "Private: <yes>�");
    assert_eq!(child.app.as_deref(), Some("build"));
    assert_eq!(child.inherited_from.as_deref(), Some(""));
    vt.feed(b"\x1b]7501;?\x07\x1b[5n")?;
    assert_eq!(vt.take_replies(), b"\x1b]7501;?:states=idle,working,done,blocked,error:kinds=permission,question,auth\x07\x1b[0n");
    vt.feed(b"\x1b]7501;state=working:id=a:app=lint\x07")?;
    let records = vt.reports().0;
    assert_eq!(records[1].app.as_deref(), Some("lint"));
    assert_eq!(records[1].inherited_from.as_deref(), Some("a"));
    vt.feed(b"\x1b]7501;state=working:id=a/b/c:progress=101:kind=auth\x07")?;
    let records = vt.reports().0;
    let child = &records[0];
    assert_eq!(child.state, ReportedState::Working);
    assert_eq!(vt.blocked_reports(), (0, None, false));
    assert_eq!((child.progress, child.kind), (None, None));
    assert!(child.message.is_empty() && child.title.is_empty());
    vt.feed(b"\x1b]7501;state=done:id=ab\x07\x1b]7501;state=clear:id=a\x07")?;
    let records = vt.reports().0;
    assert_eq!(
        records.iter().map(|r| r.id.as_str()).collect::<Vec<_>>(),
        ["ab", ""]
    );
    vt.feed(b"\x1b]7501;state=clear\x07")?;
    assert!(vt.reports().0.is_empty());
    Ok(())
}

#[test]
fn program_reports_drop_invalid_updates_and_transients_not_final_results() -> io::Result<()> {
    let mut vt = Terminal::new(20, 3)?;
    vt.feed(b"\x1b]7501;state=error:msg=dGVzdA\x07")?;
    for invalid in [
        "state=future",
        "state=clear:id=a//b",
        "state=clear:msg=Tm8Jd2F5",
        "state=done:msg=//8=",
        "state=done:title=Y==",
        "state=idle:app=012345678901234567890123456789012",
    ] {
        vt.feed(format!("\x1b]7501;{invalid}\x07").as_bytes())?;
        assert_eq!(vt.reports().0[0].message, "test", "{invalid}");
    }
    vt.feed(b"\x1b]7501;state=done:id=result\x07\x1b]7501;state=working:id=w\x07\x1b]7501;state=blocked:id=b\x07\x1b]7501;state=idle:id=i\x07")?;
    vt.feed(b"\x1b[?1049h\x1b[!p\x1b[?1049l")?;
    assert_eq!(vt.reports().0.len(), 5);
    vt.feed(b"offset\x1b]133;A\x07")?;
    assert_eq!(
        vt.reports()
            .0
            .iter()
            .map(|r| r.id.clone())
            .collect::<Vec<_>>(),
        ["result", ""]
    );
    vt.feed(b"\x1b]7501;state=blocked:id=asking\x07")?;
    vt.end_reports();
    vt.feed(b"\x1b]7501;state=working:id=late\x07\x1b]7501;state=done:id=final\x07")?;
    let records = vt.reports().0;
    assert_eq!(
        records.iter().map(|r| r.id.as_str()).collect::<Vec<_>>(),
        ["final", "result", ""]
    );
    vt.feed(b"\x1bc")?;
    assert!(vt.reports().0.is_empty());
    Ok(())
}

#[test]
fn program_reports_bound_retention_by_last_update_and_surface_loss() -> io::Result<()> {
    let mut vt = Terminal::new(20, 3)?;
    for id in (0..64).chain([0, 64]) {
        vt.feed(format!("\x1b]7501;state=done:id={id}\x07").as_bytes())?;
    }
    let (records, lost) = vt.reports();
    assert!(lost);
    assert_eq!(records.len(), 64);
    assert_eq!(vt.blocked_reports(), (0, None, true));
    assert_eq!(records[0].id, "64");
    assert_eq!(records[1].id, "0");
    assert!(!records.iter().any(|r| r.id == "1"));
    vt.feed(b"\x1b]7501;state=clear:id=0\x07")?;
    assert!(vt.reports().1);
    vt.feed(b"\x1b]7501;state=clear\x07")?;
    assert_eq!(vt.reports(), (vec![], false));
    assert_eq!(vt.blocked_reports(), (0, None, false));
    vt.feed(b"\x1b]7501;state=idle\x07")?;
    vt.reset()?;
    assert!(vt.reports().0.is_empty());
    Ok(())
}

#[test]
fn program_reports_live_footer_never_promotes_a_soft_wrap_or_scrollback() -> io::Result<()> {
    let mut vt = Terminal::new(8, 3)?;
    vt.feed(b"first\r\n12345678footer")?;
    assert!(vt.live_footer(3)?.is_none());
    vt.feed(b"\r\n\r\n")?;
    assert!(vt.live_footer(3)?.is_none());
    vt.feed(b"\x1b[2J\x1b[Hfooter")?;
    assert!(vt.live_footer(2)?.is_none());
    let (y, line) = vt.live_footer(3)?.unwrap();
    assert_eq!((y, line.trim_end()), (0, "footer"));
    vt.feed(b"\x1b[?1049h\x1b[Hother")?;
    assert_eq!(vt.live_footer(3)?.unwrap().1.trim_end(), "other");
    vt.feed(b"\x1b[?1049l")?;
    assert_eq!(vt.live_footer(3)?.unwrap().1.trim_end(), "footer");
    Ok(())
}

fn observed_steps(vt: &Terminal) -> Vec<(u64, Option<u64>, gentrix_protocol::ReportChange)> {
    vt.report_timeline()
        .0
        .into_iter()
        .map(|s| (s.sequence.0, s.turn.map(|t| t.0), s.change))
        .collect()
}

#[test]
fn program_reports_timeline_coalesces_states_and_pairs_only_observed_turns() -> io::Result<()> {
    use gentrix_protocol::{ReportChange::*, ReportedNeed};
    let mut vt = Terminal::new(20, 3)?;
    vt.feed(b"\x1b]7501;state=idle\x07\x1b]7501;state=done\x07")?;
    for &byte in b"\x1b]7501;state=working:progress=0\x07\x1b]7501;state=working:progress=100\x07" {
        vt.feed(&[byte])?;
    }
    assert_eq!(vt.reports().0[0].progress, Some(100));
    vt.feed(b"\x1b]7501;state=blocked:kind=auth\x07\x1b]7501;state=blocked:kind=permission\x07")?;
    let (steps, lost) = vt.report_timeline();
    assert!(!lost);
    assert_eq!(steps[0].kind, Some(ReportedNeed::Auth));
    assert_eq!(steps[1].progress, Some(0));
    assert_eq!(vt.reports().0[0].kind, Some(ReportedNeed::Permission));
    vt.feed(b"\x1b]7501;state=idle\x07\x1b]7501;state=working\x07")?;
    vt.feed(b"\x1b]7501;state=done\x07\x1b]7501;state=done\x07\x1b]7501;state=error\x07")?;
    vt.feed(b"\x1b]7501;state=blocked\x07\x1b]7501;state=error\x07")?;
    assert_eq!(
        observed_steps(&vt),
        [
            (10, Some(9), Error),
            (9, Some(9), Blocked),
            (8, None, Error),
            (7, Some(3), Done),
            (6, Some(3), Working),
            (5, Some(3), Idle),
            (4, Some(3), Blocked),
            (3, Some(3), Working),
            (2, None, Done),
            (1, None, Idle),
        ]
    );
    Ok(())
}

#[test]
fn program_reports_timeline_releases_without_inferring_outcomes() -> io::Result<()> {
    use gentrix_protocol::ReportChange::*;
    let mut vt = Terminal::new(20, 3)?;
    vt.feed(b"\x1b]133;A\x07\x1b]7501;state=clear\x07")?;
    vt.release_foreground_reports();
    vt.feed(b"\x1b]7501;state=working:app=one\x07\x1b]7501;state=working\x07")?;
    vt.feed(b"\x1b]7501;state=done:app=two\x07\x1b]7501;state=working:app=two\x07")?;
    vt.feed(b"\x1b]7501;state=done:id=final\x07\x1b]7501;state=idle:id=helper\x07")?;
    assert!(vt.has_transient_reports());
    vt.release_foreground_reports();
    assert!(!vt.has_transient_reports());
    let records = vt.reports().0;
    assert_eq!(records.len(), 1);
    assert_eq!(records[0].id, "final");
    vt.feed(b"\x1b]133;A\x07\x1b]7501;state=working:app=one\x07\x1b]133;A\x07")?;
    assert!(!vt.has_transient_reports());
    vt.feed(b"\x1b]7501;state=blocked:kind=auth:progress=40\x07\x1b]7501;state=clear\x07")?;
    assert!(vt.reports().0.is_empty());
    assert!(!vt.has_transient_reports());
    let steps = vt.report_timeline().0;
    assert_eq!((steps[0].kind, steps[0].progress), (None, None));
    assert_eq!(
        observed_steps(&vt),
        [
            (9, Some(8), Clear),
            (8, Some(8), Blocked),
            (7, Some(6), Prompt),
            (6, Some(6), Working),
            (5, Some(4), Foreground),
            (4, Some(4), Working),
            (3, None, Done),
            (2, Some(1), AppChanged),
            (1, Some(1), Working),
        ]
    );
    Ok(())
}

#[test]
fn program_reports_timeline_ignores_helper_traffic_and_subtree_clear() -> io::Result<()> {
    use gentrix_protocol::ReportChange::*;
    let mut vt = Terminal::new(20, 3)?;
    vt.feed(b"\x1b]7501;state=idle:id=a\x07")?;
    assert!(vt.has_transient_reports());
    vt.feed(b"\x1b]7501;state=done:id=a\x07")?;
    assert!(!vt.has_transient_reports());
    vt.feed(b"\x1b]7501;state=blocked:id=a/b\x07\x1b]7501;state=clear:id=a\x07")?;
    assert!(!vt.has_transient_reports());
    vt.feed(b"\x1b]7501;state=working:id=helper\x07")?;
    vt.release_foreground_reports();
    assert!(vt.reports().0.is_empty());
    assert!(observed_steps(&vt).is_empty());
    vt.feed(b"\x1b]7501;state=working:app=one\x07\x1b]7501;state=error:id=a/b:app=two\x07")?;
    vt.feed(b"\x1b]7501;state=clear:id=a\x07\x1b]7501;state=done:app=one\x07")?;
    assert_eq!(
        observed_steps(&vt),
        [(2, Some(1), Done), (1, Some(1), Working)]
    );
    Ok(())
}

#[test]
fn program_reports_release_even_when_final_helpers_displaced_the_active_root() -> io::Result<()> {
    use gentrix_protocol::{REPORT_LIMIT, ReportChange::*};
    let mut vt = Terminal::new(20, 3)?;
    vt.feed(b"\x1b]7501;state=working\x07")?;
    for id in 0..REPORT_LIMIT {
        vt.feed(format!("\x1b]7501;state=done:id={id}\x07").as_bytes())?;
    }
    assert!(vt.reports().1);
    assert!(vt.has_transient_reports());
    vt.release_foreground_reports();
    assert!(!vt.has_transient_reports());
    vt.feed(b"\x1b]7501;state=done\x07")?;
    assert_eq!(
        observed_steps(&vt),
        [
            (3, None, Done),
            (2, Some(1), Foreground),
            (1, Some(1), Working)
        ]
    );
    Ok(())
}

#[test]
fn program_reports_timeline_exit_is_once_even_with_late_results_and_reset() -> io::Result<()> {
    use gentrix_protocol::{ReportChange::*, ReportedState};
    let mut vt = Terminal::new(20, 3)?;
    vt.feed(b"\x1b]7501;state=blocked\x07\x1b]7501;state=working:id=helper\x07")?;
    vt.end_reports();
    assert!(vt.reports().0.is_empty());
    vt.feed(b"\x1b]7501;state=done\x07\x1b]7501;state=working\x07")?;
    vt.end_reports();
    assert_eq!(vt.reports().0[0].state, ReportedState::Done);
    assert_eq!(
        observed_steps(&vt),
        [(3, None, Done), (2, Some(1), Ended), (1, Some(1), Blocked)]
    );
    vt.reset()?;
    vt.feed(b"\x1b]7501;state=idle\x07\x1b]7501;state=blocked:id=helper\x07")?;
    assert!(vt.reports().0.is_empty());
    assert!(observed_steps(&vt).is_empty());
    assert!(vt.report_timeline().1);
    vt.feed(b"\x1b]7501;state=error\x07")?;
    assert_eq!(observed_steps(&vt), [(4, None, Error)]);
    Ok(())
}

#[test]
fn program_reports_timeline_bounds_history_independently_of_current_records() -> io::Result<()> {
    use gentrix_protocol::{REPORT_LIMIT, ReportChange::*};
    let mut vt = Terminal::new(20, 3)?;
    for i in 0..=REPORT_LIMIT {
        let state = if i % 2 == 0 { "working" } else { "blocked" };
        vt.feed(format!("\x1b]7501;state={state}\x07").as_bytes())?;
    }
    assert!(!vt.reports().1);
    assert!(vt.report_timeline().1);
    let steps = observed_steps(&vt);
    assert_eq!(steps.len(), REPORT_LIMIT);
    assert_eq!(steps[REPORT_LIMIT - 1], (2, Some(1), Blocked));
    let newest = REPORT_LIMIT as u64 + 1;
    assert_eq!(steps[0], (newest, Some(1), Working));
    for id in 0..REPORT_LIMIT {
        vt.feed(format!("\x1b]7501;state=done:id={id}\x07").as_bytes())?;
    }
    let (current, lost) = vt.reports();
    assert!(lost);
    assert!(current.iter().all(|r| !r.id.is_empty()));
    assert_eq!(observed_steps(&vt), steps);
    vt.feed(b"\x1b]7501;state=clear\x07")?;
    assert_eq!(observed_steps(&vt)[0], (newest + 1, Some(1), Clear));
    assert!(!vt.reports().1);
    assert!(vt.report_timeline().1);
    vt.reset()?;
    vt.feed(b"\x1b]7501;state=working\x07")?;
    assert_eq!(
        observed_steps(&vt),
        [(newest + 2, Some(newest + 2), Working)]
    );
    assert!(vt.report_timeline().1);
    Ok(())
}

#[test]
fn display_maintenance_never_finishes_a_guest_sequence() -> io::Result<()> {
    let mut vt = Terminal::with_cell_pixels(12, 2, Some((9, 17)))?;
    vt.feed(b"old\r\none\r\ntwo\x1b[?1h\x1b[?2004h\xe7")?;
    for result in [vt.clear_view(), vt.purge_history()] {
        assert_eq!(result.unwrap_err().kind(), io::ErrorKind::WouldBlock);
    }
    vt.feed(b"\x95\x8c\x1b[?2026h")?;
    assert_eq!(
        vt.clear_view().unwrap_err().kind(),
        io::ErrorKind::WouldBlock
    );
    vt.feed(b"\x1b[?2026l")?;
    let modes = vt.modes()?;
    let last = vt.row(1)?;
    assert_eq!(vt.capture()?, "one\ntwo界");
    vt.clear_view()?;
    assert_eq!(vt.capture()?, "\n");
    assert_eq!(vt.history_len()?, 3);
    assert_eq!(vt.history_row(2)?, last);
    assert_eq!(vt.modes()?, modes);
    vt.feed(b"after")?;
    let cursor = vt.cursor()?;
    vt.purge_history()?;
    assert!(vt.history_lost());
    assert_eq!(vt.history_len()?, 0);
    assert_eq!(vt.capture()?, "after\n");
    assert_eq!(vt.cursor()?, cursor);
    assert_eq!(vt.modes()?, modes);
    vt.feed(b"\x1b[?1049h\x1b[Happ\x1b[?1003h\x1b[>11u\x1b]2;partial")?;
    assert!(vt.modes()?.alternate);
    assert_eq!(vt.mouse_mode()?.tracking, 4);
    for result in [vt.clear_view(), vt.purge_history()] {
        assert_eq!(result.unwrap_err().kind(), io::ErrorKind::Unsupported);
    }
    assert_eq!(vt.capture()?, "app\n");
    vt.reset()?;
    assert_eq!(vt.mouse_mode()?, MouseMode::default());
    assert!(!vt.modes()?.alternate && !vt.modes()?.bracketed_paste);
    assert!(vt.take_replies().is_empty());
    vt.feed(b"fresh\x1b[?u\x1b[14t\x1b[16t\x1b[18t")?;
    assert_eq!(
        vt.take_replies(),
        b"\x1b[?0u\x1b[4;34;108t\x1b[6;17;9t\x1b[8;2;12t"
    );
    assert_eq!(vt.capture()?, "fresh\n");
    assert!(vt.history_lost());
    Ok(())
}

#[test]
fn marked_prompt_clear_preserves_the_input_row_and_saved_cursor() -> io::Result<()> {
    let mut vt = Terminal::new(16, 5)?;
    vt.feed(b"old\x1b7\r\nsecond\r\n\x1b]133;")?;
    vt.feed(b"A\x07\x1b[32m$ \x1b[0m\x1b]133;B\x1b\\")?;
    vt.feed("界e\u{301} input\x1b[6n".as_bytes())?;
    let cursor = vt.cursor()?;
    let prompt = vt.styled_row(2)?;
    assert!(!vt.take_replies().is_empty());
    vt.clear_above_prompt()?;
    assert_eq!(vt.cursor()?, cursor);
    assert_eq!(vt.capture()?, "\n\n$ 界e\u{301} input\n\n");
    assert_eq!(vt.styled_row(2)?, prompt);
    assert_eq!(vt.history_len()?, 0);
    assert!(vt.take_replies().is_empty());
    vt.feed(b"!\x1b8Z")?;
    assert_eq!(vt.capture()?, "   Z\n\n$ 界e\u{301} input!\n\n");
    Ok(())
}

#[test]
fn prompt_clear_requires_a_current_unambiguous_primary_boundary() -> io::Result<()> {
    for suffix in [
        &b"\x1b]133;C\x07"[..],
        b"\x1b]133;D;0\x07",
        b"\x1b[?1000h",
        b"\x1b[?1049h\x1b[Hfull screen",
        b"\x1b[?25l",
        b"\x1b[?6h",
        b"\x1b[?2026h",
        b"\x1b[31",
        b"\x1b]133;P;k=r\x07right",
        b"\x1b[1;1H",
        b"\x1b[2;16H!",
        b"\x1bc",
    ] {
        let mut vt = Terminal::new(16, 4)?;
        vt.feed(b"prior\r\n\x1b]133;A\x07$ \x1b]133;B\x07input")?;
        vt.feed(suffix)?;
        let text = vt.capture()?;
        let cursor = vt.cursor()?;
        assert!(vt.clear_above_prompt().is_err(), "{suffix:?}");
        assert_eq!(vt.capture()?, text);
        assert_eq!(vt.cursor()?, cursor);
        assert!(vt.take_replies().is_empty());
    }
    let mut vt = Terminal::new(16, 4)?;
    vt.feed(b"prior\r\n$ fake\x1b]133;B\x07")?;
    assert!(vt.clear_above_prompt().is_err());
    vt.feed(b"\r\n\x1b]133;A\x07$ ")?;
    assert!(vt.clear_above_prompt().is_err());
    vt.feed(b"\x1b]133;B\x07")?;
    vt.resize(20, 5)?;
    assert!(vt.clear_above_prompt().is_err());
    Ok(())
}

#[test]
fn prompt_pins_follow_a_scrolling_multiline_draft() -> io::Result<()> {
    let mut vt = Terminal::new(10, 5)?;
    vt.feed(b"history\r\nfirst\r\nsecond\r\n\x1b]133;A\x07project\r\n")?;
    vt.feed("$ \x1b]133;B\x07abc界defghijkl".as_bytes())?;
    let cursor = vt.cursor()?;
    let rows = [vt.styled_row(2)?, vt.styled_row(3)?, vt.styled_row(4)?];
    let history = vt.history_row(0)?;
    assert_eq!(rows[0].text, "project");
    assert!(rows[1].wrapped);
    vt.clear_above_prompt()?;
    assert_eq!(vt.cursor()?, cursor);
    assert_eq!(vt.history_row(0)?, history);
    assert_eq!(vt.history_len()?, 1);
    assert!(vt.styled_row(0)?.text.is_empty() && vt.styled_row(1)?.text.is_empty());
    assert_eq!(
        [vt.styled_row(2)?, vt.styled_row(3)?, vt.styled_row(4)?],
        rows
    );
    vt.feed(b"\r\nmore\r\nanother\r\nend")?;
    assert_eq!(
        vt.clear_above_prompt().unwrap_err().kind(),
        io::ErrorKind::Unsupported
    );
    Ok(())
}

#[test]
fn prompt_clear_rejects_displaced_or_overwritten_prompt_text() -> io::Result<()> {
    for change in [&b"\rX\x1b[9G"[..], b"\r\x1b[2K\x1b[9G", b"\x1b[1G"] {
        let mut vt = Terminal::new(20, 4)?;
        vt.feed(b"previous\r\n\x1b]133;A\x07shell> \x1b]133;B\x07input")?;
        vt.feed(change)?;
        let old = vt.capture()?;
        assert_eq!(
            vt.clear_above_prompt().unwrap_err().kind(),
            io::ErrorKind::Unsupported
        );
        assert_eq!(vt.capture()?, old);
    }
    Ok(())
}

#[test]
fn command_marks_track_cells_not_metadata_through_scrollback() -> io::Result<()> {
    let mut vt = Terminal::new(8, 3)?;
    vt.feed(b"\x1b]133;A\x07$ \x1b]133;B\x07echo ")?;
    vt.feed("界e\u{301}\r\n\x1b]133;C;cmdline_url=SECRET\x07".as_bytes())?;
    vt.feed(b"one\r\nlong line\r\n")?;
    assert!(vt.marked(false).is_err());
    assert!(vt.styled_marked(false).is_err());
    vt.feed(b"\x1b]133;D;1;err=hidden\x07\x1b]133;A\x07$ \x1b]133;B\x07next")?;
    assert!(vt.history_len()? > 0);
    assert_eq!(
        vt.marked(false)?,
        [
            ("echo ".into(), true),
            ("界e\u{301}".into(), false),
            (String::new(), false)
        ]
    );
    assert_eq!(
        vt.marked(true)?,
        [
            ("one".into(), false),
            ("long lin".into(), true),
            ("e".into(), false),
            (String::new(), false)
        ]
    );
    for output in [false, true] {
        let rows = vt.styled_marked(output)?;
        assert_eq!(
            rows.into_iter()
                .map(|row| (row.text, row.wrapped))
                .collect::<Vec<_>>(),
            vt.marked(output)?
        );
    }
    vt.feed(b"\x1b[?1049h")?;
    assert_eq!(
        vt.marked(true).unwrap_err().kind(),
        io::ErrorKind::Unsupported
    );
    assert_eq!(
        vt.styled_marked(true).unwrap_err().kind(),
        io::ErrorKind::Unsupported
    );
    vt.feed(b"\x1b[?1049l")?;
    vt.purge_history()?;
    assert!(vt.marked(false).is_err());
    assert!(vt.marked(true).is_err());
    assert!(vt.styled_marked(false).is_err());
    assert!(vt.styled_marked(true).is_err());
    vt.feed(b"\r\n\x1b]133;B\x07\x1b]133;C\x07fake\x1b]133;D\x07")?;
    assert!(vt.marked(true).is_err());
    Ok(())
}

#[test]
fn marked_styles_are_relative_to_the_verified_text_not_the_prompt() -> io::Result<()> {
    let mut vt = Terminal::new(20, 2)?;
    vt.feed(b"\x1b]133;A\x07$ \x1b]133;B\x07\x1b[1;3;4;7;9;31m")?;
    vt.feed("界e\u{301} \x1b[m\x1b]133;C;cmdline_url=SECRET\x07".as_bytes())?;
    vt.feed("\x1b[2;8;41;38;2;1;2;3m𐐀!\x1b[m\x1b[44m\x1b[K\x1b[m\r\n".as_bytes())?;
    vt.feed(b"\x1b]133;D;0\x07after\r\nlast\x1b]4;1;#102030\x07")?;
    assert_eq!(
        vt.styled_marked(false)?,
        [StyledRow {
            text: "界e\u{301} ".into(),
            wrapped: false,
            runs: vec![StyleRun {
                start: 0,
                len: 4,
                fg: Some(0x102030),
                bg: None,
                flags: 1 | 2 | 4 | 8 | 32,
            }],
            spans: vec![(0, 2, 1), (2, 1, 2)],
            cursor_utf16: None,
        }]
    );
    let output = vt.styled_marked(true)?;
    assert_eq!(
        output[0],
        StyledRow {
            text: "𐐀!".into(),
            wrapped: false,
            runs: vec![StyleRun {
                start: 0,
                len: 3,
                fg: Some(0x010203),
                bg: Some(0x102030),
                flags: 16 | 64,
            }],
            spans: vec![(0, 1, 2)],
            cursor_utf16: None,
        }
    );
    assert_eq!(output.len(), 2);
    assert!(output[1].text.is_empty() && output[1].runs.is_empty());
    Ok(())
}

#[test]
fn marked_ranges_reject_wrong_cell_roles_and_overflow() -> io::Result<()> {
    let mut vt = Terminal::new(20, 3)?;
    vt.feed(b"\x1b]133;A\x07$ \x1b]133;B\x07hello\x1b]133;C\x07reply\x1b]133;D\x07")?;
    assert_eq!(vt.marked(false)?, [("hello".into(), false)]);
    assert_eq!(vt.marked(true)?, [("reply".into(), false)]);
    vt.feed(b"\x1b[1;3H!")?;
    assert!(vt.marked(false).is_err());
    assert_eq!(
        vt.styled_marked(false).unwrap_err().kind(),
        io::ErrorKind::NotFound
    );
    vt.feed(b"\r\n\x1b]133;A\x07$ \x1b]133;B\x07run\r\n\x1b]133;C\x07")?;
    vt.feed(&b"row\r\n".repeat(512))?;
    vt.feed(b"\x1b]133;D\x07")?;
    assert_eq!(
        vt.marked(true).unwrap_err().kind(),
        io::ErrorKind::FileTooLarge
    );
    assert_eq!(
        vt.styled_marked(true).unwrap_err().kind(),
        io::ErrorKind::FileTooLarge
    );
    assert_eq!(
        vt.marked(false)?,
        [("run".into(), false), (String::new(), false)]
    );
    vt.resize(25, 4)?;
    assert!(vt.marked(false).is_err());
    Ok(())
}

#[test]
fn keyboard_uses_current_modes_even_before_presentation() -> io::Result<()> {
    let mut vt = Terminal::new(40, 3)?;
    let mut out = [0; 512];
    let up = 57352;
    assert_eq!(vt.key(up, 1, 0, "", &mut out)?.0, b"\x1b[A");
    vt.feed(b"\x1b[?2026h\x1b[?1h")?;
    assert!(vt.synchronized()?);
    assert_eq!(vt.key(up, 1, 0, "", &mut out)?.0, b"\x1bOA");
    vt.feed(b"\x1b[>3u\x1b[?u")?;
    assert_eq!(vt.take_replies(), b"\x1b[?3u");
    let controls = vt.input_modes()?;
    assert_eq!(controls.kitty_flags, 3);
    assert!(controls.application_cursor);
    assert!(!controls.alternate && !controls.bracketed_paste);
    let (bytes, release) = vt.key(97, 1, 4, "a", &mut out)?;
    assert_eq!(bytes, b"\x1b[97;5u");
    assert!(release);
    assert_eq!(vt.key(97, 2, 4, "a", &mut out)?.0, b"\x1b[97;5:2u");
    assert_eq!(vt.key(97, 3, 4, "", &mut out)?.0, b"\x1b[97;5:3u");
    vt.feed(b"\x1b[<u\x1b[?2026l")?;
    assert_eq!(vt.input_modes()?.kitty_flags, 0);
    let (bytes, release) = vt.key(97, 1, 4, "", &mut out)?;
    assert_eq!(bytes, b"\x01");
    assert!(!release);
    assert!(vt.take_replies().is_empty());
    Ok(())
}

const PRESS: Mouse = Mouse {
    action: 1,
    button: 1,
    mods: 0,
    col: 4,
    row: 3,
    x: 0,
    y: 0,
};

fn assert_mouse(vt: &mut Terminal, event: Mouse, expected: &[u8]) -> io::Result<()> {
    let mut out = [0; 32];
    let written = vt.mouse(event, &mut out)?;
    assert_eq!(&out[..written], expected, "{event:?}");
    Ok(())
}

#[test]
fn normal_mouse_reports_buttons_but_not_motion_or_off_grid_releases() -> io::Result<()> {
    let mut vt = Terminal::new(5, 4)?;
    assert_eq!(vt.mouse_mode()?, MouseMode::default());
    assert_mouse(&mut vt, PRESS, b"")?;
    vt.feed(b"\x1b[?1000h")?;
    assert_eq!(vt.mouse_mode()?.tracking, 2);
    assert_mouse(&mut vt, PRESS, b"\x1b[M %$")?;
    let mut event = PRESS;
    event.action = 3;
    assert_mouse(&mut vt, event, b"")?;
    event.action = 2;
    assert_mouse(&mut vt, event, b"\x1b[M#%$")?;
    vt.resize(4, 4)?;
    assert_mouse(&mut vt, event, b"")?;
    event.col = 3;
    assert_mouse(&mut vt, event, b"\x1b[M#$$")?;
    vt.feed(b"\x1b[?1000l")?;
    assert_eq!(vt.mouse_mode()?.tracking, 0);
    assert_mouse(&mut vt, event, b"")
}

#[test]
fn sgr_mouse_distinguishes_drag_hover_releases_and_wheel_directions() -> io::Result<()> {
    let mut vt = Terminal::new(8, 4)?;
    vt.feed(b"\x1b[?1002h\x1b[?1006h")?;
    let mode = vt.mouse_mode()?;
    assert_eq!((mode.tracking, mode.format), (3, 2));
    let mut event = PRESS;
    event.button = 2;
    event.mods = 4;
    assert_mouse(&mut vt, event, b"\x1b[<18;5;4M")?;
    event.action = 3;
    event.col += 1;
    assert_mouse(&mut vt, event, b"\x1b[<50;6;4M")?;
    event.mods = 2;
    assert_mouse(&mut vt, event, b"\x1b[<42;6;4M")?;
    event.action = 2;
    assert_mouse(&mut vt, event, b"\x1b[<10;6;4m")?;
    event.action = 3;
    event.button = 0;
    event.mods = 0;
    assert_mouse(&mut vt, event, b"")?;
    vt.feed(b"\x1b[?1003h")?;
    assert_eq!(vt.mouse_mode()?.tracking, 4);
    assert_mouse(&mut vt, event, b"\x1b[<35;6;4M")?;
    event.action = 1;
    event.mods = 1;
    event.button = 3;
    assert_mouse(&mut vt, event, b"\x1b[<5;6;4M")?;
    event.mods = 0;
    for (button, expected) in [
        (4, b"\x1b[<64;6;4M"),
        (5, b"\x1b[<65;6;4M"),
        (6, b"\x1b[<66;6;4M"),
        (7, b"\x1b[<67;6;4M"),
    ] {
        event.button = button;
        assert_mouse(&mut vt, event, expected)?;
    }
    Ok(())
}

#[test]
fn x10_mouse_ignores_modifiers_releases_wheels_and_unencodable_cells() -> io::Result<()> {
    let mut vt = Terminal::new(224, 4)?;
    vt.feed(b"\x1b[?9h")?;
    let mode = vt.mouse_mode()?;
    assert_eq!((mode.tracking, mode.format), (1, 0));
    let mut event = PRESS;
    event.button = 3;
    event.mods = 7;
    event.col = 222;
    assert_mouse(&mut vt, event, b"\x1b[M!\xff$")?;
    event.action = 2;
    assert_mouse(&mut vt, event, b"")?;
    event.action = 1;
    event.button = 4;
    assert_mouse(&mut vt, event, b"")?;
    event.button = 1;
    event.col = 223;
    assert_mouse(&mut vt, event, b"")
}

#[test]
fn utf8_and_urxvt_mouse_extend_legacy_coordinates() -> io::Result<()> {
    let mut vt = Terminal::new(224, 4)?;
    let mut event = PRESS;
    event.col = 223;
    vt.feed(b"\x1b[?1000h\x1b[?1005h")?;
    assert_eq!(vt.mouse_mode()?.format, 1);
    assert_mouse(&mut vt, event, b"\x1b[M \xc4\x80$")?;
    vt.feed(b"\x1b[?1015h")?;
    assert_eq!(vt.mouse_mode()?.format, 3);
    assert_mouse(&mut vt, event, b"\x1b[32;224;4M")?;
    event.action = 2;
    assert_mouse(&mut vt, event, b"\x1b[35;224;4M")
}

#[test]
fn mouse_follows_effective_modes_and_pixel_positions_during_a_hold() -> io::Result<()> {
    let mut vt = Terminal::with_cell_pixels(8, 4, Some((9, 17)))?;
    vt.feed(b"\x1b[?1003h\x1b[?1016h")?;
    let mode = vt.mouse_mode()?;
    assert_eq!((mode.tracking, mode.format), (4, 4));
    let mut event = PRESS;
    event.x = 128;
    event.y = 255;
    assert_mouse(&mut vt, event, b"\x1b[<0;40;67M")?;
    event.action = 2;
    event.x = 255;
    assert_mouse(&mut vt, event, b"\x1b[<0;44;67m")?;

    // The old DEC bits stay set, but Ghostty uses the last set or reset
    // in each family. Reading the independent bits would misroute input.
    vt.feed(b"\x1b[?2026h\x1b[?47h\x1b[?1000h\x1b[?1006h")?;
    assert!(vt.synchronized()?);
    let mode = vt.mouse_mode()?;
    assert_eq!((mode.tracking, mode.format, mode.alternate), (2, 2, true));
    assert_mouse(&mut vt, event, b"\x1b[<0;5;4m")?;
    vt.feed(b"\x1b[?1006l\x1b[?47l")?;
    let mode = vt.mouse_mode()?;
    assert_eq!((mode.tracking, mode.format, mode.alternate), (2, 0, false));
    assert_mouse(&mut vt, event, b"\x1b[M#%$")?;
    vt.feed(b"\x1b[?1000l\x1b[?2026l")?;
    assert_eq!(vt.mouse_mode()?.tracking, 0);
    assert_mouse(&mut vt, PRESS, b"")?;
    assert!(vt.take_replies().is_empty());
    Ok(())
}

#[test]
fn unmeasured_cells_place_direct_images_without_inventing_a_guest_size() -> io::Result<()> {
    let mut vt = Terminal::new(18, 5)?;
    vt.feed(b"\x1b[2;3H\x1b_Ga=T,f=24,s=1,v=1,i=1,c=4,r=2,C=1,q=2;/wAA\x1b\\")?;
    let placed = vt.images(1)?;
    let image = &placed[0];
    assert_eq!((image.x, image.y, image.w, image.h), (16, 16, 32, 32));
    assert_eq!(image.pixels, &[255, 0, 0]);
    let before = image.generation;
    vt.feed(b"\x1b[?2048h")?;
    assert_eq!(vt.take_replies(), b"\x1b[48;5;18;0;0t");
    vt.reset()?;
    assert!(vt.images(1)?.is_empty());
    vt.feed(b"\x1b_Ga=T,f=24,s=1,v=1,i=1,c=4,r=2,C=1,q=2;AAD/\x1b\\")?;
    let placed = vt.images(1)?;
    assert_ne!(placed[0].generation, before);
    assert_eq!(placed[0].pixels, &[0, 0, 255]);
    Ok(())
}

#[test]
fn resize_between_query_bytes_reports_committed_geometry() -> io::Result<()> {
    let mut vt = Terminal::new(12, 3)?;
    vt.feed(b"abcdef\x1b[18")?;
    vt.resize(4, 3)?;
    vt.feed(b"t\x1b[6n")?;
    assert_eq!(vt.take_replies(), b"\x1b[8;3;4t\x1b[2;3R");
    assert_eq!(vt.capture()?, "abcd\nef\n");
    assert!(vt.row(0)?.wrapped);
    vt.feed(b"\x1b[?2048h")?;
    vt.resize(10, 2)?;
    assert_eq!(vt.take_replies(), b"\x1b[48;3;4;0;0t\x1b[48;2;10;0;0t");
    assert_eq!(vt.capture()?, "abcdef\n");
    Ok(())
}

#[test]
fn in_band_reports_use_the_launch_cell_size_after_reflow() -> io::Result<()> {
    let mut vt = Terminal::with_cell_pixels(120, 34, Some((9, 17)))?;
    vt.feed(b"\x1b[?2048h")?;
    vt.resize(100, 40)?;
    assert_eq!(
        vt.take_replies(),
        b"\x1b[48;34;120;578;1080t\x1b[48;40;100;680;900t"
    );
    let mut headless = Terminal::new(80, 24)?;
    headless.feed(b"\x1b[?2048h")?;
    assert_eq!(headless.take_replies(), b"\x1b[48;24;80;0;0t");
    Ok(())
}

#[test]
fn geometry_refusal_leaves_parser_and_grid_unchanged() -> io::Result<()> {
    let mut vt = Terminal::new(4, 2)?;
    vt.feed(b"abcd\x1b[?25l\x1b[")?;
    for (cols, rows) in [(0, 2), (4, 0), (513, 2), (1, 257), (240, 201)] {
        assert_eq!(
            vt.resize(cols, rows).unwrap_err().kind(),
            io::ErrorKind::InvalidInput
        );
        assert!(Terminal::new(cols, rows).is_err());
    }
    assert_eq!(
        vt.cursor()?,
        Cursor {
            x: 3,
            y: 0,
            visible: false,
            pending_wrap: true
        }
    );
    vt.feed(b"6n!")?;
    assert_eq!(vt.take_replies(), b"\x1b[1;4R");
    assert_eq!(vt.capture()?, "abcd\n!");
    assert_eq!(vt.row(2).unwrap_err().kind(), io::ErrorKind::InvalidInput);
    Ok(())
}

#[test]
fn visible_rows_exclude_history_and_keep_whole_clusters() -> io::Result<()> {
    let mut vt = Terminal::new(6, 2)?;
    let cluster = format!("e{}", "\u{301}".repeat(12));
    vt.feed(format!("past\r\nabcde文{cluster}  x").as_bytes())?;
    assert_eq!(vt.capture()?, format!("abcde\n文{cluster}  x"));
    let first = vt.row(0)?;
    assert!(first.wrapped);
    assert_eq!(first.text, "abcde");
    let last = vt.row(1)?;
    vt.feed(b"\x1b[2J")?;
    assert_eq!(vt.capture()?, "\n");
    assert_eq!(last.cells[0].width, 2);
    assert_eq!(last.cells[1].column, 2);
    assert_eq!(&last.text[last.cells[1].bytes.clone()], cluster);
    Ok(())
}

#[test]
fn links_follow_retained_cells_not_the_cursor_or_reused_osc_id() -> io::Result<()> {
    let mut vt = Terminal::new(12, 2)?;
    let mut buf = [0; 64];
    vt.feed(b"a\x1b]8;id=1;https://exa")?;
    assert_eq!(
        vt.link(0, 0, &mut buf).unwrap_err().kind(),
        io::ErrorKind::NotFound
    );
    vt.feed("mple.org/a\x1b\\界\x1b]8;;\x07.\r\nnext".as_bytes())?;
    for col in [1, 2] {
        assert_eq!(vt.link(0, col, &mut buf)?, "https://example.org/a");
    }
    assert_eq!(
        vt.link(0, 3, &mut buf).unwrap_err().kind(),
        io::ErrorKind::NotFound
    );
    assert_eq!(
        vt.link(0, 1, &mut buf[..4]).unwrap_err().kind(),
        io::ErrorKind::FileTooLarge
    );
    vt.feed(b"\r\n\x1b]8;id=1;https://example.org/b\x07X\x1b]8;;\x07")?;
    assert_eq!(vt.link(-1, 2, &mut buf)?, "https://example.org/a");
    assert_eq!(vt.link(1, 0, &mut buf)?, "https://example.org/b");
    vt.feed(b"\x1b[?1049h")?;
    assert_eq!(
        vt.link(-1, 1, &mut buf).unwrap_err().kind(),
        io::ErrorKind::InvalidInput
    );
    vt.feed(b"\x1b[?1049l\rZ")?;
    assert_eq!(
        vt.link(1, 0, &mut buf).unwrap_err().kind(),
        io::ErrorKind::NotFound
    );
    assert_eq!(vt.link(-1, 2, &mut buf)?, "https://example.org/a");
    Ok(())
}

#[test]
fn history_preserves_physical_rows_across_screen_switches() -> io::Result<()> {
    let mut vt = Terminal::new(6, 2)?;
    let cluster = format!("e{}", "\u{301}".repeat(12));
    vt.feed(format!("abcde文{cluster}  x").as_bytes())?;
    let first = vt.row(0)?;
    let second = vt.row(1)?;
    assert!(first.wrapped);
    assert_eq!(first.text, "abcde");
    assert_eq!(second.cells[0].width, 2);
    assert_eq!(&second.text[second.cells[1].bytes.clone()], cluster);

    vt.feed(b"\r\nnew\r\nlast")?;
    assert_eq!(vt.history_len()?, 2);
    assert_eq!(vt.history_row(0)?, first);
    assert_eq!(vt.history_row(1)?, second);
    for index in [2, usize::MAX] {
        assert_eq!(
            vt.history_row(index).unwrap_err().kind(),
            io::ErrorKind::InvalidInput
        );
        assert_eq!(
            vt.styled_history_row(index).unwrap_err().kind(),
            io::ErrorKind::InvalidInput
        );
    }
    vt.feed(b"\x1b[?1049ha\r\nb\r\nc\r\n")?;
    assert_eq!(vt.history_len()?, 0);
    assert!(vt.history_row(0).is_err());
    vt.feed(b"\x1b[?1049l")?;
    assert_eq!(vt.history_row(0)?, first);
    assert_eq!(vt.history_row(1)?, second);
    assert!(!vt.history_lost());
    vt.feed(b"\x1b[3J")?;
    assert_eq!(vt.history_len()?, 0);
    assert!(vt.history_lost());
    assert_eq!(vt.capture()?, "new\nlast");
    Ok(())
}

#[test]
fn retained_styles_clip_at_the_last_nonspace_cluster_and_follow_osc4() -> io::Result<()> {
    let mut vt = Terminal::new(16, 2)?;
    let cluster = format!("e{}", "\u{301}".repeat(10));
    vt.feed(b"\x1b]4;1;#123456\x07")?;
    vt.feed(format!("𐐀\x1b[31;48;2;0;0;0m界{cluster}  \x1b[0;4m  \x1b[m").as_bytes())?;
    vt.feed(b"\r\nnext\r\nlast")?;
    let row = vt.styled_history_row(0)?;
    assert_eq!(row.text, format!("𐐀界{cluster}"));
    assert!(!row.wrapped);
    assert_eq!(row.cursor_utf16, None);
    assert_eq!(row.spans, [(0, 1, 2), (1, 2, 1), (3, 1, 11)]);
    assert_eq!(
        row.runs,
        [StyleRun {
            start: 2,
            len: 12,
            fg: Some(0x123456),
            bg: Some(0),
            flags: 0,
        }]
    );
    vt.feed(b"\x1b]4;1;#ffffff\x07")?;
    assert_eq!(vt.styled_history_row(0)?.runs[0].fg, Some(0xffffff));
    assert_eq!(row.runs[0].fg, Some(0x123456));
    Ok(())
}

#[test]
fn wrapped_history_keeps_painted_gaps_and_trailing_columns() -> io::Result<()> {
    let mut vt = Terminal::new(8, 2)?;
    vt.feed(b"\x1b]4;1;#123456\x07A\x1b[41m\x1b[K\x1b[m\x1b[4GB")?;
    vt.feed(b"\x1b[48;2;1;2;3m\x1b[K\x1b[m\x1b[7G\x1b[4m  \x1b[mQ")?;
    let active = vt.styled_row(0)?;
    vt.feed(b"\r\nlast")?;
    let row = vt.styled_history_row(0)?;
    assert_eq!(row, active);
    assert!(row.wrapped);
    assert_eq!(row.text, "A  B    ");
    assert_eq!(
        row.runs,
        [
            StyleRun {
                start: 1,
                len: 2,
                fg: None,
                bg: Some(0x123456),
                flags: 0,
            },
            StyleRun {
                start: 4,
                len: 2,
                fg: None,
                bg: Some(0x010203),
                flags: 0,
            },
            StyleRun {
                start: 6,
                len: 2,
                fg: None,
                bg: None,
                flags: 4,
            }
        ]
    );
    Ok(())
}

#[test]
fn one_fragment_can_prune_the_oldest_page() -> io::Result<()> {
    let mut vt = Terminal::new(16, 3)?;
    let mut input = b"first\r\n".to_vec();
    input.extend_from_slice(&b"middle\r\n".repeat(30_000));
    input.extend_from_slice(b"last\r\none\r\ntwo\r\nthree");
    vt.feed(&input)?;
    let retained = vt.history_len()?;
    assert!((2..30_002).contains(&retained));
    assert!(vt.history_lost());
    assert_eq!(vt.history_row(0)?.text.trim_end(), "middle");
    assert_eq!(vt.history_row(retained - 1)?.text.trim_end(), "last");
    assert_eq!(vt.capture()?, "one\ntwo\nthree");
    vt.feed(b"\x1b[?1049h")?;
    assert_eq!(vt.history_len()?, 0);
    assert!(vt.history_lost());
    Ok(())
}

#[test]
fn resize_ends_a_hold_and_reflows_retained_rows() -> io::Result<()> {
    let mut vt = Terminal::new(4, 2)?;
    vt.feed(b"abcdefghijk\x1b[?2026h")?;
    assert!(vt.synchronized()?);
    assert_eq!(vt.history_row(0)?.text, "abcd");
    vt.resize(8, 2)?;
    assert!(!vt.synchronized()?);
    assert!(!vt.history_lost());
    assert_eq!(vt.history_len()?, 0);
    assert_eq!(vt.capture()?, "abcdefgh\nijk");
    Ok(())
}

#[test]
fn native_cursor_tracks_clusters_and_trailing_blanks() -> io::Result<()> {
    let mut vt = Terminal::new(16, 2)?;
    vt.feed("界e\u{301}x".as_bytes())?;
    vt.feed(b"\x1b[1;2H")?;
    assert_eq!(vt.projection()?.2, Some(0));
    vt.feed(b"\x1b[1;3H")?;
    assert_eq!(vt.projection()?.2, Some(1));
    vt.feed(b"\x1b[1;4H")?;
    assert_eq!(vt.projection()?.2, Some(3));
    vt.feed(b"\x1b[1;10H")?;
    assert_eq!(vt.projection()?.2, Some(9));
    vt.feed(b"\x1b[?25l")?;
    assert_eq!(vt.projection()?.2, None);
    Ok(())
}

#[test]
fn styled_rows_use_utf16_clusters_and_resolve_live_colors() -> io::Result<()> {
    let mut vt = Terminal::new(24, 2)?;
    let cluster = format!("e{}", "\u{301}".repeat(10));
    vt.feed(b"\x1b]4;1;#123456\x07")?;
    vt.feed(format!("𐐀\x1b[31;48;2;0;0;0m界{cluster}").as_bytes())?;
    vt.feed(b"\x1b[38;2;18;52;86m!\x1b[0m \x1b[1mB\x1b[m")?;
    let row = vt.styled_row(0)?;
    assert_eq!(row.text, format!("𐐀界{cluster}! B"));
    assert_eq!(row.cursor_utf16, Some(17));
    assert_eq!(row.spans, [(0, 1, 2), (1, 2, 1), (3, 1, 11)]);
    assert_eq!(
        row.runs,
        [
            StyleRun {
                start: 2,
                len: 13,
                fg: Some(0x123456),
                bg: Some(0),
                flags: 0,
            },
            StyleRun {
                start: 16,
                len: 1,
                fg: None,
                bg: None,
                flags: 1,
            }
        ]
    );
    vt.feed(b"\x1b]4;1;#ffffff\x07\x1b[1;3H")?;
    let repainted = vt.styled_row(0)?;
    assert_eq!(repainted.cursor_utf16, Some(2));
    assert_eq!(repainted.runs[0].fg, Some(0xffffff));
    assert_eq!(repainted.runs[0].len, 12);
    assert_eq!(repainted.runs[1].fg, Some(0x123456));
    assert_eq!(row.runs[0].fg, Some(0x123456));
    Ok(())
}

#[test]
fn capture_keeps_spaces_at_soft_breaks_even_on_the_cursor_row() -> io::Result<()> {
    let mut vt = Terminal::new(8, 3)?;
    vt.feed(b"abcd    Q   \r\nend")?;
    let expected = "abcd    \nQ\nend";
    assert_eq!(vt.capture()?, expected);
    vt.feed(b"\x1b[1;7H")?;
    let (text, _, column) = vt.projection()?;
    assert_eq!(text, expected);
    assert_eq!(column, Some(6));
    vt.feed(b"\x1b[?25l")?;
    assert_eq!(vt.capture()?, expected);
    Ok(())
}

#[test]
fn styled_blanks_and_cursor_gaps_survive_trimming_but_not_capture() -> io::Result<()> {
    let mut vt = Terminal::new(10, 3)?;
    vt.feed(b"A\x1b[6G\x1b[4m  \x1b[m  \r\nB\x1b[7G")?;
    let row = vt.styled_row(0)?;
    assert_eq!(row.text, "A      ");
    assert_eq!(row.cursor_utf16, None);
    assert_eq!(row.runs[0].start, 5);
    assert_eq!(row.runs[0].len, 2);
    assert_eq!(row.runs[0].flags, 4);
    let cursor = vt.styled_row(1)?;
    assert_eq!(cursor.text, "B     ");
    assert_eq!(cursor.cursor_utf16, Some(6));
    assert!(cursor.runs.is_empty());
    assert!(vt.styled_row(2)?.text.is_empty());
    assert_eq!(vt.styled_row(0)?, row);
    assert_eq!(vt.capture()?, "A\nB\n");
    vt.feed(b"\x1b[?25l\x1b[3;4H\x1b[48;2;1;2;3m\x1b[K")?;
    assert_eq!(vt.styled_row(1)?.text, "B");
    let erased = vt.styled_row(2)?;
    assert_eq!(erased.text, "          ");
    assert_eq!(erased.cursor_utf16, None);
    assert_eq!(
        erased.runs,
        [StyleRun {
            start: 3,
            len: 7,
            fg: None,
            bg: Some(0x010203),
            flags: 0,
        }]
    );
    assert_eq!(
        vt.styled_row(3).unwrap_err().kind(),
        io::ErrorKind::InvalidInput
    );
    Ok(())
}

#[test]
fn styled_wraps_skip_wide_spacers_and_track_attribute_changes() -> io::Result<()> {
    let mut vt = Terminal::new(8, 3)?;
    vt.feed(b"\x1b[1mA\x1b[0;3mB\x1b[0;4:3mC\x1b[0;9mD\x1b[0;2mE\x1b[0;7mF\x1b[0;8mG")?;
    vt.feed("界\x1b[0m!".as_bytes())?;
    let row = vt.styled_row(0)?;
    assert!(row.wrapped);
    assert_eq!(row.text, "ABCDEFG");
    assert_eq!(
        row.runs.iter().map(|run| run.flags).collect::<Vec<_>>(),
        [1, 2, 4, 8, 16, 32, 64]
    );
    let second = vt.styled_row(1)?;
    assert_eq!(second.text, "界!");
    assert_eq!(second.runs[0].len, 1);
    assert_eq!(second.cursor_utf16, Some(2));
    vt.resize(12, 3)?;
    let joined = vt.styled_row(0)?;
    assert_eq!(joined.text, "ABCDEFG界!");
    assert!(!joined.wrapped);
    assert_eq!(joined.runs[6].len, 2);
    Ok(())
}

#[test]
fn modes_follow_split_sequences_and_actual_screen() -> io::Result<()> {
    let mut vt = Terminal::new(8, 2)?;
    vt.feed(b"main\x1b[?1h\x1b[?2004")?;
    let partial = vt.modes()?;
    assert!(partial.application_cursor);
    assert!(!partial.bracketed_paste);
    vt.feed(b"h\x1b[?47h\x1b[5 qalt")?;
    assert_eq!(
        vt.modes()?,
        Modes {
            application_cursor: true,
            bracketed_paste: true,
            alternate: true,
            cursor_shape: 1,
        }
    );
    assert_eq!(vt.styled_row(0)?.text, "    alt");
    vt.feed(b"\x1b[?47l\x1b[?1l\x1b[?2004l\x1b[4 q")?;
    // Unlike 1049, mode 47 switches buffers without restoring the cursor.
    let primary = vt.styled_row(0)?;
    assert_eq!(primary.text, "main   ");
    assert_eq!(primary.cursor_utf16, Some(7));
    assert_eq!(
        vt.modes()?,
        Modes {
            cursor_shape: 2,
            ..Modes::default()
        }
    );
    vt.feed(b"\x1b[2 q")?;
    assert_eq!(vt.modes()?.cursor_shape, 0);
    Ok(())
}

#[test]
fn reply_limit_reports_loss_instead_of_silently_truncating() -> io::Result<()> {
    let mut vt = Terminal::new(8, 2)?;
    let full = b"\x1b[5n".repeat(16_384);
    vt.feed(&full)?;
    let error = vt.feed(b"\x1b[5n!").unwrap_err();
    assert_eq!(error.kind(), io::ErrorKind::StorageFull);
    assert_eq!(vt.take_replies(), b"\x1b[0n".repeat(16_384));
    assert_eq!(vt.capture()?, "!\n");
    Ok(())
}

// Stock 1.1.0 produces "ABC!" here, overwriting the last character.
#[test]
fn alt_screen_resize_preserves_saved_insertion_point() -> io::Result<()> {
    let mut vt = Terminal::new(8, 5)?;
    vt.feed(b"ABCD\x1b[?1049h")?;
    vt.resize(4, 5)?;
    vt.feed(b"\x1b[?1049l!")?;
    assert_eq!(vt.capture()?, "ABCD\n!\n\n\n");
    Ok(())
}

// Physical rows must preserve the exact blanks and their soft wraps.
#[test]
fn reflowed_gap_preserves_physical_distance() -> io::Result<()> {
    let mut vt = Terminal::new(120, 18)?;
    vt.feed(b"gap\x1b[85G")?;
    vt.resize(20, 18)?;
    vt.feed(b"!")?;
    assert!(vt.capture()?.starts_with("gap\n\n\n\n    !\n"));
    let mut line = String::new();
    for y in 0..=4 {
        let row = vt.row(y)?;
        assert_eq!(row.wrapped, y != 4);
        if row.wrapped {
            assert_eq!(vt.styled_row(y)?.text, row.text);
        }
        line.push_str(&row.text);
    }
    assert_eq!(line.trim_end(), format!("gap{}!", " ".repeat(81)));
    Ok(())
}
