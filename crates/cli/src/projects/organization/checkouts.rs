//! A personal lens over saved projects. Neither a group key nor its suggested
//! start folder is an address that the keeper will accept for a launch.
use super::*;
use crate::checkout::grouping::{Evidence, observe};
use gentrix_local::project::files::hash;
use serde::de::{Error, MapAccess, Visitor};

#[derive(Default, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Mode {
    #[default]
    Separate,
    Repository,
    Relative,
}

#[derive(Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Settings {
    mode: Mode,
    #[serde(deserialize_with = "exceptions")]
    exceptions: BTreeMap<ProjectId, Mode>,
}

// An explicit exception matching today's default must still win tomorrow.
// Do not allow two choices for the same ID (even via JSON escapes).
fn exceptions<'de, D: serde::Deserializer<'de>>(
    d: D,
) -> Result<BTreeMap<ProjectId, Mode>, D::Error> {
    struct Exceptions;
    impl<'de> Visitor<'de> for Exceptions {
        type Value = BTreeMap<ProjectId, Mode>;
        fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
            f.write_str("one grouping mode per project ID")
        }
        fn visit_map<M: MapAccess<'de>>(self, mut map: M) -> Result<Self::Value, M::Error> {
            let mut result = BTreeMap::new();
            while let Some((id, mode)) = map.next_entry()? {
                if result.len() == 64 || result.insert(id, mode).is_some() {
                    return Err(M::Error::custom("duplicate or excess project"));
                }
            }
            Ok(result)
        }
    }
    d.deserialize_map(Exceptions)
}

impl Settings {
    pub(super) fn is_default(&self) -> bool {
        self.mode == Mode::Separate && self.exceptions.is_empty()
    }

    fn known(&self, projects: &[Project]) -> bool {
        self.exceptions
            .keys()
            .all(|id| projects.iter().any(|p| p.id == *id))
    }
}

fn digest(domain: &str, data: &impl Serialize) -> io::Result<String> {
    hash(("gentrix.checkout-groups.v1", domain, data)).map_err(|_| invalid())
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Row<'a> {
    project: ProjectId,
    root: &'a str,
    mode: Mode,
    group: String,
    default_project: ProjectId,
    start: &'a str,
    state: &'static str,
    checkout: Option<&'a str>,
    common: Option<&'a str>,
    relative: Option<&'a str>,
    repository: Option<&'a str>,
}

fn grouped<'a>(
    saved: &'a [Project],
    observations: &'a [Evidence],
    settings: &Settings,
) -> io::Result<Vec<Row<'a>>> {
    let mut rows = Vec::with_capacity(saved.len());
    let mut starts = BTreeMap::new();
    for (p, seen) in saved.iter().zip(observations) {
        let mode = settings
            .exceptions
            .get(&p.id)
            .copied()
            .unwrap_or(settings.mode);
        let repository = seen.repository.as_deref();
        let relative = seen.relative.as_deref();
        let group = match (mode, repository, relative) {
            // Relative grouping at the root and repository-wide grouping
            // deliberately share a key; a child can opt into its root.
            (Mode::Relative, Some(repo), Some(path)) if !path.is_empty() => {
                digest("subfolder", &(repo, path))?
            }
            (Mode::Repository | Mode::Relative, Some(repo), Some(_)) => {
                digest("repository", &repo)?
            }
            _ => digest("project", &p.id)?,
        };
        if mode != Mode::Separate && relative == Some("") {
            starts.entry(repository).or_insert(p);
        }
        rows.push(Row {
            project: p.id,
            root: &p.root,
            mode,
            group,
            default_project: p.id,
            start: &p.root,
            state: seen.state,
            checkout: seen.checkout.as_deref(),
            common: seen.common.as_deref(),
            relative,
            repository,
        });
    }
    // Do not nominate an arbitrary sibling subfolder. Only a registered
    // root in this same group is eligible to stand in for a member.
    for row in &mut rows {
        if (row.mode == Mode::Repository
            || (row.mode == Mode::Relative && row.relative == Some("")))
            && let Some(start) = starts.get(&row.repository)
        {
            row.default_project = start.id;
            row.start = &start.root;
        }
    }
    Ok(rows)
}

#[derive(Serialize)]
struct Report<'a> {
    instance: Instance,
    revision: Option<OperationId>,
    settings: &'a Settings,
    pin: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    review: Option<String>,
    projects: Vec<Row<'a>>,
}

pub(crate) fn show(client: &mut Client, change: Option<(bool, &str)>) -> io::Result<()> {
    if !client.supports("project.inspect") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let proposal: Option<Settings> = if change.is_some() {
        match bounded_request(16 << 10) {
            Ok(settings) => Some(settings),
            Err(reason) => return print_outcome(Outcome::Refused(reason)),
        }
    } else {
        None
    };
    let instance = client.instance();
    let saved = catalog(client)?;
    if proposal
        .as_ref()
        .is_some_and(|s| saved.is_empty() || !s.known(&saved))
    {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    // Never hold the organization lock while checking another filesystem
    // or waiting on the keeper. A partial inventory cannot authorize Save.
    let deadline = Instant::now() + Duration::from_secs(3);
    let mut observations = Vec::with_capacity(saved.len());
    for project in &saved {
        observations.push(observe(project));
        if Instant::now() >= deadline {
            return print_outcome(Outcome::Refused(Refusal::Exhausted));
        }
    }
    if catalog(client)? != saved {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let (record, mut book) = match Book::open() {
        Ok(pair) => pair,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    if !book.checkouts.known(&saved) {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let pin = digest(
        "catalog",
        &(
            instance,
            &saved,
            &observations,
            book.revision,
            &book.checkouts,
        ),
    )?;
    let mut review = None;
    if let (Some((save, expected)), Some(proposed)) = (change, proposal) {
        let token = digest("save", &(&pin, &proposed))?;
        if expected != if save { &token } else { &pin } {
            return print_outcome(Outcome::Refused(Refusal::Stale));
        }
        if save {
            let changed = proposed != book.checkouts;
            #[derive(Serialize)]
            struct Receipt {
                instance: Instance,
                revision: Option<OperationId>,
                changed: bool,
                settings: Settings,
            }
            book.checkouts = proposed;
            let revision = book.save(record, changed)?;
            return print_private(&Receipt {
                instance,
                revision,
                changed,
                settings: book.checkouts,
            });
        }
        review = Some(token);
        book.checkouts = proposed;
    }
    drop(record);
    print_private(&Report {
        instance,
        revision: book.revision,
        settings: &book.checkouts,
        pin,
        review,
        projects: grouped(&saved, &observations, &book.checkouts)?,
    })
}
