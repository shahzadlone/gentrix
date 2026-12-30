//! Local file metadata and explicit private reads. Never interpret path bytes
//! as a pathspec, a URL, a shell command or a path outside the saved root.
mod find;
use super::*;
use crate::project_file::{Name, Regular, beneath, request, version};
use base64::{Engine, engine::general_purpose::STANDARD};
use gentrix_local::project;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    ffi::{CString, OsString},
    fs::{self, File, Metadata},
    os::unix::{ffi::OsStrExt, fs::MetadataExt},
    time::UNIX_EPOCH,
};

const PAGE: usize = 128;
const MAX_ENTRIES: usize = 8192;

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Key {
    path: String,
    version: String,
}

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

fn decode(key: &Key) -> Result<CString, Refusal> {
    let raw = STANDARD.decode(&key.path).map_err(|_| Refusal::Invalid)?;
    if raw.len() >= 4096
        || raw
            .split(|c| *c == b'/')
            .any(|part| matches!(part, b"" | b"." | b".." | b".git"))
    {
        return Err(Refusal::Invalid);
    }
    CString::new(raw).map_err(|_| Refusal::Invalid)
}

fn hash(value: impl Serialize) -> Result<String, Refusal> {
    let mut hash = Sha256::new();
    serde_json::to_writer(&mut hash, &value).map_err(|_| Refusal::Invalid)?;
    Ok(format!("sha256:{:x}", hash.finalize()))
}

pub(super) fn file_version(
    project: ProjectId,
    path: &str,
    meta: &Metadata,
) -> Result<String, Refusal> {
    hash(("file", project, path, version(meta)))
}

fn created(meta: &Metadata) -> Result<std::time::Duration, Refusal> {
    meta.created()
        .ok()
        .and_then(|v| v.duration_since(UNIX_EPOCH).ok())
        .ok_or(Refusal::Unsupported)
}

fn stamp(project: &Project, path: &str, meta: &Metadata) -> Result<String, Refusal> {
    if meta.is_dir() {
        // A directory survives ordinary edits. Its identity is distinct from
        // the revision required to continue a particular sorted listing.
        hash((
            "folder",
            project.id,
            path,
            meta.dev(),
            meta.ino(),
            created(meta)?,
        ))
    } else {
        file_version(project.id, path, meta)
    }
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
    inspect: impl FnOnce(&Regular<'_>) -> Result<T, Refusal>,
) -> Result<Observation<T>, Refusal> {
    let selection: Key = request()?;
    let path = decode(&selection)?;
    let root = project::pin(project)?;
    let file = Regular::pin(&root, &path).map_err(|_| Refusal::Stale)?;
    if stamp(project, &selection.path, &file.before)? != selection.version {
        return Err(Refusal::Stale);
    }
    let evidence = inspect(&file)?;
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
    publish(client, &project, observe(&project, |file| file.content()))
}

pub(super) fn check(client: &mut Client, id: &str) -> io::Result<()> {
    let project = projects::resolve(client, id.parse().map_err(io::Error::other)?)?;
    // Both observations use O_PATH. Never reopen the held descriptor for data.
    let result = observe(&project, |_| Ok(serde_json::json!({"matched": true})));
    publish(client, &project, result)
}
