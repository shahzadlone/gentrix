use super::*;
use gentrix_protocol::*;
use std::{
    mem::MaybeUninit,
    sync::{Barrier, mpsc},
    thread,
    time::Duration,
};

fn screen(frame: u64) -> Arc<Grid> {
    Arc::new(Grid {
        target: Target {
            instance: Instance {
                boot: BootId::new(1).unwrap(),
                keeper: KeeperId::new(2).unwrap(),
            },
            pane: PaneId::new(3).unwrap(),
            occupant: Revision(1),
            run: RunId::new(4).unwrap(),
            attempt: AttemptId::new(5).unwrap(),
        },
        frame: Revision(frame),
        full_frame: Revision(frame),
        geometry: Revision(0),
        parsed: Revision(frame),
        size: Size { cols: 80, rows: 1 },
        rows: vec![Arc::new(DisplayRow {
            changed: Revision(frame),
            text: format!("row {frame}"),
            wrapped: false,
            runs: vec![],
            spans: Some(vec![]),
        })],
        cursor: Some(Caret {
            column: 4,
            row: 0,
            utf16: 4,
        }),
        title: None,
        mouse: None,
        canonical_echo: false,
        images: None,
        modes: DisplayModes {
            application_cursor: false,
            bracketed_paste: false,
            alternate: false,
            cursor_shape: 0,
        },
        finished: false,
    })
}

fn readable(view: &GxView) -> bool {
    // SAFETY: the view and its borrowed descriptor live through poll.
    let mut fd = libc::pollfd {
        fd: unsafe { gx_notify_fd(view) },
        events: libc::POLLIN,
        revents: 0,
    };
    // SAFETY: one initialized descriptor is passed for the immediate probe.
    assert!(unsafe { libc::poll(&mut fd, 1, 0) } >= 0);
    fd.revents == libc::POLLIN
}

fn take(view: &mut GxView) -> GxFrame {
    let mut frame = MaybeUninit::uninit();
    // SAFETY: gx_take initializes a whole frame on success.
    unsafe {
        assert!(gx_take(view, frame.as_mut_ptr()));
        frame.assume_init()
    }
}

fn send(view: &mut GxView, data: &[u8]) -> bool {
    // SAFETY: both borrows cover the entire synchronous call.
    unsafe { gx_send(view, data.as_ptr(), data.len()) }
}

fn paste(view: &mut GxView, data: &[u8]) -> bool {
    // SAFETY: both borrows cover the entire synchronous call.
    unsafe { gx_paste(view, data.as_ptr(), data.len(), false) }
}

fn drain(view: &mut GxView) -> bool {
    // SAFETY: the caller owns the live handle.
    unsafe { gx_drain(view) }
}

fn resume(view: &mut GxView) -> bool {
    // SAFETY: the caller owns the live handle.
    unsafe { gx_resume(view) }
}

#[test]
fn rejects_incompatible_frames_and_invalid_handles_before_starting() {
    let pane = b"0123456789abcdef0123456789abcdef";
    let size = size_of::<GxFrame>();
    // SAFETY: valid slice lengths or explicitly supported null inputs.
    unsafe {
        assert!(gx_open(GX_ABI + 1, size, pane.as_ptr(), pane.len(), GX_VIEW).is_null());
        assert!(gx_open(GX_ABI, size - 1, pane.as_ptr(), pane.len(), GX_WRITER).is_null());
        assert!(gx_open(GX_ABI, size, pane.as_ptr(), pane.len(), GX_RELEASED).is_null());
        assert!(gx_open(GX_ABI, size, ptr::null(), pane.len(), GX_VIEW).is_null());
        assert!(gx_open(GX_ABI, size, [0xff; 32].as_ptr(), 32, GX_IDLE).is_null());
        assert!(gx_open(GX_ABI, size, [b'0'; 32].as_ptr(), 32, GX_VIEW).is_null());
        assert!(gx_open(GX_ABI, size, pane.as_ptr(), pane.len(), GX_SELECTED).is_null());
        let target = serde_json::to_vec(&screen(1).target).unwrap();
        assert!(gx_open(GX_ABI, size, target.as_ptr(), target.len(), GX_SELECTED).is_null());
        for mode in [GX_TEMP_VIEW, GX_TEMP_WRITER] {
            assert!(gx_open(GX_ABI, size, pane.as_ptr(), pane.len(), mode).is_null());
            assert!(gx_open(GX_ABI, size, target.as_ptr(), target.len(), mode).is_null());
        }
        assert!(gx_open(GX_ABI, size, target.as_ptr(), target.len(), GX_WRITER).is_null());
        for mode in [GX_BOUND_VIEW, GX_BOUND_WRITER, GX_BOUND_IDLE] {
            assert!(gx_open(GX_ABI, size, pane.as_ptr(), pane.len(), mode).is_null());
            assert!(gx_open(GX_ABI, size, target.as_ptr(), target.len() - 1, mode).is_null());
        }
        assert_eq!(gx_notify_fd(ptr::null()), -1);
        assert_eq!(gx_reconnect(ptr::null_mut()), -1);
        assert_eq!(sizing::gx_size_control(ptr::null()), -1);
        assert!(!gx_take(
            ptr::null_mut(),
            MaybeUninit::uninit().as_mut_ptr()
        ));
        assert!(!gx_send(ptr::null_mut(), pane.as_ptr(), pane.len()));
        assert!(!gx_drain(ptr::null_mut()));
        assert!(!gx_resume(ptr::null_mut()));
        gx_close(ptr::null_mut());
    }
}

