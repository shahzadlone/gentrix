//! Local reads only. No command strings, unpinned selectors, grants or
//! provider calls. The same fixed routes drive discovery and dispatch.
mod preview;
mod wait;
use super::*;
use serde::Deserialize;
use serde_json::{Value, json};

const LIMIT: u64 = 4096;
// Room for every member of a 128-tab selection, even with u64 revisions.
const GROUP_LIMIT: u64 = 16384;

#[derive(Clone, Copy, Serialize, Deserialize)]
#[serde(
    deny_unknown_fields,
    rename_all = "camelCase",
    rename_all_fields = "camelCase"
)]
enum Pin {
    Host(Instance),
    Operation {
        instance: Instance,
        id: OperationId,
    },
    Tab {
        instance: Instance,
        id: TabId,
    },
    Space {
        instance: Instance,
        id: SpaceId,
        layout_revision: Revision,
    },
    Task {
        id: TaskId,
        target: Target,
    },
    // The saved target can predate the observer's keeper. This is not a
    // current task address, nor permission to check the folder or provider.
    Reference {
        instance: Instance,
        task: TaskId,
        target: Target,
    },
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Request<'a> {
    version: u16,
    capability: &'a str,
    scope: Pin,
    // Null must not widen a filtered sample to other tabs or states.
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    tab: Option<TabId>,
    #[serde(
        default,
        borrow,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    state: Option<&'a str>,
    // Null must not turn an invalid continuation into a fresh snapshot.
    #[serde(
        default,
        borrow,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    page: Option<Page<'a>>,
    #[serde(
        default,
        borrow,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    wait: Option<wait::Wait<'a>>,
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    preview: Option<preview::Preview>,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct Page<'a> {
    after: &'a str,
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    wait_ms: Option<u32>,
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    wait_change: Option<bool>,
}

fn present<'de, T: Deserialize<'de>, D: serde::Deserializer<'de>>(
    input: D,
) -> Result<Option<T>, D::Error> {
    T::deserialize(input).map(Some)
}

pub(crate) fn continuation(
    instance: Instance,
    tab: Option<TabId>,
    after: &str,
    wait_ms: Option<u32>,
) -> Request<'_> {
    Request {
        version: VERSION,
        capability: EVENTS.0,
        scope: tab.map_or(Pin::Host(instance), |id| Pin::Tab { instance, id }),
        tab: None,
        state: None,
        page: Some(Page {
            after,
            wait_ms,
            wait_change: wait_ms.is_none().then_some(true),
        }),
        wait: None,
        preview: None,
    }
}

