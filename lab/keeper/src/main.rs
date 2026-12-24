//! Linux session-survival lab. Run from an empty owner-only directory.
mod client;
mod pane;
use pane::Pane;
use std::fs::{self, File};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::os::fd::{AsRawFd, FromRawFd};
use std::os::unix::fs::MetadataExt;
use std::os::unix::net::{UnixListener, UnixStream};

unsafe extern "C" {
    fn admit(node: i32, client: i32, role: *mut u8) -> i32;
}
const PORTS: [&str; 2] = ["view", "control"];
const LIMIT: usize = 128;

fn listen(path: &str) -> io::Result<UnixListener> {
    if let Err(e) = fs::remove_file(path)
        && e.kind() != io::ErrorKind::NotFound
    {
        return Err(e);
    }
    UnixListener::bind(path)
}
fn private(s: &UnixStream) -> bool {
    unsafe {
        let mut peer: libc::ucred = std::mem::zeroed();
        let mut n = std::mem::size_of_val(&peer) as libc::socklen_t;
        libc::getsockopt(
            s.as_raw_fd(),
            libc::SOL_SOCKET,
            libc::SO_PEERCRED,
            (&mut peer as *mut libc::ucred).cast(),
            &mut n,
        ) == 0
            && peer.uid == libc::geteuid()
    }
}
fn readable(f: &impl AsRawFd) -> libc::pollfd {
    libc::pollfd {
        fd: f.as_raw_fd(),
        events: libc::POLLIN,
        revents: 0,
    }
}
fn poll(fds: &mut [libc::pollfd], timeout: i32) -> io::Result<()> {
    loop {
        if unsafe { libc::poll(fds.as_mut_ptr(), fds.len() as _, timeout) } >= 0 {
            return Ok(());
        }
        let e = io::Error::last_os_error();
        if e.kind() != io::ErrorKind::Interrupted {
            return Err(e);
        }
    }
}
fn node(expected: Option<&str>) -> io::Result<()> {
    let control = UnixStream::connect("issuer")?;
    if !private(&control) {
        return Err(io::ErrorKind::PermissionDenied.into());
    }
    let mut buf = BufReader::new(&control);
    let mut line = String::new();
    buf.read_line(&mut line)?;
    let fields: Vec<_> = line.split_whitespace().collect();
    let ["inventory-v1", epoch, n, ..] = fields.as_slice() else {
        return Err(io::Error::other("owner unavailable"));
    };
    if expected.is_some_and(|known| known != *epoch)
        || n.parse::<usize>()
            .ok()
            .filter(|count| (1..=100).contains(count))
            .is_none_or(|count| fields.len() != 3 + count * 7)
    {
        return Err(io::Error::other("wrong owner or inventory"));
    }
    let ports = [listen(PORTS[0])?, listen(PORTS[1])?];
    println!("ready {epoch} {n}");
    let mut fds = [readable(&control), readable(&ports[0]), readable(&ports[1])];
    loop {
        poll(&mut fds, -1)?;
        if fds[0].revents != 0 {
            return Err(io::Error::other("owner interrupted; status unknown"));
        }
        for (role, port) in ports.iter().enumerate() {
            if fds[role + 1].revents != 0 {
                let (client, _) = port.accept()?;
                if private(&client)
                    && unsafe { admit(control.as_raw_fd(), client.as_raw_fd(), &mut (role as u8)) }
                        < 0
                {
                    return Err(io::Error::last_os_error());
                }
            }
        }
    }
}

struct Peer {
    stream: UnixStream,
    id: u64,
    role: u8,
    generation: u64,
    pane: Option<usize>,
    watch: Option<u64>,
    line: Vec<u8>,
}
impl Peer {
    fn answer(
        &mut self,
        line: &str,
        panes: &mut [Pane],
        epoch: &str,
        generation: u64,
        evicted: u64,
    ) -> String {
        let parts: Vec<_> = line.split_whitespace().collect();
        if let ["join-v1", index, target] = parts.as_slice() {
            if self.pane.is_some() || (*target != "new" && *target != epoch) {
                return "wrong-owner\n".into();
            }
            let Some(i) = index.parse().ok().filter(|&v: &usize| v < panes.len()) else {
                return "no-pane\n".into();
            };
            self.pane = Some(i);
            return panes[i].screen(epoch, evicted);
        }
        let Some(i) = self.pane else {
            return "join-first\n".into();
        };
        let pane = &mut panes[i];
        match parts.as_slice() {
            ["get"] => pane.screen(epoch, evicted),
            ["watch"] => {
                self.watch = Some(pane.revision);
                pane.screen(epoch, evicted)
            }
            _ if self.role == 0 => "observer\n".into(),
            _ if self.generation != generation => "revoked\n".into(),
            _ => pane.command(self.id, &parts),
        }
    }
    fn pump(
        &mut self,
        ready: bool,
        panes: &mut [Pane],
        epoch: &str,
        generation: u64,
        evicted: u64,
    ) -> io::Result<()> {
        if ready {
            let mut b = [0; 8192];
            let n = self.stream.read(&mut b)?;
            if n == 0 {
                return Err(io::ErrorKind::UnexpectedEof.into());
            }
            for chunk in b[..n].split_inclusive(|&c| c == b'\n') {
                if self.line.len() + chunk.len() > 16384 {
                    return Err(io::ErrorKind::InvalidData.into());
                }
                self.line.extend_from_slice(chunk);
                if chunk.last() == Some(&b'\n') {
                    let mut data = std::mem::take(&mut self.line);
                    let line =
                        std::str::from_utf8(&data).map_err(|_| io::ErrorKind::InvalidData)?;
                    let msg = self.answer(line, panes, epoch, generation, evicted);
                    self.stream.write_all(msg.as_bytes())?;
                    data.clear();
                    self.line = data;
                }
            }
        }
        if let Some(last) = self.watch {
            let pane = &panes[self.pane.unwrap()];
            if last != pane.revision {
                self.stream
                    .write_all(pane.screen(epoch, evicted).as_bytes())?;
                self.watch = Some(pane.revision);
            }
        }
        Ok(())
    }
}

