//! Personal organization follows a catalog ID, never a basename or a task.
//! Reading the catalog must still work when this optional record is busy.
use super::*;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

pub(crate) mod checkouts;

#[derive(Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
enum Icon {
    Circle,
    Square,
    Diamond,
    Triangle,
    Hexagon,
}

#[derive(Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
enum Color {
    Blue,
    Teal,
    Green,
    Amber,
    Coral,
    Rose,
    Violet,
    Slate,
}

#[derive(Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Mark {
    icon: Icon,
    color: Color,
}

#[derive(Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Details {
    alias: String,
    pinned: bool,
    goal: String,
    tags: Vec<String>,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    group: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    mark: Option<Mark>,
}

// Group paths are labels, not filesystem paths. There are no references
// between nodes: the tree is exactly the prefixes of its members.
fn valid_group(group: &str) -> bool {
    group.is_empty()
        || (group.len() <= 197
            && group.split('/').enumerate().all(|(i, name)| {
                i < 6 && name.len() <= 32 && !matches!(name, "." | "..") && valid_title(name)
            }))
}

impl Details {
    fn valid(&self) -> bool {
        (self.alias.is_empty() || (self.alias.len() <= 80 && valid_title(&self.alias)))
            && (self.goal.is_empty() || valid_title(&self.goal))
            && valid_group(&self.group)
            && self.tags.len() <= 8
            && self.tags.iter().enumerate().all(|(i, tag)| {
                tag.len() <= 32
                    && valid_title(tag)
                    && !tag.contains(',')
                    && !self.tags[..i].contains(tag)
            })
    }
}

// Delivery is a manual classification of saved roots. A missing card is
// unassigned, never inferred from a program, question, branch or exit.
#[derive(Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Column {
    name: String,
    projects: Vec<ProjectId>,
}

fn valid_columns(columns: &[Column]) -> bool {
    if columns.len() > 12 {
        return false;
    }
    let mut cards = std::collections::BTreeSet::new();
    let mut names = std::collections::BTreeSet::new();
    columns.iter().all(|column| {
        column.name.len() <= 48
            && valid_title(&column.name)
            && !column.name.eq_ignore_ascii_case("unassigned")
            && names.insert(column.name.to_lowercase())
            && column
                .projects
                .iter()
                .all(|id| cards.len() < 64 && cards.insert(*id))
    })
}

#[derive(Default, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Book {
    revision: Option<OperationId>,
    v1: BTreeMap<ProjectId, Details>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    visibility: BTreeMap<ProjectId, Visibility>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    order: Vec<ProjectId>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    columns: Vec<Column>,
    #[serde(default, skip_serializing_if = "checkouts::Settings::is_default")]
    checkouts: checkouts::Settings,
}

#[derive(Default, Clone, Copy, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
enum Visibility {
    #[default]
    Shown,
    Hidden,
    Archived,
}

impl Book {
    fn open() -> Result<(private::Record, Self), Refusal> {
        let record = private::ORGANIZATION.try_open().map_err(|e| {
            if e.kind() == io::ErrorKind::WouldBlock {
                Refusal::Busy
            } else {
                Refusal::StorageBlocked
            }
        })?;
        let book: Self = record
            .read()
            .map_err(|_| Refusal::StorageBlocked)?
            .unwrap_or_default();
        if book.v1.len() > 64
            || book.visibility.len() > 64
            || book
                .visibility
                .values()
                .any(|kind| *kind == Visibility::Shown)
            || book.order.len() > 64
            || book
                .order
                .iter()
                .enumerate()
                .any(|(i, id)| book.order[..i].contains(id))
            || !valid_columns(&book.columns)
            || ((!book.v1.is_empty()
                || !book.visibility.is_empty()
                || !book.order.is_empty()
                || !book.columns.is_empty()
                || !book.checkouts.is_default())
                && book.revision.is_none())
            || book
                .v1
                .values()
                .any(|d| !d.valid() || *d == Details::default())
        {
            return Err(Refusal::StorageBlocked);
        }
        Ok((record, book))
    }

    fn pinned(&self, id: ProjectId) -> bool {
        self.v1.get(&id).is_some_and(|info| info.pinned)
    }

    // A newly adopted root has no rank. Keep the original catalog order
    // among new roots and put them after reviewed rows within each group.
    fn rank(&self, id: ProjectId) -> (bool, usize) {
        (
            !self.pinned(id),
            self.order
                .iter()
                .position(|p| *p == id)
                .unwrap_or(usize::MAX),
        )
    }

    fn for_revision(expected: &str) -> Result<(private::Record, Self), Refusal> {
        let expected = if expected == "none" {
            None
        } else {
            Some(expected.parse().map_err(|_| Refusal::Invalid)?)
        };
        let (record, book) = Self::open()?;
        if book.revision != expected {
            return Err(Refusal::Stale);
        }
        Ok((record, book))
    }

