//! Disposable Linux provider host. Discovery never starts extension code.
//! A lens sees one approved display row, not a window, path or workspace socket.
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    env, fs,
    io::{BufRead, BufReader, Read, Write},
    os::unix::{
        fs::{MetadataExt, OpenOptionsExt},
        net::UnixStream,
        process::CommandExt,
    },
    path::Path,
    process::{Command, Stdio},
    sync::mpsc,
    thread,
    time::Duration,
};

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;
const MAX: u64 = 32 * 1024;
const PREFIX: &str = "# gentrix-lens ";

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    protocol: u8,
    id: String,
    accepts: Vec<String>,
    requires: Vec<String>,
}

#[derive(Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
struct Offer {
    pane: String,
    revision: u64,
    pin: String,
    recipient: String,
}
struct Candidate {
    offer: Offer,
    source: String,
}

// Only an explicitly chosen, owner-private installation directory is searched.
// Keep the exact bytes from admission until execution; don't reopen by name.
fn discover(directory: &Path, selection: &Value) -> Result<Vec<Candidate>> {
    let root = fs::symlink_metadata(directory)?;
    // SAFETY: geteuid returns a scalar with no arguments.
    if !root.is_dir() || root.mode() & 0o077 != 0 || root.uid() != unsafe { libc::geteuid() } {
        return Err("use a private lens directory owned by this user".into());
    }
    let mut found = Vec::new();
    let mut ids = std::collections::BTreeSet::new();
    let mime = selection["mime"].as_str().ok_or("missing media type")?;
    for entry in fs::read_dir(directory)? {
        let entry = entry?;
        if entry.path().extension().is_none_or(|ext| ext != "lens") {
            continue;
        }
        if ids.len() >= 32 || !entry.file_type()?.is_file() {
            return Err("expected up to 32 regular packages".into());
        }
        let file = fs::OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
            .open(entry.path())?;
        let meta = file.metadata()?;
        if !meta.is_file() || meta.uid() != root.uid() || meta.mode() & 0o022 != 0 {
            return Err("untrusted package owner or mode".into());
        }
        let mut source = String::new();
        file.take(MAX + 1).read_to_string(&mut source)?;
        if source.len() as u64 > MAX {
            return Err("oversize lens".into());
        }
        let header = source
            .lines()
            .next()
            .and_then(|s| s.strip_prefix(PREFIX))
            .ok_or("missing lens manifest")?;
        let manifest: Manifest = serde_json::from_str(header)?;
        if manifest.protocol != 1 || manifest.requires != ["selection.read-once"] {
            return Err("unsupported protocol or capability".into());
        }
        let id = manifest.id;
        if id.is_empty()
            || id.len() > 64
            || !id
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || b".-_".contains(&c))
            || !ids.insert(id.clone())
        {
            return Err("invalid or duplicate lens identity".into());
        }
        if !manifest.accepts.iter().any(|s| s == mime) {
            continue;
        }
        let recipient = format!("{id}:{}", hex::encode(Sha256::digest(source.as_bytes())));
        let offer = Offer {
            pane: selection["pane"].as_str().ok_or("missing pane")?.into(),
            revision: selection["revision"].as_u64().ok_or("missing revision")?,
            pin: selection["pin"].as_str().ok_or("missing pin")?.into(),
            recipient,
        };
        found.push(Candidate { offer, source });
    }
    found.sort_unstable_by(|a, b| a.offer.recipient.cmp(&b.offer.recipient));
    Ok(found)
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Card {
    title: String,
    fields: Vec<[String; 2]>,
}
fn render(source: &str, input: Vec<u8>) -> Result<Card> {
    // No home, project, network, /proc, credentials or inherited handles. The
    // interpreter runs the admitted source, never a manifest-supplied command.
    let mut cmd = Command::new("/usr/bin/bwrap");
    cmd.env_clear()
        .args([
            "--unshare-all",
            "--new-session",
            "--die-with-parent",
            "--clearenv",
            "--ro-bind",
            "/usr/lib",
            "/usr/lib",
            "--symlink",
            "usr/lib",
            "/lib",
            "--symlink",
            "usr/lib",
            "/lib64",
            "--ro-bind",
            "/usr/bin/python3",
            "/usr/bin/python3",
            "--dev",
            "/dev",
            "--chdir",
            "/",
            "--cap-drop",
            "ALL",
            "/usr/bin/python3",
            "-I",
            "-S",
            "-B",
            "-c",
            source,
        ])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    // SAFETY: setrlimit is called before exec with stack-only values. No
    // allocation, locks or callbacks after fork on the success path.
    unsafe {
        cmd.pre_exec(|| {
            for (key, limit) in [
                (libc::RLIMIT_AS, 128 << 20),
                (libc::RLIMIT_CPU, 1),
                (libc::RLIMIT_CORE, 0),
            ] {
                let bound = libc::rlimit {
                    rlim_cur: limit,
                    rlim_max: limit,
                };
                if libc::setrlimit(key, &bound) != 0 {
                    return Err(std::io::Error::last_os_error());
                }
            }
            Ok(())
        });
    }
    let mut child = cmd.spawn()?;
    let mut stdin = child.stdin.take().unwrap();
    let out = child.stdout.take().unwrap();
    let (tx, rx) = mpsc::channel();
    thread::spawn(move || {
        let exchange = || -> std::io::Result<Vec<u8>> {
            stdin.write_all(&input)?;
            drop(stdin);
            let mut bytes = Vec::new();
            out.take(MAX + 1).read_to_end(&mut bytes)?;
            Ok(bytes)
        };
        let _ = tx.send(exchange());
    });
    // EOF alone is not a receipt. A provider may close stdout then stall.
    let deadline = std::time::Instant::now() + Duration::from_millis(900);
    let result = loop {
        if let Some(status) = child.try_wait()? {
            if !status.success() {
                return Err("isolated lens failed; no automatic retry".into());
            }
            break rx
                .recv_timeout(deadline.saturating_duration_since(std::time::Instant::now()))??;
        }
        if std::time::Instant::now() >= deadline {
            let _ = child.kill();
            child.wait()?;
            return Err("lens timed out; approval consumed".into());
        }
        thread::sleep(Duration::from_millis(4));
    };
    if result.len() as u64 > MAX {
        return Err("oversize card".into());
    }
    let card: Card = serde_json::from_slice(&result)?;
    if card.fields.is_empty()
        || card.fields.len() > 32
        || card.title.is_empty()
        || std::iter::once(&card.title)
            .chain(card.fields.iter().flatten())
            .any(|s| s.len() > 1024 || s.chars().any(char::is_control))
    {
        return Err("invalid card".into());
    }
    Ok(card)
}

