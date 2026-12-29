use super::*;
use serde_json::{Value, json};

fn envelope() -> Value {
    json!({
        "request": {"request_doc_id":"doc", "request_id":"req", "agent_did":"agent",
            "requester_did":"owner", "node_did":"node", "session_id":"focus",
            "lifecycle_state":"interrupted", "failure_reason":"private diagnostic"},
        "output": {"kind":"terminal_message",
            "header":{"node_did":"node","requester_did":"owner","session_id":"focus",
                "request_doc_id":"doc","outcome":"partial","role":"assistant","sequence":4,
                "created_at":"then","publication":{"kind":"request_recovery"}},
            "message":{"role":"assistant","content":[{"tool_call":"private arguments"}]},
            "presentation":{"body_markdown":"visible", "reasoning_markdown":"private trace"}}
    })
}

fn observe(value: Value) -> Result<GentsReply, GentsIssue> {
    let key = GentsMessageKey {
        scope: GentsScope {
            installation: "local".into(),
            node_did: "node".into(),
            agent_did: "agent".into(),
            requester_did: "owner".into(),
            session_id: "focus".into(),
            created_at: "start".into(),
        },
        request_id: "req".into(),
        created_at: "then".into(),
        document_id: None,
    };
    project(key, "doc", serde_json::from_value(value).unwrap())
}

#[test]
fn only_a_selected_terminal_body_can_cross_the_private_boundary() {
    let reply = observe(envelope()).unwrap();
    assert!(!serde_json::to_string(&reply).unwrap().contains("private"));
    let message = reply.message.unwrap();
    assert!(message.partial && message.recovered);
    assert_eq!(message.content, "visible");
    for kind in [
        "live",
        "settling",
        "published",
        "loading",
        "retained_partial",
        "denied",
        "conflicted",
        "invalid",
        "retracted",
        "terminal_no_message",
    ] {
        let mut observation = envelope();
        observation["output"]["kind"] = json!(kind);
        let reply = observe(observation).unwrap();
        assert_eq!(serde_json::to_value(reply.selection).unwrap(), kind);
        assert!(reply.message.is_none());
    }
}

#[test]
fn terminal_reply_belongs_to_one_physical_request_and_publication() {
    for field in [
        "node_did",
        "requester_did",
        "request_doc_id",
        "session_id",
        "role",
    ] {
        let mut value = envelope();
        value["output"]["header"][field] = json!("other");
        assert_eq!(observe(value), Err(IdentityChanged));
    }
    let mut value = envelope();
    value["output"]["message"]["role"] = json!("user");
    assert_eq!(observe(value), Err(IdentityChanged));
    let mut value = envelope();
    value["output"]["header"]["publication"]["kind"] = json!("tool_delivery");
    assert_eq!(observe(value), Err(InvalidResponse));
    let mut value = envelope();
    value["request"]["lifecycle_state"] = json!("processing");
    assert_eq!(observe(value), Err(InvalidResponse));
}

#[test]
fn a_terminal_body_is_never_truncated_or_invented() {
    for text in [String::new(), "界".repeat(10922) + "ab"] {
        let mut value = envelope();
        value["output"]["presentation"]["body_markdown"] = json!(text);
        assert_eq!(observe(value).unwrap().message.unwrap().content, text);
    }
    let mut value = envelope();
    value["output"]["presentation"]["body_markdown"] = json!("界".repeat(10923));
    assert_eq!(observe(value), Err(Limit));
    let mut value = envelope();
    value["output"]["presentation"] = Value::Null;
    assert_eq!(observe(value), Err(InvalidResponse));
}
