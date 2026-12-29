use super::{
    ACTIONS, Active, Section, Selection, canonical, document, error, parse, resolve, store,
};
use crate::config::edit::rewrite;
use crate::config::model::bindings::check_removals;
use std::collections::{BTreeMap, BTreeSet};
use std::io;

pub(super) fn stage(source: &str, mode: &str, rows: Vec<Selection>) -> io::Result<Active> {
    if source.len() > store::LIMIT as usize {
        return Err(error("profile exceeds 256 KiB"));
    }
    if rows.len() > 512 {
        return Err(error("at most 512 shortcut rows"));
    }
    match mode {
        "merge" | "replace" if !rows.is_empty() => (),
        "reset" if rows.is_empty() => (),
        _ => {
            return Err(error(
                "select shortcuts to merge or replace, or use reset without rows",
            ));
        }
    }
    let (mut prior, root) = parse(source)?;
    let doc = document(source, root.get_ref(), Section::Bindings)?;
    let mut desired = BTreeMap::new();
    if mode == "merge" {
        let new_leader = rows.iter().any(|r| r.action == "leader");
        for entry in &doc.entries {
            if !new_leader || entry.value != "leader" {
                desired.insert(entry.key.clone(), entry.value.to_owned());
            }
        }
    }
    let mut selected = BTreeSet::new();
    let mut removals = Vec::new();
    for (i, row) in rows.into_iter().enumerate() {
        let number = i + 1;
        let chord =
            canonical(&row.chord).map_err(|why| error(format!("selection {number}: {why}")))?;
        if !selected.insert(chord.clone()) {
            return Err(error(format!(
                "selection {number}: duplicate shortcut {chord}"
            )));
        }
        if row.action == "remove" {
            desired.remove(&chord);
            removals.push(chord);
        } else if ACTIONS.contains(&row.action.as_str()) {
            desired.insert(chord, row.action);
        } else {
            return Err(error(format!(
                "selection {number}: choose a supported action"
            )));
        }
    }
    if !removals.is_empty() {
        let leader = desired
            .iter()
            .find(|(_, action)| action.as_str() == "leader")
            .map_or("ctrl+space", |(key, _)| key.as_str());
        check_removals(leader, desired.keys().chain(&removals).map(String::as_str))
            .map_err(error)?;
    }
    let updated = rewrite(source, &doc, desired)?;
    let value = resolve(&updated)?;
    prior.intent["bindings"] = value.intent["bindings"].clone();
    if prior.intent != value.intent {
        return Err(error("edit would change unrelated settings"));
    }
    Ok(Active {
        source: updated,
        value,
        warning: None,
    })
}
