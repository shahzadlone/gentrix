//! Porcelain v2 with renames disabled. A working-tree observation is neither
//! an atomic file snapshot nor permission to overwrite any of these paths.
use super::*;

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
    if !status.success()
        || child
            .stderr
            .take()
            .unwrap()
            .read(&mut [0])
            .map_err(|_| Refusal::Offline)?
            != 0
    {
        return Err(Refusal::Denied);
    }
    Ok(output)
}

fn parse(raw: &[u8]) -> Result<Vec<Entry>, Refusal> {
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
        let count = if unmerged { 3 } else { 2 };
        for _ in 0..count {
            next()?;
        }
        let mode = next()?;
        if mode.len() != 6 || !mode.iter().all(|b| matches!(b, b'0'..=b'7')) {
            return Err(Refusal::Invalid);
        }
        for _ in 0..count {
            next()?;
        }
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
        });
    }
    Ok(working)
}

pub(super) fn read<'a>(
    git: &Git<'_>,
    project: ProjectId,
    pin: &'a str,
    base: Option<String>,
    index: Option<String>,
) -> Result<Page<'a>, Refusal> {
    let working = parse(&scan(git)?)?;
    Ok(Page {
        project,
        pin,
        base,
        index,
        working,
    })
}
