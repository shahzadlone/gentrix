//! Only diff object IDs resolved through the selected index row. Passing a
//! working-tree path to Git would also match descendants of a replaced file.
use super::*;
use serde::Deserialize;

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Pair {
    BaseStaged,
    BaseOurs,
    BaseTheirs,
    OursTheirs,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Selection {
    index: String,
    path: String,
    comparison: Pair,
}

#[derive(Serialize)]
pub(super) struct Comparison<'a> {
    project: ProjectId,
    pin: &'a str,
    selection: Selection,
    before: Option<Object>,
    after: Option<Object>,
    kind: &'static str,
    patch: Option<String>,
}

// Generate the single hunk against an absent side without writing Git's
// empty blob into the object database or materializing a temporary file.
fn one_side(text: &str, addition: bool) -> String {
    let count = text.split_inclusive('\n').count();
    let range = if count == 1 {
        "1".into()
    } else {
        format!("1,{count}")
    };
    let (mut patch, sign) = if addition {
        (format!("@@ -0,0 +{range} @@\n"), '+')
    } else {
        (format!("@@ -{range} +0,0 @@\n"), '-')
    };
    patch.reserve(text.len() + count);
    for line in text.split_inclusive('\n') {
        patch.push(sign);
        patch.push_str(line);
    }
    if !text.ends_with('\n') {
        patch.push_str("\n\\ No newline at end of file\n");
    }
    patch
}

fn compare(
    git: &Git<'_>,
    before: Option<&Object>,
    after: Option<&Object>,
) -> Result<(&'static str, Option<String>), Refusal> {
    if before.is_none() && after.is_none() {
        return Err(Refusal::Missing);
    }
    if let (Some(a), Some(b)) = (before, after)
        && a.oid == b.oid
    {
        return Ok(("same_object", None));
    }
    let mut single = None;
    for object in [before, after].into_iter().flatten() {
        let content = blob::load(git, object)?;
        let Some(text) = content.text else {
            return Ok((content.kind, None));
        };
        if before.is_none() || after.is_none() {
            single = Some(text);
        }
    }
    let patch = if let (Some(a), Some(b)) = (before, after) {
        let (code, raw) = git.bytes(
            &[
                "diff",
                "--no-color",
                "--no-ext-diff",
                "--no-textconv",
                "--no-renames",
                "--text",
                "--diff-algorithm=myers",
                "--inter-hunk-context=0",
                "--unified=3",
                &a.oid,
                &b.oid,
                "--",
            ],
            MAX_OUTPUT,
        )?;
        if code != 0 {
            return Err(Refusal::Invalid);
        }
        raw
    } else {
        return single_side(&single.ok_or(Refusal::Invalid)?, before.is_none());
    };
    unified(patch)
}

pub(super) fn unified(raw: Vec<u8>) -> Result<(&'static str, Option<String>), Refusal> {
    let mut patch = String::from_utf8(raw).map_err(|_| Refusal::Invalid)?;
    let first = patch.find("\n@@ -").ok_or(Refusal::Invalid)?;
    patch.drain(..=first);
    bounded(patch)
}

pub(super) fn single_side(
    text: &str,
    addition: bool,
) -> Result<(&'static str, Option<String>), Refusal> {
    if text.is_empty() {
        return Ok(("empty_file", None));
    }
    bounded(one_side(text, addition))
}

fn bounded(patch: String) -> Result<(&'static str, Option<String>), Refusal> {
    if patch.lines().take(8193).count() > 8192 {
        return Err(Refusal::Exhausted);
    }
    Ok(("hunks", Some(patch)))
}

pub(super) fn read<'a>(
    git: &Git<'_>,
    project: ProjectId,
    pin: &'a str,
    index: Option<String>,
    changes: Vec<Change>,
    selection: Selection,
) -> Result<Comparison<'a>, Refusal> {
    let row = blob::selected(index, changes, &selection.index, &selection.path)?;
    let (before, after) = match (&selection.comparison, row.stages) {
        (Pair::BaseStaged, None) => (row.base, row.staged),
        (Pair::BaseOurs, Some([base, ours, _])) => (base, ours),
        (Pair::BaseTheirs, Some([base, _, theirs])) => (base, theirs),
        (Pair::OursTheirs, Some([_, ours, theirs])) => (ours, theirs),
        _ => return Err(Refusal::Invalid),
    };
    let (kind, patch) = compare(git, before.as_ref(), after.as_ref())?;
    Ok(Comparison {
        project,
        pin,
        selection,
        before,
        after,
        kind,
        patch,
    })
}
