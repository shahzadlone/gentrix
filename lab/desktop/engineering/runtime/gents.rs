//! One serialized rc8 session in the trial's private network namespace. The fixture
//! seeds node/, work/ and scope.json; GENTS names its pinned, absolute CLI path.
//! Only review submits a turn. Reopening and inspect never answer or resubmit one.
use serde::Serialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::env;
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::Arc;
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

const PROMPT: &str = "Please write the single word maple to /work/leaf.txt. Use write exactly once. No other actions.";
const TARGET: &str = "/work/leaf.txt";
const QUEUE: &str = "node/.gents/plugin-approvals/v3";
const LOCK: &str = "node/.gents/.plugin-approvals.lock";
const PREFERENCES: &str = "node/.gents/workspace-approvals.json";
const ENDPOINT: &str = "http://127.0.0.1:9191/api/v0/graphql";

type Check<T> = Result<T, String>;
fn reason(e: impl std::fmt::Display) -> String {
    e.to_string()
}
fn digest(bytes: impl AsRef<[u8]>) -> String {
    hex::encode(Sha256::digest(bytes))
}
fn field<'a>(v: &'a Value, name: &str) -> Check<&'a str> {
    v[name]
        .as_str()
        .filter(|s| !s.is_empty())
        .ok_or_else(|| format!("missing {name}"))
}
fn regular(path: impl AsRef<Path>) -> Check<File> {
    let file = File::options()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)
        .map_err(reason)?;
    if !file.metadata().map_err(reason)?.is_file() {
        return Err("expected regular file".into());
    }
    Ok(file)
}
fn document(path: impl AsRef<Path>) -> Check<Value> {
    serde_json::from_reader(io::BufReader::new(regular(path)?)).map_err(reason)
}
fn empty_root() -> Check<()> {
    if fs::read_dir("work").map_err(reason)?.next().is_some() {
        return Err("tool root is not empty".into());
    }
    Ok(())
}
fn eligible(scope: &Value) -> Check<()> {
    let ask = json!({"entries":[{"workspace":scope["workspace"],
        "selection":{"mode":"ask","revision":scope["revision"]}}]});
    if document("scope.json")? != *scope || document(PREFERENCES)? != ask {
        return Err("workspace or approval policy changed".into());
    }
    empty_root()
}

// The v3 question binds a session and input, not a request/call ID. Never
// choose between concurrent questions or operate over an unconsumed answer.
fn queued() -> Check<Option<PathBuf>> {
    let entries = match fs::read_dir(QUEUE) {
        Ok(entries) => entries,
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(None),
        Err(e) => return Err(reason(e)),
    };
    let mut found = None;
    for entry in entries {
        let path = entry.map_err(reason)?.path();
        match path.extension().and_then(|s| s.to_str()) {
            Some("json") if found.is_none() => found = Some(path),
            Some("json" | "decision") => return Err("ambiguous approval queue".into()),
            _ => (),
        }
    }
    Ok(found)
}

// rc8 hashes the serialized WriteFileArgs, including defaults in declaration
// order. This is deliberately not the sorted JSON used for the scope digest.
#[derive(Serialize)]
struct WriteFileArgs<'a> {
    path: &'a str,
    content: &'a str,
    raw_json: bool,
    expected_content_hash: Option<&'a str>,
    overwrite: bool,
}
fn action(call: &Value) -> Check<Value> {
    let word = field(&call["arguments"], "content")?;
    if call["function_name"] != "write"
        || !matches!(word, "maple" | "cedar")
        || call["arguments"] != json!({"path":TARGET,"content":word})
    {
        return Err("unexpected tool or arguments".into());
    }
    let args = WriteFileArgs {
        path: TARGET,
        content: word,
        raw_json: false,
        expected_content_hash: None,
        overwrite: false,
    };
    let input = digest(serde_json::to_vec(&args).map_err(reason)?);
    Ok(
        json!({"kind":"fileMutation","tool":"write","inputDigest":input,
        "path":TARGET,"root":"/work","existed":false}),
    )
}

