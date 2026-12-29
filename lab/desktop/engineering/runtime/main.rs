//! Private Linux research host. Each space owns its own queue, catalog, and
//! keeper connection. Never wait on another space to service a terminal.
#[path = "../../../workbench/src/catalog.rs"]
mod catalog;
mod decisions;
mod gents;
mod store;
mod terminal;
use decisions::{Commit, Decisions};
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
use store::{Allocation, Head, Store, Tab};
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
    agent: Option<SyncSender<Request>>,
    operation: String,
    snapshot: Option<Value>,
}
impl Space {
    fn open(
        key: &'static str,
        name: &'static str,
        init: bool,
        queue: SyncSender<Event>,
    ) -> Result<Self> {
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
            let count = head.pane_count();
            let t = if head.allocating {
                Terminal::attach(&root, &head.epoch, count + 1)
                    .or_else(|_| Terminal::attach(&root, &head.epoch, count))
            } else {
                Terminal::attach(&root, &head.epoch, count)
            }
            .ok();
            (head, t)
        } else {
            let t = Terminal::create(&root, &stage, 1)?;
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
            snapshot: agent.as_ref().map(|a| a.state.clone()),
            agent: agent.map(|a| a.serve(queue)),
            operation: String::new(),
        };
        if space.term.is_some() && space.head.allocating {
            if let Err(e) = space.allocate() {
                eprintln!("{key}: allocation left offline: {e}");
                space.term = None;
            } else {
                space.commit_layout()?;
            }
        }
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
        let mut state = match &self.snapshot {
            Some(snapshot) => snapshot.clone(),
            None => {
                json!({"word":"","question":"","fingerprint":"","sha":"","choice":"","session":self.head.session,
                "records":self.head.events.len(),"phase":if self.head.session.is_empty(){"ready"}else{"uncertain"}})
            }
        };
        state["parked"] = json!(self.head.tabs[0].parked);
        if !phone {
            state["operation"] = json!(self.operation);
            state["historical"] =
                json!(self.head.epoch != self.head.decision_epoch && !self.head.session.is_empty());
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
    fn allocate(&mut self) -> Result<()> {
        let h = &self.head;
        let request = h.allocations.last().ok_or("missing allocation")?;
        self.term
            .as_mut()
            .ok_or("offline")?
            .grow(h.pane_count(), &request.ticket)?;
        Ok(())
    }
    fn commit_layout(&mut self) -> Result<()> {
        let h = &mut self.head;
        let target = h.allocations.last().unwrap().target;
        let slot = h.pane_count();
        if target == 0 {
            h.active = h.tabs.len() + 1;
            h.tabs.push(Tab {
                id: h.active,
                title: format!("Terminal {}", h.active),
                panes: vec![slot],
                parked: false,
            });
        } else {
            h.tabs
                .iter_mut()
                .find(|t| t.id == target)
                .ok_or("split target lost")?
                .panes
                .push(slot);
        }
        h.allocating = false;
        self.db.save(h)?;
        decisions::cut("committed");
        Ok(())
    }
    fn add(&mut self, target: usize, ticket: &str) -> Result<&'static str> {
        if ticket.len() != 32
            || !ticket
                .bytes()
                .all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
        {
            return Ok("blocked");
        }
        let h = &mut self.head;
        if let Some(prior) = h.allocations.iter().find(|a| a.ticket == ticket) {
            return Ok(if prior.target == target {
                "ok"
            } else {
                "conflict"
            });
        }
        let count = h.pane_count();
        if count >= 16
            || (target != 0
                && !h
                    .active()
                    .is_some_and(|t| t.id == target && t.panes.len() < 4))
        {
            return Ok("blocked");
        }
        if self.term.as_ref().ok_or("offline")?.count() != count {
            return Err("keeper inventory mismatch".into());
        }
        h.allocations.push(Allocation {
            ticket: ticket.into(),
            target,
        });
        h.allocating = true;
        self.db.save(h)?;
        decisions::cut("intent");
        self.allocate()?;
        self.commit_layout()?;
        Ok("ok")
    }
    fn layout(&mut self, op: &str, id: usize) -> Result<&'static str> {
        let h = &mut self.head;
        let index = h.tabs.iter().position(|tab| tab.id == id);
        match op {
            "park" | "recover" | "select" => {
                let Some(index) = index else {
                    return Ok("blocked");
                };
                if (op == "recover") != h.tabs[index].parked {
                    return Ok("blocked");
                }
                if op == "park"
                    && id == 1
                    && (!self.operation.is_empty() || h.reviewing || h.events.len() % 2 != 0)
                {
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
    fn commit(&mut self, op: Commit) -> Result<Value> {
        match op {
            Commit::Begin => {
                self.head.reviewing = true;
                self.db.save(&self.head)?;
                Ok(Value::Null)
            }
            Commit::Live => Ok(json!(
                !self.head.tabs[0].parked
                    && self.head.decision_epoch == self.head.epoch
                    && self.term.as_mut().is_some_and(|t| t.read(0).is_ok())
            )),
            Commit::Latest => Ok(self
                .head
                .events
                .last_chunk::<2>()
                .map(|pair| pair[0].clone())
                .unwrap_or(Value::Null)),
            Commit::Append(a) => {
                let h = &mut self.head;
                let n = h.events.len();
                if a["base"] != n
                    || n >= 64
                    || h.events.iter().any(|r| r["reference"] == a["reference"])
                {
                    return Err("invalid append".into());
                }
                let target = &self.snapshot.as_ref().ok_or("no agent")?["target"];
                h.events.push(json!({"target":target,"revision":n+1,"base":n,"reference":a["reference"],"body":a["body"]}));
                h.reviewing = false;
                self.db.save(h)?;
                Ok(json!({"result":"inserted","revision":n+1}))
            }
        }
    }
    fn handle(&mut self, event: Event) -> Result<()> {
        match event {
            Event::Commit(op, reply) => {
                let _ = reply.send(self.commit(op)?);
            }
            Event::Done(mut req, state, result, extra) => {
                self.operation.clear();
                if result == "error" {
                    self.agent = None;
                    self.snapshot = None;
                } else {
                    self.snapshot = Some(state);
                }
                req.send(self.frame(req.phone, &result, extra));
            }
            Event::Client(mut request) => {
                let phone = request.phone;
                let op = request.packet["op"].as_str().unwrap_or_default().to_owned();
                if phone
                    && (self.agent.is_none()
                        || !matches!(op.as_str(), "state" | "lookup" | "decide"))
                {
                    request.send(json!({"result":"blocked"}));
                    return Ok(());
                }
                if !phone && op != "state" && request.packet["epoch"] != self.head.epoch {
                    request.send(self.frame(false, "stale", Value::Null));
                    return Ok(());
                }
                if let Some(agent) = &self.agent
                    && matches!(
                        op.as_str(),
                        "audit" | "review" | "decide" | "lookup" | "reconcile"
                    )
                {
                    let old = self.head.epoch != self.head.decision_epoch;
                    let refused = if self.term.is_none() {
                        Some("offline")
                    } else if !self.operation.is_empty() {
                        Some("busy")
                    } else if old && op == "review" {
                        Some("stale")
                    } else if op == "review"
                        && (self.head.active != 1 || self.head.events.len() >= 64)
                    {
                        Some("blocked")
                    } else {
                        None
                    };
                    if let Some(reason) = refused {
                        request.send(self.frame(phone, reason, Value::Null));
                        return Ok(());
                    }
                    request.packet["client"] = json!(if phone {
                        "phone"
                    } else if op == "reconcile" {
                        "host"
                    } else {
                        "desktop"
                    });
                    request.packet["parked"] = json!(self.head.tabs[0].parked);
                    request.packet["narrow"] = json!(false);
                    self.operation = op;
                    agent.send(request).map_err(|_| "agent unavailable")?;
                } else {
                    let state = self.dispatch(phone, request.packet.take(), &op)?;
                    request.send(state);
                }
            }
        }
        Ok(())
    }
    fn dispatch(&mut self, phone: bool, req: Value, op: &str) -> Result<Value> {
        let id = req["tab"].as_u64().unwrap_or(0) as usize;
        let mut extra = Value::Null;
        let result: &str = match op {
            "state" => "ok",
            "restart" if self.term.is_none() && self.operation.is_empty() => {
                let t = Terminal::create(&self.root, &self.stage, self.head.pane_count())?;
                self.head.epoch = t.epoch().into();
                if self.head.allocating {
                    self.head.allocations.pop();
                    self.head.allocating = false;
                }
                self.db.save(&self.head)?;
                self.term = Some(t);
                self.apply_layout()?;
                "ok"
            }
            _ if self.term.is_none() => "offline",
            // Lookup must never allocate, select, or re-open a parked tab.
            "inspect" if req["allocation"].is_string() => {
                match self
                    .head
                    .allocations
                    .iter()
                    .position(|a| req["allocation"] == a.ticket)
                {
                    None => "absent",
                    Some(i) if self.head.allocations[i].target != id => "conflict",
                    Some(i) => {
                        extra = json!({"slot": i + 1});
                        "present"
                    }
                }
            }
            "new" | "split" if op == "new" || id != 0 => self.add(
                if op == "new" { 0 } else { id },
                req["allocation"].as_str().unwrap_or_default(),
            )?,
            "park" | "select" | "recover" => self.layout(op, id)?,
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
                match op {
                    "run" => t.line(pane, req["text"].as_str().ok_or("missing line")?)?,
                    "resize" => t.resize(
                        pane,
                        u16::try_from(req["cols"].as_u64().unwrap_or(0))?,
                        u16::try_from(req["rows"].as_u64().unwrap_or(0))?,
                    )?,
                    _ => extra = t.freeze(pane)?,
                }
                "ok"
            }
            _ => "blocked",
        };
        Ok(self.frame(phone, result, extra))
    }
}

struct Request {
    phone: bool,
    packet: Value,
    answer: UnixStream,
}
impl Request {
    fn send(&mut self, state: Value) {
        let _ = writeln!(self.answer, "{state}");
    }
}
enum Event {
    Client(Request),
    Commit(Commit, SyncSender<Value>),
    Done(Request, Value, String, Value),
}
fn worker((key, name): (&'static str, &'static str), init: bool) -> Result<SyncSender<Event>> {
    let (tx, rx) = sync_channel::<Event>(32);
    let queue = tx.clone();
    let (started, check) = sync_channel(1);
    thread::Builder::new().name(key.into()).spawn(move || {
        let mut space = match Space::open(key, name, init, queue) {
            Ok(s) => s,
            Err(e) => {
                let _ = started.send(Err(e.to_string()));
                return;
            }
        };
        started.send(Ok(())).unwrap();
        for event in rx {
            if let Err(e) = space.handle(event) {
                eprintln!("{key} fenced: {e}");
                break;
            }
        }
    })?;
    check.recv()??;
    Ok(tx)
}
type Routes = Vec<SyncSender<Event>>;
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
    if let Err(e) = routes[index].try_send(Event::Client(Request {
        phone,
        packet,
        answer: link,
    })) {
        let event = match e {
            std::sync::mpsc::TrySendError::Full(r)
            | std::sync::mpsc::TrySendError::Disconnected(r) => r,
        };
        if let Event::Client(mut req) = event {
            req.send(json!({"result":"busy"}));
        }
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
