//! Private Linux research host. Each space owns its own queue, catalog, and
//! keeper connection. Never wait on another space to service a terminal.
#[path = "../../../workbench/src/catalog.rs"]
mod catalog;
mod decisions;
mod gents;
mod store;
mod terminal;
use decisions::Decisions;
use serde_json::{Value, json};
use std::{
    fs::{self, File},
    io::{self, BufRead, BufReader, Read, Write},
    os::unix::{
        fs::{FileTypeExt, MetadataExt},
        net::{UnixListener, UnixStream},
    },
    path::{Path, PathBuf},
    sync::{
        Arc,
        mpsc::{SyncSender, sync_channel},
    },
    thread,
    time::Duration,
};
use store::{Head, Store, Tab};
use terminal::Terminal;
type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;
const SPACES: [(&str, &str); 3] = [
    ("alpha", "Ridgeline"),
    ("beta", "Notes"),
    ("gamma", "Build"),
];
struct Space {
    key: &'static str,
    name: &'static str,
    root: PathBuf,
    stage: PathBuf,
    db: Store,
    head: Head,
    term: Option<Terminal>,
    agent: Option<Decisions>,
}
impl Space {
    fn open(key: &'static str, name: &'static str, init: bool) -> Result<Self> {
        let root = std::env::current_dir()?.join(key);
        let stage = std::env::current_exe()?.parent().unwrap().to_path_buf();
        if init {
            fs::create_dir(&root)?;
        }
        let (mut db, prior) = Store::open(&root, init)?;
        let gents = if key == "alpha" && Path::new("scope.json").is_file() {
            Some(gents::Gents::open()?)
        } else {
            None
        };
        let (head, term) = if let Some(head) = prior {
            let t = Terminal::attach(&root, &head.epoch).ok();
            (head, t)
        } else {
            let t = Terminal::create(&root, &stage)?;
            let head = Head::new(
                t.epoch().to_owned(),
                gents.as_ref().map(|g| g.session()).unwrap_or_default(),
            );
            db.save(&head)?;
            (head, Some(t))
        };
        let agent = if !head.reviewing {
            gents
                .map(|a| Decisions::open(&stage, a, &head))
                .transpose()?
        } else {
            None
        };
        let mut space = Self {
            key,
            name,
            root,
            stage,
            db,
            head,
            term,
            agent,
        };
        if space.term.is_some() {
            space.apply_layout()?;
        }
        Ok(space)
    }
    fn apply_layout(&mut self) -> Result<()> {
        let t = self.term.as_mut().ok_or("offline")?;
        for tab in &self.head.tabs {
            for &id in &tab.panes {
                if t.read(id)?["parked"] != tab.parked {
                    t.park(id, tab.parked)?;
                }
            }
        }
        Ok(())
    }
    fn frame(&mut self, phone: bool, mut result: &str, extra: Value) -> Value {
        let mut state = match &self.agent {
            Some(a) => a.state.clone(),
            None => {
                json!({"word":"","question":"","fingerprint":"","sha":"","choice":"","session":self.head.session,
                "records":self.head.events.len(),"phase":if self.head.session.is_empty(){"ready"}else{"uncertain"}})
            }
        };
        state["parked"] = json!(self.head.tabs[0].parked);
        if !phone {
            let mut tabs = vec![];
            for tab in &self.head.tabs {
                let mut panes = vec![];
                for &id in &tab.panes {
                    let mut view = match self.term.as_mut().map(|t| t.read(id)) {
                        Some(Ok(v)) => v,
                        _ => {
                            self.term = None;
                            json!({"id":id,"text":"","shell":0})
                        }
                    };
                    if tab.parked {
                        view["text"] = json!("");
                    }
                    panes.push(view);
                }
                tabs.push(json!({"id":tab.id,"title":tab.title,"parked":tab.parked,"panes":panes}));
            }
            state["tabs"] = json!(tabs);
            state["active"] = json!(self.head.active);
            state["epoch"] = json!(self.head.epoch);
            state["machine"] = json!("Home");
            state["name"] = json!(self.name);
            state["space"] = json!(self.key);
            if !extra.is_null() {
                state["detail"] = extra;
            }
        } else {
            state.as_object_mut().unwrap().remove("epoch");
        }
        if self.term.is_none() {
            state["phase"] = json!("offline");
            if result != "stale" {
                result = "offline";
            }
        }
        state["result"] = json!(result);
        state
    }
    fn layout(&mut self, op: &str, id: usize) -> Result<&'static str> {
        let h = &mut self.head;
        let index = h.tabs.iter().position(|tab| tab.id == id);
        let count = h.tabs.iter().map(|tab| tab.panes.len()).sum::<usize>();
        match op {
            "new" if count < 4 => {
                h.active = h.tabs.len() + 1;
                h.tabs.push(Tab {
                    id: h.active,
                    title: format!("Terminal {}", h.active),
                    panes: vec![count],
                    parked: false,
                });
            }
            "split" if count < 4 && id == h.active && id != 0 => {
                h.tabs[index.unwrap()].panes.push(count)
            }
            "park" | "recover" | "select" => {
                let Some(index) = index else {
                    return Ok("blocked");
                };
                if (op == "recover") != h.tabs[index].parked {
                    return Ok("blocked");
                }
                if op == "park" && id == 1 && (h.reviewing || h.events.len() % 2 != 0) {
                    return Ok("blocked");
                }
                h.tabs[index].parked = op == "park";
                if op != "park" {
                    h.active = id;
                } else if h.active == id {
                    h.active = h.tabs.iter().find(|t| !t.parked).map_or(0, |t| t.id);
                }
            }
            _ => return Ok("blocked"),
        }
        // Commit intent first; boot realigns the keeper, never replays input.
        self.db.save(h)?;
        if matches!(op, "park" | "recover") {
            self.apply_layout()?;
        }
        Ok("ok")
    }
    fn dispatch(&mut self, phone: bool, mut req: Value) -> Result<Value> {
        let op = req["op"].as_str().unwrap_or_default().to_owned();
        if phone && (self.agent.is_none() || !matches!(op.as_str(), "state" | "lookup" | "decide"))
        {
            return Ok(json!({"result":"blocked"}));
        }
        if !phone && op != "state" && req["epoch"] != self.head.epoch {
            return Ok(self.frame(phone, "stale", Value::Null));
        }
        let id = req["tab"].as_u64().unwrap_or(0) as usize;
        let mut extra = Value::Null;
        let result = match op.as_str() {
            "state" => "ok".into(),
            "restart" if self.term.is_none() && self.head.session.is_empty() => {
                let t = Terminal::create(&self.root, &self.stage)?;
                self.head.epoch = t.epoch().into();
                self.db.save(&self.head)?;
                self.term = Some(t);
                self.apply_layout()?;
                "ok".into()
            }
            _ if self.term.is_none() => "offline".into(),
            "new" | "split" | "park" | "select" | "recover" => self.layout(&op, id)?.into(),
            "run" | "resize" | "freeze" => {
                let Some(pane) = req["pane"].as_u64().map(|n| n as usize) else {
                    return Ok(self.frame(phone, "blocked", extra));
                };
                if !self
                    .head
                    .active()
                    .is_some_and(|t| t.id == id && t.panes.contains(&pane))
                {
                    return Ok(self.frame(phone, "blocked", extra));
                }
                let t = self.term.as_mut().unwrap();
                match op.as_str() {
                    "run" => t.line(pane, req["text"].as_str().ok_or("missing line")?)?,
                    "resize" => t.resize(
                        pane,
                        u16::try_from(req["cols"].as_u64().unwrap_or(0))?,
                        u16::try_from(req["rows"].as_u64().unwrap_or(0))?,
                    )?,
                    _ => extra = t.freeze(pane)?,
                }
                "ok".into()
            }
            "audit" => {
                let outcome = self
                    .agent
                    .as_mut()
                    .map_or("no session", |a| a.audit(&self.head));
                extra = json!(outcome);
                if outcome == "confirmed" {
                    "ok"
                } else {
                    "unknown"
                }
                .into()
            }
            "review" | "decide" | "lookup" | "reconcile" if self.agent.is_some() => {
                if op == "review" && (self.head.active != 1 || self.head.events.len() >= 64) {
                    return Ok(self.frame(phone, "blocked", extra));
                }
                let a = self.agent.as_mut().unwrap();
                req["client"] = json!(if phone {
                    "phone"
                } else if op == "reconcile" {
                    "host"
                } else {
                    "desktop"
                });
                req["parked"] = json!(self.head.tabs[0].parked);
                req["narrow"] = json!(false);
                match a.command(&mut self.head, &mut self.db, req) {
                    Ok(r) => r,
                    Err(e) => {
                        self.agent = None;
                        return Err(e);
                    }
                }
            }
            _ => "blocked".into(),
        };
        Ok(self.frame(phone, &result, extra))
    }
}

