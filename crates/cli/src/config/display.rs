//! Edit only the requested settings in a validated in-memory draft.
use super::model::{STATUS_ITEMS, parse, resolve};
use super::{edit::splice, error, store};
use serde::Serialize;
use serde_json::Value;
use std::borrow::Cow;
use std::collections::BTreeSet;
use std::io;
use std::ops::Range;
use toml::{
    Spanned,
    de::{DeTable, DeValue},
};

type Node<'a> = Spanned<DeValue<'a>>;
type Change = (Range<usize>, String);

pub(super) const TAB_DISPLAY: [&str; 7] = [
    "tab_labels",
    "status_order",
    "tab_edge",
    "tab_visibility",
    "tab_fill",
    "tab_width",
    "tab_text",
];

fn tab_key(key: &str) -> bool {
    matches!(key, "tabs" | "tab_wheel" | "agents" | "sort") || TAB_DISPLAY.contains(&key)
}

#[derive(Clone, Copy)]
pub(super) enum Editor {
    Appearance,
    Tabs,
    Recovery,
}

impl Editor {
    fn section(self) -> &'static str {
        match self {
            Self::Appearance => "appearance",
            Self::Tabs | Self::Recovery => "navigation",
        }
    }
}

#[derive(Serialize)]
struct Draft<'a> {
    source: Cow<'a, str>,
    #[serde(flatten)]
    settings: Value,
}

// Keep string payloads safe in all four TOML quote styles. The profile model
// checks the case-sensitive choices when it resolves the edited document.
fn assignment(editor: Editor, key: &str, raw: &str, index: usize) -> io::Result<Value> {
    let section = editor.section();
    let invalid = |kind: &str| {
        error(format!(
            "assignment {index}: {section}.{key} must be {kind}"
        ))
    };
    let choice = |raw: &str| {
        if raw.is_empty() || !raw.bytes().all(|b| b.is_ascii_alphabetic() || b == b'_') {
            return Err(invalid("a choice name"));
        }
        Ok(Value::from(raw))
    };
    match (editor, key) {
        (Editor::Recovery, "park_seconds" | "bay_empty_seconds") if raw == "unlimited" => {
            Ok(raw.into())
        }
        (Editor::Recovery, "park_seconds" | "bay_empty_seconds")
        | (Editor::Appearance, "speed" | "intensity" | "size" | "padding")
        | (Editor::Tabs, "tab_width" | "tab_text") => raw
            .parse::<u32>()
            .ok()
            .filter(|_| raw.bytes().all(|b| b.is_ascii_digit()))
            .map(Value::from)
            .ok_or_else(|| invalid("a decimal integer")),
        (
            Editor::Appearance,
            "custom.base" | "custom.panel" | "custom.accent" | "custom.secondary",
        ) => {
            if raw.len() != 7
                || !raw.starts_with('#')
                || !raw[1..].bytes().all(|b| b.is_ascii_hexdigit())
            {
                return Err(invalid("a #RRGGBB color"));
            }
            Ok(raw.to_ascii_lowercase().into())
        }
        (
            Editor::Appearance,
            "theme" | "background" | "motion" | "density" | "finish" | "ligatures",
        ) => choice(raw),
        (Editor::Appearance, "font") if super::model::font_name(raw) => Ok(raw.into()),
        (Editor::Appearance, "font") => Err(invalid("a font family, not a path")),
        (Editor::Appearance, "pointer_shadow" | "caret_echo") => raw
            .parse::<bool>()
            .map(Value::from)
            .map_err(|_| invalid("true or false")),
        (Editor::Tabs, "status_order") => {
            let mut order = Vec::new();
            if !raw.is_empty() {
                for item in raw.split(',') {
                    if order.len() == STATUS_ITEMS.len() {
                        return Err(invalid(&format!(
                            "at most {} indicators",
                            STATUS_ITEMS.len()
                        )));
                    }
                    order.push(choice(item)?);
                }
            }
            Ok(Value::Array(order))
        }
        (Editor::Tabs, _) if tab_key(key) => choice(raw),
        _ => Err(error(format!("assignment {index}: unknown {section} key"))),
    }
}

