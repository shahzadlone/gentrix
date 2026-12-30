//! Porcelain v2 with renames disabled. A working-tree observation is neither
//! an atomic file snapshot nor permission to overwrite any of these paths.
use super::*;
use std::ffi::CString;
mod compare;

pub(super) enum Request {
    List,
    Text(Selection),
    Diff(Selection, Spacing),
}

#[derive(Serialize)]
pub(super) struct Comparison<'a> {
    project: ProjectId,
    pin: &'a str,
    selection: Selection,
    spacing: Spacing,
    before: Option<Object>,
    after: Option<String>,
    kind: &'static str,
    patch: Option<String>,
}

#[derive(serde::Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Selection {
    path: String,
    version: String,
}

#[derive(Serialize)]
pub(super) struct Preview<'a> {
    project: ProjectId,
    pin: &'a str,
    selection: Selection,
    #[serde(flatten)]
    content: Content,
}

#[derive(Serialize)]
pub(super) struct Page<'a> {
    project: ProjectId,
    pin: &'a str,
    base: Option<String>,
    index: Option<String>,
    working: Vec<Entry>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Entry {
    path: Name,
    status: &'static str,
    xy: String,
    submodule: bool,
    working_mode: Option<String>,
    index_object: Option<Object>,
    version: Option<String>,
    deletion: Option<String>,
    file_version: Option<String>,
}

fn scan(git: &Git<'_>) -> Result<Vec<u8>, Refusal> {
    let mut command = Command::new("/usr/bin/git");
    git.configure(&mut command);
    command
        .args([
            "-c",
            "index.threads=1",
            "-c",
            "core.preloadIndex=false",
            "-c",
            "core.untrackedCache=false",
            "-c",
            "status.submoduleSummary=false",
            "-c",
            "status.showStash=false",
            "status",
            "--porcelain=v2",
            "-z",
            "--no-renames",
            "--untracked-files=all",
            "--ignore-submodules=dirty",
            "--",
        ])
        .stderr(Stdio::piped());
    guard::confine(&mut command, git.deadline)?;
    match collect(command)? {
        (0, output) => Ok(output),
        _ => Err(Refusal::Denied),
    }
}

fn collect(mut command: Command) -> Result<(i32, Vec<u8>), Refusal> {
    let mut child = command.spawn().map_err(|_| Refusal::Unsupported)?;
    let mut output = Vec::new();
    let read = child
        .stdout
        .take()
        .unwrap()
        .take(MAX_OUTPUT as u64 + 1)
        .read_to_end(&mut output);
    let status = child.wait().map_err(|_| Refusal::Offline)?;
    read.map_err(|_| Refusal::Offline)?;
    if output.len() > MAX_OUTPUT {
        return Err(Refusal::Exhausted);
    }
    // Git can succeed after failing an optional filter or skipping a directory.
    // Do not return its fallback answer, nor pass private diagnostics on.
    if child
        .stderr
        .take()
        .unwrap()
        .read(&mut [0])
        .map_err(|_| Refusal::Offline)?
        != 0
    {
        return Err(Refusal::Denied);
    }
    Ok((status.code().ok_or(Refusal::Denied)?, output))
}

fn parse(raw: &[u8], width: usize) -> Result<Vec<Entry>, Refusal> {
    let mut working = Vec::new();
    for (n, record) in fields(raw)?.enumerate() {
        if n == MAX_ROWS {
            return Err(Refusal::Exhausted);
        }
        if let Some(path) = record.strip_prefix(b"? ") {
            working.push(Entry {
                path: Name::new(path)?,
                status: "untracked",
                xy: "??".into(),
                submodule: false,
                working_mode: None,
                index_object: None,
                version: None,
                deletion: None,
                file_version: None,
            });
            continue;
        }
        let unmerged = match record.first() {
            Some(b'1') => false,
            Some(b'u') => true,
            _ => return Err(Refusal::Invalid),
        };
        let mut parts = record.splitn(if unmerged { 11 } else { 9 }, |b| *b == b' ');
        let mut next = || {
            parts
                .next()
                .filter(|s| !s.is_empty())
                .ok_or(Refusal::Invalid)
        };
        next()?;
        let xy = next()?;
        let sub = next()?;
        if xy.len() != 2
            || !xy.iter().all(|b| b".MADTU".contains(b))
            || sub.len() != 4
            || !matches!(sub[0], b'N' | b'S')
        {
            return Err(Refusal::Invalid);
        }
        // The last mode and hash before the path belong to stage zero only
        // in ordinary records. Unmerged records have three separate stages.
        next()?;
        let index_mode = next()?;
        if unmerged {
            next()?;
        }
        let mode = next()?;
        if mode.len() != 6 || !mode.iter().all(|b| matches!(b, b'0'..=b'7')) {
            return Err(Refusal::Invalid);
        }
        next()?;
        let index_oid = next()?;
        let index_object = if unmerged {
            next()?;
            None
        } else {
            object(
                std::str::from_utf8(index_mode).map_err(|_| Refusal::Invalid)?,
                std::str::from_utf8(index_oid).map_err(|_| Refusal::Invalid)?,
                width,
            )?
        };
        let path = next()?;
        let status = if unmerged {
            "unmerged"
        } else {
            match xy[1] {
                b'.' => continue,
                b'M' => "modified",
                b'T' => "type_changed",
                b'D' => "deleted",
                b'A' => "added",
                _ => return Err(Refusal::Invalid),
            }
        };
        working.push(Entry {
            path: Name::new(path)?,
            status,
            xy: std::str::from_utf8(xy).unwrap().into(),
            submodule: sub[0] == b'S',
            working_mode: Some(std::str::from_utf8(mode).unwrap().into()),
            index_object,
            version: None,
            deletion: None,
            file_version: None,
        });
    }
    Ok(working)
}

