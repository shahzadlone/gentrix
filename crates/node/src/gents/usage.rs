//! InferenceCall carries no requester. Never aggregate it by session: even
//! the title audit can use the same agent and session under a different DID.
use super::*;
use std::time::{SystemTime, UNIX_EPOCH};

const LIMIT: usize = 64;
const FIELDS: &[&str] = &[
    "_docID",
    "node_did",
    "agent_did",
    "session_id",
    "request_id",
    "request_doc_id",
    "call_id",
    "call_kind",
    "call_state",
    "call_seq",
    "attempt",
    "model_name",
    "backend_id",
    "profile_id",
    "queued_at",
    "started_at",
    "ended_at",
    "usage_completeness",
    "prompt_tokens",
    "completion_tokens",
    "cached_input_tokens",
    "cache_creation_input_tokens",
    "reasoning_output_tokens",
    "provider_total_tokens",
    "provider_limit_tokens_used",
    "provider_limit_tokens_limit",
    "provider_limit_window_minutes",
    "provider_limit_resets_at",
];

#[derive(Deserialize)]
struct Page {
    collection: String,
    returned_count: usize,
    truncated: bool,
    results: Vec<Call>,
}

#[derive(Deserialize)]
struct Call {
    #[serde(rename = "_docID")]
    doc: String,
    node_did: String,
    agent_did: String,
    session_id: String,
    request_id: String,
    request_doc_id: String,
    call_id: String,
    call_state: String,
    call_kind: String,
    call_seq: u64,
    attempt: u64,
    model_name: Option<String>,
    backend_id: Option<String>,
    profile_id: Option<String>,
    queued_at: String,
    started_at: Option<String>,
    ended_at: Option<String>,
    usage_completeness: Option<GentsCoverage>,
    prompt_tokens: Option<u64>,
    completion_tokens: Option<u64>,
    cached_input_tokens: Option<u64>,
    cache_creation_input_tokens: Option<u64>,
    reasoning_output_tokens: Option<u64>,
    provider_total_tokens: Option<u64>,
    provider_limit_tokens_used: Option<u64>,
    provider_limit_tokens_limit: Option<u64>,
    provider_limit_window_minutes: Option<u64>,
    provider_limit_resets_at: Option<String>,
}

impl Call {
    fn coverage(&self) -> Result<GentsCoverage, GentsIssue> {
        let counters = [
            self.prompt_tokens,
            self.completion_tokens,
            self.cached_input_tokens,
            self.cache_creation_input_tokens,
            self.reasoning_output_tokens,
            self.provider_total_tokens,
        ];
        if counters.iter().flatten().any(|&n| n > i64::MAX as u64)
            || self.prompt_tokens.is_some_and(|input| {
                self.cached_input_tokens.unwrap_or(0)
                    + self.cache_creation_input_tokens.unwrap_or(0)
                    > input
            })
            || self
                .completion_tokens
                .is_some_and(|output| self.reasoning_output_tokens.unwrap_or(0) > output)
        {
            return Err(InvalidResponse);
        }
        if self.usage_completeness == Some(GentsCoverage::Complete) {
            if self.prompt_tokens.is_none() || self.completion_tokens.is_none() {
                return Err(InvalidResponse);
            }
            Ok(GentsCoverage::Complete)
        } else if counters.iter().any(Option::is_some) {
            Ok(GentsCoverage::Partial)
        } else {
            Ok(GentsCoverage::Missing)
        }
    }

