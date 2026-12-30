//! The review authority stays on one worker and one keeper connection. Qt sees
//! only the reviewed facts and the operation ID it must explicitly acknowledge.
use gentrix_client::Client;
use gentrix_protocol::{
    Action, CONTROL_MAX, Edit, EmergencyTarget, Member, Outcome, PaneId, Refusal, ReviewId,
    ReviewScope, StopState, Tab, decode,
};
use serde_json::{Value, json};
use std::{
    io::{self, Read, Write},
    os::{
        fd::{AsRawFd, IntoRawFd},
        unix::net::UnixStream,
    },
    panic, slice, thread,
    time::{Duration, Instant},
};

fn ready(socket: &UnixStream, events: i16, deadline: Instant) -> bool {
    let mut fd = libc::pollfd {
        fd: socket.as_raw_fd(),
        events,
        revents: 0,
    };
    let millis = deadline
        .saturating_duration_since(Instant::now())
        .as_millis();
    // SAFETY: fd describes the borrowed socket and is writable for one pollfd.
    let count = unsafe { libc::poll(&mut fd, 1, millis as i32) };
    // A full close (POLLHUP) cancels even if a line was queued. SHUT_WR alone
    // signals readable EOF and leaves the receipt channel open.
    count == 1 && fd.revents == events && Instant::now() < deadline
}

fn send(socket: &mut UnixStream, record: Value) -> io::Result<()> {
    let mut line = serde_json::to_vec(&record)?;
    if line.len() >= CONTROL_MAX {
        return Err(io::ErrorKind::FileTooLarge.into());
    }
    line.push(b'\n');
    let deadline = Instant::now() + Duration::from_secs(5);
    let mut remaining = line.as_slice();
    while !remaining.is_empty() {
        if !ready(socket, libc::POLLOUT, deadline) {
            return Err(io::ErrorKind::TimedOut.into());
        }
        let n = socket.write(remaining)?;
        if n == 0 {
            return Err(io::ErrorKind::WriteZero.into());
        }
        remaining = &remaining[n..];
    }
    Ok(())
}

fn acknowledged(
    socket: &mut UnixStream,
    operation: impl std::fmt::Display,
    deadline: Instant,
) -> io::Result<bool> {
    let line = format!("{operation}\n");
    let mut remaining = line.as_bytes();
    let mut bytes = [0; 34];
    while ready(socket, libc::POLLIN, deadline) {
        let n = socket.read(&mut bytes)?;
        if n == 0 {
            return Ok(remaining.is_empty() && Instant::now() < deadline);
        }
        let Some(rest) = remaining.strip_prefix(&bytes[..n]) else {
            return Ok(false);
        };
        remaining = rest;
    }
    Ok(false)
}

fn prepare(
    client: &mut Client,
    tab: &Tab,
    scope: ReviewScope,
) -> Result<(ReviewId, Vec<Member>), Refusal> {
    if !client.supports(scope.capability()) {
        return Err(Refusal::Unsupported);
    }
    let instance = client.instance();
    if tab.targets().any(|target| target.instance != instance) {
        return Err(Refusal::Stale);
    }
    let mut request = |action| match client.request(action) {
        Ok(Outcome::Refused(reason)) => Err(reason),
        Ok(reply) => Ok(reply),
        Err(_) => Err(Refusal::Unknown),
    };
    let Outcome::Tabs { layout, .. } = request(Action::Tabs {})? else {
        return Err(Refusal::Unknown);
    };
    if layout.instance != instance
        || !layout.tabs.contains(tab)
        || tab
            .space
            .is_some_and(|id| !layout.spaces.iter().any(|s| s.id == id))
    {
        return Err(Refusal::Stale);
    }
    let Outcome::Storage { fault, .. } = request(Action::Storage {})? else {
        return Err(Refusal::Unknown);
    };
    if fault.is_some() {
        return Err(Refusal::StorageBlocked);
    }
    let Outcome::Journal(budget) = request(Action::Journal {})? else {
        return Err(Refusal::Unknown);
    };
    let remaining = match scope {
        ReviewScope::Job(_) | ReviewScope::Finished(_) => budget.ordinary_remaining,
        ReviewScope::Parked(_) => budget.end_remaining,
    };
    if remaining == 0 {
        return Err(Refusal::Exhausted);
    }
    let Outcome::Review { review, members } = request(scope.request(tab.id, tab.revision))? else {
        return Err(Refusal::Unknown);
    };
    if !scope
        .targets(tab)
        .eq(members.iter().map(|m| m.status.target))
        || matches!(scope, ReviewScope::Job(_))
            && !matches!(members.as_slice(), [m] if m.executable.is_some() && m.status.exit.is_none())
        || matches!(scope, ReviewScope::Finished(_))
            && !matches!(members.as_slice(), [m] if m.status.exit.is_some() && m.status.eof)
    {
        return Err(Refusal::Unknown);
    }
    Ok((review, members))
}

