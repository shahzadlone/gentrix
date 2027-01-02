//! Resolve only portable data here. Machine capabilities never participate in identity.

pub(super) mod bindings;
pub(super) mod lists;
pub(super) mod migration;
pub(super) mod routes;

use serde_json::{Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::io;
use toml::Spanned;
use toml::de::{DeTable as Table, DeValue};

type Node<'a> = Spanned<DeValue<'a>>;
type Origins = BTreeMap<String, Origin>;

// Keep the parser's byte range with the winning value, before aliases,
// normalized chords and implicit defaults lose their source spelling.
#[derive(Debug, serde::Serialize)]
#[serde(transparent)]
pub(super) struct Origin {
    pub name: &'static str,
    #[serde(skip)]
    pub span: Option<std::ops::Range<usize>>,
}

impl Origin {
    fn of(node: Option<&Node<'_>>) -> Self {
        Self {
            name: if node.is_some() { "profile" } else { "daily-1" },
            span: node.map(Spanned::span).filter(|span| !span.is_empty()),
        }
    }
}
type Result<T, E = Problem> = std::result::Result<T, E>;

#[derive(Debug, serde::Serialize)]
pub(super) struct Resolved {
    pub intent: Value,
    pub origins: Origins,
    pub readiness: Vec<String>,
}

// daily-1 is a revision, not a pointer to the client's current preferences.
// The first choice is the default. An ordered list defaults to all its entries,
// in order. Optional lists have no implicit empty value.
type Fields = &'static [(&'static str, Rule)];

enum Rule {
    Schema,
    Group(Fields),
    Choice(&'static [&'static str]),
    OptionalChoice(&'static [&'static str]),
    Flag(bool),
    Integer {
        default: Option<u32>,
        min: u32,
        max: u32,
    },
    Timer,
    Color(&'static str),
    Font,
    Ordered(&'static [&'static str]),
    OptionalOrder(&'static [&'static str]),
    Pins,
    QuietHours,
    Bindings,
    ListKeys,
    Layouts,
    Routes,
}

use Rule::*;

