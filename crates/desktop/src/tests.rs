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
        geometry: Revision(0),
        parsed: Revision(frame),
        size: Size { cols: 80, rows: 1 },
        rows: vec![Arc::new(DisplayRow {
            changed: Revision(frame),
            text: format!("row {frame}"),
            wrapped: false,
            runs: vec![],
        })],
        cursor: Some(Caret {
            column: 4,
            row: 0,
            utf16: 4,
        }),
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

#[test]
fn rejects_incompatible_frames_and_invalid_handles_before_starting() {
    let pane = b"0123456789abcdef0123456789abcdef";
    let size = size_of::<GxFrame>();
    // SAFETY: valid slice lengths or explicitly supported null inputs.
    unsafe {
        assert!(gx_open(GX_ABI + 1, size, pane.as_ptr(), pane.len(), false).is_null());
        assert!(gx_open(GX_ABI, size - 1, pane.as_ptr(), pane.len(), true).is_null());
        assert!(gx_open(GX_ABI, size, ptr::null(), pane.len(), false).is_null());
        assert!(gx_open(GX_ABI, size, [0xff; 32].as_ptr(), 32, false).is_null());
        assert!(gx_open(GX_ABI, size, [b'0'; 32].as_ptr(), 32, false).is_null());
        assert_eq!(gx_notify_fd(ptr::null()), -1);
        assert!(!gx_take(
            ptr::null_mut(),
            MaybeUninit::uninit().as_mut_ptr()
        ));
        assert!(!gx_send(ptr::null_mut(), pane.as_ptr(), pane.len()));
        gx_close(ptr::null_mut());
    }
}

#[test]
fn coalescing_preserves_borrow_and_independent_reason_changes() {
    let mut view = GxView::new().unwrap();
    let mailbox = Arc::clone(&view.mailbox);
    mailbox.publish(Some(screen(0)), Some((GX_VIEW, "busy".into())));
    let first = take(&mut view);
    assert!(!readable(&view));
    assert!(!send(&mut view, b"x"));
    mailbox.publish(Some(screen(1)), None);
    mailbox.publish(Some(screen(2)), None);
    mailbox.publish(None, Some((GX_ERROR, "offline".into())));
    // SAFETY: no further take or close since first. Publishing, including a
    // terminal transition, must not free either borrowed buffer.
    unsafe {
        let row = &*first.rows;
        assert_eq!(slice::from_raw_parts(row.text, row.len), b"row 0");
        assert_eq!(
            slice::from_raw_parts(first.reason, first.reason_len),
            b"busy"
        );
    }
    assert!(readable(&view));
    let last = take(&mut view);
    assert_eq!((last.frame, last.state), (2, GX_ERROR));
    // SAFETY: last is the current frame on the live handle.
    unsafe {
        let row = &*last.rows;
        assert_eq!(slice::from_raw_parts(row.text, row.len), b"row 2");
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
    m.written(writing.len());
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
