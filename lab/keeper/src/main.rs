//! Linux PTY owner, replaceable admission node and independent local clients.
mod cli;
mod client;
mod lifecycle;
mod pane;
use pane::Pane;
use std::fs::{self, File};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::os::fd::{AsRawFd, FromRawFd};
use std::os::unix::fs::{FileTypeExt, MetadataExt};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::Path;

unsafe extern "C" {
    fn admit(node: i32, client: i32, role: *mut u8) -> i32;
}
const PORTS: [&str; 2] = ["view", "control"];
const LIMIT: usize = 128;

// A replacement node can rebind while its predecessor is still exiting.
// Only unlink a pathname that still identifies our own socket.
struct Endpoint {
    socket: UnixListener,
    path: &'static str,
    inode: u64,
}

impl AsRawFd for Endpoint {
    fn as_raw_fd(&self) -> i32 {
        self.socket.as_raw_fd()
    }
}

impl Drop for Endpoint {
    fn drop(&mut self) {
        if fs::symlink_metadata(self.path).is_ok_and(|m| m.ino() == self.inode) {
            let _ = fs::remove_file(self.path);
        }
    }
}

fn listen(path: &'static str) -> io::Result<Endpoint> {
    match fs::symlink_metadata(path) {
        Ok(m) if m.file_type().is_socket() && m.uid() == unsafe { libc::geteuid() } => {
            match UnixStream::connect(path) {
                Err(e) if e.kind() == io::ErrorKind::ConnectionRefused => fs::remove_file(path)?,
                Err(e) => return Err(e),
                Ok(_) => return Err(io::Error::other(format!("endpoint {path} already in use"))),
            }
        }
        Ok(_) => return Err(io::Error::other(format!("refusing to unlink non-endpoint {path}"))),
        Err(e) if e.kind() == io::ErrorKind::NotFound => {}
        Err(e) => return Err(e),
    }
    let socket = UnixListener::bind(path)?;
    Ok(Endpoint { socket, path, inode: fs::symlink_metadata(path)?.ino() })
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
    let mut control = UnixStream::connect("issuer")
        .map_err(|_| io::Error::other("keeper unavailable; status unknown. Check owner before starting a fresh session; never replay input."))?;
    if !private(&control) {
        return Err(io::ErrorKind::PermissionDenied.into());
    }
    let mut buf = BufReader::new(&control);
    let mut line = String::new();
    buf.read_line(&mut line)?;
    let fields: Vec<_> = line.split_whitespace().collect();
    let ["inventory-v1", epoch, n, ..] = fields.as_slice() else {
        return Err(io::Error::other("keeper unavailable or node already active; check list"));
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
            let mut message = [0];
            if control.read_exact(&mut message).is_ok() && message == [b'Q'] {
                return Ok(());
            }
            return Err(io::Error::other("owner interrupted; status unknown, do not replay input"));
        }
        for (role, port) in ports.iter().enumerate() {
            if fds[role + 1].revents != 0 {
                let (client, _) = port.socket.accept()?;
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
        if let ["list-v1", target] = parts.as_slice() {
            if *target != "new" && *target != epoch {
                return "wrong-owner\n".into();
            }
            use std::fmt::Write;
            let mut msg = format!("panes {epoch} {}\n", panes.len());
            for (i, pane) in panes.iter().enumerate() {
                writeln!(msg, "{i} {}", pane.describe()).unwrap();
            }
            return msg;
        }
        if let ["join-v1", index, target] = parts.as_slice() {
            if self.pane.is_some() || (*target != "new" && *target != epoch) {
                return "wrong-owner\n".into();
            }
            let Some(i) = index.parse().ok().filter(|&v: &usize| v < panes.len())
                .or_else(|| panes.iter().position(|p| p.name == *index)) else {
                return "no-pane\n".into();
            };
            self.pane = Some(i);
            return panes[i].screen(epoch, evicted);
        }
        let Some(i) = self.pane else {
            return "join-first\n".into();
        };
        if let ["name", name] = parts.as_slice()
            && self.role == 1 && self.generation == generation
        {
            if !cli::valid_name(name) || panes.iter().enumerate().any(|(j,p)| j != i && p.name == *name) {
                return "invalid-or-duplicate-name\n".into();
            }
            panes[i].name = (*name).to_owned();
            return "named\n".into();
        }
        let pane = &mut panes[i];
        match parts.as_slice() {
            ["get"] => pane.screen(epoch, evicted),
            ["grid-v1", since] => match since.parse() {
                Ok(since) => pane.grid(epoch, since),
                Err(_) => "invalid\n".into(),
            },
            ["watch"] => {
                self.watch = Some(pane.revision);
                pane.screen(epoch, evicted)
            }
            _ if self.role == 0 => "observer\n".into(),
            _ if self.generation != generation => "revoked\n".into(),
            ["terminate-v1", target] if *target != epoch => "wrong-owner\n".into(),
            ["terminate-v1", _] if pane.session().is_none() => "closed\n".into(),
            ["terminate-v1", _] => match lifecycle::terminate(pane) {
                Ok(()) => "terminated\n".into(),
                Err(e) => format!("termination failed: {e}\n"),
            },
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
    ) -> io::Result<bool> {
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
                    if let Some(target) = line.trim_end().strip_prefix("stop-v1 ")
                        && self.role == 1 && self.generation == generation
                    {
                        if target == epoch {
                            return Ok(true);
                        }
                        self.stream.write_all(b"wrong-owner\n")?;
                        continue;
                    }
                    let msg = self.answer(line, panes, epoch, generation, evicted);
                    self.stream.write_all(msg.as_bytes())?;
                    data.clear();
                    self.line = data;
                }
            }
        }
        Ok(false)
    }

    fn notify(&mut self, panes: &[Pane], epoch: &str, evicted: u64) -> io::Result<()> {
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

fn owner(n: usize, split: bool, cwd: Option<&Path>) -> io::Result<()> {
    let lock = File::open(".")?;
    lock.try_lock().map_err(|e| io::Error::other(format!("runtime in use: {e}; try list or recover")))?;
    let home = std::env::current_dir()?.join("home");
    match fs::create_dir(&home) {
        Err(e) if e.kind() == io::ErrorKind::AlreadyExists => {
            let md = fs::symlink_metadata(&home)?;
            if !md.is_dir() || md.uid() != unsafe { libc::geteuid() } {
                return Err(io::Error::other("home must be an owned directory, not a symlink"));
            }
        }
        result => result?,
    }
    let epoch = fs::read_to_string("/proc/sys/kernel/random/uuid")?;
    let epoch = epoch.trim();
    let mut panes = (0..n)
        .map(|i| Pane::open(i, &home, cwd.unwrap_or(&home)))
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
    let signals = lifecycle::signals(false)?;
    println!("ready {epoch} {n}");
    let mut stopper = 'serve: loop {
        fds.clear();
        fds.extend(panes.iter().map(Pane::interest));
        fds.extend(ports.iter().map(readable));
        fds.extend(node.iter().map(readable));
        let base = fds.len();
        fds.extend(peers.iter().map(|p| readable(&p.stream)));
        let child_base = fds.len();
        fds.extend(panes.iter().map(Pane::child_interest));
        fds.push(readable(&signals));
        poll(&mut fds, -1)?;
        if fds.last().unwrap().revents != 0 {
            break None;
        }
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
            let (mut s, _) = port.socket.accept()?;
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
            let result = peers[i].pump(
                fds[base + i].revents != 0,
                &mut panes,
                epoch,
                generation,
                evicted,
            );
            if let Ok(true) = result {
                break 'serve Some(peers.swap_remove(i).stream);
            }
            if let Err(err) = result {
                let peer = peers.swap_remove(i);
                if err.kind() == io::ErrorKind::WouldBlock {
                    evicted += 1
                }
                if let Some(i) = peer.pane {
                    panes[i].revoke(Some(peer.id));
                }
            }
        }
        // A command can change another peer's grant without producing PTY
        // traffic. Publish after all commands, regardless of connection order.
        peers.retain_mut(|peer| {
            if let Err(err) = peer.notify(&panes, epoch, evicted) {
                if err.kind() == io::ErrorKind::WouldBlock {
                    evicted += 1;
                }
                if let Some(i) = peer.pane {
                    panes[i].revoke(Some(peer.id));
                }
                return false;
            }
            true
        });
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
    };
    if let Some(mut node) = node {
        let _ = node.write_all(b"Q");
    }
    for peer in &mut peers {
        if peer.watch.is_some() {
            let _ = peer.stream.write_all(b"stopped\n");
        }
    }
    drop(peers);
    drop(ports);
    lifecycle::shutdown(&panes)?;
    drop(panes);
    drop(lock);
    if let Some(stream) = &mut stopper {
        stream.write_all(b"stopped\n")?;
    }
    Ok(())
}

fn main() {
    if let Err(error) = cli::run() {
        eprintln!("gentrix: {error}");
        std::process::exit(1);
    }
}