#[test]
fn hidden_projection_wakes_on_reveal_faster_policy_or_close_without_delaying_input() {
    for (interval, active) in [(Some(0), true), (Some(125), true), (None, false)] {
        let mut view = GxView::new().unwrap();
        let reader = Arc::clone(&view.mailbox);
        reader.publish(Some(screen(1)), Some((GX_WRITER, String::new())));
        assert_eq!(take(&mut view).state, GX_WRITER);
        // SAFETY: the caller owns the view, the worker only holds its mailbox.
        unsafe { gx_projection_interval(&view, 1000) };
        let (tx, rx) = mpsc::channel();
        let worker = thread::spawn(move || {
            tx.send(None).unwrap();
            tx.send(Some(reader.next_projection())).unwrap();
        });
        assert_eq!(rx.recv().unwrap(), None);
        assert!(send(&mut view, b"typed"));
        assert_eq!(&*view.mailbox.next_input().unwrap().bytes, b"typed");
        assert_eq!(
            rx.recv_timeout(Duration::from_millis(30)),
            Err(mpsc::RecvTimeoutError::Timeout)
        );
        if let Some(ms) = interval {
            // SAFETY: the view is still borrowed only on this thread.
            unsafe { gx_projection_interval(&view, ms) };
        } else {
            view.mailbox.close();
        }
        assert_eq!(
            rx.recv_timeout(Duration::from_millis(600)).unwrap(),
            Some(active)
        );
        worker.join().unwrap();
    }
}

#[test]
fn hidden_reader_cannot_cancel_a_pending_grant_or_survive_as_an_input_route() {
    let target = serde_json::to_vec(&screen(1).target).unwrap();
    for mode in [GX_COLD_VIEW, GX_COLD_IDLE] {
        // SAFETY: bounded address and an exclusively owned, unobserved handle.
        unsafe {
            let ptr = gx_open(
                GX_ABI,
                size_of::<GxFrame>(),
                target.as_ptr(),
                target.len(),
                mode,
            );
            assert!(!ptr.is_null());
            assert_eq!(gx_notify_fd(ptr), -1);
            assert!(!gx_resume(ptr));
            assert!(!gx_send(ptr, b"x".as_ptr(), 1));
            gx_close(ptr);
            assert!(gx_open(GX_ABI, size_of::<GxFrame>(), target.as_ptr(), 32, mode).is_null());
        }
    }
    let mut v = GxView::new().unwrap();
    v.bound = Some(screen(1).target);
    v.cold = true;
    let m = Arc::clone(&v.mailbox);
    m.publish(Some(screen(1)), Some((GX_IDLE, String::new())));
    let cut = take(&mut v);
    assert!(m.request(GX_IDLE));
    // SAFETY: the notifier is not installed; no concurrent access to v.
    unsafe {
        assert!(!gx_suspend(&mut v));
        m.publish(None, Some((GX_WRITER, String::new())));
        assert!(!gx_suspend(&mut v)); // Qt still sees Idle.
        assert_eq!(take(&mut v).state, GX_WRITER);
        assert!(send(&mut v, b"once"));
        assert!(!gx_suspend(&mut v));
        assert_eq!(&*m.next_input().unwrap().bytes, b"once");
        assert_eq!(cut.frame, 1);
    }
}

