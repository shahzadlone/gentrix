//! A workspace file is an untrusted directory list, not a settings source.
//! The review handoff is for one pinned folder, never the file's other data.
use super::*;
use crate::{import_json::Json, project_file::Regular};
use gentrix_local::project::files::{display_control, hash, version};
use serde::Serialize;
use sha2::{Digest, Sha256};
use std::{ffi::CString, path::Path};

const MAX_BYTES: u64 = 256 << 10;
const MAX_FOLDERS: usize = 128;

// Erase only comments outside strings and commas immediately before closing
// delimiters. Leave whitespace in place so separate tokens cannot fuse. The
// ordinary strict parser still checks syntax, depth and duplicate names.
fn jsonc(raw: &mut [u8]) -> Result<Json<'_>, Refusal> {
    std::str::from_utf8(raw).map_err(|_| Refusal::Invalid)?;
    if raw.starts_with(b"\xef\xbb\xbf") {
        raw[..3].fill(b' ');
    }
    let mut i = 0;
    let mut last = None;
    let mut comma = None;
    while i < raw.len() {
        let b = raw[i];
        match b {
            b'"' => {
                i += 1;
                while i < raw.len() && raw[i] != b'"' {
                    i += if raw[i] == b'\\' { 2 } else { 1 };
                }
                if i >= raw.len() {
                    return Err(Refusal::Invalid);
                }
            }
            b'/' if raw.get(i + 1) == Some(&b'/') => {
                let start = i;
                i += 2;
                while i < raw.len() && !matches!(raw[i], b'\n' | b'\r') {
                    i += 1;
                }
                raw[start..i].fill(b' ');
                continue;
            }
            b'/' if raw.get(i + 1) == Some(&b'*') => {
                let start = i;
                i += 2;
                let end = raw[i..]
                    .windows(2)
                    .position(|w| w == b"*/")
                    .ok_or(Refusal::Invalid)?;
                i += end + 2;
                raw[start..i].fill(b' ');
                continue;
            }
            b' ' | b'\t' | b'\r' | b'\n' => {
                i += 1;
                continue;
            }
            b']' | b'}' => {
                if let Some(at) = comma {
                    raw[at] = b' ';
                }
            }
            _ => (),
        }
        comma = (b == b',' && !matches!(last, None | Some(b'[' | b'{' | b':' | b','))).then_some(i);
        last = Some(b);
        i += 1;
    }
    serde_json::from_slice(raw).map_err(|_| Refusal::Invalid)
}

#[derive(Serialize)]
struct Row {
    row: usize,
    alias: Option<String>,
    path: Option<String>,
    external: bool,
    ignored: usize,
    state: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    reason: Option<&'static str>,
    root: Option<String>,
    existing: Option<ProjectId>,
    duplicate: Option<usize>,
    pin: Option<String>,
}

impl Row {
    fn parse(row: usize, folder: &Json<'_>) -> Self {
        let mut entry = Self {
            row,
            alias: None,
            path: None,
            external: false,
            ignored: 0,
            state: "unsupported",
            reason: Some("not_folder"),
            root: None,
            existing: None,
            duplicate: None,
            pin: None,
        };
        let Json::Object(fields) = folder else {
            return entry;
        };
        let mut alias = None;
        let mut path = None;
        entry.reason = Some("no_path");
        for (key, value) in fields {
            match key.as_ref() {
                "name" => {
                    alias = value
                        .text()
                        .filter(|name| name.len() <= 512 && !name.chars().any(display_control));
                    entry.ignored += usize::from(alias.is_none());
                }
                "path" => {
                    path = value.text();
                    entry.reason = Some("invalid_path");
                }
                "uri" => {
                    // Even with a local-looking path, a URI row is never a
                    // local candidate. Don't echo its fields in either order.
                    entry.reason = Some("uri");
                    entry.ignored = fields.len() - 1;
                    return entry;
                }
                _ => entry.ignored += 1,
            }
        }
        if let Some(value) = path {
            entry.reason = unsupported_path(value);
            if entry.reason.is_none() {
                entry.path = Some(value.to_owned());
                entry.alias = alias.map(str::to_owned);
            }
        }
        entry
    }
}

#[derive(Serialize)]
#[serde(untagged)]
enum Report<'a> {
    Preview {
        source: &'a str,
        base: String,
        ignored: Vec<&'static str>,
        other: usize,
        folders: Vec<Row>,
    },
    Review(ProjectReview),
}

struct Selection<'a> {
    row: usize,
    pin: &'a str,
    locate: Option<&'a str>,
}

fn unsupported_path(value: &str) -> Option<&'static str> {
    if value.is_empty() || value.len() >= 4096 || value.chars().any(display_control) {
        Some("invalid_path")
    } else if value.starts_with(['~', '$']) || value.contains("${") {
        Some("expansion")
    } else if value.starts_with("//")
        || value.contains('\\')
        || value.split('/').next().unwrap().contains(':')
    {
        Some("non_local")
    } else {
        None
    }
}

fn path_at(base: &str, value: &str) -> Result<String, Refusal> {
    std::path::absolute(Path::new(base).join(value))
        .map_err(|_| Refusal::Invalid)?
        .into_os_string()
        .into_string()
        .map_err(|_| Refusal::Invalid)
}