fn field<'a, 's>(group: Option<&'a Node<'s>>, key: &str) -> Option<&'a Node<'s>> {
    group?.get_ref().as_table()?.get(key)
}

// Explicit table spans cover the header or inline braces. An implicit table's
// span covers only its name in the first dotted key or child header.
fn insert(
    source: &str,
    section: &str,
    group: Option<&Node<'_>>,
    fields: Vec<String>,
    changes: &mut Vec<Change>,
) {
    if fields.is_empty() {
        return;
    }
    let newline = if source.contains("\r\n") {
        "\r\n"
    } else {
        "\n"
    };
    let mut dotted = false;
    let mut header = false;
    let at = if let Some(node) = group {
        let span = node.span();
        match source.as_bytes()[span.start] {
            b'{' => {
                let at = span.start + 1;
                let mut text = fields.join(", ");
                if !node.get_ref().as_table().unwrap().is_empty() {
                    text.push(',');
                    if !source[at..].starts_with(char::is_whitespace) {
                        text.push(' ');
                    }
                }
                changes.push((at..at, text));
                return;
            }
            b'[' => source[span.end..]
                .find('\n')
                .map_or(source.len(), |i| span.end + i + 1),
            _ => {
                let line = source[..span.start].rsplit('\n').next().unwrap();
                let line = line.trim_start_matches('\u{feff}');
                if line.trim() == "[" {
                    // Only [appearance.custom] exists. Give its parent a header
                    // here, even if the previous section isn't the root.
                    header = true;
                } else {
                    dotted = true;
                }
                span.start - line.len()
            }
        }
    } else {
        header = true;
        source.len()
    };
    let mut text = String::new();
    let unterminated = at == source.len() && !source.ends_with('\n');
    if unterminated {
        text.push_str(newline);
    }
    if header {
        text.push('[');
        text.push_str(section);
        text.push(']');
        text.push_str(newline);
    }
    for (i, field) in fields.iter().enumerate() {
        if i != 0 {
            text.push_str(newline);
        }
        if dotted {
            text.push_str(section);
            text.push('.');
        }
        text.push_str(field);
    }
    if !unterminated {
        text.push_str(newline);
    }
    changes.push((at..at, text));
}

// Both direct editors and selective import pass only schema-checked keys
// and values. Never copy a donor's raw TOML into an existing string token.
fn section_edits<'a>(
    source: &str,
    section: &str,
    group: Option<&Node<'_>>,
    expected: &mut Value,
    updates: impl IntoIterator<Item = (&'a str, Value)>,
    changes: &mut Vec<Change>,
) {
    let custom = field(group, "custom");
    let mut fields = Vec::new();
    let mut swatches = Vec::new();
    for (key, value) in updates {
        let swatch = key.strip_prefix("custom.");
        let (existing, target) = if let Some(name) = swatch {
            (field(custom, name), &mut expected["custom"][name])
        } else {
            let existing = if key == "background" {
                field(group, key).or_else(|| field(group, "effect"))
            } else {
                field(group, key)
            };
            (existing, &mut expected[key])
        };
        if let Some(node) = existing {
            if *target == value {
                continue;
            }
            let mut span = node.span();
            let replacement = if let Some(text) = value.as_str()
                && target.is_string()
            {
                let token = &source[span.clone()];
                let quotes = if token.starts_with("'''") || token.starts_with("\"\"\"") {
                    3
                } else {
                    1
                };
                span.start += quotes;
                span.end -= quotes;
                text.to_owned()
            } else {
                value.to_string()
            };
            changes.push((span, replacement));
        } else if let Some(name) = swatch
            && let Some(group) = custom
            && source[group.span()].starts_with(['[', '{'])
        {
            swatches.push(format!("{name} = {value}"));
        } else {
            fields.push(format!("{key} = {value}"));
        }
        *target = value;
    }
    insert(source, section, group, fields, changes);
    insert(source, "appearance.custom", custom, swatches, changes);
}