// Only literal verbs and switches belong here. The caller supplies typed
// IDs and revisions, never an argument vector or text to be interpreted.
struct Route(&'static str, &'static str, &'static str, &'static str);
const EVENTS: Route = Route(
    "events.subscribe",
    "events",
    "",
    "Snapshot at execution time. Use its resume cursor; refresh after a gap.",
);
const TAB: &[Route] = &[EVENTS];
const RECEIPT: Route = Route(
    "operation.receipt",
    "receipt",
    "",
    "Private journal entry on its original keeper. No reconciliation. Missing or unpublished is not permission to retry.",
);
const OPERATION: &[Route] = &[RECEIPT];
const HOST: &[Route] = &[
    EVENTS,
    Route(
        "storage.status",
        "health",
        "--redacted",
        "Redacted versions, counts and status. No upload.",
    ),
    Route(
        "host.components",
        "health",
        "--components",
        "Connected components only. Older services may omit their own version. No disk or job inspection.",
    ),
    Route(
        "host.capacity",
        "health",
        "--limits",
        "Keeper slots including pending launches. Not a reservation, process ceiling or journal check.",
    ),
    Route(
        "storage.stage",
        "storage",
        "--explain",
        "Last reported fault on this keeper's node. No disk check or receipt lookup.",
    ),
    Route(
        "journal.status",
        "journal",
        "",
        "Remaining capacity on this keeper. The counts overlap. No slot is reserved.",
    ),
    Route(
        "host.power",
        "power",
        "",
        "Inspect this keeper’s sleep request, not system sleep or lock policy. No inhibitor acquired.",
    ),
    Route(
        "build.gate",
        "build-gate",
        "",
        "Inspect only. No command is started, queued or resumed.",
    ),
    Route(
        "run.pressure",
        "pressure",
        "",
        "Shared host and keeper pressure episodes. No change to OS policy.",
    ),
    Route(
        "run.memory",
        "memory",
        "",
        "Local host and keeper cgroup. Not a task budget.",
    ),
    Route(
        "run.resources",
        "resources",
        "",
        "Compare all layout tasks on this keeper, not just the current space. No attachment or control.",
    ),
    Route(
        "viewport.cache",
        "cache",
        "",
        "Keeper-wide encoded packet budget, not process memory. No terminal read.",
    ),
    Route(
        "storage.capacity",
        "footprint",
        "--capacity",
        "Filesystem space at both private stores. Not additive, a quota or a write test.",
    ),
    Route(
        "storage.footprint",
        "footprint",
        "",
        "Measures storage metadata, not backup freshness.",
    ),
    Route(
        "operation.pending",
        "pending",
        "",
        "Private reservations. No retry or cancellation.",
    ),
    Route(
        "project.inspect",
        "projects",
        "",
        "Output includes private project paths.",
    ),
    Route(
        "storage.temporary",
        "temporary",
        "",
        "Lists private temporary sessions. No shell starts.",
    ),
];
const PROCESSES: &str = "run.processes";
const SPACE: &[Route] = &[
    Route(
        "space.list",
        "spaces",
        "--explain",
        "Only this space at this layout revision. Counts open, parked and ended tabs, not jobs. No names or member IDs.",
    ),
    Route(
        PROCESSES,
        "processes",
        "--space",
        "Only this space at this layout revision. Samples open and parked tasks, including private program names and PIDs. Add tab or state to the JSON to narrow the read. Missing results do not prove exit.",
    ),
];
const FOLDER: Route = Route(
    "layout.folder",
    "recovery-folder",
    "show",
    "Shows the private saved path and checkout identity. No filesystem check or launch.",
);
const LINK: Route = Route(
    "gents.link",
    "gents",
    "linked",
    "Shows the private saved session and request IDs. Does not contact Gents or read messages.",
);
const REFERENCE: &[Route] = &[FOLDER, LINK];
const TASK: &[Route] = &[
    Route(
        "task.resolve",
        "address",
        "",
        "Resolves the original occupant. Its placement can change.",
    ),
    Route(
        "task.references",
        "task-references",
        "",
        "Saved reference status only. No paths, native IDs, messages, availability checks or change of control.",
    ),
    Route(PROCESSES, "jobs", "", "Process ancestry can be incomplete."),
    Route(
        "terminal.controls",
        "controls",
        "",
        "Current owners, input modes and paste state. No screen text or permission to type.",
    ),
    Route(
        "run.scratch",
        "jobs",
        "--scratch",
        "Private scratch launch evidence only. No process lookup, filesystem check or permission to use the folder.",
    ),
    Route(
        "run.folders",
        "jobs",
        "--folders",
        "Private launch path and current process folders. Not a directory check or an instruction to reuse a path.",
    ),
    Route(
        "run.pressure",
        "pressure",
        "",
        "Recent host and leader group pressure. Not a cause of exit.",
    ),
    Route(
        "run.memory",
        "memory",
        "",
        "Host and leader cgroup. May include other tasks and exclude descendants.",
    ),
    Route(
        "run.resources",
        "jobs",
        "--resources",
        "Resource sample only. No attachment.",
    ),
    Route(
        "program.reports",
        "reports",
        "",
        "May expose private, unverified program messages. No approval or acknowledgment.",
    ),
    Route(
        "program.timeline",
        "reports",
        "--timeline",
        "Private root transitions. Not verified turns, approvals or notifications.",
    ),
    Route(
        "program.evidence",
        "reports",
        "--explain",
        "Private claim provenance and helper counts. No live screen inspection, messages or session IDs.",
    ),
    Route(
        "program.reporter",
        "reports",
        "--reporter",
        "Private reporter claims and session identifiers. Not verified identities, launch instructions or acknowledgments.",
    ),
    Route(
        "pane.retention",
        "retention",
        "",
        "Counts and cache state, not terminal text.",
    ),
    Route(
        "pane.capture",
        "evidence",
        "",
        "May expose private terminal text. No writer requested.",
    ),
    Route(
        "pane.history",
        "history",
        "",
        "May expose private retained text. No writer requested.",
    ),
    Route(
        "output.wait",
        "output-cursor",
        "",
        "Output progress alone cannot prove readiness.",
    ),
    Route(
        "output.bells",
        "output-cursor",
        "--bells",
        "Read the bell counter only. No sound, screen text, notification or proof of completion.",
    ),
];

