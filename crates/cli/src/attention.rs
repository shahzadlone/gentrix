//! Local notification preferences, never an issuer action. Keep only a
//! digest of the exact route and revision. Edits serialize with other windows
//! but never hold the private metadata lock during a Gents observation.
pub(super) mod reads;
use super::*;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;

const LIMIT: usize = 256;
const MAX_SECONDS: u64 = 86_400;

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Book {
    boot: BootId,
    revision: OperationId,
    v1: BTreeMap<String, Revision>,
}

struct Local {
    file: private::Record,
    boot: BootId,
    version: String,
    deadlines: BTreeMap<String, Revision>,
}

impl Local {
    fn open(client: &mut Client) -> io::Result<(Self, Revision)> {
        let boot = client.instance().boot;
        let (_, now) = tabs::tabs(client)?;
        let file = private::Record::open("question-snoozes", 32 << 10)?;
        let mut local = Self {
            file,
            boot,
            version: "empty".into(),
            deadlines: BTreeMap::new(),
        };
        if let Some(mut book) = local.file.read::<Book>()? {
            if book.v1.len() > LIMIT
                || book.v1.iter().any(|(key, deadline)| {
                    key.len() != 64
                        || !key
                            .bytes()
                            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
                        || deadline.0 == 0
                })
            {
                return Err(io::Error::other(
                    "Damaged question snoozes; no changes made",
                ));
            }
            local.version = book.revision.to_string();
            if book.boot == boot {
                book.v1.retain(|_, deadline| *deadline > now);
                local.deadlines = book.v1;
            }
        }
        Ok((local, now))
    }
}

fn key(question: &GentsRoutedQuestion) -> io::Result<String> {
    let mut hash = Sha256::new();
    hash.update(b"gentrix.v1.local-question\0");
    serde_json::to_writer(&mut hash, question)?;
    Ok(format!("{:x}", hash.finalize()))
}

fn input<T: serde::de::DeserializeOwned>(limit: u64) -> io::Result<T> {
    let mut bytes = Vec::new();
    io::stdin().take(limit + 1).read_to_end(&mut bytes)?;
    if bytes.len() as u64 > limit {
        return Err(invalid());
    }
    serde_json::from_slice(&bytes).map_err(|_| invalid())
}

// Use the supplied inbox snapshot, not a new provider read, on local expiry
// and cross-window file notifications. Never claim a question is still open.
pub(super) fn project(client: &mut Client) -> io::Result<()> {
    let questions: Vec<GentsRoutedQuestion> = input(256 << 10)?;
    if questions.len() > 64 {
        return Err(invalid());
    }
    let (local, now) = Local::open(client)?;
    drop(local.file);
    let mut snoozed = BTreeMap::new();
    let mut seen = std::collections::HashSet::with_capacity(questions.len());
    for question in &questions {
        let doc = &question.item.document_id;
        if !seen.insert(doc) {
            return Err(invalid());
        }
        if let Some(until) = local.deadlines.get(&key(question)?) {
            snoozed.insert(doc, until);
        }
    }
    print_private(&serde_json::json!({"revision":local.version, "nowMs":now,
        "snoozed":snoozed, "active":questions.len()-snoozed.len()}))
}

pub(super) fn change(client: &mut Client, args: &[String]) -> io::Result<()> {
    let (duration, version) = match args {
        [verb, seconds, version] if verb == "snooze" => {
            let n = seconds.parse::<u64>().map_err(|_| invalid())?;
            if !(1..=MAX_SECONDS).contains(&n) {
                return Err(io::Error::other("Expected 1..86400 seconds"));
            }
            (Some(n * 1000), version)
        }
        [verb, version] if verb == "restore-question" => (None, version),
        _ => return Err(invalid()),
    };
    let question: GentsRoutedQuestion = input(8192)?;
    let digest = key(&question)?;
    let outcome = client.request(Action::GentsQuestions(Box::new(question.scope.clone())))?;
    match outcome {
        Outcome::GentsQuestions(page)
            if page.scope == question.scope && page.questions.contains(&question.item) => {}
        Outcome::GentsQuestions(_) => return print_outcome(Outcome::Refused(Refusal::Stale)),
        Outcome::Refused(reason) => return print_outcome(Outcome::Refused(reason)),
        Outcome::GentsUnavailable(issue) => {
            println!("{}", serde_json::json!({"refused":issue}));
            return Err(io::Error::other(format!("Gents: {issue:?}")));
        }
        _ => return Err(invalid()),
    }
    let (mut local, now) = Local::open(client)?;
    if local.version != *version || local.deadlines.contains_key(&digest) == duration.is_some() {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let until = duration.map(|ms| Revision(now.0 + ms));
    if let Some(until) = until {
        if local.deadlines.len() == LIMIT {
            return print_outcome(Outcome::Refused(Refusal::Exhausted));
        }
        local.deadlines.insert(digest, until);
    } else {
        local.deadlines.remove(&digest);
    }
    let revision = Client::operation_id()?;
    local.file.publish(&Book {
        boot: local.boot,
        revision,
        v1: local.deadlines,
    })?;
    drop(local.file);
    print_private(
        &serde_json::json!({"revision":revision, "untilMs":until, "documentId":question.item.document_id}),
    )
}