// Reject even short-lived changes to the reviewed directory and a restarted
// appliance. The runner supplies the isolated rc8 supervisor PID, never a UI.
struct Watch {
    events: OwnedFd,
    runtime: OwnedFd,
}
impl Watch {
    fn open() -> Check<Self> {
        let pid = env::var("GENTS_PID")
            .map_err(reason)?
            .parse::<i32>()
            .map_err(reason)?;
        let own = |fd| {
            if fd < 0 {
                Err(reason(io::Error::last_os_error()))
            } else {
                Ok(unsafe { OwnedFd::from_raw_fd(fd) })
            }
        };
        let runtime = own(unsafe { libc::syscall(libc::SYS_pidfd_open, pid, 0) as i32 })?;
        let events = own(unsafe { libc::inotify_init1(libc::IN_CLOEXEC | libc::IN_NONBLOCK) })?;
        let mask = libc::IN_MODIFY
            | libc::IN_ATTRIB
            | libc::IN_CLOSE_WRITE
            | libc::IN_MOVE
            | libc::IN_CREATE
            | libc::IN_DELETE
            | libc::IN_DELETE_SELF
            | libc::IN_MOVE_SELF;
        if unsafe { libc::inotify_add_watch(events.as_raw_fd(), c"work".as_ptr(), mask) } < 0 {
            return Err(reason(io::Error::last_os_error()));
        }
        Ok(Self { events, runtime })
    }
    fn clean(&self) -> bool {
        let mut fds = [&self.events, &self.runtime].map(|f| libc::pollfd {
            fd: f.as_raw_fd(),
            events: libc::POLLIN,
            revents: 0,
        });
        unsafe { libc::poll(fds.as_mut_ptr(), 2, 0) == 0 }
    }
}
struct Pending {
    watch: Watch,
    request: String,
    call: Value,
    question: Value,
    until: Instant,
}
impl Pending {
    fn fresh(&self) -> Check<()> {
        if !self.watch.clean() {
            return Err("appliance or tool root changed".into());
        }
        let q = &self.question;
        eligible(&q["binding"]["scope"])?;
        let path = queued()?.ok_or("question retired")?;
        if path.file_stem().and_then(|s| s.to_str()) != q["id"].as_str() || document(path)? != *q {
            return Err("question changed".into());
        }
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_err(reason)?
            .as_millis();
        let start = q["created_at_ms"].as_u64().ok_or("missing creation time")?;
        let end = q["expires_at_ms"].as_u64().ok_or("missing expiry")?;
        if now < start as u128 || now >= end as u128 || Instant::now() >= self.until {
            return Err("review expired".into());
        }
        Ok(())
    }
    fn listen(self: &Arc<Self>) -> Check<()> {
        self.fresh()?;
        let mark = OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(false)
            .mode(0o600)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
            .open(Path::new(QUEUE).join(".listening"))
            .map_err(reason)?;
        mark.set_modified(SystemTime::now()).map_err(reason)?;
        // The mark expires after 15 s. A weak reference cannot keep a closed
        // review alive, and this thread has no path to publish a decision.
        let ticket = Arc::downgrade(self);
        thread::Builder::new()
            .name("gents-listener".into())
            .spawn(move || {
                loop {
                    thread::sleep(Duration::from_secs(3));
                    let Some(p) = ticket.upgrade() else { break };
                    if p.fresh().is_err() || mark.set_modified(SystemTime::now()).is_err() {
                        break;
                    }
                }
            })
            .map_err(reason)?;
        Ok(())
    }
    fn publish(&self, allow: bool) -> Check<()> {
        // File::lock uses flock(LOCK_EX) on Linux, like the rc8 waiter. No
        // subprocess or model wait inside this critical section.
        let lock = OpenOptions::new()
            .read(true)
            .write(true)
            .custom_flags(libc::O_NOFOLLOW)
            .open(LOCK)
            .map_err(reason)?;
        lock.lock().map_err(reason)?;
        self.fresh()?;
        let id = field(&self.question, "id")?;
        let tmp = Path::new(QUEUE).join(format!(".{id}.tmp"));
        let dest = Path::new(QUEUE).join(format!("{id}.decision"));
        let mut file = OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&tmp)
            .map_err(reason)?;
        let decision = json!({"allow":allow,"binding":self.question["binding"]});
        let result = file
            .write_all(decision.to_string().as_bytes())
            .and_then(|_| fs::rename(&tmp, dest));
        if result.is_err() {
            let _ = fs::remove_file(tmp);
        }
        result.map_err(reason)
    }
}

