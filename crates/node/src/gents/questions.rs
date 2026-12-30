//! Human questions are not workspace approvals. Query just the open route
//! metadata first, even when a caller supplies a mailbox document directly.
use super::*;
use sha2::{Digest, Sha256};

const LIMIT: usize = 64;
const PRIVATE_BYTES: usize = 32 * 1024;

#[derive(Deserialize)]
struct Page {
    collection: String,
    returned_count: usize,
    truncated: bool,
    results: Vec<Row>,
}

#[derive(Deserialize)]
struct Row {
    #[serde(rename = "_docID")]
    document_id: String,
    node_did: String,
    requester_did: String,
    target_node_did: String,
    target_agent_did: String,
    session_id: String,
    source_kind: String,
    kind: String,
    action: String,
    status: String,
    request_id: String,
    created_at: String,
    updated_at: String,
    deadline_at: Option<String>,
}

impl Row {
    fn verified(self, scope: &GentsScope) -> Result<GentsQuestionItem, GentsIssue> {
        if self.status != "open" {
            return Err(QuestionChanged);
        }
        self.route(scope)
    }

    fn route(self, scope: &GentsScope) -> Result<GentsQuestionItem, GentsIssue> {
        if self.node_did != scope.node_did
            || self.target_node_did != scope.node_did
            || self.target_agent_did != scope.agent_did
            || self.requester_did != scope.requester_did
            || self.session_id != scope.session_id
            || self.source_kind != "agent"
            || self.kind != "ask"
            || self.action != "start_request"
        {
            return Err(QuestionChanged);
        }
        if !identifier(&self.document_id)
            || !identifier(&self.request_id)
            || !identifier(&self.created_at)
            || !identifier(&self.updated_at)
            || self.deadline_at.as_deref().is_some_and(|s| !identifier(s))
        {
            return Err(InvalidResponse);
        }
        Ok(GentsQuestionItem {
            document_id: self.document_id,
            request_id: self.request_id,
            created_at: self.created_at,
            updated_at: self.updated_at,
            deadline_at: self.deadline_at,
        })
    }
}

fn rows(page: Page) -> Result<Vec<Row>, GentsIssue> {
    if page.collection != "MailboxItem" || page.returned_count != page.results.len() {
        return Err(InvalidResponse);
    }
    if page.truncated || page.returned_count > LIMIT {
        return Err(Limit);
    }
    let mut seen = HashSet::with_capacity(page.results.len());
    if page.results.iter().any(|r| !seen.insert(&r.document_id)) {
        return Err(InvalidResponse);
    }
    Ok(page.results)
}

fn project(page: Page, scope: &GentsScope) -> Result<Vec<GentsQuestionItem>, GentsIssue> {
    rows(page)?.into_iter().map(|r| r.verified(scope)).collect()
}

fn open(reader: &Reader, scope: &GentsScope) -> Result<Vec<GentsQuestionItem>, GentsIssue> {
    project(metadata(reader, &scope.node_did, Some(scope))?, scope)
}

fn metadata(reader: &Reader, node: &str, scope: Option<&GentsScope>) -> Result<Page, GentsIssue> {
    // rc8's automation mailbox list would fetch all private payloads on
    // this node. Restrict both the route and the columns at the issuer.
    let mut filter = serde_json::json!({
        "node_did":{"_eq":node}, "target_node_did":{"_eq":node}, "source_kind":{"_eq":"agent"},
        "kind":{"_eq":"ask"}, "action":{"_eq":"start_request"}, "status":{"_eq":"open"},
    });
    if let Some(scope) = scope {
        filter["target_agent_did"] = serde_json::json!({"_eq":scope.agent_did});
        filter["requester_did"] = serde_json::json!({"_eq":scope.requester_did});
        filter["session_id"] = serde_json::json!({"_eq":scope.session_id});
    }
    reader.query(
        &[
            "utils",
            "data",
            "query",
            "find",
            "--collection",
            "MailboxItem",
            "--allow-collection",
            "MailboxItem",
            "--filter",
            &filter.to_string(),
            "--limit",
            &(LIMIT + 1).to_string(),
            "--order",
            r#"[{"created_at":"ASC"}]"#,
            "--field",
            "_docID",
            "--field",
            "node_did",
            "--field",
            "requester_did",
            "--field",
            "target_node_did",
            "--field",
            "target_agent_did",
            "--field",
            "session_id",
            "--field",
            "source_kind",
            "--field",
            "kind",
            "--field",
            "action",
            "--field",
            "status",
            "--field",
            "request_id",
            "--field",
            "created_at",
            "--field",
            "updated_at",
            "--field",
            "deadline_at",
        ],
        RuntimeUnavailable,
    )
}