#[test]
fn suspending_a_reader_keeps_its_cut_but_not_a_late_delivery() {
    let mut v = GxView::new().unwrap();
    v.bound = Some(screen(1).target);
    let m = Arc::clone(&v.mailbox);
    m.publish(Some(screen(1)), Some((GX_IDLE, String::new())));
    let cut = take(&mut v);
    // SAFETY: no notifier installed; suspension preserves the borrowed rows.
    unsafe {
        assert!(!gx_suspend(&mut v)); // A pinned warm reader remains connected.
        v.cold = true;
        assert!(gx_suspend(&mut v));
        m.publish(Some(screen(2)), None);
        assert_eq!(gx_notify_fd(&v), -1);
        assert!(!gx_resume(&mut v));
        assert!(v.take().is_none());
        let row = &*cut.rows;
        assert_eq!(slice::from_raw_parts(row.text, row.len), b"row 1");
    }
}

#[test]
fn output_position_requires_the_delivered_occupant() {
    let mut view = GxView::new().unwrap();
    let grid = screen(42);
    let matches = |view: &GxView, target: Target| {
        let json = serde_json::to_vec(&target).unwrap();
        // SAFETY: both borrows cover the synchronous call.
        unsafe { gx_matches_target(view, json.as_ptr(), json.len()) }
    };
    let mut target = grid.target;
    view.mailbox
        .publish(Some(grid), Some((GX_IDLE, String::new())));
    assert!(!matches(&view, target));
    take(&mut view);
    assert!(matches(&view, target));
    target.occupant = Revision(2);
    assert!(!matches(&view, target));
    target.occupant = Revision(1);
    target.instance.keeper = KeeperId::new(7).unwrap();
    assert!(!matches(&view, target));
}

#[test]
fn lost_observer_discards_undispatched_terminal_change() {
    let mut view = GxView::new().unwrap();
    view.mailbox.maintenance_supported.set(true).unwrap();
    view.mailbox
        .publish(Some(screen(1)), Some((GX_WRITER, String::new())));
    take(&mut view);
    // SAFETY: synchronous borrow of the original view.
    assert!(unsafe { gx_maintain(&mut view, 1, 3) });
    view.mailbox.publish(None, Some((GX_ERROR, "lost".into())));
    assert!(view.mailbox.next_input().is_none());
    assert!(view.mailbox.uncertain());
    assert_eq!(take(&mut view).maintenance, 0);
}

#[test]
fn terminal_changes_exclude_inflight_input_and_require_a_receipt() {
    let mut view = GxView::new().unwrap();
    let m = Arc::clone(&view.mailbox);
    m.publish(Some(screen(0)), Some((GX_WRITER, String::new())));
    take(&mut view);
    // SAFETY: live view before and after independent feature negotiation.
    assert!(!unsafe { gx_maintain(&mut view, 0, 1) });
    m.maintenance_supported.set(true).unwrap();
    m.prompt_clear_supported.set(false).unwrap();
    // SAFETY: the base capability doesn't authorize prompt clearing.
    assert!(!unsafe { gx_maintain(&mut view, 0, 4) });
    // SAFETY: live view on the calling thread; no borrowed buffers escape.
    let clear = |v: &mut GxView, cut| unsafe { gx_maintain(v, cut, 1) };
    assert!(send(&mut view, b"x"));
    m.next_input().unwrap();
    assert!(!clear(&mut view, 0));
    m.written(1, Ok(1)).unwrap();
    m.publish(Some(screen(1)), None);
    assert!(!clear(&mut view, 0));
    take(&mut view);
    assert!(!clear(&mut view, 0));
    assert!(clear(&mut view, 1));
    assert!(matches!(
        m.next_input().unwrap().delivery,
        Delivery::Maintain(Revision(1), Maintenance::Clear)
    ));
    assert!(!send(&mut view, b"x"));
    assert!(!drain(&mut view));
    m.publish(Some(screen(2)), None);
    assert_eq!(take(&mut view).maintenance, 0);
    assert!(!clear(&mut view, 2));
    m.maintained(1);
    m.publish(Some(screen(3)), None);
    assert!(!send(&mut view, b"y"));
    assert_eq!(take(&mut view).maintenance, 1);
    assert!(send(&mut view, b"y"));
    m.publish(Some(screen(4)), None);
    assert_eq!(take(&mut view).maintenance, 0);
}