fn owner(n: usize, split: bool) -> io::Result<()> {
    if !(1..=100).contains(&n) {
        return Err(io::ErrorKind::InvalidInput.into());
    }
    let lock = File::open(".")?;
    lock.try_lock().map_err(io::Error::other)?;
    let epoch = fs::read_to_string("/proc/sys/kernel/random/uuid")?;
    let epoch = epoch.trim();
    let mut panes = (0..n)
        .map(|_| Pane::open())
        .collect::<io::Result<Vec<_>>>()?;
    let ports = if split {
        vec![listen("issuer")?]
    } else {
        vec![listen(PORTS[0])?, listen(PORTS[1])?]
    };
    let mut node: Option<UnixStream> = None;
    let mut peers: Vec<Peer> = vec![];
    let (mut counter, mut generation, mut evicted) = (0, 1, 0);
    let mut fds = Vec::new();
    println!("ready {epoch} {n}");
    loop {
        fds.clear();
        fds.extend(panes.iter().map(Pane::interest));
        fds.extend(ports.iter().map(readable));
        fds.extend(node.iter().map(readable));
        let base = fds.len();
        fds.extend(peers.iter().map(|p| readable(&p.stream)));
        let child_base = fds.len();
        fds.extend(panes.iter().map(Pane::child_interest));
        poll(&mut fds, -1)?;
        for (i, p) in panes.iter_mut().enumerate() {
            p.pump(fds[i].revents, fds[child_base + i].revents != 0)?;
        }
        let mut incoming = None;
        if let Some(s) = &node
            && fds[n + 1].revents != 0
        {
            let mut role = 0;
            let fd = unsafe { admit(s.as_raw_fd(), -1, &mut role) };
            if fd < 0 {
                node = None;
                generation += 1;
                for p in &mut panes {
                    p.revoke(None)
                }
            } else {
                incoming = Some((unsafe { UnixStream::from_raw_fd(fd) }, role));
            }
        }
        for (role, port) in ports.iter().enumerate() {
            if fds[n + role].revents == 0 {
                continue;
            }
            let (mut s, _) = port.accept()?;
            if !private(&s) {
                continue;
            }
            s.set_nonblocking(true)?;
            if split {
                if node.is_none() {
                    let inventory = panes
                        .iter()
                        .map(Pane::inventory)
                        .collect::<Vec<_>>()
                        .join(" ");
                    if writeln!(s, "inventory-v1 {epoch} {n} {inventory}").is_ok() {
                        node = Some(s)
                    }
                }
            } else {
                incoming = Some((s, role as u8));
                break;
            }
        }
        for i in (0..peers.len()).rev() {
            if let Err(err) = peers[i].pump(
                fds[base + i].revents != 0,
                &mut panes,
                epoch,
                generation,
                evicted,
            ) {
                let peer = peers.swap_remove(i);
                if err.kind() == io::ErrorKind::WouldBlock {
                    evicted += 1
                }
                if let Some(i) = peer.pane {
                    panes[i].revoke(Some(peer.id));
                }
            }
        }
        if let Some((stream, role)) = incoming
            && peers.len() < LIMIT
        {
            stream.set_nonblocking(true)?;
            counter += 1;
            peers.push(Peer {
                stream,
                id: counter,
                role,
                generation,
                pane: None,
                watch: None,
                line: Vec::new(),
            });
        }
    }
}

fn main() -> io::Result<()> {
    let dir = fs::metadata(".")?;
    if dir.mode() & 0o077 != 0 || dir.uid() != unsafe { libc::geteuid() } {
        return Err(io::Error::other("use a private working directory (0700)"));
    }
    unsafe { libc::umask(0o077) };
    let args: Vec<_> = std::env::args().skip(1).collect();
    let arg = args.get(1).map(String::as_str);
    match args.first().map(String::as_str) {
        Some(mode @ ("keeper" | "single")) => {
            owner(arg.unwrap_or("1").parse().unwrap_or(0), mode == "keeper")
        }
        Some("node") => node(arg),
        Some(mode @ ("attach" | "observe" | "peek")) => client::run(
            mode,
            arg.unwrap_or("0"),
            args.get(2).map_or("new", String::as_str),
        ),
        _ => Err(io::Error::other(
            "single|keeper [count]; node [epoch]; attach|observe|peek [index [epoch]]",
        )),
    }
}
