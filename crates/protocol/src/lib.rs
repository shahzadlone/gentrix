//! The v1 control vocabulary. No implicit targets and no authority from a label.
#![forbid(unsafe_code)]

mod wire;
use serde::{Deserialize, Deserializer, Serialize, Serializer, de};
use std::{fmt, str::FromStr};
pub use wire::*;

macro_rules! identity {
    ($($name:ident),+) => {$(
        #[derive(Debug, Clone, Copy, Eq, PartialEq, Ord, PartialOrd, Hash)]
        pub struct $name(u128);
        impl $name {
            pub fn new(value: u128) -> Option<Self> { (value != 0).then_some(Self(value)) }
        }
        impl fmt::Display for $name {
            fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result { write!(f, "{:032x}", self.0) }
        }
        impl FromStr for $name {
            type Err = &'static str;
            fn from_str(s: &str) -> Result<Self, Self::Err> {
                if s.len() == 32 && s.bytes().all(|b| b.is_ascii_digit() || matches!(b,b'a'..=b'f'))
                    && let Some(id) = Self::new(u128::from_str_radix(s,16).unwrap()) { return Ok(id); }
                Err(concat!("invalid ",stringify!($name)))
            }
        }
        impl Serialize for $name {
            fn serialize<S: Serializer>(&self, s: S) -> Result<S::Ok,S::Error> { s.collect_str(self) }
        }
        impl<'de> Deserialize<'de> for $name {
            fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self,D::Error> {
                <&str>::deserialize(d)?.parse().map_err(de::Error::custom)
            }
        }
    )+};
}
identity!(
    KeeperId,
    BootId,
    PaneId,
    TaskId,
    ProjectId,
    RunId,
    AttemptId,
    InvocationId,
    ViewId,
    OperationId,
    ConnectionId
);

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, PartialOrd, Ord)]
pub struct Revision(pub u64);
impl Revision {
    pub fn next(self) -> Result<Self, Refusal> {
        self.0.checked_add(1).map(Self).ok_or(Refusal::Exhausted)
    }
}
impl Serialize for Revision {
    fn serialize<S: Serializer>(&self, s: S) -> Result<S::Ok, S::Error> {
        s.collect_str(&self.0)
    }
}
impl<'de> Deserialize<'de> for Revision {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        let text = <&str>::deserialize(d)?;
        if text.starts_with('+') || (text.len() > 1 && text.starts_with('0')) {
            return Err(de::Error::custom("noncanonical counter"));
        }
        text.parse().map(Self).map_err(de::Error::custom)
    }
}

macro_rules! record {
    ($name:ident { $($field:ident: $ty:ty),+ $(,)? }) => {
        #[derive(Serialize, Deserialize, Debug, Clone, Copy, Eq, PartialEq)]
        #[serde(deny_unknown_fields, rename_all = "camelCase")]
        pub struct $name { $(pub $field: $ty),+ }
    };
}
mod events;
mod gents;
mod images;
mod layout;
mod memory;
mod project;
mod reports;
mod task;
mod viewport;
pub use events::*;
pub use gents::*;
pub use images::*;
pub use layout::*;
pub use memory::*;
pub use project::*;
pub use reports::*;
pub use task::*;
pub use viewport::*;
record!(Instance {
    boot: BootId,
    keeper: KeeperId
});
record!(Target {
    instance: Instance,
    pane: PaneId,
    occupant: Revision,
    run: RunId,
    attempt: AttemptId
});
record!(Size {
    cols: u16,
    rows: u16
});
impl Size {
    pub const DEFAULT: Self = Self { cols: 80, rows: 24 };

    /// Linux TIOCSWINSZ carries the total extent in two unsigned shorts.
    /// Zero on both axes denotes an unknown cell size, never a guessed font.
    pub fn pixels(self, cell: Option<CellPixels>) -> Result<(u16, u16), Refusal> {
        let Some(CellPixels { width, height }) = cell else {
            return Ok((0, 0));
        };
        if width == 0 || height == 0 {
            return Err(Refusal::Invalid);
        }
        Ok((
            self.cols.checked_mul(width).ok_or(Refusal::Invalid)?,
            self.rows.checked_mul(height).ok_or(Refusal::Invalid)?,
        ))
    }

