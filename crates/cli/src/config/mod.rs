//! All profile operations run locally, before connecting to any service.
mod compare;
mod display;
mod edit;
mod effects;
mod export;
mod import;
mod keyboard;
mod list_keys;
mod model;
pub(super) mod routes;
mod setup;
mod shortcuts;
mod store;

use super::*;
use model::{Resolved, resolve};
use serde::Serialize;
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeSet,
    path::{Path, PathBuf},
};
use store::Source;

const MINIMAL: &str = "schema = 1\npreset = \"daily-1\"\n";
fn error(message: impl Into<String>) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, message.into())
}

struct Active {
    value: Resolved,
    source: String,
    warning: Option<String>,
}

impl Active {
    fn read(file: &Source) -> io::Result<Self> {
        let source = file.current.as_deref().unwrap_or(MINIMAL);
        match resolve(source) {
            Ok(value) => Ok(Self {
                value,
                source: source.to_owned(),
                warning: None,
            }),
            Err(reason) => {
                let Ok((value, source)) =
                    file.accepted().and_then(|text| Ok((resolve(&text)?, text)))
                else {
                    return Err(reason);
                };
                Ok(Self {
                    value,
                    source,
                    warning: Some(format!(
                        "Profile rejected ({reason}); showing the last approved revision. Repair the source before applying changes."
                    )),
                })
            }
        }
    }
    fn valid(&self) -> io::Result<()> {
        if let Some(reason) = &self.warning {
            return Err(error(reason.clone()));
        }
        Ok(())
    }
}

fn active() -> io::Result<Active> {
    Active::read(&Source::load(&store::default_path()?)?)
}

pub(super) fn workspace() -> io::Result<Value> {
    let mut active = active()?;
    active.valid()?;
    Ok(active.value.intent["workspace"].take())
}

fn host_allowed(workspace: &Value, startup: bool) -> bool {
    workspace["environment"] == "Host" && (!startup || workspace["startup"] == "Plain shell")
}

// Only creating a new named space consults auto_start. This is not a
// request to initialize a fresh desk, resume an old task, or open a tab.
#[derive(Clone, Copy, PartialEq, Serialize)]
#[serde(rename_all = "lowercase")]
pub(super) enum NewSpace {
    Empty,
    Shell,
    Unavailable,
}

impl NewSpace {
    pub(super) fn from_settings(workspace: &Value) -> Self {
        if workspace["auto_start"] != true {
            Self::Empty
        } else if host_allowed(workspace, true) {
            Self::Shell
        } else {
            Self::Unavailable
        }
    }
}

pub(super) fn check_host(startup: bool) -> io::Result<()> {
    if !host_allowed(&workspace()?, startup) {
        return Err(error(
            "configured startup tool or environment not supported; nothing started",
        ));
    }
    Ok(())
}

// Only an explicit local view requests the font family. Project pins and
// route labels are never part of the presentation projection.
fn desktop(resolved: &Resolved, local_font: bool) -> Value {
    let look = &resolved.intent["appearance"];
    let mut appearance = serde_json::json!({
        "theme":look["theme"], "background":look["background"], "motion":look["motion"],
        "intensity":look["intensity"], "speed":look["speed"], "density":look["density"],
        "finish":look["finish"],
        "pointer_shadow":look["pointer_shadow"], "caret_echo":look["caret_echo"],
    });
    if local_font {
        appearance["font"] = look["font"].clone();
        appearance["size"] = look["size"].clone();
    }
    for key in ["padding", "ligatures"] {
        if let Some(value) = look.get(key) {
            appearance[key] = value.clone();
        }
    }
    if look["theme"] == "Custom" {
        appearance["custom"] = look["custom"].clone();
    }
    let navigation = &resolved.intent["navigation"];
    let mut data = serde_json::json!({
        "appearance":appearance,
        "tabStyle":navigation["tabs"],
        "tabWheel":navigation["tab_wheel"],
        "tabDisplay":{},
        "keyboard":keyboard::desktop(resolved)
    });
    if local_font {
        data["tabDisplay"]["agents"] = navigation["agents"].clone();
        data["tabDisplay"]["sort"] = navigation["sort"].clone();
        let attention = &resolved.intent["attention"];
        data["questionDelivery"] = serde_json::json!({
            "grouped":model::grouped_questions(&resolved.intent),
            "quietHours":attention["quiet_hours"], "coalesceMs":attention["coalesce_ms"]
        });
    }
    for key in display::TAB_DISPLAY {
        if let Some(value) = navigation.get(key) {
            data["tabDisplay"][key] = value.clone();
        }
    }
    data
}