pub(super) type Updates<'a> = std::collections::BTreeMap<&'a str, Vec<(&'a str, Value)>>;

pub(super) fn patch<'a>(
    source: &'a str,
    root: &DeTable<'_>,
    profile: &mut super::Resolved,
    mut updates: Updates<'_>,
) -> io::Result<Cow<'a, str>> {
    let mut changes = Vec::new();
    // An existing but empty final header can share its insertion point
    // with completely new sections. Finish that header before appending.
    for (section, fields) in updates.extract_if(.., |key, _| root.contains_key(*key)) {
        section_edits(
            source,
            section,
            root.get(section),
            &mut profile.intent[section],
            fields,
            &mut changes,
        );
    }
    for (section, fields) in updates {
        section_edits(
            source,
            section,
            None,
            &mut profile.intent[section],
            fields,
            &mut changes,
        );
    }
    if changes.is_empty() {
        return Ok(Cow::Borrowed(source));
    }
    changes.sort_by_key(|(span, _)| span.start);
    let edited = splice(source, changes)?;
    let resolved = resolve(&edited)?;
    if resolved.intent != profile.intent {
        return Err(error(
            "edited profile does not match the requested settings",
        ));
    }
    *profile = resolved;
    Ok(Cow::Owned(edited))
}

fn draft<'a>(editor: Editor, source: &'a str, args: &[String]) -> io::Result<Draft<'a>> {
    let (mut profile, root) = parse(source)?;
    let section = editor.section();
    let mut seen = BTreeSet::new();
    let mut assignments = Vec::with_capacity(args.len());
    for (i, arg) in args.iter().enumerate() {
        let index = i + 1;
        let Some((key, raw)) = arg.split_once('=') else {
            return Err(error(format!("assignment {index}: expected KEY=VALUE")));
        };
        let value = assignment(editor, key, raw, index)?;
        if !seen.insert(key) {
            return Err(error(format!(
                "assignment {index}: duplicate {section}.{key}"
            )));
        }
        assignments.push((key, value));
    }
    let source = patch(
        source,
        root.get_ref(),
        &mut profile,
        Updates::from([(section, assignments)]),
    )?;
    let mut settings = profile.intent;
    settings
        .as_object_mut()
        .unwrap()
        .retain(|key, _| key == section);
    settings[section]
        .as_object_mut()
        .unwrap()
        .retain(|key, _| match editor {
            Editor::Appearance => true,
            Editor::Tabs => tab_key(key),
            Editor::Recovery => matches!(key.as_str(), "park_seconds" | "bay_empty_seconds"),
        });
    Ok(Draft { source, settings })
}

// A desktop question switch must not rewrite the routing policy for
// unsupported kinds. Preserve their order, even on an empty allow-list.
pub(super) fn alerts(args: &[String]) -> io::Result<()> {
    let source = store::proposal("-")?;
    let (mut profile, root) = parse(&source)?;
    let mut seen = BTreeSet::new();
    let mut updates = Updates::new();
    let mut clear = false;
    for (i, arg) in args.iter().enumerate() {
        let invalid = || error(format!("assignment {}: invalid alert setting", i + 1));
        let (key, raw) = arg.split_once('=').ok_or_else(invalid)?;
        if !seen.insert(key) {
            return Err(error(format!(
                "assignment {}: duplicate alert setting",
                i + 1
            )));
        }
        let update = match (key, raw) {
            ("alerts", "badges" | "grouped") => {
                updates
                    .entry("navigation")
                    .or_default()
                    .push((key, raw.into()));
                continue;
            }
            ("questions", "on" | "off") => {
                let routes = profile.intent["attention"]["notify"].as_array().unwrap();
                if routes.iter().any(|r| r == "question") == (raw == "on") {
                    continue;
                }
                let mut routes = routes.clone();
                if raw == "on" {
                    routes.push("question".into());
                } else {
                    routes.retain(|route| route != "question");
                }
                ("notify", Value::Array(routes))
            }
            ("quiet_hours", "off") => {
                clear = profile.intent["attention"].get(key).is_some();
                continue;
            }
            ("quiet_hours", value) if super::model::quiet_hours(value) => (key, value.into()),
            ("coalesce_ms", value) if value.bytes().all(|b| b.is_ascii_digit()) => {
                (key, value.parse::<i32>().map_err(|_| invalid())?.into())
            }
            _ => return Err(invalid()),
        };
        updates.entry("attention").or_default().push(update);
    }
    // Removing the only inline field changes where the next comma belongs.
    // Reparse before any insertions instead of splicing at stale positions.
    let (cleared, reparsed);
    let (base, root) = if clear {
        cleared = super::edit::without_field(
            &source,
            root.get_ref().get("attention").unwrap(),
            "quiet_hours",
        )?;
        profile.intent["attention"]
            .as_object_mut()
            .unwrap()
            .remove("quiet_hours");
        let (checked, table) = parse(&cleared)?;
        if checked.intent != profile.intent {
            return Err(error(
                "could not remove quiet hours without changing other settings",
            ));
        }
        reparsed = table;
        (&cleared, reparsed.get_ref())
    } else {
        (&source, root.get_ref())
    };
    let source = patch(base, root, &mut profile, updates)?;
    let attention = &profile.intent["attention"];
    let draft = Draft {
        source,
        settings: serde_json::json!({"delivery":{
            "alerts":profile.intent["navigation"]["alerts"],
            "questions":if super::model::includes_questions(&profile.intent) { "on" } else { "off" },
            "coalesce_ms":attention["coalesce_ms"],
            "quiet_hours":attention["quiet_hours"].as_str().unwrap_or("off")
        }}),
    };
    println!("{}", serde_json::to_string(&draft)?);
    Ok(())
}

