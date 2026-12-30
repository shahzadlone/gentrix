//! Bind each comparison to the selected checkout and observed on-disk index.
mod blob;
mod diff;
mod working;
use super::*;
use crate::project_file::{Regular, version};
use base64::{Engine, engine::general_purpose::STANDARD};
use sha2::{Digest, Sha256};
use std::{collections::HashMap, fs::Metadata};

const MAX_ROWS: usize = 256;
const MAX_OUTPUT: usize = 256 << 10;
const MAX_INDEX: u64 = 64 << 20;

#[derive(Serialize)]
#[serde(untagged)]
enum Report<'a> {
    Index(Snapshot<'a>),
    Blob(blob::Preview<'a>),
    Diff(diff::Comparison<'a>),
    Working(working::Page<'a>),
    WorkingRead(working::Preview<'a>),
    WorkingDiff(working::Comparison<'a>),
}

pub(crate) enum Query {
    Index,
    Working,
    WorkingRead,
    WorkingDiff,
    Blob,
    Diff,
}

enum Selection {
    Text(blob::Selection),
    Pair(diff::Selection),
}

#[derive(Serialize)]
struct Snapshot<'a> {
    project: ProjectId,
    pin: &'a str,
    base: Option<String>,
    index: Option<String>,
    changes: Vec<Change>,
}

#[derive(Serialize)]
struct Change {
    status: &'static str,
    path: Name,
    from: Option<Name>,
    base: Option<Object>,
    staged: Option<Object>,
    stages: Option<[Option<Object>; 3]>,
}

#[derive(Serialize)]
struct Name {
    display: String,
    bytes: String,
}

impl Name {
    fn new(path: &[u8]) -> Result<Self, Refusal> {
        if path.is_empty()
            || path.starts_with(b"/")
            || path
                .strip_suffix(b"/")
                .unwrap_or(path)
                .split(|b| *b == b'/')
                .any(|s| matches!(s, b"" | b"." | b".."))
        {
            return Err(Refusal::Invalid);
        }
        let display = match std::str::from_utf8(path) {
            Ok(s) => {
                let mut out = String::with_capacity(s.len());
                for c in s.chars() {
                    if c == '\\'
                        || c.is_control()
                        || matches!(c, '\u{061c}' | '\u{200e}' | '\u{200f}' | '\u{2028}'..='\u{202e}' | '\u{2066}'..='\u{2069}')
                    {
                        out.extend(c.escape_default());
                    } else {
                        out.push(c);
                    }
                }
                out
            }
            Err(_) => path.escape_ascii().to_string(),
        };
        Ok(Self {
            display,
            bytes: STANDARD.encode(path),
        })
    }
}

#[derive(Serialize)]
struct Object {
    mode: String,
    oid: String,
}

fn object(mode: &str, oid: &str, width: usize) -> Result<Option<Object>, Refusal> {
    if oid.len() != width || !oid.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err(Refusal::Invalid);
    }
    if oid.bytes().all(|b| b == b'0') {
        return if mode == "000000" {
            Ok(None)
        } else {
            Err(Refusal::Invalid)
        };
    }
    if !matches!(mode, "100644" | "100755" | "120000" | "160000") {
        return Err(Refusal::Unsupported);
    }
    Ok(Some(Object {
        mode: mode.into(),
        oid: oid.into(),
    }))
}

fn fields(bytes: &[u8]) -> Result<impl Iterator<Item = &[u8]>, Refusal> {
    if !bytes.is_empty()
        && (!bytes.ends_with(&[0]) || bytes[0] == 0 || bytes.windows(2).any(|p| p == [0, 0]))
    {
        return Err(Refusal::Invalid);
    }
    Ok(bytes.split(|b| *b == 0).take_while(|s| !s.is_empty()))
}

fn parse(raw: &[u8], conflicts: &[u8], width: usize) -> Result<Vec<Change>, Refusal> {
    let mut stages = HashMap::new();
    for field in fields(conflicts)? {
        let tab = field
            .iter()
            .position(|b| *b == b'\t')
            .ok_or(Refusal::Invalid)?;
        let meta = std::str::from_utf8(&field[..tab]).map_err(|_| Refusal::Invalid)?;
        let mut parts = meta.split(' ');
        let (Some(mode), Some(oid), Some(stage), None) =
            (parts.next(), parts.next(), parts.next(), parts.next())
        else {
            return Err(Refusal::Invalid);
        };
        let index = match stage {
            "1" => 0,
            "2" => 1,
            "3" => 2,
            _ => return Err(Refusal::Invalid),
        };
        let slots = stages
            .entry(&field[tab + 1..])
            .or_insert([None, None, None]);
        if slots[index]
            .replace(object(mode, oid, width)?.ok_or(Refusal::Invalid)?)
            .is_some()
        {
            return Err(Refusal::Invalid);
        }
        if stages.len() > MAX_ROWS {
            return Err(Refusal::Exhausted);
        }
    }
    let mut changes = Vec::new();
    let mut records = fields(raw)?;
    while let Some(header) = records.next() {
        if changes.len() == MAX_ROWS {
            return Err(Refusal::Exhausted);
        }
        let meta = std::str::from_utf8(header)
            .map_err(|_| Refusal::Invalid)?
            .strip_prefix(':')
            .ok_or(Refusal::Invalid)?;
        let mut parts = meta.split(' ');
        let (Some(old), Some(new), Some(before), Some(after), Some(code), None) = (
            parts.next(),
            parts.next(),
            parts.next(),
            parts.next(),
            parts.next(),
            parts.next(),
        ) else {
            return Err(Refusal::Invalid);
        };
        let status = match code {
            "A" => "added",
            "D" => "deleted",
            "M" => "modified",
            "T" => "type_changed",
            "R100" => "renamed",
            "U" => "unmerged",
            _ => return Err(Refusal::Unsupported),
        };
        let from = if code == "R100" {
            Some(Name::new(records.next().ok_or(Refusal::Invalid)?)?)
        } else {
            None
        };
        let path = records.next().ok_or(Refusal::Invalid)?;
        let conflict = stages.remove(path);
        if (code == "U") != conflict.is_some() {
            return Err(Refusal::Stale);
        }
        changes.push(Change {
            status,
            path: Name::new(path)?,
            from,
            base: object(old, before, width)?,
            staged: object(new, after, width)?,
            stages: conflict,
        });
    }
    if !stages.is_empty() {
        return Err(Refusal::Stale);
    }
    Ok(changes)
}

fn index(admin: &Path) -> Result<Option<Metadata>, Refusal> {
    if admin
        .join("index.lock")
        .try_exists()
        .map_err(|_| Refusal::Denied)?
    {
        return Err(Refusal::Busy);
    }
    match fs::symlink_metadata(admin.join("index")) {
        Ok(m) if !m.is_file() || m.nlink() != 1 => Err(Refusal::Denied),
        Ok(m) if m.len() > MAX_INDEX => Err(Refusal::Exhausted),
        Ok(m) => Ok(Some(m)),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(_) => Err(Refusal::Denied),
    }
}

fn digest(admin: &Path, before: &Metadata) -> Result<String, Refusal> {
    let handle = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_PATH | libc::O_NOFOLLOW)
        .open(admin.join("index"))
        .map_err(|_| Refusal::Stale)?;
    if version(&handle.metadata().map_err(|_| Refusal::Stale)?) != version(before) {
        return Err(Refusal::Stale);
    }
    let mut file = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOATIME | libc::O_NONBLOCK)
        .open(project::descriptor(&handle))
        .map_err(|_| Refusal::Denied)?
        .take(before.len() + 1);
    let mut sha = Sha256::new();
    let mut buf = [0; 32 << 10];
    loop {
        let n = file.read(&mut buf).map_err(|_| Refusal::Offline)?;
        if n == 0 {
            break;
        }
        sha.update(&buf[..n]);
    }
    if file.limit() != 1 {
        return Err(Refusal::Stale);
    }
    Ok(format!("sha256:{:x}", sha.finalize()))
}

fn read<'a>(project: &Project, pin: &'a str, query: Query) -> Result<Report<'a>, Refusal> {
    let selection = match query {
        Query::Index | Query::Working | Query::WorkingRead | Query::WorkingDiff => None,
        Query::Blob => Some(Selection::Text(blob::request()?)),
        Query::Diff => Some(Selection::Pair(blob::request()?)),
    };
    let working = match query {
        Query::Working => Some(working::Request::List),
        Query::WorkingRead => Some(working::Request::Text(blob::request()?)),
        Query::WorkingDiff => Some(working::Request::Diff(blob::request()?)),
        _ => None,
    };
    let git = Git::open(
        &project.root,
        project.identity,
        Instant::now() + Duration::from_secs(5),
    )?;
    let checkout = git.observe()?.ok_or(Refusal::Stale)?;
    if checkout.pin(project) != pin {
        return Err(Refusal::Stale);
    }
    let admin = Path::new(&checkout.worktree.path);
    let before = index(admin)?;
    if before.is_none() && checkout.commit.is_some() {
        return Err(Refusal::Missing);
    }
    let fingerprint = before.as_ref().map(|m| digest(admin, m)).transpose()?;
    let verify = || {
        if git.observe()?.as_ref() != Some(&checkout)
            || before.as_ref().map(version) != index(admin)?.as_ref().map(version)
        {
            return Err(Refusal::Stale);
        }
        Ok(())
    };
    if let Some(request) = working {
        let report = working::read(&git, project.id, pin, &checkout, fingerprint, request)?;
        verify()?;
        return Ok(report);
    }
    let mut args = vec![
        "diff",
        "--cached",
        "--raw",
        "-z",
        "--no-color",
        "--no-relative",
        "--no-ext-diff",
        "--no-textconv",
        "--no-abbrev",
        "--find-renames=100%",
        "--ita-invisible-in-index",
        "--ignore-submodules=dirty",
        "-O/dev/null",
    ];
    if let Some(commit) = checkout.commit.as_deref() {
        args.push(commit);
    }
    args.push("--");
    let (code, raw) = git.bytes(&args, MAX_OUTPUT)?;
    if code != 0 {
        return Err(Refusal::Invalid);
    }
    let (code, conflicts) = git.bytes(&["ls-files", "--unmerged", "-z", "--"], MAX_OUTPUT)?;
    if code != 0 {
        return Err(Refusal::Invalid);
    }
    verify()?;
    let changes = parse(
        &raw,
        &conflicts,
        if checkout.object_format == "sha256" {
            64
        } else {
            40
        },
    )?;
    if let Some(selection) = selection {
        let report = match selection {
            Selection::Text(key) => Report::Blob(blob::read(
                &git,
                project.id,
                pin,
                fingerprint,
                changes,
                key,
            )?),
            Selection::Pair(key) => Report::Diff(diff::read(
                &git,
                project.id,
                pin,
                fingerprint,
                changes,
                key,
            )?),
        };
        verify()?;
        return Ok(report);
    }
    Ok(Report::Index(Snapshot {
        project: project.id,
        pin,
        base: checkout.commit,
        index: fingerprint,
        changes,
    }))
}

pub(crate) fn show(client: &mut Client, id: &str, pin: &str, query: Query) -> io::Result<()> {
    let project = projects::resolve(client, id.parse().map_err(io::Error::other)?)?;
    let data = match read(&project, pin, query) {
        Ok(data) => data,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    if projects::resolve(client, project.id)? != project {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    print_private(&data)
}