#[derive(Clone, Copy)]
pub(super) enum Presentation {
    Public,
    LocalFont,
    Workspace,
}

pub(super) fn presentation(view: Presentation) -> io::Result<Value> {
    let active = active().ok();
    let mut data = if let Some(profile) = &active {
        let mut data = desktop(&profile.value, !matches!(view, Presentation::Public));
        data["profileRejected"] = profile.warning.is_some().into();
        data
    } else {
        serde_json::json!({"tabStyle":null,"tabWheel":null,"tabDisplay":{},
                          "keyboard":null,"appearance":null,"profileRejected":true})
    };
    // Only workspace bootstrap needs the independent recovery table. A bad
    // file, even without a last approved revision, must not disable it.
    if matches!(view, Presentation::Workspace) {
        // A fallback may supply the look, not authority for another shell.
        data["hostAllowed"] = active
            .is_some_and(|profile| {
                profile.warning.is_none() && host_allowed(&profile.value.intent["workspace"], false)
            })
            .into();
        data["builtinKeyboard"] = serde_json::to_value(keyboard::desktop(&resolve(MINIMAL)?))?;
    }
    Ok(data)
}

pub(super) fn park_seconds() -> io::Result<Option<u32>> {
    let profile = active()?;
    if let Some(warning) = profile.warning {
        eprintln!("{warning}");
    }
    let timer = &profile.value.intent["navigation"]["park_seconds"];
    if timer == "unlimited" {
        Ok(None)
    } else {
        timer
            .as_u64()
            .and_then(|n| u32::try_from(n).ok())
            .map(Some)
            .ok_or_else(|| error("invalid navigation.park_seconds"))
    }
}

#[derive(Serialize)]
struct Change<'a> {
    key: String,
    before: Option<&'a Value>,
    after: Option<&'a Value>,
}

fn diff<'a>(
    prefix: &str,
    before: Option<&'a Value>,
    after: Option<&'a Value>,
    changes: &mut Vec<Change<'a>>,
) {
    if before == after {
        return;
    }
    if let (Some(Value::Object(a)), Some(Value::Object(b))) = (before, after) {
        for key in a.keys().chain(b.keys()).collect::<BTreeSet<_>>() {
            let path = if prefix.is_empty() {
                key.clone()
            } else {
                format!("{prefix}.{key}")
            };
            diff(&path, a.get(key), b.get(key), changes);
        }
    } else {
        changes.push(Change {
            key: prefix.to_owned(),
            before,
            after,
        });
    }
}

#[derive(Serialize)]
struct OriginChange<'a> {
    key: &'a str,
    before: &'a str,
    after: &'a str,
}

type SourceSpans<'a> = std::collections::BTreeMap<&'a str, &'a std::ops::Range<usize>>;

fn source_spans<'a>(
    origins: impl IntoIterator<Item = (&'a String, &'a model::Origin)>,
) -> SourceSpans<'a> {
    origins
        .into_iter()
        .filter_map(|(key, origin)| Some((key.as_str(), origin.span.as_ref()?)))
        .collect()
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Report<'a> {
    path: &'a Path,
    present: bool,
    source: &'a str,
    #[serde(flatten)]
    resolved: &'a Resolved,
    source_spans: SourceSpans<'a>,
    keyboard: keyboard::Keyboard<'a>,
    effects: &'static [effects::Effect],
    fingerprint: String,
    base: String,
    warning: Option<&'a str>,
    can_rollback: bool,
    plan: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    source_unchanged: Option<bool>,
    changes: Vec<Change<'a>>,
    origin_changes: Vec<OriginChange<'a>>,
    route_changes: Vec<routes::RouteChange<'a>>,
}

fn digest(value: &impl Serialize) -> io::Result<String> {
    Ok(format!("{:x}", Sha256::digest(serde_json::to_vec(value)?)))
}

fn report(file: &Source, active: &Active, review: Option<(&Resolved, bool)>) -> io::Result<()> {
    let mut changes = Vec::new();
    let mut origin_changes = Vec::new();
    let plan = review.map(|(prior, rollback)| {
        // New and removed settings already have an absent side in the value
        // diff. Existing settings can change origin even with identical intent.
        for (key, before) in &prior.origins {
            if let Some(after) = active.value.origins.get(key)
                && before.name != after.name
            {
                origin_changes.push(OriginChange {
                    key,
                    before: before.name,
                    after: after.name,
                });
            }
        }
        diff(
            "",
            Some(&prior.intent),
            Some(&active.value.intent),
            &mut changes,
        );
        file.plan(&active.source, rollback)
    });
    let fingerprint = digest(&active.value.intent)?;
    let can_rollback = active.warning.is_none()
        && file
            .previous()?
            .is_some_and(|s| s != active.source && resolve(&s).is_ok());
    let report = Report {
        path: &file.path,
        present: file.current.is_some(),
        source: &active.source,
        resolved: &active.value,
        source_spans: source_spans(&active.value.origins),
        keyboard: keyboard::desktop(&active.value),
        effects: effects::ALL,
        fingerprint,
        base: file.plan("", false),
        warning: active.warning.as_deref(),
        can_rollback,
        plan,
        source_unchanged: review.map(|_| file.source_unchanged(&active.source)),
        changes,
        origin_changes,
        route_changes: review.map_or_else(Vec::new, |(prior, _)| {
            routes::changes(&prior.intent, &active.value.intent)
        }),
    };
    println!("{}", serde_json::to_string(&report)?);
    Ok(())
}

