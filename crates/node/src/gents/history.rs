//! Public rc8 structured read. Never ask for prompt, response, tool arguments,
//! signatures or provider errors. No query text, field or sort key from a client.
use super::*;

#[derive(Deserialize)]
struct Page {
    collection: String,
    returned_count: usize,
    truncated: bool,
    results: Vec<Physical>,
}

#[derive(Deserialize)]
struct Physical {
    node_did: String,
    agent_did: String,
    requester_did: String,
    session_id: String,
    request_id: String,
    created_at: String,
    lifecycle_state: String,
    admission_kind: String,
    execution_origin: Option<String>,
    claimed_at: Option<String>,
    retry_count: Option<u64>,
    #[serde(rename = "_docID")]
    document_id: Option<String>,
    terminalized_at: Option<String>,
}

pub(super) fn terminal(lifecycle: &str, stamp: Option<&str>) -> Result<bool, GentsIssue> {
    let terminal = match lifecycle {
        "completed" | "interrupted" | "superseded" | "dead" | "failed" => true,
        "workspaceBindingPending"
        | "pending"
        | "claimed"
        | "processing"
        | "waitingForBackend"
        | "resumingBackend" => false,
        _ => return Err(InvalidResponse),
    };
    if stamp.is_some_and(|s| !terminal || !identifier(s)) {
        return Err(InvalidResponse);
    }
    Ok(terminal)
}

pub(super) fn requests(
    reader: &Reader,
    session: GentsSession,
    limit: u8,
    updates: bool,
) -> Result<GentsHistory, GentsIssue> {
    let scope = session.scope;
    let filter = serde_json::json!({
        "node_did":{"_eq":scope.node_did}, "agent_did":{"_eq":scope.agent_did},
        "requester_did":{"_eq":scope.requester_did}, "session_id":{"_eq":scope.session_id},
    })
    .to_string();
    // One extra row distinguishes a filled window from confirmed omission.
    let count = (limit + 1).to_string();
    let args = [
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
        &count,
        "--order",
        r#"[{"created_at":"DESC"},{"request_id":"ASC"}]"#,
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
        "admission_kind",
        "--field",
        "execution_origin",
        "--field",
        "claimed_at",
        "--field",
        "retry_count",
        "--field",
        "_docID",
        "--field",
        "terminalized_at",
    ];
    let fields = if updates {
        &args[..]
    } else {
        &args[..args.len() - 4]
    };
    let page: Page = reader.query(fields, RuntimeUnavailable)?;
    let limit = usize::from(limit);
    if page.truncated {
        return Err(Limit);
    }
    if page.collection != "AgentRequest"
        || page.results.len() != page.returned_count
        || page.returned_count > limit + 1
    {
        return Err(InvalidResponse);
    }
    let mut seen = HashSet::with_capacity(page.results.len());
    let mut documents = HashSet::new();
    for row in &page.results {
        if updates {
            let id = row.document_id.as_deref().ok_or(InvalidResponse)?;
            if !identifier(id) || !documents.insert(id) {
                return Err(InvalidResponse);
            }
            terminal(&row.lifecycle_state, row.terminalized_at.as_deref())?;
        }
        if row.node_did != scope.node_did
            || row.agent_did != scope.agent_did
            || row.requester_did != scope.requester_did
            || row.session_id != scope.session_id
        {
            return Err(IdentityChanged);
        }
        if !identifier(&row.request_id)
            || !seen.insert(&row.request_id)
            || !identifier(&row.created_at)
            || !identifier(&row.admission_kind)
            || !identifier(&row.lifecycle_state)
            || row
                .execution_origin
                .as_deref()
                .is_some_and(|s| !identifier(s))
            || row.claimed_at.as_deref().is_some_and(|s| !identifier(s))
        {
            return Err(InvalidResponse);
        }
    }
    // Request documents don't repeat the session's creation stamp. Confirm
    // that the same session still owns the ID after the independent read.
    let after = exact(reader, &scope)?;
    reader.recheck()?;
    let requests = page
        .results
        .into_iter()
        .take(limit)
        .map(|r| GentsRequest {
            request_id: r.request_id,
            created_at: r.created_at,
            admission: r.admission_kind,
            origin: r.execution_origin,
            lifecycle: r.lifecycle_state,
            claimed_at: r.claimed_at,
            retries: r.retry_count.map(Revision),
            update: r
                .document_id
                .filter(|_| updates)
                .map(|document_id| GentsUpdate {
                    document_id,
                    terminalized_at: r.terminalized_at,
                }),
        })
        .collect();
    Ok(GentsHistory {
        scope,
        session_count: Revision(after.request_count),
        limited: page.returned_count > limit,
        requests,
    })
}
