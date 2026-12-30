//! Persisted AgentToolCall rows only. Never request terminal_output, provider
//! keys, denied argv, traces, job progress or native process details.
use super::*;

const FIELDS: &[&str] = &[
    "_docID",
    "node_did",
    "agent_did",
    "requester_did",
    "session_id",
    "request_id",
    "request_doc_id",
    "tool_call_id",
    "tool_name",
    "message_sequence",
    "status",
    "lifecycle_state",
    "await_mode",
    "tool_failure_class",
    "started_at",
    "completed_at",
    "deadline_at",
];

#[derive(Deserialize)]
struct Tool {
    #[serde(rename = "_docID")]
    doc: String,
    node_did: String,
    agent_did: String,
    requester_did: String,
    session_id: String,
    request_id: String,
    request_doc_id: String,
    tool_call_id: String,
    tool_name: String,
    message_sequence: Option<u64>,
    status: String,
    lifecycle_state: Option<String>,
    await_mode: Option<String>,
    tool_failure_class: Option<String>,
    started_at: Option<String>,
    completed_at: Option<String>,
    deadline_at: Option<String>,
}

fn project(
    page: activity::Page<Tool>,
    key: &GentsMessageKey,
    doc: &str,
) -> Result<Vec<GentsTool>, GentsIssue> {
    let rows = page.checked("AgentToolCall")?;
    // A provider may reuse a call ID. Only the physical tool document is unique.
    let mut seen = HashSet::with_capacity(rows.len());
    for row in &rows {
        if row.node_did != key.scope.node_did
            || row.agent_did != key.scope.agent_did
            || row.requester_did != key.scope.requester_did
            || row.session_id != key.scope.session_id
            || row.request_id != key.request_id
            || row.request_doc_id != doc
        {
            return Err(IdentityChanged);
        }
        if !seen.insert(&row.doc)
            || !identifier(&row.doc)
            || !identifier(&row.tool_call_id)
            || !identifier(&row.tool_name)
            || !identifier(&row.status)
            || [
                &row.lifecycle_state,
                &row.await_mode,
                &row.tool_failure_class,
                &row.started_at,
                &row.completed_at,
                &row.deadline_at,
            ]
            .into_iter()
            .flatten()
            .any(|s| !identifier(s))
        {
            return Err(InvalidResponse);
        }
    }
    Ok(rows
        .into_iter()
        .map(|r| GentsTool {
            document_id: r.doc,
            call_id: r.tool_call_id,
            name: r.tool_name,
            sequence: r.message_sequence.map(Revision),
            status: r.status,
            lifecycle: r.lifecycle_state,
            await_mode: r.await_mode,
            failure_class: r.tool_failure_class,
            started_at: r.started_at,
            completed_at: r.completed_at,
            deadline_at: r.deadline_at,
        })
        .collect())
}

pub(super) fn read(reader: &Reader, key: GentsMessageKey) -> Result<GentsTools, GentsIssue> {
    let (page, request, observed_unix_ms) =
        activity::observe(reader, &key, activity::Source::Tools, FIELDS)?;
    let tools = project(page, &key, &request.doc)?;
    Ok(GentsTools {
        key,
        document_id: request.doc,
        observed_unix_ms,
        lifecycle: request.lifecycle_state,
        tools,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn page(n: usize) -> activity::Page<Tool> {
        let results = (0..n).map(|i| serde_json::from_value(json!({
            "_docID":format!("tool-{i}"),"node_did":"node","agent_did":"agent","requester_did":"owner",
            "session_id":"session","request_id":"request","request_doc_id":"physical","tool_call_id":"provider-id",
            "tool_name":"mailbox","message_sequence":3,"status":"pending","lifecycle_state":"running",
            "await_mode":"background","terminal_output":"private", "denied_argv":["private"]
        })).unwrap()).collect();
        activity::Page {
            collection: "AgentToolCall".into(),
            returned_count: n,
            truncated: false,
            results,
        }
    }

    fn read_rows(page: activity::Page<Tool>) -> Result<Vec<GentsTool>, GentsIssue> {
        let key = GentsMessageKey {
            scope: GentsScope {
                installation: "local".into(),
                node_did: "node".into(),
                agent_did: "agent".into(),
                session_id: "session".into(),
                requester_did: "owner".into(),
                created_at: "start".into(),
            },
            request_id: "request".into(),
            created_at: "start".into(),
            document_id: None,
        };
        project(page, &key, "physical")
    }

    #[test]
    fn shared_call_ids_do_not_merge_tools_or_imply_completion() {
        let rows = read_rows(page(64)).unwrap();
        assert_eq!(rows.len(), 64);
        assert_ne!(rows[0].document_id, rows[1].document_id);
        assert_eq!(rows[0].status, "pending");
        assert_eq!(rows[0].lifecycle.as_deref(), Some("running"));
        assert!(rows[0].completed_at.is_none());
        assert!(!serde_json::to_string(&rows).unwrap().contains("private"));
        assert_eq!(read_rows(page(65)), Err(Limit));
        let mut clipped = page(1);
        clipped.truncated = true;
        assert_eq!(read_rows(clipped), Err(Limit));
    }

    #[test]
    fn refuse_mixed_or_malformed_rows_instead_of_presenting_a_subset() {
        let mut mixed = page(2);
        mixed.results[1].requester_did = "different".into();
        assert_eq!(read_rows(mixed), Err(IdentityChanged));
        let mut stale = page(2);
        stale.results[1].request_doc_id = "replacement".into();
        assert_eq!(read_rows(stale), Err(IdentityChanged));
        let mut duplicate = page(2);
        duplicate.results[1].doc = "tool-0".into();
        assert_eq!(read_rows(duplicate), Err(InvalidResponse));
        let mut malformed = page(2);
        malformed.results[1].tool_failure_class = Some("bad\nrecord".into());
        assert_eq!(read_rows(malformed), Err(InvalidResponse));
    }
}
