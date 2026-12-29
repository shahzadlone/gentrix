use super::*;
use serde_json::json;

fn rows(n: usize) -> Page {
    let results = (0..n).map(|i| serde_json::from_value(json!({
        "_docID":format!("doc-{i}"),"call_id":format!("call-{i}"),"node_did":"node","agent_did":"agent",
        "session_id":"session","request_id":"request","request_doc_id":"physical","call_kind":"inference",
        "call_seq":1,"attempt":i+1,"queued_at":"stamp","call_state":"completed","model_name":"org/model",
        "usage_completeness":"complete","prompt_tokens":100,"completion_tokens":40,"cached_input_tokens":60,
        "cache_creation_input_tokens":1,"reasoning_output_tokens":20,"provider_total_tokens":160,
        "provider_limit_tokens_limit":1000,"provider_limit_tokens_used":987,"provider_limit_window_minutes":5,
        "provider_limit_resets_at":"later"
    })).unwrap()).collect();
    Page {
        collection: "InferenceCall".into(),
        returned_count: n,
        truncated: false,
        results,
    }
}

fn observe(page: Page) -> Result<Vec<GentsCall>, GentsIssue> {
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
fn totals_count_attempts_once_not_token_subsets_or_overlapping_limit_windows() {
    let mut page = rows(2);
    page.results[0].call_state = "failed".into();
    let calls = observe(page).unwrap();
    assert_eq!(observed_tokens(&calls), Some(Revision(280)));
    assert_eq!(calls[0].provider_total, Some(Revision(160)));
    assert_eq!(calls[1].limit_used, Some(Revision(987)));
    assert_eq!(calls[1].limit_resets_at.as_deref(), Some("later"));
    let mut partial = rows(2);
    partial.results[1].usage_completeness = None;
    let calls = observe(partial).unwrap();
    assert_eq!(calls[1].coverage, GentsCoverage::Partial);
    assert_eq!(observed_tokens(&calls), None);
    assert_eq!(observed_tokens(&observe(rows(0)).unwrap()), None);
}

#[test]
fn refuse_mixed_owners_clipped_pages_and_conflicting_call_ids() {
    assert_eq!(
        observed_tokens(&observe(rows(64)).unwrap()),
        Some(Revision(8960))
    );
    assert_eq!(observe(rows(65)), Err(Limit));
    let mut page = rows(1);
    page.truncated = true;
    assert_eq!(observe(page), Err(Limit));
    let mut page = rows(2);
    page.results[1].request_doc_id = "title-audit".into();
    assert_eq!(observe(page), Err(IdentityChanged));
    let mut page = rows(2);
    page.results[1].call_id = "call-0".into();
    assert_eq!(observe(page), Err(InvalidResponse));
    let mut page = rows(2);
    page.results[1].doc = "doc-0".into();
    assert_eq!(observe(page), Err(InvalidResponse));
}

#[test]
fn missing_and_overflow_are_not_zero_or_a_rounded_total() {
    let mut page = rows(1);
    page.results[0].prompt_tokens = None;
    assert_eq!(observe(page), Err(InvalidResponse));
    let mut page = rows(1);
    page.results[0].cache_creation_input_tokens = Some(41);
    assert_eq!(observe(page), Err(InvalidResponse));
    let mut page = rows(1);
    page.results[0].reasoning_output_tokens = Some(41);
    assert_eq!(observe(page), Err(InvalidResponse));
    let mut page = rows(2);
    for call in &mut page.results {
        call.prompt_tokens = Some(i64::MAX as u64);
    }
    let calls = observe(page).unwrap();
    assert_eq!(
        serde_json::to_value(&calls[0]).unwrap()["input"],
        "9223372036854775807"
    );
    assert_eq!(observed_tokens(&calls), None);
}