fn refused(socket: &mut UnixStream, reason: Refusal) -> io::Result<()> {
    // In particular, the coordinator reports Unknown on a lost keeper reply.
    if reason == Refusal::Unknown {
        return Ok(());
    }
    send(socket, json!({"refused": reason}))
}

fn consent(
    socket: &mut UnixStream,
    id: impl std::fmt::Display,
    members: impl IntoIterator<Item = Member>,
) -> io::Result<bool> {
    let mut preview = json!({"operation": id.to_string()});
    preview["members"] = members
        .into_iter()
        .map(|m| {
            let s = m.status;
            json!({"pane": s.target.pane, "pid": s.pid, "program": m.executable,
               "frame": s.frame, "exit": s.exit})
        })
        .collect();
    send(socket, preview)?;
    acknowledged(socket, id, Instant::now() + Duration::from_secs(60))
}

fn emergency(mut socket: UnixStream, scope: EmergencyTarget) -> io::Result<()> {
    socket.set_nonblocking(true)?;
    let mut client = Client::connect()?;
    let (review, member) = match client.review_emergency(scope) {
        Ok(data) => data,
        Err(reason) => return refused(&mut socket, reason),
    };
    if !consent(&mut socket, review, [member])? {
        return Ok(());
    }
    match client.emergency_stop(scope, review) {
        Ok(receipt) => send(
            &mut socket,
            json!({"operation": review, "emergency": receipt}),
        ),
        Err(reason) => refused(&mut socket, reason),
    }
}

fn run(mut socket: UnixStream, tab: Tab, scope: ReviewScope) -> io::Result<()> {
    socket.set_nonblocking(true)?;
    let mut client = Client::connect()?;
    let (review, members) = match prepare(&mut client, &tab, scope) {
        Ok(review) => review,
        Err(reason) => return refused(&mut socket, reason),
    };
    let operation = Client::operation_id()?;
    if !consent(&mut socket, operation, members)? {
        return Ok(());
    }

    let edit = Edit {
        operation,
        instance: client.instance(),
        tab: tab.id,
        expected: tab.revision,
        change: scope.confirmed(review),
    };
    match client.request(Action::Edit(edit))? {
        Outcome::Refused(reason) => refused(&mut socket, reason),
        Outcome::Changed(changed) => {
            // A partial stop has its own receipt and preserves the original hold.
            let partial = changed
                .stops
                .iter()
                .any(|s| matches!(s.state, StopState::Blocked | StopState::Unknown));
            if changed.instance != edit.instance
                || changed.tab != tab.id
                || Ok(changed.revision) != tab.revision.next()
                || changed.destination.is_some()
                || changed.hold != tab.hold.filter(|_| partial)
                || match scope {
                    ReviewScope::Finished(id) => {
                        changed.closed != Some(id) || !changed.stops.is_empty()
                    }
                    _ => {
                        changed.closed.is_some()
                            || !scope
                                .targets(&tab)
                                .map(|t| t.pane)
                                .eq(changed.stops.iter().map(|s| s.pane))
                    }
                }
            {
                return Ok(());
            }
            send(
                &mut socket,
                json!({"operation": operation, "changed": changed}),
            )
        }
        _ => Ok(()),
    }
}

fn start(tab: Tab, scope: ReviewScope) -> Option<i32> {
    if !scope.applicable(&tab) {
        return None;
    }
    worker(move |socket| run(socket, tab, scope))
}

