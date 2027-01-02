//! Untrusted OSC 7501 records. Neither a program identity nor a request.
use super::*;

pub const REPORT_LIMIT: usize = 64;

/// Volatile, caller-submitted evidence. Neither the display label nor the
/// opaque session claim can carry launch instructions or delivery rights.
pub const REPORTER_LIMIT: usize = 16;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ReporterStatus {
    pub app: String,
    pub state: ReportedState,
    pub kind: Option<ReportedNeed>,
    pub progress: Option<u8>,
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ReportedSession {
    pub adapter: String,
    pub session_id: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "snake_case")]
pub enum ReporterChange {
    Status(ReporterStatus),
    Session(ReportedSession),
    Release {},
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ReporterUpdate {
    pub target: Target,
    /// Compare with the last owner sequence, including implicit releases.
    pub after: Revision,
    /// Absent only to begin a new source on a vacant run.
    pub source: Option<Revision>,
    pub change: ReporterChange,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ReporterRelease {
    Explicit,
    Prompt,
    Foreground,
    Ended,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ReporterEvent {
    pub source: Revision,
    pub sequence: Revision,
    pub group: i32,
    pub age_ms: u64,
    pub change: ReporterChange,
    pub reason: Option<ReporterRelease>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ActiveReporter {
    pub source: Revision,
    pub group: i32,
    pub status: Option<ReporterStatus>,
    pub session: Option<ReportedSession>,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ReporterHistory {
    pub target: Target,
    pub sequence: Revision,
    pub foreground: Option<i32>,
    pub active: Option<ActiveReporter>,
    pub evicted: bool,
    pub events: Vec<ReporterEvent>,
}

/// Observed root transitions, not a native session ledger. A boundary
/// releases the previous claim without manufacturing a final outcome.
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ReportChange {
    Idle,
    Working,
    Blocked,
    Done,
    Error,
    Clear,
    Prompt,
    Ended,
    Foreground,
    AppChanged,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ReportStep {
    pub sequence: Revision,
    /// Sequence of the first active report in this local episode, if known.
    pub turn: Option<Revision>,
    pub change: ReportChange,
    pub kind: Option<ReportedNeed>,
    pub progress: Option<u8>,
    pub age_ms: u64,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ReportTimeline {
    pub target: Target,
    pub frame: Revision,
    pub exit: Option<i32>,
    pub eof: bool,
    pub evicted: bool,
    /// Newest first. Never include record IDs, app names, titles or messages.
    pub steps: Vec<ReportStep>,
}

/// Retained OSC 7501 claims, not verified work state. No record identifiers,
/// free text or request details leave the terminal owner on this path.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct BlockedReports {
    pub target: Target,
    pub frame: Revision,
    pub count: usize,
    pub newest_age_ms: Option<u64>,
    pub evicted: bool,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ReportedState {
    Idle,
    Working,
    Done,
    Blocked,
    Error,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ReportedNeed {
    Permission,
    Question,
    Auth,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ProgramReport {
    /// Empty is the root. Paths are local to this terminal only.
    pub id: String,
    pub state: ReportedState,
    pub kind: Option<ReportedNeed>,
    pub progress: Option<u8>,
    pub app: Option<String>,
    pub inherited_from: Option<String>,
    pub title: String,
    pub message: String,
    pub age_ms: u64,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ProgramReports {
    pub target: Target,
    pub frame: Revision,
    pub exit: Option<i32>,
    pub eof: bool,
    /// Newest first. No records means unknown, not idle.
    pub osc7501: Vec<ProgramReport>,
    /// At least one record was displaced since the last full clear.
    pub evicted: bool,
}
