use super::*;

record!(Binding {
    task: TaskId,
    run: RunId
});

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
    pub purpose: Option<String>,
    pub space: SpaceId,
    pub tab: TabId,
    pub tab_revision: Revision,
    pub target: Target,
    pub parked: bool,
    pub ended: bool,
}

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
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ProcessTree {
    pub status: Status,
    pub processes: Vec<ProcessInfo>,
    pub incomplete: bool,
}
