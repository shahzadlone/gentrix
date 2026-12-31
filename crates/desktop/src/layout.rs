//! One outstanding invalidation per desktop. A fresh atomic snapshot compares
//! the revision displayed by Qt and supplies the cursor for subsequent waits.
//! Neither the observation nor this notification path can grant input.
use gentrix_client::Client;
use gentrix_protocol::{Action, Activity, KeeperId, Outcome, Refusal, Revision};
use std::{
    io::{self, Read, Write},
    os::{fd::IntoRawFd, unix::net::UnixStream},
    panic, slice, thread,
};

fn watch(
    mut wake: UnixStream,
    keeper: KeeperId,
    displayed: Revision,
    unavailable: usize,
) -> io::Result<()> {
    wake.set_nonblocking(true)?;
    let mut client = Client::connect()?;
    if client.instance().keeper != keeper {
        return Ok(());
    }
    let mut cursor = None;
    // The UI never sends bytes. While waiting, watch the other end for
    // cancellation without asking the GUI to join a worker thread.
    loop {
        match wake.read(&mut [0]) {
            Err(e) if e.kind() == io::ErrorKind::WouldBlock => (),
            _ => return Ok(()),
        }
        let Some(after) = cursor else {
            let Outcome::Observation(cut) = client.request(Action::Observe { tab: None })? else {
                return Ok(());
            };
            if cut.layout.instance != client.instance()
                || cut.cursor.keeper != keeper
                || cut.cursor.tab.is_some()
                || cut.layout.revision < displayed
            {
                return Ok(());
            }
            // Loss is terminal for an exact run. Closed and ended programs
            // stay in the desk, so this count only advances within a keeper.
            if cut.layout.revision != displayed
                || cut
                    .programs
                    .iter()
                    .filter(|p| p.owner_loss.is_some())
                    .count()
                    != unavailable
            {
                break;
            }
            cursor = Some(cut.cursor);
            continue;
        };
        match client.wait_events(after, &wake)? {
            Outcome::Refused(Refusal::Gap) => cursor = None,
            Outcome::Events {
                cursor: next,
                events,
            } if next.keeper == keeper && next.tab.is_none() && next.sequence >= after.sequence => {
                if events.iter().any(|e| match e.activity {
                    Activity::Program(p) => p.owner_loss.is_some(),
                    Activity::ReviewDue { .. } => false,
                    _ => true,
                }) {
                    break;
                }
                cursor = Some(next);
            }
            _ => return Ok(()),
        }
    }
    wake.write_all(&[1])
}

/// # Safety
/// `id` must span `len` readable bytes for this call. Returns an owned socket
/// or -1. One byte means refresh; EOF without a byte means the watch failed.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_watch_layout(
    id: *const u8,
    len: usize,
    revision: u64,
    unavailable: usize,
) -> i32 {
    panic::catch_unwind(|| {
        if id.is_null() || len != 32 {
            return None;
        }
        // SAFETY: the caller supplies a fixed-width keeper ID for this call.
        let bytes = unsafe { slice::from_raw_parts(id, len) };
        let keeper = str::from_utf8(bytes).ok()?.parse().ok()?;
        let (fd, wake) = UnixStream::pair().ok()?;
        fd.set_nonblocking(true).ok()?;
        thread::Builder::new()
            .name("gx-layout".into())
            .spawn(move || {
                let _ = watch(wake, keeper, Revision(revision), unavailable);
            })
            .ok()?;
        Some(fd.into_raw_fd())
    })
    .ok()
    .flatten()
    .unwrap_or(-1)
}
