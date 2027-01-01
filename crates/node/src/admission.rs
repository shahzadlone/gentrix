//! Durable admission fails closed. A verified keeper remains independently
//! available for inspection and already-running terminals in recovery mode.
use super::*;
use std::{
    collections::{HashMap, HashSet},
    fs,
    io::ErrorKind,
    os::unix::fs::MetadataExt,
};

pub(super) fn fault(error: &io::Error) -> StorageFault {
    match error.kind() {
        ErrorKind::StorageFull | ErrorKind::QuotaExceeded => StorageFault::Full,
        ErrorKind::WouldBlock => StorageFault::Locked,
        ErrorKind::PermissionDenied | ErrorKind::ReadOnlyFilesystem => StorageFault::Access,
        ErrorKind::InvalidData | ErrorKind::NotADirectory => StorageFault::Damaged,
        _ => StorageFault::Unavailable,
    }
}

pub(super) struct Storage {
    pub db: Catalog,
    pub store: Store,
    pub earlier: earlier::Earlier,
    pub roots: Roots,
    pub head: Option<Revision>,
    pub projects: Vec<Project>,
    pub project_heads: HashMap<ProjectId, OperationId>,
    pub links: history_link::Index,
    pub exits: exits::Ledger,
    pub rescues: journal::Rescues,
    pub pending: Vec<PendingOperation>,
    // The previous keeper cannot publish new receipts on this node. Never
    // promote a pending reservation or choose between conflicting openings.
    openings: HashMap<RunId, Option<(Target, OperationId)>>,
    later: Vec<LaterDecision>,
}

fn identity(dir: &std::path::Path) -> io::Result<[(u64, u64); 3]> {
    let mut result = [(0, 0); 3];
    for (slot, path) in
        result
            .iter_mut()
            .zip([dir.to_owned(), dir.join("catalog"), dir.join("layouts")])
    {
        let meta = path.symlink_metadata()?;
        if !meta.is_dir() || meta.mode() & 0o777 != 0o700 {
            return Err(ErrorKind::PermissionDenied.into());
        }
        *slot = (meta.dev(), meta.ino());
    }
    Ok(result)
}

#[derive(Clone)]
pub(super) struct Roots {
    root: PathBuf,
    identity: [(u64, u64); 3],
}

impl Roots {
    fn check(&self) -> io::Result<()> {
        if identity(&self.root)? != self.identity {
            return Err(ErrorKind::InvalidData.into());
        }
        Ok(())
    }

    pub fn capacity(&self) -> io::Result<Outcome> {
        use gentrix_catalog::footprint::capacity;
        self.check()?;
        let catalog = capacity(&self.root.join("catalog"), self.identity[1])?;
        let layouts = capacity(&self.root.join("layouts"), self.identity[2])?;
        self.check()?;
        Ok(Outcome::Capacity { catalog, layouts })
    }

    pub fn footprint(&self) -> io::Result<Outcome> {
        use gentrix_catalog::footprint::measure;
        self.check()?;
        let catalog = measure(&self.root.join("catalog"), self.identity[1])?;
        let layouts = measure(&self.root.join("layouts"), self.identity[2])?;
        self.check()?;
        Ok(Outcome::Footprint { catalog, layouts })
    }
}