struct Request {
    phone: bool,
    packet: Value,
    answer: UnixStream,
}
fn worker((key, name): (&'static str, &'static str), init: bool) -> Result<SyncSender<Request>> {
    let (tx, rx) = sync_channel::<Request>(32);
    let (started, check) = sync_channel(1);
    thread::Builder::new().name(key.into()).spawn(move || {
        let mut space = match Space::open(key, name, init) {
            Ok(s) => s,
            Err(e) => {
                let _ = started.send(Err(e.to_string()));
                return;
            }
        };
        started.send(Ok(())).unwrap();
        for mut request in rx {
            let state = match space.dispatch(request.phone, request.packet) {
                Ok(state) => state,
                Err(e) => {
                    // Unknown storage or side-effect status must never leave a
                    // partially applied in-memory layout open to more writes.
                    eprintln!("{key} fenced: {e}");
                    let _ = writeln!(request.answer, "{{\"result\":\"error\"}}");
                    break;
                }
            };
            let _ = writeln!(request.answer, "{state}");
        }
    })?;
    check.recv()??;
    Ok(tx)
}
type Routes = Vec<SyncSender<Request>>;
fn route(link: UnixStream, phone: bool, routes: &Routes) -> Result<()> {
    link.set_read_timeout(Some(Duration::from_secs(3)))?;
    link.set_write_timeout(Some(Duration::from_secs(3)))?;
    let mut line = String::new();
    BufReader::new(&link).take(16384).read_line(&mut line)?;
    if !line.ends_with('\n') {
        return Err("incomplete request".into());
    }
    let packet: Value = serde_json::from_str(&line)?;
    let index = if phone {
        0
    } else {
        SPACES
            .iter()
            .position(|(key, _)| packet["space"] == *key)
            .ok_or("unknown space")?
    };
    // Never pin an ingress thread to a slow model. Even a full alpha lane
    // must leave clients for the other two spaces able to submit work.
    if let Err(e) = routes[index].try_send(Request {
        phone,
        packet,
        answer: link,
    }) {
        let mut req = match e {
            std::sync::mpsc::TrySendError::Full(r)
            | std::sync::mpsc::TrySendError::Disconnected(r) => r,
        };
        writeln!(req.answer, "{{\"result\":\"busy\"}}")?;
    }
    Ok(())
}
fn listen(path: &str) -> io::Result<UnixListener> {
    if fs::symlink_metadata(path).is_ok_and(|m| m.file_type().is_socket()) {
        fs::remove_file(path)?;
    }
    UnixListener::bind(path)
}
fn serve(listener: UnixListener, phone: bool, routes: Arc<Routes>) -> io::Result<()> {
    let (tx, rx) = sync_channel(32);
    let rx = Arc::new(std::sync::Mutex::new(rx));
    for _ in 0..12 {
        let (rx, routes) = (rx.clone(), routes.clone());
        thread::spawn(move || {
            loop {
                let connection = rx.lock().unwrap().recv();
                let Ok(link) = connection else { break };
                if let Err(e) = route(link, phone, &routes) {
                    eprintln!("connection: {e}");
                }
            }
        });
    }
    for stream in listener.incoming() {
        let _ = tx.try_send(stream?);
    }
    Ok(())
}
fn main() -> Result<()> {
    unsafe {
        libc::umask(0o077);
    }
    let init = match std::env::args().nth(1).as_deref() {
        Some("init") => true,
        Some("serve") => false,
        _ => return Err("use init or serve in an isolated lab directory".into()),
    };
    let dir = fs::metadata(".")?;
    if dir.mode() & 0o077 != 0 || dir.uid() != unsafe { libc::geteuid() } {
        return Err("private scratch required".into());
    }
    let lock = File::create("runtime.lock")?;
    lock.try_lock()?;
    let routes = Arc::new(
        SPACES
            .into_iter()
            .map(|spec| worker(spec, init))
            .collect::<Result<Routes>>()?,
    );
    let desktop = listen("desktop.sock")?;
    let phone = listen("phone.sock")?;
    let shared = routes.clone();
    thread::spawn(move || serve(phone, true, shared));
    println!("ready");
    serve(desktop, false, routes)?;
    Ok(())
}