#[test]
fn pointer_motion_coalesces_only_until_an_intervening_gesture() {
    let mut view = GxView::new().unwrap();
    let mut cut = screen(1);
    Arc::get_mut(&mut cut).unwrap().mouse = Some(MouseRoute {
        epoch: Revision(7),
        tracking: 4,
        pixels: false,
    });
    view.mailbox
        .publish(Some(cut), Some((GX_WRITER, String::new())));
    let frame = take(&mut view);
    assert_eq!(frame.mouse_epoch, 7);
    let motion = |view: &mut GxView, epoch, col| {
        let mut packet = [0; MouseEvent::LEN];
        packet[7] = epoch;
        packet[8] = 3;
        packet[12] = col;
        // SAFETY: synchronous call with a live handle and a full pointer record.
        unsafe { gx_mouse(view, packet.as_ptr(), packet.len()) }
    };
    assert!(!motion(&mut view, 6, 2));
    assert!(!motion(&mut view, 7, 80));
    assert!(motion(&mut view, 7, 2));
    assert!(motion(&mut view, 7, 3));
    assert!(send(&mut view, b"x"));
    assert!(motion(&mut view, 7, 4));
    assert!(drain(&mut view));
    let next = || view.mailbox.next_input().unwrap().bytes;
    assert_eq!(MouseEvent::parse(&next()).unwrap().col, 3);
    assert_eq!(&*next(), b"x");
    assert_eq!(MouseEvent::parse(&next()).unwrap().col, 4);
    assert!(view.mailbox.next_input().is_none());
}

#[test]
fn coalescing_preserves_borrow_and_independent_reason_changes() {
    let mut view = GxView::new().unwrap();
    let mailbox = Arc::clone(&view.mailbox);
    let mut initial = screen(0);
    Arc::get_mut(&mut initial).unwrap().images = Some(Arc::new(ImageUpdate::Draw(ImageScene {
        cell: CellPixels {
            width: 8,
            height: 16,
        },
        sources: vec![Raster {
            width: 1,
            height: 1,
            channels: 3,
            pixels: Arc::new(vec![210, 120, 85]),
        }],
        placements: vec![ImagePlacement {
            source: 0,
            x: 16,
            y: 0,
            w: 24,
            h: 16,
            sx: 0,
            sy: 0,
            sw: 1,
            sh: 1,
            layer: 2,
        }],
    })));
    let mut reused = screen(1);
    Arc::get_mut(&mut reused).unwrap().images = initial.images.clone();
    mailbox.publish(Some(initial), Some((GX_VIEW, "busy".into())));
    let original = take(&mut view);
    assert_ne!(original.image_revision, 0);
    mailbox.publish(Some(reused), None);
    let first = take(&mut view);
    assert_eq!(first.image_count, 1);
    assert_eq!(first.image_revision, original.image_revision);
    assert!(!readable(&view));
    assert!(!send(&mut view, b"x"));
    mailbox.publish(Some(screen(2)), None);
    mailbox.publish(Some(screen(3)), None);
    mailbox.publish(None, Some((GX_ERROR, "offline".into())));
    // SAFETY: no further take or close since first. Publishing, including a
    // terminal transition, must not free either borrowed buffer.
    unsafe {
        let row = &*first.rows;
        assert_eq!(slice::from_raw_parts(row.text, row.len), b"row 1");
        let image = &*first.images;
        assert_eq!(slice::from_raw_parts(image.pixels, 3), &[210, 120, 85]);
        assert_eq!((image.x, image.w, image.h), (16, 24, 16));
        assert_eq!(
            slice::from_raw_parts(first.reason, first.reason_len),
            b"busy"
        );
    }
    assert!(readable(&view));
    let last = take(&mut view);
    assert_eq!((last.frame, last.state), (3, GX_ERROR));
    assert_eq!(last.image_count, 0);
    assert_ne!(last.image_revision, first.image_revision);
    // SAFETY: last is the current frame on the live handle.
    unsafe {
        let row = &*last.rows;
        assert_eq!(slice::from_raw_parts(row.text, row.len), b"row 3");
        assert_eq!(
            slice::from_raw_parts(last.reason, last.reason_len),
            b"offline"
        );
    }
    assert!(!readable(&view));
    assert!(view.take().is_none());
}

