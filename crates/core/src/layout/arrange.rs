use gentrix_protocol::*;

mod history;
pub use history::ArrangementHistory;

// Each split replaces the named leaf with (anchor, target). An occupant can
// appear in many successive anchors, but has exactly one introducing target.
fn replace(tab: &mut Tab, first: Target, second: Target) {
    let rename = |target: &mut Target| {
        if *target == first {
            *target = second;
        } else if *target == second {
            *target = first;
        }
    };
    rename(&mut tab.root);
    for branch in &mut tab.splits {
        rename(&mut branch.target);
        if branch.anchor == first.pane {
            branch.anchor = second.pane;
        } else if branch.anchor == second.pane {
            branch.anchor = first.pane;
        }
    }
}

// Walk the replay backwards, collapsing each pair into its old anchor.
// The representative follows the source even through interleaved subtrees.
fn groups(tab: &Tab, mut pane: PaneId) -> impl Iterator<Item = (usize, Revision, bool)> {
    tab.splits.iter().enumerate().rev().map(move |(i, branch)| {
        if branch.target.pane == pane {
            pane = branch.anchor;
        }
        let fork = branch.fork.unwrap_or(Revision(i as u64 + 2));
        (i, fork, pane == branch.anchor)
    })
}

// If the source is already a direct sibling of this group, its side is
// defined by their shared parent, not the group's own internal division.
fn adjacent(tab: &Tab, pane: PaneId, group: usize) -> Option<Side> {
    let parent = parent(&tab.splits, pane);
    let anchor = tab.splits[group].anchor;
    if parent >= group
        || tab.splits[parent + 1..group]
            .iter()
            .any(|b| b.anchor == anchor)
    {
        return None;
    }
    let branch = tab.splits[parent];
    if branch.anchor == anchor {
        Some(branch.side)
    } else if branch.target.pane == anchor {
        Some(match branch.side {
            Side::Left => Side::Right,
            Side::Right => Side::Left,
            Side::Above => Side::Below,
            Side::Below => Side::Above,
        })
    } else {
        None
    }
}

/// One valid alternative to the pane's current position, for live discovery.
pub fn group_example(tab: &Tab, pane: PaneId) -> Option<(Revision, Side)> {
    if !tab.targets().any(|t| t.pane == pane) {
        return None;
    }
    let (index, fork, _) = groups(tab, pane).find(|&(_, _, contains)| !contains)?;
    let side = if adjacent(tab, pane, index) == Some(Side::Right) {
        Side::Below
    } else {
        Side::Right
    };
    Some((fork, side))
}

/// Transform an already validated tab. Preview and commitment use this same
/// transition. All fallible checks precede changes to the original tree.
pub fn arrange(tab: &mut Tab, expected: Revision, arrangement: Arrangement) -> Result<(), Refusal> {
    if tab.revision != expected {
        return Err(Refusal::Stale);
    }
    if tab.end.is_some() {
        return Err(Refusal::Exited);
    }
    if tab.hold.is_some() || tab.splits.is_empty() {
        return Err(Refusal::Conflict);
    }
    let revision = expected.next()?;
    let target = |id| tab.targets().find(|t| t.pane == id).ok_or(Refusal::Stale);
    match arrangement {
        Arrangement::Rotate => {
            for branch in &mut tab.splits {
                branch.side = match branch.side {
                    Side::Left => Side::Above,
                    Side::Above => Side::Right,
                    Side::Right => Side::Below,
                    Side::Below => Side::Left,
                };
            }
        }
        Arrangement::Swap { first, second } => {
            if first == second {
                return Err(Refusal::Invalid);
            }
            let pair = (target(first)?, target(second)?);
            replace(tab, pair.0, pair.1);
        }
        Arrangement::Place { pane, anchor, side } => {
            if pane == anchor {
                return Err(Refusal::Invalid);
            }
            let source = target(pane)?;
            target(anchor)?;
            promote_sibling(tab, source);
            tab.splits.push(Branch {
                anchor,
                side,
                target: source,
                fork: Some(revision),
            });
        }
        Arrangement::PlaceGroup { pane, fork, side } => {
            let source = target(pane)?;
            if fork.0 < 2 {
                return Err(Refusal::Invalid);
            }
            let (index, _, contains) = groups(tab, pane)
                .find(|&(_, id, _)| id == fork)
                .ok_or(Refusal::Stale)?;
            if contains || adjacent(tab, pane, index) == Some(side) {
                return Err(Refusal::Invalid);
            }
            let removed = promote_sibling(tab, source);
            // Wrap the group's original leaf immediately before its expansion.
            // Its entire subtree replays on that leaf with unchanged fork IDs.
            let at = index - usize::from(removed < index);
            tab.splits.insert(
                at,
                Branch {
                    anchor: tab.splits[at].anchor,
                    side,
                    target: source,
                    fork: Some(revision),
                },
            );
        }
    }
    identify(tab);
    tab.revision = revision;
    Ok(())
}

// The last split mentioning this pane is its immediate parent.
fn parent(splits: &[Branch], pane: PaneId) -> usize {
    splits
        .iter()
        .rposition(|b| b.anchor == pane || b.target.pane == pane)
        .unwrap()
}

