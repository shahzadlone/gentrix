//! A marker is a hint, not a Git registration or an adoption token. Only
//! inspect direct children of the chosen directory, through its descriptor.
use super::*;
use gentrix_local::project::files::{beneath, created, display_control, hash, version};
use serde::Serialize;
use std::{ffi::CString, fs, os::unix::ffi::OsStrExt};

const MAX_ENTRIES: usize = 8192;
const MAX_CANDIDATES: usize = 64;

#[derive(Serialize)]
struct Candidate {
    name: String,
    marker: &'static str,
    state: &'static str,
    existing: Option<ProjectId>,
    pin: Option<String>,
}

#[derive(Serialize)]
#[serde(untagged)]
enum Report {
    List {
        source: String,
        root: String,
        scanned: usize,
        skipped: usize,
        candidates: Vec<Candidate>,
    },
    Review(ProjectReview),
}

struct Scan<'a> {
    instance: Instance,
    parent: ProjectReview,
    dir: fs::File,
    catalog: &'a [Project],
}

impl Scan<'_> {
    fn observe(&self, name: String) -> Result<(Candidate, ProjectReview), Refusal> {
        if name.is_empty()
            || name.starts_with('.')
            || name.contains('/')
            || name.chars().any(display_control)
        {
            return Err(Refusal::Invalid);
        }
        let component = CString::new(name.as_bytes()).map_err(|_| Refusal::Invalid)?;
        let child = beneath(&self.dir, &component)?;
        let marker = beneath(&child, c".git")?
            .metadata()
            .map_err(|_| Refusal::Stale)?;
        let kind = if marker.is_dir() {
            "directory"
        } else if marker.is_file() {
            "file"
        } else {
            return Err(Refusal::Invalid);
        };
        let path = format!("{}/{}", self.parent.root.trim_end_matches('/'), name);
        let (review, identity) = project::review_directory(path, &child)?;
        if review.root != review.source {
            return Err(Refusal::Stale);
        }
        let saved = self
            .catalog
            .iter()
            .find(|p| p.root == review.root || p.identity == identity);
        let state = match saved {
            Some(p) if p.root == review.root && p.identity == identity => "saved",
            Some(_) => "conflict",
            None => "new",
        };
        let pin = if saved.is_none() {
            Some(hash((
                "gentrix.discovery.v1",
                self.instance,
                &self.parent.review,
                &review.review,
                kind,
                created(&marker)?,
                version(&marker),
            ))?)
        } else {
            None
        };
        Ok((
            Candidate {
                name,
                marker: kind,
                state,
                existing: saved.map(|p| p.id),
                pin,
            },
            review,
        ))
    }

    fn list(self) -> Result<Report, Refusal> {
        let mut candidates = Vec::new();
        let mut scanned = 0;
        let mut skipped = 0;
        let entries = fs::read_dir(project::descriptor(&self.dir)).map_err(|_| Refusal::Denied)?;
        for entry in entries {
            if scanned == MAX_ENTRIES {
                return Err(Refusal::Exhausted);
            }
            scanned += 1;
            let entry = entry.map_err(|_| Refusal::Offline)?;
            let name = entry.file_name();
            if name.as_bytes().starts_with(b".") {
                skipped += 1;
                continue;
            }
            let kind = entry.file_type().map_err(|_| Refusal::Stale)?;
            if !kind.is_dir() {
                skipped += usize::from(kind.is_symlink());
                continue;
            }
            let Ok(name) = name.into_string() else {
                skipped += 1;
                continue;
            };
            match self.observe(name) {
                Ok((row, _)) => {
                    if candidates.len() == MAX_CANDIDATES {
                        return Err(Refusal::Exhausted);
                    }
                    candidates.push(row);
                }
                Err(Refusal::Missing) => (), // ordinary directory with no marker
                Err(Refusal::Denied | Refusal::Invalid | Refusal::Unsupported) => skipped += 1,
                Err(reason) => return Err(reason),
            }
        }
        candidates.sort_unstable_by(|a, b| a.name.cmp(&b.name));
        Ok(Report::List {
            source: self.parent.source,
            root: self.parent.root,
            scanned,
            skipped,
            candidates,
        })
    }
}

fn snapshot(
    instance: Instance,
    catalog: &[Project],
    path: String,
    selection: Option<(&str, &str)>,
) -> Result<Report, Refusal> {
    let (parent, identity) = project::review(path)?;
    let dir = project::pin_directory(&parent.root, identity)?;
    let scan = Scan {
        instance,
        parent,
        dir,
        catalog,
    };
    if let Some((name, pin)) = selection {
        let (candidate, review) = scan.observe(name.to_owned()).map_err(|_| Refusal::Stale)?;
        if candidate.pin.as_deref() != Some(pin) {
            return Err(Refusal::Stale);
        }
        Ok(Report::Review(review))
    } else {
        scan.list()
    }
}

pub(crate) fn run(client: &mut Client, path: &str, args: &[String]) -> io::Result<()> {
    let selection = match args {
        [] => None,
        [flag, name, pin] if flag == "--review" => Some((name.as_str(), pin.as_str())),
        _ => return Err(invalid()),
    };
    let catalog = catalog(client)?;
    let report = match snapshot(client.instance(), &catalog, source(path)?, selection) {
        Ok(report) => report,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    if super::catalog(client)? != catalog {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    print_private(&report)
}