impl Pin {
    fn instance(self) -> Instance {
        match self {
            Self::Host(instance)
            | Self::Operation { instance, .. }
            | Self::Reference { instance, .. }
            | Self::Space { instance, .. }
            | Self::Tab { instance, .. } => instance,
            Self::Task { target, .. } => target.instance,
        }
    }

    fn route(self, method: &str) -> Option<&'static Route> {
        let routes = match self {
            Self::Host(_) => HOST,
            Self::Operation { .. } => OPERATION,
            Self::Tab { .. } => TAB,
            Self::Space { .. } => SPACE,
            Self::Task { .. } => TASK,
            Self::Reference { .. } => REFERENCE,
        };
        routes.iter().find(|route| route.0 == method)
    }

    fn args(self, route: &Route, tab: Option<TabId>, state: Option<&str>) -> Vec<String> {
        let mut args = vec![route.1.to_owned()];
        if let Self::Operation { id, .. } = self {
            args.push(id.to_string());
        }
        if let Self::Task { id, .. } = self {
            args.push(format!("task:{id}"));
        }
        if let Self::Tab { id, .. } = self {
            args.extend(["--tab".into(), id.to_string()]);
        }
        if !route.2.is_empty() {
            args.push(route.2.to_owned());
        }
        if let Self::Reference { task, .. } = self {
            args.push(format!("task:{task}"));
        }
        if let Self::Task { target, .. } | Self::Reference { target, .. } = self {
            args.extend(["--target".into(), serde_json::to_string(&target).unwrap()]);
        } else {
            if let Self::Space {
                id,
                layout_revision,
                ..
            } = self
            {
                args.push(id.to_string());
                if let Some(tab) = tab {
                    args.extend(["--tab".into(), tab.to_string()]);
                }
                if let Some(state) = state {
                    args.extend(["--state".into(), state.into()]);
                }
                args.extend(["--layout".into(), layout_revision.0.to_string()]);
            }
            let instance = self.instance();
            args.extend([
                "--instance".into(),
                instance.boot.to_string(),
                instance.keeper.to_string(),
            ]);
        }
        args
    }
}

fn command(scope: Pin, mut args: Vec<String>) -> String {
    if matches!(scope, Pin::Task { .. } | Pin::Reference { .. }) {
        // Only the canonical, typed Target JSON needs shell quoting.
        let target = args.last_mut().unwrap();
        *target = format!("'{target}'");
    }
    if let Pin::Reference { instance, .. } = scope {
        args.extend([
            "--instance".into(),
            instance.boot.to_string(),
            instance.keeper.to_string(),
        ]);
    }
    format!("gentrix {}", args.join(" "))
}

fn read_request(scope: Pin, route: &Route) -> Request<'static> {
    Request {
        version: VERSION,
        capability: route.0,
        scope,
        tab: None,
        state: None,
        page: None,
        wait: None,
        preview: None,
    }
}

