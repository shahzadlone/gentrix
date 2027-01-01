//! A live keeper can advance its checkpoint arbitrarily often. Retain one
//! final dated cut per displaced keeper separately, never as a launch source.
use super::*;
use std::os::unix::fs::MetadataExt;

const LIMIT: usize = 8;

#[derive(Default, Deserialize)]
#[serde(deny_unknown_fields)]
struct Book {
    // Newest first. Contains no native references, file contents or paths.
    cuts: Vec<SavedLayout>,
}

pub(super) enum Lookup {
    Task(TaskId),
    Target(RecoveryTarget),
}

pub(super) struct Earlier {
    store: Store,
    path: PathBuf,
    identity: (u64, u64),
    generation: Option<u64>,
    index: Vec<EarlierLayout>,
    fallback: bool,
}

fn damaged() -> io::Error {
    io::ErrorKind::InvalidData.into()
}

fn identity(path: &std::path::Path) -> io::Result<(u64, u64)> {
    let meta = path.symlink_metadata()?;
    if !meta.is_dir() || meta.mode() & 0o777 != 0o700 {
        return Err(io::ErrorKind::PermissionDenied.into());
    }
    Ok((meta.dev(), meta.ino()))
}

fn index(book: &Book) -> Vec<EarlierLayout> {
    book.cuts
        .iter()
        .map(|cut| EarlierLayout {
            instance: cut.layout.instance,
            serial: cut.serial,
            saved_unix_ms: cut.saved_unix_ms,
            fallback: cut.fallback,
            spaces: (cut.layout.spaces.len() + 1) as u16,
            tabs: cut.layout.tabs.len() as u16,
            panes: cut
                .layout
                .tabs
                .iter()
                .map(|t| t.targets().count() as u16)
                .sum(),
        })
        .collect()
}

fn read(store: &Store) -> io::Result<(Option<u64>, bool, Book)> {
    let Some(g) = store.load()? else {
        return Ok((None, false, Book::default()));
    };
    let book: Book = decode(g.json.as_bytes()).map_err(|_| damaged())?;
    if book.cuts.is_empty() || book.cuts.len() > LIMIT {
        return Err(damaged());
    }
    let mut previous = None;
    for (i, cut) in book.cuts.iter().enumerate() {
        if cut.serial.0 == 0
            || previous.is_some_and(|s| s <= cut.serial)
            || book.cuts[..i]
                .iter()
                .any(|p| p.layout.instance == cut.layout.instance)
        {
            return Err(damaged());
        }
        gentrix_core::layout::validate(&cut.layout).map_err(|_| damaged())?;
        previous = Some(cut.serial);
    }
    Ok((Some(g.serial), g.fallback, book))
}

impl Earlier {
    pub fn open(
        path: PathBuf,
        current: Instance,
        saved: Option<&SavedLayout>,
        projects: &[Project],
    ) -> io::Result<Self> {
        let store = Store::open(&path)?;
        let (generation, fallback, book) = read(&store)?;
        for cut in &book.cuts {
            if cut.layout.instance == current
                || saved.is_none_or(|s| {
                    cut.serial > s.serial
                        || (cut.serial == s.serial
                            && (cut.layout != s.layout || cut.saved_unix_ms != s.saved_unix_ms))
                })
                || cut
                    .layout
                    .tasks
                    .iter()
                    .filter_map(|t| t.project)
                    .any(|id| !projects.iter().any(|p| p.id == id))
            {
                return Err(damaged());
            }
        }
        Ok(Self {
            store,
            generation,
            fallback,
            index: index(&book),
            identity: identity(&path)?,
            path,
        })
    }

    pub fn check(&self) -> io::Result<()> {
        if identity(&self.path)? != self.identity {
            return Err(damaged());
        }
        Ok(())
    }

    fn book(&self) -> io::Result<Book> {
        self.check()?;
        let (generation, fallback, book) = read(&self.store)?;
        if generation != self.generation || fallback != self.fallback || index(&book) != self.index
        {
            return Err(damaged());
        }
        Ok(book)
    }

    // A crash after sealing history but before publishing the new live layout
    // leaves the same cut in both stores. Only expose the active source then.
    pub fn list(&self, head: Option<Revision>) -> Outcome {
        Outcome::EarlierLayouts {
            entries: self
                .index
                .iter()
                .copied()
                .filter(|e| Some(e.serial) != head)
                .collect(),
            fallback: self.fallback,
        }
    }

