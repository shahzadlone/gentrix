//! Keeper-lifetime cursors. Neither a subscription nor an event is a grant
//! or a durable receipt; client projections must restart after a gap.
use super::*;

record!(EventCursor {
    keeper: KeeperId,
    tab: Option<TabId>,
    sequence: Revision
});
// An observation about one cgroup lifetime, not proof of who killed a
// particular PID. The containing target supplies the boot and run.
#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ScopeOom {
    pub invocation: InvocationId,
    pub device: Revision,
    pub inode: Revision,
    pub since_ms: Revision,
    pub observed_ms: Revision,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub kills: Option<Revision>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub oomd: Option<OomdReport>,
}

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum OomdReason {
    MemoryPressure,
    MemoryUsed,
}
record!(OomdReport {
    received_ms: Revision,
    reason: OomdReason
});

impl ScopeOom {
    pub fn valid(&self) -> bool {
        self.since_ms <= self.observed_ms
            && (self.kills.is_some() || self.oomd.is_some())
            && self.kills != Some(Revision(0))
            && self
                .oomd
                .is_none_or(|r| r.recent(self.since_ms, self.observed_ms))
    }
}

impl OomdReport {
    // The broadcast has no timestamp of its own. Associate only a receipt
    // in the pinned lifetime and immediately before the loss observation.
    pub fn recent(self, start: Revision, end: Revision) -> bool {
        (start..=end).contains(&self.received_ms) && end.0 - self.received_ms.0 <= 5000
    }
}

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct OwnerLoss {
    pub last_contact_ms: Option<Revision>,
    pub observed_ms: Option<Revision>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub owner_oom: Option<ScopeOom>,
}

/// Exit and EOF are positive observations, never inferred from owner loss.
#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Program {
    pub target: Target,
    pub size: Size,
    pub exit: Option<i32>,
    pub eof: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub owner_loss: Option<OwnerLoss>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub workload_oom: Option<ScopeOom>,
}

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "snake_case")]
pub enum Activity {
    Transferred {
        operation: OperationId,
        pane: PaneId,
        source: TabVersion,
        destination: TabVersion,
        retired: bool,
    },
    Rearranged {
        operation: OperationId,
        revision: Revision,
    },
    Promoted {
        operation: OperationId,
        revision: Revision,
    },
    SpaceCreated {
        operation: OperationId,
        space: SpaceId,
    },
    SpaceRenamed {
        operation: OperationId,
        space: SpaceId,
        revision: Revision,
    },
    Moved {
        operation: OperationId,
        revision: Revision,
        source: SpaceId,
        destination: SpaceId,
    },
    Opened {
        operation: OperationId,
        revision: Revision,
        task: TaskId,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        space: Option<SpaceId>,
        split: Option<(PaneId, Side)>,
        program: Program,
    },
    Changed {
        operation: OperationId,
        revision: Revision,
        hold: Option<Hold>,
        ended: bool,
    },
    /// The original hold reached its review threshold. No edit or exit.
    #[serde(rename_all = "camelCase")]
    ReviewDue {
        operation: OperationId,
        revision: Revision,
        deadline_ms: Revision,
        observed_ms: Revision,
    },
    Closed {
        operation: OperationId,
        revision: Revision,
        pane: PaneId,
    },
    Emergency {
        review: ReviewId,
        stop: Stop,
    },
    Signal {
        operation: OperationId,
        revision: Revision,
        stop: Stop,
    },
    Program(Program),
}
record!(Event {
    sequence: Revision,
    tab: Option<TabId>,
    activity: Activity
});

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Observation {
    pub cursor: EventCursor,
    pub layout: Layout,
    pub programs: Vec<Program>,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Method {
    pub capability: String,
    pub usage: String,
    pub effect: String,
    pub result: String,
    pub blocked: bool,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Description {
    pub version: u16,
    pub instance: Instance,
    pub limits: Limits,
    pub storage_fault: Option<StorageFault>,
    pub methods: Vec<Method>,
}