pub(crate) fn receipt(instance: Instance, id: OperationId) -> Request<'static> {
    read_request(Pin::Operation { instance, id }, &RECEIPT)
}

pub(crate) fn references(
    client: &Client,
    record: &InterruptedEvidence,
) -> BTreeMap<&'static str, Request<'static>> {
    let mut reads = BTreeMap::new();
    if let Some(saved) = &record.references {
        let scope = Pin::Reference {
            instance: client.instance(),
            task: record.key.task,
            target: record.key.target,
        };
        for (route, state) in [(&FOLDER, saved.folder), (&LINK, saved.gents)] {
            if state == ReferenceState::Recorded && client.supports(route.0) {
                reads.insert(route.0, read_request(scope, route));
            }
        }
    }
    reads
}

pub(super) fn example(method: &str, info: &Description, context: &Scope) -> Option<Example> {
    let instance = info.instance;
    let host = Pin::Host(instance);
    let focus = match context {
        Scope::Operation { operation } => {
            let scope = Pin::Operation {
                instance,
                id: *operation,
            };
            if method != RECEIPT.0 {
                return if wait::can_read_receipt(info)
                    && (method != EVENTS.0 || wait::can_track_pane(info))
                {
                    wait::example(method, scope)
                } else {
                    None
                };
            }
            scope
        }
        Scope::Task(_)
            if matches!(
                method,
                "build.gate" | "host.power" | "host.components" | "host.capacity"
            ) =>
        {
            return None;
        }
        Scope::Task(s) if method == EVENTS.0 => {
            // A removal record must not subscribe to an unrelated survivor
            // or widen an unavailable original tab to the entire keeper.
            if matches!(s.inactive, Some(Inactive::Removed(_))) {
                return None;
            }
            Pin::Tab {
                instance,
                id: s.tab,
            }
        }
        Scope::Task(s) if REFERENCE.iter().any(|route| route.0 == method) => Pin::Reference {
            instance,
            task: s.task,
            target: s.target,
        },
        Scope::Task(s) => Pin::Task {
            id: s.task,
            target: s.target,
        },
        Scope::Space {
            space,
            layout_revision,
            ..
        } => Pin::Space {
            instance,
            id: *space,
            layout_revision: *layout_revision,
        },
        Scope::Host => host,
    };
    let Some((scope, route)) = focus
        .route(method)
        .map(|r| (focus, r))
        .or_else(|| host.route(method).map(|r| (host, r)))
    else {
        return wait::example(method, focus).or_else(|| {
            if info.storage_fault.is_some() {
                None
            } else {
                preview::example(method, context)
            }
        });
    };
    Some(Example {
        command: command(scope, scope.args(route, None, None)),
        boundary: route.3,
        request: Some(read_request(scope, route)),
    })
}

pub(crate) struct Observation {
    pub args: Vec<String>,
    pub instance: Instance,
    capability: &'static str,
}

impl Observation {
    pub fn check(&self, client: &mut Client) -> io::Result<()> {
        let description = description(client)?;
        // tab.inspect also covers plain reads during a storage fault. Its
        // whole-tab Park preview needs a working journal and profile.
        if self.capability == "tab.inspect" && description.storage_fault.is_some() {
            return print_outcome(Outcome::Refused(Refusal::StorageBlocked));
        }
        if matches!(
            self.capability,
            "pane.arrange_history" | "pane.arrange_group"
        ) && !client.supports("pane.arrange")
        {
            return print_outcome(Outcome::Refused(Refusal::Unsupported));
        }
        match description
            .methods
            .iter()
            .find(|m| m.capability == self.capability)
        {
            Some(m) if !m.blocked => Ok(()),
            Some(_) => print_outcome(Outcome::Refused(Refusal::StorageBlocked)),
            None => print_outcome(Outcome::Refused(Refusal::Unsupported)),
        }
    }
}

