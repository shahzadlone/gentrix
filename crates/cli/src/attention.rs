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
        Ok((Self::at(boot, now)?, now))
    }

    fn at(boot: BootId, now: Revision) -> io::Result<Self> {
        let file = private::SNOOZES.open()?;
        let mut local = Self {
            file,
            boot,
            version: "empty".into(),
            deadlines: BTreeMap::new(),
        };
        if let Some(mut book) = local.file.read::<Book>()? {
            if book.v1.len() > LIMIT
                || book
                    .v1
                    .iter()
                    .any(|(key, deadline)| !valid_key(key) || deadline.0 == 0)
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
        Ok(local)
    }
}

fn valid_key(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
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

// Keep the native tuple in lockstep with the private desktop pin. The
// adapter admits only ASCII identifiers; no labels are part of this key.
fn session_key(scope: &GentsScope) -> io::Result<String> {
    let mut hash = Sha256::new();
    hash.update(b"gentrix.v1.gents-session\0");
    serde_json::to_writer(
        &mut hash,
        &[
            &scope.installation,
            &scope.node_did,
            &scope.agent_did,
            &scope.requester_did,
            &scope.session_id,
            &scope.created_at,
        ],
    )?;
    Ok(format!("{:x}", hash.finalize()))
}

// Delivery needs revision identities, not the routes, links or message
// documents. Take the local cut after the issuer read, as for task counts.
pub(super) fn delivery(client: &mut Client, by_session: bool) -> io::Result<()> {
    #[derive(Serialize)]
    #[serde(untagged)]
    enum Entry {
        Key(String),
        Pinned { key: String, session: String },
    }
    let page = match client.request(Action::GentsInbox {})? {
        Outcome::GentsInbox(page) => page,
        outcome => return gents::other(outcome),
    };
    if page.questions.len() > usize::from(GENTS_REQUEST_LIMIT) {
        return Err(invalid());
    }
    let mut hash = Sha256::new();
    hash.update(b"gentrix.v1.inbox-source\0");
    serde_json::to_writer(&mut hash, &(&page.installation, &page.node_did))?;
    let source = format!("{:x}", hash.finalize());
    let (local, _) = Local::open(client)?;
    drop(local.file);
    let mut seen = std::collections::HashSet::with_capacity(page.questions.len());
    let mut active = Vec::with_capacity(page.questions.len());
    for route in &page.questions {
        if route.scope.installation != page.installation
            || route.scope.node_did != page.node_did
            || !seen.insert(&route.item.document_id)
        {
            return Err(invalid());
        }
        let key = key(route)?;
        if !local.deadlines.contains_key(&key) {
            active.push(if by_session {
                Entry::Pinned {
                    key,
                    session: session_key(&route.scope)?,
                }
            } else {
                Entry::Key(key)
            });
        }
    }
    print_private(
        &serde_json::json!({"instance":client.instance(), "source":source,
        "snoozed":seen.len() - active.len(), "active":active}),
    )
}

// A fingerprint is only a filter. Re-read the issuer's ordinary metadata;
// never recover a closed route from local evidence or expand an empty set.
pub(super) fn selected(client: &mut Client) -> io::Result<()> {
    let keys: Vec<String> = input(8192)?;
    if keys.is_empty() || keys.len() > usize::from(GENTS_REQUEST_LIMIT) {
        return Err(invalid());
    }
    let mut remaining = std::collections::HashSet::with_capacity(keys.len());
    for value in keys {
        if !valid_key(&value) || !remaining.insert(value) {
            return Err(invalid());
        }
    }
    let mut page = match client.request(Action::GentsInbox {})? {
        Outcome::GentsInbox(page) => page,
        outcome => return gents::other(outcome),
    };
    let mut matched = Vec::with_capacity(remaining.len().min(page.questions.len()));
    for route in page.questions {
        if remaining.remove(&key(&route)?) {
            matched.push(route);
            if remaining.is_empty() {
                break;
            }
        }
    }
    page.questions = matched;
    print_private(&page)
}

#[derive(Serialize)]
struct Active {
    key: String,
    tasks: Vec<TaskId>,
}

// Verify physical requests, not session membership. A saved link can point
// at a moved pane, a removed one, or a different keeper entirely. Publish
// only IDs in the caller's exact layout, never historical coordinates.
pub(super) fn tasks(client: &mut Client, revision: Revision) -> io::Result<()> {
    if !["tab.inspect", "gents.inbox", "gents.origin"]
        .iter()
        .all(|method| client.supports(method))
    {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let instance = client.instance();
    let (layout, _) = tabs::tabs(client)?;
    if layout.instance != instance || layout.revision != revision {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let mut current = std::collections::HashMap::new();
    placements::visit(&layout, |place| {
        if place.state != "removed" {
            current.insert(place.task, place.target);
        }
        Ok(())
    })?;
    let inbox = match client.request(Action::GentsInbox {})? {
        Outcome::GentsInbox(page) => page,
        outcome => return gents::other(outcome),
    };
    let questions = inbox.questions;
    if questions.len() > usize::from(GENTS_REQUEST_LIMIT) {
        return Err(invalid());
    }
    let mut seen = std::collections::HashSet::with_capacity(questions.len());
    let mut active = Vec::with_capacity(questions.len());
    // Bound admission to individual issuer checks. One in-flight call can
    // still reach its own deadline. Never present a partial set as empty.
    let deadline = Instant::now() + Duration::from_secs(3);
    for route in &questions {
        if !seen.insert(&route.item.document_id) {
            return Err(invalid());
        }
        if Instant::now() >= deadline {
            return print_outcome(Outcome::Refused(Refusal::Exhausted));
        }
        let origin = match client.request(Action::GentsOrigin(Box::new(route.clone())))? {
            Outcome::GentsOrigin(origin) => origin,
            outcome => return gents::other(outcome),
        };
        gents::verify_origin(&origin, route)?;
        let tasks = origin
            .links
            .iter()
            .filter_map(|link| (current.get(&link.task) == Some(&link.target)).then_some(link.task))
            .collect();
        active.push(Active {
            key: key(route)?,
            tasks,
        });
    }
    let (after, now) = tabs::tabs(client)?;
    if after.instance != instance || after.revision != revision {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let local = Local::at(instance.boot, now)?;
    drop(local.file);
    active.retain(|question| !local.deadlines.contains_key(&question.key));
    #[derive(Serialize)]
    struct Report {
        instance: Instance,
        revision: Revision,
        snoozed: usize,
        active: Vec<Active>,
    }
    print_private(&Report {
        instance,
        revision,
        snoozed: seen.len() - active.len(),
        active,
    })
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
