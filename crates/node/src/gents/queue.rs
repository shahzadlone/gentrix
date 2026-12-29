//! Only the issuer knows the pending order. Its pending command includes
//! content, which is skipped during deserialization and never projected.
use super::*;
use std::collections::HashMap;

#[derive(Deserialize)]
struct Pending {
    entries: Vec<Entry>,
}

#[derive(Deserialize, PartialEq)]
struct Entry {
    request_doc_id: String,
    request_id: String,
    editable: bool,
    edit_group: Option<String>,
}

fn pending(reader: &Reader, scope: &GentsScope) -> Result<Vec<Entry>, GentsIssue> {
    let reply: Pending = reader.query(
        &[
            "utils",
            "debug",
            "request",
            "pending",
            "--node-did",
            &scope.node_did,
            "--session-id",
            &scope.session_id,
        ],
        RequestUnavailable,
    )?;
    if reply.entries.len() > usize::from(GENTS_REQUEST_LIMIT) {
        return Err(Limit);
    }
    Ok(reply.entries)
}

pub(super) fn read(reader: &Reader, session: GentsSession) -> Result<GentsQueue, GentsIssue> {
    let scope = session.scope;
    let first = pending(reader, &scope)?;
    let mut entries = Vec::with_capacity(first.len());
    if !first.is_empty() {
        let mut documents = HashSet::with_capacity(first.len());
        let mut ids = Vec::with_capacity(first.len());
        for e in &first {
            if !identifier(&e.request_id)
                || !identifier(&e.request_doc_id)
                || !documents.insert(&e.request_doc_id)
            {
                return Err(InvalidResponse);
            }
            ids.push(e.request_id.as_str());
        }
        // Lookup order is arbitrary. Resolve every position exactly once,
        // even if multiple messages have identical input and timestamp.
        let mut records: HashMap<_, _> = message::records(reader, &scope, &ids)?
            .into_iter()
            .map(|r| (r.request_id, (r.doc, r.lifecycle_state, r.created_at)))
            .collect();
        if records.len() != first.len() {
            return Err(InvalidResponse);
        }
        let mut group = 0u8;
        let mut previous = None;
        for e in &first {
            let (doc, state, created_at) = records.remove(&e.request_id).ok_or(QueueChanged)?;
            if doc != e.request_doc_id || state != "pending" {
                return Err(QueueChanged);
            }
            let compatible = e
                .edit_group
                .as_deref()
                .filter(|s| e.editable && !s.is_empty());
            if compatible.is_some() && compatible != previous {
                group += 1;
            }
            previous = compatible;
            entries.push(GentsQueueEntry {
                document_id: doc,
                request_id: e.request_id.clone(),
                created_at,
                group: compatible.map(|_| group),
            });
        }
    }
    if pending(reader, &scope)? != first {
        return Err(QueueChanged);
    }
    exact(reader, &scope)?;
    reader.recheck()?;
    Ok(GentsQueue {
        scope,
        entries,
        can_reorder: reorder::enabled() && session.agent == AgentReadiness::Ready,
    })
}
