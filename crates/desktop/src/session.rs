//! Each worker owns its connection. The target is resolved once, never on a retry.
use super::{GX_ERROR, GX_IDLE, GX_RELEASED, GX_VIEW, GX_WRITER, Mailbox};
use gentrix_client::{Client, View};
use gentrix_protocol::{PaneId, Right, Selector, Target};
use std::{io, panic, sync::Arc, thread};

pub(super) fn start(mailbox: Arc<Mailbox>, pane: PaneId, access: u32) -> io::Result<()> {
    thread::Builder::new()
        .name("gx-view".into())
        .spawn(move || {
            let result = panic::catch_unwind(|| observe(&mailbox, pane, access));
            let reason = match result {
                Ok(Ok(())) => return,
                Ok(Err(e)) => format!("View unavailable: {e}"),
                Err(_) => "View worker stopped unexpectedly".into(),
            };
            mailbox.publish(None, Some((GX_ERROR, reason)));
        })?;
    Ok(())
}

fn observe(mailbox: &Arc<Mailbox>, pane: PaneId, access: u32) -> io::Result<()> {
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
        let status = if prior.is_none() && !screen.finished {
            match access {
                GX_IDLE => Some((GX_IDLE, String::new())),
                GX_WRITER => Some(match start_writer(mailbox, target) {
                    Ok(()) => (GX_WRITER, String::new()),
                    Err(e) => (GX_IDLE, format!("Input unavailable: {e}")),
                }),
                _ => None,
            }
        } else {
            None
        };
        let screen = Arc::new(screen);
        prior = Some(Arc::clone(&screen));
        mailbox.publish(Some(screen), status);
    }
    Ok(())
}

fn acquire(mailbox: &Mailbox, target: Target) -> io::Result<View> {
    let mut view = Client::connect()?.attach(target)?;
    if !mailbox.active() {
        return Err(io::ErrorKind::Interrupted.into());
    }
    view.grant(Right::Write)?;
    if !mailbox.active() {
        return Err(io::ErrorKind::Interrupted.into());
    }
    Ok(view)
}

// An imported terminal has no idle writer connection or worker. Only an
// explicit Request input starts the acquire, against the displayed target.
pub(super) fn claim(mailbox: &Arc<Mailbox>, target: Target) {
    let worker = Arc::clone(mailbox);
    let request = thread::Builder::new()
        .name("gx-input".into())
        .spawn(
            move || match panic::catch_unwind(|| acquire(&worker, target)) {
                Ok(Ok(view)) => {
                    worker.publish(None, Some((GX_WRITER, String::new())));
                    serve_writer(&worker, target, view);
                }
                Ok(Err(e)) => {
                    worker.publish(None, Some((GX_IDLE, format!("Input unavailable: {e}"))))
                }
                Err(_) => worker.publish(
                    None,
                    Some((GX_VIEW, "Input request stopped unexpectedly".into())),
                ),
            },
        );
    if let Err(e) = request {
        mailbox.publish(None, Some((GX_IDLE, format!("Input unavailable: {e}"))));
    }
}

fn start_writer(mailbox: &Arc<Mailbox>, target: Target) -> io::Result<()> {
    let view = acquire(mailbox, target)?;
    let mailbox = Arc::clone(mailbox);
    thread::Builder::new()
        .name("gx-input".into())
        .spawn(move || serve_writer(&mailbox, target, view))?;
    Ok(())
}

fn serve_writer(mailbox: &Mailbox, target: Target, view: View) {
    if panic::catch_unwind(|| write_loop(mailbox, target, view)).is_err() {
        let reason = "Input worker stopped; delivery uncertain".into();
        mailbox.publish(None, Some((GX_VIEW, reason)));
    }
}

fn write_loop(mailbox: &Mailbox, target: Target, mut view: View) {
    loop {
        mailbox.writer_done(deliver(mailbox, view));
        // Keep only the exact resolved target while released, not a connection.
        // Each attempt needs a new explicit request, including after a refusal.
        loop {
            if !mailbox.wait_resume() {
                return;
            }
            match acquire(mailbox, target) {
                Ok(fresh) => {
                    view = fresh;
                    mailbox.publish(None, Some((GX_WRITER, String::new())));
                    break;
                }
                Err(e) => {
                    let reason =
                        format!("Input unavailable: {e}. Try Resume again when available.");
                    mailbox.publish(None, Some((GX_RELEASED, reason)));
                }
            }
        }
    }
}

fn deliver(mailbox: &Mailbox, mut view: View) -> io::Result<()> {
    while let Some(gesture) = mailbox.next_input() {
        let bytes = gesture.bytes;
        let receipt = match gesture.paste {
            Some(bracketed) => view.paste(&bytes, bracketed),
            None => view.send(&bytes),
        };
        mailbox.written(bytes.len(), receipt)?;
    }
    view.detach()
}