const THEMES: &[&str] = &[
    "Source",
    "Iris",
    "Tide",
    "Ember",
    "Signal",
    "Orbit",
    "Orchid",
    "Saffron",
    "Glacier",
    "Oxide",
    "Fern",
    "Carbon",
    "Bloom",
    "Marine",
    "Sand",
    "Eclipse",
    "Clay",
    "Delft",
    "Lotus",
    "Willow",
    "Linen",
    "Quartz",
    "Mist",
    "Chalk",
    "Desert",
    "Gruvbox",
    "Solarized",
    "Dracula",
    "Nord",
    "Kanagawa",
    "TokyoNight",
    "Peachpuff",
    "Catppuccin",
    "RosePine",
    "Custom",
];
const TOOLS: &[&str] = &[
    "Plain shell",
    "Browser",
    "Work",
    "Changes",
    "Files",
    "agent:Gents",
    "agent:OMP",
    "agent:Pi",
    "agent:Claude Code",
    "agent:Codex",
    "agent:Gemini CLI",
    "agent:OpenCode",
    "agent:Muse",
    "agent:Antigravity",
    "agent:Cowork",
    "agent:Grok",
];
const PERCENT: Rule = Integer {
    default: Some(100),
    min: 10,
    max: 200,
};
const APPEARANCE: Fields = &[
    ("theme", Choice(THEMES)),
    (
        "background",
        Choice(&[
            "Matrix",
            "Aurora",
            "Constellation",
            "Ripples",
            "Contours",
            "Off",
        ]),
    ),
    ("font", Font),
    (
        "size",
        Integer {
            default: Some(14),
            min: 1,
            max: 256,
        },
    ),
    // The existing inner margin is a desktop default, not new portable
    // intent for profiles that predate the setting.
    (
        "padding",
        Integer {
            default: None,
            min: 0,
            max: 32,
        },
    ),
    ("ligatures", OptionalChoice(&["font", "on", "off"])),
    ("density", Choice(&["Roomy", "Compact"])),
    ("motion", Choice(&["Expressive", "Subtle", "Still"])),
    ("pointer_shadow", Flag(true)),
    ("caret_echo", Flag(true)),
    ("finish", Choice(&["Outline", "Glass", "Flush"])),
    ("leading", Choice(&["Work", "Shell"])),
    ("intensity", PERCENT),
    ("speed", PERCENT),
    (
        "custom",
        Group(&[
            ("base", Color("#0b0b0b")),
            ("panel", Color("#141414")),
            ("accent", Color("#06b250")),
            ("secondary", Color("#39e265")),
        ]),
    ),
];
const WORKSPACE: Fields = &[
    ("environment", Choice(&["Host", "Bay"])),
    ("startup", Choice(TOOLS)),
    ("auto_start", Flag(false)),
];
const BAY: Fields = &[
    ("mode", Choice(&["inherit", "original", "copy"])),
    ("suggestions", Flag(true)),
];
pub(super) const STATUS_ITEMS: &[&str] = &[
    "tabs", "panes", "parked", "reviews", "view", "position", "clock",
];
const NAVIGATION: Fields = &[
    ("tabs", Choice(&["mini_maps", "detailed_maps"])),
    (
        "tab_wheel",
        OptionalChoice(&["standard", "deliberate", "fast", "off"]),
    ),
    (
        "tab_edge",
        OptionalChoice(&["top", "bottom", "left", "right"]),
    ),
    (
        "tab_visibility",
        OptionalChoice(&["always", "multiple", "hover", "hidden"]),
    ),
    ("tab_fill", OptionalChoice(&["natural", "even"])),
    (
        "tab_labels",
        OptionalChoice(&["full", "name", "position", "smart", "maps"]),
    ),
    ("status_order", OptionalOrder(STATUS_ITEMS)),
    (
        "tab_width",
        Integer {
            default: None,
            min: 140,
            max: 400,
        },
    ),
    (
        "tab_text",
        Integer {
            default: None,
            min: 75,
            max: 150,
        },
    ),
    ("agents", Choice(&["nested_sub_agents", "inbox"])),
    ("alerts", Choice(&["badges", "grouped"])),
    ("park_seconds", Timer),
    ("bay_empty_seconds", Timer),
    ("group_by", Ordered(&["project", "host"])),
    ("sort", Choice(&["manual", "name", "recent"])),
    ("pinned", Pins),
    ("show_empty", Flag(false)),
];
const ATTENTION: Fields = &[
    ("notify", Ordered(&["approval", "question", "failure"])),
    (
        "coalesce_ms",
        Integer {
            default: Some(800),
            min: 0,
            max: i32::MAX as u32,
        },
    ),
    ("quiet_hours", QuietHours),
];
const DAILY_1: Fields = &[
    ("schema", Schema),
    ("preset", Choice(&["daily-1"])),
    ("appearance", Group(APPEARANCE)),
    ("workspace", Group(WORKSPACE)),
    ("bay", Group(BAY)),
    ("navigation", Group(NAVIGATION)),
    ("attention", Group(ATTENTION)),
    ("bindings", Bindings),
    ("list_keys", ListKeys),
    ("layout", Layouts),
    ("route", Routes),
];

// Don't print parser diagnostics, arbitrary key names or source lines. A rejected
// file can contain credentials even though the portable schema has no such fields.
struct Problem {
    offset: usize,
    reason: String,
}

fn at<T>(node: &Spanned<T>, reason: impl Into<String>) -> Problem {
    Problem {
        offset: node.span().start,
        reason: reason.into(),
    }
}

#[derive(serde::Serialize)]
pub(super) struct Diagnostic {
    byte: usize,
    line: usize,
    column: usize,
    reason: String,
}

impl Problem {
    fn locate(self, source: &str) -> Diagnostic {
        let before = &source[..source.floor_char_boundary(self.offset)];
        let line = 1 + before.bytes().filter(|&b| b == b'\n').count();
        let column = 1 + before
            .rsplit('\n')
            .next()
            .unwrap_or_default()
            .chars()
            .count();
        Diagnostic {
            byte: before.len(),
            line,
            column,
            reason: self.reason,
        }
    }
}

impl Diagnostic {
    pub(super) fn error(self) -> io::Error {
        io::Error::new(
            io::ErrorKind::InvalidData,
            format!(
                "line {}, column {}: {}",
                self.line, self.column, self.reason
            ),
        )
    }
}