    pub fn validate(self) -> Result<Self, Refusal> {
        if self.cols == 0
            || self.rows == 0
            || self.cols > 512
            || self.rows > 256
            || u32::from(self.cols) * u32::from(self.rows) > 48_000
        {
            Err(Refusal::Invalid)
        } else {
            Ok(self)
        }
    }
}
record!(CellPixels {
    width: u16,
    height: u16
});
record!(Grant { owner: Option<ViewId>, generation: Revision });
record!(Grants {
    writer: Grant,
    size: Grant
});
record!(Input {
    target: Target,
    view: ViewId,
    generation: Revision,
    sequence: Revision,
    kind: InputKind,
    length: u32
});

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Refusal {
    Invalid,
    Unsupported,
    Denied,
    Missing,
    Ambiguous,
    Stale,
    Busy,
    Conflict,
    Gap,
    Offline,
    StorageBlocked,
    Unknown,
    Exhausted,
    Cancelled,
    LaunchFailed,
    Exited,
}

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum StorageFault {
    Access,
    Damaged,
    Full,
    Locked,
    Unavailable,
}

/// Where the node first blocked durable work. Deadlines identify an
/// observation limit, not a failed operation, corruption or a broken kit.
#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum StorageStage {
    Runtime,
    Open,
    StartupDeadline,
    Request,
    RequestDeadline,
    Observation,
    WorkerStopped,
}

/// Separate from durable task bindings. Both the name and the allocation
/// receipt disappear with this keeper; neither is a layout or a grant.
pub const MAX_TEMPORARIES: usize = 4;

#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Temporary {
    pub operation: OperationId,
    pub name: String,
    pub target: Target,
}

#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum InputKind {
    Bytes,
    Key,
    Mouse,
    PlainPaste,
    Paste,
    PasteStart,
    PasteMore,
    PasteEnd,
    // Only a complete insertion can request Enter. Staged chunks alone
    // carry no authority to submit, including on disconnect or timeout.
    PlainSubmit,
    PasteSubmit,
    PasteSubmitEnd,
}

/// `terminal.key`: action (press, repeat, release), Shift/Alt/Ctrl mask,
/// big-endian unshifted ASCII or Kitty functional number, then layout text.
/// IME commits and composed text use the original byte path, not this record.
pub struct KeyEvent<'a> {
    pub action: u8,
    pub mods: u8,
    pub code: u16,
    pub text: &'a str,
}
impl<'a> KeyEvent<'a> {
    pub fn parse(bytes: &'a [u8]) -> Result<Self, Refusal> {
        let &[action @ 1..=3, mods @ 0..=7, hi, lo, ref utf8 @ ..] = bytes else {
            return Err(Refusal::Invalid);
        };
        let code = u16::from_be_bytes([hi, lo]);
        if !matches!(code, 9 | 13 | 27 | 127 | 32 | 39 | 44..=57 | 59 | 61 | 91..=93 | 96..=122 |
                     57348..=57357 | 57364..=57388 | 57399..=57416)
            || utf8.len() > 64
            || (action == 3 && !utf8.is_empty())
        {
            return Err(Refusal::Invalid);
        }
        let text = str::from_utf8(utf8).map_err(|_| Refusal::Invalid)?;
        if text.chars().any(char::is_control) {
            return Err(Refusal::Invalid);
        }
        Ok(Self {
            action,
            mods,
            code,
            text,
        })
    }
}

/// `terminal.mouse`: a displayed routing epoch, not a frame number. Output
/// may advance during a drag without changing the recipient or grid.
#[derive(Debug, Clone, Copy)]
pub struct MouseEvent {
    pub epoch: Revision,
    pub action: u8,
    pub button: u8,
    pub mods: u8,
    pub col: u16,
    pub row: u16,
    pub x: u8,
    pub y: u8,
}