fn inspect<'a>(
    instance: Instance,
    source: &'a str,
    catalog: &[Project],
    selection: Option<Selection<'_>>,
) -> Result<Report<'a>, Refusal> {
    let path = Path::new(source);
    if !source.ends_with(".code-workspace") || source.chars().any(display_control) {
        return Err(Refusal::Invalid);
    }
    let file = CString::new(
        path.file_name()
            .and_then(|s| s.to_str())
            .ok_or(Refusal::Invalid)?,
    )
    .map_err(|_| Refusal::Invalid)?;
    let parent = path
        .parent()
        .and_then(|s| s.to_str())
        .ok_or(Refusal::Invalid)?;
    let (base, identity) = project::review(parent.to_owned())?;
    let dir = project::pin_directory(&base.root, identity)?;
    let workspace = Regular::pin(&dir, &file)?;
    let size = workspace.before.len();
    if size > MAX_BYTES {
        return Err(Refusal::Exhausted);
    }
    let mut raw = zeroize::Zeroizing::new(Vec::with_capacity(size as usize + 1));
    workspace
        .open()?
        .take(size + 1)
        .read_to_end(&mut raw)
        .map_err(|_| Refusal::Denied)?;
    if raw.len() as u64 != size {
        return Err(Refusal::Stale);
    }
    let stamp = hash((
        "gentrix.code-workspace.v1",
        instance,
        source,
        &base.review,
        version(&workspace.before),
        <[u8; 32]>::from(Sha256::digest(&*raw)),
    ))?;
    let Json::Object(fields) = jsonc(&mut raw)? else {
        return Err(Refusal::Invalid);
    };
    let mut ignored = Vec::new();
    let mut other = 0;
    let mut folders = None;
    for (key, value) in &fields {
        match (key.as_ref(), value) {
            ("folders", Json::Array(rows)) => folders = Some(rows),
            ("remoteAuthority", _) => return Err(Refusal::Unsupported),
            ("tasks", _) => ignored.push("tasks"),
            ("settings", _) => ignored.push("settings"),
            ("extensions", _) => ignored.push("extensions"),
            ("launch", _) => ignored.push("launch"),
            _ => other += 1,
        }
    }
    let entries = folders.ok_or(Refusal::Invalid)?;
    if entries.len() > MAX_FOLDERS {
        return Err(Refusal::Exhausted);
    }
    let mut rows = Vec::with_capacity(entries.len());
    let mut seen = Vec::new();
    let mut chosen = None;
    for (index, folder) in entries.iter().enumerate() {
        let mut row = Row::parse(index + 1, folder);
        let selected = selection.as_ref().filter(|s| s.row == row.row);
        if let Some(value) = row.path.as_deref() {
            match path_at(&base.root, value).and_then(project::review) {
                Ok((review, identity)) => {
                    row.external = !Path::new(&review.root).starts_with(&base.root);
                    if let Some(p) = catalog
                        .iter()
                        .find(|p| p.root == review.root || p.identity == identity)
                    {
                        row.existing = Some(p.id);
                        row.state = if p.root == review.root && p.identity == identity {
                            "saved"
                        } else {
                            "conflict"
                        };
                    } else if let Some((_, first)) = seen.iter().find(|(id, _)| *id == identity) {
                        row.duplicate = Some(*first);
                        row.state = "duplicate";
                    } else {
                        seen.push((identity, row.row));
                        row.state = "new";
                        row.pin = Some(hash((&stamp, row.row, &review.review))?);
                        if let Some(s) = selected {
                            if row.pin.as_deref() != Some(s.pin) {
                                return Err(Refusal::Stale);
                            }
                            if s.locate.is_some() {
                                return Err(Refusal::Invalid);
                            }
                            chosen = Some(review);
                            break;
                        }
                    }
                    row.root = Some(review.root);
                }
                Err(Refusal::Missing) => {
                    row.state = "missing";
                    row.pin = Some(hash((&stamp, row.row, "missing"))?);
                }
                Err(Refusal::Unsupported | Refusal::Invalid) => {
                    row.reason = Some("unsupported_folder");
                    row.alias = None;
                    row.path = None;
                }
                Err(_) => row.state = "unavailable",
            }
        }
        if let Some(s) = selected {
            if row.pin.as_deref() != Some(s.pin) {
                return Err(Refusal::Stale);
            }
            if let Some(location) = s.locate {
                if row.state != "missing"
                    || !location.starts_with('/')
                    || location.chars().any(display_control)
                {
                    return Err(Refusal::Invalid);
                }
                if unsupported_path(location).is_some() {
                    return Err(Refusal::Unsupported);
                }
                let (review, identity) = project::review(path_at("/", location)?)?;
                if catalog
                    .iter()
                    .any(|p| p.identity == identity || p.root == review.root)
                {
                    return Err(Refusal::Conflict);
                }
                chosen = Some(review);
            }
            break;
        }
        rows.push(row);
    }
    workspace.verify(&dir)?;
    if project::review(base.source.clone())?.0 != base {
        return Err(Refusal::Stale);
    }
    if selection.is_some() {
        Ok(Report::Review(chosen.ok_or(Refusal::Stale)?))
    } else {
        Ok(Report::Preview {
            source,
            base: base.root,
            ignored,
            other,
            folders: rows,
        })
    }
}

pub(crate) fn run(client: &mut Client, path: &str, args: &[String]) -> io::Result<()> {
    let selection = match args {
        [] => None,
        [flag, row, pin, rest @ ..] if flag == "--review" => {
            let locate = match rest {
                [] => None,
                [flag, location] if flag == "--locate" => Some(location.as_str()),
                _ => return Err(invalid()),
            };
            Some(Selection {
                row: row.parse().map_err(|_| invalid())?,
                pin,
                locate,
            })
        }
        _ => return Err(invalid()),
    };
    let before = catalog(client)?;
    let path = source(path)?;
    let report = match inspect(client.instance(), &path, &before, selection) {
        Ok(report) => report,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    if catalog(client)? != before {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    print_private(&report)
}
