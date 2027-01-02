//! Explicit adapter for the published Gents Linux rc8 CLI. One operation at
//! a time outside the catalog and terminal owner. Reads never require edits.
mod activity;
mod history;
mod message;
mod questions;
mod queue;
mod reader;
mod reorder;
mod reply;
mod tools;
mod usage;
pub(super) use questions::origin;
pub(super) use reorder::reorder;

use gentrix_protocol::{GentsIssue::*, *};
use reader::{Build, Reader};
use serde::Deserialize;
use std::{collections::HashSet, sync::Mutex};

static READER: Mutex<Option<Build>> = Mutex::new(None);

// Deserialize only supported observations. In particular, don't return
// native previews, prompts, command lines, addresses or provider errors.
#[derive(Deserialize)]
struct Status {
    node_did: String,
    readiness_status: String,
    runnable_agent_count: Option<u32>,
    node_readiness: Readiness,
}
#[derive(Deserialize)]
struct Readiness {
    process_state: Option<String>,
    #[serde(default)]
    agents: Vec<Agent>,
}
#[derive(Deserialize)]
struct Agent {
    agent_did: String,
    state: String,
}
#[derive(Deserialize)]
struct Listing {
    collection: String,
    count: usize,
    items: Vec<Session>,
}
#[derive(Deserialize)]
struct Session {
    node_did: String,
    agent_did: String,
    requester_did: String,
    session_id: String,
    created_at: String,
    state: String,
    request_count: u64,
    observation: Option<Observation>,
}
#[derive(Deserialize)]
struct Observation {
    latest_request: Option<Latest>,
}
#[derive(Deserialize)]
struct Latest {
    request_id: String,
}

fn identifier(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 256
        && !s.starts_with('-')
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"._:+-".contains(&b))
}
fn did(s: &str) -> bool {
    s.starts_with("did:key:z") && s.len() > 9 && identifier(s)
}
fn valid(scope: &GentsScope) -> bool {
    did(&scope.node_did)
        && did(&scope.agent_did)
        && did(&scope.requester_did)
        && identifier(&scope.session_id)
        && identifier(&scope.created_at)
}

pub(super) fn valid_scope(scope: &GentsScope) -> bool {
    valid(scope)
        && scope.installation.len() == 64
        && scope.installation.bytes().all(|b| b.is_ascii_hexdigit())
}

pub(super) fn valid_entry(key: &GentsMessageKey) -> bool {
    valid_scope(&key.scope)
        && identifier(&key.request_id)
        && identifier(&key.created_at)
        && key.document_id.as_deref().is_some_and(identifier)
}

// A reference only attests an existing document. Do not fetch its text or
// follow the newest request, even if the issuer has advanced since review.
pub(super) fn verify_entry(
    client: &gentrix_local::Channel,
    key: &GentsMessageKey,
) -> Result<GentsProgress, GentsIssue> {
    if !valid_entry(key) {
        return Err(IdentityChanged);
    }
    let mut cache = READER.try_lock().map_err(|_| Busy)?;
    let reader = Reader::open(client, &mut cache)?;
    read(&reader, Some(&key.scope))?;
    let record = message::resolve(&reader, key)?;
    let observed_unix_ms = activity::observed_now()?;
    let terminal = history::terminal(&record.lifecycle_state, record.terminalized_at.as_deref())?;
    exact(&reader, &key.scope)?;
    reader.recheck()?;
    Ok(GentsProgress {
        observed_unix_ms,
        lifecycle: record.lifecycle_state,
        terminal,
        terminalized_at: record.terminalized_at,
    })
}

