//! Read history only on demand. Never splice an older page into a newer grid.
use super::GxView;
use gentrix_client::Client;
use gentrix_protocol::{
    Action, LinkCell, MarkedScope, Outcome, Refusal, Revision, Target, validate_paints,
    validate_spans,
};
use std::{
    io::{self, Read, Write},
    os::{fd::IntoRawFd, unix::net::UnixStream},
    panic, thread,
    time::Duration,
};

const MAX_BYTES: usize = 8 << 20;
const MAX_ROWS: u32 = 16_384;

fn reader(work: impl FnOnce(UnixStream) -> io::Result<()> + Send + 'static) -> Option<i32> {
    let (fd, writer) = UnixStream::pair().ok()?;
    fd.set_nonblocking(true).ok()?;
    thread::Builder::new()
        .name("gx-history".into())
        .spawn(move || {
            let _ = work(writer);
        })
        .ok()?;
    Some(fd.into_raw_fd())
}

/// # Safety
/// The view is null or live on the calling Qt thread. Only copied coordinates
/// and the full target leave the thread, never the borrowed frame.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_link(view: *const GxView, frame: u64, row: i32, column: u16) -> i32 {
    panic::catch_unwind(|| {
        // SAFETY: borrow the live view just long enough to pin the occupant.
        let target = unsafe { view.as_ref() }?.screen.as_ref()?.target;
        let cell = LinkCell {
            target,
            frame: Revision(frame),
            row,
            column,
        };
        reader(move |mut out| {
            out.set_write_timeout(Some(Duration::from_secs(5)))?;
            let mut client = Client::connect()?;
            if client.instance() != target.instance || !client.supports("pane.link") {
                return Ok(());
            }
            match client.link(cell)? {
                Ok(uri) => {
                    let mut body = serde_json::to_vec(&[uri])?;
                    body.push(b'+');
                    out.write_all(&body)
                }
                Err(Refusal::Gap) => out.write_all(b"changed"),
                Err(Refusal::Missing) => out.write_all(b"missing"),
                Err(Refusal::Unsupported | Refusal::Exhausted) => out.write_all(b"unsupported"),
                Err(_) => Ok(()),
            }
        })
    })
    .ok()
    .flatten()
    .unwrap_or(-1)
}

/// # Safety
/// The view is null or live on the calling Qt thread.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_supports_link(view: *const GxView) -> bool {
    // SAFETY: the view is borrowed on the caller thread only.
    unsafe { view.as_ref() }.is_some_and(|v| v.mailbox.link_supported.get() == Some(&true))
}

fn load(
    mut socket: UnixStream,
    target: Target,
    frame: Revision,
    marked: Option<MarkedScope>,
) -> io::Result<()> {
    socket.set_nonblocking(true)?;
    let mut client = Client::connect()?;
    if client.instance() != target.instance {
        return Ok(());
    }
    let mut styled = client.supports("pane.styled");
    if let Some(scope) = marked {
        socket.set_nonblocking(false)?;
        socket.set_write_timeout(Some(Duration::from_secs(5)))?;
        match client.marked(target, Some(frame), scope, styled)? {
            Ok(cut) => {
                let mut body = serde_json::to_vec(&cut.rows)?;
                body.push(b'+');
                return socket.write_all(&body);
            }
            Err(Refusal::Gap) => return socket.write_all(b"changed"),
            Err(Refusal::Exhausted) => return socket.write_all(b"limit"),
            Err(Refusal::Missing) => return socket.write_all(b"missing"),
            Err(_) => return Ok(()),
        }
    }
    let mut metadata = None;
    let mut start = 0;
    let mut body = vec![b'['];
    'page: loop {
        // The reader sends nothing. Closing the socket cancels between pages.
        match socket.read(&mut [0]) {
            Err(e) if e.kind() == io::ErrorKind::WouldBlock => (),
            _ => return Ok(()),
        }
        let reply = client.request(Action::History {
            target,
            frame: Some(frame),
            start,
            count: 64,
            styled,
        })?;
        if let Outcome::Refused(Refusal::Gap) = reply {
            return socket.write_all(b"changed");
        }
        let Outcome::History {
            frame: observed,
            retained,
            gap,
            start: offset,
            rows,
        } = reply
        else {
            return Ok(());
        };
        if observed != frame
            || start != offset
            || retained > MAX_ROWS
            || start > retained
            || rows.len() > 64
            || rows.len() > (retained - start) as usize
            || (rows.is_empty() && start != retained)
            || *metadata.get_or_insert((retained, gap)) != (retained, gap)
        {
            return Ok(());
        }
        for row in rows {
            if row.text.contains(['\r', '\n', '\0'])
                || row
                    .paint
                    .as_ref()
                    .is_some_and(|runs| !styled || validate_paints(&row.text, runs).is_err())
                || row
                    .spans
                    .as_ref()
                    .is_some_and(|spans| validate_spans(&row.text, 512, spans).is_err())
            {
                return Ok(());
            }
            if start != 0 {
                body.push(b',');
            }
            serde_json::to_writer(&mut body, &row)?;
            if body.len() > MAX_BYTES - 2 {
                if !styled {
                    return Ok(());
                }
                // Paint must not displace previously readable text. Discard
                // every styled page, then request plain rows at the same cut.
                // Keep the metadata check, including the original gap flag.
                styled = false;
                body.truncate(1);
                start = 0;
                continue 'page;
            }
            start += 1;
        }
        if start == retained {
            body.push(b']');
            body.push(if gap { b'~' } else { b'+' });
            socket.set_nonblocking(false)?;
            socket.set_write_timeout(Some(Duration::from_secs(5)))?;
            return socket.write_all(&body);
        }
    }
}

/// # Safety
/// `view` must be null or live on its Qt thread. The returned descriptor is
/// owned independently: only a copy of the original target crosses threads.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_history(view: *const GxView, frame: u64, scope: u8) -> i32 {
    panic::catch_unwind(|| {
        // SAFETY: the live view is borrowed on the caller thread only.
        let screen = unsafe { view.as_ref() }?.screen.as_ref()?;
        let target = screen.target;
        let marked = match scope {
            0 => None,
            1 => Some(MarkedScope::Command),
            2 => Some(MarkedScope::Output),
            _ => return None,
        };
        reader(move |writer| load(writer, target, Revision(frame), marked))
    })
    .ok()
    .flatten()
    .unwrap_or(-1)
}

/// # Safety
/// `view` is null or live on its Qt thread.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_supports_marked(view: *const GxView) -> bool {
    // SAFETY: borrow the live mailbox only for this call.
    unsafe { view.as_ref() }.is_some_and(|v| v.mailbox.marked_supported.get() == Some(&true))
}
