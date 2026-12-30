//! One explicit device-local return point. Never a launch instruction or grant.
use super::*;
use serde::{Deserialize, Serialize};

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Mark {
    revision: OperationId,
    task: TaskId,
    target: Target,
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Book {
    V1(Option<Mark>),
}

fn open() -> io::Result<(private::Record, Option<Mark>)> {
    let record = private::Record::open("recovery-focus", 1024)?;
    let Book::V1(mark) = record.read()?.unwrap_or(Book::V1(None));
    Ok((record, mark))
}

pub(super) fn load() -> io::Result<Option<Mark>> {
    Ok(open()?.1)
}

pub(super) fn run(args: &[String]) -> io::Result<()> {
    let (expected, next) = match args {
        [] => {
            println!("{}", serde_json::json!({"focus":load()?}));
            return Ok(());
        }
        [action, expected] if action == "forget" && expected != "none" => (expected, None),
        [action, expected, task, flag, exact] if action == "save" && flag == "--target" => {
            let Selector::Task(task) = selector(task, false)? else {
                return Err(invalid());
            };
            let target: Target = serde_json::from_str(exact)?;
            let mut client = Client::connect()?;
            let location = client.resolve(Selector::Task(task))?;
            if location.target != target
                || location.task != task
                || location.closed.is_some()
                || location.ended
                || location.parked
            {
                return Err(io::Error::other("Stale or inactive focus target"));
            }
            (
                expected,
                Some(Mark {
                    revision: Client::operation_id()?,
                    task,
                    target,
                }),
            )
        }
        _ => return Err(invalid()),
    };
    let (record, prior) = open()?;
    if *expected
        != prior
            .as_ref()
            .map_or_else(|| "none".into(), |mark| mark.revision.to_string())
    {
        return Err(io::Error::other("Recovery focus changed; review it again"));
    }
    let book = Book::V1(next);
    record.publish(&book)?;
    let Book::V1(focus) = book;
    println!("{}", serde_json::json!({"focus":focus}));
    Ok(())
}

// Only return the identity when it appears in this exact layout. No search
// by name, tab position or pane ID alone, even on a checkpoint fallback.
pub(super) fn project(
    result: io::Result<Option<Mark>>,
    layout: &Layout,
    later: &[LaterDecision],
    exits: &[ObservedExit],
    losses: &[ObservedLoss],
) -> Option<serde_json::Value> {
    let mark = match result {
        Err(_) => return Some(serde_json::json!({"state":"unavailable"})),
        Ok(mark) => mark?,
    };
    let missing = || serde_json::json!({"state":"missing"});
    if layout.instance != mark.target.instance
        || !layout
            .tasks
            .iter()
            .any(|b| b.task == mark.task && b.run == mark.target.run)
    {
        return Some(missing());
    }
    let state = if let Some(decision) = later.iter().find(|d| d.target == mark.target) {
        match decision.effect {
            LaterEffect::Ended => "ended",
            LaterEffect::Removed { .. } => "removed",
            LaterEffect::Signal(_) | LaterEffect::Unresolved => "unresolved",
        }
    } else if let Some(tab) = layout
        .tabs
        .iter()
        .find(|t| t.targets().any(|p| p == mark.target))
    {
        if tab.end.is_some() {
            "ended"
        } else if exits.iter().any(|f| f.target == mark.target) {
            "exited"
        } else if losses.iter().any(|f| f.target == mark.target) {
            "owner_unavailable"
        } else if tab.hold.is_some() {
            "parked"
        } else {
            "open"
        }
    } else if layout.closed.iter().any(|p| p.target == mark.target) {
        "removed"
    } else {
        return Some(missing());
    };
    Some(serde_json::json!({"state":state, "task":mark.task, "target":mark.target}))
}
