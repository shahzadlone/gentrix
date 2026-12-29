use super::*;

identity!(TabId, SpaceId, ReviewId);

#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Space {
    pub id: SpaceId,
    pub name: String,
}

record!(CreatedSpace {
    instance: Instance,
    space: SpaceId,
    revision: Revision
});

#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Member {
    pub status: Status,
    pub executable: Option<String>,
}

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum StopState {
    Exited,
    Requested,
    Blocked,
    Unknown,
}
record!(Stop {
    pane: PaneId,
    state: StopState
});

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
#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Branch {
    pub anchor: PaneId,
    pub side: Side,
    pub target: Target,
    /// Stable within a tab, independent of which occupant is on either side.
    /// Original append-only trees use the implicit split ordinal plus two.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub fork: Option<Revision>,
}

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "snake_case")]
pub enum Arrangement {
    Rotate,
    Swap {
        first: PaneId,
        second: PaneId,
    },
    Place {
        pane: PaneId,
        anchor: PaneId,
        side: Side,
    },
}

// Deadlines are CLOCK_BOOTTIME milliseconds in the enclosing keeper boot.
record!(Hold {
    operation: OperationId,
    accepted_ms: Revision,
    seconds: Option<u32>,
    deadline_ms: Option<Revision>
});

impl Hold {
    /// The suspend-aware deadline is a review threshold, not authority to signal.
    pub fn needs_review(self, now_ms: Revision) -> bool {
        self.deadline_ms.is_some_and(|due| now_ms >= due)
    }
}

// A durable reservation without a published receipt is not evidence of
// dispatch or non-dispatch. No arguments, fingerprints or grants leave here.
record!(PendingOperation {
    operation: OperationId,
    instance: Instance,
    same_keeper: bool,
});

record!(Journal {
    capacity: usize,
    ordinary_remaining: usize,
    end_remaining: usize,
    recover_remaining: usize,
});

#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Tab {
    pub id: TabId,
    /// Only non-Home membership is explicit, including in v1 checkpoints.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub space: Option<SpaceId>,
    pub revision: Revision,
    pub root: Target,
    /// Each branch replaces one leaf with a pair of children in insertion order.
    pub splits: Vec<Branch>,
    pub hold: Option<Hold>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub end: Option<OperationId>,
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
    /// Additional spaces, in creation order. `space` is always Home.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub spaces: Vec<Space>,
    pub revision: Revision,
    pub tabs: Vec<Tab>,
    /// Pre-addressing checkpoints contain no bindings and remain evidence only.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub tasks: Vec<Binding>,
}

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "snake_case")]
pub enum Change {
    Arrange(Arrangement),
    Park {
        seconds: Option<u32>,
    },
    Recover {
        hold: OperationId,
    },
    End {
        hold: OperationId,
        review: ReviewId,
    },
    Move {
        source: SpaceId,
        destination: SpaceId,
        layout: Revision,
    },
}
// Every member is reviewed at a specific revision. One move preserves the
// request order in its receipt, but never rewrites a viewer's private order.
record!(TabVersion {
    tab: TabId,
    revision: Revision,
});

pub const MAX_TAB_SET: usize = 128;

#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ParkTabs {
    pub operation: OperationId,
    pub instance: Instance,
    pub source: SpaceId,
    pub layout: Revision,
    pub seconds: Option<u32>,
    pub tabs: Vec<TabVersion>,
}

// One operation and acceptance time. A recovery or end always names a
// single tab, its own revision and this hold, never just the shared ID.
#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ParkedTabs {
    pub instance: Instance,
    pub source: SpaceId,
    pub layout: Revision,
    pub hold: Hold,
    pub tabs: Vec<TabVersion>,
}

pub fn validate_tab_set(tabs: &[TabVersion]) -> Result<(), Refusal> {
    if !(2..=MAX_TAB_SET).contains(&tabs.len()) {
        return Err(Refusal::Invalid);
    }
    let mut seen = std::collections::BTreeSet::new();
    if tabs
        .iter()
        .any(|t| t.revision.0 == 0 || !seen.insert(t.tab))
    {
        return Err(Refusal::Invalid);
    }
    Ok(())
}

#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct MoveTabs {
    pub operation: OperationId,
    pub instance: Instance,
    pub source: SpaceId,
    pub destination: SpaceId,
    pub layout: Revision,
    pub tabs: Vec<TabVersion>,
}

#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct MovedTabs {
    pub instance: Instance,
    pub source: SpaceId,
    pub destination: SpaceId,
    pub layout: Revision,
    pub tabs: Vec<TabVersion>,
}

record!(Edit {
    operation: OperationId,
    instance: Instance,
    tab: TabId,
    expected: Revision,
    change: Change
});
#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Changed {
    pub instance: Instance,
    pub tab: TabId,
    pub revision: Revision,
    pub hold: Option<Hold>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub destination: Option<SpaceId>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub stops: Vec<Stop>,
}

/// Read-only evidence. Stored layout never confers live execution authority.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct SavedLayout {
    pub serial: Revision,
    pub saved_unix_ms: Revision,
    pub fallback: bool,
    pub layout: Layout,
}
