//! Read exactly one AgentRequest.content. A normal find clips long text and
//! appends a human-readable marker, so never use its preview as the message.
use super::*;
use serde_json::json;
use sha2::{Digest, Sha256};

const MAX_BYTES: usize = 32 * 1024;

#[derive(Deserialize)]
struct Matches {
    collection: String,
    returned_count: usize,
    truncated: bool,
    results: Vec<Record>,
}

#[derive(Deserialize)]
pub(super) struct Record {
    #[serde(rename = "_docID")]
    pub doc: String,
    node_did: String,
    agent_did: String,
    requester_did: String,
    session_id: String,
    pub request_id: String,
    pub created_at: String,
    pub lifecycle_state: String,
    pub terminalized_at: Option<String>,
}

pub(super) fn records(
    reader: &Reader,
    scope: &GentsScope,
    ids: &[&str],
) -> Result<Vec<Record>, GentsIssue> {
    let filter = json!({
        "node_did":{"_eq":scope.node_did}, "agent_did":{"_eq":scope.agent_did},
        "requester_did":{"_eq":scope.requester_did}, "session_id":{"_eq":scope.session_id},
        "request_id":{"_in":ids},
    })
    .to_string();
    let found: Matches = reader.query(
        &[
            "utils",
            "data",
            "query",
            "find",
            "--collection",
            "AgentRequest",
            "--allow-collection",
            "AgentRequest",
            "--filter",
            &filter,
            "--limit",
            &(ids.len() + 1).to_string(),
            "--field",
            "_docID",
            "--field",
            "node_did",
            "--field",
            "agent_did",
            "--field",
            "requester_did",
            "--field",
            "session_id",
            "--field",
            "request_id",
            "--field",
            "created_at",
            "--field",
            "lifecycle_state",
            "--field",
            "terminalized_at",
        ],
        RuntimeUnavailable,
    )?;
    if found.collection != "AgentRequest"
        || found.truncated
        || found.returned_count != found.results.len()
    {
        return Err(InvalidResponse);
    }
    if found.returned_count != ids.len() {
        return Err(RequestUnavailable);
    }
    for r in &found.results {
        if r.node_did != scope.node_did
            || r.agent_did != scope.agent_did
            || r.requester_did != scope.requester_did
            || r.session_id != scope.session_id
        {
            return Err(IdentityChanged);
        }
        if !identifier(&r.doc) || !identifier(&r.lifecycle_state) || !identifier(&r.created_at) {
            return Err(InvalidResponse);
        }
    }
    Ok(found.results)
}

pub(super) fn resolve(reader: &Reader, key: &GentsMessageKey) -> Result<Record, GentsIssue> {
    let r = records(reader, &key.scope, &[&key.request_id])?
        .pop()
        .ok_or(RequestUnavailable)?;
    if r.request_id != key.request_id
        || r.created_at != key.created_at
        || key.document_id.as_ref().is_some_and(|id| id != &r.doc)
    {
        return Err(IdentityChanged);
    }
    Ok(r)
}

#[derive(Deserialize)]
struct Page {
    collection: String,
    field_page: Field,
}

#[derive(Deserialize)]
struct Field {
    doc_id: String,
    field: String,
    offset_bytes: usize,
    next_offset_bytes: usize,
    total_bytes: usize,
    value_hash: String,
    text: String,
    complete: bool,
}

fn content(reader: &Reader, doc: &str) -> Result<String, GentsIssue> {
    let mut body = String::new();
    let mut pin = None;
    // rc8 returns up to 2,000 bytes per call, rounded to UTF-8 boundaries.
    for _ in 0..17 {
        let mut request = json!({"doc_id":doc, "field":"content", "offset_bytes":body.len()});
        if let Some((_, hash)) = &pin {
            request["expected_hash"] = json!(hash);
        }
        let page: Page = reader.query(
            &[
                "utils",
                "data",
                "query",
                "find",
                "--collection",
                "AgentRequest",
                "--allow-collection",
                "AgentRequest",
                "--field",
                "content",
                "--field-page",
                &request.to_string(),
            ],
            RequestUnavailable,
        )?;
        let f = page.field_page;
        if f.total_bytes > MAX_BYTES {
            return Err(Limit);
        }
        if page.collection != "AgentRequest"
            || f.doc_id != doc
            || f.field != "content"
            || f.offset_bytes != body.len()
            || f.next_offset_bytes != body.len() + f.text.len()
            || f.next_offset_bytes > f.total_bytes
            || f.complete != (f.next_offset_bytes == f.total_bytes)
            || (!f.complete && f.text.is_empty())
            || !identifier(&f.value_hash)
        {
            return Err(InvalidResponse);
        }
        if let Some((total, hash)) = &pin {
            if *total != f.total_bytes || *hash != f.value_hash {
                return Err(IdentityChanged);
            }
        } else {
            body.reserve_exact(f.total_bytes);
        }
        body.push_str(&f.text);
        if f.complete {
            if f.value_hash != format!("sha256:{:x}", Sha256::digest(body.as_bytes())) {
                return Err(InvalidResponse);
            }
            return Ok(body);
        }
        pin = Some((f.total_bytes, f.value_hash));
    }
    Err(Limit)
}

pub(super) fn read(reader: &Reader, key: GentsMessageKey) -> Result<GentsMessage, GentsIssue> {
    let before = resolve(reader, &key)?;
    let content = content(reader, &before.doc)?;
    let after = resolve(reader, &key)?;
    if after.doc != before.doc {
        return Err(IdentityChanged);
    }
    exact(reader, &key.scope)?;
    reader.recheck()?;
    Ok(GentsMessage {
        key,
        lifecycle: after.lifecycle_state,
        content,
    })
}