pub(super) fn resolve(source: &str) -> io::Result<Resolved> {
    parse(source).map(|(profile, _)| profile)
}

pub(super) fn parse(source: &str) -> io::Result<(Resolved, Spanned<Table<'_>>)> {
    validated(source).map_err(Diagnostic::error)
}

pub(super) fn validated(source: &str) -> Result<(Resolved, Spanned<Table<'_>>), Diagnostic> {
    let document = Table::parse(source).map_err(|err| {
        let reason = if err.message().contains("duplicate") {
            "duplicate TOML key or table"
        } else if err.message().contains("recursion") {
            "TOML nesting limit exceeded"
        } else {
            "invalid TOML syntax or conflicting definitions"
        };
        Problem {
            offset: err.span().map_or(0, |s| s.start),
            reason: reason.into(),
        }
        .locate(source)
    })?;
    let root = document.get_ref();
    let mut origins = Origins::new();
    let intent = group("", root, DAILY_1, &mut origins).map_err(|err| err.locate(source))?;
    let readiness = readiness(&intent);
    let profile = Resolved {
        intent,
        origins,
        readiness,
    };
    Ok((profile, document))
}

fn distance(key: &str, candidate: &str) -> usize {
    // Only called on errors, and the row size depends only on a schema key.
    let mut row: Vec<_> = (0..=candidate.len()).collect();
    for (i, a) in key.bytes().enumerate() {
        let mut diagonal = i;
        row[0] = i + 1;
        for (j, b) in candidate.bytes().enumerate() {
            let previous = row[j + 1];
            row[j + 1] = (diagonal + usize::from(a != b)).min(1 + previous.min(row[j]));
            diagonal = previous;
        }
    }
    row[candidate.len()]
}

fn check_keys<'a>(
    table: &Table<'_>,
    section: &str,
    allowed: impl Iterator<Item = &'a str> + Clone,
) -> Result<()> {
    for key in table.keys() {
        let name = key.get_ref().as_ref();
        if section == "appearance" && name == "effect" {
            if table.contains_key("background") {
                return Err(at(
                    key,
                    "duplicate appearance.background (effect is an alias)",
                ));
            }
            continue;
        }
        if !allowed.clone().any(|k| k == name) {
            let nearest = allowed.clone().min_by_key(|k| distance(name, k)).unwrap();
            let scope = if section.is_empty() {
                "profile"
            } else {
                section
            };
            return Err(at(
                key,
                format!("unknown key in {scope}; did you mean {nearest}?"),
            ));
        }
    }
    Ok(())
}

fn table<'a, 's>(node: &'a Node<'s>, name: &str) -> Result<&'a Table<'s>> {
    node.get_ref()
        .as_table()
        .ok_or_else(|| at(node, format!("{name} must be a table")))
}

fn array<'a, 's>(node: &'a Node<'s>, name: &str) -> Result<&'a [Node<'s>]> {
    node.get_ref()
        .as_array()
        .map(AsRef::as_ref)
        .ok_or_else(|| at(node, format!("{name} must be an array")))
}

fn integer(node: &Node<'_>) -> Option<u32> {
    let n = node.get_ref().as_integer()?;
    u32::from_str_radix(n.as_str(), n.radix()).ok()
}

