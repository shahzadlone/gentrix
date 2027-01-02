//! Local file metadata and explicit private reads. Never interpret path bytes
//! as a pathspec, a URL, a shell command or a path outside the saved root.
mod archive;
mod find;
mod photo;
pub(super) mod snapshot;
use super::*;
use crate::project_file::{Name, Regular, request};
use base64::{Engine, engine::general_purpose::STANDARD};
use gentrix_local::project::{
    self,
    files::{beneath, decode, hash, stamp, version},
};
use gentrix_protocol::FileKey as Key;
use serde::{Deserialize, Serialize};
use std::{
    ffi::{CString, OsString},
    fs::{self, File},
    os::unix::{ffi::OsStrExt, fs::MetadataExt},
};

const PAGE: usize = 128;
const MAX_ENTRIES: usize = 8192;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Query {
    folder: Option<Key>,
    #[serde(default)]
    hidden: bool,
    #[serde(default)]
    offset: usize,
    revision: Option<String>,
    around: Option<String>,
}

#[derive(Serialize)]
struct Entry {
    name: Name,
    kind: &'static str,
    key: Option<Key>,
    size: Option<Revision>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Page<'a> {
    project: ProjectId,
    root: &'a str,
    folder: Option<Key>,
    revision: String,
    hidden: bool,
    hidden_count: usize,
    offset: usize,
    total: usize,
    entries: Vec<Entry>,
}

#[derive(Serialize)]
struct Observation<T> {
    project: ProjectId,
    selection: Key,
    #[serde(flatten)]
    evidence: T,
}

fn entry(
    project: &Project,
    dir: &File,
    prefix: &[u8],
    name: OsString,
    link: bool,
) -> Result<Entry, Refusal> {
    let raw = name.as_bytes();
    let mut entry = Entry {
        name: Name::new(raw)?,
        key: None,
        kind: "unavailable",
        size: None,
    };
    if link {
        entry.kind = "symlink";
        return Ok(entry);
    }
    if prefix.len() + raw.len() >= 4096 {
        return Ok(entry);
    }
    let relative = CString::new(raw).map_err(|_| Refusal::Invalid)?;
    let handle = match beneath(dir, &relative) {
        Ok(file) => file,
        Err(Refusal::Missing | Refusal::Stale) => return Err(Refusal::Stale),
        Err(_) => return Ok(entry),
    };
    let Ok(meta) = handle.metadata() else {
        return Ok(entry);
    };
    entry.kind = if meta.is_dir() {
        "folder"
    } else if meta.is_file() {
        entry.size = Some(Revision(meta.len()));
        if meta.nlink() != 1 {
            "hardlink"
        } else {
            "file"
        }
    } else {
        "special"
    };
    if matches!(entry.kind, "file" | "folder") {
        let path = if prefix.is_empty() {
            entry.name.bytes.clone()
        } else {
            STANDARD.encode([prefix, raw].concat())
        };
        entry.key = Some(Key {
            version: stamp(project, &path, &meta)?,
            path,
        });
    }
    Ok(entry)
}

fn directory(root: &File, path: Option<&CString>) -> Result<File, Refusal> {
    match path {
        Some(path) => beneath(root, path).map_err(|_| Refusal::Stale),
        None => root.try_clone().map_err(|_| Refusal::Offline),
    }
}

type Listing = Vec<(bool, OsString, bool)>;

fn names(dir: &File, hidden: bool, remaining: &mut usize) -> Result<(Listing, usize), Refusal> {
    let mut names = Vec::new();
    let mut hidden_count = 0;
    let stream = fs::read_dir(project::descriptor(dir)).map_err(|_| Refusal::Denied)?;
    for (n, item) in stream.enumerate() {
        if n == MAX_ENTRIES || *remaining == 0 {
            return Err(Refusal::Exhausted);
        }
        *remaining -= 1;
        let item = item.map_err(|_| Refusal::Offline)?;
        let name = item.file_name();
        if name == ".git" {
            continue;
        }
        if name.as_bytes().starts_with(b".") {
            hidden_count += 1;
            if !hidden {
                continue;
            }
        }
        let ty = item.file_type().map_err(|_| Refusal::Stale)?;
        names.push((!ty.is_dir(), name, ty.is_symlink()));
    }
    names.sort_unstable();
    Ok((names, hidden_count))
}