fn worker(task: impl FnOnce(UnixStream) -> io::Result<()> + Send + 'static) -> Option<i32> {
    let (fd, socket) = UnixStream::pair().ok()?;
    fd.set_nonblocking(true).ok()?;
    thread::Builder::new()
        .name("gx-end".into())
        .spawn(move || {
            let _ = task(socket);
        })
        .ok()?;
    Some(fd.into_raw_fd())
}

/// # Safety
/// The caller supplies the displayed EmergencyTarget as a readable slice
/// and owns the returned nonblocking review socket.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_review_emergency(data: *const u8, len: usize) -> i32 {
    panic::catch_unwind(|| {
        if data.is_null() || len == 0 || len > CONTROL_MAX {
            return None;
        }
        // SAFETY: the caller supplies this bounded slice for the call only.
        let scope: EmergencyTarget = decode(unsafe { slice::from_raw_parts(data, len) }).ok()?;
        worker(move |socket| emergency(socket, scope))
    })
    .ok()
    .flatten()
    .unwrap_or(-1)
}

/// # Safety
/// `data` must span `len` readable bytes containing the displayed [Tab, PaneId].
/// The caller owns the nonblocking review socket.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_review_pane(data: *const u8, len: usize, remove: bool) -> i32 {
    panic::catch_unwind(|| {
        if data.is_null() || len == 0 || len > CONTROL_MAX {
            return None;
        }
        // SAFETY: the caller supplies this bounded slice for the call only.
        let (tab, pane): (Tab, PaneId) =
            serde_json::from_slice(unsafe { slice::from_raw_parts(data, len) }).ok()?;
        start(
            tab,
            if remove {
                ReviewScope::Finished(pane)
            } else {
                ReviewScope::Job(pane)
            },
        )
    })
    .ok()
    .flatten()
    .unwrap_or(-1)
}

/// # Safety
/// `tab` must span `len` readable bytes for this call. The caller owns the
/// returned nonblocking socket. No connection or review runs on this thread.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_review_end(tab: *const u8, len: usize) -> i32 {
    panic::catch_unwind(|| {
        if tab.is_null() || len == 0 || len > CONTROL_MAX {
            return None;
        }
        // SAFETY: the caller supplies this bounded slice for the call only.
        let tab: Tab = decode(unsafe { slice::from_raw_parts(tab, len) }).ok()?;
        let hold = tab.hold?.operation;
        start(tab, ReviewScope::Parked(hold))
    })
    .ok()
    .flatten()
    .unwrap_or(-1)
}

#[cfg(test)]
mod tests {
    use super::*;
    use gentrix_protocol::OperationId;
    use std::net::Shutdown;

    #[test]
    fn only_exact_operation_and_lf_followed_by_write_eof_confirm() {
        let id = OperationId::new(0xabc).unwrap();
        let line = format!("{id}\n");
        for answer in [
            String::new(),
            id.to_string(),
            format!("{id}\r\n"),
            line.to_uppercase(),
            format!("{line}x"),
            format!("{line}{line}"),
            line.clone(),
        ] {
            let (mut qt, mut worker) = UnixStream::pair().unwrap();
            qt.write_all(answer.as_bytes()).unwrap();
            qt.shutdown(Shutdown::Write).unwrap();
            let deadline = Instant::now() + Duration::from_secs(1);
            assert_eq!(
                acknowledged(&mut worker, id, deadline).unwrap(),
                answer == line
            );
        }
    }

    #[test]
    fn complete_line_without_half_close_or_after_expiry_cannot_confirm() {
        let id = OperationId::new(42).unwrap();
        let (mut qt, mut worker) = UnixStream::pair().unwrap();
        writeln!(qt, "{id}").unwrap();
        let deadline = Instant::now() + Duration::from_millis(10);
        assert!(!acknowledged(&mut worker, id, deadline).unwrap());

        let (mut qt, mut worker) = UnixStream::pair().unwrap();
        writeln!(qt, "{id}").unwrap();
        qt.shutdown(Shutdown::Write).unwrap();
        assert!(!acknowledged(&mut worker, id, Instant::now()).unwrap());
        drop(qt);
        let deadline = Instant::now() + Duration::from_secs(1);
        assert!(!acknowledged(&mut worker, id, deadline).unwrap());
    }
}
