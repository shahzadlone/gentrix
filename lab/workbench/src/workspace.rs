use crate::{Result, catalog::Catalog, service::Service, terminal::Terminal};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    collections::HashMap,
    path::{Path, PathBuf},
    time::{Duration, Instant},
};

// Only durable intent. No rows, terminal text, process IDs, input grants,
// external read permissions, live sockets or render resources in DefraDB.
#[derive(Clone, Serialize, Deserialize)]
struct Layout {
    schema: u8,
    owner: String,
    ratio: u64,
    parked: bool,
    next: u64,
    panes: Vec<Pane>,
}
#[derive(Clone, Serialize, Deserialize)]
struct Pane {
    id: String,
    tool: String,
    host: String,
    path: String,
    offset: u64,
    selected: i64,
    query: String,
    view: String,
    pin: String,
}
impl Pane {
    fn request(&self, op: &str) -> Value {
        let mut packet = serde_json::to_value(self).unwrap();
        packet["op"] = json!(op);
        packet
    }
    fn render(&mut self, service: &mut Service, source: Option<&Value>) -> Result<Value> {
        let mut request = self.request("render");
        if let Some(source) = source {
            request["source"] = source.clone();
        }
        let mut frame = service.call(request)?;
        self.pin = field(&frame, "pin")?.to_owned();
        self.selected = frame["selected"].as_i64().ok_or("invalid selection")?;
        self.offset = number(&frame, "offset")?;
        decorate(self, &mut frame);
        Ok(frame)
    }
}
fn decorate(p: &Pane, frame: &mut Value) {
    frame["id"] = json!(p.id);
    frame["type"] = json!("table");
    frame["host"] = json!(p.host);
    frame["tool"] = json!(p.tool);
    frame["view"] = json!(p.view);
    frame["query"] = json!(p.query);
}
fn field<'a>(v: &'a Value, k: &str) -> Result<&'a str> {
    v[k].as_str().ok_or_else(|| format!("missing {k}").into())
}
fn number(v: &Value, k: &str) -> Result<u64> {
    v[k].as_u64().ok_or_else(|| format!("missing {k}").into())
}

// A package fingerprint binds a local inspector's choice, not the OS identity
// of the caller. This study still assumes a trusted same-user broker.
struct Share {
    pane: String,
    // Dock requests live only while their dedicated client is connected.
    client: Option<u64>,
    recipient: Option<String>,
    expires: Option<Instant>,
}
impl Share {
    fn permits(&self, pane: &str, target: Option<&str>, now: Instant) -> bool {
        self.pane == pane
            && self.recipient.as_deref() == target
            && self.expires.is_none_or(|limit| now < limit)
    }
}

#[test]
fn named_share_expires_even_without_a_layout_change() {
    let limit = Instant::now();
    let share = Share {
        pane: "p2".into(),
        client: None,
        recipient: Some("trail".into()),
        expires: Some(limit),
    };
    let earlier = limit - Duration::from_secs(1);
    assert!(share.permits("p2", Some("trail"), earlier));
    assert!(!share.permits("p2", Some("trail"), limit));
    assert!(!share.permits("p2", None, earlier));
    assert!(!share.permits("p3", Some("trail"), earlier));
}

pub struct Workspace {
    catalog: Catalog,
    layout: Layout,
    revision: u64,
    version: u64,
    terminal: Terminal,
    program: PathBuf,
    service: Option<Service>,
    frames: HashMap<String, Value>,
    shared: Option<Share>,
}