#[test]
fn racing_publish_is_consumed_or_rearms_the_fd() {
    let mut view = GxView::new().unwrap();
    let mailbox = Arc::clone(&view.mailbox);
    let barrier = Barrier::new(2);
    let frame = thread::scope(|scope| {
        scope.spawn(|| {
            barrier.wait();
            mailbox.publish(Some(screen(2)), None);
        });
        mailbox.publish(Some(screen(1)), None);
        barrier.wait();
        take(&mut view).frame
    });
    if frame == 1 {
        assert!(readable(&view));
        assert_eq!(take(&mut view).frame, 2);
    } else {
        assert_eq!(frame, 2);
    }
    assert!(!readable(&view));
}

#[test]
fn queued_input_is_owned_bounded_and_fenced_before_the_next_take() {
    let mut view = GxView::new().unwrap();
    let m = Arc::clone(&view.mailbox);
    m.publish(Some(screen(7)), Some((GX_WRITER, String::new())));
    assert!(!send(&mut view, b"not yet"));
    assert_eq!(take(&mut view).state, GX_WRITER);
    assert!(!send(&mut view, b""));
    assert!(!send(&mut view, &[1; INPUT_MAX + 1]));
    let mut bytes = [1; INPUT_MAX];
    assert!(send(&mut view, &bytes));
    bytes.fill(2);
    let writing = m.next_input().unwrap().bytes;
    assert!(writing.iter().all(|b| *b == 1));
    for _ in 0..3 {
        assert!(send(&mut view, &bytes));
    }
    assert!(!send(&mut view, b"x"));
    m.written(writing.len(), Ok(writing.len())).unwrap();
    assert!(send(&mut view, b"y"));
    m.publish(None, Some((GX_VIEW, "grant lost".into())));
    assert!(!send(&mut view, b"z"));
    let frame = take(&mut view);
    assert_eq!((frame.frame, frame.state), (7, GX_VIEW));
    m.publish(Some(screen(8)), None);
    assert_eq!(take(&mut view).state, GX_VIEW);
    let mut final_screen = screen(9);
    Arc::get_mut(&mut final_screen).unwrap().finished = true;
    m.publish(Some(final_screen), None);
    assert_eq!(take(&mut view).state, GX_FINISHED);
    assert!(m.next_input().is_none());
}

#[test]
fn voluntary_release_requires_an_idle_writer_with_the_same_attachment() {
    fn scope(view: &GxView) -> serde_json::Value {
        let mut bytes = [0; 1024];
        // SAFETY: the borrowed view and full output array live through the call.
        let size = unsafe { gx_control_scope(view, bytes.as_mut_ptr()) };
        serde_json::from_slice(&bytes[..size]).unwrap()
    }
    let mut view = GxView::new().unwrap();
    let m = Arc::clone(&view.mailbox);
    let writer = ViewId::new(9).unwrap();
    m.acquired(writer);
    m.publish(Some(screen(1)), Some((GX_WRITER, String::new())));
    take(&mut view);
    assert_eq!(scope(&view)["writer"], writer.to_string());
    assert!(paste(&mut view, b"private"));
    assert_eq!(scope(&view)["idle"], false);
    let gesture = m.next_input().unwrap();
    assert_eq!(scope(&view)["idle"], false);
    let n = gesture.bytes.len();
    m.written(n, Ok(n)).unwrap();
    assert_eq!(scope(&view)["idle"], true);
    assert!(drain(&mut view));
    assert_eq!(scope(&view)["idle"], false);
    m.writer_done(Ok(()));
    assert!(scope(&view)["writer"].is_null());
    take(&mut view);
    assert!(resume(&mut view));
    m.acquired(ViewId::new(10).unwrap());
    m.publish(None, Some((GX_WRITER, String::new())));
    assert_eq!(scope(&view)["idle"], false);
    take(&mut view);
    assert_ne!(scope(&view)["writer"], writer.to_string());
    assert_eq!(scope(&view)["idle"], true);
    m.publish(None, Some((GX_ERROR, "lost".into())));
    assert!(scope(&view)["writer"].is_null());
    assert_eq!(scope(&view)["idle"], false);
}

