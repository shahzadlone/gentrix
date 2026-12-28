//! A persistent observer and a separate, disposable input connection. Neither
//! the GUI nor the catalog can manufacture or restore a keeper grant.
use crate::Result;
use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::UnixStream;
use std::time::Duration;

struct Link(BufReader<UnixStream>);
impl Link {
    fn open(port: &str) -> Result<Self> {
        let conn = UnixStream::connect(port)?;
        let limit = Some(Duration::from_secs(2));
        conn.set_read_timeout(limit)?;
        conn.set_write_timeout(limit)?;
        Ok(Self(BufReader::new(conn)))
    }
    fn ask(&mut self, line: &str) -> Result<String> {
        writeln!(self.0.get_mut(), "{line}")?;
        let mut answer = String::new();
        self.0.read_line(&mut answer)?;
        if answer.pop() != Some('\n') {
            return Err("keeper connection lost; check effects, never replay input".into());
        }
        Ok(answer)
    }
    fn join(port: &str, epoch: &str) -> Result<Self> {
        let mut link = Self::open(port)?;
        let result = link.ask(&format!("join-v1 0 {epoch}"))?;
        if !result.starts_with("screen ") {
            return Err(result.into());
        }
        Ok(link)
    }
}

struct Writer {
    client: u64,
    grant: u64,
    sequence: u64,
    link: Link,
}

pub struct Terminal {
    observer: Link,
    writer: Option<Writer>,
    generation: u64,
    revision: u64,
    pub epoch: String,
    pub text: String,
    pub grid: serde_json::Value,
    pub parked: bool,
}
impl Terminal {
    pub fn connect(epoch: String) -> Result<Self> {
        if epoch.len() != 36 || !epoch.bytes().all(|c| c.is_ascii_hexdigit() || c == b'-') {
            return Err("pin the exact keeper epoch".into());
        }
        let mut inventory = Link::open("view")?;
        let reply = inventory.ask(&format!("list-v1 {epoch}"))?;
        if reply != format!("panes {epoch} 1") {
            return Err("expected the original single-shell keeper".into());
        }
        let mut row = String::new();
        inventory.0.read_line(&mut row)?;
        let parked = row.split_whitespace().nth(2) == Some("parked");
        let observer = Link::join("view", &epoch)?;
        let mut term = Self {
            observer,
            writer: None,
            epoch,
            parked,
            generation: 0,
            revision: 0,
            text: String::new(),
            grid: serde_json::Value::Null,
        };
        term.refresh()?;
        Ok(term)
    }
    pub fn refresh(&mut self) -> Result<bool> {
        let raw = self.observer.ask(&format!("grid-v1 {}", self.revision))?;
        let mut fields = raw.splitn(6, ' ');
        let kind = fields.next();
        if fields.next() != Some(self.epoch.as_str()) {
            return Err("expected grid-v1 from the pinned keeper".into());
        }
        let revision = fields.next().ok_or("no screen revision")?.parse()?;
        if kind == Some("unchanged") && revision == self.revision {
            return Ok(false);
        }
        if kind != Some("grid-v1") {
            return Err("invalid keeper grid".into());
        }
        let generation = fields.next().ok_or("no input generation")?.parse()?;
        let text = String::from_utf8(hex::decode(fields.next().ok_or("no screen text")?)?)?;
        self.grid = serde_json::from_str(fields.next().ok_or("no grid attributes")?)?;
        self.text = text;
        self.generation = generation;
        if self
            .writer
            .as_ref()
            .is_some_and(|w| w.grant != self.generation)
        {
            self.writer = None;
        }
        self.revision = revision;
        Ok(true)
    }
    pub fn grant(&self, id: u64) -> Option<u64> {
        self.writer
            .as_ref()
            .filter(|w| w.client == id)
            .map(|w| w.grant)
    }
    pub fn take(&mut self, id: u64) -> Result<()> {
        let mut link = Link::join("control", &self.epoch)?;
        let response = link.ask(&format!("writer {}", self.generation))?;
        let grant = response
            .strip_prefix("granted ")
            .ok_or_else(|| response.clone())?
            .parse()?;
        self.writer = Some(Writer {
            link,
            client: id,
            grant,
            sequence: 1,
        });
        Ok(())
    }
    pub fn release(&mut self, id: u64) -> bool {
        if self.grant(id).is_none() {
            return false;
        }
        self.writer = None;
        true
    }
    pub fn park(&mut self, parked: bool) -> Result<()> {
        let mut control = Link::join("control", &self.epoch)?;
        let (cmd, expected) = if parked {
            ("park", "parked")
        } else {
            ("resume", "live")
        };
        let result = control.ask(cmd)?;
        if result != expected {
            return Err(result.into());
        }
        self.parked = parked;
        self.writer = None;
        Ok(())
    }
    pub fn submit(&mut self, id: u64, grant: u64, text: &str) -> Result<()> {
        if self.grant(id) != Some(grant) {
            return Err("no current writer for this view".into());
        }
        if text.len() > 2000 || text.chars().any(char::is_control) {
            return Err("expected one printable shell line (up to 2000 bytes)".into());
        }
        // Drop the grant on any ambiguous delivery. Never resubmit this line.
        let mut w = self.writer.take().unwrap();
        let result = w.link.ask(&format!(
            "key {grant} {} {}0d",
            w.sequence,
            hex::encode(text)
        ))?;
        if result != format!("written {}", text.len() + 1) {
            return Err(format!("{result}; inspect output before sending anything else").into());
        }
        w.sequence += 1;
        self.writer = Some(w);
        Ok(())
    }
}