    pub fn get(
        &self,
        head: Option<Revision>,
        serial: Revision,
        owner: Instance,
    ) -> io::Result<Option<Box<SavedLayout>>> {
        if head == Some(serial) {
            return Ok(None);
        }
        Ok(self
            .book()?
            .cuts
            .into_iter()
            .find(|cut| cut.serial == serial && cut.layout.instance == owner)
            .map(Box::new))
    }

    // Read both sources under one catalog turn. A torn cutover can leave a
    // second copy of the head in history; it is not another placement.
    pub fn find(
        &self,
        current: Instance,
        address: Lookup,
        head: Option<&SavedLayout>,
    ) -> io::Result<Outcome> {
        let book = self.book()?;
        let mut found = None;
        for cut in head.into_iter().chain(
            book.cuts
                .iter()
                .filter(|s| head.is_none_or(|h| s.serial != h.serial)),
        ) {
            let layout = &cut.layout;
            let mut targets = layout
                .tabs
                .iter()
                .flat_map(Tab::targets)
                .chain(layout.closed.iter().map(|p| p.target));
            let (task, target) = match address {
                Lookup::Task(task) => {
                    let Some(binding) = layout.tasks.iter().find(|b| b.task == task) else {
                        continue;
                    };
                    (
                        task,
                        targets.find(|t| t.run == binding.run).ok_or_else(damaged)?,
                    )
                }
                Lookup::Target(id) => {
                    let Some(target) = targets.find(|t| id.matches(*t)) else {
                        continue;
                    };
                    // Legacy checkpoints without bindings are evidence only.
                    // Never manufacture a task or attach to a newer occupant.
                    let Some(binding) = layout.tasks.iter().find(|b| b.run == target.run) else {
                        return Ok(Outcome::Refused(Refusal::Unsupported));
                    };
                    (binding.task, target)
                }
            };
            if layout.instance == current {
                return Ok(Outcome::Refused(Refusal::Stale));
            }
            if found.is_some() {
                return Ok(Outcome::Refused(Refusal::Ambiguous));
            }
            found = Some(Outcome::RecoveryMatch {
                key: InterruptedKey {
                    task,
                    target,
                    serial: cut.serial,
                },
                earlier: head.is_none_or(|h| h.serial != cut.serial),
                history_fallback: self.fallback,
            });
        }
        Ok(found.unwrap_or(Outcome::Refused(Refusal::Missing)))
    }

    pub fn retain(&mut self, cut: SavedLayout) -> io::Result<()> {
        let mut book = self.book()?;
        if let Some(first) = book.cuts.first_mut()
            && first.serial == cut.serial
        {
            // A failed live publication can add fallback evidence, never
            // change the identity or placement of the already sealed cut.
            if first.layout != cut.layout || first.saved_unix_ms != cut.saved_unix_ms {
                return Err(damaged());
            }
            if *first == cut {
                return Ok(());
            }
            *first = cut;
        } else {
            if book
                .cuts
                .iter()
                .any(|s| s.serial >= cut.serial || s.layout.instance == cut.layout.instance)
            {
                return Err(damaged());
            }
            book.cuts.truncate(LIMIT - 1);
            book.cuts.insert(0, cut);
        }
        // Keep a complete newest prefix. Never trim a tree or its later
        // decisions to fit, and never discard the only cut to make room.
        let mut json = br#"{"cuts":["#.to_vec();
        for (i, item) in book.cuts.iter().enumerate() {
            let before = json.len();
            if i != 0 {
                json.push(b',');
            }
            serde_json::to_writer(&mut json, item)?;
            if json.len() + 2 > gentrix_catalog::checkpoint::MAX_JSON {
                if i == 0 {
                    return Err(io::ErrorKind::StorageFull.into());
                }
                json.truncate(before);
                book.cuts.truncate(i);
                break;
            }
        }
        json.extend_from_slice(b"]}");
        let sealed = self
            .store
            .publish(std::str::from_utf8(&json).map_err(|_| damaged())?)?;
        self.check()?;
        self.generation = Some(sealed.serial);
        self.fallback = false;
        self.index = index(&book);
        Ok(())
    }
}
