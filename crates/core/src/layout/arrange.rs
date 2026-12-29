use gentrix_protocol::*;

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
            // The last split mentioning this pane is its immediate parent.
            // Promote the sibling, preserving every split below that sibling.
            let parent = tab
                .splits
                .iter()
                .rposition(|b| b.anchor == pane || b.target == source)
                .unwrap();
            identify(tab);
            let removed = tab.splits.remove(parent);
            if removed.anchor == pane {
                // Only records BEFORE the removed fork can name the old pane.
                // Later anchors already name the promoted sibling.
                if tab.root == source {
                    tab.root = removed.target;
                }
                for branch in &mut tab.splits[..parent] {
                    if branch.target == source {
                        branch.target = removed.target;
                    }
                    if branch.anchor == pane {
                        branch.anchor = removed.target.pane;
                    }
                }
            }
            tab.splits.push(Branch {
                anchor,
                side,
                target: source,
                fork: Some(revision),
            });
        }
    }
    identify(tab);
    tab.revision = revision;
    Ok(())
}

fn identify(tab: &mut Tab) {
    if tab.splits[0].fork.is_none() {
        for (index, branch) in tab.splits.iter_mut().enumerate() {
            branch.fork = Some(Revision(index as u64 + 2));
        }
    }
}