// New spaces is one choice, not independent checkboxes. Disabling it
// leaves even an unavailable preferred tool exactly as the user wrote it.
pub(super) fn workspace(args: &[String]) -> io::Result<()> {
    use super::NewSpace;
    let source = store::proposal("-")?;
    let (mut profile, root) = parse(&source)?;
    let mut shell = None;
    let mut host = false;
    for arg in args {
        match arg.as_str() {
            "new_spaces=launcher" if shell.is_none() => shell = Some(false),
            "new_spaces=shell" if shell.is_none() => shell = Some(true),
            "environment=Host" if !host => host = true,
            _ => {
                return Err(error(
                    "expected new_spaces=launcher|shell or environment=Host, each at most once",
                ));
            }
        }
    }
    if shell == Some(true) && !host && profile.intent["workspace"]["environment"] != "Host" {
        return Err(error("select Host explicitly to start a Plain shell"));
    }
    let mut fields = Vec::new();
    if let Some(enabled) = shell {
        fields.push(("auto_start", enabled.into()));
        if enabled {
            fields.push(("startup", "Plain shell".into()));
        }
    }
    if host {
        fields.push(("environment", "Host".into()));
    }
    let source = patch(
        &source,
        root.get_ref(),
        &mut profile,
        Updates::from([("workspace", fields)]),
    )?;
    #[derive(Serialize)]
    struct WorkspaceDraft<'a> {
        source: Cow<'a, str>,
        workspace: &'a Value,
        origins: std::collections::BTreeMap<&'a str, &'a str>,
        mode: NewSpace,
    }
    let workspace = &profile.intent["workspace"];
    let draft = WorkspaceDraft {
        source,
        workspace,
        origins: profile
            .origins
            .iter()
            .filter_map(|(key, value)| Some((key.strip_prefix("workspace.")?, value.as_str())))
            .collect(),
        mode: NewSpace::from_settings(workspace),
    };
    println!("{}", serde_json::to_string(&draft)?);
    Ok(())
}

