use super::*;
use serde_json::json;

#[test]
fn open_questions_are_not_deduplicated_by_request_or_partially_projected() {
    let scope = GentsScope {
        installation: "local".into(),
        node_did: "node".into(),
        agent_did: "agent".into(),
        requester_did: "owner".into(),
        session_id: "focus".into(),
        created_at: "start".into(),
    };
    let page = |n| Page {
        collection: "MailboxItem".into(),
        returned_count: n,
        truncated: false,
        results: (0..n)
            .map(|i| Row {
                document_id: format!("doc-{i}"),
                request_id: "shared".into(),
                node_did: "node".into(),
                target_node_did: "node".into(),
                target_agent_did: "agent".into(),
                requester_did: "owner".into(),
                session_id: "focus".into(),
                source_kind: "agent".into(),
                kind: "ask".into(),
                action: "start_request".into(),
                status: "open".into(),
                created_at: "start".into(),
                updated_at: "updated".into(),
                deadline_at: None,
            })
            .collect(),
    };
    let open = project(page(64), &scope).unwrap();
    assert_eq!(open[63].document_id, "doc-63");
    assert_eq!(project(page(65), &scope), Err(Limit));
    let mut truncated = page(0);
    truncated.truncated = true;
    assert_eq!(project(truncated, &scope), Err(Limit));
    let mut duplicate = page(2);
    duplicate.results[1].document_id = "doc-0".into();
    assert_eq!(project(duplicate, &scope), Err(InvalidResponse));
    let mut mixed = page(2);
    mixed.results[1].target_node_did = "elsewhere".into();
    assert_eq!(project(mixed, &scope), Err(QuestionChanged));
    let mut closed = page(2);
    closed.results[1].status = "acted".into();
    assert_eq!(project(closed, &scope), Err(QuestionChanged));
    let mut approval = page(1);
    approval.results[0].kind = "gate".into();
    assert_eq!(project(approval, &scope), Err(QuestionChanged));
}

#[test]
fn skip_free_text_and_editable_options_are_versioned() {
    let mut q =
        json!({"version":2,"prompt":"Which?","optional":true,"allow_free_text":true,"options":[]});
    assert!(decode(&q.to_string()).unwrap().optional);
    q["version"] = json!(1);
    assert_eq!(decode(&q.to_string()), Err(InvalidResponse));
    q["version"] = json!(2);
    q["options"] =
        json!([{"id":"a","label":"Notes","prompt":"Check draft"},{"id":"b","label":"Index"}]);
    assert_eq!(decode(&q.to_string()), Err(InvalidResponse));
    q["version"] = json!(3);
    let answer = decode(&q.to_string()).unwrap();
    assert_eq!(answer.options[0].prompt.as_deref(), Some("Check draft"));
    q["multi_select"] = json!(true);
    assert_eq!(decode(&q.to_string()), Err(InvalidResponse));
    q["options"][0]["prompt"] = json!(null);
    q["recommended_order"] = json!(["b", "a"]);
    assert_eq!(
        decode(&q.to_string()).unwrap().recommended_order.unwrap(),
        ["b", "a"]
    );
    q["recommended_order"] = json!(["a", "a"]);
    assert_eq!(decode(&q.to_string()), Err(InvalidResponse));
    q["recommended_order"] = json!(null);
    q["options"][1]["id"] = json!(" a ");
    assert_eq!(decode(&q.to_string()), Err(InvalidResponse));
}