impl MouseEvent {
    pub const LEN: usize = 17;

    pub fn parse(bytes: &[u8]) -> Result<Self, Refusal> {
        let &[
            a,
            b,
            c,
            d,
            e,
            f,
            g,
            h,
            action,
            button,
            mods,
            c1,
            c2,
            r1,
            r2,
            x,
            y,
        ] = bytes
        else {
            return Err(Refusal::Invalid);
        };
        let epoch = Revision(u64::from_be_bytes([a, b, c, d, e, f, g, h]));
        // Press includes four wheel directions. Only motion permits no button.
        if epoch.0 == 0
            || mods > 7
            || !matches!((action, button), (1, 1..=7) | (2, 1..=3) | (3, 0..=3))
        {
            return Err(Refusal::Invalid);
        }
        Ok(Self {
            epoch,
            action,
            button,
            mods,
            col: u16::from_be_bytes([c1, c2]),
            row: u16::from_be_bytes([r1, r2]),
            x,
            y,
        })
    }
}

pub const PASTE_MAX: usize = 64 << 10;
record!(InterruptedPaste {
    generation: Revision,
    written: u32,
    total: u32,
    uncertain: bool,
});
record!(PasteState {
    pending: bool,
    interrupted: Option<InterruptedPaste>,
});
record!(InputModes {
    application_cursor: bool,
    bracketed_paste: bool,
    alternate: bool,
    kitty_flags: u8,
});
record!(TerminalControls {
    target: Target,
    size: Size,
    grants: Grants,
    eof: bool,
    paste: PasteState,
    modes: InputModes,
});

/// Bracket framing belongs to the owner. Neither untrusted escape sequences
/// nor raw terminal controls can be smuggled through a clipboard gesture.
pub fn validate_paste(bytes: &[u8], bracketed: bool) -> Result<(), Refusal> {
    if bytes.is_empty() || bytes.len() > if bracketed { PASTE_MAX } else { INPUT_MAX } {
        return Err(Refusal::Invalid);
    }
    let text = str::from_utf8(bytes).map_err(|_| Refusal::Invalid)?;
    if text
        .chars()
        .any(|c| c.is_control() && !(bracketed && matches!(c, '\n' | '\t')))
    {
        return Err(Refusal::Invalid);
    }
    Ok(())
}
#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Right {
    Write,
    Size,
}
#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Resource {
    Terminal,
    Document,
}
impl Resource {
    pub fn supports(self, method: &str) -> bool {
        match method {
            "view.focus" | "view.selection" | "view.location" | "view.read" => true,
            "terminal.input"
            | "terminal.key"
            | "terminal.mouse"
            | "terminal.paste"
            | "terminal.submit"
            | "terminal.controls"
            | "terminal.resize"
            | "terminal.maintain"
            | "terminal.clear_prompt"
            | "run.signal" => self == Self::Terminal,
            _ => false,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Launch {
    pub operation: OperationId,
    pub instance: Instance,
    pub program: String,
    pub args: Vec<String>,
    pub cwd: String,
    pub size: Size,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub cell_pixels: Option<CellPixels>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub purpose: Option<String>,
}
impl Launch {
    pub fn validate(&self) -> Result<(), Refusal> {
        self.size.validate()?;
        self.size.pixels(self.cell_pixels)?;
        if let Some(label) = &self.purpose {
            validate_purpose(label)?;
        }
        if !self.program.starts_with('/')
            || !self.cwd.starts_with('/')
            || self.args.len() > 256
            || self
                .args
                .iter()
                .chain([&self.program, &self.cwd])
                .any(|s| s.contains('\0') || s.len() > 65536)
        {
            return Err(Refusal::Invalid);
        }
        Ok(())
    }
}

/// A reviewed program beside one exact occupant, never a shell allocation.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ProgramSplit {
    pub launch: Launch,
    pub space: SpaceId,
    pub layout: Revision,
    pub directory: DirectoryIdentity,
    pub executable: String,
    pub placement: Placement,
    pub project: Option<Project>,
}

impl ProgramSplit {
    pub fn validate(&self) -> Result<(), Refusal> {
        self.launch.validate()?;
        if self.directory.created_nanos >= 1_000_000_000
            || self.project.as_ref().is_some_and(|project| {
                project.root != self.launch.cwd || project.identity != self.directory
            })
        {
            return Err(Refusal::Invalid);
        }
        Ok(())
    }
}

/// A remembered desktop shell, not a general command replay. The operation
/// and every property of the original allocation are part of its identity.
#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ShellOrigin {
    Initial,
    SpaceStartup,
    Manual,
}

#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Allocation {
    pub launch: Launch,
    pub origin: ShellOrigin,
    pub space: SpaceId,
    pub layout: Revision,
    pub placement: Option<Placement>,
    pub project: Option<Project>,
    /// An explicit desktop folder is not an adoption or a project binding.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub directory: Option<DirectoryIdentity>,
    /// Explicit launch origin, never inferred from a name or the process cwd.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub scratch: Option<OperationId>,
    /// An explicitly reviewed managed shell. Omit on ordinary allocations
    /// to preserve their wire identity and existing operation digests.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub budget: Option<MemoryBudget>,
}

