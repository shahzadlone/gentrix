//! Portable exports use only reviewed drafts. Recovery backups take the
//! actual on-disk bytes, never a draft, built-in template or approved copy.
use super::edit::{Section, document, rewrite};
use super::{Resolved, error, import, invalid, model, resolve, store};
use crate::{Outcome, Refusal, print_outcome, print_private, private_copy};
use serde::Serialize;
use sha2::{Digest, Sha256};
use std::{collections::BTreeMap, fs, io, os::unix::fs::MetadataExt, path::Path};

pub(super) fn backup(requested: &Path, args: &[String]) -> io::Result<()> {
    let (folder, approval) = match args {
        [verb, folder] if verb == "review" => (folder, None),
        [verb, folder, approval] if verb == "save" => (folder, Some(approval.as_str())),
        _ => return Err(invalid()),
    };
    match disk_copy(requested, folder, approval) {
        Ok(result) => print_private(&result),
        Err(reason) => print_outcome(Outcome::Refused(reason)),
    }
}

fn disk_copy(
    requested: &Path,
    folder: &str,
    approval: Option<&str>,
) -> Result<serde_json::Value, Refusal> {
    // Bypass Source::load and the TOML parser. Recovery must also work for
    // a truncated UTF-8 sequence, and never mint a file when none exists.
    let source = fs::canonicalize(requested).map_err(|e| match e.kind() {
        io::ErrorKind::NotFound => Refusal::Missing,
        _ => Refusal::Denied,
    })?;
    let path = source.to_str().ok_or(Refusal::Invalid)?;
    let (bytes, meta) = private_copy::read_profile(&source, store::LIMIT)?;
    let domain = Sha256::new()
        .chain_update(b"gentrix.v1.profile.backup\0")
        .chain_update(meta.dev().to_be_bytes())
        .chain_update(meta.ino().to_be_bytes())
        .chain_update(meta.ctime().to_be_bytes())
        .chain_update(meta.ctime_nsec().to_be_bytes())
        .chain_update(path.as_bytes())
        .finalize();
    let mut result =
        private_copy::publish(folder, approval, &bytes, "gentrix-profile.backup", &domain)?;
    result["sourcePath"] = path.into();
    Ok(result)
}

pub(super) fn exact(profile: &Resolved) -> io::Result<String> {
    let source = toml::to_string(&profile.intent).map_err(io::Error::other)?;
    if source.len() as u64 > store::LIMIT {
        return Err(error("expanded profile exceeds 256 KiB"));
    }
    if resolve(&source)?.intent != profile.intent {
        return Err(error(
            "expanded profile does not preserve the same settings",
        ));
    }
    Ok(source)
}

#[derive(Serialize)]
struct Preview {
    source: String,
    added: usize,
    changed: usize,
}

fn bindings() -> io::Result<Preview> {
    let (draft, incoming) = import::inputs()?;
    let (_, root) = model::parse(&draft)?;
    let updates = document(&draft, root.get_ref(), Section::Bindings)?;
    let (mut prior, original) = model::parse(&incoming)?;
    let doc = document(&incoming, original.get_ref(), Section::Bindings)?;
    // Unlike shortcut import, this is additive: never delete a target-only
    // mapping to make room for a different leader or a physical alias.
    let mut desired: BTreeMap<_, _> = doc
        .entries
        .iter()
        .map(|entry| (entry.key.as_str(), entry.value))
        .collect();
    let (mut added, mut changed) = (0, 0);
    for entry in &updates.entries {
        match desired.insert(entry.key.as_str(), entry.value) {
            None => added += 1,
            Some(old) if old != entry.value => changed += 1,
            _ => (),
        }
    }
    if added == 0 && changed == 0 {
        return Ok(Preview {
            source: incoming,
            added,
            changed,
        });
    }
    let source = rewrite(&incoming, &doc, desired)?;
    let mut merged = resolve(&source)?;
    prior.intent["bindings"] = serde_json::Value::Null;
    merged.intent["bindings"] = serde_json::Value::Null;
    if prior.intent != merged.intent {
        return Err(error("copy would change unrelated settings"));
    }
    Ok(Preview {
        source,
        added,
        changed,
    })
}

pub(super) fn run(args: &[String]) -> io::Result<()> {
    let preview = match args {
        [op] if op == "draft" => Preview {
            source: exact(&resolve(&store::proposal("-")?)?)?,
            added: 0,
            changed: 0,
        },
        [op] if op == "bindings" => bindings()?,
        [op, ..] if op == "review" || op == "save" => {
            return private_copy::run(
                args,
                "gentrix-profile.toml",
                b"gentrix.v1.profile.export\0",
                store::LIMIT,
                |bytes| {
                    let source = std::str::from_utf8(bytes).map_err(|_| Refusal::Invalid)?;
                    resolve(source).map(|_| ()).map_err(|_| Refusal::Invalid)
                },
            );
        }
        _ => return Err(invalid()),
    };
    serde_json::to_writer(io::stdout().lock(), &preview)?;
    println!();
    Ok(())
}
