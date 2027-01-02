//! List navigation has a separate key space per surface. Only explicit
//! overrides belong to portable intent; the keyboard projection fills gaps.
use super::{Map, Node, Origin, Origins, Result, Value, at, check_keys, table};
use std::collections::BTreeMap;

#[rustfmt::skip]
pub(in crate::config) const CHOICES: &[&str] = &[
    "off", "pageup", "pagedown", "home", "end", "ctrl+home", "ctrl+end", "ctrl+j", "ctrl+k",
    "alt+up", "alt+down", "alt+home", "alt+end", "ctrl+pageup", "ctrl+pagedown",
];

const MOTIONS: [(&str, &str); 6] = [
    ("first", "ctrl+home"),
    ("last", "ctrl+end"),
    ("page_up", "pageup"),
    ("page_down", "pagedown"),
    ("previous", "off"),
    ("next", "off"),
];

#[rustfmt::skip]
const SCOPES: [(&str, [&str; MOTIONS.len()]); 3] = [
    ("search", ["search_first", "search_last", "search_page_up", "search_page_down",
                "search_previous", "search_next"]),
    ("palette", ["palette_first", "palette_last", "palette_page_up", "palette_page_down",
                 "palette_previous", "palette_next"]),
    ("activity", ["activity_first", "activity_last", "activity_page_up", "activity_page_down",
                  "activity_previous", "activity_next"]),
];

pub(in crate::config) fn keys() -> impl Iterator<Item = &'static str> + Clone {
    SCOPES.into_iter().flat_map(|(_, keys)| keys)
}

pub(super) fn resolve(node: &Node<'_>, origins: &mut Origins) -> Result<Map<String, Value>> {
    let fields = table(node, "list_keys")?;
    check_keys(fields, "list_keys", keys())?;
    let mut overrides = Map::new();
    for (_, keys) in SCOPES {
        let mut claimed = BTreeMap::new();
        for (key, (_, default)) in keys.into_iter().zip(MOTIONS) {
            let value = fields.get(key);
            let chord = if let Some(value) = value {
                let Some(chord) = value.get_ref().as_str().filter(|s| CHOICES.contains(s)) else {
                    return Err(at(
                        value,
                        format!("list_keys.{key} must be one of: {}", CHOICES.join(", ")),
                    ));
                };
                overrides.insert(key.into(), chord.into());
                origins.insert(format!("list_keys.{key}"), Origin::of(Some(value)));
                chord
            } else {
                default
            };
            if chord != "off"
                && let Some((other, prior)) = claimed.insert(chord, (key, value))
            {
                // Defaults do not conflict with each other. Point at the later
                // explicit assignment, even when the other claim is inherited.
                let location = value
                    .into_iter()
                    .chain(prior)
                    .max_by_key(|n| n.span().start)
                    .unwrap();
                let origin = |explicit| if explicit { "" } else { " (default)" };
                return Err(at(
                    location,
                    format!(
                        "list_keys conflict: {chord} assigned to {other}{} and {key}{}",
                        origin(prior.is_some()),
                        origin(value.is_some())
                    ),
                ));
            }
        }
    }
    Ok(overrides)
}

pub(in crate::config) type Lists<'a> = BTreeMap<&'static str, BTreeMap<&'static str, &'a str>>;

pub(in crate::config) fn desktop(intent: &Value) -> Lists<'_> {
    let overrides = &intent["list_keys"];
    SCOPES
        .into_iter()
        .map(|(scope, keys)| {
            let motions = keys
                .into_iter()
                .zip(MOTIONS)
                .map(|(key, (motion, default))| {
                    (motion, overrides[key].as_str().unwrap_or(default))
                })
                .collect();
            (scope, motions)
        })
        .collect()
}