    fn into_call(self) -> Result<GentsCall, GentsIssue> {
        if !identifier(&self.doc)
            || !identifier(&self.call_id)
            || !identifier(&self.call_state)
            || !identifier(&self.call_kind)
            || !identifier(&self.queued_at)
            || [
                &self.started_at,
                &self.ended_at,
                &self.provider_limit_resets_at,
            ]
            .into_iter()
            .flatten()
            .any(|s| !identifier(s))
            || [&self.model_name, &self.backend_id, &self.profile_id]
                .into_iter()
                .flatten()
                .any(|s| s.trim().is_empty() || s.len() > 256 || s.chars().any(char::is_control))
        {
            return Err(InvalidResponse);
        }
        Ok(GentsCall {
            coverage: self.coverage()?,
            document_id: self.doc,
            call_id: self.call_id,
            kind: self.call_kind,
            state: self.call_state,
            sequence: Revision(self.call_seq),
            attempt: Revision(self.attempt),
            model: self.model_name,
            backend_id: self.backend_id,
            profile_id: self.profile_id,
            queued_at: self.queued_at,
            started_at: self.started_at,
            ended_at: self.ended_at,
            input: self.prompt_tokens.map(Revision),
            output: self.completion_tokens.map(Revision),
            cache_read: self.cached_input_tokens.map(Revision),
            cache_write: self.cache_creation_input_tokens.map(Revision),
            reasoning: self.reasoning_output_tokens.map(Revision),
            provider_total: self.provider_total_tokens.map(Revision),
            limit_used: self.provider_limit_tokens_used.map(Revision),
            limit_tokens: self.provider_limit_tokens_limit.map(Revision),
            limit_minutes: self.provider_limit_window_minutes.map(Revision),
            limit_resets_at: self.provider_limit_resets_at,
        })
    }
}

fn project(page: Page, key: &GentsMessageKey, doc: &str) -> Result<Vec<GentsCall>, GentsIssue> {
    if page.collection != "InferenceCall" || page.returned_count != page.results.len() {
        return Err(InvalidResponse);
    }
    if page.truncated || page.returned_count > LIMIT {
        return Err(Limit);
    }
    let mut docs = HashSet::with_capacity(page.returned_count);
    let mut calls = HashSet::with_capacity(page.returned_count);
    for row in &page.results {
        if row.node_did != key.scope.node_did
            || row.agent_did != key.scope.agent_did
            || row.session_id != key.scope.session_id
            || row.request_id != key.request_id
            || row.request_doc_id != doc
        {
            return Err(IdentityChanged);
        }
        if !docs.insert(&row.doc) || !calls.insert(&row.call_id) {
            return Err(InvalidResponse);
        }
    }
    page.results.into_iter().map(Call::into_call).collect()
}

fn observed_tokens(calls: &[GentsCall]) -> Option<Revision> {
    // Only count each call's input and output once. Cache and reasoning
    // are subsets, provider totals are evidence, limits overlap calls.
    if calls.is_empty() {
        return None;
    }
    calls.iter().try_fold(Revision(0), |sum, call| {
        if call.coverage != GentsCoverage::Complete {
            return None;
        }
        Some(Revision(
            sum.0
                .checked_add(call.input?.0)?
                .checked_add(call.output?.0)?,
        ))
    })
}

pub(super) fn read(reader: &Reader, key: GentsMessageKey) -> Result<GentsUsage, GentsIssue> {
    let before = message::resolve(reader, &key)?;
    let filter = serde_json::json!({
        "node_did":{"_eq":key.scope.node_did}, "agent_did":{"_eq":key.scope.agent_did},
        "session_id":{"_eq":key.scope.session_id}, "request_id":{"_eq":key.request_id},
        "request_doc_id":{"_eq":before.doc},
    })
    .to_string();
    let limit = (LIMIT + 1).to_string();
    let mut args = vec![
        "utils",
        "data",
        "query",
        "find",
        "--collection",
        "InferenceCall",
        "--allow-collection",
        "InferenceCall",
        "--filter",
        &filter,
        "--limit",
        &limit,
        "--order",
        r#"[{"queued_at":"ASC"},{"call_id":"ASC"}]"#,
    ];
    args.reserve(FIELDS.len() * 2);
    for &field in FIELDS {
        args.extend(["--field", field]);
    }
    let page = reader.query(&args, RuntimeUnavailable)?;
    let observed_unix_ms = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| RuntimeUnavailable)?
        .as_millis()
        .try_into()
        .map_err(|_| RuntimeUnavailable)?;
    let calls = project(page, &key, &before.doc)?;
    let after = message::resolve(reader, &key)?;
    if after.doc != before.doc {
        return Err(IdentityChanged);
    }
    if after.lifecycle_state != before.lifecycle_state {
        return Err(UsageChanged);
    }
    exact(reader, &key.scope)?;
    reader.recheck()?;
    Ok(GentsUsage {
        key,
        document_id: after.doc,
        observed_unix_ms: Revision(observed_unix_ms),
        lifecycle: after.lifecycle_state,
        observed_tokens: observed_tokens(&calls),
        calls,
    })
}

#[cfg(test)]
mod tests;
