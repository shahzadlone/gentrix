//! Each worker owns its connection. The target is resolved once, never on a retry.
use super::mailbox::Delivery;
use super::{GX_ERROR, GX_IDLE, GX_RELEASED, GX_VIEW, GX_WRITER, Mailbox};
use gentrix_client::{Client, View};
use gentrix_protocol::{
    OperationId, PaneId, Refusal, Revision, Right, Selector, SpaceId, TabId, Target, TaskId,
};
use std::{io, panic, sync::Arc, thread};

#[derive(Clone, Copy)]
pub(super) struct Selection {
    task: TaskId,
    target: Target,
    space: SpaceId,
    tab: TabId,
    revision: Revision,
}

impl Selection {
    pub fn decode(bytes: &[u8]) -> Option<Self> {
        // Local ABI tuple, not an object-framed protocol message.
        let (task, target, space, tab, revision) = serde_json::from_slice(bytes).ok()?;
        Some(Self {
            task,
            target,
            space,
            tab,
            revision,
        })
    }

    fn verify(self, reader: &mut Client) -> io::Result<()> {
        if self.target.instance != reader.instance() {
            return Err(io::Error::other("Original keeper unavailable"));
        }
        let current = reader.resolve(Selector::Task(self.task))?;
        if current.task != self.task
            || current.target != self.target
            || current.space != self.space
            || current.tab != self.tab
            || current.tab_revision != self.revision
            || current.parked
            || current.ended
            || current.closed.is_some()
        {
            return Err(io::Error::other(
                "Destination changed. Search again in the original desk.",
            ));
        }
        Ok(())
    }
}

#[derive(Clone, Copy)]
pub(super) enum Source {
    Open(PaneId, u32),
    Bound(Target, u32),
    Selected(Selection),
    Temporary {
        operation: OperationId,
        target: Target,
        access: u32,
    },
    Reconnect {
        target: Target,
        frame: Revision,
        geometry: Revision,
        parsed: Revision,
        observer: bool,
        uncertain: bool,
        start_node: bool,
    },
}

impl Source {
    fn uncertain(self) -> bool {
        matches!(
            self,
            Self::Reconnect {
                uncertain: true,
                ..
            }
        )
    }
}

const UNCERTAIN: &str = "Prior input unconfirmed · Read-only; nothing retried.";

pub(super) fn start(mailbox: Arc<Mailbox>, source: Source) -> io::Result<()> {
    thread::Builder::new()
        .name("gx-view".into())
        .spawn(move || {
            let result = panic::catch_unwind(|| observe(&mailbox, source));
            let mut reason = match result {
                Ok(Ok(())) => return,
                Ok(Err(e))
                    if matches!(
                        e.kind(),
                        io::ErrorKind::UnexpectedEof
                            | io::ErrorKind::ConnectionReset
                            | io::ErrorKind::BrokenPipe
                    ) =>
                {
                    "View unavailable: connection interrupted".into()
                }
                Ok(Err(e)) => format!("View unavailable: {e}"),
                Err(_) => "View worker stopped unexpectedly".into(),
            };
            if source.uncertain() {
                reason.push(' ');
                reason.push_str(UNCERTAIN);
            }
            mailbox.publish(None, Some((GX_ERROR, reason)));
        })?;
    Ok(())
}

