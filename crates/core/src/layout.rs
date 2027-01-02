//! One revision covers membership and visibility of the exact tab. No timer
//! grants permission to stop a terminal with unknown unsaved work.
use gentrix_protocol::*;
use std::collections::BTreeSet;

mod arrange;
pub use arrange::{ArrangementHistory, arrange, close_pane, group_example, transfer_pane};

pub const MAX_SPACES: usize = 64;
pub const MAX_SPACE_NAME_BYTES: usize = 96;

pub fn valid_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= MAX_SPACE_NAME_BYTES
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

pub fn rename_space(
    layout: &mut Layout,
    operation: OperationId,
    space: SpaceId,
    expected: Revision,
    name: String,
) -> Result<RenamedSpace, Refusal> {
    if expected != layout.revision {
        return Err(Refusal::Stale);
    }
    if space == layout.space || !valid_name(&name) {
        return Err(Refusal::Invalid);
    }
    let index = layout
        .spaces
        .iter()
        .position(|s| s.id == space)
        .ok_or(Refusal::Missing)?;
    if layout.spaces[index].name == name {
        return Err(Refusal::Invalid);
    }
    let folded = name.to_lowercase();
    if folded == "home"
        || layout
            .spaces
            .iter()
            .any(|s| s.id != space && s.name.to_lowercase() == folded)
    {
        return Err(Refusal::Conflict);
    }
    let revision = layout.revision.next()?;
    let renames = layout.renames.unwrap_or_default().next()?;
    if renames.0 > MAX_OPERATIONS as u64 {
        return Err(Refusal::Exhausted);
    }
    layout.spaces[index].name = name;
    layout.renames = Some(renames);
    layout.revision = revision;
    Ok(RenamedSpace {
        operation,
        instance: layout.instance,
        space,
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
        closed: None,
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

// The selection is valid only for the layout cut under examination. Compute
// all positions and check every increment before changing even the first tab.
struct Selection {
    positions: [usize; MAX_TAB_SET],
    revision: Revision,
}

fn check_selection(
    layout: &Layout,
    instance: Instance,
    source: SpaceId,
    destination: Option<SpaceId>,
    expected: Revision,
    tabs: &[TabVersion],
) -> Result<Selection, Refusal> {
    if instance != layout.instance
        || expected != layout.revision
        || destination.is_some_and(|id| !has_space(layout, id))
    {
        return Err(Refusal::Stale);
    }
    let mut positions = [0; MAX_TAB_SET];
    for (index, member) in tabs.iter().enumerate() {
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
        if tab.hold.is_some() || destination == Some(source) {
            return Err(Refusal::Conflict);
        }
        tab.revision.next()?;
        positions[index] = position;
    }
    let revision = layout
        .revision
        .0
        .checked_add(tabs.len() as u64)
        .ok_or(Refusal::Exhausted)?;
    Ok(Selection {
        positions,
        revision: Revision(revision),
    })
}

impl Selection {
    // Reuse the owned request as the ordered receipt. Nothing here can fail.
    fn commit(self, layout: &mut Layout, tabs: &mut [TabVersion], update: impl Fn(&mut Tab)) {
        for (position, member) in self.positions.into_iter().zip(tabs) {
            let tab = &mut layout.tabs[position];
            update(tab);
            member.revision.0 += 1;
            tab.revision = member.revision;
        }
        layout.revision = self.revision;
    }
}

fn commit_move(
    layout: &mut Layout,
    instance: Instance,
    source: SpaceId,
    destination: SpaceId,
    expected: Revision,
    tabs: &mut [TabVersion],
) -> Result<(), Refusal> {
    let selection = check_selection(layout, instance, source, Some(destination), expected, tabs)?;
    let space = (destination != layout.space).then_some(destination);
    selection.commit(layout, tabs, |tab| tab.space = space);
    Ok(())
}

fn park_selection(layout: &Layout, request: &ParkTabs) -> Result<Selection, Refusal> {
    validate_tab_set(&request.tabs)?;
    check_selection(
        layout,
        request.instance,
        request.source,
        None,
        request.layout,
        &request.tabs,
    )
}

/// Resolve the entire reviewed set before reserving its jobs. A later commit
/// must repeat the check: unrelated activity can advance the layout revision.
pub fn check_park_tabs<'a>(
    layout: &'a Layout,
    request: &ParkTabs,
) -> Result<impl Iterator<Item = &'a Tab>, Refusal> {
    deadline(Revision(0), request.seconds)?;
    let selection = park_selection(layout, request)?;
    Ok(selection
        .positions
        .into_iter()
        .take(request.tabs.len())
        .map(move |position| &layout.tabs[position]))
}

pub fn park_tabs(
    layout: &mut Layout,
    mut request: ParkTabs,
    now: Revision,
) -> Result<ParkedTabs, Refusal> {
    let selection = park_selection(layout, &request)?;
    let hold = new_hold(request.operation, now, request.seconds)?;
    selection.commit(layout, &mut request.tabs, |tab| tab.hold = Some(hold));
    Ok(ParkedTabs {
        instance: request.instance,
        source: request.source,
        layout: layout.revision,
        hold,
        tabs: request.tabs,
    })
}

// Each retirement consumes one of the keeper's lifetime decision slots.
pub const MAX_OPERATIONS: usize = 1024;
pub const MAX_PANES: usize = 128;
pub const MAX_SECONDS: u32 = i32::MAX as u32;

pub fn tab_id_in_use(layout: &Layout, id: TabId) -> bool {
    layout.tabs.iter().any(|tab| tab.id == id)
        || layout
            .retired
            .as_ref()
            .is_some_and(|tabs| tabs.iter().any(|t| t.tab == id))
}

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
    if let Some(renames) = layout.renames {
        if layout.spaces.is_empty() || renames.0 == 0 || renames.0 > MAX_OPERATIONS as u64 {
            return Err(Refusal::Invalid);
        }
        revisions += renames.0;
    }
    if let Some(retired) = &layout.retired {
        if retired.len() > MAX_OPERATIONS {
            return Err(Refusal::Invalid);
        }
        for member in retired {
            // A tab starts at one and retiring its final pane advances it.
            if member.revision.0 < 2 || !tabs.insert(member.tab) {
                return Err(Refusal::Invalid);
            }
            revisions = revisions
                .checked_add(member.revision.0)
                .ok_or(Refusal::Invalid)?;
        }
    }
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
        let mut forks = BTreeSet::new();
        for b in &tab.splits {
            if !local.contains(&b.anchor) || explicit != b.fork.is_some() {
                return Err(Refusal::Invalid);
            }
            if let Some(fork) = b.fork
                && (fork.0 < 2 || fork > tab.revision || !forks.insert(fork))
            {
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
    let mut removals = BTreeSet::new();
    let mut operations = BTreeSet::new();
    for closed in &layout.closed {
        let target = closed.target;
        let current = layout
            .tabs
            .iter()
            .find(|t| t.id == closed.tab)
            .map(|t| t.revision)
            .or_else(|| {
                layout
                    .retired
                    .as_ref()?
                    .iter()
                    .find(|t| t.tab == closed.tab)
                    .map(|t| t.revision)
            });
        if target.instance != layout.instance
            || target.occupant.0 == 0
            || !panes.insert(target.pane)
            || !runs.insert(target.run)
            || panes.len() > MAX_PANES
            || !has_space(layout, closed.space)
            || closed.revision.0 < 3
            || current.is_none_or(|r| r < closed.revision)
            || !removals.insert((closed.tab, closed.revision.0))
            || !operations.insert(closed.operation)
            || layout.tasks.is_empty()
        {
            return Err(Refusal::Invalid);
        }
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

pub fn deadline(now: Revision, seconds: Option<u32>) -> Result<Option<Revision>, Refusal> {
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

fn new_hold(operation: OperationId, now: Revision, seconds: Option<u32>) -> Result<Hold, Refusal> {
    Ok(Hold {
        operation,
        accepted_ms: now,
        seconds,
        deadline_ms: deadline(now, seconds)?,
    })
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
        (Change::Park { seconds }, None) => Some(new_hold(request.operation, now, seconds)?),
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
        closed: None,
        stops: Vec::new(),
    })
}