fn inspect(project: &Project) -> Result<Page<'_>, Refusal> {
    let Query {
        folder,
        hidden,
        mut offset,
        revision,
        around,
    } = request()?;
    let wanted = if let Some(name) = around {
        let raw = STANDARD.decode(name).map_err(|_| Refusal::Invalid)?;
        if offset != 0
            || revision.is_some()
            || matches!(raw.as_slice(), b"" | b"." | b".." | b".git")
            || raw.contains(&b'/')
            || raw.contains(&0)
        {
            return Err(Refusal::Invalid);
        }
        Some(raw)
    } else {
        None
    };
    if !offset.is_multiple_of(PAGE) || offset >= MAX_ENTRIES || (offset != 0 && revision.is_none())
    {
        return Err(Refusal::Invalid);
    }
    let root = project::pin(project)?;
    let path = folder.as_ref().map(decode).transpose()?;
    let dir = directory(&root, path.as_ref())?;
    let before = dir.metadata().map_err(|_| Refusal::Denied)?;
    if !before.is_dir() {
        return Err(Refusal::Stale);
    }
    if let Some(key) = &folder
        && stamp(project, &key.path, &before)? != key.version
    {
        return Err(Refusal::Stale);
    }
    let observed = hash((project.id, &folder, hidden, version(&before)))?;
    if let Some(expected) = revision
        && expected != observed
    {
        return Err(Refusal::Stale);
    }
    let mut remaining = MAX_ENTRIES;
    let (names, hidden_count) = names(&dir, hidden, &mut remaining)?;
    let total = names.len();
    if offset != 0 && offset >= total {
        return Err(Refusal::Stale);
    }
    if let Some(name) = wanted {
        let position = names
            .iter()
            .position(|(_, item, _)| item.as_bytes() == name)
            .ok_or(Refusal::Missing)?;
        offset = position / PAGE * PAGE;
    }
    let prefix = path
        .as_ref()
        .map(|p| [p.as_bytes(), b"/"].concat())
        .unwrap_or_default();
    let entries = names
        .into_iter()
        .skip(offset)
        .take(PAGE)
        .map(|(_, name, link)| entry(project, &dir, &prefix, name, link))
        .collect::<Result<_, _>>()?;
    let current = project::pin(project).map_err(|_| Refusal::Stale)?;
    let after = directory(&current, path.as_ref())?
        .metadata()
        .map_err(|_| Refusal::Stale)?;
    if version(&before) != version(&after) {
        return Err(Refusal::Stale);
    }
    Ok(Page {
        project: project.id,
        root: &project.root,
        folder,
        revision: observed,
        hidden,
        hidden_count,
        offset,
        total,
        entries,
    })
}

