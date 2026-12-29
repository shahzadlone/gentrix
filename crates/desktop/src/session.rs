//! Each worker owns its connection. The target is resolved once, never on a retry.
use super::{GX_ERROR, GX_VIEW, GX_WRITER, Mailbox};
use gentrix_client::{Client, Snapshot, View};
use gentrix_protocol::{PaneId, Right, Selector, Target};
use std::{io, panic, sync::Arc, thread};

pub(super) fn start(mailbox: Arc<Mailbox>, pane: PaneId, writer: bool) -> io::Result<()> {
    thread::Builder::new()
        .name("gx-view".into())
        .spawn(move || {
            let result = panic::catch_unwind(|| observe(&mailbox, pane, writer));
            let reason = match result {
                Ok(Ok(())) => return,
                Ok(Err(e)) => format!("View unavailable: {e}"),
                Err(_) => "View worker stopped unexpectedly".into(),
            };
            mailbox.publish(None, Some((GX_ERROR, reason)));
        })?;
    Ok(())
}

fn observe(mailbox: &Arc<Mailbox>, pane: PaneId, writer: bool) -> io::Result<()> {
    if !mailbox.active() {
        return Ok(());
    }
    let mut reader = Client::connect()?;
    if !mailbox.active() {
        return Ok(());
    }
    let target = reader.resolve(Selector::Pane(pane))?.target;
    let mut after = None;
    // A quiet watch expires in five seconds. Only this reader can outlive an
    // idle view for that interval; it holds no grant or borrowed UI data.
    while mailbox.active() {
        let Some(mut screen) = reader.snapshot(target, after)? else {
            if after.is_none() {
                return Err(io::Error::other("missing initial snapshot"));
            }
            continue;
        };
        if !mailbox.active() {
            break;
        }
        pad_cursor(&mut screen)?;
        let status = if writer && after.is_none() && !screen.finished {
            Some(match start_writer(mailbox, target) {
                Ok(()) => (GX_WRITER, String::new()),
                Err(e) => (GX_VIEW, format!("Input unavailable: {e}")),
            })
        } else {
            None
        };
        after = Some(screen.frame);
        mailbox.publish(Some(screen), status);
    }
    Ok(())
}

// Capture trims trailing ASCII spaces. Restore just the blank columns needed
// to represent the keeper's insertion point in the native UTF-16 row.
fn pad_cursor(screen: &mut Snapshot) -> io::Result<()> {
    let (x, y, offset) = match (screen.cursor, screen.cursor_utf16) {
        (None, None) => return Ok(()),
        (Some((x, y)), Some(offset)) => (x, y, offset as usize),
        _ => return Err(io::ErrorKind::InvalidData.into()),
    };
    let mut rows = screen.text.split('\n');
    let mut start = 0;
    for _ in 0..y {
        start += rows.next().ok_or(io::ErrorKind::InvalidData)?.len() + 1;
    }
    let row = rows.next().ok_or(io::ErrorKind::InvalidData)?;
    let gap = offset.saturating_sub(row.encode_utf16().count());
    if gap != 0 {
        let blanks = str::from_utf8(&[b' '; 512]).unwrap();
        if gap > usize::from(x) || gap > blanks.len() {
            return Err(io::ErrorKind::InvalidData.into());
        }
        screen.text.insert_str(start + row.len(), &blanks[..gap]);
    }
    Ok(())
}

fn start_writer(mailbox: &Arc<Mailbox>, target: Target) -> io::Result<()> {
    let mut view = Client::connect()?.attach(target)?;
    if !mailbox.active() {
        return Err(io::ErrorKind::Interrupted.into());
    }
    view.grant(Right::Write)?;
    if !mailbox.active() {
        return Err(io::ErrorKind::Interrupted.into());
    }
    let mailbox = Arc::clone(mailbox);
    thread::Builder::new()
        .name("gx-input".into())
        .spawn(move || {
            let result = panic::catch_unwind(|| deliver(&mailbox, view));
            let reason = match result {
                Ok(Ok(())) => return,
                Ok(Err(e)) => format!("Input stopped: {e}"),
                Err(_) => "Input worker stopped; delivery uncertain".into(),
            };
            // The independent projection remains useful. Never acquire another
            // generation or send any queued bytes after an uncertain receipt.
            mailbox.publish(None, Some((GX_VIEW, reason)));
        })?;
    Ok(())
}

fn deliver(mailbox: &Mailbox, mut view: View) -> io::Result<()> {
    while let Some(bytes) = mailbox.next_input() {
        let n = view
            .send(&bytes)
            .map_err(|e| io::Error::other(format!("delivery uncertain ({e}); not retried")))?;
        if n != bytes.len() {
            return Err(io::Error::other(format!(
                "{n} of {} bytes written; not retried",
                bytes.len()
            )));
        }
        mailbox.written(bytes.len());
    }
    view.detach()
}

#[test]
fn native_cursor_pads_only_the_active_row_after_clusters() -> io::Result<()> {
    let mut screen = Snapshot {
        frame: gentrix_protocol::Revision(1),
        text: "first\n界e\u{301}\nlast".into(),
        cursor: Some((5, 1)),
        cursor_utf16: Some(5),
        finished: false,
    };
    pad_cursor(&mut screen)?;
    assert_eq!(screen.text, "first\n界e\u{301}  \nlast");
    screen.cursor_utf16 = Some(u32::MAX);
    assert_eq!(
        pad_cursor(&mut screen).unwrap_err().kind(),
        io::ErrorKind::InvalidData
    );
    Ok(())
}