// A session ID alone cannot prove the route of a mailbox row. Bracket the
// single metadata query with two session lists, not one read per question.
// The lists may differ in request counts, agent availability and ordering.
pub(super) fn inbox(reader: &Reader, before: GentsView) -> Result<GentsInbox, GentsIssue> {
    let pending = rows(metadata(reader, &before.node_did, None)?)?;
    let after = super::read(reader, None)?;
    let routes: std::collections::HashMap<_, _> = before
        .sessions
        .iter()
        .map(|s| (s.scope.session_id.as_str(), &s.scope))
        .collect();
    if before.installation != after.installation
        || before.node_did != after.node_did
        || routes.len() != after.sessions.len()
        || after
            .sessions
            .iter()
            .any(|s| routes.get(s.scope.session_id.as_str()) != Some(&&s.scope))
    {
        return Err(IdentityChanged);
    }
    let mut questions = Vec::with_capacity(pending.len());
    for row in pending {
        let &scope = routes.get(row.session_id.as_str()).ok_or(IdentityChanged)?;
        let item = row.verified(scope)?;
        questions.push(GentsRoutedQuestion {
            scope: scope.clone(),
            item,
        });
    }
    // The issuer orders by creation time. Resolve equal timestamps by
    // immutable identity instead of inheriting an unstable database order.
    for group in questions.chunk_by_mut(|a, b| a.item.created_at == b.item.created_at) {
        group.sort_unstable_by(|a, b| a.item.document_id.cmp(&b.item.document_id));
    }
    Ok(GentsInbox {
        installation: before.installation,
        node_did: before.node_did,
        session_count: routes.len() as u16,
        questions,
    })
}

// The mailbox carries only a request ID, not the request document or its
// creation time. Require one physical match between two open snapshots.
pub(crate) fn origin(
    client: &gentrix_local::Channel,
    route: GentsRoutedQuestion,
) -> Result<GentsOrigin, GentsIssue> {
    let GentsRoutedQuestion { scope, item } = route;
    let mut cache = READER.try_lock().map_err(|_| Busy)?;
    let reader = Reader::open(client, &mut cache)?;
    super::read(&reader, Some(&scope))?;
    let check = || {
        if open(&reader, &scope)?.contains(&item) {
            Ok(())
        } else {
            Err(QuestionChanged)
        }
    };
    check()?;
    let record = message::records(&reader, &scope, &[&item.request_id])?
        .pop()
        .ok_or(RequestUnavailable)?;
    if record.request_id != item.request_id {
        return Err(IdentityChanged);
    }
    check()?;
    let observed_unix_ms = activity::observed_now()?;
    exact(&reader, &scope)?;
    reader.recheck()?;
    Ok(GentsOrigin {
        question: item,
        request: GentsMessageKey {
            scope,
            request_id: record.request_id,
            created_at: record.created_at,
            document_id: Some(record.doc),
        },
        observed_unix_ms,
        links: Vec::new(),
    })
}

