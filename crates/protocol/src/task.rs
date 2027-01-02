use super::*;

/// Placement at explicit review. Task and target survive a move. Neither
/// native history nor a working directory is inferred from the other.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct TaskLink<T> {
    pub operation: OperationId,
    pub task: TaskId,
    pub target: Target,
    pub project: Option<ProjectId>,
    pub space: SpaceId,
    pub tab: TabId,
    pub tab_revision: Revision,
    pub entry: T,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct RecoveryFolder {
    pub path: String,
    pub identity: DirectoryIdentity,
    pub machine: String,
    pub filesystem: String,
    pub checkout: Option<String>,
}

pub type FolderLink = TaskLink<RecoveryFolder>;

/// Private launch evidence for this exact run, not current filesystem state.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct ScratchFolder {
    pub operation: OperationId,
    pub starting: String,
    pub directory: DirectoryIdentity,
}

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Binding {
    pub task: TaskId,
    pub run: RunId,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub project: Option<ProjectId>,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "snake_case")]
pub enum Selector {
    Pane(PaneId),
    Task(TaskId),
    Purpose(String),
}

pub fn validate_purpose(label: &str) -> Result<(), Refusal> {
    if label.is_empty()
        || label.len() > 256
        || label.trim() != label
        || label.chars().any(char::is_control)
    {
        return Err(Refusal::Invalid);
    }
    Ok(())
}

/// A routing answer, never a grant. Only the exact current target is used in
/// later commands, even if a second task acquires the same label.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Location {
    pub task: TaskId,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub project: Option<ProjectId>,
    pub purpose: Option<String>,
    pub space: SpaceId,
    pub tab: TabId,
    pub tab_revision: Revision,
    pub target: Target,
    pub parked: bool,
    pub ended: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub closed: Option<OperationId>,
}

// Native Linux units keep counters exact. The interval is CLOCK_BOOTTIME
// on the target boot; a tree walk is not an atomic system-wide snapshot.
record!(ResourceSample {
    start_ms: Revision,
    end_ms: Revision,
    ticks_per_second: u32,
    page_bytes: u32,
});
record!(ProcessUsage {
    user_ticks: Revision,
    system_ticks: Revision,
    resident_pages: Revision,
});

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ProcessInfo {
    pub pid: u32,
    pub parent: u32,
    pub group: i32,
    pub session: i32,
    pub started_ticks: Revision,
    pub executable: Option<String>,
    pub state: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub usage: Option<ProcessUsage>,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ProcessTree {
    pub status: Status,
    pub processes: Vec<ProcessInfo>,
    pub incomplete: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub sample: Option<ResourceSample>,
}