pub(crate) fn read(options: &[String]) -> Result<Observation, Refusal> {
    // A request file must never be able to redirect stdin on its own.
    let (options, pattern) = match options {
        [file, _, flag] if file == "--file" && flag == "--pattern-stdin" => (&options[..2], true),
        _ => (options, false),
    };
    let bytes = match options {
        [] => {
            let mut bytes = Vec::new();
            io::stdin()
                .take(GROUP_LIMIT + 1)
                .read_to_end(&mut bytes)
                .map_err(|_| Refusal::Invalid)?;
            if bytes.len() as u64 > GROUP_LIMIT {
                return Err(Refusal::Exhausted);
            }
            bytes
        }
        [flag, path] if flag == "--file" => private_copy::read(path, GROUP_LIMIT)?.0,
        _ => return Err(Refusal::Invalid),
    };
    // Serde accepts positional arrays for records. The only legal '[' in
    // this grammar opens a group's required tabs array, never a string.
    let arrays = bytes.iter().filter(|&&b| b == b'[').count();
    if arrays == 0 && bytes.len() as u64 > LIMIT {
        return Err(Refusal::Exhausted);
    }
    if arrays > 1 {
        return Err(Refusal::Invalid);
    }
    let req: Request = serde_json::from_slice(&bytes).map_err(|_| Refusal::Invalid)?;
    if (arrays == 1) != req.preview.as_ref().is_some_and(preview::Preview::group) {
        return Err(Refusal::Invalid);
    }
    if req.version != VERSION {
        return Err(Refusal::Unsupported);
    }
    if pattern != req.wait.as_ref().is_some_and(wait::Wait::needs_pattern) {
        return Err(Refusal::Invalid);
    }
    let instance = req.scope.instance();
    if (req.tab.is_some() || req.state.is_some())
        && (!matches!(req.scope, Pin::Space { .. })
            || req.capability != PROCESSES
            || !matches!(req.state, None | Some("open" | "parked"))
            || req.preview.is_some()
            || req.page.is_some()
            || req.wait.is_some())
    {
        return Err(Refusal::Invalid);
    }
    if let Some(preview) = req.preview {
        if req.page.is_some() || req.wait.is_some() || req.capability != preview.method() {
            return Err(Refusal::Invalid);
        }
        return Ok(Observation {
            args: preview.args(req.scope)?,
            capability: preview.method(),
            instance,
        });
    }
    if let Some(wait) = req.wait {
        if req.page.is_some() {
            return Err(Refusal::Invalid);
        }
        return Ok(Observation {
            args: wait.args(req.capability, req.scope)?,
            capability: wait.method(),
            instance,
        });
    }
    let route = req
        .scope
        .route(req.capability)
        .ok_or(Refusal::Unsupported)?;
    let args = if let Some(page) = req.page {
        if route.0 != EVENTS.0 {
            return Err(Refusal::Invalid);
        }
        let mut args = vec![route.1.into(), "--after".into(), page.after.into()];
        match (page.wait_ms, page.wait_change) {
            (Some(ms @ 0..=5000), None) => args.extend(["--wait".into(), ms.to_string()]),
            (None, Some(true)) => args.push("--wait-change".into()),
            _ => return Err(Refusal::Invalid),
        }
        let cursor = events::cursor(page.after).map_err(|_| Refusal::Invalid)?;
        let tab = match req.scope {
            Pin::Host(_) => None,
            Pin::Tab { id, .. } => Some(id),
            _ => return Err(Refusal::Invalid),
        };
        if cursor.keeper != instance.keeper || cursor.tab != tab {
            return Err(Refusal::Stale);
        }
        args.push("--explain".into());
        args
    } else {
        req.scope.args(route, req.tab, req.state)
    };
    Ok(Observation {
        args,
        instance,
        capability: route.0,
    })
}

fn record(properties: Value) -> Value {
    let keys: Vec<_> = properties.as_object().unwrap().keys().collect();
    json!({"type":"object", "properties":properties, "required":keys, "additionalProperties":false})
}