impl Allocation {
    pub fn validate(&self) -> Result<(), Refusal> {
        self.launch.validate()?;
        if let Some(budget) = self.budget {
            if self.origin != ShellOrigin::Manual
                || (self.directory.is_none() && self.project.is_none())
            {
                return Err(Refusal::Invalid);
            }
            budget.validate()?;
        }
        if self.scratch.is_some()
            && (self.directory.is_none()
                || self.origin != ShellOrigin::Manual
                || self.placement.is_some())
        {
            return Err(Refusal::Invalid);
        }
        if !self.launch.args.is_empty()
            || self.launch.purpose.is_some()
            || self.launch.cell_pixels.is_some()
            || self.launch.size != Size::DEFAULT
            || self
                .project
                .as_ref()
                .is_some_and(|p| p.root != self.launch.cwd)
            || (self.origin != ShellOrigin::Manual
                && (self.placement.is_some() || self.project.is_some()))
            || self.directory.is_some_and(|directory| {
                self.project.is_some()
                    || self.origin == ShellOrigin::SpaceStartup
                    || directory.created_nanos >= 1_000_000_000
            })
        {
            return Err(Refusal::Invalid);
        }
        Ok(())
    }
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "snake_case")]
pub struct HistoryRow {
    pub text: String,
    pub wrapped: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub spans: Option<Vec<CellSpan>>,
    /// Omitted on plain reads or when the whole cut cannot carry paint.
    /// An empty array means the complete row uses default attributes.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub paint: Option<Vec<Paint>>,
}

/// Displayed text between guest marks; never command metadata from OSC.
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum MarkedScope {
    Command,
    Output,
}