pub(super) fn list(reader: &Reader, scope: GentsScope) -> Result<GentsQuestions, GentsIssue> {
    let questions = open(reader, &scope)?;
    exact(reader, &scope)?;
    reader.recheck()?;
    Ok(GentsQuestions { scope, questions })
}

#[derive(Deserialize)]
struct Private {
    #[serde(flatten)]
    row: Row,
    title: String,
    summary: Option<String>,
    payload: String,
}

// rc8 mailbox_question: versions 1 (choices), 2 (optional or free-text
// only), 3 (editable option prompts or a suggested multi-select order).
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Payload {
    version: u8,
    prompt: String,
    options: Vec<GentsOption>,
    #[serde(default)]
    multi_select: bool,
    #[serde(default)]
    allow_free_text: bool,
    optional: Option<bool>,
    recommended_order: Option<Vec<String>>,
}

fn decode(payload: &str) -> Result<GentsQuestionBody, GentsIssue> {
    let q: Payload = serde_json::from_str(payload).map_err(|_| InvalidResponse)?;
    let optional = q.optional.unwrap_or(false);
    if !(1..=3).contains(&q.version)
        || (q.version == 1 && optional)
        || q.prompt.trim().is_empty()
        || !((2..=4).contains(&q.options.len())
            || (q.version >= 2 && q.options.is_empty() && q.allow_free_text))
    {
        return Err(InvalidResponse);
    }
    let mut ids = HashSet::with_capacity(q.options.len());
    for choice in &q.options {
        if choice.id.trim().is_empty()
            || choice.label.trim().is_empty()
            || !ids.insert(choice.id.trim())
            || choice.prompt.as_deref().is_some_and(|text| {
                q.version != 3 || !q.allow_free_text || q.multi_select || text.trim().is_empty()
            })
        {
            return Err(InvalidResponse);
        }
    }
    if let Some(order) = &q.recommended_order
        && (q.version != 3
            || !q.multi_select
            || ids.is_empty()
            || order.len() != ids.len()
            || !order.iter().all(|id| ids.remove(id.trim())))
    {
        return Err(InvalidResponse);
    }
    Ok(GentsQuestionBody {
        version: q.version,
        prompt: q.prompt,
        options: q.options,
        multi_select: q.multi_select,
        allow_free_text: q.allow_free_text,
        optional,
        recommended_order: q.recommended_order,
    })
}

pub(super) fn read(reader: &Reader, key: GentsQuestionKey) -> Result<GentsQuestion, GentsIssue> {
    let scope = key.scope;
    let item = open(reader, &scope)?
        .into_iter()
        .find(|r| r.document_id == key.document_id && r.updated_at == key.updated_at)
        .ok_or(QuestionChanged)?;
    let Private {
        row,
        title,
        summary,
        payload,
    } = reader.query(
        &["automation", "mailbox", "show", &item.document_id],
        QuestionChanged,
    )?;
    if row.verified(&scope)? != item {
        return Err(QuestionChanged);
    }
    let source_hash = source_hash(&title, &summary, &payload, &item.request_id)?;
    let question = decode(&payload)?;
    exact(reader, &scope)?;
    reader.recheck()?;
    Ok(GentsQuestion {
        scope,
        item,
        title,
        summary,
        question,
        source_hash,
    })
}

// Match rc8 question_source_hash exactly. The *original* payload string,
// including formatting, is signed context. A hash is not a reply receipt.
fn source_hash(
    title: &str,
    summary: &Option<String>,
    payload: &str,
    request: &str,
) -> Result<String, GentsIssue> {
    if title.len() + summary.as_ref().map_or(0, String::len) + payload.len() > PRIVATE_BYTES {
        return Err(Limit);
    }
    let mut hash = Sha256::new();
    serde_json::to_writer(&mut hash, &(title, summary, payload, request))
        .map_err(|_| InvalidResponse)?;
    Ok(format!("sha256:{:x}", hash.finalize()))
}

mod state;
pub(super) use state::{state, valid_pin};

#[cfg(test)]
mod tests;