fn group(section: &str, input: &Table<'_>, fields: Fields, origins: &mut Origins) -> Result<Value> {
    check_keys(input, section, fields.iter().map(|&(name, _)| name))?;
    let mut output = Map::new();
    for &(name, ref rule) in fields {
        let path = if section.is_empty() {
            name.to_owned()
        } else {
            format!("{section}.{name}")
        };
        let node = if path == "appearance.background" {
            input.get(name).or_else(|| input.get("effect"))
        } else {
            input.get(name)
        };
        let value = match (rule, node) {
            (Group(children), _) => {
                let empty = Table::new();
                let child = match node {
                    Some(n) => table(n, &path)?,
                    None => &empty,
                };
                group(&path, child, children, origins)?
            }
            (Bindings, _) => bindings::resolve(node, origins)?,
            (ListKeys, Some(n)) => {
                let overrides = lists::resolve(n, origins)?;
                if overrides.is_empty() {
                    continue;
                }
                Value::Object(overrides)
            }
            (Layouts, Some(n)) => routes::layouts(n, origins)?,
            (Routes, _) => {
                let Some(routes) = routes::routes(input)? else {
                    continue;
                };
                routes
            }
            (
                Pins | QuietHours | Layouts | ListKeys | OptionalChoice(_) | OptionalOrder(_),
                None,
            ) => continue,
            (Schema, None) => {
                return Err(Problem {
                    offset: 0,
                    reason: "missing schema = 1".into(),
                });
            }
            (Choice(names), None) => Value::from(names[0]),
            (Flag(b), None) => Value::from(*b),
            (Integer { default, .. }, None) => {
                let Some(default) = default else { continue };
                Value::from(*default)
            }
            (Timer, None) => Value::from(600),
            (Font, None) => Value::from("bundled-mono-1"),
            (Color(code), None) => Value::from(*code),
            (Ordered(items), None) => {
                Value::Array(items.iter().copied().map(Value::from).collect())
            }
            (_, Some(n)) => setting(&path, rule, n)?,
        };
        if !matches!(rule, Group(_) | Bindings | ListKeys) {
            origins.insert(path, Origin::of(node));
        }
        output.insert(name.into(), value);
    }
    Ok(Value::Object(output))
}

pub(super) fn font_name(s: &str) -> bool {
    (1..=96).contains(&s.len())
        && s.trim() == s
        && s.starts_with(char::is_alphanumeric)
        && s.chars().all(|c| c.is_alphanumeric() || " -_.".contains(c))
}

fn setting(path: &str, rule: &Rule, node: &Node<'_>) -> Result<Value> {
    let text = node.get_ref().as_str();
    let expected = |kind: &str| at(node, format!("{path} must be {kind}"));
    match rule {
        Schema if integer(node) == Some(1) => Ok(1.into()),
        Schema => Err(at(node, "unsupported schema; expected schema = 1")),
        Choice(names) | OptionalChoice(names) => {
            let name = match (path, text) {
                ("workspace.startup", Some("Terminal")) => "Plain shell",
                ("workspace.startup", Some("Preview")) => "Browser",
                (_, Some(name)) => name,
                _ => return Err(expected("a string")),
            };
            if !names.contains(&name) {
                return Err(expected(&format!("one of: {}", names.join(", "))));
            }
            Ok(name.into())
        }
        Flag(_) => node
            .get_ref()
            .as_bool()
            .map(Value::Bool)
            .ok_or_else(|| expected("a boolean")),
        Integer { min, max, .. } => integer(node)
            .filter(|n| min <= n && n <= max)
            .map(Value::from)
            .ok_or_else(|| expected(&format!("an integer from {min} to {max}"))),
        Timer if text == Some("unlimited") => Ok("unlimited".into()),
        Timer => integer(node)
            .filter(|n| (1..=i32::MAX as u32).contains(n))
            .map(Value::from)
            .ok_or_else(|| expected("1–2147483647 whole seconds or \"unlimited\"")),
        Font => text
            .filter(|s| font_name(s))
            .map(Value::from)
            .ok_or_else(|| expected("a font name, not a path")),
        Color(_) => text
            .filter(|s| {
                s.len() == 7 && s.starts_with('#') && s[1..].bytes().all(|b| b.is_ascii_hexdigit())
            })
            .map(|s| Value::String(s.to_ascii_lowercase()))
            .ok_or_else(|| expected("a #RRGGBB color")),
        QuietHours => text
            .filter(|s| quiet_hours(s))
            .map(Value::from)
            .ok_or_else(|| expected("a time range HH:MM-HH:MM")),
        Ordered(items) | OptionalOrder(items) => {
            list(node, path, items.len(), |s| items.contains(&s))
        }
        Pins => list(node, path, routes::MAX_ROUTES, routes::id),
        Group(_) | Bindings | ListKeys | Layouts | Routes => unreachable!(),
    }
}

pub(super) fn quiet_hours(text: &str) -> bool {
    let valid = |time: &str| {
        matches!(
            time.as_bytes(),
            [b'0' | b'1', b'0'..=b'9', b':', b'0'..=b'5', b'0'..=b'9']
                | [b'2', b'0'..=b'3', b':', b'0'..=b'5', b'0'..=b'9']
        )
    };
    text.split_once('-')
        .is_some_and(|(a, b)| valid(a) && valid(b) && a != b)
}