/// PTY bytes advance independently of presentation (e.g. during DEC 2026).
/// A resize changes the frame without proving any program output arrived.
#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "snake_case")]
pub enum OutputMark {
    Parsed(Revision),
    Frame(Revision),
    Bells(Revision),
}
// Encoded bytes count the keeper's mapped row and raster packets, not parser RSS,
// downstream mailboxes or in-flight references held by a slow subscriber.
record!(Retention {
    target: Target,
    frame: Revision,
    geometry: Revision,
    parsed: Revision,
    alternate: bool,
    history_rows: u32,
    history_gap: bool,
    reply_gap: bool,
    cached_frame: Option<Revision>,
    encoded_bytes: u32,
    cold_after_ms: u32,
    evictions: Revision
});
// A read after eviction can cache the very same frame again. Only the
// original charge is releasable with this pin, even across that ABA.
record!(CachePin {
    target: Target,
    cached_frame: Revision,
    evictions: Revision
});
record!(CacheReleased {
    pin: CachePin,
    encoded_bytes: u32
});
// Aggregate keeper-side viewport cache. Bypasses count rendered cuts not
// retained for future diffs, not skipped PTY output or missing history.
record!(CacheUsage {
    encoded_bytes: u32,
    budget_bytes: u32,
    cold_after_ms: u32,
    bypasses: Revision
});
record!(SlotUsage {
    used: usize,
    limit: usize
});
// A single keeper cut, independent of the node's durable journal. Temporary
// slots include temporary_launching and also count against the pane pool.
record!(KeeperCapacity {
    instance: Instance,
    revision: Revision,
    spaces: SlotUsage,
    tabs: usize,
    tasks: usize,
    removed: usize,
    launching: usize,
    panes: SlotUsage,
    temporary: SlotUsage,
    temporary_launching: usize,
    operations: SlotUsage,
    temporary_operations: SlotUsage
});
record!(DiskUse {
    files: u32,
    logical_bytes: Revision,
    allocated_bytes: Revision
});
// Filesystem-wide samples, not a per-store allowance. Some filesystems
// report no finite inode pool, even when byte counts are available.
record!(DiskCapacity {
    available_bytes: Option<Revision>,
    available_inodes: Option<Revision>,
    read_only: bool
});
#[derive(Serialize, Deserialize, Debug, Clone, Copy, Eq, PartialEq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct OutputProgress {
    pub target: Target,
    pub parsed: Revision,
    pub frame: Revision,
    pub eof: bool,
    /// Only returned for OutputMark::Bells on a negotiated output.bells read.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub bells: Option<Revision>,
}

/// Shared emulator effects, never input to the running program.
#[derive(Debug, Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Maintenance {
    Clear,
    ClearAbovePrompt,
    Purge,
    Reset,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct RunningService {
    pub version: String,
    pub protocol: u16,
    pub uptime_seconds: Revision,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "snake_case")]
