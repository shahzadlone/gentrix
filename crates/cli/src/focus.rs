//! One explicit device-local return point. Never a launch instruction or grant.
use super::*;
use serde::{Deserialize, Serialize};

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Mark {
    revision: OperationId,
    task: TaskId,
    target: Target,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    parsed: Option<Revision>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    dividers: Option<Dividers>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    position: Option<Position>,
}

// Incoming share in basis points, in the saved tab's split replay order.
// Never apply by ordinal alone: a newer tree can reuse all of the same panes.
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Dividers {
    tab: TabId,
    revision: Revision,
    pairs: Vec<Share>,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Share {
    fork: Revision,
    incoming: u16,
}

impl Dividers {
    fn validate(&self) -> io::Result<()> {
        let mut forks = std::collections::BTreeSet::new();
        if self.revision.0 == 0
            || self.pairs.is_empty()
            || self.pairs.len() >= gentrix_core::layout::MAX_PANES
            || self.pairs.iter().any(|p| {
                p.fork.0 < 2 || !forks.insert(p.fork) || !(1..10_000).contains(&p.incoming)
            })
        {
            return Err(io::Error::other("Invalid divider proportions"));
        }
        Ok(())
    }

    fn matches(&self, layout: &Layout, target: Target) -> bool {
        layout.instance == target.instance
            && layout.tabs.iter().any(|tab| {
                tab.id == self.tab
                    && tab.revision == self.revision
                    && tab.targets().any(|t| t == target)
                    && tab.splits.len() == self.pairs.len()
                    && tab
                        .splits
                        .iter()
                        .zip(&self.pairs)
                        .enumerate()
                        .all(|(i, (branch, share))| {
                            branch.fork.unwrap_or(Revision(i as u64 + 2)) == share.fork
                        })
            })
    }
}

// Physical rows relative to the grid. Linear ranges use UTF-16 offsets;
// rectangles use inclusive terminal cells, in anchor-to-tip order.
// No selected text, search expression, scrollback or terminal capabilities.
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Position {
    frame: Revision,
    start: (u16, i16),
    end: (u16, i16),
    top: i16,
    left: i32,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    rectangle: bool,
}

impl Position {
    fn validate(&self) -> io::Result<()> {
        let (x, y) = self.start;
        let (end_x, end_y) = self.end;
        // Same bounds as the desktop history reader and maximum PTY grid.
        let rows = -16_384..=255;
        if !rows.contains(&y)
            || !rows.contains(&end_y)
            || !rows.contains(&self.top)
            || (self.rectangle && x.max(end_x) >= 512)
            || (!self.rectangle && (y, x) > (end_y, end_x))
            || self.left < 0
        {
            return Err(io::Error::other("Invalid reading position"));
        }
        Ok(())
    }
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Book {
    V1(Option<Mark>),
}

fn read(record: &private::Record) -> io::Result<Option<Mark>> {
    let Book::V1(mark) = record.read()?.unwrap_or(Book::V1(None));
    if let Some(position) = mark.as_ref().and_then(|m| m.position.as_ref()) {
        position.validate()?;
    }
    if let Some(dividers) = mark.as_ref().and_then(|m| m.dividers.as_ref()) {
        dividers.validate()?;
    }
    Ok(mark)
}

pub(super) fn load() -> io::Result<Option<Mark>> {
    read(&private::FOCUS.open()?)
}

fn scope(task: &str, exact: &str) -> io::Result<(TaskId, Target)> {
    let Selector::Task(task) = selector(task, false)? else {
        return Err(invalid());
    };
    Ok((task, serde_json::from_str(exact)?))
}

pub(super) fn run(args: &[String]) -> io::Result<()> {
    let (expected, next) = match args {
        [] => {
            println!("{}", serde_json::json!({"focus":load()?}));
            return Ok(());
        }
        [action, task, flag, exact] if action == "position" && flag == "--target" => {
            let (task, target) = scope(task, exact)?;
            // A busy preferences store must not hold up a separate encrypted
            // text check. Never disclose the mark for another occupant.
            let position = read(&private::FOCUS.try_open()?)?
                .filter(|m| m.task == task && m.target == target)
                .and_then(|m| m.position);
            println!("{}", serde_json::json!({"position":position}));
            return Ok(());
        }
        [action, expected] if action == "forget" && expected != "none" => (expected, None),
        [action, expected, task, flag, exact, options @ ..]
            if action == "save" && flag == "--target" =>
        {
            let mut track = false;
            let mut position = None;
            let mut dividers = None;
            let mut rest = options;
            while let [option, tail @ ..] = rest {
                rest = match (option.as_str(), tail) {
                    ("--track-output", tail) if !track => {
                        track = true;
                        tail
                    }
                    ("--dividers", [json, tail @ ..]) if dividers.is_none() => {
                        let cut: Dividers = serde_json::from_str(json)
                            .map_err(|_| io::Error::other("Invalid divider proportions"))?;
                        cut.validate()?;
                        dividers = Some(cut);
                        tail
                    }
                    ("--position", [json, tail @ ..]) if position.is_none() => {
                        let point: Position = serde_json::from_str(json)
                            .map_err(|_| io::Error::other("Invalid reading position"))?;
                        point.validate()?;
                        position = Some(point);
                        tail
                    }
                    _ => return Err(invalid()),
                };
            }
            let (task, target) = scope(task, exact)?;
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
            if let Some(cut) = &dividers
                && (location.tab != cut.tab
                    || location.tab_revision != cut.revision
                    || !cut.matches(&tabs::tabs(&mut client)?.0, target))
            {
                return Err(io::Error::other(
                    "Stale divider proportions; review the original tab again",
                ));
            }
            let parsed = if track {
                if !client.supports("output.wait") {
                    return Err(io::Error::other("Output counter unavailable"));
                }
                Some(output::progress(&mut client, target, None, 0)?.parsed)
            } else {
                None
            };
            (
                expected,
                Some(Mark {
                    revision: Client::operation_id()?,
                    task,
                    target,
                    parsed,
                    position,
                    dividers,
                }),
            )
        }
        _ => return Err(invalid()),
    };
    let record = private::FOCUS.open()?;
    let prior = read(&record)?;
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
    live: Option<(&mut Client, &[Program])>,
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
            LaterEffect::Signal(StopState::Requested | StopState::Exited | StopState::Blocked)
                if exits
                    .iter()
                    .any(|f| f.target == mark.target && f.code >= 0 && f.drained) =>
            {
                "exited"
            }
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
    let mut report = serde_json::json!({"state":state, "task":mark.task, "target":mark.target});
    if let Some(dividers) = mark.dividers {
        report["dividers"] = if dividers.matches(layout, mark.target) {
            serde_json::json!(dividers)
        } else {
            serde_json::Value::Null
        };
    }
    if let Some(position) = mark.position {
        report["position"] = serde_json::json!(position);
    }
    if let Some((client, unavailable)) = live
        && client.instance() == mark.target.instance
    {
        // Owner loss does not move, end or unpark a tab. Keep its original
        // placement and distinguish it from a healthy sibling in the same tab.
        let lost = unavailable.iter().any(|p| p.target == mark.target);
        if lost {
            report["ownerUnavailable"] = true.into();
        }
        let Some(saved) = mark.parsed.filter(|_| state == "open") else {
            return Some(report);
        };
        // Missing progress is not an idle terminal. Never read the viewport
        // or use a frame delta: resize alone can publish a new frame.
        report["outputSinceSave"] = serde_json::Value::Null;
        if !lost
            && client.supports("output.wait")
            && let Ok(now) = output::progress(client, mark.target, None, 0)
            && let Some(bytes) = now.parsed.0.checked_sub(saved.0)
        {
            report["outputSinceSave"] =
                serde_json::json!({"newBytes":Revision(bytes),"eof":now.eof});
        }
    }
    Some(report)
}
