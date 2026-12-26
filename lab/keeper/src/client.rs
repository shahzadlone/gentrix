use super::{PORTS, lifecycle, poll, private, readable};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::os::fd::AsRawFd;
use std::os::unix::net::UnixStream;
use std::time::Duration;

const LOST: &str = "stream lost; status unknown. Inspect list and capture before sending more input; do not replay automatically";

struct Raw {
    original: libc::termios,
    alternate: bool,
}
impl Raw {
    fn enter() -> io::Result<Option<Self>> {
        if unsafe { libc::isatty(0) } == 0 {
            return Ok(None);
        }
        unsafe {
            let mut term = std::mem::zeroed();
            if libc::tcgetattr(0, &mut term) < 0 {
                return Err(io::Error::last_os_error());
            }
            let original = term;
            libc::cfmakeraw(&mut term);
            if libc::tcsetattr(0, libc::TCSANOW, &term) < 0 {
                return Err(io::Error::last_os_error());
            }
            let raw = Self { original, alternate: libc::isatty(1) != 0 };
            if raw.alternate {
                io::stdout().write_all(b"\x1b[?1049h")?;
                io::stdout().flush()?;
            }
            Ok(Some(raw))
        }
    }
}
impl Drop for Raw {
    fn drop(&mut self) {
        unsafe { libc::tcsetattr(0, libc::TCSANOW, &self.original) };
        if self.alternate {
            let _ = io::stdout().write_all(b"\x1b[?1049l");
            let _ = io::stdout().flush();
        }
    }
}

struct Wire(BufReader<UnixStream>);
impl Wire {
    fn open(write: bool) -> io::Result<Self> {
        let wire = UnixStream::connect(PORTS[write as usize]).map_err(|_| io::Error::other(
            "owner unavailable; status unknown. Try recover EPOCH if the keeper is alive. If lost, inspect effects before start; do not replay input"
        ))?;
        if !private(&wire) {
            return Err(io::ErrorKind::PermissionDenied.into());
        }
        wire.set_read_timeout(Some(Duration::from_secs(5)))?;
        wire.set_write_timeout(Some(Duration::from_secs(5)))?;
        Ok(Self(BufReader::new(wire)))
    }

    fn receive(&mut self) -> io::Result<String> {
        let mut line = String::new();
        self.0.read_line(&mut line).map_err(|_| io::Error::other(LOST))?;
        if line.pop() != Some('\n') {
            return Err(io::Error::other(LOST));
        }
        Ok(line)
    }

    fn write(&mut self, message: &str) -> io::Result<()> {
        writeln!(self.0.get_mut(), "{message}").map_err(|_| io::Error::other(LOST))
    }

    fn ask(&mut self, message: &str) -> io::Result<String> {
        self.write(message)?;
        self.receive()
    }

    fn join(&mut self, pane: &str, epoch: &str) -> io::Result<String> {
        let line = self.ask(&format!("join-v1 {pane} {epoch}"))?;
        if line.starts_with("screen ") { Ok(line) } else { Err(rejection(&line)) }
    }

    fn grant(&mut self, role: &str, generation: &str) -> io::Result<u64> {
        let response = self.ask(&format!("{role} {generation}"))?;
        response.strip_prefix("granted ").and_then(|v| v.parse().ok()).ok_or_else(|| rejection(&response))
    }

    fn expect(&mut self, message: &str, expected: &str) -> io::Result<()> {
        let result = self.ask(message)?;
        if result != expected { return Err(rejection(&result)); }
        Ok(())
    }
}

fn rejection(answer: &str) -> io::Error {
    match answer {
        "wrong-owner" => io::Error::other("wrong-owner: epoch changed; check list, never resend blindly"),
        "parked" => io::Error::other("parked: use restore or resume first"),
        "revoked" | "stale" => io::Error::other(format!("{answer}: authority changed; reattach to take control")),
        other => io::Error::other(other.to_owned()),
    }
}

pub fn list(epoch: &str) -> io::Result<()> {
    let mut wire = Wire::open(false)?;
    let line = wire.ask(&format!("list-v1 {epoch}"))?;
    let parts: Vec<_> = line.split_whitespace().collect();
    let ["panes", owner, n] = parts.as_slice() else { return Err(rejection(&line)); };
    println!("owner {owner} {n}\nID NAME STATE GRID WRITER SIZE REV BYTES INPUT_GEN SIZE_GEN SHELL STATUS DRAINED");
    for _ in 0..number(n)? {
        println!("{}", wire.receive()?);
    }
    Ok(())
}

pub fn stop(epoch: &str) -> io::Result<()> {
    Wire::open(true)?.expect(&format!("stop-v1 {epoch}"), "stopped")?;
    println!("stopped {epoch}");
    Ok(())
}

fn number(value: &str) -> io::Result<u16> {
    value.parse().map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "expected an unsigned integer"))
}

fn fields(line: &str) -> io::Result<Vec<&str>> {
    let parts: Vec<_> = line.split_ascii_whitespace().collect();
    if parts.len() != 20 || parts[0] != "screen" {
        return Err(rejection(line));
    }
    Ok(parts)
}