pub enum Action {
    Describe {},
    Components {},
    KeeperCapacity {},
    GentsAdapter {},
    GentsRuntime {},
    GentsContinuation(Box<GentsScope>),
    GentsList {},
    GentsShow(Box<GentsScope>),
    SaveFolder {
        request: Box<FolderLink>,
        check: bool,
    },
    SavedFolder {
        task: TaskId,
        target: Target,
    },
    GentsLink {
        request: Box<GentsLink>,
        check: bool,
    },
    TaskReferences {
        task: TaskId,
        target: Target,
    },
    GentsLinked {
        task: TaskId,
        target: Target,
    },
    GentsSessionLinks(Box<GentsScope>),
    GentsLinkCheck {
        task: TaskId,
        target: Target,
    },
    GentsInbox {},
    GentsQuestions(Box<GentsScope>),
    GentsQuestion(Box<GentsQuestionKey>),
    GentsQuestionState(Box<GentsQuestionPin>),
    GentsOrigin(Box<GentsRoutedQuestion>),
    GentsQueue(Box<GentsScope>),
    GentsReorder {
        request: Box<GentsReorder>,
        check: bool,
    },
    GentsRequestCheck(Box<GentsMessageKey>),
    GentsMessage(Box<GentsMessageKey>),
    GentsReply(Box<GentsMessageKey>),
    GentsUsage(Box<GentsMessageKey>),
    GentsTools(Box<GentsMessageKey>),
    GentsRequests {
        scope: Box<GentsScope>,
        limit: u8,
        #[serde(default, skip_serializing_if = "std::ops::Not::not")]
        updates: bool,
    },
    Observe {
        tab: Option<TabId>,
    },
    Events {
        after: EventCursor,
        millis: u32,
    },
    FollowEvents {
        after: EventCursor,
    },
    FollowPressure {
        instance: Instance,
        after: Option<Revision>,
    },
    Power {
        instance: Instance,
        change: Option<PowerChange>,
    },
    BuildGate {
        instance: Instance,
        change: Option<BuildChange>,
    },
    AdmitBuild(BuildAdmission),
    WaitExit {
        target: Target,
        millis: u32,
    },
    WaitOutput {
        target: Target,
        after: Option<OutputMark>,
        millis: u32,
    },
    Resolve(Selector),
    Destinations {},
    Journal {},
    Pending {},
    Receipt {
        operation: OperationId,
    },
    StartingFolder {
        task: TaskId,
        target: Target,
    },
    ScratchFolder {
        task: TaskId,
        target: Target,
    },
    Processes {
        target: Target,
    },
    Resources {
        target: Target,
    },
    Memory {
        target: Option<Target>,
    },
    Pressure {
        target: Option<Target>,
    },
    Retention {
        target: Target,
    },
    ReleaseCache(CachePin),
    ViewportCache {},
    Open(Launch),
    OpenManaged {
        launch: Launch,
        space: Option<SpaceId>,
        budget: MemoryBudget,
    },
    Allocation {
        request: Box<Allocation>,
        check: bool,
    },
    ReviewProject {
        path: String,
    },
    CreateFile {
        request: Box<CreateFile>,
        review: Option<String>,
    },
    AdoptProject {
        operation: OperationId,
        path: String,
        review: String,
    },
    Projects {},
    ReviewRelocation {
        operation: OperationId,
        project: ProjectId,
        root: String,
    },
    RelocateProject(Box<ProjectRelocation>),
    OpenProject {
        launch: Launch,
        space: SpaceId,
        project: Project,
    },
    SplitProject {
        launch: Launch,
        placement: Placement,
        project: Project,
    },
    OpenIn {
        launch: Launch,
        space: SpaceId,
    },
    /// Explicit program, not eligible for the shell finish/recovery path.
    ProgramTab {
        launch: Launch,
        space: SpaceId,
        layout: Revision,
        directory: DirectoryIdentity,
        executable: String,
    },
    ProgramSplit(Box<ProgramSplit>),
    CreateSpace {
        operation: OperationId,
        instance: Instance,
        name: String,
    },
    RenameSpace {
        operation: OperationId,
        instance: Instance,
        space: SpaceId,
        expected: Revision,
        name: String,
    },
    Initialize(Launch),
    Split {
        launch: Launch,
        placement: Placement,
    },
    Tabs {},
    Storage {},
    Footprint {},
    Capacity {},
    Temporaries {},
    TemporaryOpen {
        operation: OperationId,
        instance: Instance,
        fault: StorageFault,
        name: String,
    },
    KeeperWitness {},
    Saved {},
    Interrupted(InterruptedKey),
    EarlierLayouts {},
    EarlierLayout {
        serial: Revision,
        instance: Instance,
    },
    EarlierEvidence(InterruptedKey),
    FindRecovery(TaskId),
    FindRecoveryTarget(RecoveryTarget),
    ReviewArrangement {
        tab: TabId,
        expected: Revision,
        direction: ArrangementDirection,
    },
    Edit(Edit),
    MoveTabs(MoveTabs),
    TransferPane(TransferPane),
    PromoteScratch {
        request: Box<ScratchPromotion>,
        check: bool,
    },
    ParkTabs(ParkTabs),
    ReviewEmergency(EmergencyTarget),
    EmergencyStop {
        review: ReviewId,
    },
    InspectEmergency {
        keeper: KeeperId,
        pane: PaneId,
        review: ReviewId,
    },
    ReviewEnd {
        tab: TabId,
        expected: Revision,
        hold: OperationId,
    },
    ReviewStop {
        tab: TabId,
        expected: Revision,
        pane: PaneId,
    },
    ReviewClose {
        tab: TabId,
        expected: Revision,
        pane: PaneId,
    },
    List {},
    Inspect {
        operation: OperationId,
    },
    Cancel {
        operation: OperationId,
    },
    Attach {
        target: Target,
    },
    Detach {
        view: ViewId,
    },
    Grant {
        view: ViewId,
        right: Right,
        expected: Revision,
    },
    Release {
        view: ViewId,
        right: Right,
        expected: Revision,
    },
    Resize {
        view: ViewId,
        generation: Revision,
        size: Size,
    },
    Maintain {
        target: Target,
        view: ViewId,
        generation: Revision,
        frame: Revision,
        operation: Maintenance,
    },
    Input(Input),
    Controls {
        target: Target,
    },
    PasteStatus {
        target: Target,
    },
    AcknowledgePaste {
        target: Target,
        generation: Revision,
    },
    Capture {
        target: Target,
    },
    Reports {
        target: Target,
    },
    ReportTimeline {
        target: Target,
    },
    ProgramEvidence {
        target: Target,
        screen: bool,
    },
    Reporter {
        target: Target,
    },
    Report {
        pid: u32,
        update: Box<ReporterUpdate>,
    },
    BlockedReports {
        target: Target,
    },
    Link(LinkCell),
    Marked {
        target: Target,
        frame: Option<Revision>,
        scope: MarkedScope,
        #[serde(default, skip_serializing_if = "std::ops::Not::not")]
        styled: bool,
    },
    History {
        target: Target,
        frame: Option<Revision>,
        start: u32,
        count: u16,
        #[serde(default, skip_serializing_if = "std::ops::Not::not")]
        styled: bool,
    },
    Viewport {
        target: Target,
        after: Option<Revision>,
    },
    /// Dedicated observer stream. Disconnect cancels the wait at both hops.
    Follow {
        target: Target,
        after: Revision,
    },
    Watch {
        target: Target,
        after: Revision,
    },
    Wait {
        target: Target,
        millis: u32,
    },
}
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Request {
    pub call_id: Revision,
    pub action: Action,
}

