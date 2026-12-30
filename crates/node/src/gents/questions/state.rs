//! A reply submission is not a resolution. Read the authoritative mailbox
//! record and, only for acted items, follow its winning physical document.
use super::*;
use serde_json::json;

pub(in crate::gents) fn valid_pin(pin: &GentsQuestionPin) -> bool {
    let item = &pin.item;
    identifier(&item.document_id)
        && identifier(&item.request_id)
        && identifier(&item.created_at)
        && identifier(&item.updated_at)
        && item.deadline_at.as_deref().is_none_or(identifier)
        && pin.source_hash.strip_prefix("sha256:").is_some_and(|hex| {
            hex.len() == 64
                && hex
                    .bytes()
                    .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
        })
}

#[derive(Deserialize)]
struct Single<T> {
    collection: String,
    returned_count: usize,
    truncated: bool,
    results: Vec<T>,
}

fn one<T: serde::de::DeserializeOwned>(
    reader: &Reader,
    collection: &str,
    filter: &str,
    fields: &[&str],
) -> Result<T, GentsIssue> {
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
        filter,
        "--limit",
        "2",
    ];
    for field in fields {
        args.extend(["--field", field]);
    }
    let mut page: Single<T> = reader.query(&args, RuntimeUnavailable)?;
    if page.truncated
        || page.collection != collection
        || page.results.len() != page.returned_count
        || page.returned_count > 1
    {
        return Err(InvalidResponse);
    }
    page.results.pop().ok_or(QuestionChanged)
}

#[derive(Deserialize)]
struct Mailbox {
    #[serde(flatten)]
    question: Private,
    resolved_at: Option<String>,
    resolved_doc_id: Option<String>,
}

#[derive(Debug, PartialEq, Eq)]
enum Resolution {
    Open,
    Dismissed(String),
    Acted(String, String),
}

impl Mailbox {
    fn resolve(self, pin: &GentsQuestionPin) -> Result<Resolution, GentsIssue> {
        let Private {
            row,
            title,
            summary,
            payload,
        } = self.question;
        let status = match (row.status.as_str(), self.resolved_at, self.resolved_doc_id) {
            ("open", None, None) if row.updated_at == pin.item.updated_at => Resolution::Open,
            ("dismissed", Some(at), None) if identifier(&at) && row.updated_at == at => {
                Resolution::Dismissed(at)
            }
            ("acted", Some(at), Some(doc))
                if identifier(&at) && identifier(&doc) && row.updated_at == at =>
            {
                Resolution::Acted(at, doc)
            }
            _ => return Err(QuestionChanged),
        };
        let item = row.route(&pin.scope)?;
        if item.document_id != pin.item.document_id
            || item.request_id != pin.item.request_id
            || item.created_at != pin.item.created_at
            || item.deadline_at != pin.item.deadline_at
            || source_hash(&title, &summary, &payload, &item.request_id)? != pin.source_hash
        {
            return Err(QuestionChanged);
        }
        Ok(status)
    }
}

fn resolution(reader: &Reader, pin: &GentsQuestionPin) -> Result<Resolution, GentsIssue> {
    let scope = &pin.scope;
    // Push the full route and physical key down. Never fetch a different
    // session's private payload in order to discover it was out of scope.
    let filter = json!({
        "_docID":{"_eq":pin.item.document_id}, "request_id":{"_eq":pin.item.request_id},
        "node_did":{"_eq":scope.node_did}, "target_node_did":{"_eq":scope.node_did},
        "target_agent_did":{"_eq":scope.agent_did}, "requester_did":{"_eq":scope.requester_did},
        "session_id":{"_eq":scope.session_id}, "source_kind":{"_eq":"agent"},
        "kind":{"_eq":"ask"}, "action":{"_eq":"start_request"},
    })
    .to_string();
    one::<Mailbox>(
        reader,
        "MailboxItem",
        &filter,
        &[
            "_docID",
            "node_did",
            "requester_did",
            "target_node_did",
            "target_agent_did",
            "session_id",
            "source_kind",
            "kind",
            "action",
            "status",
            "request_id",
            "created_at",
            "updated_at",
            "deadline_at",
            "title",
            "summary",
            "payload",
            "resolved_at",
            "resolved_doc_id",
        ],
    )?
    .resolve(pin)
}

#[derive(Deserialize)]
struct Winner {
    #[serde(rename = "_docID")]
    document_id: String,
    node_did: String,
    agent_did: String,
    requester_did: String,
    session_id: String,
    caused_by_source_doc_id: String,
    execution_origin: String,
    request_id: String,
    created_at: String,
    lifecycle_state: String,
}

impl Winner {
    fn verify(
        self,
        pin: &GentsQuestionPin,
        doc: &str,
        resolved_at: String,
    ) -> Result<GentsQuestionObservation, GentsIssue> {
        if self.document_id != doc
            || self.node_did != pin.scope.node_did
            || self.agent_did != pin.scope.agent_did
            || self.requester_did != pin.scope.requester_did
            || self.session_id != pin.scope.session_id
            || self.caused_by_source_doc_id != pin.item.document_id
            || self.execution_origin != "interactive"
            || self.request_id == pin.item.request_id
        {
            return Err(QuestionChanged);
        }
        if !identifier(&self.request_id)
            || !identifier(&self.created_at)
            || !identifier(&self.lifecycle_state)
        {
            return Err(InvalidResponse);
        }
        Ok(GentsQuestionObservation::Acted {
            resolved_at,
            document_id: self.document_id,
            request_id: self.request_id,
            created_at: self.created_at,
            lifecycle: self.lifecycle_state,
        })
    }
}

pub(in crate::gents) fn state(
    reader: &Reader,
    pin: GentsQuestionPin,
) -> Result<GentsQuestionState, GentsIssue> {
    let observation = match resolution(reader, &pin)? {
        Resolution::Open => GentsQuestionObservation::Open {},
        Resolution::Dismissed(resolved_at) => GentsQuestionObservation::Dismissed { resolved_at },
        Resolution::Acted(at, doc) => {
            let filter = json!({"_docID":{"_eq":doc}, "caused_by_source_doc_id":{"_eq":pin.item.document_id}}).to_string();
            let request: Winner = one(
                reader,
                "AgentRequest",
                &filter,
                &[
                    "_docID",
                    "node_did",
                    "requester_did",
                    "agent_did",
                    "session_id",
                    "caused_by_source_doc_id",
                    "execution_origin",
                    "request_id",
                    "created_at",
                    "lifecycle_state",
                ],
            )?;
            let observation = request.verify(&pin, &doc, at.clone())?;
            if resolution(reader, &pin)? != Resolution::Acted(at, doc) {
                return Err(QuestionChanged);
            }
            observation
        }
    };
    exact(reader, &pin.scope)?;
    reader.recheck()?;
    Ok(GentsQuestionState { pin, observation })
}