// Freeze the original fork ordinals before removing the parent, including
// on an append-only tab. Return its former replay position.
fn promote_sibling(tab: &mut Tab, source: Target) -> usize {
    let parent = parent(&tab.splits, source.pane);
    identify(tab);
    let removed = tab.splits.remove(parent);
    if removed.anchor == source.pane {
        // Only earlier records can name the old pane. Later anchors already
        // name the promoted sibling, whose entire subtree stays intact.
        if tab.root == source {
            tab.root = removed.target;
        }
        for branch in &mut tab.splits[..parent] {
            if branch.target == source {
                branch.target = removed.target;
            }
            if branch.anchor == source.pane {
                branch.anchor = removed.target.pane;
            }
        }
    }
    parent
}

fn identify(tab: &mut Tab) {
    if tab.splits.first().is_some_and(|b| b.fork.is_none()) {
        for (index, branch) in tab.splits.iter_mut().enumerate() {
            branch.fork = Some(Revision(index as u64 + 2));
        }
    }
}

fn transfer_member(
    layout: &Layout,
    version: TabVersion,
    pane: PaneId,
) -> Result<(usize, Target, Option<ProjectId>), Refusal> {
    let (index, tab) = layout
        .tabs
        .iter()
        .enumerate()
        .find(|(_, t)| t.id == version.tab && t.revision == version.revision)
        .ok_or(Refusal::Stale)?;
    if tab.end.is_some() {
        return Err(Refusal::Exited);
    }
    if tab.hold.is_some() {
        return Err(Refusal::Conflict);
    }
    let target = tab
        .targets()
        .find(|t| t.pane == pane && t.instance == layout.instance)
        .ok_or(Refusal::Stale)?;
    // An unbound historical layout is not proof of a projectless launch.
    let project = layout
        .tasks
        .iter()
        .find(|binding| binding.run == target.run)
        .ok_or(Refusal::Stale)?
        .project;
    if tab.targets().any(|other| {
        other != target
            && !layout
                .tasks
                .iter()
                .any(|b| b.run == other.run && b.project == project)
    }) {
        return Err(Refusal::Conflict);
    }
    Ok((index, target, project))
}

/// The keeper supplies a reviewed, drained exit, never a signal receipt.
/// Keep the historical task binding even after its tab moves or retires.
pub fn close_pane(layout: &mut Layout, request: Edit, exit: i32) -> Result<Changed, Refusal> {
    let Change::Close { pane, .. } = request.change else {
        return Err(Refusal::Invalid);
    };
    if request.instance != layout.instance {
        return Err(Refusal::Stale);
    }
    let version = TabVersion {
        tab: request.tab,
        revision: request.expected,
    };
    let (index, target, _) = transfer_member(layout, version, pane)?;
    let tab = &mut layout.tabs[index];
    if tab.splits.is_empty() {
        return Err(Refusal::Conflict);
    }
    let desk = layout.revision.next()?;
    let revision = tab.revision.next()?;
    promote_sibling(tab, target);
    tab.revision = revision;
    layout.revision = desk;
    layout.closed.push(ClosedPane {
        target,
        space: tab.space.unwrap_or(layout.space),
        tab: tab.id,
        revision,
        operation: request.operation,
        exit,
    });
    Ok(Changed {
        instance: request.instance,
        tab: tab.id,
        revision,
        hold: None,
        destination: None,
        closed: Some(pane),
        stops: Vec::new(),
    })
}

/// Move the exact existing occupant. Resolve both ends and all counters
/// before rewriting either tree; a preview uses the same transition.
pub fn transfer_pane(
    layout: &mut Layout,
    request: TransferPane,
) -> Result<TransferredPane, Refusal> {
    if request.instance != layout.instance || request.layout != layout.revision {
        return Err(Refusal::Stale);
    }
    let receipt = request.receipt()?;
    let (source, target, project) = transfer_member(layout, request.source, request.pane)?;
    let origin = &layout.tabs[source];
    if request.retire != origin.splits.is_empty() {
        return Err(Refusal::Conflict);
    }
    if request.retire
        && layout
            .retired
            .as_ref()
            .is_some_and(|tabs| tabs.len() >= super::MAX_OPERATIONS)
    {
        return Err(Refusal::Exhausted);
    }

    // Insert before removing the source so destination indices stay valid
    // even when the source is an earlier tab that will be retired.
    match request.destination {
        PaneDestination::New { tab } => {
            if super::tab_id_in_use(layout, tab) {
                return Err(Refusal::Conflict);
            }
            layout.tabs.push(Tab {
                id: tab,
                space: origin.space,
                revision: receipt.destination.revision,
                root: target,
                splits: Vec::new(),
                hold: None,
                end: None,
            });
        }
        PaneDestination::Beside { tab, anchor, side } => {
            let (index, _, destination_project) = transfer_member(layout, tab, anchor)?;
            if origin.space != layout.tabs[index].space || project != destination_project {
                return Err(Refusal::Conflict);
            }
            let destination = &mut layout.tabs[index];
            identify(destination);
            destination.revision = receipt.destination.revision;
            destination.splits.push(Branch {
                anchor,
                side,
                target,
                fork: Some(destination.revision),
            });
        }
    }
    let retired = layout.retired.get_or_insert_with(Vec::new);
    if request.retire {
        layout.tabs.remove(source);
        retired.push(receipt.source);
    } else {
        let tab = &mut layout.tabs[source];
        promote_sibling(tab, target);
        tab.revision = receipt.source.revision;
    }
    layout.revision = receipt.layout;
    Ok(receipt)
}