impl Workspace {
    pub fn start(mut catalog: Catalog, mut terminal: Terminal, program: PathBuf) -> Result<Self> {
        let (revision, layout) = match catalog.load()? {
            Some((rev, data)) => {
                let layout: Layout = serde_json::from_str(&data)?;
                if layout.schema != 1 || layout.owner != terminal.epoch {
                    return Err("catalog belongs to a different keeper or version; inspect before starting anew".into());
                }
                (rev, layout)
            }
            None => {
                let layout = Layout {
                    schema: 1,
                    owner: terminal.epoch.clone(),
                    parked: terminal.parked,
                    ratio: 40,
                    next: 2,
                    panes: vec![],
                };
                (catalog.save(0, &serde_json::to_string(&layout)?)?, layout)
            }
        };
        // A crash between keeper and catalog operations is resolved towards
        // less authority, in either direction. Recovery never grants input.
        if layout.parked && !terminal.parked {
            terminal.park(true)?;
        }
        let mut app = Self {
            catalog,
            layout,
            revision,
            version: 1,
            terminal,
            program,
            service: None,
            frames: HashMap::new(),
            shared: None,
        };
        if app.terminal.parked && !app.layout.parked {
            let mut next = app.layout.clone();
            next.parked = true;
            app.commit(next)?;
        }
        Ok(app)
    }
    fn commit(&mut self, next: Layout) -> Result<()> {
        let data = serde_json::to_string(&next)?;
        if data.len() > 128 * 1024 {
            return Err("layout limit".into());
        }
        self.revision = self.catalog.save(self.revision, &data)?;
        self.layout = next;
        self.shared = None;
        self.version += 1;
        Ok(())
    }
    fn offline(&mut self) {
        self.service = None;
        self.shared = None;
        self.frames.clear();
        self.version += 1;
    }
    pub fn register(&mut self) -> Result<()> {
        self.offline();
        let mut provider = Service::start(&self.program, Path::new("."))?;
        if !self.layout.parked {
            for pane in &self.layout.panes {
                // A re-ordered directory must not silently grant a different
                // selection to an agent, even after the original process died.
                let method = if pane.pin.is_empty() {
                    "render"
                } else {
                    "check"
                };
                let Ok(mut frame) = provider.call(pane.request(method)) else {
                    continue;
                };
                if frame["pin"] != pane.pin || frame["selected"] != pane.selected {
                    continue;
                }
                decorate(pane, &mut frame);
                self.frames.insert(pane.id.clone(), frame);
            }
        }
        self.service = Some(provider);
        Ok(())
    }
    pub fn release(&mut self, client: u64) {
        if self
            .shared
            .as_ref()
            .is_some_and(|s| s.client == Some(client))
        {
            self.shared = None;
        }
        if self.terminal.release(client) {
            self.version += 1;
        }
    }
    fn state(&self, client: u64) -> Value {
        let grant = self.terminal.grant(client);
        let mut panes = Vec::new();
        if !self.layout.parked {
            panes.push(
                json!({"id":"p1","type":"terminal","title":"Shell","host":"home",
                "text":self.terminal.text,"grid":self.terminal.grid}),
            );
            for pane in &self.layout.panes {
                panes.push(self.frames.get(&pane.id).cloned().unwrap_or_else(||{
                    let mut frame=json!({"title":pane.tool,"detail":"Source changed or unavailable · Refresh to inspect again", "columns":["Unavailable"],"rows":[],"selected":-1,"offset":0,"more":false,"actions":[],"pin":""});
                    decorate(pane,&mut frame);frame
                }));
            }
        }
        let tools: Vec<_> = self
            .service
            .iter()
            .flat_map(|s| &s.tools)
            .filter(|t| t.launch)
            .map(|t| json!({"id":t.id,"label":t.label}))
            .collect();
        json!({"version":self.version,"revision":self.revision,"owner":self.layout.owner,"parked":self.layout.parked,"ratio":self.layout.ratio,"tools":tools,"panes":panes,"writer":grant.is_some(),"grant":grant.unwrap_or(0),"provider":self.service.as_ref().map(Service::pid)})
    }
    fn check_base(&self, q: &Value) -> Result<()> {
        if number(q, "revision")? != self.revision {
            return Err("stale workspace revision; refresh first".into());
        }
        Ok(())
    }
    fn checked(&mut self, pane: &Pane, q: &Value, op: &str) -> Result<Value> {
        if pane.selected < 0
            || pane.pin.is_empty()
            || field(q, "pin")? != pane.pin
            || !self.frames.contains_key(&pane.id)
        {
            return Err("selection changed; refresh and select again".into());
        }
        self.service
            .as_mut()
            .ok_or("provider offline")?
            .call(pane.request(op))
    }
    fn index(&self, q: &Value) -> Result<usize> {
        let id = field(q, "pane")?;
        self.layout
            .panes
            .iter()
            .position(|p| p.id == id)
            .ok_or_else(|| "unknown data pane".into())
    }
    // The agent socket cannot issue commands, acquire a writer or fetch
    // arbitrary paths. Even read access to the selected row is opt-in.
    fn inspect(&mut self, op: &str, q: &Value) -> Result<Value> {
        if self.layout.parked {
            return Err("parked".into());
        }
        if op == "list" {
            let panes: Vec<_> = self
                .layout
                .panes
                .iter()
                .map(|p| json!({"id":p.id,"tool":p.tool,"host":p.host}))
                .collect();
            return Ok(json!({"panes":panes,"revision":self.revision}));
        }
        if !matches!(op, "selected" | "read") {
            return Err("inspection only".into());
        }
        self.check_base(q)?;
        let p = self.layout.panes[self.index(q)?].clone();
        let recipient = q
            .get("recipient")
            .map(|_| field(q, "recipient"))
            .transpose()?;
        let permitted = self
            .shared
            .as_ref()
            .is_some_and(|s| s.permits(&p.id, recipient, Instant::now()));
        if op == "selected" {
            let frame = self.checked(&p, &json!({"pin":p.pin}), "check")?;
            return Ok(
                json!({"pane":p.id,"revision":self.revision,"pin":p.pin,"row":p.offset+p.selected as u64,"mime":frame["mime"],"bytes":frame["bytes"],"shared":permitted}),
            );
        }
        if !permitted {
            return Err("ask the user to share this selection once".into());
        }
        self.shared = None;
        let frame = self.checked(&p, q, "check")?;
        Ok(
            json!({"pane":p.id,"revision":self.revision,"columns":frame["columns"],"row":frame["rows"][p.selected as usize]}),
        )
    }
    fn launch(
        &mut self,
        tool: String,
        host: String,
        path: String,
        source: Option<&Value>,
    ) -> Result<()> {
        if self.layout.panes.len() >= 8 {
            return Err("close a view first (eight data panes per study)".into());
        }
        let mut next = self.layout.clone();
        let id = format!("p{}", next.next);
        next.next += 1;
        let mut pane = Pane {
            id: id.clone(),
            tool,
            host,
            path,
            offset: 0,
            selected: 0,
            query: String::new(),
            view: "table".into(),
            pin: String::new(),
        };
        let frame = pane.render(self.service.as_mut().ok_or("provider offline")?, source)?;
        next.panes.push(pane);
        self.commit(next)?;
        self.frames.insert(id, frame);
        Ok(())
    }
    fn share(&mut self, q: &Value, client: Option<u64>) -> Result<String> {
        let recipient = q
            .get("recipient")
            .map(|_| field(q, "recipient"))
            .transpose()?;
        if (client.is_some() && recipient.is_none())
            || recipient.is_some_and(|r| r.is_empty() || r.len() > 129)
        {
            return Err("invalid recipient".into());
        }
        let pane = self.layout.panes[self.index(q)?].clone();
        self.checked(&pane, q, "check")?;
        self.shared = Some(Share {
            pane: pane.id,
            client,
            expires: recipient.map(|_| Instant::now() + Duration::from_secs(30)),
            recipient: recipient.map(str::to_owned),
        });
        Ok(if recipient.is_some() {
            "One read by the chosen tool · 30 seconds"
        } else {
            "One read of this row · expires on change"
        }
        .into())
    }
    fn change(&mut self, op: &str, q: &Value) -> Result<String> {
        let i = self.index(q)?;
        let mut next = self.layout.clone();
        let pane = &mut next.panes[i];
        let id = pane.id.clone();
        if op == "close" {
            next.panes.remove(i);
            self.commit(next)?;
            self.frames.remove(&id);
            return Ok("View closed · files untouched".into());
        }
        let current = self.frames.get(&id);
        if op != "refresh" && current.is_none() {
            return Err("refresh this view first".into());
        }
        if matches!(op, "open" | "copy" | "up" | "filter")
            && !current.unwrap()["actions"]
                .as_array()
                .is_some_and(|list| list.iter().any(|action| action == op))
        {
            return Err("method not advertised for this view".into());
        }
        let mut source = None;
        match op {
            "open" | "copy" => {
                if op == "copy" && q["confirmed"] != true {
                    return Err("confirm destination first".into());
                }
                let frame = self.checked(pane, q, if op == "open" { "check" } else { "copy" })?;
                if op == "copy" {
                    return Ok(format!(
                        "Copied {} bytes · refresh the destination",
                        number(&frame, "bytes")?
                    ));
                }
                let path = field(&frame, "target")?.to_owned();
                if frame["directory"] != true {
                    let tool = self
                        .service
                        .as_ref()
                        .unwrap()
                        .handler(field(&frame, "mime")?)?;
                    self.launch(tool, pane.host.clone(), path, frame.get("source"))?;
                    return Ok("Opened beside the source".into());
                }
                source = self.frames[&id].get("source");
                pane.path = path;
                pane.query.clear();
                pane.offset = 0;
                pane.selected = 0;
            }
            "refresh" => {}
            "up" => {
                pane.path = Path::new(&pane.path)
                    .parent()
                    .ok_or("already at root")?
                    .to_string_lossy()
                    .into_owned();
                pane.offset = 0;
                pane.query.clear();
                pane.selected = 0;
            }
            "select" => {
                let row = number(q, "row")?;
                let current = current.unwrap();
                if row >= current["rows"].as_array().ok_or("no rows")?.len() as u64 {
                    return Err("row not visible".into());
                }
                source = current.get("source");
                pane.selected = row as i64;
            }
            "filter" => {
                let value = field(q, "query")?;
                if value.len() > 256 {
                    return Err("filter too long".into());
                }
                pane.query = value.into();
                pane.offset = 0;
                pane.selected = 0;
            }
            "next" | "prev" => {
                let frame = current.unwrap();
                let size = number(frame, "pageSize")?;
                if op == "next" && frame["more"] != true {
                    return Err("last page".into());
                }
                pane.offset = if op == "next" {
                    pane.offset + size
                } else {
                    pane.offset.saturating_sub(size)
                };
                pane.selected = 0;
            }
            "view" => {
                let view = field(q, "view")?;
                if !matches!(view, "grid" | "table") {
                    return Err("unknown representation".into());
                }
                pane.view = view.into();
                let mut frame = current.unwrap().clone();
                frame["view"] = json!(view);
                self.commit(next)?;
                self.frames.insert(id, frame);
                return Ok(String::new());
            }
            _ => return Err("unknown pane method".into()),
        }
        let frame = pane.render(self.service.as_mut().ok_or("provider offline")?, source)?;
        self.commit(next)?;
        self.frames.insert(id, frame);
        Ok(String::new())
    }
    pub fn handle(&mut self, id: u64, inspect: bool, q: Value) -> Result<Value> {
        let op = field(&q, "op")?;
        if self.service.as_mut().is_some_and(|s| !s.alive()) {
            self.offline();
        }
        if inspect {
            return self.inspect(op, &q);
        }
        if op == "release" {
            self.release(id);
        }
        if self.terminal.refresh()? {
            self.version += 1;
        }
        let mut notice = String::new();
        if op == "state" {
            if q["since"] == self.version {
                return Ok(json!({"unchanged":true}));
            }
        } else if op != "release" {
            self.check_base(&q)?;
            if self.layout.parked && !matches!(op, "recover" | "register" | "unregister") {
                return Err("parked; recover before acting".into());
            }
            match op {
                "share" => notice = self.share(&q, None)?,
                "borrow" => {
                    self.share(&q, Some(id))?;
                    return Ok(json!({"approved":true}));
                }
                "register" => self.register()?,
                "unregister" => self.offline(),
                "take" => {
                    self.terminal.take(id)?;
                    self.shared = None;
                    self.version += 1;
                }
                "send" => self
                    .terminal
                    .submit(id, number(&q, "grant")?, field(&q, "text")?)?,
                "park" => {
                    self.terminal.park(true)?;
                    self.shared = None;
                    self.frames.clear();
                    self.version += 1;
                    let mut next = self.layout.clone();
                    next.parked = true;
                    if let Err(e) = self.commit(next) {
                        self.layout.parked = true;
                        return Err(e);
                    }
                }
                "recover" => {
                    if !self.layout.parked {
                        return Err("tab is already active".into());
                    }
                    let mut next = self.layout.clone();
                    next.parked = false;
                    self.terminal.park(false)?;
                    if let Err(e) = self.commit(next) {
                        self.terminal.park(true)?;
                        return Err(e);
                    }
                    if self.service.is_some() && self.register().is_err() {
                        notice = "Shell recovered · provider offline".into();
                    }
                }
                "ratio" => {
                    let mut next = self.layout.clone();
                    next.ratio = number(&q, "ratio")?;
                    if !(25..=75).contains(&next.ratio) {
                        return Err("split out of range".into());
                    }
                    self.commit(next)?;
                }
                "launch" => {
                    let tool = field(&q, "tool")?;
                    let host = field(&q, "host")?;
                    if !matches!(host, "home" | "peer")
                        || !self
                            .service
                            .as_ref()
                            .is_some_and(|s| s.tools.iter().any(|t| t.id == tool && t.launch))
                    {
                        return Err("unknown launcher or root".into());
                    }
                    self.launch(tool.into(), host.into(), String::new(), None)?;
                }
                _ => notice = self.change(op, &q)?,
            }
        }
        Ok(json!({"state":self.state(id),"notice":notice}))
    }
}
