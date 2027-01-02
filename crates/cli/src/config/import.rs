//! Select settings from validated portable intent, not donor source text.
//! Applying a plan remains the only operation that can replace the profile.
use super::{Active, MINIMAL, Resolved, Source, display, error, model, report, store};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::{
    borrow::Cow,
    collections::BTreeSet,
    io::{self, Read},
};

const GROUPS: &[(&str, &str)] = &[
    ("appearance", "Appearance"),
    ("auto_start", "New spaces"),
    ("startup", "Startup tool"),
    ("environment", "Terminal default"),
    ("bay", "New Bay defaults"),
    ("navigation", "Navigation"),
];

#[derive(Serialize)]
struct Group<'a> {
    id: &'static str,
    label: &'static str,
    selected: bool,
    changes: Vec<Setting<'a>>,
}

#[derive(Serialize)]
struct Setting<'a> {
    key: &'a str,
    before: Option<Value>,
    after: Cow<'a, Value>,
}

fn get<'a>(intent: &'a Value, key: &str) -> Option<&'a Value> {
    key.split('.').try_fold(intent, |v, k| v.get(k))
}

struct Incoming {
    profile: Resolved,
    ignored: Vec<&'static str>,
    appearance: bool,
}

impl Incoming {
    fn read(source: &str) -> io::Result<Self> {
        let (profile, doc) = model::parse(source)?;
        let root = doc.get_ref();
        let mut ignored: Vec<_> = ["attention", "bindings", "list_keys", "layout", "route"]
            .into_iter()
            .filter(|name| root.contains_key(*name))
            .collect();
        if profile.origins.contains_key("navigation.pinned") {
            ignored.push("navigation.pinned");
        }
        Ok(Self {
            profile,
            ignored,
            appearance: root.contains_key("appearance"),
        })
    }

    fn groups<'a>(
        &'a self,
        current: &Resolved,
        selection: &[String],
    ) -> io::Result<Vec<Group<'a>>> {
        let mut chosen = BTreeSet::new();
        for name in selection {
            if !GROUPS.iter().any(|(id, _)| id == name) {
                return Err(error("unknown import group"));
            }
            if !chosen.insert(name.as_str()) {
                return Err(error("duplicate import group"));
            }
        }
        let mut groups = Vec::new();
        for &(id, label) in GROUPS {
            let mut available = false;
            let mut changes = Vec::new();
            for (key, origin) in &self.profile.origins {
                let Some((section, field)) = key.split_once('.') else {
                    continue;
                };
                // Appearance is a complete look. A partial navigation or
                // workspace fragment is not permission to reset other keys.
                let included = match section {
                    "appearance" => id == section && self.appearance,
                    "workspace" => id == field && origin.name == "profile",
                    "bay" | "navigation" => {
                        id == section && field != "pinned" && origin.name == "profile"
                    }
                    _ => false,
                };
                if !included {
                    continue;
                }
                available = true;
                let before = get(&current.intent, key);
                let after = get(&self.profile.intent, key).unwrap();
                if before != Some(after) {
                    changes.push(Setting {
                        key,
                        before: before.cloned(),
                        after: Cow::Borrowed(after),
                    });
                }
            }
            // A whole look resets optional choices missing from an older
            // donor. Do not add new intent when both profiles omit them.
            if id == "appearance" && available {
                for key in ["appearance.padding", "appearance.ligatures"] {
                    if self.profile.origins.contains_key(key) {
                        continue;
                    }
                    let Some(before) = get(&current.intent, key) else {
                        continue;
                    };
                    let default: Value = if key == "appearance.padding" {
                        4.into()
                    } else {
                        "font".into()
                    };
                    if before != &default {
                        changes.push(Setting {
                            key,
                            before: Some(before.clone()),
                            after: Cow::Owned(default),
                        });
                    }
                }
            }
            let selected = chosen.contains(id);
            if available {
                groups.push(Group {
                    id,
                    label,
                    selected,
                    changes,
                });
            } else if selected {
                return Err(error(format!(
                    "{label} not provided by the incoming profile"
                )));
            }
        }
        Ok(groups)
    }
}

struct Draft<'a> {
    source: Cow<'a, str>,
    groups: Vec<Group<'a>>,
    profile: Resolved,
}

fn merge<'a>(
    source: &'a str,
    incoming: &'a Incoming,
    selection: &[String],
) -> io::Result<Draft<'a>> {
    let (mut profile, root) = model::parse(source)?;
    let groups = incoming.groups(&profile, selection)?;
    let mut updates = display::Updates::new();
    for group in groups.iter().filter(|g| g.selected) {
        for setting in &group.changes {
            let (section, key) = setting.key.split_once('.').unwrap();
            updates
                .entry(section)
                .or_default()
                .push((key, setting.after.as_ref().clone()));
        }
    }
    let source = display::patch(source, root.get_ref(), &mut profile, updates)?;
    Ok(Draft {
        source,
        groups,
        profile,
    })
}

pub(super) fn inputs() -> io::Result<(String, String)> {
    #[derive(Deserialize)]
    #[serde(deny_unknown_fields)]
    struct Inputs {
        source: String,
        incoming: String,
    }
    // Both source files can expand sixfold under JSON escaping.
    let limit = store::LIMIT * 12 + 128;
    let mut bytes = Vec::new();
    io::stdin().lock().take(limit + 1).read_to_end(&mut bytes)?;
    if bytes.len() as u64 > limit {
        return Err(error("each profile must be at most 256 KiB"));
    }
    let Inputs { source, incoming } = serde_json::from_slice(&bytes)
        .map_err(|_| error("expected a JSON draft with source and incoming TOML"))?;
    if source.len() as u64 > store::LIMIT || incoming.len() as u64 > store::LIMIT {
        return Err(error("profile exceeds 256 KiB"));
    }
    Ok((source, incoming))
}

pub(super) fn stage(selection: &[String]) -> io::Result<()> {
    let (source, incoming) = inputs()?;
    let incoming = Incoming::read(&incoming)?;
    let draft = merge(&source, &incoming, selection)?;
    #[derive(Serialize)]
    struct Preview<'a> {
        source: &'a str,
        groups: Vec<Group<'a>>,
        ignored: &'a [&'static str],
        appearance: &'a Value,
        readiness: Vec<String>,
    }
    serde_json::to_writer(
        io::stdout().lock(),
        &Preview {
            source: &draft.source,
            groups: draft.groups,
            ignored: &incoming.ignored,
            appearance: &draft.profile.intent["appearance"],
            readiness: draft.profile.readiness,
        },
    )?;
    println!();
    Ok(())
}

pub(super) fn plan(file: &Source, input: &str, selection: &[String]) -> io::Result<()> {
    let incoming = Incoming::read(&store::proposal(input)?)?;
    let source = file.current.as_deref().unwrap_or(MINIMAL);
    let draft = merge(source, &incoming, selection)?;
    let updated = Active {
        source: draft.source.into_owned(),
        value: draft.profile,
        warning: None,
    };
    report(file, &updated, Some((&model::resolve(source)?, false)))
}