pub fn command(mode: &str, pane: &str, args: &[&str], epoch: &str) -> io::Result<()> {
    let mut wire = Wire::open(true)?;
    let initial = wire.join(pane, epoch)?;
    let screen = fields(&initial)?;
    match mode {
        "park" => wire.expect("park", "parked"),
        "terminate" => wire.expect(&format!("terminate-v1 {epoch}"), "terminated"),
        "resume" => wire.expect("resume", "live"),
        "name" => wire.expect(&format!("name {}", args[0]), "named"),
        "resize" => {
            let (cols, rows) = (number(args[0])?, number(args[1])?);
            if !(10..=240).contains(&cols) || !(2..=80).contains(&rows) {
                return Err(io::Error::other("size outside 10–240 columns by 2–80 rows"));
            }
            let size = wire.grant("size", screen[5])?;
            wire.expect(&format!("resize {size} {cols} {rows}"), "resized")
        }
        "send" => {
            let writer = wire.grant("writer", screen[4])?;
            let mut input = io::stdin().lock();
            let mut data = [0; 2048];
            let mut accepted = 0u64;
            for seq in 1u64.. {
                let n = input.read(&mut data)?;
                if n == 0 { break; }
                let request = format!("key {writer} {seq} {}", hex::encode(&data[..n]));
                if let Err(error) = wire.expect(&request, &format!("written {n}")) {
                    return Err(io::Error::other(format!("{accepted} earlier bytes acknowledged; current chunk: {error}; inspect before retrying")));
                }
                accepted += n as u64;
            }
            println!("written {accepted}");
            Ok(())
        }
        _ => unreachable!(),
    }
}

fn window() -> io::Result<(u16, u16)> {
    let mut size: libc::winsize = unsafe { std::mem::zeroed() };
    if unsafe { libc::ioctl(0, libc::TIOCGWINSZ, &mut size) } < 0 {
        return Err(io::Error::last_os_error());
    }
    Ok((size.ws_col.clamp(10, 240), size.ws_row.clamp(2, 80)))
}

fn text(encoded: &str) -> io::Result<String> {
    let bytes = hex::decode(encoded).map_err(|_| io::ErrorKind::InvalidData)?;
    String::from_utf8(bytes).map_err(|_| io::ErrorKind::InvalidData.into())
}

fn paint(line: &str, out: &mut impl Write, writer: Option<u64>, size: &mut Option<u64>) -> io::Result<bool> {
    let f = fields(line)?;
    let rows = text(f[19])?;
    write!(
        out,
        "\x1b[H\x1b[2J{}\x1b[{};{}H",
        rows.trim_end_matches('\n').replace('\n', "\r\n"),
        number(f[13])? + 1,
        number(f[12])? + 1
    )?;
    out.flush()?;
    if f[8] == "1" && f[7] != "pending" {
        writeln!(out, "\r\n{}", f[7])?;
        return Ok(true);
    }
    if writer.is_some_and(|g| f[4].parse() != Ok(g)) {
        return Err(rejection("revoked"));
    }
    if size.is_some_and(|g| f[5].parse() != Ok(g)) {
        *size = None;
    }
    Ok(false)
}

pub fn run(mode: &str, index: &str, epoch: &str) -> io::Result<()> {
    let write = matches!(mode, "attach" | "restore");
    let mut wire = Wire::open(write)?;
    let initial = wire.join(index, epoch)?;
    let screen = fields(&initial)?;
    let mut out = io::stdout().lock();
    if matches!(mode, "peek" | "capture") {
        return out.write_all(text(screen[19])?.as_bytes());
    }
    if mode == "restore" && screen[7] == "running" {
        wire.expect("resume", "live")?;
    }
    let mut signals = lifecycle::signals(true)?;
    let tty = Raw::enter()?;
    let input = io::stdin();
    let mut seq = 0u64;
    let mut writer = None;
    let mut size = None;
    if write && screen[7] == "running" {
        writer = Some(wire.grant("writer", screen[4])?);
        if tty.is_some() {
            let grant = wire.grant("size", screen[5])?;
            let (cols, rows) = window()?;
            if (cols, rows) != (number(screen[10])?, number(screen[11])?) {
                wire.expect(&format!("resize {grant} {cols} {rows}"), "resized")?;
            }
            size = Some(grant);
        }
    }
    if paint(&wire.ask("watch")?, &mut out, writer, &mut size)? {
        return Ok(());
    }
    let mut pending = false;
    let mut detach = false;
    loop {
        let mut fds = [readable(wire.0.get_ref()), readable(&input), readable(&signals)];
        if pending || (write && writer.is_none()) {
            fds[1].fd = -1;
        }
        let buffered = !wire.0.buffer().is_empty();
        poll(&mut fds, if buffered { 0 } else { -1 })?;
        if fds[2].revents != 0 {
            let mut event = [0u8; std::mem::size_of::<libc::signalfd_siginfo>()];
            signals.read_exact(&mut event)?;
            let sig = i32::from_ne_bytes(event[..4].try_into().unwrap());
            if sig != libc::SIGWINCH { return Ok(()); }
            if let Some(g) = size {
                let (cols, rows) = window()?;
                wire.write(&format!("resize {g} {cols} {rows}"))?;
            }
        }
        if buffered || fds[0].revents != 0 {
            let line = wire.receive()?;
            if line.starts_with("written ") {
                pending = false;
                if detach {
                    return Ok(());
                }
            } else if line == "stopped" || (line != "resized" && paint(&line, &mut out, writer, &mut size)?) {
                return Ok(());
            }
        }
        if fds[1].revents != 0 {
            let mut chunk = [0; 2048];
            // Poll the same descriptor we read, with no Stdin read-ahead.
            let n = unsafe { libc::read(input.as_raw_fd(), chunk.as_mut_ptr().cast(), chunk.len()) };
            if n < 0 {
                return Err(io::Error::last_os_error());
            }
            let bytes = &chunk[..n as usize];
            let end = bytes.iter().position(|b| *b == 29).unwrap_or(bytes.len());
            detach = bytes.is_empty() || end != bytes.len();
            if let Some(g) = writer && end != 0 {
                seq += 1;
                wire.write(&format!("key {g} {seq} {}", hex::encode(&bytes[..end])))?;
                pending = true;
            } else if detach {
                return Ok(());
            }
        }
    }
}
