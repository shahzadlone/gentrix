//! Rescue view. Never replay a guest's escape stream on the outer terminal.
mod paint;
mod resize;
use gentrix_client::{Client, Grid};
use gentrix_protocol::{INPUT_MAX, Right, Target};
use std::{
    io::{self, IsTerminal, Read, Write},
    os::{fd::AsRawFd, unix::net::UnixStream},
    sync::{Arc, mpsc},
    thread,
};

struct Screen(libc::termios);
impl Screen {
    fn enter() -> io::Result<Self> {
        if !io::stdin().is_terminal() || !io::stdout().is_terminal() {
            return Err(io::Error::other("attach requires a terminal"));
        }
        // SAFETY: tcgetattr initializes a live termios and cfmakeraw modifies a local copy.
        let screen = unsafe {
            let mut original = std::mem::zeroed();
            if libc::tcgetattr(0, &mut original) != 0 {
                return Err(io::Error::last_os_error());
            }
            let mut raw = original;
            libc::cfmakeraw(&mut raw);
            if libc::tcsetattr(0, libc::TCSAFLUSH, &raw) != 0 {
                return Err(io::Error::last_os_error());
            }
            Self(original)
        };
        io::stdout().write_all(b"\x1b[?1049h\x1b[?7l")?;
        Ok(screen)
    }
    fn paint(&self, body: &[u8]) -> io::Result<()> {
        let mut out = io::stdout().lock();
        out.write_all(body)?;
        out.flush()
    }
}
impl Drop for Screen {
    fn drop(&mut self) {
        // SAFETY: restore the termios returned by tcgetattr on this fd.
        unsafe {
            libc::tcsetattr(0, libc::TCSAFLUSH, &self.0);
        }
        let mut out = io::stdout().lock();
        let _ = out.write_all(b"\x1b[0m\x1b[?7h\x1b[?25h\x1b[?1049l");
        let _ = out.flush();
    }
}

fn observe(
    mut reader: Client,
    target: Target,
    mut signal: UnixStream,
    tx: mpsc::SyncSender<io::Result<Arc<Grid>>>,
) {
    let mut frame = None;
    loop {
        let result = match reader.follow(target, frame.as_deref()) {
            Ok(Some(s)) => {
                let grid = Arc::new(s);
                frame = Some(Arc::clone(&grid));
                Ok(grid)
            }
            Ok(None) => continue,
            Err(e) => Err(e),
        };
        let last = result.as_ref().is_err() || result.as_ref().is_ok_and(|s| s.finished);
        if tx.send(result).is_err() || signal.write_all(&[1]).is_err() || last {
            return;
        }
    }
}
pub fn attach(client: Client, target: Target, readonly: bool) -> io::Result<()> {
    // A read-only rescue needs only its original resolving stream. Holding
    // an unused control channel here can strand inspection on a busy desk.
    let (reader, mut writer) = if readonly {
        (client, None)
    } else {
        let reader = Client::text_view()?;
        if reader.instance() != target.instance {
            return Err(io::Error::other("original keeper changed"));
        }
        let mut view = client.attach(target)?;
        view.grant(Right::Write)?;
        (reader, Some(view))
    };
    let (mut wake, signal) = UnixStream::pair()?;
    let (tx, rx) = mpsc::sync_channel(1);
    let screen = Screen::enter()?;
    let mut resize = resize::Resize::watch()?;
    let mut size = resize::dimensions()?;
    let mut painter = paint::Painter::new();
    let mut current = None;
    thread::Builder::new()
        .name("projection".into())
        .spawn(move || observe(reader, target, signal, tx))?;
    let mut input = [0; INPUT_MAX];
    loop {
        let mut fds = [
            libc::pollfd {
                fd: 0,
                events: libc::POLLIN,
                revents: 0,
            },
            libc::pollfd {
                fd: wake.as_raw_fd(),
                events: libc::POLLIN,
                revents: 0,
            },
            libc::pollfd {
                fd: resize.fd.as_raw_fd(),
                events: libc::POLLIN,
                revents: 0,
            },
        ];
        // SAFETY: all descriptors are alive for the blocking call.
        if unsafe { libc::poll(fds.as_mut_ptr(), fds.len() as libc::nfds_t, -1) } < 0 {
            let e = io::Error::last_os_error();
            if e.kind() == io::ErrorKind::Interrupted {
                continue;
            }
            return Err(e);
        }
        let resized = fds[2].revents != 0;
        if resized {
            resize.changed()?;
            size = resize::dimensions()?;
        }
        if fds[1].revents != 0 {
            wake.read_exact(&mut [0])?;
            current = Some(rx.recv().map_err(|_| io::ErrorKind::UnexpectedEof)??);
        }
        if (resized || fds[1].revents != 0)
            && let Some(grid) = current.as_deref()
        {
            screen.paint(painter.draw(grid, size, resized))?;
            if grid.finished {
                break;
            }
        }
        if fds[0].revents != 0 {
            let n = io::stdin().read(&mut input)?;
            if n == 0 {
                break;
            }
            let len = input[..n].iter().position(|&b| b == 0x1d).unwrap_or(n);
            if len != 0
                && let Some(view) = &mut writer
            {
                let written = view.send(&input[..len])?;
                if written != len {
                    return Err(io::Error::other(format!(
                        "only {written} of {len} bytes written; suffix not retried"
                    )));
                }
            }
            if len != n {
                break;
            }
        }
    }
    drop(screen);
    if let Some(view) = writer {
        view.detach()?;
    }
    Ok(())
}
