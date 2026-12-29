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

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum GentsIssue {
    NotConfigured,
    UnsupportedBuild,
    HomeUnavailable,
    RuntimeUnavailable,
    SessionUnavailable,
    IdentityChanged,
    InvalidResponse,
    TimedOut,
    Limit,
    Busy,
}