fn observe(mailbox: &Arc<Mailbox>, source: Source) -> io::Result<()> {
    if !mailbox.active() {
        return Ok(());
    }
    let (mut reader, target, access) = match source {
        Source::Open(pane, access) => {
            let mut reader = Client::connect()?;
            let target = reader.resolve(Selector::Pane(pane))?.target;
            (reader, target, access)
        }
        Source::Bound(target, access) => {
            let reader = Client::connect()?;
            if reader.instance() != target.instance {
                return Err(io::Error::other("original keeper changed"));
            }
            // The first viewport and any writer acquisition address this
            // full target. Never resolve an occupant from the tab's name or ID.
            (reader, target, access)
        }
        Source::Selected(selection) => {
            let mut reader = Client::connect()?;
            selection.verify(&mut reader)?;
            (reader, selection.target, GX_VIEW)
        }
        Source::Temporary {
            operation,
            target,
            access,
        } => {
            let mut reader = Client::connect()?;
            // A temporary allocation cannot be moved or rebound. Never
            // resolve an ordinary pane or substitute a replacement keeper.
            if target.instance != reader.instance()
                || !reader
                    .temporaries()?
                    .iter()
                    .any(|s| s.operation == operation && s.target == target)
            {
                return Err(io::Error::other("Original temporary terminal unavailable"));
            }
            (reader, target, access)
        }
        Source::Reconnect {
            target,
            observer,
            uncertain,
            start_node,
            ..
        } => {
            let reader = if start_node {
                Client::reconnect(target.instance)?
            } else {
                // Revealing a cold tab is not an explicit service restart.
                let reader = Client::connect()?;
                if reader.instance() != target.instance {
                    return Err(io::Error::other("original keeper changed"));
                }
                reader
            };
            (
                reader,
                target,
                if observer || uncertain {
                    GX_VIEW
                } else {
                    GX_IDLE
                },
            )
        }
    };
    let _ = mailbox
        .maintenance_supported
        .set(reader.supports("terminal.maintain") && reader.supports("terminal.input"));
    let _ = mailbox
        .prompt_clear_supported
        .set(reader.supports("terminal.clear_prompt") && reader.supports("terminal.input"));
    let _ = mailbox.marked_supported.set(reader.supports("pane.marked"));
    let _ = mailbox.link_supported.set(reader.supports("pane.link"));
    // Only the grant-free reader is interruptible. Closing a view must not
    // abort an in-flight writer receipt or race a new watch into existence.
    if !mailbox.observe(reader.interrupt_handle()?) {
        return Ok(());
    }
    let mut prior = None;
    loop {
        let Some(screen) = reader.follow(target, prior.as_deref())? else {
            if !mailbox.active() {
                break;
            }
            continue;
        };
        if !mailbox.active() {
            break;
        }
        // Do not expose a first frame if the tab changed or was parked
        // while the initial viewport request was in flight.
        if prior.is_none()
            && let Source::Selected(selection) = source
        {
            selection.verify(&mut reader)?;
        }
        // A reconnect asks for a full cut, not a potentially idle long poll.
        // Client::viewport checks the full target even on that first cut.
        if prior.is_none()
            && let Source::Reconnect {
                frame,
                geometry,
                parsed,
                ..
            } = source
            && (screen.frame < frame || screen.geometry < geometry || screen.parsed < parsed)
        {
            return Err(io::Error::other("original terminal state regressed"));
        }
        let status = if prior.is_some() {
            None
        } else if source.uncertain() {
            Some((GX_VIEW, UNCERTAIN.into()))
        } else if screen.finished {
            Some((GX_VIEW, String::new()))
        } else {
            match access {
                GX_IDLE => Some((GX_IDLE, String::new())),
                GX_WRITER => Some(match start_writer(mailbox, target) {
                    Ok(()) => (GX_WRITER, String::new()),
                    Err(e) => (GX_IDLE, format!("Input unavailable: {e}")),
                }),
                _ => Some((GX_VIEW, String::new())),
            }
        };
        let screen = Arc::new(screen);
        prior = Some(Arc::clone(&screen));
        mailbox.publish(Some(screen), status);
        if !mailbox.next_projection() {
            break;
        }
    }
    Ok(())
}

fn acquire(mailbox: &Mailbox, target: Target) -> io::Result<View> {
    let client = Client::connect()?;
    if !client.supports("terminal.key") {
        return Err(io::Error::other(
            "This host does not support native key delivery",
        ));
    }
    let mut view = client.attach(target)?;
    if !mailbox.active() {
        return Err(io::ErrorKind::Interrupted.into());
    }
    view.grant(Right::Write)?;
    if !mailbox.active() {
        return Err(io::ErrorKind::Interrupted.into());
    }
    mailbox.acquired(view.id());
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
        let receipt = match gesture.delivery {
            Delivery::Key => view.key(&bytes).map(|()| bytes.len()),
            Delivery::Mouse => view.mouse(&bytes).map(|_| bytes.len()),
            Delivery::Paste(bracketed) => view.paste(&bytes, bracketed),
            Delivery::Bytes => view.send(&bytes),
            Delivery::Maintain(frame, operation) => {
                let receipt = match view.maintain(frame, operation) {
                    Ok(Ok(_)) => 1,
                    Ok(Err(Refusal::Stale)) => 2,
                    Ok(Err(Refusal::Busy)) => 3,
                    Ok(Err(Refusal::Unsupported)) => 4,
                    Err(_) | Ok(Err(Refusal::Unknown)) => {
                        return Err(io::Error::other("Terminal change unconfirmed; not retried"));
                    }
                    Ok(Err(_)) => 5,
                };
                mailbox.maintained(receipt);
                continue;
            }
        };
        mailbox.written(bytes.len(), receipt)?;
    }
    view.detach()
}