fn list(node: &Node<'_>, path: &str, limit: usize, valid: impl Fn(&str) -> bool) -> Result<Value> {
    let items = array(node, path)?;
    if items.len() > limit {
        return Err(at(node, format!("{path} accepts at most {limit} entries")));
    }
    let mut seen = BTreeSet::new();
    let mut output = Vec::with_capacity(items.len());
    for item in items {
        let Some(s) = item.get_ref().as_str().filter(|s| valid(s)) else {
            return Err(at(item, format!("invalid entry in {path}")));
        };
        if !seen.insert(s) {
            return Err(at(item, format!("duplicate entry in {path}")));
        }
        output.push(s.into());
    }
    Ok(Value::Array(output))
}

pub(super) fn includes_questions(intent: &Value) -> bool {
    intent["attention"]["notify"]
        .as_array()
        .unwrap()
        .iter()
        .any(|route| route == "question")
}

pub(super) fn grouped_questions(intent: &Value) -> bool {
    intent["navigation"]["alerts"] == "grouped" && includes_questions(intent)
}

fn readiness(intent: &Value) -> Vec<String> {
    use super::NewSpace;
    let workspace = &intent["workspace"];
    let startup = match NewSpace::from_settings(workspace) {
        NewSpace::Empty => "New spaces show the launcher. No tool starts automatically.",
        NewSpace::Shell => "Creating a new space requests one plain shell on Host.",
        NewSpace::Unavailable => "New spaces stay empty. The requested startup is unavailable.",
    };
    let mut notes = vec![startup.to_owned()];
    if workspace["environment"] == "Bay" {
        notes.push("Bay terminals are unavailable. No Host substitution is authorized.".into());
    }
    if workspace["startup"] != "Plain shell" {
        notes.push(format!(
            "Startup tool {} is unavailable. Import does not launch a tool or command.",
            workspace["startup"]
        ));
    }
    notes.push(if intent["navigation"]["agents"] == "inbox" {
        "Agents default: Inbox. Pins with active questions come first after a delivery check."
            .into()
    } else {
        "Agents default: Nested sub-agents. Pins stay in window order; the current Gents adapter reports no parent sessions.".into()
    });
    notes.push(
        match intent["navigation"]["sort"].as_str() {
            Some("name") => "Spaces rail: By name, ignoring case.",
            Some("recent") => {
                "Spaces rail: Most recently visited first in this window. Previews do not count."
            }
            _ => "Spaces rail: Layout order, starting with Home.",
        }
        .into(),
    );
    let attention = &intent["attention"];
    let policy = if grouped_questions(intent) {
        let quiet = attention["quiet_hours"].as_str().unwrap_or("off");
        format!(
            "grouped summaries after {} ms, local quiet hours: {quiet}.",
            attention["coalesce_ms"]
        )
    } else if intent["navigation"]["alerts"] == "grouped" {
        "badge only. Questions are excluded from grouped summaries.".into()
    } else {
        "badge only. No grouped summaries.".into()
    };
    notes.push(format!(
        "Question delivery after Start in the desktop Inbox: {policy} Saving does not start checks."
    ));
    let appearance = &intent["appearance"];
    notes.extend([
        format!("Terminal font {} at {} px. Check the local face and glyph fallback in Appearance → Type. Desktop sizes adapt to 8–64 px.",
            appearance["font"], appearance["size"]),
        "The desktop uses the chosen palette, panel finish, scene, motion and row density. Leading view is unavailable.".into(),
        "Bay defaults and the empty Bay timer are unavailable.".into(),
        "Approval and failure alerts, profile grouping, route pins and empty-space visibility are unavailable.".into(),
        "Desktop terminal bindings use Ctrl+Shift for Primary. Review system, input method and nested terminal conflicts. Unavailable actions send no input.".into(),
    ]);
    if intent.get("layout").is_some() {
        notes.push("Saved layouts are not opened; agent, browser, Files and other non-shell panes are unavailable.".into());
    }
    if let Some(routes) = intent["route"].as_array() {
        for route in routes {
            notes.push(format!(
                "Route {}: private workspace match not checked offline. Inspect with gentrix route. Layout launch unavailable.",
                route["id"]
            ));
        }
    }
    notes
}
