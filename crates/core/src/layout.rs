//! One revision covers membership and visibility of the exact tab. No timer
//! grants permission to stop a terminal with unknown unsaved work.
use gentrix_protocol::*;
use std::collections::BTreeSet;

mod arrange;
pub use arrange::arrange;

const MAX_SPACES: usize = 64;

fn valid_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 96
        && name.trim() == name
        && !name.chars().any(char::is_control)
}

pub fn create_space(layout: &mut Layout, space: Space) -> Result<CreatedSpace, Refusal> {
    if !valid_name(&space.name) {
        return Err(Refusal::Invalid);
    }
    let name = space.name.to_lowercase();
    if name == "home"
        || layout.space == space.id
        || layout
            .spaces
            .iter()
            .any(|s| s.id == space.id || s.name.to_lowercase() == name)
    {
        return Err(Refusal::Conflict);
    }
    if layout.spaces.len() >= MAX_SPACES - 1 {
        return Err(Refusal::Exhausted);
    }
    let revision = layout.revision.next()?;
    let id = space.id;
    layout.spaces.push(space);
    layout.revision = revision;
    Ok(CreatedSpace {
        instance: layout.instance,
        space: id,
        revision,
    })
}

pub fn has_space(layout: &Layout, id: SpaceId) -> bool {
    id == layout.space || layout.spaces.iter().any(|s| s.id == id)
}

// The desk revision covers both source and destination membership, including
// whether the last visible tab would leave a space empty. Never touch the jobs.
pub fn move_tab(layout: &mut Layout, request: Edit) -> Result<Changed, Refusal> {
    let Change::Move {
        source,
        destination,
        layout: expected,
    } = request.change
    else {
        return Err(Refusal::Invalid);
    };
    let mut tabs = [TabVersion {
        tab: request.tab,
        revision: request.expected,
    }];
    commit_move(
        layout,
        request.instance,
        source,
        destination,
        expected,
        &mut tabs,
    )?;
    Ok(Changed {
        instance: request.instance,
        tab: request.tab,
        revision: tabs[0].revision,
        destination: Some(destination),
        hold: None,
        stops: Vec::new(),
    })
}

pub fn move_tabs(layout: &mut Layout, mut request: MoveTabs) -> Result<MovedTabs, Refusal> {
    validate_tab_set(&request.tabs)?;
    commit_move(
        layout,
        request.instance,
        request.source,
        request.destination,
        request.layout,
        &mut request.tabs,
    )?;
    Ok(MovedTabs {
        instance: request.instance,
        source: request.source,
        destination: request.destination,
        layout: layout.revision,
        tabs: request.tabs,
    })
}

// Reuse the owned request as the ordered receipt. Only the receipt and
// positions change during preflight; the desk commit cannot fail.
fn commit_move(
    layout: &mut Layout,
    instance: Instance,
    source: SpaceId,
    destination: SpaceId,
    expected: Revision,
    tabs: &mut [TabVersion],
) -> Result<(), Refusal> {
    if instance != layout.instance || expected != layout.revision || !has_space(layout, destination)
    {
        return Err(Refusal::Stale);
    }
    let mut positions = [0; MAX_TAB_SET];
    for (index, member) in tabs.iter_mut().enumerate() {
        let (position, tab) = layout
            .tabs
            .iter()
            .enumerate()
            .find(|(_, t)| t.id == member.tab)
            .ok_or(Refusal::Stale)?;
        if tab.revision != member.revision || tab.space.unwrap_or(layout.space) != source {
            return Err(Refusal::Stale);
        }
        if tab.end.is_some() {
            return Err(Refusal::Exited);
        }
        if tab.hold.is_some() || source == destination {
            return Err(Refusal::Conflict);
        }
        member.revision = tab.revision.next()?;
        positions[index] = position;
    }
    let revision = layout
        .revision
        .0
        .checked_add(tabs.len() as u64)
        .ok_or(Refusal::Exhausted)?;
    let space = (destination != layout.space).then_some(destination);
    for (position, member) in positions.iter().zip(tabs) {
        let tab = &mut layout.tabs[*position];
        tab.space = space;
        tab.revision = member.revision;
    }
    layout.revision = Revision(revision);
    Ok(())
}

pub const MAX_PANES: usize = 128;
pub const MAX_SECONDS: u32 = i32::MAX as u32;

pub fn validate(layout: &Layout) -> Result<(), Refusal> {
    let mut tabs = BTreeSet::new();
    let mut panes = BTreeSet::new();
    let mut runs = BTreeSet::new();
    let mut spaces = BTreeSet::new();
    let mut names = BTreeSet::from([String::from("home")]);
    if layout.spaces.len() >= MAX_SPACES {
        return Err(Refusal::Invalid);
    }
    for space in &layout.spaces {
        if !valid_name(&space.name)
            || space.id == layout.space
            || !spaces.insert(space.id)
            || !names.insert(space.name.to_lowercase())
        {
            return Err(Refusal::Invalid);
        }
    }
    let mut revisions = layout.spaces.len() as u64;
    for tab in &layout.tabs {
        if tab.space.is_some_and(|id| !spaces.contains(&id)) {
            return Err(Refusal::Invalid);
        }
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
        let explicit = tab.splits.first().is_some_and(|b| b.fork.is_some());
        let mut previous = Revision(1);
        for b in &tab.splits {
            if !local.contains(&b.anchor) || explicit != b.fork.is_some() {
                return Err(Refusal::Invalid);
            }
            if let Some(fork) = b.fork {
                if fork <= previous || fork > tab.revision {
                    return Err(Refusal::Invalid);
                }
                previous = fork;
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
        destination: None,
        stops: Vec::new(),
    })
}
