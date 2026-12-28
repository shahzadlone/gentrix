//! Reuse the previous decision reducer verbatim. This native host owns all of
//! its effects. Its stdin is private; neither client can invoke a host callback.
use crate::{
    Result,
    gents::Gents,
    store::{Head, Store},
};
use serde_json::{Value, json};
use std::{
    io::{BufRead, BufReader, Write},
    path::Path,
    process::{Child, ChildStdout, Command, Stdio},
};

pub struct Decisions {
    child: Child,
    output: BufReader<ChildStdout>,
    agent: Gents,
    pub state: Value,
}
impl Drop for Decisions {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}
impl Decisions {
    pub fn open(stage: &Path, agent: Gents, head: &Head) -> Result<Self> {
        if head.session != agent.session() {
            return Err("different Gents session".into());
        }
        let mut child = Command::new(stage.join("decision-owner"))
            .env_clear()
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()?;
        let output = BufReader::new(child.stdout.take().unwrap());
        let mut service = Self {
            child,
            output,
            agent,
            state: Value::Null,
        };
        service.state = service
            .exchange(&json!({"session":head.session,"epoch":head.epoch,"rows":head.events}))?;
        if service.state["result"] != "ok" {
            return Err("decision history mismatch".into());
        }
        Ok(service)
    }
    fn exchange(&mut self, v: &Value) -> Result<Value> {
        writeln!(self.child.stdin.as_mut().unwrap(), "{v}")?;
        let mut line = String::new();
        self.output.read_line(&mut line)?;
        Ok(serde_json::from_str(&line)?)
    }
    pub fn audit(&mut self, head: &Head) -> &'static str {
        let Some(pair) = head.events.last_chunk::<2>() else {
            return "no receipt";
        };
        let Some(body) = pair[0]["body"].as_str() else {
            return "invalid record";
        };
        let Ok(decision) = serde_json::from_str::<Value>(body) else {
            return "invalid decision";
        };
        let p = &decision["proposal"];
        let Some(id) = p["request"].as_str() else {
            return "no request";
        };
        match self.agent.inspect(id) {
            Ok(r)
                if r["call"] == p["call"]
                    && r["phase"] == self.state["phase"]
                    && r["sha"] == self.state["sha"]
                    && r["word"] == p["word"] =>
            {
                "confirmed"
            }
            Ok(_) => "different observation",
            Err(e) => {
                eprintln!("Independent audit: {e}");
                if e.starts_with("Gents utils:") {
                    "trace query unavailable"
                } else if e.starts_with("Gents status:") {
                    "node unavailable"
                } else if e.starts_with("Gents sessions:") {
                    "session unavailable"
                } else {
                    "incomplete or conflicting evidence"
                }
            }
        }
    }
    pub fn command(
        &mut self,
        head: &mut Head,
        db: &mut Store,
        mut message: Value,
    ) -> Result<String> {
        loop {
            let reply = self.exchange(&message)?;
            let Some(method) = reply["method"].as_str() else {
                let result = reply["result"]
                    .as_str()
                    .ok_or("missing decision result")?
                    .to_owned();
                self.state = reply;
                return Ok(result);
            };
            let a = &reply["args"];
            message = match method {
                "review" => {
                    // A crash between submission and binding the native question
                    // must not silently rearm the button on the next boot.
                    head.reviewing = true;
                    db.save(head)?;
                    self.agent.review()?
                }
                "current" => json!(self.agent.current()),
                "append" => {
                    let n = head.events.len();
                    if a["base"] != n
                        || n >= 64
                        || head.events.iter().any(|r| r["reference"] == a["reference"])
                    {
                        return Err("invalid append".into());
                    }
                    head.events.push(json!({"target":self.state["target"],"revision":n+1,"base":n,"reference":a["reference"],"body":a["body"]}));
                    head.reviewing = false;
                    db.save(head)?;
                    json!({"result":"inserted","revision":n+1})
                }
                "answer" => {
                    cut("before");
                    let result = self.agent.answer(a.as_str().ok_or("missing choice")?)?;
                    cut("after");
                    result
                }
                "inspect" => self
                    .agent
                    .inspect(a.as_str().ok_or("missing request")?)
                    .unwrap_or(Value::Null),
                "lookup" => json!(
                    head.events
                        .last_chunk::<2>()
                        .is_some_and(|pair| pair[0]["reference"] == *a)
                ),
                _ => return Err("invalid host action".into()),
            };
        }
    }
}
// Set only by the isolated crash runner. No socket can choose the failpoint.
fn cut(place: &str) {
    if std::env::var("GENTRIX_LAB_CUT").as_deref() == Ok(place) {
        unsafe {
            libc::kill(libc::getpid(), libc::SIGKILL);
        }
    }
}
