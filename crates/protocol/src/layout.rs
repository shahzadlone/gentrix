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

record!(RenamedSpace {
    operation: OperationId,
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

// A missing tab denotes a temporary shell, never a wildcard. A parked
// target must name the hold. No layout change or journal slot is implied.
record!(EmergencyTarget {
    target: Target,
    tab: Option<TabVersion>,
    hold: Option<OperationId>
});
record!(EmergencyReceipt {
    scope: EmergencyTarget,
    review: ReviewId,
    state: StopState,
    durable: bool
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
    PlaceGroup {
        pane: PaneId,
        fork: Revision,
        side: Side,
    },
}

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ArrangementDirection {
    Undo,
    Redo,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ArrangementReview {
    // Never serialize two full 128-pane trees into one control frame. The
    // caller already names the exact tab revision used for the before image.
    pub after: Tab,
    pub source: OperationId,
    pub direction: ArrangementDirection,
    pub undo_depth: usize,
    pub redo_depth: usize,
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
    /// Replay in vector order, not by fork ID. A new parent precedes its children.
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
    /// Successful name edits advance the desk, never an individual tab.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub renames: Option<Revision>,
    pub revision: Revision,
    pub tabs: Vec<Tab>,
    /// Present after the first cross-tab transfer, even before a retirement.
    /// Empty layouts that were merged away cannot donate their ID or lose
    /// their revision contribution to the keeper's monotonic desk counter.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub retired: Option<Vec<TabVersion>>,
    /// Original placement at the instant a finished split was removed.
    /// The target and its task binding stay reserved for this keeper's lifetime.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub closed: Vec<ClosedPane>,
    /// Pre-addressing checkpoints contain no bindings and remain evidence only.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub tasks: Vec<Binding>,
}

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "snake_case")]
pub enum Change {
    Arrange(Arrangement),
    RestoreArrangement {
        direction: ArrangementDirection,
        source: OperationId,
    },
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
    Stop {
        pane: PaneId,
        review: ReviewId,
    },
    Close {
        pane: PaneId,
        review: ReviewId,
    },
    Move {
        source: SpaceId,
        destination: SpaceId,
        layout: Revision,
    },
}

record!(ClosedPane {
    target: Target,
    space: SpaceId,
    tab: TabId,
    revision: Revision,
    operation: OperationId,
    exit: i32
});

// A review is valid for exactly one effect, even on the same target.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum ReviewScope {
    Parked(OperationId),
    Job(PaneId),
    Finished(PaneId),
}

impl ReviewScope {
    pub fn capability(self) -> &'static str {
        match self {
            Self::Parked(_) => "tab.end",
            Self::Job(_) => "run.stop",
            Self::Finished(_) => "pane.close",
        }
    }

    pub fn request(self, tab: TabId, expected: Revision) -> Action {
        match self {
            Self::Parked(hold) => Action::ReviewEnd {
                tab,
                expected,
                hold,
            },
            Self::Job(pane) => Action::ReviewStop {
                tab,
                expected,
                pane,
            },
            Self::Finished(pane) => Action::ReviewClose {
                tab,
                expected,
                pane,
            },
        }
    }

    pub fn confirmed(self, review: ReviewId) -> Change {
        match self {
            Self::Parked(hold) => Change::End { hold, review },
            Self::Job(pane) => Change::Stop { pane, review },
            Self::Finished(pane) => Change::Close { pane, review },
        }
    }

    pub fn applicable(self, tab: &Tab) -> bool {
        tab.end.is_none()
            && match self {
                Self::Parked(hold) => tab.hold.is_some_and(|h| h.operation == hold),
                Self::Job(pane) | Self::Finished(pane) => {
                    tab.hold.is_none()
                        && (!matches!(self, Self::Finished(_)) || !tab.splits.is_empty())
                        && tab.targets().any(|t| t.pane == pane)
                }
            }
    }

    pub fn targets(self, tab: &Tab) -> impl Iterator<Item = Target> + '_ {
        tab.targets().filter(move |t| match self {
            Self::Parked(_) => true,
            Self::Job(pane) | Self::Finished(pane) => t.pane == pane,
        })
    }
}

// Every member is reviewed at a specific revision. One move preserves the
// request order in its receipt, but never rewrites a viewer's private order.
record!(TabVersion {
    tab: TabId,
    revision: Revision,
});

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "snake_case")]
pub enum PaneDestination {
    New {
        tab: TabId,
    },
    Beside {
        tab: TabVersion,
        anchor: PaneId,
        side: Side,
    },
}

