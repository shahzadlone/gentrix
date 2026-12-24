use super::{PORTS, poll, readable};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::os::unix::net::UnixStream;

struct Raw(libc::termios);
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
            Ok(Some(Self(original)))
        }
    }
}
impl Drop for Raw {
    fn drop(&mut self) {
        unsafe { libc::tcsetattr(0, libc::TCSANOW, &self.0) };
    }
}

pub fn run(mode: &str, index: &str, epoch: &str) -> io::Result<()> {
    let write = mode == "attach";
    let mut wire = UnixStream::connect(PORTS[write as usize])
        .map_err(|_| io::Error::other("owner unavailable; status unknown"))?;
    if !super::private(&wire) {
        return Err(io::ErrorKind::PermissionDenied.into());
    }
    let mut rx = BufReader::new(wire.try_clone()?);
    writeln!(wire, "join-v1 {index} {epoch}")?;
    let mut input = io::stdin();
    let mut out = io::stdout().lock();
    let mut line = String::new();
    let (mut joined, mut grant, mut seq) = (false, None, 0u64);
    let _tty = if mode == "peek" { None } else { Raw::enter()? };
    loop {
        if rx.buffer().is_empty() {
            let mut fds = [readable(&wire), readable(&input)];
            if grant.is_none() && write || mode == "peek" {
                fds[1].fd = -1;
            }
            poll(&mut fds, -1)?;
            if fds[0].revents == 0 {
                let mut chunk = [0; 2048];
                let n = input.read(&mut chunk)?;
                if n == 0 || chunk[..n].contains(&29) {
                    return Ok(());
                }
                if let Some(g) = grant {
                    seq += 1;
                    writeln!(wire, "key {g} {seq} {}", hex::encode(&chunk[..n]))?;
                }
                continue;
            }
        }
        line.clear();
        if rx.read_line(&mut line)? == 0 || !line.ends_with('\n') {
            return Err(io::Error::other(
                "stream lost; status unknown, reattach for a fresh screen",
            ));
        }
        let f: Vec<_> = line.split_whitespace().collect();
        match f.as_slice() {
            ["granted", g] => {
                grant = Some(g.parse::<u64>().map_err(|_| io::ErrorKind::InvalidData)?);
                writeln!(wire, "watch")?;
            }
            ["written", _] => (),
            ["screen", ..] if f.len() == 20 => {
                let text =
                    String::from_utf8(hex::decode(f[19]).map_err(|_| io::ErrorKind::InvalidData)?)
                        .map_err(|_| io::ErrorKind::InvalidData)?;
                if mode == "peek" {
                    out.write_all(text.as_bytes())?;
                    return Ok(());
                }
                write!(
                    out,
                    "\x1b[H\x1b[2J{}\x1b[{};{}H",
                    text.trim_end_matches('\n').replace('\n', "\r\n"),
                    f[13].parse::<u32>().unwrap() + 1,
                    f[12].parse::<u32>().unwrap() + 1
                )?;
                out.flush()?;
                if f[8] == "1" && f[7] != "pending" {
                    writeln!(out, "\r\n{}", f[7])?;
                    return Ok(());
                }
                if !joined {
                    joined = true;
                    if write {
                        writeln!(wire, "writer {}", f[4])?
                    } else {
                        writeln!(wire, "watch")?
                    }
                }
            }
            _ => return Err(io::Error::other(line.trim().to_owned())),
        }
    }
}
