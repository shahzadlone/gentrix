//! Reuse the previous decision reducer verbatim. This native host owns all of
//! its effects. Its stdin is private; neither client can invoke a host callback.
use crate::{Event, Request, Result, gents::Gents, store::Head};
use serde_json::{Value, json};
use std::{
    io::{BufRead, BufReader, Write},
    path::Path,
    process::{Child, ChildStdout, Command, Stdio},
    sync::mpsc::{SyncSender, sync_channel},
    thread,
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
        service.state = service.exchange(
            &json!({"session":head.session,"epoch":head.decision_epoch,"rows":head.events}),
        )?;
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
    fn audit(&mut self, record: &Value) -> &'static str {
        let Some(body) = record["body"].as_str() else {
            return "no receipt";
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
    // The reducer and Gents block only this thread. Storage stays with the
    // space: no stale copy of a layout can be saved after a long model turn.
    pub fn serve(mut self, space: SyncSender<Event>) -> SyncSender<Request> {
        let (tx, rx) = sync_channel::<Request>(1);
        thread::spawn(move || {
            let commit = |op: Commit| -> Result<Value> {
                let (tx, rx) = sync_channel(1);
                space
                    .send(Event::Commit(op, tx))
                    .map_err(|_| "space gone")?;
                Ok(rx.recv()?)
            };
            for mut request in rx {
                let packet = request.packet.take();
                let mut extra = Value::Null;
                let reply = if packet["op"] == "audit" {
                    commit(Commit::Latest).map(|row| {
                        let outcome = self.audit(&row);
                        extra = json!(outcome);
                        if outcome == "confirmed" {
                            "ok"
                        } else {
                            "unknown"
                        }
                        .to_owned()
                    })
                } else {
                    self.command(packet, &commit)
                };
                let failed = reply.is_err();
                let result = reply.unwrap_or_else(|e| {
                    eprintln!("Gents fenced: {e}");
                    "error".into()
                });
                if space
                    .send(Event::Done(request, self.state.clone(), result, extra))
                    .is_err()
                    || failed
                {
                    break;
                }
            }
        });
        tx
    }
    fn command(
        &mut self,
        mut message: Value,
        commit: impl Fn(Commit) -> Result<Value>,
    ) -> Result<String> {
        loop {
            let mut reply = self.exchange(&message)?;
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
                    commit(Commit::Begin)?;
                    let proposal = self.agent.review()?;
                    if std::env::var("GENTRIX_LAB_CUT").as_deref() == Ok("after") {
                        std::fs::write("request.json", proposal.to_string())?;
                    }
                    proposal
                }
                "current" => json!(self.agent.current() && commit(Commit::Live)? == true),
                "append" => commit(Commit::Append(reply["args"].take()))?,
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
                "lookup" => json!(commit(Commit::Latest)?["reference"] == *a),
                _ => return Err("invalid host action".into()),
            };
        }
    }
}
pub enum Commit {
    Begin,
    Live,
    Append(Value),
    Latest,
}
// Set only by the isolated crash runner. No socket can choose the failpoint.
pub(crate) fn cut(place: &str) {
    if std::env::var("GENTRIX_LAB_CUT").as_deref() == Ok(place) {
        unsafe {
            libc::kill(libc::getpid(), libc::SIGKILL);
        }
    }
}