struct Inspector(BufReader<UnixStream>);
impl Inspector {
    fn ask(&mut self, packet: Value) -> Result<Value> {
        writeln!(self.0.get_mut(), "{packet}")?;
        let mut line = String::new();
        self.0.by_ref().take(128 << 10).read_line(&mut line)?;
        if !line.ends_with('\n') {
            return Err("lost or oversized reply".into());
        }
        let reply: Value = serde_json::from_str(&line)?;
        if let Some(error) = reply["error"].as_str() {
            return Err(error.into());
        }
        Ok(reply)
    }
    fn selection(&mut self, pane: &str) -> Result<Value> {
        let list = self.ask(json!({"op":"list"}))?;
        if !list["panes"]
            .as_array()
            .is_some_and(|panes| panes.iter().any(|p| p["id"] == pane && p["tool"] == "data"))
        {
            return Err("select a Data pane".into());
        }
        self.ask(json!({"op":"selected","pane":pane,"revision":list["revision"]}))
    }
}
fn main() -> Result<()> {
    let args: Vec<_> = env::args().skip(1).collect();
    let [root, dir, op, arg] = args.as_slice() else {
        return Err("lens ROOT INSTALL_DIR choices PANE | render OFFER_JSON".into());
    };
    let conn = UnixStream::connect(Path::new(root).join("inspect"))?;
    conn.set_read_timeout(Some(Duration::from_secs(6)))?;
    let mut inspector = Inspector(BufReader::new(conn));
    let directory = Path::new(dir);
    match op.as_str() {
        "choices" => {
            let choices = discover(directory, &inspector.selection(arg)?)?;
            let offers: Vec<_> = choices.into_iter().map(|c| c.offer).collect();
            println!("{}", serde_json::to_string(&offers)?);
        }
        "render" => {
            let offer: Offer = serde_json::from_str(arg)?;
            let selection = inspector.selection(&offer.pane)?;
            let candidate = discover(directory, &selection)?
                .into_iter()
                .find(|c| c.offer == offer)
                .ok_or("lens or selection changed; choose again")?;
            let mut read = serde_json::to_value(&offer)?;
            read["op"] = json!("read");
            let reply = inspector.ask(read)?;
            let row = json!({"protocol":1,"columns":reply["columns"],"row":reply["row"]});
            let card = render(&candidate.source, serde_json::to_vec(&row)?)?;
            let current = inspector.selection(&offer.pane)?;
            if !discover(directory, &current)?
                .iter()
                .any(|c| c.offer == offer)
            {
                return Err("discarded late card".into());
            }
            println!(
                "{}",
                json!({"recipient":offer.recipient,"revision":offer.revision,"pane":offer.pane,"card":card})
            );
        }
        _ => return Err("expected choices or render".into()),
    }
    Ok(())
}