enum Review<'a> {
    Plan,
    Editor,
    Apply(&'a str),
}

fn review(requested: &Path, file: &mut Source, source: &str, mode: Review<'_>) -> io::Result<()> {
    let prior = Active::read(file)?;
    prior.valid()?;
    let rollback = source == "--previous";
    let source = if rollback {
        file.previous()?
            .ok_or_else(|| error("no previous profile"))?
    } else {
        store::proposal(source)?
    };
    // Only failures in the proposed text own a cursor location. Never
    // project locations in the installed profile onto a different draft.
    let value = match model::validated(&source) {
        Ok((value, _)) => value,
        Err(issue) => {
            if matches!(mode, Review::Editor) {
                print_private(&serde_json::json!({
                    "base": file.plan("", false), "draftError": issue,
                }))?;
            }
            return Err(issue.error());
        }
    };
    let candidate = Active {
        value,
        source,
        warning: None,
    };
    if let Review::Apply(proof) = mode {
        if proof != file.plan(&candidate.source, rollback) {
            return Err(error("profile or proposal changed; review again"));
        }
        file.publish(requested, &candidate.source)?;
        file.current = Some(candidate.source.clone());
        report(file, &candidate, None)
    } else {
        report(file, &candidate, Some((&prior.value, rollback)))
    }
}

fn compare_source(file: &Source, args: &[String]) -> io::Result<()> {
    #[derive(serde::Deserialize)]
    #[serde(deny_unknown_fields)]
    struct Inputs {
        original: String,
        draft: String,
    }
    let Inputs { original, draft } = match args {
        [original, draft] if original != "-" || draft != "-" => Inputs {
            original: store::proposal(original)?,
            draft: store::proposal(draft)?,
        },
        [] => {
            // Two UTF-8 sources with worst-case JSON escaping plus framing.
            let limit = store::LIMIT * 12 + 128;
            let mut bytes = Vec::new();
            io::stdin().lock().take(limit + 1).read_to_end(&mut bytes)?;
            if bytes.len() as u64 > limit {
                return Err(error("profile comparison exceeds input limit"));
            }
            serde_json::from_slice(&bytes)?
        }
        _ => return Err(invalid()),
    };
    if original.len() as u64 > store::LIMIT || draft.len() as u64 > store::LIMIT {
        return Err(error("profile exceeds 256 KiB"));
    }
    // Never replace a rejected on-disk document with the approved backup.
    // Comparison only reads. Plan and apply retain their own validity gates.
    let source = file.current.as_deref().unwrap_or(MINIMAL);
    #[derive(Serialize)]
    struct Comparison<'a> {
        path: &'a Path,
        base: String,
        present: bool,
        source: &'a str,
        error: Option<String>,
        regions: Vec<compare::Region<'a>>,
    }
    let result = Comparison {
        path: &file.path,
        base: file.plan("", false),
        present: file.current.is_some(),
        source,
        error: resolve(source).err().map(|reason| reason.to_string()),
        regions: compare::regions(&original, &draft, source),
    };
    serde_json::to_writer(io::stdout().lock(), &result)?;
    println!();
    Ok(())
}

