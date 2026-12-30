//! A path and side select an object from a fresh comparison. Never interpret
//! a caller's path as a pathspec or their object ID as a Git revision.
use super::*;
use serde::Deserialize;

pub(super) const MAX_TEXT: usize = 64 << 10;

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Side {
    Base,
    Staged,
    Stage1,
    Stage2,
    Stage3,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Selection {
    index: String,
    path: String,
    side: Side,
    oid: String,
}

#[derive(Serialize)]
pub(super) struct Preview<'a> {
    project: ProjectId,
    pin: &'a str,
    selection: Selection,
    mode: String,
    size: Revision,
    kind: &'static str,
    content: Option<String>,
}

pub(super) fn request<T: serde::de::DeserializeOwned>() -> Result<T, Refusal> {
    let mut input = Vec::new();
    io::stdin()
        .take(8193)
        .read_to_end(&mut input)
        .map_err(|_| Refusal::Invalid)?;
    if input.len() > 8192 {
        return Err(Refusal::Exhausted);
    }
    if input.trim_ascii_start().first() != Some(&b'{') {
        return Err(Refusal::Invalid);
    }
    serde_json::from_slice(&input).map_err(|_| Refusal::Invalid)
}

fn object(change: Change, side: &Side) -> Option<Object> {
    match side {
        Side::Base if change.stages.is_none() => change.base,
        Side::Staged if change.stages.is_none() => change.staged,
        Side::Base | Side::Staged => None,
        Side::Stage1 => change.stages?.into_iter().next()?,
        Side::Stage2 => change.stages?.into_iter().nth(1)?,
        Side::Stage3 => change.stages?.into_iter().nth(2)?,
    }
}

pub(super) fn selected(
    index: Option<String>,
    changes: Vec<Change>,
    expected: &str,
    path: &str,
) -> Result<Change, Refusal> {
    if index.as_deref() != Some(expected) {
        return Err(Refusal::Stale);
    }
    let mut matches = changes.into_iter().filter(|row| row.path.bytes == path);
    let row = matches.next().ok_or(Refusal::Stale)?;
    if matches.next().is_some() {
        return Err(Refusal::Ambiguous);
    }
    Ok(row)
}

#[derive(Serialize)]
pub(super) struct Content {
    pub size: Revision,
    pub kind: &'static str,
    #[serde(rename = "content")]
    pub text: Option<String>,
}

impl Content {
    pub(super) fn read(
        size: u64,
        load: impl FnOnce() -> Result<Vec<u8>, Refusal>,
    ) -> Result<Self, Refusal> {
        let (kind, text) = if size > MAX_TEXT as u64 {
            ("too_large", None)
        } else {
            let bytes = load()?;
            if bytes.len() as u64 != size {
                return Err(Refusal::Stale);
            }
            match String::from_utf8(bytes) {
                Ok(text) if !text.contains('\0') => ("text", Some(text)),
                _ => ("binary", None),
            }
        };
        Ok(Self {
            size: Revision(size),
            kind,
            text,
        })
    }
}

pub(super) fn load(git: &Git<'_>, object: &Object) -> Result<Content, Refusal> {
    if object.mode == "160000" {
        return Err(Refusal::Unsupported);
    }
    if git.line(&["cat-file", "-t", &object.oid])?.as_deref() != Some("blob") {
        return Err(Refusal::Invalid);
    }
    let size: u64 = git
        .line(&["cat-file", "-s", &object.oid])?
        .and_then(|s| s.parse().ok())
        .ok_or(Refusal::Invalid)?;
    let (kind, content) = if size > MAX_TEXT as u64 {
        ("too_large", None)
    } else {
        let (code, bytes) = git.bytes(&["cat-file", "blob", &object.oid], MAX_TEXT)?;
        if code != 0 || bytes.len() as u64 != size {
            return Err(Refusal::Invalid);
        }
        match String::from_utf8(bytes) {
            Ok(text) if !text.contains('\0') => ("text", Some(text)),
            _ => ("binary", None),
        }
    };
    Ok(Content {
        size: Revision(size),
        kind,
        text: content,
    })
}

pub(super) fn read<'a>(
    git: &Git<'_>,
    project: ProjectId,
    pin: &'a str,
    index: Option<String>,
    changes: Vec<Change>,
    selection: Selection,
) -> Result<Preview<'a>, Refusal> {
    let row = selected(index, changes, &selection.index, &selection.path)?;
    let object = object(row, &selection.side).ok_or(Refusal::Missing)?;
    if object.oid != selection.oid {
        return Err(Refusal::Stale);
    }
    let content = load(git, &object)?;
    Ok(Preview {
        project,
        pin,
        selection,
        mode: object.mode,
        size: content.size,
        kind: content.kind,
        content: content.text,
    })
}