fn name(row: &Entry) -> Result<CString, Refusal> {
    if row.submodule || matches!(row.working_mode.as_deref(), Some("120000" | "160000")) {
        return Err(Refusal::Unsupported);
    }
    CString::new(
        STANDARD
            .decode(&row.path.bytes)
            .map_err(|_| Refusal::Invalid)?,
    )
    .map_err(|_| Refusal::Invalid)
}

fn stamp(
    pin: &str,
    index: &Option<String>,
    row: &Entry,
    file: Option<&Regular<'_>>,
) -> Result<String, Refusal> {
    let key = (
        pin,
        index,
        &row.path.bytes,
        &row.xy,
        &row.working_mode,
        &row.index_object,
        file.map(|f| version(&f.before)),
    );
    let mut hash = Sha256::new();
    serde_json::to_writer(&mut hash, &key).map_err(|_| Refusal::Invalid)?;
    Ok(format!("sha256:{:x}", hash.finalize()))
}

fn target<'a>(
    git: &Git<'_>,
    row: &Entry,
    path: &'a CString,
) -> Result<Option<Regular<'a>>, Refusal> {
    match Regular::pin(&git.root, path) {
        Ok(file) if row.working_mode.as_deref() != Some("000000") => Ok(Some(file)),
        Err(Refusal::Missing) if row.status == "deleted" && row.index_object.is_some() => Ok(None),
        _ => Err(Refusal::Stale),
    }
}

pub(super) fn read<'a>(
    git: &Git<'_>,
    project: ProjectId,
    pin: &'a str,
    checkout: &Checkout,
    index: Option<String>,
    request: Request,
) -> Result<Report<'a>, Refusal> {
    let width = if checkout.object_format == "sha256" {
        64
    } else {
        40
    };
    let mut working = parse(&scan(git)?, width)?;
    let (selection, compare) = match request {
        Request::Text(key) => (key, None),
        Request::Diff(key, spacing) => (key, Some(spacing)),
        Request::List => {
            for row in &mut working {
                // Listing opens no content. Keep unavailable paths visible but unselectable.
                if let Ok(path) = name(row)
                    && let Ok(file) = target(git, row, &path)
                {
                    let token = stamp(pin, &index, row, file.as_ref())?;
                    if let Some(file) = file {
                        row.file_version = Some(crate::files::file_version(
                            project,
                            &row.path.bytes,
                            &file.before,
                        )?);
                        row.version = Some(token);
                    } else {
                        row.deletion = Some(token);
                    }
                }
            }
            return Ok(Report::Working(Page {
                project,
                pin,
                base: checkout.commit.clone(),
                index,
                working,
            }));
        }
    };
    let mut matches = working
        .into_iter()
        .filter(|r| r.path.bytes == selection.path);
    let row = matches.next().ok_or(Refusal::Stale)?;
    if matches.next().is_some() {
        return Err(Refusal::Ambiguous);
    }
    let path = name(&row).map_err(|_| Refusal::Stale)?;
    let file = target(git, &row, &path)?;
    if stamp(pin, &index, &row, file.as_ref())? != selection.version {
        return Err(Refusal::Stale);
    }
    if compare.is_some() && row.status == "unmerged" {
        return Err(Refusal::Unsupported);
    }
    let bytes = file.as_ref().map(Regular::content).transpose()?;
    let Some(spacing) = compare else {
        let content = bytes.ok_or(Refusal::Missing)?;
        file.as_ref().ok_or(Refusal::Missing)?.verify(&git.root)?;
        return Ok(Report::WorkingRead(Preview {
            project,
            pin,
            selection,
            content,
        }));
    };
    let (kind, patch) = compare::patch(git, row.index_object.as_ref(), bytes, spacing)?;
    let after = if let Some(file) = file {
        file.verify(&git.root)?;
        Some(selection.version.clone())
    } else {
        target(git, &row, &path)?;
        None
    };
    Ok(Report::WorkingDiff(Comparison {
        project,
        pin,
        after,
        selection,
        spacing,
        before: row.index_object,
        kind,
        patch,
    }))
}
