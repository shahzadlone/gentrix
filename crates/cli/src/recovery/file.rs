//! One file under a pinned directory and, only on request, an independent copy. Neither
//! filenames nor contents nor reference digests leave the client.
use super::*;
use crate::project_file::Regular;
use gentrix_local::project;
use serde::{Deserialize, Serialize};
use std::{ffi::CString, os::unix::fs::MetadataExt, time::UNIX_EPOCH};

const MAX_REQUEST: u64 = 32 << 10;
const MAX_FILE: u64 = 16 << 20;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Input {
    path: String,
    sha256: Option<String>,
    #[serde(default, deserialize_with = "absolute")]
    root: Option<String>,
    #[serde(default, deserialize_with = "absolute")]
    copy: Option<String>,
}

// A missing pin means a direct check by project ID. Never treat an explicit
// null or empty path as permission to follow a repaired project elsewhere.
fn absolute<'de, D: serde::Deserializer<'de>>(d: D) -> Result<Option<String>, D::Error> {
    let path = String::deserialize(d)?;
    if !path.starts_with('/') || path.len() >= 4096 {
        return Err(serde::de::Error::custom("invalid absolute path"));
    }
    Ok(Some(path))
}

pub(super) struct Check {
    path: CString,
    pub(super) root: Option<String>,
    reference: Option<Reference>,
}

enum Reference {
    Digest(String),
    Copy { parent: String, name: CString },
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Sample {
    bytes: Revision,
    modified_unix_ms: Option<Revision>,
    sha256: String,
}

#[derive(Serialize)]
pub(super) struct Observation {
    #[serde(flatten)]
    project: Sample,
    matches: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    copy: Option<Sample>,
}

fn relative(path: &str) -> bool {
    path.len() < 4096
        && !path.split('/').any(|s| matches!(s, "" | "." | ".."))
        && !path.chars().any(project::files::display_control)
}

pub(super) fn request() -> Result<Check, Refusal> {
    let mut body = Vec::new();
    io::stdin()
        .take(MAX_REQUEST + 1)
        .read_to_end(&mut body)
        .map_err(|_| Refusal::Invalid)?;
    if body.len() as u64 > MAX_REQUEST {
        return Err(Refusal::Exhausted);
    }
    if body.trim_ascii_start().first() != Some(&b'{') {
        return Err(Refusal::Invalid);
    }
    let Input {
        path,
        sha256,
        root,
        copy,
    } = serde_json::from_slice(&body).map_err(|_| Refusal::Invalid)?;
    if !relative(&path) {
        return Err(Refusal::Invalid);
    }
    let reference = match (sha256, copy) {
        (None, None) => None,
        (Some(hex), None) if hex.len() == 64 && hex.bytes().all(|v| v.is_ascii_hexdigit()) => {
            Some(Reference::Digest(hex))
        }
        (None, Some(path)) if root.is_some() && relative(&path[1..]) => {
            let (parent, name) = path.rsplit_once('/').ok_or(Refusal::Invalid)?;
            Some(Reference::Copy {
                parent: if parent.is_empty() { "/" } else { parent }.to_owned(),
                name: CString::new(name).map_err(|_| Refusal::Invalid)?,
            })
        }
        _ => return Err(Refusal::Invalid),
    };
    Ok(Check {
        path: CString::new(path).map_err(|_| Refusal::Invalid)?,
        root,
        reference,
    })
}

impl Check {
    pub(super) fn observe(
        &self,
        root: &str,
        identity: DirectoryIdentity,
    ) -> Result<Observation, Refusal> {
        if self.root.as_deref().is_some_and(|pin| pin != root) {
            return Err(Refusal::Stale);
        }
        let pin = || project::pin_directory(root, identity).map_err(|_| Refusal::Stale);
        let directory = pin()?;
        let target = Regular::pin(&directory, &self.path)?;
        let (sample, matches, copy) = match &self.reference {
            Some(Reference::Copy { parent, name }) => {
                let (folder, identity) = project::review(parent.clone())?;
                if folder.root != *parent {
                    return Err(Refusal::Denied);
                }
                let directory = project::pin_directory(parent, identity)?;
                let other = Regular::pin(&directory, name)?;
                if target.before.dev() == other.before.dev()
                    && target.before.ino() == other.before.ino()
                {
                    return Err(Refusal::Conflict);
                }
                // Pin both names before the first byte and verify both after
                // the last. Equal mtimes are neither required nor sufficient.
                let sample = Sample::read(&target)?;
                let copy = Sample::read(&other)?;
                other.verify(
                    &project::pin_directory(parent, identity).map_err(|_| Refusal::Stale)?,
                )?;
                let matches = sample.sha256 == copy.sha256;
                (sample, Some(matches), Some(copy))
            }
            reference => {
                let sample = Sample::read(&target)?;
                let matches = if let Some(Reference::Digest(hex)) = reference {
                    Some(hex.eq_ignore_ascii_case(&sample.sha256))
                } else {
                    None
                };
                (sample, matches, None)
            }
        };
        target.verify(&pin()?)?;
        Ok(Observation {
            project: sample,
            matches,
            copy,
        })
    }
}

impl Sample {
    fn read(target: &Regular<'_>) -> Result<Self, Refusal> {
        let before = &target.before;
        if before.len() > MAX_FILE {
            return Err(Refusal::Exhausted);
        }
        let file = target.open()?;
        let mut digest = Sha256::new();
        let mut data = file.take(before.len() + 1);
        let mut buf = [0; 32 << 10];
        loop {
            let n = data.read(&mut buf).map_err(|_| Refusal::Offline)?;
            if n == 0 {
                break;
            }
            digest.update(&buf[..n]);
        }
        if data.limit() != 1 {
            return Err(Refusal::Stale);
        }
        Ok(Self {
            bytes: Revision(before.len()),
            modified_unix_ms: before
                .modified()
                .ok()
                .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
                .and_then(|d| u64::try_from(d.as_millis()).ok())
                .map(Revision),
            sha256: format!("{:x}", digest.finalize()),
        })
    }
}
