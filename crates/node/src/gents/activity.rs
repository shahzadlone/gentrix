//! Both activity readers join by physical request, not by session or display ID.
use super::*;
use serde::de::DeserializeOwned;
use std::time::{SystemTime, UNIX_EPOCH};

pub(super) const LIMIT: usize = 64;

#[derive(Deserialize)]
pub(super) struct Page<T> {
    pub collection: String,
    pub returned_count: usize,
    pub truncated: bool,
    pub results: Vec<T>,
}

impl<T> Page<T> {
    pub fn checked(self, collection: &str) -> Result<Vec<T>, GentsIssue> {
        if self.collection != collection || self.returned_count != self.results.len() {
            return Err(InvalidResponse);
        }
        if self.truncated || self.returned_count > LIMIT {
            return Err(Limit);
        }
        Ok(self.results)
    }
}

pub(super) enum Source {
    Usage,
    Tools,
}

pub(super) fn observed_now() -> Result<Revision, GentsIssue> {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| RuntimeUnavailable)?
        .as_millis()
        .try_into()
        .map(Revision)
        .map_err(|_| RuntimeUnavailable)
}

pub(super) fn observe<T: DeserializeOwned>(
    reader: &Reader,
    key: &GentsMessageKey,
    source: Source,
    fields: &[&str],
) -> Result<(Page<T>, message::Record, Revision), GentsIssue> {
    let before = message::resolve(reader, key)?;
    let filter = serde_json::json!({
        "node_did":{"_eq":key.scope.node_did}, "agent_did":{"_eq":key.scope.agent_did},
        "session_id":{"_eq":key.scope.session_id}, "request_id":{"_eq":key.request_id},
        "request_doc_id":{"_eq":before.doc},
    })
    .to_string();
    let (collection, order, changed) = match source {
        Source::Usage => (
            "InferenceCall",
            r#"[{"queued_at":"ASC"},{"call_id":"ASC"}]"#,
            UsageChanged,
        ),
        Source::Tools => (
            "AgentToolCall",
            r#"[{"message_sequence":"ASC"},{"_docID":"ASC"}]"#,
            ToolsChanged,
        ),
    };
    let limit = (LIMIT + 1).to_string();
    let mut args = vec![
        "utils",
        "data",
        "query",
        "find",
        "--collection",
        collection,
        "--allow-collection",
        collection,
        "--filter",
        &filter,
        "--limit",
        &limit,
        "--order",
        order,
    ];
    args.reserve(fields.len() * 2);
    for &field in fields {
        args.extend(["--field", field]);
    }
    let page = reader.query(&args, RuntimeUnavailable)?;
    let observed = observed_now()?;
    let after = message::resolve(reader, key)?;
    if after.doc != before.doc {
        return Err(IdentityChanged);
    }
    if after.lifecycle_state != before.lifecycle_state {
        return Err(changed);
    }
    exact(reader, &key.scope)?;
    reader.recheck()?;
    Ok((page, after, observed))
}