    fn save(&mut self, record: private::Record, changed: bool) -> io::Result<Option<OperationId>> {
        if changed {
            self.revision = Some(Client::operation_id()?);
            record.publish(self)?;
        }
        Ok(self.revision)
    }
}

pub(crate) fn list(client: &mut Client) -> io::Result<()> {
    #[derive(Serialize)]
    struct Report<'a> {
        instance: Instance,
        projects: Vec<Entry<'a>>,
        #[serde(rename = "catalogOrder")]
        catalog_order: Vec<ProjectId>,
        organization: Option<Book>,
    }
    let catalog = catalog(client)?;
    let mut projects: Vec<_> = catalog.iter().map(Entry::from).collect();
    let mut catalog_order: Vec<_> = projects.iter().map(|p| p.id).collect();
    let organization = Book::open().ok().map(|(_, mut book)| {
        book.v1.retain(|id, _| projects.iter().any(|p| p.id == *id));
        book.visibility
            .retain(|id, _| projects.iter().any(|p| p.id == *id));
        book.order.retain(|id| catalog_order.contains(id));
        for column in &mut book.columns {
            column.projects.retain(|id| catalog_order.contains(id));
        }
        if !book.v1.is_empty() {
            catalog_order.sort_by_key(|id| !book.pinned(*id));
        }
        if !book.v1.is_empty() || !book.order.is_empty() {
            projects.sort_by_cached_key(|p| book.rank(p.id));
        }
        book
    });
    print_private(&Report {
        instance: client.instance(),
        projects,
        catalog_order,
        organization,
    })
}

