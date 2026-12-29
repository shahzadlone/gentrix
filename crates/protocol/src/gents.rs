//! References to existing local Gents sessions. No tokens, delivery grant,
//! provider credentials, implicit session creation or terminal binding.
use super::*;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsScope {
    pub installation: String,
    pub node_did: String,
    pub agent_did: String,
    pub requester_did: String,
    pub session_id: String,
    pub created_at: String,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum AgentReadiness {
    Ready,
    Unavailable,
    Off,
    Unknown,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsSession {
    pub scope: GentsScope,
    pub state: String,
    pub request_count: Revision,
    pub agent: AgentReadiness,
    pub latest_request: Option<String>,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsView {
    pub installation: String,
    pub node_did: String,
    pub readiness: String,
    pub exact: bool,
    pub sessions: Vec<GentsSession>,
}

/// A physical request is not a user turn, queue position or approval.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsRequest {
    pub request_id: String,
    pub created_at: String,
    pub admission: String,
    pub origin: Option<String>,
    pub lifecycle: String,
    pub claimed_at: Option<String>,
    pub retries: Option<Revision>,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsHistory {
    pub scope: GentsScope,
    pub session_count: Revision,
    pub limited: bool,
    pub requests: Vec<GentsRequest>,
}

pub const GENTS_REQUEST_LIMIT: u8 = 64;

/// Physical order from the issuer. Groups are contiguous and snapshot-local;
/// they are neither edit authorizations nor stable identities.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsQueueEntry {
    pub document_id: String,
    pub request_id: String,
    pub created_at: String,
    pub group: Option<u8>,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsQueue {
    pub scope: GentsScope,
    pub entries: Vec<GentsQueueEntry>,
}

/// Reading content requires a separate capability and an exact physical request.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsMessageKey {
    pub scope: GentsScope,
    pub request_id: String,
    pub created_at: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub document_id: Option<String>,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsMessage {
    pub key: GentsMessageKey,
    pub lifecycle: String,
    pub content: String,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum GentsIssue {
    NotConfigured,
    UnsupportedBuild,
    HomeUnavailable,
    RuntimeUnavailable,
    SessionUnavailable,
    RequestUnavailable,
    QueueChanged,
    IdentityChanged,
    InvalidResponse,
    TimedOut,
    Limit,
    Busy,
}