pub(super) fn run(editor: Editor, args: &[String]) -> io::Result<()> {
    let source = store::proposal("-")?;
    println!("{}", serde_json::to_string(&draft(editor, &source, args)?)?);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn patch<'a>(source: &'a str, args: &[&str]) -> io::Result<Draft<'a>> {
        let args: Vec<_> = args.iter().map(|s| s.to_string()).collect();
        draft(Editor::Appearance, source, &args)
    }

    #[test]
    fn creates_only_requested_fields_after_unterminated_comment() {
        let source = "schema=1\r\n[workspace]\r\nenvironment='Bay' # [appearance]";
        let result = patch(source, &["custom.panel=#AbCDef", "speed=010"]).unwrap();
        assert_eq!(
            result.source,
            format!("{source}\r\n[appearance]\r\ncustom.panel = \"#abcdef\"\r\nspeed = 10")
        );
        assert_eq!(result.settings["appearance"]["speed"], 10);
        assert_eq!(result.settings["appearance"]["custom"]["panel"], "#abcdef");
        assert_eq!(
            result.settings["appearance"],
            resolve(&result.source).unwrap().intent["appearance"]
        );
    }

    #[test]
    fn implicit_parent_gets_its_own_header_outside_previous_section() {
        let source = "schema=1\n[bay]\n  [ 'appearance' . custom ] # colors";
        let result = patch(source, &["motion=Still", "custom.base=#123456"]).unwrap();
        assert_eq!(
            result.source,
            "schema=1\n[bay]\n[appearance]\nmotion = \"Still\"\n  [ 'appearance' . custom ] # colors\nbase = \"#123456\""
        );
    }

    #[test]
    fn preserves_alias_quotes_and_child_before_parent() {
        let source = concat!(
            "schema=1\r\n[appearance.custom]\r\naccent = '#abcdef'\r\n",
            "[appearance] # scene\r\n\"effect\" = '''Matrix''' # keep\r\nspeed=0x64\r\n"
        );
        let result = patch(
            source,
            &[
                "speed=100",
                "background=Off",
                "custom.accent=#000000",
                "theme=Iris",
            ],
        )
        .unwrap();
        assert_eq!(
            result.source,
            concat!(
                "schema=1\r\n[appearance.custom]\r\naccent = '#000000'\r\n",
                "[appearance] # scene\r\ntheme = \"Iris\"\r\n\"effect\" = '''Off''' # keep\r\nspeed=0x64\r\n"
            )
        );
    }

    #[test]
    fn dotted_swatches_extend_the_enclosing_scope() {
        for (start, prefix, end) in [
            ("schema=1\n[appearance]\n", "", "\n"),
            ("schema=1\n", "appearance.", "\n"),
            ("schema=1\nappearance={", "", "}"),
        ] {
            let source = format!("{start}{prefix}'custom'.base='#aabbcc'{end}");
            let result = patch(&source, &["custom.accent=#010203", "custom.base=#004488"]).unwrap();
            let sep = if end == "}" { ", " } else { "\n" };
            assert_eq!(
                result.source,
                format!(
                    "{start}{prefix}custom.accent = \"#010203\"{sep}{prefix}'custom'.base='#004488'{end}"
                )
            );
        }
    }

    #[test]
    fn nested_inline_insertions_do_not_cross_scopes_or_touch_trailing_comments() {
        let source = "schema=1\nappearance={custom={panel='#000000',}, # keep\nspeed=50,}\n";
        let result = patch(
            source,
            &["intensity=200", "custom.secondary=#AABBCC", "speed=25"],
        )
        .unwrap();
        assert_eq!(
            result.source,
            "schema=1\nappearance={intensity = 200, custom={secondary = \"#aabbcc\", panel='#000000',}, # keep\nspeed=25,}\n"
        );
    }

    #[test]
    fn refuses_growth_beyond_the_proposal_limit() {
        let head = "schema=1\n#";
        let source = format!("{head}{}", "x".repeat(store::LIMIT as usize - head.len()));
        let err = patch(&source, &["theme=Iris"]).err().unwrap();
        assert_eq!(err.to_string(), "edited profile exceeds 256 KiB");
    }

    #[test]
    fn rejects_injected_assignments_even_inside_literal_strings() {
        let source = "schema=1\n[appearance]\ntheme='Iris'\n";
        for arg in [
            "theme=Source'\nspeed=100 #",
            "theme=iris",
            "speed=+10",
            "speed=",
            "speed=0x64",
            "speed=201",
            "effect=Matrix",
            "custom.accent=#12345a'",
        ] {
            assert!(patch(source, &[arg]).is_err());
        }
        assert!(patch(source, &["motion=Still", "motion=Subtle"]).is_err());
    }
}
