//! Export never consults or replaces the installed profile. The only inputs
//! are the reviewed draft and (for an update) the destination's source text.
use super::edit::{Section, document, rewrite};
use super::{Resolved, error, import, invalid, model, resolve, store};
use crate::{Refusal, private_copy};
use serde::Serialize;
use std::{collections::BTreeMap, io};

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
