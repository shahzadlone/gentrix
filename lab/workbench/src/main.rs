//! Linux study: same-user local sockets, not a sandbox or network service.
mod catalog;
mod service;
mod terminal;
mod workspace;

use serde_json::{Value, json};
use std::{
    env, fs,
    io::{self, BufRead, BufReader, Read, Write},
    os::unix::{
        fs::{FileTypeExt, MetadataExt},
        net::{UnixListener, UnixStream},
    },
    path::{Path, PathBuf},
    sync::mpsc,
    thread,
    time::Duration,
};
use workspace::Workspace;
type Result<T, E = Box<dyn std::error::Error>> = std::result::Result<T, E>;

// The catalog has one writer. A slow or idle socket must not occupy it. Each
// reader may have only one request outstanding, including state polling.
enum Event {
    Call(u64, bool, Value, mpsc::SyncSender<Value>),
    Depart(u64),
    Shutdown,
}
fn connection(
    id: u64,
    inspect: bool,
    stream: UnixStream,
    queue: &mpsc::SyncSender<Event>,
) -> Result<()> {
    stream.set_write_timeout(Some(Duration::from_secs(3)))?;
    let mut reader = BufReader::new(stream);
    let mut bytes = Vec::new();
    let mut line = String::new();
    loop {
        line.clear();
        if reader.by_ref().take(16384).read_line(&mut line)? == 0 {
            return Ok(());
        }
        if !line.ends_with('\n') {
            return Err("oversized request".into());
        }
        let request = serde_json::from_str(&line)?;
        let (reply, rx) = mpsc::sync_channel(1);
        queue.send(Event::Call(id, inspect, request, reply))?;
        let answer = rx.recv()?;
        bytes.clear();
        serde_json::to_writer(&mut bytes, &answer)?;
        bytes.push(b'\n');
        let result = reader.get_mut().write_all(&bytes);
        if answer["stopped"] == "workspace" {
            queue.send(Event::Shutdown)?;
            return Ok(());
        }
        result?;
    }
}
fn endpoint(path: &str) -> Result<UnixListener> {
    match fs::symlink_metadata(path) {
        Ok(m) if m.file_type().is_socket() => fs::remove_file(path)?,
        Ok(_) => return Err(format!("refusing to replace {path}").into()),
        Err(e) if e.kind() == io::ErrorKind::NotFound => {}
        Err(e) => return Err(e.into()),
    }
    Ok(UnixListener::bind(path)?)
}
fn serve(epoch: &str, program: PathBuf, bare: bool) -> Result<()> {
    let lock = fs::File::options()
        .create(true)
        .truncate(false)
        .write(true)
        .open("workbench.lock")?;
    lock.try_lock()?;
    let shell = terminal::Terminal::connect(epoch.into())?;
    let store = catalog::Catalog::open(&env::current_dir()?.join("catalog"))?;
    let mut app = Workspace::start(store, shell, program)?;
    if !bare && let Err(e) = app.register() {
        eprintln!("provider unavailable; shell still available: {e}");
    }
    let (queue, events) = mpsc::sync_channel(32);
    for (port, inspect) in [("workspace", false), ("inspect", true)] {
        let listener = endpoint(port)?;
        let queue = queue.clone();
        thread::spawn(move || {
            for (n, client) in listener.incoming().enumerate() {
                let Ok(client) = client else { break };
                let tx = queue.clone();
                thread::spawn(move || {
                    let id = (n as u64) * 2 + u64::from(inspect);
                    let _ = connection(id, inspect, client, &tx);
                    let _ = tx.send(Event::Depart(id));
                });
            }
        });
    }
    drop(queue);
    println!("ready {epoch}");
    for event in events {
        match event {
            Event::Shutdown => break,
            Event::Depart(id) => app.release(id),
            Event::Call(id, inspect, q, tx) => {
                if !inspect && q["op"] == "shutdown" && q["owner"] == epoch {
                    if tx.send(json!({"stopped":"workspace"})).is_err() {
                        break;
                    }
                    continue;
                }
                let result = app
                    .handle(id, inspect, q)
                    .unwrap_or_else(|e| json!({"error":e.to_string()}));
                let _ = tx.send(result);
            }
        }
    }
    Ok(())
}

// A second presentation of the same page, not a terminal running a file
// browser. The marker and row order come from the workspace, not a new query.
fn show(state: &Value, id: &str) -> Result<()> {
    use unicode_width::UnicodeWidthStr;
    let pane = state["panes"]
        .as_array()
        .ok_or("missing panes")?
        .iter()
        .find(|p| p["id"] == id)
        .ok_or("pane not visible")?;
    if pane["type"] == "terminal" {
        print!("{}", pane["text"].as_str().ok_or("no transcript")?);
        return Ok(());
    }
    let rows = pane["rows"].as_array().ok_or("no rows")?;
    let header = &pane["columns"];
    let widths: Vec<_> = (0..header.as_array().ok_or("no header")?.len())
        .map(|i| {
            std::iter::once(header)
                .chain(rows)
                .map(|row| row[i].as_str().unwrap_or("").width())
                .max()
                .unwrap()
        })
        .collect();
    println!(
        "{} · {} · {}",
        id,
        pane["title"].as_str().unwrap_or(""),
        pane["detail"].as_str().unwrap_or("")
    );
    for (i, row) in std::iter::once(header).chain(rows).enumerate() {
        let selected = i > 0 && pane["selected"] == i - 1;
        print!("{}", if selected { "> " } else { "  " });
        for (col, w) in widths.iter().enumerate() {
            let text = row[col].as_str().unwrap_or("");
            print!("{text}{:padding$}", "", padding = w - text.width() + 2);
        }
        println!();
    }
    Ok(())
}

fn main() -> Result<()> {
    let args: Vec<_> = env::args().skip(1).collect();
    let usage = "gentrix-workbench ROOT serve EPOCH PROVIDER [--bare] | ROOT call|inspect JSON | ROOT show PANE";
    let root = args.first().ok_or(usage)?;
    let root = Path::new(root).canonicalize()?;
    let meta = fs::metadata(&root)?;
    // SAFETY: getuid and umask take no pointers. This is before starting threads.
    if meta.mode() & 0o077 != 0 || meta.uid() != unsafe { libc::geteuid() } {
        return Err("private owner-only study directory required".into());
    }
    unsafe {
        libc::umask(0o077);
    }
    let words: Vec<_> = args[1..].iter().map(String::as_str).collect();
    match words.as_slice() {
        ["serve", epoch, path, flags @ ..] if flags.is_empty() || flags == ["--bare"] => {
            let program = Path::new(path).canonicalize()?;
            env::set_current_dir(root)?;
            serve(epoch, program, !flags.is_empty())
        }
        [kind @ ("call" | "inspect" | "show"), request] => {
            let mut socket = UnixStream::connect(root.join(if *kind == "inspect" {
                "inspect"
            } else {
                "workspace"
            }))?;
            socket.set_read_timeout(Some(Duration::from_secs(8)))?;
            let packet: Value = if *kind == "show" {
                json!({"op":"state"})
            } else {
                serde_json::from_str(request)?
            };
            writeln!(socket, "{packet}")?;
            let mut answer = String::new();
            BufReader::new(socket).read_line(&mut answer)?;
            let reply: Value = serde_json::from_str(&answer)?;
            if let Some(err) = reply["error"].as_str() {
                return Err(err.into());
            }
            if *kind == "show" {
                return show(&reply["state"], request);
            }
            print!("{answer}");
            Ok(())
        }
        _ => Err(usage.into()),
    }
}