impl Storage {
    pub fn check(&self) -> io::Result<()> {
        self.roots.check()?;
        self.earlier.check()
    }
    pub fn interrupted(&self, instance: Instance, key: InterruptedKey) -> io::Result<Outcome> {
        Ok(self.evidence(instance, key, self.snapshot()?.as_deref()))
    }
    pub fn evidence(
        &self,
        instance: Instance,
        key: InterruptedKey,
        saved: Option<&SavedLayout>,
    ) -> Outcome {
        let stale = Outcome::Refused(Refusal::Stale);
        let Some(saved) = saved else {
            return stale;
        };
        let layout = &saved.layout;
        if layout.instance == instance
            || key.target.instance != layout.instance
            || key.serial != saved.serial
        {
            return stale;
        }
        let Some(binding) = layout
            .tasks
            .iter()
            .find(|b| b.task == key.task && b.run == key.target.run)
        else {
            return stale;
        };
        let placement = if let Some(pane) = layout.closed.iter().find(|p| p.target == key.target) {
            InterruptedPlacement::Removed {
                operation: pane.operation,
                exit: pane.exit,
            }
        } else if let Some(tab) = layout
            .tabs
            .iter()
            .find(|t| t.targets().any(|t| t == key.target))
        {
            if let Some(end) = tab.end {
                InterruptedPlacement::Ended(end)
            } else if let Some(hold) = tab.hold {
                InterruptedPlacement::Parked(hold.operation)
            } else {
                InterruptedPlacement::Open
            }
        } else {
            return stale;
        };
        let launch_operation = self
            .openings
            .get(&key.target.run)
            .copied()
            .flatten()
            .filter(|(target, _)| *target == key.target)
            .map(|(_, op)| op);
        Outcome::Interrupted(Box::new(InterruptedEvidence {
            key,
            saved_unix_ms: saved.saved_unix_ms,
            fallback: saved.fallback,
            placement,
            project: binding.project,
            launch_operation,
            references: Some(self.links.references(key.task, key.target, binding.project)),
            later: saved.later.iter().find(|d| d.target == key.target).copied(),
            observed_loss: saved
                .observed_losses
                .iter()
                .find(|f| f.target == key.target)
                .copied(),
            observed_exit: saved
                .observed_exits
                .iter()
                .find(|f| f.target == key.target)
                .copied(),
        }))
    }

    pub fn snapshot(&self) -> io::Result<Option<Box<SavedLayout>>> {
        let mut current = saved(&self.store)?;
        if current.as_ref().map(|s| s.serial) != self.head {
            return Err(ErrorKind::InvalidData.into());
        }
        if let Some(saved) = &mut current
            && self
                .later
                .first()
                .is_some_and(|d| d.target.instance == saved.layout.instance)
        {
            saved.later.clone_from(&self.later);
        }
        if let Some(saved) = &mut current
            && !self.openings.is_empty()
        {
            // Do not mutate a hot snapshot or attach facts to an unconfirmed
            // or ambiguous opening. Removed panes already carry final status.
            for fact in saved.layout.tabs.iter().flat_map(Tab::targets)
                .filter(|target| matches!(self.openings.get(&target.run), Some(Some((original, _))) if original == target))
                .filter_map(|target| self.exits.previous(target)) {
                saved.observed_exits.extend(fact.exit());
                saved.observed_losses.extend(fact.loss());
            }
        }
        Ok(current)
    }
}

pub(super) fn open(
    instance: Instance,
    operations: Vec<(OperationId, [u8; 32])>,
) -> io::Result<Storage> {
    let dir = env::var_os("XDG_STATE_HOME")
        .filter(|s| !s.is_empty())
        .map(PathBuf::from)
        .or_else(|| env::var_os("HOME").map(|h| PathBuf::from(h).join(".local/state")))
        .ok_or_else(|| io::Error::other("set XDG_STATE_HOME"))?
        .join("gentrix");
    open_at(dir, instance, operations)
}