impl PaneDestination {
    pub fn id(self) -> TabId {
        match self {
            Self::New { tab } => tab,
            Self::Beside { tab, .. } => tab.tab,
        }
    }
}

record!(TransferPane {
    operation: OperationId,
    instance: Instance,
    layout: Revision,
    source: TabVersion,
    pane: PaneId,
    retire: bool,
    destination: PaneDestination,
});

record!(TransferredPane {
    request: TransferPane,
    layout: Revision,
    source: TabVersion,
    destination: TabVersion,
});

impl TransferPane {
    /// The receipt is derivable from the pinned intent alone, even if both
    /// tabs have since disappeared. Live membership is checked at commit.
    pub fn receipt(self) -> Result<TransferredPane, Refusal> {
        if self.source.tab == self.destination.id()
            || self.source.revision.0 == 0
            || self.layout.0 == 0
        {
            return Err(Refusal::Invalid);
        }
        let revision = match self.destination {
            PaneDestination::New { .. } if self.retire => return Err(Refusal::Invalid),
            PaneDestination::New { .. } => Revision(1),
            PaneDestination::Beside { tab, anchor, .. } => {
                if anchor == self.pane || tab.revision.0 == 0 {
                    return Err(Refusal::Invalid);
                }
                tab.revision.next()?
            }
        };
        Ok(TransferredPane {
            request: self,
            layout: self.layout.next()?.next()?,
            source: TabVersion {
                tab: self.source.tab,
                revision: self.source.revision.next()?,
            },
            destination: TabVersion {
                tab: self.destination.id(),
                revision,
            },
        })
    }
}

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
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub closed: Option<PaneId>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub stops: Vec<Stop>,
}

// Listing older keepers does not read their project or conversation links.
record!(EarlierLayout {
    instance: Instance,
    serial: Revision,
    saved_unix_ms: Revision,
    fallback: bool,
    spaces: u16,
    tabs: u16,
    panes: u16,
});

/// Exact target identity, never a prefix, label or position in a tab.
#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "snake_case")]
pub enum RecoveryTarget {
    Pane(PaneId),
    Run(RunId),
}

impl RecoveryTarget {
    pub fn matches(self, target: Target) -> bool {
        match self {
            Self::Pane(id) => id == target.pane,
            Self::Run(id) => id == target.run,
        }
    }
}

record!(InterruptedKey {
    task: TaskId,
    target: Target,
    serial: Revision,
});

// A recorded End is a request, not an exit observation. Only removal
// requires a drained terminal and carries a verified leader result.
#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "snake_case")]
pub enum InterruptedPlacement {
    Open,
    Parked(OperationId),
    Ended(OperationId),
    Removed { operation: OperationId, exit: i32 },
}

/// Later evidence never changes the dated layout, its revision or its
/// original placement. Older removal receipts did not retain the exit code.
#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "snake_case")]
pub enum LaterEffect {
    Ended,
    Removed { exit: Option<i32> },
    Signal(StopState),
    Unresolved,
}
record!(LaterDecision {
    target: Target,
    operation: OperationId,
    effect: LaterEffect,
});

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ObservedExit {
    pub target: Target,
    pub code: i32,
    pub drained: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub workload_oom: Option<ScopeOom>,
}

record!(ObservedLoss {
    target: Target,
    drained: bool,
    owner_loss: OwnerLoss,
});

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ReferenceState {
    Recorded,
    Missing,
    Mismatch,
}
record!(RecoveryReferences {
    gents: ReferenceState,
    folder: ReferenceState
});

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct InterruptedEvidence {
    pub key: InterruptedKey,
    pub saved_unix_ms: Revision,
    pub fallback: bool,
    pub placement: InterruptedPlacement,
    pub project: Option<ProjectId>,
    pub launch_operation: Option<OperationId>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub later: Option<LaterDecision>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub observed_exit: Option<ObservedExit>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub observed_loss: Option<ObservedLoss>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub references: Option<RecoveryReferences>,
}

/// Read-only evidence. Stored layout never confers live execution authority.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct SavedLayout {
    pub serial: Revision,
    pub saved_unix_ms: Revision,
    pub fallback: bool,
    pub layout: Layout,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub later: Vec<LaterDecision>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub observed_exits: Vec<ObservedExit>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub observed_losses: Vec<ObservedLoss>,
}
