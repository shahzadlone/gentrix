use super::*;

// Linux reports PSI averages in hundredths of a percent, totals in µs.
record!(Stall {
    avg10_basis_points: u16,
    total_us: Revision,
});
record!(MemoryStalls {
    some: Option<Stall>,
    full: Option<Stall>,
});
record!(HostMemory {
    total_bytes: Option<Revision>,
    available_bytes: Option<Revision>,
    swap_total_bytes: Option<Revision>,
    swap_free_bytes: Option<Revision>,
    stalls: MemoryStalls,
});

// None is unreadable/not exposed, not the kernel's explicit "max".
#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub enum MemoryLimit {
    Max,
    Bytes(Revision),
}
record!(MemoryGroup {
    device: Revision,
    inode: Revision,
    current_bytes: Option<Revision>,
    high: Option<MemoryLimit>,
    max: Option<MemoryLimit>,
    swap_current_bytes: Option<Revision>,
    swap_max: Option<MemoryLimit>,
    stalls: MemoryStalls,
    high_events: Option<Revision>,
    oom_events: Option<Revision>,
    oom_kills: Option<Revision>,
});

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct MemoryScope {
    pub keeper_in_leaf: bool,
    // Leaf first. Each limit applies to the usage at its own level, which
    // may include other workloads. Never sum the overlapping observations.
    pub groups: Vec<MemoryGroup>,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct MemorySample {
    pub instance: Instance,
    pub target: Option<Target>,
    pub leader_exited: Option<bool>,
    pub start_ms: Revision,
    pub end_ms: Revision,
    pub host: HostMemory,
    pub scope: Option<MemoryScope>,
}
