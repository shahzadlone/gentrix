//! References to existing local Gents sessions. No tokens, delivery grant,
//! provider credentials, implicit session creation or terminal binding.
use super::*;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq, PartialOrd, Ord)]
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

/// Node-local prerequisites only. No process was started, and neither an
/// executable file nor a private home attests that an account is signed in.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsAdapter {
    pub build: String,
    pub sha256: String,
    pub installation: String,
    pub executable: Option<String>,
    pub execute_access: Option<bool>,
    pub queue_edits_enabled: bool,
    pub observed_unix_ms: Revision,
}

/// Only this explicit check discloses the runtime directory. A snapshot
/// authorizes neither a launch nor delivery to the historical requester.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsContinuation {
    pub adapter: GentsAdapter,
    pub binary_id: String,
    pub home: String,
    pub session: GentsSession,
    pub readiness: String,
}

/// Status from the pinned local runtime, independent of the session inventory.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsRuntime {
    pub installation: String,
    pub node_did: String,
    pub readiness: String,
    pub runnable_agent_count: Option<u32>,
    pub observed_unix_ms: Revision,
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
    #[serde(skip_serializing_if = "Option::is_none")]
    pub update: Option<GentsUpdate>,
}

/// Only negotiated update reads expose a native document and its finish stamp.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsUpdate {
    pub document_id: String,
    pub terminalized_at: Option<String>,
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

/// Lifecycle evidence only. A finished request need not have a reply.
pub fn gents_terminal(lifecycle: &str) -> Option<bool> {
    match lifecycle {
        "completed" | "interrupted" | "superseded" | "dead" | "failed" => Some(true),
        "workspaceBindingPending"
        | "pending"
        | "claimed"
        | "processing"
        | "waitingForBackend"
        | "resumingBackend" => Some(false),
        _ => None,
    }
}

/// Host-wide mailbox metadata, never question text or a session grant.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsInbox {
    pub installation: String,
    pub node_did: String,
    pub session_count: u16,
    pub questions: Vec<GentsRoutedQuestion>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsRoutedQuestion {
    pub scope: GentsScope,
    pub item: GentsQuestionItem,
}

/// The mailbox document and the originating AgentRequest are distinct.
/// All links are user-chosen return points, not current placements or grants.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsOrigin {
    pub question: GentsQuestionItem,
    pub request: GentsMessageKey,
    pub observed_unix_ms: Revision,
    pub links: Vec<GentsOriginTask>,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsOriginTask {
    pub operation: OperationId,
    pub task: TaskId,
    pub target: Target,
    pub space: SpaceId,
    pub tab: TabId,
}