pub(super) fn open_at(
    dir: PathBuf,
    instance: Instance,
    operations: Vec<(OperationId, [u8; 32])>,
) -> io::Result<Storage> {
    let damaged = || {
        io::Error::new(
            ErrorKind::InvalidData,
            "incomplete or divergent private state",
        )
    };
    if !dir.is_absolute() {
        return Err(ErrorKind::PermissionDenied.into());
    }
    if !operations.is_empty() && !dir.try_exists()? {
        return Err(damaged());
    }
    private_dir(&dir)?;
    let catalog = dir.join("catalog");
    let layouts = dir.join("layouts");
    // Only absence of all evidence permits initialization. Never create an
    // empty half beside a surviving generation or an unfamiliar schema.
    if !operations.is_empty() || fs::read_dir(&dir)?.next().transpose()?.is_some() {
        identity(&dir).map_err(|e| {
            if e.kind() == ErrorKind::NotFound {
                damaged()
            } else {
                e
            }
        })?;
        if !catalog.join("format").try_exists()? {
            return Err(damaged());
        }
    }
    let store = Store::open(&layouts)?;
    let checkpoint = saved(&store)?;
    let mut missing: HashMap<_, _> = operations.into_iter().collect();
    let mut needs_checkpoint = false;
    let mut has_layout_intent = false;
    let mut node_only = HashSet::new();
    let mut file_projects = HashSet::new();
    let mut projects = Vec::new();
    let mut project_heads = HashMap::new();
    let mut rescues = journal::Rescues::new();
    let mut pending = Vec::new();
    let prior = checkpoint
        .as_ref()
        .map(|s| s.layout.instance)
        .filter(|i| *i != instance);
    let mut openings = HashMap::new();
    let mut exits = exits::Ledger::default();
    let mut decisions = retirement::History::default();
    let mut links = history_link::Index::default();
    let db = Catalog::open_checked(&catalog, |record| {
        let intent = Intent::parse(&record.intent)?;
        let operation = record
            .operation
            .parse::<OperationId>()
            .map_err(|_| damaged())?;
        if intent.for_keeper() {
            has_layout_intent = true;
            if let Some(digest) = missing.remove(&operation)
                && (intent.instance != instance || intent.digest != digest)
            {
                return Err(damaged());
            }
        } else {
            // Node-only operations can never satisfy a keeper witness, an
            // outstanding hold, or explain the presence of a layout.
            node_only.insert(operation);
        }
        if let Some(project) = intent.file_create {
            file_projects.insert(project);
        }
        if let Some(body) = record.receipt {
            let (outcome, terminal) = retirement::read(&body, &intent, operation)?;
            match outcome {
                Outcome::Changed(changed) if Some(changed.instance) == prior => {
                    needs_checkpoint = true;
                    decisions.observe(
                        &checkpoint.as_ref().unwrap().layout,
                        operation,
                        &changed,
                        terminal,
                    )?;
                }
                Outcome::GentsLinked(link) => {
                    needs_checkpoint = true;
                    links.remember_gents(&link)?;
                }
                Outcome::SavedFolder(link) => {
                    needs_checkpoint = true;
                    links.remember(&link, history_link::Kind::Folder)?;
                }
                Outcome::Adopted(p) => {
                    projects::check(&projects, &p).map_err(|_| damaged())?;
                    project_heads.insert(p.id, operation);
                    projects.push(p);
                }
                Outcome::ProjectRelocated(change) => {
                    let index = projects::move_index(&projects, &project_heads, &change)
                        .map_err(|_| damaged())?;
                    project_heads.insert(change.project.id, operation);
                    projects[index].root = change.root;
                }
                Outcome::Refused(_) | Outcome::GentsReordered(_) | Outcome::FileCreated(_) => {
                    return Ok(());
                }
                Outcome::Opened(target) => {
                    needs_checkpoint = true;
                    if Some(target.instance) == prior || target.instance == instance {
                        exits.restore(target, operation, record.observation, instance)?;
                    }
                    // Older cuts still resolve their original launch receipt.
                    if target.instance != instance {
                        openings
                            .entry(target.run)
                            .and_modify(|entry| *entry = None)
                            .or_insert(Some((target, operation)));
                    }
                }
                _ => needs_checkpoint = true,
            }
        } else if intent.adoption.is_some() || intent.history_link || intent.relocation {
            return Err(damaged());
        } else {
            if Some(intent.instance) == prior
                && let Some(scope) = intent.retirement
            {
                decisions.unresolved(&checkpoint.as_ref().unwrap().layout, operation, scope);
            }
            pending.push(PendingOperation {
                operation,
                instance: intent.instance,
                same_keeper: intent.instance == instance,
            });
        }
        if let Some(key) = intent.rescue {
            if key.hold() == operation || key.occupied(&rescues) {
                return Err(damaged());
            }
            rescues.insert(key, operation);
        }
        Ok(())
    })?;
    if !missing.is_empty()
        || file_projects
            .iter()
            .any(|id| !projects.iter().any(|p| p.id == *id))
        || rescues
            .keys()
            .any(|key| !db.contains(key.hold()) || node_only.contains(&key.hold()))
        || (needs_checkpoint && checkpoint.is_none())
        || (checkpoint.is_some() && !has_layout_intent)
        || checkpoint.as_ref().is_some_and(|saved| {
            saved
                .layout
                .tasks
                .iter()
                .filter_map(|t| t.project)
                .any(|id| !projects.iter().any(|p| p.id == id))
        })
    {
        return Err(damaged());
    }
    let earlier = earlier::Earlier::open(
        catalog.join("recovery"),
        instance,
        checkpoint.as_deref(),
        &projects,
    )?;
    Ok(Storage {
        db,
        store,
        earlier,
        roots: Roots {
            identity: identity(&dir)?,
            root: dir,
        },
        head: checkpoint.map(|c| c.serial),
        projects,
        project_heads,
        rescues,
        pending,
        openings,
        later: decisions.finish(),
        links,
        exits,
    })
}