pub(super) fn schema(info: &Description) -> Value {
    let id = json!({"$ref":"#/$defs/id"});
    let revision = json!({"$ref":"#/$defs/revision"});
    let instance = json!({"$ref":"#/$defs/instance"});
    let target = record(
        json!({"instance":instance, "pane":id, "occupant":revision, "run":id, "attempt":id}),
    );
    let mut choices = Vec::new();
    let task = record(json!({"task":record(json!({"id":id,"target":target}))}));
    let reference =
        record(json!({"reference":record(json!({"instance":instance,"task":id,"target":target}))}));
    let tab = record(json!({"tab":record(json!({"instance":instance,"id":id}))}));
    let operation = record(json!({"operation":record(json!({"instance":instance,"id":id}))}));
    wait::schemas(info, &task, &tab, &operation, &mut choices);
    let space = record(
        json!({"space":record(json!({"instance":instance,"id":id,"layoutRevision":revision}))}),
    );
    preview::schemas(info, &tab, &space, &mut choices);
    for (scope, routes) in [
        (record(json!({"host":instance})), HOST),
        (operation, OPERATION),
        (tab, TAB),
        (space, SPACE),
        (task, TASK),
        (reference, REFERENCE),
    ] {
        let methods: Vec<_> = routes
            .iter()
            .map(|r| r.0)
            .filter(|name| {
                info.methods
                    .iter()
                    .any(|m| !m.blocked && m.capability == *name)
            })
            .collect();
        if !methods.is_empty() {
            let tab = scope["properties"].get("tab").is_some();
            let in_space = scope["properties"].get("space").is_some();
            let mut request = record(
                json!({"version":{"const":VERSION},"capability":{"enum":methods},"scope":scope}),
            );
            if in_space && methods.contains(&PROCESSES) {
                request["properties"]["state"] = json!({
                    "enum":["open","parked"],"description":"Only for run.processes. Omit to sample both states."
                });
                request["properties"]["tab"] = json!({
                    "$ref":"#/$defs/id","description":"Only for run.processes. Check one open or parked tab in this space, including its splits."
                });
                request["if"] = json!({"anyOf":[{"required":["tab"]},{"required":["state"]}]});
                request["then"] = json!({"properties":{"capability":{"const":PROCESSES}}});
            }
            if methods.contains(&EVENTS.0) {
                let suffix = if tab { ":[a-f0-9]{32}" } else { "" };
                let pattern = format!("^[a-f0-9]{{32}}:(0|[1-9][0-9]{{0,19}}){suffix}$");
                request["properties"]["page"] = json!({
                    "type":"object", "additionalProperties":false, "required":["after"],
                    "oneOf":[{"required":["waitMs"]},{"required":["waitChange"]}],
                    "properties":{
                        "after":{"type":"string", "pattern":pattern, "description":"Use the resume cursor for this exact keeper and tab"},
                        "waitMs":{"type":"integer","minimum":0,"maximum":5000},
                        "waitChange":{"const":true,"description":"One nonempty page, without a deadline. Cancel by closing the receiving pipe."}
                    }
                });
                request["if"] = json!({"required":["page"]});
                request["then"] = json!({"properties":{"capability":{"const":EVENTS.0}}});
            }
            choices.push(request);
        }
    }
    if choices.is_empty() {
        return Value::Bool(false);
    }
    json!({
        "$schema":"https://json-schema.org/draft/2020-12/schema",
        "title":"gentrix observe", "description":"One local read. Maximum 4096 UTF-8 bytes (16384 for moveTabs and parkTabs). Unique keys; no grants, provider requests or mutations.",
        "$defs":{
            "id":{"type":"string","pattern":"^[0-9a-f]{32}$", "not":{"const":"00000000000000000000000000000000"}},
            "instance":record(json!({"boot":id,"keeper":id})),
            "revision":{"type":"string","pattern":"^(0|[1-9][0-9]{0,19})$","description":"Unsigned 64-bit decimal string"}
        },
        "oneOf":choices
    })
}
