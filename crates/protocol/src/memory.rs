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

record!(MemoryBudget {
    high: Revision,
    max: Revision,
    swap: Revision,
});
impl MemoryBudget {
    pub fn validate(self) -> Result<(), Refusal> {
        if self.high.0 == 0
            || self.high >= self.max
            || [self.high, self.max, self.swap]
                .iter()
                .any(|n| n.0 > i64::MAX as u64 || !n.0.is_multiple_of(1 << 20))
        {
            return Err(Refusal::Invalid);
        }
        Ok(())
    }
}
record!(BuildOrigin {
    run: RunId,
    build: OperationId,
    device: Revision,
    inode: Revision,
    requested: MemoryBudget,
});
record!(BuildAdmission {
    target: Target,
    pid: u32,
    expected: Revision,
    origin: BuildOrigin,
});

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct BuildMemory {
    pub origin: BuildOrigin,
    // Registered scope, not the caller's process tree. Its descendants
    // can keep charging the group after the original command has exited.
    pub groups: Option<Vec<MemoryGroup>>,
}

record!(ManagedPlacement {
    owner_pid: u32,
    owner_device: Revision,
    owner_inode: Revision,
    device: Revision,
    inode: Revision,
    requested: MemoryBudget,
});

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
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub managed: Option<ManagedPlacement>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub builds: Option<Vec<BuildMemory>>,
}

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum PressureSignal {
    Available,
    SwapFree,
    High,
    Max,
    SwapMax,
    SomeStall,
    FullStall,
}

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum PressurePhase {
    Warning,
    Critical,
    Recovering,
    Unknown,
}

record!(PressureReason {
    signal: PressureSignal,
    phase: PressurePhase,
    since_ms: Revision,
    basis_points: Option<u16>,
});

#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct PressureEpisode {
    pub opened_ms: Revision,
    pub critical: bool,
    pub reasons: Vec<PressureReason>,
}

#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct PressureZone {
    pub unknown: Vec<PressureSignal>,
    pub disabled: Vec<PressureSignal>,
    pub episode: Option<PressureEpisode>,
}

#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct GroupPressure {
    pub device: Revision,
    pub inode: Revision,
    pub zone: PressureZone,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct BuildPressure {
    pub origin: BuildOrigin,
    pub groups: Option<Vec<GroupPressure>>,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct PressureReport {
    pub instance: Instance,
    pub target: Option<Target>,
    pub start_ms: Revision,
    pub end_ms: Revision,
    pub stale: bool,
    pub host: PressureZone,
    pub groups: Option<Vec<GroupPressure>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub builds: Option<Vec<BuildPressure>>,
}

// Alerts carry transitions, not fluctuating percentages. A missing group
// denotes the host, not an unresolved task or an implicit selection.
record!(AlertSignal {
    signal: PressureSignal,
    phase: PressurePhase,
    since_ms: Revision,
});

#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct AlertGroup {
    pub device: Revision,
    pub inode: Revision,
    pub keeper: bool,
    pub runs: Vec<RunId>,
    // A build's initiating run is not necessarily in this group. Never
    // turn an origin link into a live member or a stop target.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub builds: Vec<BuildOrigin>,
}

#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct PressureAlert {
    pub group: Option<AlertGroup>,
    pub opened_ms: Revision,
    pub critical: bool,
    pub reasons: Vec<AlertSignal>,
}

// An opt-in sleep inhibitor, never a display or screen-lock setting.
// Active follows one exact live leader, not the tab's next occupant.
#[derive(Debug, Default, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum PowerMode {
    #[default]
    Never,
    Active(Target),
    Continuous,
}

#[derive(Debug, Default, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum PowerReason {
    #[default]
    Default,
    Selected,
    TaskUnavailable,
    InhibitorLost,
}
record!(PowerState {
    revision: Revision,
    mode: PowerMode,
    reason: PowerReason,
});
record!(PowerChange {
    expected: Revision,
    mode: PowerMode,
});

// Volatile per keeper. This is admission for explicit builds only, not a
// queue of commands, a process control or a machine-wide setting.
#[derive(Debug, Default, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct BuildGate {
    pub revision: Revision,
    pub deferred: bool,
}
record!(BuildChange {
    expected: Revision,
    deferred: bool,
});

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct PressureAlerts {
    pub instance: Instance,
    pub revision: Revision,
    pub sampled_ms: Revision,
    pub alerts: Vec<PressureAlert>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub builds: Option<BuildGate>,
}
