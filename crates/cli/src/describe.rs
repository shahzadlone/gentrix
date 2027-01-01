pub(super) mod observe;
use super::*;
use serde::Serialize;
use std::collections::BTreeMap;

#[derive(Serialize)]
#[serde(untagged, rename_all_fields = "camelCase")]
enum Scope {
    Host,
    Space {
        space: SpaceId,
        layout_revision: Revision,
        empty: bool,
    },
    Task(TaskScope),
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
enum Inactive {
    Parked(OperationId),
    Ended(OperationId),
    Removed(OperationId),
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct TaskScope {
    task: TaskId,
    target: Target,
    space: SpaceId,
    tab: TabId,
    tab_revision: Revision,
    layout_revision: Revision,
    active: bool,
    split: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    inactive: Option<Inactive>,
}

fn scope(client: &mut Client, args: &[String]) -> io::Result<Scope> {
    let (task, pin) = match args {
        [] => return Ok(Scope::Host),
        [value] => {
            let id = value.strip_prefix("space:").ok_or_else(invalid)?;
            let space = id.parse().map_err(io::Error::other)?;
            let (layout, _) = tabs::tabs(client)?;
            if layout.instance != client.instance()
                || !gentrix_core::layout::has_space(&layout, space)
            {
                return Err(io::Error::other(
                    "Stale or unknown space; refresh and review again",
                ));
            }
            let empty = !layout.tabs.iter().any(|t| {
                t.space.unwrap_or(layout.space) == space && t.hold.is_none() && t.end.is_none()
            });
            return Ok(Scope::Space {
                space,
                layout_revision: layout.revision,
                empty,
            });
        }
        [value, flag, pin] if flag == "--target" => {
            let id = value.strip_prefix("task:").ok_or_else(invalid)?;
            (id.parse().map_err(io::Error::other)?, pin)
        }
        _ => return Err(invalid()),
    };
    let target: Target = serde_json::from_str(pin)?;
    let (layout, _) = tabs::tabs(client)?;
    let stale = || io::Error::other("Stale operation scope; inspect the original task again");
    if target.instance != client.instance()
        || layout.instance != target.instance
        || !layout
            .tasks
            .iter()
            .any(|b| b.task == task && b.run == target.run)
    {
        return Err(stale());
    }
    // A removed pane outlives its tab. Use the removal placement, never
    // the surviving root, even if the tab has since moved or retired.
    if let Some(pane) = layout.closed.iter().find(|p| p.target == target) {
        return Ok(Scope::Task(TaskScope {
            task,
            target,
            space: pane.space,
            tab: pane.tab,
            tab_revision: pane.revision,
            layout_revision: layout.revision,
            active: false,
            split: false,
            inactive: Some(Inactive::Removed(pane.operation)),
        }));
    }
    let tab = layout
        .tabs
        .iter()
        .find(|t| t.targets().any(|t| t == target))
        .ok_or_else(stale)?;
    let inactive = tab
        .end
        .map(Inactive::Ended)
        .or_else(|| tab.hold.map(|hold| Inactive::Parked(hold.operation)));
    Ok(Scope::Task(TaskScope {
        task,
        target,
        space: tab.space.unwrap_or(layout.space),
        tab: tab.id,
        tab_revision: tab.revision,
        layout_revision: layout.revision,
        active: inactive.is_none(),
        split: !tab.splits.is_empty(),
        inactive,
    }))
}

#[derive(Serialize)]
struct Example {
    command: String,
    boundary: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    request: Option<observe::Request<'static>>,
}

// Do not expand a server-supplied usage string. Only emit observation or
// preview commands with typed hexadecimal IDs, counters and canonical Target
// JSON. No executable, path, purpose, input, or free text enters shell syntax.
fn example(method: &str, owner: &str, context: &Scope, pin: &str) -> Option<Example> {
    let scope = match context {
        Scope::Task(task) => Some(task),
        Scope::Space { .. } | Scope::Host => None,
    };
    let (args, boundary) = match method {
        "describe" => (
            format!("describe {owner}"),
            "Discovery does not acquire a grant.",
        ),
        "gents.runtime" => (
            format!("gents runtime {owner}"),
            "Contacts the configured local Gents runtime. Private installation and node IDs, not sessions or messages.",
        ),
        "gents.inbox" => (
            format!("gents inbox {owner}"),
            "Contacts the configured local Gents runtime across sessions. Private question IDs, not text. No read marks.",
        ),
        "gents.read" => (
            format!("gents list {owner}"),
            "Contacts the configured local Gents runtime. Private session metadata, not messages. No session selected.",
        ),
        "events.subscribe" => {
            // The original tab may no longer exist. Never widen to a
            // keeper-wide subscription or watch an unrelated survivor.
            if scope.is_some_and(|s| matches!(s.inactive, Some(Inactive::Removed(_)))) {
                return None;
            }
            let filter = scope.map_or_else(String::new, |s| format!("--tab {} ", s.tab));
            (
                format!("events {filter}{owner}"),
                "Snapshot at execution time. Use its resume cursor; refresh after a gap.",
            )
        }
        _ => {
            let s = scope?;
            let task = s.task;
            match method {
                "layout.folder" => (
                    format!("recovery-folder show task:{task} {pin} {owner}"),
                    "Shows the private saved path and checkout identity. No filesystem check or launch.",
                ),
                "gents.link" => (
                    format!("gents linked task:{task} {pin} {owner}"),
                    "Shows the private saved session and request IDs. Does not contact Gents or read messages.",
                ),
                "program.wait" => (
                    format!("wait task:{task} 0 {pin}"),
                    "Poll once for exit and drain. Timeout leaves the program alone.",
                ),
                "program.exit" => (
                    format!("wait task:{task} 0 --exit {pin}"),
                    "Poll for leader exit only. Output may still be open.",
                ),
                "tab.inspect" if s.active => (
                    format!("park-review {} {} {owner}", s.tab, s.tab_revision.0),
                    "Preview the whole tab at this revision. Does not park it.",
                ),
                "pane.transfer" if s.active && s.split => (
                    format!(
                        "move-pane-review {} {} {} new {owner}",
                        s.tab, s.tab_revision.0, s.target.pane
                    ),
                    "Preview a new tab without moving this pane. May include private project paths.",
                ),
                _ => return None,
            }
        }
    };
    Some(Example {
        command: format!("gentrix {args}"),
        boundary,
        request: None,
    })
}

fn description(client: &mut Client) -> io::Result<Box<Description>> {
    let Outcome::Description(info) = tabs::checked(client, Action::Describe {})? else {
        return Err(invalid());
    };
    if info.instance != client.instance() || info.version != VERSION {
        return Err(io::Error::other("Incompatible operation description"));
    }
    Ok(info)
}

pub(super) fn run(client: &mut Client, args: &[String]) -> io::Result<()> {
    let info = description(client)?;
    if matches!(args, [flag, verb] if flag == "--schema" && verb == "observe") {
        println!("{}", observe::schema(&info));
        return Ok(());
    }
    if args.is_empty() {
        println!("{}", serde_json::to_string(&info)?);
        return Ok(());
    }
    let [flag, rest @ ..] = args else {
        return Err(invalid());
    };
    if flag != "--examples" {
        return Err(invalid());
    }
    let scope = scope(client, rest)?;
    let owner = format!("--instance {} {}", info.instance.boot, info.instance.keeper);
    let pin = match &scope {
        Scope::Task(s) => format!("--target '{}'", serde_json::to_string(&s.target)?),
        Scope::Host | Scope::Space { .. } => String::new(),
    };
    let mut examples = BTreeMap::new();
    for m in &info.methods {
        if !m.blocked
            && let Some(sample) = observe::example(&m.capability, info.instance, &scope)
                .or_else(|| example(&m.capability, &owner, &scope, &pin))
        {
            examples.insert(&m.capability, sample);
        }
    }
    println!(
        "{}",
        serde_json::json!({"description":info,"scope":scope,"examples":examples})
    );
    Ok(())
}
