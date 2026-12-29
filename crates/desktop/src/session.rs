//! Each worker owns its connection. The target is resolved once, never on a retry.
use super::{GX_ERROR, GX_VIEW, GX_WRITER, Mailbox};
use gentrix_client::{Client, View};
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
    let mut prior = None;
    // A quiet watch expires in five seconds. Only this reader can outlive an
    // idle view for that interval; it holds no grant or borrowed UI data.
    while mailbox.active() {
        let Some(screen) = reader.viewport(target, prior.as_deref())? else {
            continue;
        };
        if !mailbox.active() {
            break;
        }
        let status = if writer && prior.is_none() && !screen.finished {
            Some(match start_writer(mailbox, target) {
                Ok(()) => (GX_WRITER, String::new()),
                Err(e) => (GX_VIEW, format!("Input unavailable: {e}")),
            })
        } else {
            None
        };
        let screen = Arc::new(screen);
        prior = Some(Arc::clone(&screen));
        mailbox.publish(Some(screen), status);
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
    while let Some(gesture) = mailbox.next_input() {
        let bytes = gesture.bytes;
        let n = match gesture.paste {
            Some(bracketed) => view.paste(&bytes, bracketed),
            None => view.send(&bytes),
        }
        .map_err(|e| io::Error::other(format!("delivery not confirmed ({e}); not retried")))?;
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