/// Issuer-owned open questions. No content in the metadata capability.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsQuestions {
    pub scope: GentsScope,
    pub questions: Vec<GentsQuestionItem>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsQuestionItem {
    pub document_id: String,
    pub request_id: String,
    pub created_at: String,
    pub updated_at: String,
    pub deadline_at: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsQuestionKey {
    pub scope: GentsScope,
    pub document_id: String,
    pub updated_at: String,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsQuestion {
    pub scope: GentsScope,
    pub item: GentsQuestionItem,
    pub source_hash: String,
    pub title: String,
    pub summary: Option<String>,
    pub question: GentsQuestionBody,
}

/// Pins a previously displayed question without sending any private text.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsQuestionPin {
    pub scope: GentsScope,
    pub item: GentsQuestionItem,
    pub source_hash: String,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsQuestionState {
    pub pin: GentsQuestionPin,
    pub observation: GentsQuestionObservation,
}

/// Acted means the issuer consumed the question, not that the turn finished.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(
    deny_unknown_fields,
    tag = "status",
    rename_all = "snake_case",
    rename_all_fields = "camelCase"
)]
pub enum GentsQuestionObservation {
    Open {},
    Dismissed {
        resolved_at: String,
    },
    Acted {
        resolved_at: String,
        document_id: String,
        request_id: String,
        created_at: String,
        lifecycle: String,
    },
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsQuestionBody {
    pub version: u8,
    pub prompt: String,
    pub options: Vec<GentsOption>,
    pub multi_select: bool,
    pub allow_free_text: bool,
    pub optional: bool,
    pub recommended_order: Option<Vec<String>>,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsOption {
    pub id: String,
    pub label: String,
    pub description: Option<String>,
    pub prompt: Option<String>,
}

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
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub can_reorder: bool,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsReorder {
    pub instance: Instance,
    pub operation: OperationId,
    pub queue: GentsQueue,
    pub source: String,
    pub destination: String,
}

impl GentsReorder {
    // Only the contiguous affected interval gets signed replacements. All
    // other physical IDs still participate in the issuer's compare-and-set.
    pub fn order(&self) -> Result<Vec<&str>, Refusal> {
        let entries = &self.queue.entries;
        if !self.queue.can_reorder {
            return Err(Refusal::Denied);
        }
        if entries.len() > usize::from(GENTS_REQUEST_LIMIT) || self.source == self.destination {
            return Err(Refusal::Invalid);
        }
        let position = |id: &str| {
            entries
                .iter()
                .position(|e| e.document_id == id)
                .ok_or(Refusal::Stale)
        };
        let from = position(&self.source)?;
        let to = position(&self.destination)?;
        let affected = &entries[from.min(to)..=from.max(to)];
        let group = entries[from].group.ok_or(Refusal::Denied)?;
        if group == 0 || affected.iter().any(|e| e.group != Some(group)) {
            return Err(Refusal::Denied);
        }
        let mut result: Vec<_> = affected.iter().map(|e| e.document_id.as_str()).collect();
        if from < to {
            result.rotate_left(1);
        } else {
            result.rotate_right(1);
        }
        Ok(result)
    }
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsReplacement {
    pub request_id: String,
    pub document_id: String,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsReordered {
    pub instance: Instance,
    pub operation: OperationId,
    pub binding: [u8; 32],
    pub command_id: String,
    pub command_digest: String,
    pub replacements: Vec<GentsReplacement>,
}

impl GentsReordered {
    pub fn valid(&self, instance: Instance, operation: OperationId, digest: [u8; 32]) -> bool {
        // Keep even a maximum-length receipt below the 16 KiB journal limit.
        let id = |s: &str| {
            (1..=80).contains(&s.len()) && s.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'-')
        };
        if self.instance != instance
            || self.operation != operation
            || self.binding != digest
            || !id(&self.command_id)
            || !self
                .command_digest
                .strip_prefix("sha256:")
                .is_some_and(|s| {
                    s.len() == 64
                        && s.bytes()
                            .all(|c| c.is_ascii_digit() || matches!(c, b'a'..=b'f'))
                })
            || !(2..=usize::from(GENTS_REQUEST_LIMIT)).contains(&self.replacements.len())
        {
            return false;
        }
        let mut seen = std::collections::HashSet::with_capacity(2 * self.replacements.len());
        self.replacements.iter().all(|r| {
            id(&r.request_id)
                && id(&r.document_id)
                && seen.insert(&r.request_id)
                && seen.insert(&r.document_id)
        })
    }
}

/// A user-selected history reference, not proof that the process created a session.
pub type GentsLink = TaskLink<GentsMessageKey>;

/// Sample of one recorded physical request, not session or task completion.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsProgress {
    pub observed_unix_ms: Revision,
    pub lifecycle: String,
    pub terminal: bool,
    pub terminalized_at: Option<String>,
}

/// Reading content requires a separate capability and an exact physical request.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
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

/// Persisted tool metadata only. An observed row is not execution authority.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsTools {
    pub key: GentsMessageKey,
    pub document_id: String,
    pub observed_unix_ms: Revision,
    pub lifecycle: String,
    pub tools: Vec<GentsTool>,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsTool {
    pub document_id: String,
    pub call_id: String,
    pub name: String,
    pub sequence: Option<Revision>,
    pub status: String,
    pub lifecycle: Option<String>,
    pub await_mode: Option<String>,
    pub failure_class: Option<String>,
    pub started_at: Option<String>,
    pub completed_at: Option<String>,
    pub deadline_at: Option<String>,
}

/// Inference calls scoped to one request document, not a session bill.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsUsage {
    pub key: GentsMessageKey,
    pub document_id: String,
    pub observed_unix_ms: Revision,
    pub lifecycle: String,
    pub calls: Vec<GentsCall>,
    pub observed_tokens: Option<Revision>,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum GentsCoverage {
    Missing,
    Partial,
    Complete,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsCall {
    pub document_id: String,
    pub call_id: String,
    pub kind: String,
    pub state: String,
    pub sequence: Revision,
    pub attempt: Revision,
    pub model: Option<String>,
    pub backend_id: Option<String>,
    pub profile_id: Option<String>,
    pub queued_at: String,
    pub started_at: Option<String>,
    pub ended_at: Option<String>,
    pub coverage: GentsCoverage,
    pub input: Option<Revision>,
    pub output: Option<Revision>,
    pub cache_read: Option<Revision>,
    pub cache_write: Option<Revision>,
    pub reasoning: Option<Revision>,
    pub provider_total: Option<Revision>,
    pub limit_used: Option<Revision>,
    pub limit_tokens: Option<Revision>,
    pub limit_minutes: Option<Revision>,
    pub limit_resets_at: Option<String>,
}

/// A canonical output observation, not an inference from request state.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsReply {
    pub key: GentsMessageKey,
    pub document_id: String,
    pub lifecycle: String,
    pub terminalized_at: Option<String>,
    pub selection: GentsReplySelection,
    pub message: Option<GentsReplyMessage>,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum GentsReplySelection {
    Absent,
    Live,
    Settling,
    Loading,
    Denied,
    Conflicted,
    Invalid,
    Retracted,
    RetainedPartial,
    Published,
    TerminalNoMessage,
    TerminalMessage,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GentsReplyMessage {
    pub sequence: u32,
    pub created_at: String,
    pub recovered: bool,
    pub partial: bool,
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
    QuestionChanged,
    ReplyChanged,
    UsageChanged,
    ToolsChanged,
    IdentityChanged,
    InvalidResponse,
    TimedOut,
    Limit,
    Busy,
}
