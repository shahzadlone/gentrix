//! One explicitly named file, never a directory scan or an invocation of a
//! repository tool. The path, file and reference digest stay on this client.
use super::*;
use crate::project_file::Regular;
use gentrix_local::project;
use serde::{Deserialize, Serialize};
use std::{ffi::CString, time::UNIX_EPOCH};

const MAX_REQUEST: u64 = 32 << 10;
const MAX_FILE: u64 = 16 << 20;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Input {
    path: String,
    sha256: Option<String>,
    #[serde(default, deserialize_with = "selected_root")]
    root: Option<String>,
}

// A missing pin means a direct check by project ID. Never treat an explicit
// null or empty path as permission to follow a repaired project elsewhere.
fn selected_root<'de, D: serde::Deserializer<'de>>(d: D) -> Result<Option<String>, D::Error> {
    let path = String::deserialize(d)?;
    if !path.starts_with('/') || path.len() >= 4096 {
        return Err(serde::de::Error::custom("invalid project root"));
    }
    Ok(Some(path))
}

pub(super) struct Check {
    path: CString,
    root: Option<String>,
    expected: Option<String>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub(super) struct Observation {
    bytes: Revision,
    modified_unix_ms: Option<Revision>,
    sha256: String,
    matches: Option<bool>,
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
    let Input { path, sha256, root } =
        serde_json::from_slice(&body).map_err(|_| Refusal::Invalid)?;
    if path.len() >= 4096
        || path.split('/').any(|s| matches!(s, "" | "." | ".."))
        || path.chars().any(project::files::display_control)
        || sha256
            .as_ref()
            .is_some_and(|s| s.len() != 64 || !s.bytes().all(|v| v.is_ascii_hexdigit()))
    {
        return Err(Refusal::Invalid);
    }
    Ok(Check {
        path: CString::new(path).map_err(|_| Refusal::Invalid)?,
        root,
        expected: sha256,
    })
}

impl Check {
    pub(super) fn observe(&self, project: &Project) -> Result<Observation, Refusal> {
        if self.root.as_ref().is_some_and(|root| root != &project.root) {
            return Err(Refusal::Stale);
        }
        let root = project::pin(project).map_err(|_| Refusal::Stale)?;
        let target = Regular::pin(&root, &self.path)?;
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
        target.verify(&project::pin(project).map_err(|_| Refusal::Stale)?)?;
        let sha256 = format!("{:x}", digest.finalize());
        Ok(Observation {
            bytes: Revision(before.len()),
            modified_unix_ms: before
                .modified()
                .ok()
                .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
                .and_then(|d| u64::try_from(d.as_millis()).ok())
                .map(Revision),
            matches: self
                .expected
                .as_ref()
                .map(|expected| expected.eq_ignore_ascii_case(&sha256)),
            sha256,
        })
    }
}