pub fn run(args: &[String]) -> io::Result<()> {
    let (path, args) = match args {
        [flag, path, rest @ ..] if flag == "--file" => (Some(path), rest),
        _ => (None, args),
    };
    let [command, args @ ..] = args else {
        return Err(invalid());
    };
    match command.as_str() {
        "compare-setups" => return setup::compare(args),
        "migrate" if path.is_none() => return model::migration::run(args),
        "export" if path.is_none() && !matches!(args, [flag] if flag == "--exact") => {
            return export::run(args);
        }
        "import" if args.first().is_some_and(|s| s == "stage") => return import::stage(&args[1..]),
        "list-keys" => return list_keys::run(args),
        "appearance" => return display::run(display::Editor::Appearance, args),
        "tab-display" => return display::run(display::Editor::Tabs, args),
        "recovery" => return display::run(display::Editor::Recovery, args),
        "alerts" => return display::alerts(args),
        "workspace" => return display::workspace(args),
        _ => {}
    }
    let path = match path {
        Some(path) => std::path::absolute(path)?,
        None => store::default_path()?,
    };
    if command == "backup" {
        return export::backup(&path, args);
    }
    if command == "shortcuts" {
        return shortcuts::run(&path, args);
    }
    let mut file = Source::load(&path)?;
    match (command.as_str(), args) {
        ("show", []) => report(&file, &Active::read(&file)?, None),
        ("import", [op, incoming, groups @ ..]) if op == "plan" => {
            if groups.is_empty() {
                return Err(error("select at least one settings group to review"));
            }
            import::plan(&file, incoming, groups)
        }
        ("compare", args) => compare_source(&file, args),
        ("keys", []) => {
            let active = Active::read(&file)?;
            let keys: Vec<_> = active
                .value
                .origins
                .keys()
                .filter(|key| {
                    !matches!(
                        key.split('.').next(),
                        Some("bindings" | "list_keys" | "route" | "layout")
                    )
                })
                .collect();
            println!(
                "{}",
                serde_json::json!({"keys":keys,"warning":active.warning.is_some()})
            );
            Ok(())
        }
        ("desktop", [] | [_]) if args.is_empty() || args[0] == "--local-font" => {
            // Reload never substitutes the approved backup for a rejected
            // edit. Each open window keeps its own last working presentation.
            let resolved = resolve(file.current.as_deref().unwrap_or(MINIMAL))?;
            let mut data = desktop(&resolved, !args.is_empty());
            if !args.is_empty() {
                data["hostAllowed"] = host_allowed(&resolved.intent["workspace"], false).into();
            }
            data["present"] = file.current.is_some().into();
            println!("{data}");
            Ok(())
        }
        ("init", []) => {
            if file.current.is_some() {
                return Err(error("profile already exists"));
            }
            let initial = Active::read(&file)?;
            file.publish(&path, MINIMAL)?;
            file.current = Some(MINIMAL.to_owned());
            report(&file, &initial, None)
        }
        ("check", args) => {
            let args = match args {
                [flag, rest @ ..] if flag == "--strict" => rest,
                _ => args,
            };
            let source = match args {
                [] => file.current.as_deref().unwrap_or(MINIMAL).to_owned(),
                [source] => store::proposal(source)?,
                _ => return Err(invalid()),
            };
            report(
                &file,
                &Active {
                    value: resolve(&source)?,
                    source,
                    warning: None,
                },
                None,
            )
        }
        ("export", [flag]) if flag == "--exact" => {
            let active = Active::read(&file)?;
            active.valid()?;
            print!("{}", export::exact(&active.value)?);
            Ok(())
        }
        ("explain", [key]) => {
            let active = Active::read(&file)?;
            let empty = Value::Object(Default::default());
            // A period can itself be the final key in a shortcut.
            let value = if let Some(chord) = key.strip_prefix("bindings.") {
                active.value.intent["bindings"].get(chord)
            } else {
                key.split('.')
                    .try_fold(&active.value.intent, |object, part| object.get(part))
                    .or_else(|| (key == "list_keys").then_some(&empty))
            }
            .ok_or_else(|| error("unknown setting"))?;
            let prefix = format!("{key}.");
            let origins: std::collections::BTreeMap<_, _> = active
                .value
                .origins
                .iter()
                .filter(|(name, _)| *name == key || name.starts_with(&prefix))
                .collect();
            let mut explanation = serde_json::json!({
                "key":key, "value":value, "origins":origins, "warning":active.warning,
                "effects":effects::for_key(key),
                "sourceSpans":source_spans(origins.iter().map(|(&key, &origin)| (key, origin))),
            });
            if key == "bindings" || key == "list_keys" || key.starts_with("list_keys.") {
                explanation["keyboard"] = serde_json::json!(keyboard::desktop(&active.value));
            }
            println!("{explanation}");
            Ok(())
        }
        ("plan", [flag, stdin]) if flag == "--editor" && stdin == "-" => {
            review(&path, &mut file, stdin, Review::Editor)
        }
        ("plan", [source]) => review(&path, &mut file, source, Review::Plan),
        ("apply", [source, proof]) if source != "--previous" => {
            review(&path, &mut file, source, Review::Apply(proof))
        }
        ("rollback", [proof]) => review(&path, &mut file, "--previous", Review::Apply(proof)),
        _ => Err(invalid()),
    }
}
