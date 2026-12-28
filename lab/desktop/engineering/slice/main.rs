//! Private structured pipe to the instrumented lab host, never a network listener.
//! Only the accepting stack frame can dispatch an effect. Replaying an intent
//! on startup can request evidence, never another answer or another model turn.
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::io::{self, Write};
use std::time::{Duration, Instant};

const TARGET: &str = "home/ridgeline/review#1";
fn hash(bytes: impl AsRef<[u8]>) -> String {
    hex::encode(Sha256::digest(bytes))
}
fn receive() -> Option<Value> {
    let mut buf = String::new();
    (io::stdin().read_line(&mut buf).unwrap() != 0).then(|| serde_json::from_str(&buf).unwrap())
}
fn emit(v: Value) {
    println!("{v}");
    io::stdout().flush().unwrap();
}
fn host(method: &str, args: Value) -> Value {
    emit(json!({"method":method,"args":args}));
    receive().expect("host disappeared")
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Proposal {
    session: String,
    request: String,
    call: String,
    scope: String,
    question: String,
    word: String,
    digest: String,
}
impl Proposal {
    fn fingerprint(&self, epoch: &str) -> String {
        hash(serde_json::to_vec(&(TARGET, epoch, self)).unwrap())
    }
    fn valid(&self, session: &str) -> bool {
        self.session == session
            && !self.call.is_empty()
            && !self.request.is_empty()
            && self.question.len() == 32
            && self.question.bytes().all(|c| c.is_ascii_hexdigit())
            && self.scope.len() == 64
            && self.digest.len() == 64
            && matches!(self.word.as_str(), "maple" | "cedar")
    }
}
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Decision {
    proposal: Proposal,
    fingerprint: String,
    choice: String,
    by: String,
}
impl Decision {
    fn matches(&self, outcome: &Value) -> bool {
        outcome["call"] == self.proposal.call
            && outcome["word"] == self.proposal.word
            && match self.choice.as_str() {
                "deny" => outcome["phase"] == "denied" && outcome["sha"] == "",
                "once" => {
                    outcome["phase"] == "verified" && outcome["sha"] == hash(&self.proposal.word)
                }
                _ => false,
            }
    }
    fn evidence(&self, outcome: &Value) -> Value {
        json!({"question":self.proposal.question,"fingerprint":self.fingerprint,
            "phase":outcome["phase"],"sha":outcome["sha"],"call":outcome["call"],"word":outcome["word"]})
    }
    fn outcome_id(&self) -> String {
        hash(format!("outcome:{}", self.fingerprint))[..32].to_owned()
    }
}

struct Owner {
    session: String,
    epoch: String,
    records: usize,
    pending: Option<(Proposal, Instant)>,
    // Latest journal pair. Unpaired always means uncertain, including after a crash.
    decision: Option<Decision>,
    outcome: Option<Value>,
}
impl Owner {
    fn restore(initial: &Value) -> Option<Self> {
        let mut me = Self {
            session: initial["session"].as_str()?.into(),
            epoch: initial["epoch"].as_str()?.into(),
            records: 0,
            pending: None,
            decision: None,
            outcome: None,
        };
        let mut seen = std::collections::HashSet::new();
        for row in initial["rows"].as_array()? {
            if row["target"] != TARGET
                || row["revision"] != me.records + 1
                || row["base"] != me.records
            {
                return None;
            }
            let body = row["body"].as_str()?;
            if me.records % 2 == 0 {
                let d: Decision = serde_json::from_str(body).ok()?;
                let p = &d.proposal;
                if !matches!(me.phase(), "ready" | "denied")
                    || !p.valid(&me.session)
                    || row["reference"] != p.question
                    || !seen.insert(p.question.clone())
                    || d.fingerprint != p.fingerprint(&me.epoch)
                    || !matches!(d.choice.as_str(), "once" | "deny")
                    || !matches!(d.by.as_str(), "desktop" | "phone")
                {
                    return None;
                }
                me.decision = Some(d);
                me.outcome = None;
            } else {
                let d = me.decision.as_ref()?;
                let result: Value = serde_json::from_str(body).ok()?;
                if row["reference"] != d.outcome_id()
                    || !d.matches(&result)
                    || d.evidence(&result) != result
                {
                    return None;
                }
                me.outcome = Some(result);
            }
            me.records += 1;
        }
        Some(me)
    }
    fn phase(&self) -> &str {
        if self.pending.is_some() {
            "pending"
        } else if let Some(o) = &self.outcome {
            o["phase"].as_str().unwrap()
        } else if self.decision.is_some() {
            "uncertain"
        } else {
            "ready"
        }
    }
    fn state(&self, result: &str) -> Value {
        let mut v = json!({"session":self.session,"epoch":self.epoch,"target":TARGET,"phase":self.phase(),
            "records":self.records,"result":result,"choice":"","word":"","question":"","fingerprint":"","sha":""});
        if let Some((p, _)) = &self.pending {
            v["word"] = json!(p.word);
            v["question"] = json!(p.question);
            v["fingerprint"] = json!(p.fingerprint(&self.epoch));
        } else if let Some(d) = &self.decision {
            v["word"] = json!(d.proposal.word);
            v["question"] = json!(d.proposal.question);
            v["fingerprint"] = json!(d.fingerprint);
            v["choice"] = json!(d.choice);
            if let Some(o) = &self.outcome {
                v["sha"] = o["sha"].clone();
            }
        }
        v
    }
    fn append(&mut self, reference: &str, body: Value) {
        let stored = host(
            "append",
            json!({"reference":reference,"body":body.to_string(),"base":self.records}),
        );
        // Unknown storage status ends this owner. Never attempt the next action.
        assert!(stored["result"] == "inserted" && stored["revision"] == self.records + 1);
        self.records += 1;
    }
    fn complete(&mut self, result: Value) -> &'static str {
        let d = self.decision.as_ref().unwrap();
        if !d.matches(&result) {
            return "unknown";
        }
        let evidence = d.evidence(&result);
        self.append(&d.outcome_id(), evidence.clone());
        self.outcome = Some(evidence);
        "saved"
    }
    fn command(&mut self, msg: &Value) -> &'static str {
        let client = msg["client"].as_str().unwrap_or("");
        let op = msg["op"].as_str().unwrap_or("");
        let parked = msg["parked"] == true;
        let narrow = msg["narrow"] == true;
        if client == "host" && op == "reconcile" && self.phase() == "uncertain" {
            let request = &self.decision.as_ref().unwrap().proposal.request;
            return self.complete(host("inspect", json!(request)));
        }
        if client != "desktop"
            && !(client == "phone" && matches!(op, "state" | "decide" | "lookup"))
        {
            return "blocked";
        }
        match op {
            "state" => "ok",
            "lookup" => {
                let Some(d) = &self.decision else {
                    return "unknown";
                };
                if self.pending.is_some()
                    || msg["question"] != d.proposal.question
                    || d.by != client
                {
                    return "unknown";
                }
                if host("lookup", json!(d.proposal.question)) != true || self.outcome.is_none() {
                    "unknown"
                } else {
                    "saved"
                }
            }
            "resume" if parked => "resume",
            "live" if narrow && !parked => "live",
            _ if parked || narrow => "blocked",
            "review" if matches!(self.phase(), "ready" | "denied") => {
                let p: Proposal = serde_json::from_value(host("review", Value::Null)).unwrap();
                assert!(p.valid(&self.session));
                self.pending = Some((p, Instant::now() + Duration::from_secs(90)));
                "ok"
            }
            "decide" => {
                let Some((p, until)) = &self.pending else {
                    // A repeated transport delivery may be *our own* committed
                    // decision. Never tell that caller it had no effect.
                    if self.decision.as_ref().is_some_and(|d| {
                        d.by == client
                            && msg["question"] == d.proposal.question
                            && msg["choice"] == d.choice
                            && msg["fingerprint"] == d.fingerprint
                    }) {
                        return "unknown";
                    }
                    return "stale";
                };
                let fingerprint = p.fingerprint(&self.epoch);
                if !matches!(msg["choice"].as_str(), Some("deny" | "once"))
                    || msg["question"] != p.question
                    || msg["fingerprint"] != fingerprint
                    || Instant::now() >= *until
                    || host("current", Value::Null) != true
                {
                    return "stale";
                }
                let (proposal, deadline) = self.pending.take().unwrap();
                let d = Decision {
                    proposal,
                    choice: msg["choice"].as_str().unwrap().into(),
                    by: client.into(),
                    fingerprint,
                };
                self.append(&d.proposal.question, json!(d));
                self.outcome = None;
                self.decision = Some(d);
                if Instant::now() >= deadline || host("current", Value::Null) != true {
                    return "unknown";
                }
                self.complete(host("answer", msg["choice"].clone()))
            }
            "verify" if self.phase() == "verified" => "verify",
            "park" | "history" if matches!(self.phase(), "ready" | "denied" | "verified") => {
                if op == "park" { "park" } else { "history" }
            }
            _ => "blocked",
        }
    }
}
fn main() {
    let Some(mut owner) = Owner::restore(&receive().unwrap()) else {
        emit(json!({"result":"mismatch"}));
        return;
    };
    emit(owner.state("ok"));
    while let Some(msg) = receive() {
        let result = owner.command(&msg);
        emit(owner.state(result));
    }
}