#[test]
fn drain_fences_input_but_finishes_in_flight_and_queued_gestures_in_order() {
    let mut view = GxView::new().unwrap();
    let m = Arc::clone(&view.mailbox);
    assert!(!drain(&mut view));
    assert!(!resume(&mut view));
    m.publish(Some(screen(1)), Some((GX_WRITER, String::new())));
    assert!(!drain(&mut view));
    assert_eq!(take(&mut view).state, GX_WRITER);
    assert!(send(&mut view, b"first"));
    let first = m.next_input().unwrap();
    assert!(paste(&mut view, b"second"));
    assert!(send(&mut view, b"third"));
    assert!(drain(&mut view));
    assert!(!send(&mut view, b"late"));
    assert!(!paste(&mut view, b"late"));
    assert!(!drain(&mut view));
    assert!(!resume(&mut view));
    assert!(!readable(&view));
    m.publish(Some(screen(2)), None);
    assert_eq!(take(&mut view).state, GX_WRITER);
    assert!(!send(&mut view, b"late"));
    assert!(!paste(&mut view, b"late"));
    assert_eq!(&*first.bytes, b"first");
    m.written(5, Ok(5)).unwrap();
    let second = m.next_input().unwrap();
    assert_eq!(
        (&*second.bytes, second.delivery),
        (&b"second"[..], Delivery::Paste(false))
    );
    m.written(6, Ok(6)).unwrap();
    let third = m.next_input().unwrap();
    assert_eq!(
        (&*third.bytes, third.delivery),
        (&b"third"[..], Delivery::Bytes)
    );
    m.written(5, Ok(5)).unwrap();
    assert!(m.next_input().is_none());
    assert!(!readable(&view));
    m.writer_done(Ok(()));
    assert!(readable(&view));
    assert!(!send(&mut view, b"late"));
    assert!(!drain(&mut view));
    assert!(!resume(&mut view));
    let released = take(&mut view);
    assert_eq!((released.frame, released.state), (2, GX_RELEASED));
}

#[test]
fn resume_requires_a_seen_release_and_one_request_per_grant_attempt() {
    let mut view = GxView::new().unwrap();
    let m = Arc::clone(&view.mailbox);
    m.publish(Some(screen(1)), Some((GX_WRITER, String::new())));
    take(&mut view);
    assert!(drain(&mut view));
    assert!(m.next_input().is_none());
    m.writer_done(Ok(()));
    assert_eq!(take(&mut view).state, GX_RELEASED);
    assert!(resume(&mut view));
    assert!(!resume(&mut view));
    assert!(m.wait_resume());
    m.publish(None, Some((GX_RELEASED, "writer busy".into())));
    assert!(readable(&view));
    assert!(!resume(&mut view));
    m.publish(Some(screen(2)), None);
    let denied = take(&mut view);
    assert_eq!((denied.state, denied.frame), (GX_RELEASED, 2));
    assert_eq!(view.reason, "writer busy");
    assert!(!send(&mut view, b"late"));
    m.publish(Some(screen(3)), None);
    assert!(resume(&mut view));
    assert!(m.wait_resume());
    let pending = take(&mut view);
    assert_eq!((pending.state, pending.reason_len), (GX_RELEASED, 0));
    assert!(!resume(&mut view));
    assert!(!paste(&mut view, b"late"));
    m.publish(None, Some((GX_WRITER, String::new())));
    assert!(!send(&mut view, b"too early"));
    assert!(!paste(&mut view, b"too early"));
    assert!(!drain(&mut view));
    assert!(!resume(&mut view));
    let granted = take(&mut view);
    assert_eq!(
        (granted.state, granted.frame, granted.reason_len),
        (GX_WRITER, 3, 0)
    );
    assert!(send(&mut view, b"fresh"));
    assert!(drain(&mut view));
    assert_eq!(&*m.next_input().unwrap().bytes, b"fresh");
    m.written(5, Ok(5)).unwrap();
    assert!(m.next_input().is_none());
}

#[test]
fn failed_receipts_and_detach_never_offer_resume_or_replay() {
    for receipt in [Ok(1), Err(io::ErrorKind::BrokenPipe.into()), Ok(2)] {
        let mut view = GxView::new().unwrap();
        let m = Arc::clone(&view.mailbox);
        m.publish(Some(screen(1)), Some((GX_WRITER, String::new())));
        take(&mut view);
        assert!(send(&mut view, b"ab"));
        let first = m.next_input().unwrap();
        if !matches!(receipt, Ok(2)) {
            assert!(send(&mut view, b"discard"));
        }
        assert!(drain(&mut view));
        let result = m.written(first.bytes.len(), receipt).and_then(|()| {
            assert!(m.next_input().is_none());
            Err(io::Error::other("detach refused"))
        });
        m.writer_done(result);
        assert!(!send(&mut view, b"late"));
        assert!(!drain(&mut view));
        m.publish(Some(screen(2)), None);
        assert_eq!(take(&mut view).state, GX_VIEW);
        assert!(!view.reason.is_empty());
        assert!(!resume(&mut view));
        assert!(!m.wait_resume());
    }
}

