//! Keeper-lifetime cursors. Neither a subscription nor an event is a grant
//! or a durable receipt; client projections must restart after a gap.
use super::*;

record!(EventCursor {
    keeper: KeeperId,
    tab: Option<TabId>,
    sequence: Revision
});
record!(Program {
    target: Target,
    size: Size,
    exit: Option<i32>,
    eof: bool
});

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
    SpaceCreated {
        operation: OperationId,
        space: SpaceId,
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
