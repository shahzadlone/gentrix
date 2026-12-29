//! One revision covers membership and visibility of the exact tab. No timer
//! grants permission to stop a terminal with unknown unsaved work.
use gentrix_protocol::*;
use std::collections::BTreeSet;

pub const MAX_PANES: usize = 128;
pub const MAX_SECONDS: u32 = i32::MAX as u32;

pub fn validate(layout: &Layout) -> Result<(), Refusal> {
    let mut tabs = BTreeSet::new();
    let mut panes = BTreeSet::new();
    let mut runs = BTreeSet::new();
    let mut revisions = 0u64;
    for tab in &layout.tabs {
        if !tabs.insert(tab.id) || tab.revision.0 <= tab.splits.len() as u64 {
            return Err(Refusal::Invalid);
        }
        for target in tab.targets() {
            if target.instance != layout.instance
                || target.occupant.0 == 0
                || !panes.insert(target.pane)
                || !runs.insert(target.run)
                || panes.len() > MAX_PANES
            {
                return Err(Refusal::Invalid);
            }
        }
        let mut local = BTreeSet::from([tab.root.pane]);
        for b in &tab.splits {
            if !local.contains(&b.anchor) {
                return Err(Refusal::Invalid);
            }
            local.insert(b.target.pane);
        }
        if tab.end.is_some() && tab.hold.is_some() {
            return Err(Refusal::Invalid);
        }
        if let Some(h) = tab.hold
            && h.deadline_ms != deadline(h.accepted_ms, h.seconds)?
        {
            return Err(Refusal::Invalid);
        }
        revisions = revisions
            .checked_add(tab.revision.0)
            .ok_or(Refusal::Invalid)?;
    }
    if !layout.tasks.is_empty() {
        let mut tasks = BTreeSet::new();
        if layout.tasks.len() != runs.len()
            || layout
                .tasks
                .iter()
                .any(|binding| !runs.remove(&binding.run) || !tasks.insert(binding.task))
        {
            return Err(Refusal::Invalid);
        }
    }
    if layout.revision.0 != revisions {
        return Err(Refusal::Invalid);
    }
    Ok(())
}

pub fn check_split(tab: &Tab, p: Placement) -> Result<(), Refusal> {
    if tab.id != p.tab || tab.revision != p.expected || !tab.targets().any(|t| t == p.anchor) {
        return Err(Refusal::Stale);
    }
    if tab.hold.is_some() || tab.end.is_some() {
        return Err(Refusal::Busy);
    }
    tab.revision.next()?;
    Ok(())
}

fn deadline(now: Revision, seconds: Option<u32>) -> Result<Option<Revision>, Refusal> {
    match seconds {
        Some(n @ 1..=MAX_SECONDS) => now
            .0
            .checked_add(u64::from(n) * 1000)
            .map(Revision)
            .map(Some)
            .ok_or(Refusal::Exhausted),
        Some(_) => Err(Refusal::Invalid),
        None => Ok(None),
    }
}

pub fn edit(tab: &mut Tab, request: Edit, now: Revision) -> Result<Changed, Refusal> {
    if request.instance != tab.root.instance
        || request.tab != tab.id
        || request.expected != tab.revision
    {
        return Err(Refusal::Stale);
    }
    if tab.end.is_some() {
        return Err(Refusal::Exited);
    }
    let revision = tab.revision.next()?;
    let hold = match (request.change, tab.hold) {
        (Change::Park { seconds }, None) => Some(Hold {
            operation: request.operation,
            accepted_ms: now,
            seconds,
            deadline_ms: deadline(now, seconds)?,
        }),
        (Change::Recover { hold }, Some(current)) if current.operation == hold => None,
        (Change::End { hold, .. }, Some(current)) if current.operation == hold => {
            tab.end = Some(request.operation);
            None
        }
        _ => return Err(Refusal::Conflict),
    };
    tab.revision = revision;
    tab.hold = hold;
    Ok(Changed {
        instance: request.instance,
        tab: tab.id,
        revision,
        hold,
        stops: Vec::new(),
    })
}