pub(super) fn inspect(client: &gentrix_local::Channel, action: Action) -> Outcome {
    let run = || {
        if let Action::GentsRequestCheck(entry) = action {
            let status = verify_entry(client, &entry)?;
            return Ok(Outcome::GentsRequestStatus {
                entry,
                status: Box::new(status),
            });
        }
        let scope = match &action {
            Action::GentsAdapter {}
            | Action::GentsRuntime {}
            | Action::GentsList {}
            | Action::GentsInbox {} => None,
            Action::GentsShow(s)
            | Action::GentsQueue(s)
            | Action::GentsQuestions(s)
            | Action::GentsContinuation(s) => Some(s.as_ref()),
            Action::GentsQuestionState(pin) if questions::valid_pin(pin) => Some(&pin.scope),
            Action::GentsQuestion(key)
                if identifier(&key.document_id) && identifier(&key.updated_at) =>
            {
                Some(&key.scope)
            }
            Action::GentsRequests {
                scope,
                limit: 1..=GENTS_REQUEST_LIMIT,
                ..
            } => Some(scope.as_ref()),
            Action::GentsMessage(key)
            | Action::GentsReply(key)
            | Action::GentsUsage(key)
            | Action::GentsTools(key)
                if identifier(&key.request_id)
                    && identifier(&key.created_at)
                    && key.document_id.as_deref().is_none_or(identifier) =>
            {
                Some(&key.scope)
            }
            _ => return Ok(Outcome::Refused(Refusal::Invalid)),
        };
        let mut cache = READER.try_lock().map_err(|_| Busy)?;
        let reader = Reader::open(client, &mut cache)?;
        if matches!(action, Action::GentsAdapter {}) {
            return Ok(Outcome::GentsAdapter(Box::new(reader.adapter()?)));
        }
        if matches!(action, Action::GentsRuntime {}) {
            let status = runtime_status(&reader)?;
            reader.recheck()?;
            return Ok(Outcome::GentsRuntime(Box::new(GentsRuntime {
                installation: reader.installation,
                node_did: status.node_did,
                readiness: status.readiness_status,
                runnable_agent_count: status.runnable_agent_count,
                observed_unix_ms: activity::observed_now()?,
            })));
        }
        let mut view = read(&reader, scope)?;
        match action {
            Action::GentsContinuation(_) => {
                let session = view.sessions.pop().ok_or(SessionUnavailable)?;
                Ok(Outcome::GentsContinuation(Box::new(
                    reader.continuation(session, view.readiness)?,
                )))
            }
            Action::GentsInbox {} => {
                let inbox = questions::inbox(&reader, view)?;
                Ok(Outcome::GentsInbox(Box::new(inbox)))
            }
            Action::GentsQuestions(scope) => {
                let page = questions::list(&reader, *scope)?;
                Ok(Outcome::GentsQuestions(Box::new(page)))
            }
            Action::GentsQuestion(key) => {
                let question = questions::read(&reader, *key)?;
                Ok(Outcome::GentsQuestion(Box::new(question)))
            }
            Action::GentsQuestionState(pin) => {
                let state = questions::state(&reader, *pin)?;
                Ok(Outcome::GentsQuestionState(Box::new(state)))
            }
            Action::GentsQueue(_) => {
                let session = view.sessions.pop().ok_or(SessionUnavailable)?;
                let page = queue::read(&reader, session)?;
                Ok(Outcome::GentsQueue(Box::new(page)))
            }
            Action::GentsRequests { limit, updates, .. } => {
                let session = view.sessions.pop().ok_or(SessionUnavailable)?;
                let page = history::requests(&reader, session, limit, updates)?;
                Ok(Outcome::GentsHistory(Box::new(page)))
            }
            Action::GentsTools(key) => {
                let tools = tools::read(&reader, *key)?;
                Ok(Outcome::GentsTools(Box::new(tools)))
            }
            Action::GentsUsage(key) => {
                let usage = usage::read(&reader, *key)?;
                Ok(Outcome::GentsUsage(Box::new(usage)))
            }
            Action::GentsReply(key) => {
                let reply = reply::read(&reader, *key)?;
                Ok(Outcome::GentsReply(Box::new(reply)))
            }
            Action::GentsMessage(key) => {
                let message = message::read(&reader, *key)?;
                Ok(Outcome::GentsMessage(Box::new(message)))
            }
            _ => Ok(Outcome::Gents(Box::new(view))),
        }
    };
    run().unwrap_or_else(Outcome::GentsUnavailable)
}

fn exact(reader: &Reader, pin: &GentsScope) -> Result<Session, GentsIssue> {
    let doc: Session = reader.query(
        &["sessions", "show", "--id", &pin.session_id],
        SessionUnavailable,
    )?;
    if doc.node_did != pin.node_did
        || doc.agent_did != pin.agent_did
        || doc.requester_did != pin.requester_did
        || doc.created_at != pin.created_at
        || doc.session_id != pin.session_id
    {
        return Err(IdentityChanged);
    }
    Ok(doc)
}

fn runtime_status(reader: &Reader) -> Result<Status, GentsIssue> {
    let status: Status = reader.query(&["status"], RuntimeUnavailable)?;
    if status.node_readiness.process_state.as_deref() != Some("ready") {
        return Err(RuntimeUnavailable);
    }
    if !did(&status.node_did) || !identifier(&status.readiness_status) {
        return Err(InvalidResponse);
    }
    Ok(status)
}

fn read(reader: &Reader, pin: Option<&GentsScope>) -> Result<GentsView, GentsIssue> {
    if pin.is_some_and(|p| !valid(p) || p.installation != reader.installation) {
        return Err(IdentityChanged);
    }
    let status = runtime_status(reader)?;
    let docs = if let Some(p) = pin {
        if p.node_did != status.node_did {
            return Err(IdentityChanged);
        }
        vec![exact(reader, p)?]
    } else {
        let list: Listing = reader.query(&["sessions", "list"], RuntimeUnavailable)?;
        if list.collection != "AgentSession" || list.count != list.items.len() {
            return Err(InvalidResponse);
        }
        if list.items.len() > 256 {
            return Err(Limit);
        }
        list.items
    };
    reader.recheck()?;
    let mut sessions = Vec::with_capacity(docs.len());
    let mut seen = HashSet::with_capacity(docs.len());
    for doc in docs {
        let scope = GentsScope {
            installation: reader.installation.clone(),
            node_did: doc.node_did,
            agent_did: doc.agent_did,
            requester_did: doc.requester_did,
            session_id: doc.session_id,
            created_at: doc.created_at,
        };
        if scope.node_did != status.node_did {
            return Err(IdentityChanged);
        }
        let latest_request = doc
            .observation
            .and_then(|o| o.latest_request)
            .map(|r| r.request_id);
        if !valid(&scope)
            || !identifier(&doc.state)
            || latest_request.as_deref().is_some_and(|s| !identifier(s))
            || !seen.insert(scope.session_id.clone())
        {
            return Err(InvalidResponse);
        }
        let mut agents = status
            .node_readiness
            .agents
            .iter()
            .filter(|a| a.agent_did == scope.agent_did);
        let agent = match agents.next().map(|a| a.state.as_str()) {
            Some("ready") => AgentReadiness::Ready,
            Some("unavailable") => AgentReadiness::Unavailable,
            Some("off") => AgentReadiness::Off,
            _ => AgentReadiness::Unknown,
        };
        if agents.next().is_some() {
            return Err(InvalidResponse);
        }
        sessions.push(GentsSession {
            scope,
            state: doc.state,
            request_count: Revision(doc.request_count),
            agent,
            latest_request,
        });
    }
    Ok(GentsView {
        installation: reader.installation.clone(),
        node_did: status.node_did,
        readiness: status.readiness_status,
        exact: pin.is_some(),
        sessions,
    })
}
