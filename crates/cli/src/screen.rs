//! Rescue view. Never replay a guest's escape stream on the outer terminal.
mod browse;
pub(super) use browse::browse;
mod paint;
mod resize;
use gentrix_client::{Client, Grid, View};
use gentrix_protocol::{INPUT_MAX, Right, Target};
use std::{
    io::{self, IsTerminal, Read, Write},
    os::{fd::AsRawFd, unix::net::UnixStream},
    sync::{Arc, mpsc},
    thread,
};

struct Screen {
    original: libc::termios,
    bracketed: bool,
}
impl Screen {
    fn enter(bracketed: bool) -> io::Result<Self> {
        if !io::stdin().is_terminal() || !io::stdout().is_terminal() {
            return Err(io::Error::other("requires a terminal on stdin and stdout"));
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
            Self {
                original,
                bracketed,
            }
        };
        io::stdout().write_all(b"\x1b[?1049h\x1b[?7l")?;
        if bracketed {
            io::stdout().write_all(b"\x1b[?2004h")?;
        }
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
            libc::tcsetattr(0, libc::TCSAFLUSH, &self.original);
        }
        let mut out = io::stdout().lock();
        if self.bracketed {
            let _ = out.write_all(b"\x1b[?2004l");
        }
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
    let screen = Screen::enter(false)?;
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
    project(&screen, reader, target, writer.as_mut(), None)?;
    drop(screen);
    if let Some(view) = writer {
        view.detach()?;
    }
    Ok(())
}

struct Ready {
    keys: bool,
    frame: bool,
    resized: bool,
}

fn wait(resize: &mut resize::Resize, projection: Option<&UnixStream>) -> io::Result<Ready> {
    let mut fds = [
        0,
        projection.map_or(-1, AsRawFd::as_raw_fd),
        resize.fd.as_raw_fd(),
    ]
    .map(|fd| libc::pollfd {
        fd,
        events: libc::POLLIN,
        revents: 0,
    });
    loop {
        // SAFETY: all descriptors are alive for the blocking call; poll ignores -1.
        if unsafe { libc::poll(fds.as_mut_ptr(), fds.len() as libc::nfds_t, -1) } >= 0 {
            break;
        }
        let e = io::Error::last_os_error();
        if e.kind() != io::ErrorKind::Interrupted {
            return Err(e);
        }
    }
    let resized = fds[2].revents != 0;
    if resized {
        resize.changed()?;
    }
    Ok(Ready {
        keys: fds[0].revents != 0,
        frame: fds[1].revents != 0,
        resized,
    })
}

fn project(
    screen: &Screen,
    reader: Client,
    target: Target,
    mut writer: Option<&mut View>,
    preview: Option<(&str, &mut browse::Keys)>,
) -> io::Result<()> {
    let (preview, mut keys) = preview.unzip();
    let (mut wake, signal) = UnixStream::pair()?;
    let (tx, rx) = mpsc::sync_channel(1);
    let mut resize = resize::Resize::watch()?;
    let mut size = resize::dimensions()?;
    let mut painter = paint::Painter::new();
    let mut current: Option<Arc<Grid>> = None;
    let interrupt = reader.interrupt_handle()?;
    let worker = thread::Builder::new()
        .name("projection".into())
        .spawn(move || observe(reader, target, signal, tx))?;
    let mut input = [0; INPUT_MAX];
    let result = (|| loop {
        let finished = current.as_ref().is_some_and(|grid| grid.finished);
        let ready = wait(&mut resize, (!finished).then_some(&wake))?;
        if ready.resized {
            size = resize::dimensions()?;
        }
        if ready.frame {
            wake.read_exact(&mut [0])?;
            current = Some(rx.recv().map_err(|_| io::ErrorKind::UnexpectedEof)??);
        }
        if (ready.resized || ready.frame)
            && let Some(grid) = current.as_deref()
        {
            screen.paint(painter.draw(grid, size, ready.resized, preview))?;
            if grid.finished && preview.is_none() {
                break Ok(());
            }
        }
        if ready.keys {
            let n = io::stdin().read(&mut input)?;
            if n == 0 {
                break Ok(());
            }
            if let (Some(task), Some(keys)) = (preview, keys.as_deref_mut()) {
                let mut repaint = false;
                for (i, &b) in input[..n].iter().enumerate() {
                    let Some(key) = keys.command(b) else { continue };
                    if key == 0x1d {
                        keys.consume(&input[i + 1..n]);
                        return Ok(());
                    }
                    if let Some(grid) = current.as_deref() {
                        repaint |= painter.pan(grid, key);
                    }
                }
                if repaint && let Some(grid) = current.as_deref() {
                    screen.paint(painter.draw(grid, size, true, Some(task)))?;
                }
                continue;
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
                break Ok(());
            }
        }
    })();
    // The reader can be blocked on either a quiet follow or a full channel.
    // Release both before re-entering the picker, even on a paint error.
    drop(rx);
    interrupt.cancel();
    worker
        .join()
        .map_err(|_| io::Error::other("projection stopped"))?;
    result
}