fn observe<T: Serialize>(
    project: &Project,
    inspect: impl FnOnce(&Regular<'_>, &Key) -> Result<T, Refusal>,
) -> Result<Observation<T>, Refusal> {
    let selection: Key = request()?;
    let path = decode(&selection)?;
    let root = project::pin(project)?;
    let file = Regular::pin(&root, &path).map_err(|_| Refusal::Stale)?;
    if stamp(project, &selection.path, &file.before)? != selection.version {
        return Err(Refusal::Stale);
    }
    let evidence = inspect(&file, &selection)?;
    file.verify(&project::pin(project).map_err(|_| Refusal::Stale)?)?;
    Ok(Observation {
        project: project.id,
        selection,
        evidence,
    })
}

fn publish(
    client: &mut Client,
    project: &Project,
    result: Result<impl Serialize, Refusal>,
) -> io::Result<()> {
    let data = match result {
        Ok(data) => data,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    if projects::resolve(client, project.id)? != *project {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    print_private(&data)
}

pub(super) fn list(client: &mut Client, id: &str) -> io::Result<()> {
    let project = projects::resolve(client, id.parse().map_err(io::Error::other)?)?;
    publish(client, &project, inspect(&project))
}

pub(super) fn search(client: &mut Client, id: &str) -> io::Result<()> {
    let project = projects::resolve(client, id.parse().map_err(io::Error::other)?)?;
    publish(client, &project, find::search(&project))
}

pub(super) fn preview(client: &mut Client, id: &str) -> io::Result<()> {
    let project = projects::resolve(client, id.parse().map_err(io::Error::other)?)?;
    publish(
        client,
        &project,
        observe(&project, |file, key| snapshot::read(&project, file, key)),
    )
}

pub(super) enum ByteMode {
    Raw,
    TableSource,
}

pub(super) fn bytes(client: &mut Client, id: &str, mode: ByteMode) -> io::Result<()> {
    #[derive(Serialize)]
    struct Bytes {
        size: Revision,
        bytes: String,
    }
    let project = projects::resolve(client, id.parse().map_err(io::Error::other)?)?;
    let result = observe(&project, |file, _| {
        let data = match mode {
            ByteMode::Raw => file.bytes()?,
            ByteMode::TableSource => file.table_source()?,
        };
        Ok(Bytes {
            size: Revision(file.before.len()),
            bytes: STANDARD.encode(data),
        })
    });
    publish(client, &project, result)
}

// The CLI is a one-request process. Bound the decoder here, not in the
// desktop or either service. Never relax a tighter inherited limit.
fn decoder_limits() -> Result<(), Refusal> {
    for (resource, ceiling) in [
        (libc::RLIMIT_CORE, 0),
        (libc::RLIMIT_CPU, 6),
        (libc::RLIMIT_AS, 384 << 20),
    ] {
        let mut limit = libc::rlimit {
            rlim_cur: 0,
            rlim_max: 0,
        };
        if unsafe { libc::getrlimit(resource, &mut limit) } != 0 {
            return Err(Refusal::Denied);
        }
        limit.rlim_cur = limit.rlim_cur.min(ceiling);
        limit.rlim_max = limit.rlim_cur;
        if unsafe { libc::setrlimit(resource, &limit) } != 0 {
            return Err(Refusal::Denied);
        }
    }
    Ok(())
}

pub(super) fn inspect_archive(
    client: &mut Client,
    id: &str,
    parts: &[String],
    preview: bool,
) -> io::Result<()> {
    if preview && parts.is_empty() {
        return Err(invalid());
    }
    if parts.len() > 2 + usize::from(preview) {
        return print_outcome(Outcome::Refused(Refusal::Exhausted));
    }
    let route = parts
        .iter()
        .map(|part| {
            if part.starts_with('0') || !part.bytes().all(|b| b.is_ascii_digit()) {
                return Err(invalid());
            }
            part.parse::<usize>().map_err(|_| invalid())
        })
        .collect::<io::Result<Vec<_>>>()?;
    let project = projects::resolve(client, id.parse().map_err(io::Error::other)?)?;
    let result = observe(&project, |file, _| {
        decoder_limits()?;
        archive::read(&file.format_source()?, &route, preview)
    });
    publish(client, &project, result)
}

pub(super) fn photograph(client: &mut Client, id: &str) -> io::Result<()> {
    #[derive(Serialize)]
    struct Preview {
        size: Revision,
        #[serde(flatten)]
        pixels: photo::Photo,
    }
    let project = projects::resolve(client, id.parse().map_err(io::Error::other)?)?;
    let result = observe(&project, |file, _| {
        decoder_limits()?;
        let data = file.format_source()?;
        Ok(Preview {
            size: Revision(file.before.len()),
            pixels: photo::decode(&data)?,
        })
    });
    publish(client, &project, result)
}

pub(super) fn check(client: &mut Client, id: &str) -> io::Result<()> {
    let project = projects::resolve(client, id.parse().map_err(io::Error::other)?)?;
    // Both observations use O_PATH. Never reopen the held descriptor for data.
    let result = observe(&project, |_, _| Ok(serde_json::json!({"matched": true})));
    publish(client, &project, result)
}