pub(crate) fn edit(client: &mut Client, id: &str, expected: &str) -> io::Result<()> {
    #[derive(Deserialize)]
    #[serde(deny_unknown_fields)]
    struct Change {
        root: String,
        details: Details,
    }
    let id = id.parse().map_err(io::Error::other)?;
    let change: Change = match bounded_request(32 << 10) {
        Ok(value) => value,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    if !change.details.valid() {
        return print_outcome(Outcome::Refused(Refusal::Invalid));
    }
    // Do not hold the private lock across a service read. A repaired path
    // keeps its ID but must be reviewed before editing from an older list.
    if !catalog(client)?
        .iter()
        .any(|p| p.id == id && p.root == change.root)
    {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let (record, mut book) = match Book::for_revision(expected) {
        Ok(state) => state,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    let changed = if change.details == Details::default() {
        book.v1.remove(&id).is_some()
    } else if book.v1.get(&id) == Some(&change.details) {
        false
    } else {
        if book.v1.len() >= 64 && !book.v1.contains_key(&id) {
            return print_outcome(Outcome::Refused(Refusal::Exhausted));
        }
        book.v1.insert(id, change.details);
        true
    };
    let revision = book.save(record, changed)?;
    print_private(&serde_json::json!({"project":id, "revision":revision, "changed":changed}))
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Root {
    project: ProjectId,
    root: String,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Order {
    roots: Vec<Root>,
    reset: bool,
}

fn review_roots(roots: &[Root], saved: &[Project]) -> Result<(), Refusal> {
    if roots.is_empty() || roots.len() > 64 {
        return Err(Refusal::Invalid);
    }
    if saved.len() != roots.len() {
        return Err(Refusal::Stale);
    }
    for (i, row) in roots.iter().enumerate() {
        if roots[..i].iter().any(|r| r.project == row.project) {
            return Err(Refusal::Invalid);
        }
        if !saved
            .iter()
            .any(|p| p.id == row.project && p.root == row.root)
        {
            return Err(Refusal::Stale);
        }
    }
    Ok(())
}

pub(crate) fn board(client: &mut Client, expected: &str) -> io::Result<()> {
    #[derive(Serialize, Deserialize)]
    #[serde(deny_unknown_fields)]
    struct Board {
        roots: Vec<Root>,
        columns: Vec<Column>,
    }
    #[derive(Serialize)]
    struct Receipt {
        revision: Option<OperationId>,
        undo: Option<Board>,
    }
    let mut proposed: Board = match bounded_request(CONTROL_MAX) {
        Ok(value) => value,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    if !valid_columns(&proposed.columns) {
        return print_outcome(Outcome::Refused(Refusal::Invalid));
    }
    let saved = catalog(client)?;
    if let Err(reason) = review_roots(&proposed.roots, &saved) {
        return print_outcome(Outcome::Refused(reason));
    }
    let known = |id: &ProjectId| saved.iter().any(|p| p.id == *id);
    if !proposed.columns.iter().flat_map(|c| &c.projects).all(known) {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let (record, mut book) = match Book::for_revision(expected) {
        Ok(state) => state,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    if !book.columns.iter().flat_map(|c| &c.projects).all(known) {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let changed = proposed.columns != book.columns;
    std::mem::swap(&mut proposed.columns, &mut book.columns);
    let revision = book.save(record, changed)?;
    print_private(&Receipt {
        revision,
        undo: changed.then_some(proposed),
    })
}

pub(crate) fn order(client: &mut Client, expected: &str) -> io::Result<()> {
    let mut proposal: Order = match bounded_request(CONTROL_MAX) {
        Ok(order) => order,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    let mut saved = catalog(client)?;
    if let Err(reason) = review_roots(&proposal.roots, &saved) {
        return print_outcome(Outcome::Refused(reason));
    }
    let (record, mut book) = match Book::for_revision(expected) {
        Ok(state) => state,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    if proposal
        .roots
        .windows(2)
        .any(|pair| !book.pinned(pair[0].project) && book.pinned(pair[1].project))
    {
        return print_outcome(Outcome::Refused(Refusal::Invalid));
    }
    if proposal.reset {
        saved.sort_by_key(|p| !book.pinned(p.id));
        if !saved
            .iter()
            .map(|p| p.id)
            .eq(proposal.roots.iter().map(|r| r.project))
        {
            return print_outcome(Outcome::Refused(Refusal::Stale));
        }
    }
    saved.sort_by_cached_key(|p| book.rank(p.id));
    let reset = book.order.is_empty();
    let changed = reset != proposal.reset
        || !saved
            .iter()
            .map(|p| p.id)
            .eq(proposal.roots.iter().map(|r| r.project));
    if changed {
        book.order.clear();
        if !proposal.reset {
            book.order.extend(proposal.roots.iter().map(|r| r.project));
        }
    }
    let revision = book.save(record, changed)?;
    #[derive(Serialize)]
    struct Receipt {
        revision: Option<OperationId>,
        undo: Option<Order>,
    }
    let undo = changed.then(|| {
        proposal.reset = reset;
        for (row, project) in proposal.roots.iter_mut().zip(saved) {
            *row = Root {
                project: project.id,
                root: project.root,
            };
        }
        proposal
    });
    print_private(&Receipt { revision, undo })
}

// The inverse contains only changes actually made. Its revision fences the
// entire operation, including changes in a different Projects window.
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Placement {
    project: ProjectId,
    root: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    visibility: Option<Visibility>,
    #[serde(skip_serializing_if = "Option::is_none")]
    group: Option<String>,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Batch {
    changes: Vec<Placement>,
}

pub(crate) fn update(client: &mut Client, expected: &str, grouping: bool) -> io::Result<()> {
    let mut batch: Batch = match bounded_request(CONTROL_MAX) {
        Ok(batch) => batch,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    if batch.changes.is_empty() || batch.changes.len() > 64 {
        return print_outcome(Outcome::Refused(Refusal::Invalid));
    }
    let saved = catalog(client)?;
    for (i, item) in batch.changes.iter().enumerate() {
        if item.group.is_some() != grouping
            || item.visibility.is_some() == grouping
            || item.group.as_deref().is_some_and(|name| !valid_group(name))
            || batch.changes[..i].iter().any(|p| p.project == item.project)
        {
            return print_outcome(Outcome::Refused(Refusal::Invalid));
        }
        if !saved
            .iter()
            .any(|p| p.id == item.project && p.root == item.root)
        {
            return print_outcome(Outcome::Refused(Refusal::Stale));
        }
    }
    let (record, mut book) = match Book::for_revision(expected) {
        Ok(state) => state,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    batch.changes.retain_mut(|item| {
        if let Some(group) = &mut item.group {
            let details = book.v1.entry(item.project).or_default();
            std::mem::swap(group, &mut details.group);
            let changed = *group != details.group;
            if *details == Details::default() {
                book.v1.remove(&item.project);
            }
            return changed;
        }
        let visibility = item.visibility.as_mut().unwrap();
        let previous = match *visibility {
            Visibility::Shown => book.visibility.remove(&item.project),
            kind => book.visibility.insert(item.project, kind),
        }
        .unwrap_or_default();
        let changed = previous != *visibility;
        *visibility = previous;
        changed
    });
    if book.visibility.len() > 64 || book.v1.len() > 64 {
        return print_outcome(Outcome::Refused(Refusal::Exhausted));
    }
    let revision = book.save(record, !batch.changes.is_empty())?;
    #[derive(Serialize)]
    struct Receipt {
        revision: Option<OperationId>,
        undo: Batch,
    }
    print_private(&Receipt {
        revision,
        undo: batch,
    })
}