record!(Status { target: Target, size: Size, grants: Grants, pid: u32, foreground: Option<i32>, exit: Option<i32>, eof: bool, frame: Revision, reply_gap: bool });
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "snake_case")]
pub enum Outcome {
    Description(Box<Description>),
    KeeperCapacity(KeeperCapacity),
    Components {
        node: Option<RunningService>,
        keeper: Option<RunningService>,
    },
    GentsAdapter(Box<GentsAdapter>),
    GentsRuntime(Box<GentsRuntime>),
    GentsContinuation(Box<GentsContinuation>),
    Gents(Box<GentsView>),
    GentsHistory(Box<GentsHistory>),
    GentsRequestStatus {
        entry: Box<GentsMessageKey>,
        status: Box<GentsProgress>,
    },
    TaskReferences {
        task: TaskId,
        target: Target,
        references: RecoveryReferences,
    },
    GentsLinked(Box<GentsLink>),
    GentsSessionLinks {
        scope: Box<GentsScope>,
        links: Vec<GentsLink>,
    },
    GentsProgress {
        link: Box<GentsLink>,
        status: Box<GentsProgress>,
    },
    SavedFolder(Box<FolderLink>),
    GentsInbox(Box<GentsInbox>),
    GentsQuestions(Box<GentsQuestions>),
    GentsQuestion(Box<GentsQuestion>),
    GentsQuestionState(Box<GentsQuestionState>),
    GentsOrigin(Box<GentsOrigin>),
    GentsQueue(Box<GentsQueue>),
    GentsReordered(Box<GentsReordered>),
    GentsMessage(Box<GentsMessage>),
    GentsReply(Box<GentsReply>),
    GentsUsage(Box<GentsUsage>),
    GentsTools(Box<GentsTools>),
    GentsUnavailable(GentsIssue),
    Observation(Box<Observation>),
    Events {
        cursor: EventCursor,
        events: Vec<Event>,
    },
    Refused(Refusal),
    // A published negative result is not a refusal of the read itself.
    RecordedRefusal(Refusal),
    Unpublished {},
    Unreserved {
        operation: OperationId,
        instance: Instance,
    },
    Opened(Target),
    ProjectReview(Box<ProjectReview>),
    FileCreateReview {
        operation: OperationId,
        instance: Instance,
        project: ProjectId,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        root: Option<String>,
        review: String,
    },
    FileCreated(Box<FileCreated>),
    Adopted(Project),
    Projects(Vec<Project>),
    RelocationReview(Box<ProjectRelocation>),
    ProjectRelocated(Box<ProjectRelocation>),
    CreatedSpace(CreatedSpace),
    RenamedSpace(RenamedSpace),
    Tabs {
        layout: Layout,
        now_ms: Revision,
        #[serde(default, skip_serializing_if = "Vec::is_empty")]
        unavailable: Vec<Program>,
    },
    Storage {
        fault: Option<StorageFault>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        stage: Option<StorageStage>,
    },
    Footprint {
        catalog: DiskUse,
        layouts: DiskUse,
    },
    Capacity {
        catalog: DiskCapacity,
        layouts: DiskCapacity,
    },
    Temporaries(Vec<Temporary>),
    Journal(Journal),
    Pending(Vec<PendingOperation>),
    KeeperWitness(Vec<(OperationId, [u8; 32])>),
    Saved(Option<Box<SavedLayout>>),
    Interrupted(Box<InterruptedEvidence>),
    RecoveryMatch {
        key: InterruptedKey,
        earlier: bool,
        history_fallback: bool,
    },
    EarlierLayouts {
        entries: Vec<EarlierLayout>,
        fallback: bool,
    },
    ArrangementReview(Box<ArrangementReview>),
    Changed(Changed),
    Emergency(EmergencyReceipt),
    MovedTabs(MovedTabs),
    TransferredPane(Box<TransferredPane>),
    PromotedScratch(Box<PromotedScratch>),
    ParkedTabs(ParkedTabs),
    Review {
        review: ReviewId,
        members: Vec<Member>,
    },
    Attached {
        view: ViewId,
        grants: Grants,
    },
    Granted(Grant),
    Accepted {},
    Written {
        bytes: u32,
    },
    Keyed {
        bytes: u32,
        release: bool,
    },
    Staged {
        bytes: u32,
    },
    PasteStopped {
        bytes: u32,
    },
    Controls(TerminalControls),
    PasteState(PasteState),
    Status(Status),
    Output(OutputProgress),
    Retention(Retention),
    CacheReleased(CacheReleased),
    ViewportCache(CacheUsage),
    Inventory(Vec<Status>),
    PartialInventory {
        live: Vec<Status>,
        unavailable: Vec<Target>,
    },
    Located(Box<Location>),
    Destinations {
        layout: Box<Layout>,
        purposes: Vec<(TaskId, String)>,
        #[serde(default, skip_serializing_if = "Vec::is_empty")]
        unavailable: Vec<RunId>,
    },
    StartingFolder {
        task: TaskId,
        target: Target,
        starting: String,
    },
    ScratchFolder {
        task: TaskId,
        target: Target,
        folder: Option<Box<ScratchFolder>>,
    },
    Processes(Box<ProcessTree>),
    Memory(Box<MemorySample>),
    Pressure(Box<PressureReport>),
    PressureAlerts(Box<PressureAlerts>),
    Power {
        instance: Instance,
        power: PowerState,
    },
    BuildGate {
        instance: Instance,
        gate: BuildGate,
    },
    BuildAdmitted {
        build: OperationId,
    },
    Reports(Box<ProgramReports>),
    ReportTimeline(Box<ReportTimeline>),
    ProgramEvidence(Box<ProgramEvidence>),
    Reporter(Box<ReporterHistory>),
    Reported {
        target: Target,
        sequence: Revision,
        source: Revision,
    },
    BlockedReports(BlockedReports),
    Viewport(Box<Viewport>),
    Snapshot {
        frame: Revision,
        text: String,
        cursor: Option<(u16, u16)>,
        cursor_utf16: Option<u32>,
        finished: bool,
    },
    Link {
        cell: LinkCell,
        uri: String,
    },
    Marked {
        target: Target,
        frame: Revision,
        scope: MarkedScope,
        rows: Vec<HistoryRow>,
    },
    History {
        frame: Revision,
        retained: u32,
        gap: bool,
        start: u32,
        rows: Vec<HistoryRow>,
    },
    Unchanged {},
}
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Response {
    pub call_id: Revision,
    pub outcome: Outcome,
}