#[test]
fn terminal_and_close_win_over_late_receipts_and_detach() {
    for outcome in [GX_ERROR, GX_FINISHED, 0] {
        let mut view = GxView::new().unwrap();
        let m = Arc::clone(&view.mailbox);
        m.publish(Some(screen(1)), Some((GX_WRITER, String::new())));
        take(&mut view);
        assert!(send(&mut view, b"x"));
        let first = m.next_input().unwrap();
        assert!(send(&mut view, b"discard"));
        assert!(drain(&mut view));
        match outcome {
            GX_ERROR => m.publish(None, Some((GX_ERROR, "offline".into()))),
            GX_FINISHED => {
                let mut last = screen(2);
                Arc::get_mut(&mut last).unwrap().finished = true;
                m.publish(Some(last), None);
            }
            _ => m.close(),
        }
        m.written(first.bytes.len(), Ok(1)).unwrap();
        assert!(m.next_input().is_none());
        m.writer_done(Ok(()));
        assert!(!m.wait_resume());
        if outcome == 0 {
            assert!(view.take().is_none());
        } else {
            assert_eq!(take(&mut view).state, outcome);
            assert!(view.reason.contains("unconfirmed"));
            assert!(!resume(&mut view));
        }
    }
}

#[test]
fn reader_loss_cannot_clear_uncertain_writer_delivery_or_detach() {
    for failure_first in [true, false] {
        for queued in [true, false] {
            let mut view = GxView::new().unwrap();
            let m = Arc::clone(&view.mailbox);
            m.publish(Some(screen(4)), Some((GX_WRITER, String::new())));
            take(&mut view);
            if queued {
                assert!(send(&mut view, b"typed"));
                m.next_input().unwrap();
            } else {
                assert!(drain(&mut view));
                assert!(m.next_input().is_none());
            }
            let fail = || m.writer_done(Err(io::ErrorKind::BrokenPipe.into()));
            if failure_first {
                fail();
            }
            m.publish(None, Some((GX_ERROR, "reader lost".into())));
            if !failure_first {
                fail();
            }
            assert_eq!(take(&mut view).state, GX_ERROR);
            assert!(m.uncertain());
            assert!(!send(&mut view, b"more"));
            assert!(!resume(&mut view));
        }
    }
}

#[test]
fn close_cancels_released_worker_waiting_for_a_manual_request() {
    let mut view = GxView::new().unwrap();
    let m = Arc::clone(&view.mailbox);
    m.publish(Some(screen(1)), Some((GX_WRITER, String::new())));
    take(&mut view);
    assert!(drain(&mut view));
    m.writer_done(Ok(()));
    assert_eq!(take(&mut view).state, GX_RELEASED);
    let (tx, rx) = mpsc::channel();
    let done = thread::spawn(move || tx.send(m.wait_resume()).unwrap());
    drop(view);
    assert!(!rx.recv_timeout(Duration::from_secs(2)).unwrap());
    done.join().unwrap();
}

#[test]
fn close_cancels_waiting_input_and_rejects_late_frames() {
    let view = Box::new(GxView::new().unwrap());
    let mailbox = Arc::clone(&view.mailbox);
    mailbox.publish(Some(screen(1)), Some((GX_WRITER, String::new())));
    let worker = Arc::clone(&mailbox);
    let (tx, rx) = mpsc::channel();
    let done = thread::spawn(move || tx.send(worker.next_input()).unwrap());
    // SAFETY: transfer the only owning handle exactly once, without a notifier.
    unsafe { gx_close(Box::into_raw(view)) };
    assert!(rx.recv_timeout(Duration::from_secs(2)).unwrap().is_none());
    done.join().unwrap();
    mailbox.publish(Some(screen(2)), None);
    assert_eq!(mailbox.fd(), -1);
    assert!(!mailbox.active());
    assert!(mailbox.take().is_none());
}
