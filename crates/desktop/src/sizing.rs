//! One explicit request, one dedicated attachment. Closing the Qt socket drops
//! this connection and its size grant, independently of the reader and writer.
use super::{GX_IDLE, GX_RELEASED, GX_WRITER, GxView};
use gentrix_client::Client;
use gentrix_protocol::{Action, Outcome, Refusal, Revision, Right, Size, Target};
use serde_json::{Value, json};
use std::{
    io::{self, Read, Write},
    os::{
        fd::{AsRawFd, IntoRawFd},
        unix::net::UnixStream,
    },
    panic, thread,
    time::Duration,
};

// Sleep indefinitely between gestures, but check for cancellation before
// dispatch even when a full command was buffered ahead of the close.
fn readable(socket: &UnixStream, timeout: i32) -> Result<bool, Refusal> {
    let mut fd = libc::pollfd {
        fd: socket.as_raw_fd(),
        events: libc::POLLIN | libc::POLLRDHUP,
        revents: 0,
    };
    loop {
        // SAFETY: one writable pollfd describing the live borrowed socket.
        match unsafe { libc::poll(&mut fd, 1, timeout) } {
            0 => return Ok(false),
            1 if fd.revents == libc::POLLIN => return Ok(true),
            -1 if io::Error::last_os_error().kind() == io::ErrorKind::Interrupted => continue,
            _ => return Err(Refusal::Unknown),
        }
    }
}

fn send(mut socket: &UnixStream, record: Value) -> Result<(), Refusal> {
    let mut line = serde_json::to_vec(&record).map_err(|_| Refusal::Unknown)?;
    if line.len() >= 1024 || readable(socket, 0)? {
        return Err(Refusal::Unknown);
    }
    line.push(b'\n');
    socket.write_all(&line).map_err(|_| Refusal::Unknown)
}

fn command(mut socket: &UnixStream) -> Result<Size, Refusal> {
    readable(socket, -1)?;
    let mut bytes = [0; 4];
    socket
        .read_exact(&mut bytes)
        .map_err(|_| Refusal::Unknown)?;
    let [a, b, c, d] = bytes;
    Ok(Size {
        cols: u16::from_be_bytes([a, b]),
        rows: u16::from_be_bytes([c, d]),
    })
}

fn serve(
    socket: &UnixStream,
    target: Target,
    displayed: Size,
    frame: Revision,
) -> Result<(), Refusal> {
    let mut client = Client::connect().map_err(|_| Refusal::Offline)?;
    if client.instance() != target.instance {
        return Err(Refusal::Stale);
    }
    let mut request = |action| {
        // There may be only one outstanding gesture. Never execute queued
        // commands after cancellation or an out-of-order exchange.
        if readable(socket, 0)? {
            return Err(Refusal::Unknown);
        }
        match client.request(action) {
            Ok(Outcome::Refused(reason)) => Err(reason),
            Ok(reply) => Ok(reply),
            Err(_) => Err(Refusal::Unknown),
        }
    };
    let Outcome::Attached { view, grants } = request(Action::Attach { target })? else {
        return Err(Refusal::Unknown);
    };
    let expected = grants.size.generation;
    let Outcome::Granted(grant) = request(Action::Grant {
        view,
        right: Right::Size,
        expected,
    })?
    else {
        return Err(Refusal::Unknown);
    };
    let generation = grant.generation;
    if grant.owner != Some(view) || Ok(generation) != expected.next() {
        return Err(Refusal::Unknown);
    }
    let Outcome::Status(mut current) = request(Action::Wait { target, millis: 0 })? else {
        return Err(Refusal::Unknown);
    };
    if current.target != target
        || current.grants.size != grant
        || current.size != displayed
        || current.frame < frame
    {
        return Err(Refusal::Stale);
    }
    if current.eof {
        return Err(Refusal::Exited);
    }
    send(
        socket,
        json!({"granted": generation, "cols": displayed.cols, "rows": displayed.rows}),
    )?;

    loop {
        let size = command(socket)?;
        if size.cols == 0 && size.rows == 0 {
            let Outcome::Accepted {} = request(Action::Detach { view })? else {
                return Err(Refusal::Unknown);
            };
            return send(socket, json!({"released": generation}));
        }
        size.validate()?;
        let Outcome::Status(applied) = request(Action::Resize {
            view,
            generation,
            size,
        })?
        else {
            return Err(Refusal::Unknown);
        };
        // The PTY can change before its redraw. DEC 2026 holds the published
        // frame until the guest releases synchronized output or it times out.
        if applied.target != target
            || applied.grants.size != grant
            || applied.size != size
            || applied.frame < current.frame
        {
            return Err(Refusal::Unknown);
        }
        send(
            socket,
            json!({"applied": generation, "cols": size.cols, "rows": size.rows, "frame": applied.frame}),
        )?;
        current = applied;
    }
}

fn run(socket: UnixStream, target: Target, size: Size, frame: Revision) -> io::Result<()> {
    let timeout = Some(Duration::from_secs(5));
    socket.set_read_timeout(timeout)?;
    socket.set_write_timeout(timeout)?;
    // Lost or inconsistent receipts (including a coordinator's Unknown) are
    // EOF, never a refusal that would imply the operation had no effect.
    if let Err(reason) = serve(&socket, target, size, frame)
        && reason != Refusal::Unknown
    {
        let _ = send(&socket, json!({"refused": reason}));
    }
    Ok(())
}

/// # Safety
/// `view` must be null or live on its caller thread. The caller owns the
/// returned nonblocking socket. No view pointers or slices escape the call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_size_control(view: *const GxView) -> i32 {
    panic::catch_unwind(|| {
        // SAFETY: the caller retains the live handle for this borrow only.
        let view = unsafe { view.as_ref() }?;
        if view.observer
            || view.uncertain
            || !matches!(view.mode, GX_IDLE | GX_WRITER | GX_RELEASED)
            || !view.mailbox.active()
            || view.mailbox.uncertain()
        {
            return None;
        }
        let screen = view.screen.as_ref()?;
        let (target, size, frame) = (screen.target, screen.size, screen.frame);
        let (fd, socket) = UnixStream::pair().ok()?;
        fd.set_nonblocking(true).ok()?;
        thread::Builder::new()
            .name("gx-size".into())
            .spawn(move || {
                let _ = run(socket, target, size, frame);
            })
            .ok()?;
        Some(fd.into_raw_fd())
    })
    .ok()
    .flatten()
    .unwrap_or(-1)
}
