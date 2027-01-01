//! Local reads only. No command strings, unpinned selectors, grants or
//! provider calls. The same fixed routes drive discovery and dispatch.
use super::*;
use serde::Deserialize;
use serde_json::{Value, json};

const LIMIT: u64 = 4096;

#[derive(Clone, Copy, Serialize, Deserialize)]
#[serde(
    deny_unknown_fields,
    rename_all = "camelCase",
    rename_all_fields = "camelCase"
)]
enum Pin {
    Host(Instance),
    Space {
        instance: Instance,
        id: SpaceId,
        layout_revision: Revision,
    },
    Task {
        id: TaskId,
        target: Target,
    },
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Request<'a> {
    version: u16,
    capability: &'a str,
    scope: Pin,
}

// Only literal verbs and switches belong here. The caller supplies typed
// IDs and revisions, never an argument vector or text to be interpreted.
struct Route(&'static str, &'static str, &'static str, &'static str);
const HOST: &[Route] = &[
    Route(
        "storage.status",
        "health",
        "--redacted",
        "Count-only report. No upload.",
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
const SPACE: &[Route] = &[Route(
    "space.list",
    "spaces",
    "--explain",
    "Only this space at this layout revision. Counts open, parked and ended tabs, not jobs. No names or member IDs.",
)];
const TASK: &[Route] = &[
    Route(
        "task.resolve",
        "address",
        "",
        "Resolves the original occupant. Its placement can change.",
    ),
    Route(
        "run.processes",
        "jobs",
        "",
        "Process ancestry can be incomplete.",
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
];

impl Pin {
    fn instance(self) -> Instance {
        match self {
            Self::Host(instance) | Self::Space { instance, .. } => instance,
            Self::Task { target, .. } => target.instance,
        }
    }

    fn route(self, method: &str) -> Option<&'static Route> {
        let routes = match self {
            Self::Host(_) => HOST,
            Self::Space { .. } => SPACE,
            Self::Task { .. } => TASK,
        };
        routes.iter().find(|route| route.0 == method)
    }

    fn args(self, route: &Route) -> Vec<String> {
        let mut args = vec![route.1.to_owned()];
        if let Self::Task { id, .. } = self {
            args.push(format!("task:{id}"));
        }
        if !route.2.is_empty() {
            args.push(route.2.to_owned());
        }
        if let Self::Task { target, .. } = self {
            args.extend(["--target".into(), serde_json::to_string(&target).unwrap()]);
        } else {
            if let Self::Space {
                id,
                layout_revision,
                ..
            } = self
            {
                args.extend([
                    id.to_string(),
                    "--layout".into(),
                    layout_revision.0.to_string(),
                ]);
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

pub(super) fn example(method: &str, instance: Instance, context: &Scope) -> Option<Example> {
    let host = Pin::Host(instance);
    let focus = match context {
        Scope::Task(_) if method == "build.gate" => return None,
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
    let (scope, route) = focus
        .route(method)
        .map(|r| (focus, r))
        .or_else(|| host.route(method).map(|r| (host, r)))?;
    let mut args = scope.args(route);
    if let Pin::Task { .. } = scope {
        // Only the canonical, typed Target JSON needs shell quoting.
        let target = args.last_mut().unwrap();
        *target = format!("'{target}'");
    }
    Some(Example {
        command: format!("gentrix {}", args.join(" ")),
        boundary: route.3,
        request: Some(Request {
            version: VERSION,
            capability: route.0,
            scope,
        }),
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
    let bytes = match options {
        [] => {
            let mut bytes = Vec::new();
            io::stdin()
                .take(LIMIT + 1)
                .read_to_end(&mut bytes)
                .map_err(|_| Refusal::Invalid)?;
            if bytes.len() as u64 > LIMIT {
                return Err(Refusal::Exhausted);
            }
            bytes
        }
        [flag, path] if flag == "--file" => private_copy::read(path, LIMIT)?.0,
        _ => return Err(Refusal::Invalid),
    };
    // Serde also accepts positional arrays for structs. No field in the
    // request grammar allows an array or a '[' in its value.
    if bytes.contains(&b'[') {
        return Err(Refusal::Invalid);
    }
    let req: Request = serde_json::from_slice(&bytes).map_err(|_| Refusal::Invalid)?;
    if req.version != VERSION {
        return Err(Refusal::Unsupported);
    }
    let route = req
        .scope
        .route(req.capability)
        .ok_or(Refusal::Unsupported)?;
    Ok(Observation {
        args: req.scope.args(route),
        instance: req.scope.instance(),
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
    for (scope, routes) in [
        (json!({"host":instance}), HOST),
        (
            json!({"space":record(json!({"instance":instance,"id":id,"layoutRevision":revision}))}),
            SPACE,
        ),
        (
            json!({"task":record(json!({"id":id,"target":target}))}),
            TASK,
        ),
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
            choices.push(record(json!({"version":{"const":VERSION},"capability":{"enum":methods},"scope":record(scope)})));
        }
    }
    if choices.is_empty() {
        return Value::Bool(false);
    }
    json!({
        "$schema":"https://json-schema.org/draft/2020-12/schema",
        "title":"gentrix observe", "description":"One local read. Maximum 4096 UTF-8 bytes. Unique keys; no grants, provider requests or mutations.",
        "$defs":{
            "id":{"type":"string","pattern":"^[0-9a-f]{32}$", "not":{"const":"00000000000000000000000000000000"}},
            "instance":record(json!({"boot":id,"keeper":id})),
            "revision":{"type":"string","pattern":"^(0|[1-9][0-9]{0,19})$","description":"Unsigned 64-bit decimal string"}
        },
        "oneOf":choices
    })
}
