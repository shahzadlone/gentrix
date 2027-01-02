//! On-demand filename lookup. Do not open file contents, follow a link or
//! persist an index. A result can only be used through a fresh version check.
use super::*;
use gentrix_local::project::files::{beneath, created, stamp, version};
use gentrix_protocol::FileKey as Key;

const MAX_VISITS: usize = 32_768;
const MAX_FOLDERS: usize = 512;
// The Files tree can reveal one 128-entry page at each level.
const MAX_COMPONENTS: usize = 16;
// Even escaped 4095-byte control names fit the private response budget.
const MAX_RESULTS: usize = 32;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Search {
    query: String,
    #[serde(default)]
    hidden: bool,
}

#[derive(Serialize)]
struct Hit {
    display: String,
    key: Key,
    size: Revision,
}

#[derive(Serialize)]
pub(super) struct Results<'a> {
    project: ProjectId,
    root: &'a str,
    hidden: bool,
    matches: Vec<Hit>,
    skipped: usize,
    limited: bool,
}

struct Scan<'a> {
    project: &'a Project,
    root: File,
    query: String,
    remaining: usize,
    folders: usize,
    results: Results<'a>,
}

impl Scan<'_> {
    fn inspect(&mut self, prefix: &mut Vec<u8>, depth: usize) -> Result<(), Refusal> {
        if self.folders == MAX_FOLDERS {
            return Err(Refusal::Exhausted);
        }
        self.folders += 1;
        let path = if prefix.is_empty() {
            None
        } else {
            Some(CString::new(prefix.as_slice()).map_err(|_| Refusal::Invalid)?)
        };
        let dir = match &path {
            Some(path) => beneath(&self.root, path)?,
            None => self.root.try_clone().map_err(|_| Refusal::Offline)?,
        };
        let before = dir.metadata().map_err(|_| Refusal::Stale)?;
        if !before.is_dir() {
            return Err(Refusal::Stale);
        }
        if path.is_some() {
            // A folder that cannot be identified cannot be browsed either.
            created(&before)?;
            prefix.push(b'/');
        }
        let (entries, _) = names(&dir, self.results.hidden, &mut self.remaining)?;
        let folders = entries.partition_point(|(leaf, _, _)| !leaf);
        let len = prefix.len();
        // Prefer nearer matches before descending into each sorted subtree.
        for (leaf, name, link) in entries[folders..].iter().chain(&entries[..folders]) {
            if *link {
                continue;
            }
            if len + name.len() >= 4096 || (!leaf && depth + 1 == MAX_COMPONENTS) {
                self.results.skipped += 1;
                continue;
            }
            prefix.truncate(len);
            prefix.extend_from_slice(name.as_bytes());
            let result = if *leaf {
                self.candidate(prefix)
            } else {
                self.inspect(prefix, depth + 1)
            };
            match result {
                Ok(()) => (),
                Err(Refusal::Denied | Refusal::Unsupported) => self.results.skipped += 1,
                Err(Refusal::Exhausted) => self.results.limited = true,
                Err(reason) => return Err(reason),
            }
            // Unwind through the identity checks even for a partial scan.
            if self.results.limited {
                break;
            }
        }
        let after = directory(&self.root, path.as_ref())?
            .metadata()
            .map_err(|_| Refusal::Stale)?;
        if version(&before) != version(&after) {
            return Err(Refusal::Stale);
        }
        Ok(())
    }

    fn candidate(&mut self, path: &[u8]) -> Result<(), Refusal> {
        let display = Name::display(path);
        if !display.to_lowercase().contains(&self.query) {
            return Ok(());
        }
        let relative = CString::new(path).map_err(|_| Refusal::Invalid)?;
        let meta = beneath(&self.root, &relative)?
            .metadata()
            .map_err(|_| Refusal::Stale)?;
        if !meta.is_file() || meta.nlink() != 1 {
            return Ok(());
        }
        if self.results.matches.len() == MAX_RESULTS {
            return Err(Refusal::Exhausted);
        }
        let path = STANDARD.encode(path);
        let version = stamp(self.project, &path, &meta)?;
        self.results.matches.push(Hit {
            display,
            key: Key { path, version },
            size: Revision(meta.len()),
        });
        Ok(())
    }
}

pub(super) fn search(project: &Project) -> Result<Results<'_>, Refusal> {
    let Search { query, hidden } = request()?;
    if query.trim().is_empty() || query.chars().count() > 256 || query.contains(char::is_control) {
        return Err(Refusal::Invalid);
    }
    let mut scan = Scan {
        project,
        root: project::pin(project)?,
        query: query.to_lowercase(),
        remaining: MAX_VISITS,
        folders: 0,
        results: Results {
            project: project.id,
            root: &project.root,
            hidden,
            matches: Vec::new(),
            skipped: 0,
            limited: false,
        },
    };
    match scan.inspect(&mut Vec::new(), 0) {
        Ok(()) => (),
        Err(Refusal::Exhausted) => scan.results.limited = true,
        Err(reason) => return Err(reason),
    }
    project::pin(project).map_err(|_| Refusal::Stale)?;
    Ok(scan.results)
}