pub struct Gents {
    exe: PathBuf,
    root: PathBuf,
    scope: Value,
    pending: Option<Arc<Pending>>,
}
impl Gents {
    pub fn open() -> Check<Self> {
        let exe = PathBuf::from(env::var_os("GENTS").ok_or("missing GENTS")?);
        let scope = document("scope.json")?;
        let ws = &scope["workspace"];
        for key in ["nodeDid", "agentDid", "requesterDid", "sessionId"] {
            field(ws, key)?;
        }
        if !exe.is_absolute() || ws["path"] != "/work" || scope["revision"].as_u64().is_none() {
            return Err("invalid Gents configuration".into());
        }
        Ok(Self {
            exe,
            root: env::current_dir().map_err(reason)?,
            scope,
            pending: None,
        })
    }
    pub fn session(&self) -> String {
        self.scope["workspace"]["sessionId"]
            .as_str()
            .unwrap()
            .to_owned()
    }
    fn query(&self, args: &[&str]) -> Check<Value> {
        let out = Command::new("bwrap")
            .args([
                "--die-with-parent",
                "--unshare-all",
                "--share-net",
                "--clearenv",
                "--ro-bind",
                "/usr",
                "/usr",
                "--symlink",
                "usr/lib",
                "/lib",
                "--symlink",
                "usr/lib",
                "/lib64",
                "--proc",
                "/proc",
                "--dev",
                "/dev",
                "--tmpfs",
                "/tmp",
                "--setenv",
                "LANG",
                "C.UTF-8",
                "--setenv",
                "PATH",
                "/usr/bin",
                "--bind",
            ])
            .arg(self.root.join("node"))
            .args(["/home/node", "--setenv", "HOME", "/home/node", "--bind"])
            .arg(self.root.join("work"))
            .args(["/work", "--chdir", "/work", "--ro-bind"])
            .arg(&self.exe)
            .args(["/gents", "/usr/bin/timeout", "-k", "1s", "25s", "/gents"])
            .args(args)
            .args(["--graphql", ENDPOINT])
            .stdin(Stdio::null())
            .output()
            .map_err(reason)?;
        if !out.status.success() {
            return Err(format!(
                "Gents {}: {} {}",
                args[0],
                out.status,
                String::from_utf8_lossy(&out.stderr)
            ));
        }
        serde_json::from_slice(&out.stdout).map_err(reason)
    }
    fn identity(&self, record: &Value) -> Check<()> {
        let ws = &self.scope["workspace"];
        if record["session_id"] != ws["sessionId"]
            || record["agent_did"] != ws["agentDid"]
            || record["node_did"] != ws["nodeDid"]
        {
            return Err("Gents identity changed".into());
        }
        Ok(())
    }
    fn status(&self) -> Check<()> {
        self.check_identity(false)
    }
    fn check_identity(&self, reading_history: bool) -> Check<()> {
        let ws = &self.scope["workspace"];
        let status = self.query(&["status", "--output", "json"])?;
        let ready = status["readiness_status"] == "ready" && status["runnable_agent_count"] == 1;
        // A missing inference backend need not prevent checking a completed
        // native tool receipt. Never use this exception to start or grant work.
        let node = &status["node_readiness"];
        let readable = reading_history
            && status["readiness_status"] == "degraded"
            && status["runnable_agent_count"] == 0
            && node["process_state"] == "ready"
            && node["router_failed"] == false
            && node["default_agent_did"] == ws["agentDid"]
            && node["agents"].as_array().is_some_and(|agents| {
                matches!(agents.as_slice(),
                [a] if a["agent_did"] == ws["agentDid"] && a["state"] == "unavailable"
                && a["reason"] == "backend_temporarily_unavailable")
            });
        if !(ready || readable)
            || status["node_did"] != ws["nodeDid"]
            || status["default_agent_did"] != ws["agentDid"]
        {
            return Err("Gents unavailable".into());
        }
        let doc = self.query(&["sessions", "show", field(ws, "sessionId")?])?;
        self.identity(&doc)?;
        if doc["requester_did"] != ws["requesterDid"] {
            return Err("requester changed".into());
        }
        Ok(())
    }
    fn trace(&self, request: &str, state: &str) -> Check<(Value, Value)> {
        let ws = &self.scope["workspace"];
        let mut data = self.query(&[
            "utils",
            "debug",
            "trace",
            "project",
            "--projection",
            "atif",
            "--format",
            "native-json",
            "--request-id",
            request,
            "--scope-node-did",
            field(ws, "nodeDid")?,
            "--scope-agent-did",
            field(ws, "agentDid")?,
            "--scope-session-id",
            field(ws, "sessionId")?,
        ])?;
        let extra = &data["final_metrics"]["extra"];
        if data["session_id"] != ws["sessionId"]
            || extra["request_id"] != request
            || extra["tool_call_count"] != 1
            || extra["lifecycle_state"] != state
            || data["steps"][0]["message"] != PROMPT
        {
            return Err("unexpected request projection".into());
        }
        let mut steps = data["steps"]
            .as_array_mut()
            .ok_or("missing steps")?
            .iter_mut()
            .filter(|s| s["tool_calls"].as_array().is_some_and(|a| !a.is_empty()));
        let step = steps.next().ok_or("missing tool step")?;
        if steps.next().is_some()
            || step["tool_calls"].as_array().map(Vec::len) != Some(1)
            || step["observation"]["results"].as_array().map(Vec::len) != Some(1)
        {
            return Err("ambiguous tool trace".into());
        }
        let call = step["tool_calls"][0].take();
        let result = step["observation"]["results"][0].take();
        if result["source_call_id"] != field(&call, "tool_call_id")?
            || (state == "processing" && call["extra"]["status"] != "running")
        {
            return Err("mismatched tool observation".into());
        }
        Ok((call, result))
    }
    pub fn review(&mut self) -> Check<Value> {
        if self.pending.is_some() || queued()?.is_some() {
            return Err("review already pending".into());
        }
        let watch = Watch::open()?;
        self.status()?;
        eligible(&self.scope)?;
        let session = self.session();
        let sent = self.query(&[
            "utils",
            "debug",
            "request",
            "submit",
            "--no-wait",
            "--input",
            r#"{"cwd":"/work"}"#,
            "--session-id",
            &session,
            "--content",
            PROMPT,
        ])?;
        self.identity(&sent)?;
        let request = field(&sent, "request_id")?;
        let until = Instant::now() + Duration::from_secs(35);
        let path = loop {
            if let Some(path) = queued()? {
                break path;
            }
            if Instant::now() >= until {
                return Err("no native question".into());
            }
            thread::sleep(Duration::from_millis(40));
        };
        let (call, _) = self.trace(request, "processing")?;
        self.status()?;
        let question = document(path)?;
        let id = field(&question, "id")?;
        if id.len() != 32
            || !id
                .bytes()
                .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
            || question
                != json!({"id":id,"session_id":session,"created_at_ms":question["created_at_ms"],
                "expires_at_ms":question["expires_at_ms"],"binding":{"scope":self.scope,"action":action(&call)?}})
        {
            return Err("unexpected native binding".into());
        }
        let proposal = json!({"session":session,"request":request,"question":id,"call":call["tool_call_id"],
            "scope":digest(self.scope.to_string()),"word":call["arguments"]["content"],
            "digest":question["binding"]["action"]["inputDigest"]});
        let pending = Arc::new(Pending {
            watch,
            request: request.into(),
            call,
            question,
            until: Instant::now() + Duration::from_secs(90),
        });
        pending.listen()?;
        self.pending = Some(pending);
        Ok(proposal)
    }
    pub fn current(&mut self) -> bool {
        self.pending
            .as_ref()
            .is_some_and(|p| self.status().is_ok() && p.fresh().is_ok())
    }
    pub fn answer(&mut self, choice: &str) -> Check<Value> {
        let expected = match choice {
            "once" => "verified",
            "deny" => "denied",
            _ => return Err("invalid choice".into()),
        };
        let pending = self.pending.take().ok_or("no active review")?;
        self.status()?;
        if self.trace(&pending.request, "processing")?.0 != pending.call {
            return Err("running call changed".into());
        }
        pending.publish(choice == "once")?;
        self.query(&[
            "utils",
            "debug",
            "response",
            "wait",
            &pending.request,
            "--timeout-secs",
            "20",
        ])?;
        let result = self.inspect(&pending.request)?;
        if result["phase"] != expected
            || result["call"] != pending.call["tool_call_id"]
            || result["word"] != pending.call["arguments"]["content"]
            || queued()?.is_some()
        {
            return Err("decision outcome mismatch".into());
        }
        Ok(result)
    }
    pub fn inspect(&mut self, request: &str) -> Check<Value> {
        self.check_identity(true)?;
        let (call, result) = self.trace(request, "completed")?;
        action(&call)?;
        let word = field(&call["arguments"], "content")?;
        let content = field(&result, "content")?;
        let extra = &result["extra"];
        let (phase, sha) = match field(extra, "status")? {
            "failed"
                if extra["tool_failure_class"] == "policyDenied"
                    && content.contains("not approved") =>
            {
                empty_root()?;
                ("denied", String::new())
            }
            "completed" => {
                let line = content
                    .lines()
                    .next()
                    .and_then(|s| s.strip_prefix("gents_fs: "))
                    .ok_or("missing write receipt")?;
                let receipt: Value = serde_json::from_str(line).map_err(reason)?;
                let mut entries = fs::read_dir("work").map_err(reason)?;
                let entry = entries.next().ok_or("missing output")?.map_err(reason)?;
                if entry.file_name() != "leaf.txt" || entries.next().is_some() {
                    return Err("unexpected tool root contents".into());
                }
                let mut bytes = [0; 5];
                let mut file = regular(entry.path())?;
                file.read_exact(&mut bytes).map_err(reason)?;
                let sha = digest(bytes);
                if file.metadata().map_err(reason)?.len() != bytes.len() as u64
                    || bytes != word.as_bytes()
                    || receipt["ok"] != true
                    || receipt["tool"] != "write"
                    || receipt["created"] != true
                    || receipt["resolved_path"] != TARGET
                    || receipt["bytes_written"] != bytes.len()
                    || receipt["content_hash"] != format!("sha256:{sha}")
                {
                    return Err("write receipt disagrees with disk or call".into());
                }
                ("verified", sha)
            }
            _ => return Err("no final tool evidence".into()),
        };
        Ok(json!({"phase":phase,"sha":sha,"word":word,"call":call["tool_call_id"]}))
    }
}
