//! Private receipts for unverified OSC 7501 results. A report is not a
//! successful operation, a native turn, or permission to contact a program.
use super::*;
use attention::reads::{Reads, digest};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;

pub(super) fn valid(sample: &ReportTimeline, target: Target) -> bool {
    sample.target == target
        && sample.steps.len() <= REPORT_LIMIT
        && sample.steps.iter().all(|step| {
            step.sequence.0 != 0
                && step.turn.is_none_or(|t| t.0 > 0 && t <= step.sequence)
                && step.progress.is_none_or(|p| p <= 100)
        })
        && sample
            .steps
            .windows(2)
            .all(|pair| pair[0].sequence > pair[1].sequence && pair[0].age_ms <= pair[1].age_ms)
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Inbox {
    instance: Instance,
    revision: Revision,
    eligible: usize,
    scanned: usize,
    unavailable: usize,
    evicted: usize,
    limited: bool,
    unread: Option<usize>,
    runs: Vec<Run>,
}

#[derive(Serialize)]
struct Run {
    task: TaskId,
    target: Target,
    space: SpaceId,
    tab: TabId,
    state: &'static str,
    evicted: bool,
    items: Vec<Item>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Item {
    sequence: Revision,
    turn: Revision,
    change: ReportChange,
    age_ms: u64,
    read: Option<bool>,
    revision: Option<String>,
}

impl Item {
    fn result(step: ReportStep) -> Option<Self> {
        // Only the first terminal state consumes a live episode. A boundary,
        // initial idle/done, or a second result has no completed turn here.
        let turn = step.turn?;
        if turn >= step.sequence || !matches!(step.change, ReportChange::Done | ReportChange::Error)
        {
            return None;
        }
        Some(Self {
            sequence: step.sequence,
            turn,
            change: step.change,
            age_ms: step.age_ms,
            read: None,
            revision: None,
        })
    }

    fn key(&self, task: TaskId, target: Target) -> io::Result<String> {
        // A move, newer frame, age change or leader exit must not generate
        // another unread item. Never store a task address or reported text.
        digest(&(
            "terminal-turn.v1",
            task,
            target,
            self.turn,
            self.sequence,
            self.change,
        ))
    }
}

fn list(client: &mut Client) -> io::Result<()> {
    let (layout, _) = tabs::tabs(client)?;
    let tasks: HashMap<_, _> = layout.tasks.iter().map(|b| (b.run, b.task)).collect();
    let mut inbox = Inbox {
        instance: layout.instance,
        revision: layout.revision,
        eligible: tasks.len(),
        scanned: 0,
        unavailable: 0,
        evicted: 0,
        limited: false,
        unread: None,
        runs: Vec::new(),
    };
    let placed = layout.tabs.iter().flat_map(|tab| {
        let state = if tab.end.is_some() {
            "ended"
        } else if tab.hold.is_some() {
            "parked"
        } else {
            "open"
        };
        let space = tab.space.unwrap_or(layout.space);
        tab.targets()
            .map(move |target| (target, space, tab.id, state))
    });
    let removed = layout
        .closed
        .iter()
        .map(|c| (c.target, c.space, c.tab, "removed"));
    let deadline = Instant::now() + Duration::from_secs(3);
    for (target, space, tab, state) in placed.chain(removed) {
        if Instant::now() >= deadline {
            inbox.limited = true;
            break;
        }
        let task = *tasks.get(&target.run).ok_or_else(invalid)?;
        let sample = match client.request(Action::ReportTimeline { target })? {
            Outcome::ReportTimeline(sample) if valid(&sample, target) => sample,
            Outcome::Refused(
                Refusal::Offline | Refusal::Busy | Refusal::Exhausted | Refusal::Missing,
            ) => {
                inbox.unavailable += 1;
                continue;
            }
            Outcome::Refused(reason) => return print_outcome(Outcome::Refused(reason)),
            _ => return Err(invalid()),
        };
        inbox.scanned += 1;
        inbox.evicted += usize::from(sample.evicted);
        let items: Vec<_> = sample.steps.into_iter().filter_map(Item::result).collect();
        if !items.is_empty() {
            inbox.runs.push(Run {
                task,
                target,
                space,
                tab,
                state,
                evicted: sample.evicted,
                items,
            });
        }
    }
    let (after, _) = tabs::tabs(client)?;
    if after.instance != layout.instance || after.revision != layout.revision {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    // Take one local snapshot after the host walk. A locked or damaged store
    // makes receipt state unknown, not every reported turn unread.
    if let Ok(book) = private::TURN_READS
        .try_open()
        .and_then(|file| Reads::load(&file))
    {
        let mut unread = 0;
        for run in &mut inbox.runs {
            for item in &mut run.items {
                let (index, revision) = book.state(&item.key(run.task, run.target)?)?;
                item.read = Some(index.is_some());
                item.revision = Some(revision);
                unread += usize::from(index.is_none());
            }
        }
        inbox.unread = Some(unread);
    }
    print_private(&inbox)
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Selection {
    task: TaskId,
    target: Target,
    sequence: Revision,
    turn: Revision,
    change: ReportChange,
    revision: String,
}

fn change(client: &mut Client, read: bool) -> io::Result<()> {
    let refuse = |reason| print_outcome(Outcome::Refused(reason));
    let mut selected: Selection = match bounded_request(4096) {
        Ok(pin) => pin,
        Err(reason) => return refuse(reason),
    };
    let target = selected.target;
    if target.instance != client.instance() {
        return refuse(Refusal::Stale);
    }
    match client.request(Action::Resolve(Selector::Task(selected.task)))? {
        Outcome::Located(location)
            if location.task == selected.task && location.target == target => {}
        Outcome::Located(_) | Outcome::Refused(Refusal::Missing) => return refuse(Refusal::Stale),
        Outcome::Refused(reason) => return refuse(reason),
        _ => return Err(invalid()),
    }
    let mut sample = match client.request(Action::ReportTimeline { target })? {
        Outcome::ReportTimeline(sample) if valid(&sample, target) => sample,
        Outcome::Refused(reason) => return refuse(reason),
        _ => return Err(invalid()),
    };
    sample.steps.retain(|step| step.turn == Some(selected.turn));
    let Some(item) = sample.steps.first().copied().and_then(Item::result) else {
        return refuse(Refusal::Stale);
    };
    if item.sequence != selected.sequence || item.change != selected.change {
        return refuse(Refusal::Stale);
    }
    let key = item.key(selected.task, target)?;
    let file = match private::TURN_READS.try_open() {
        Ok(file) => file,
        Err(err) if err.kind() == io::ErrorKind::WouldBlock => return refuse(Refusal::Busy),
        Err(_) => return refuse(Refusal::StorageBlocked),
    };
    let Ok(mut book) = Reads::load(&file) else {
        drop(file);
        return refuse(Refusal::StorageBlocked);
    };
    let (index, version) = book.state(&key)?;
    if version != selected.revision || (!read && index.is_none()) {
        drop(file);
        return refuse(Refusal::Stale);
    }
    if read != index.is_some() {
        if !book.change(key.clone(), &version, read)? {
            drop(file);
            return refuse(Refusal::Stale);
        }
        selected.revision = book.state(&key)?.1;
        if file.publish(&book).is_err() {
            drop(file);
            return refuse(Refusal::StorageBlocked);
        }
    }
    drop(file);
    #[derive(Serialize)]
    struct Receipt {
        instance: Instance,
        #[serde(flatten)]
        selected: Selection,
        read: bool,
        evicted: bool,
        steps: Vec<ReportStep>,
    }
    print_private(&Receipt {
        instance: client.instance(),
        selected,
        read,
        evicted: sample.evicted,
        steps: sample.steps,
    })
}

pub(super) fn run(client: &mut Client, args: &[String], pinned: bool) -> io::Result<()> {
    if !client.supports("program.timeline") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    match args {
        [] => list(client),
        [verb, mode]
            if pinned && mode == "--stdin" && matches!(verb.as_str(), "open" | "unread") =>
        {
            change(client, verb == "open")
        }
        _ => Err(invalid()),
    }
}
