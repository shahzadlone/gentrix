//! Only the supervisor chooses an executable. The client chooses a discovered
//! capability, never an executable name or a shell command.
use crate::Result;
use serde::Deserialize;
use serde_json::{Value, json};
use std::{
    io::{BufRead, BufReader, Read, Write},
    path::Path,
    process::{Child, Command, Stdio},
    sync::mpsc,
    thread,
    time::Duration,
};

#[derive(Deserialize)]
pub struct Tool {
    pub id: String,
    pub label: String,
    #[serde(default)]
    pub accepts: Vec<String>,
    pub launch: bool,
}

pub struct Service {
    child: Child,
    requests: mpsc::SyncSender<Value>,
    responses: mpsc::Receiver<Value>,
    pub tools: Vec<Tool>,
}
impl Drop for Service {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}
impl Service {
    pub fn start(program: &Path, root: &Path) -> Result<Self> {
        let mut child = Command::new(program)
            .arg(root)
            .env_clear()
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()?;
        let mut tx = child.stdin.take().unwrap();
        let mut rx = BufReader::new(child.stdout.take().unwrap());
        let (requests, input) = mpsc::sync_channel::<Value>(1);
        let (output, responses) = mpsc::sync_channel(1);
        // Pipe backpressure or a hung reader must not pin the workspace forever.
        thread::spawn(move || {
            let mut line = String::new();
            for packet in input {
                if writeln!(tx, "{packet}").is_err() {
                    break;
                }
                line.clear();
                if rx.by_ref().take(2 << 20).read_line(&mut line).is_err() || !line.ends_with('\n')
                {
                    break;
                }
                let Ok(reply) = serde_json::from_str(&line) else {
                    break;
                };
                if output.send(reply).is_err() {
                    break;
                }
            }
        });
        let mut service = Self {
            child,
            requests,
            responses,
            tools: vec![],
        };
        let manifest = service.call(json!({"op":"discover"}))?;
        let tools: Vec<Tool> = serde_json::from_value(manifest["tools"].clone())?;
        for (i, item) in tools.iter().enumerate() {
            if item.id.is_empty() || tools[..i].iter().any(|t| t.id == item.id) {
                return Err("ambiguous provider identity".into());
            }
        }
        service.tools = tools;
        Ok(service)
    }
    pub fn alive(&mut self) -> bool {
        matches!(self.child.try_wait(), Ok(None))
    }
    pub fn pid(&self) -> u32 {
        self.child.id()
    }
    pub fn call(&mut self, packet: Value) -> Result<Value> {
        self.requests.send(packet).map_err(|_| "provider offline")?;
        let Ok(response) = self.responses.recv_timeout(Duration::from_secs(4)) else {
            let _ = self.child.kill();
            let _ = self.child.wait();
            return Err("provider lost; verify effects before retrying".into());
        };
        if let Some(error) = response["error"].as_str() {
            return Err(error.into());
        }
        Ok(response)
    }
    pub fn handler(&self, mime: &str) -> Result<String> {
        for kind in [mime, "application/octet-stream"] {
            let mut matches = self
                .tools
                .iter()
                .filter(|t| t.accepts.iter().any(|m| m == kind));
            if let Some(t) = matches.next() {
                if matches.next().is_some() {
                    return Err("ambiguous handler".into());
                }
                return Ok(t.id.clone());
            }
        }
        Err("no registered viewer for this type".into())
    }
}
