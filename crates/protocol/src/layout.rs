use super::*;

identity!(TabId, SpaceId);

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Side {
    Left,
    Right,
    Above,
    Below,
}

record!(Placement {
    tab: TabId,
    expected: Revision,
    anchor: Target,
    side: Side
});
record!(Branch {
    anchor: PaneId,
    side: Side,
    target: Target
});

// Deadlines are CLOCK_BOOTTIME milliseconds in the enclosing keeper boot.
record!(Hold {
    operation: OperationId,
    accepted_ms: Revision,
    seconds: Option<u32>,
    deadline_ms: Option<Revision>
});

#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Tab {
    pub id: TabId,
    pub revision: Revision,
    pub root: Target,
    /// Each branch replaces one leaf with a pair of children in insertion order.
    pub splits: Vec<Branch>,
    pub hold: Option<Hold>,
}
impl Tab {
    pub fn targets(&self) -> impl Iterator<Item = Target> + '_ {
        std::iter::once(self.root).chain(self.splits.iter().map(|b| b.target))
    }
}

#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Layout {
    pub instance: Instance,
    pub space: SpaceId,
    pub revision: Revision,
    pub tabs: Vec<Tab>,
}

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "snake_case")]
pub enum Change {
    Park { seconds: Option<u32> },
    Recover { hold: OperationId },
}
record!(Edit {
    operation: OperationId,
    instance: Instance,
    tab: TabId,
    expected: Revision,
    change: Change
});
record!(Changed { instance: Instance, tab: TabId, revision: Revision, hold: Option<Hold> });

/// Read-only evidence. Stored layout never confers live execution authority.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct SavedLayout {
    pub serial: Revision,
    pub saved_unix_ms: Revision,
    pub fallback: bool,
    pub layout: Layout,
}
