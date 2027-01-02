//! Linux terminal presentation, separate from portable intent and its digest.
//! Settings and the focused terminal consume the same ordered winners.
use super::{Resolved, model::lists};
use serde::Serialize;
use std::collections::btree_map::{BTreeMap, Entry};

const DEFAULTS: &[(&str, &str)] = &[
    ("ctrl+shift+f", "terminal.find"),
    ("alt+t", "tab.picker"),
    ("alt+o", "tab.all"),
    ("alt+shift+left", "split.left"),
    ("alt+shift+right", "split.right"),
    ("alt+shift+up", "split.up"),
    ("alt+shift+down", "split.down"),
    ("alt+shift+w", "split.window"),
    ("leader p", "palette"),
    ("leader shift+/", "keyboard.help"),
    ("leader v", "terminal.quote"),
    ("leader z", "pane.zoom"),
    ("leader =", "pane.equalize"),
    ("leader b", "navigation.back"),
    ("leader shift+b", "navigation.forward"),
    ("leader s", "sidebar.toggle"),
    ("leader f", "files.open"),
    ("leader r", "review.open"),
    ("leader shift+r", "resize.mode"),
    ("leader t", "task.last"),
    ("leader shift+t", "task.switch"),
    ("leader [", "pane.previous"),
    ("leader ]", "pane.next"),
];

// Window shortcuts stay with Qt unless a focused terminal claims the chord.
const WINDOW: &[(&str, &str)] = &[
    ("f6", "tabs.focus"),
    ("ctrl+shift+w", "window.close"),
    ("ctrl+shift+p", "palette"),
    ("alt+n", "space.new"),
    ("ctrl+,", "settings.open"),
];

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub(super) struct Keyboard<'a> {
    leader: String,
    timeout_ms: u16,
    rules: Vec<Rule<'a>>,
    lists: lists::Lists<'a>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Rule<'a> {
    source: &'a str,
    origin: &'a str,
    chord: String,
    after_leader: bool,
    action: &'a str,
    shadows: Option<&'static str>,
    available: bool,
    contexts: &'static [&'static str],
    warnings: Vec<&'static str>,
}

// Non-window scopes are nested. The winning leader reaches the widest
// scope of its enabled leaves, not of direct shortcuts for those actions.
const TERMINAL: &[&str] = &["terminal"];
const INSPECTOR: &[&str] = &["terminal", "inspector"];
const DESK: &[&str] = &["terminal", "inspector", "desk"];

fn contexts(action: &str, origin: &str) -> &'static [&'static str] {
    match (origin, action) {
        ("window", _) => &["window"],
        (_, "tab.picker" | "tab.all") => DESK,
        _ if action.starts_with("agent.") => DESK,
        (_, "files.open" | "review.open") => INSPECTOR,
        _ => TERMINAL,
    }
}

fn physical(key: &str) -> String {
    let Some(rest) = key.strip_prefix("primary+") else {
        return key.to_owned();
    };
    let (alt, rest) = rest
        .strip_prefix("alt+")
        .map_or(("", rest), |s| ("alt+", s));
    let base = rest.strip_prefix("shift+").unwrap_or(rest);
    format!("ctrl+{alt}shift+{base}")
}

fn implemented(action: &str) -> bool {
    matches!(
        action,
        "leader"
            | "leader.alternate"
            | "leader.send"
            | "palette"
            | "keyboard.help"
            | "refresh"
            | "settings.open"
            | "navigation.back"
            | "navigation.forward"
            | "sidebar.toggle"
            | "attention.next"
            | "files.open"
            | "review.open"
            | "task.last"
            | "task.switch"
            | "task.hold"
            | "tab.picker"
            | "tab.all"
            | "tab.list"
            | "tab.panes"
            | "tab.last"
            | "tab.recent"
            | "pane.last"
            | "tab.close"
            | "tab.new"
            | "tab.rename"
            | "terminal.find"
            | "terminal.quote"
            | "resize.mode"
            | "split.window"
            | "split.best"
    ) || matches!(
        action.split_once('.'),
        Some((
            "split" | "resize" | "swap" | "pane",
            "left" | "right" | "up" | "down"
        )) | Some((
            "pane",
            "zoom"
                | "equalize"
                | "rotate"
                | "transfer"
                | "close"
                | "float"
                | "moveFloat"
                | "alias"
                | "minimize"
                | "minimizeAll"
                | "restoreAll"
                | "emphasize"
                | "share"
                | "undoSizes"
        )) | Some(("pane" | "tab" | "task" | "agent", "next" | "previous"))
    ) || matches!(action.split_once('.'), Some(("tab" | "task" | "agent", n)) if matches!(n.as_bytes(), [b'1'..=b'9']))
}

pub(super) fn task_position(action: &str) -> bool {
    action
        .strip_prefix("task.")
        .is_some_and(|n| matches!(n.as_bytes(), [b'1'..=b'9']))
}

pub(super) const RECENT_TAB: &str = "Returns to the last different tab visited in this space and window, not the last strip position. Requires the same selected pane. No recovery or input request.";

pub(super) const LAST_PANE: &str = "Returns to the last distinct pane in this tab and window. Does not restore minimized panes or request input control.";

pub(super) const RESIZE_MODE: &str = "In a tiled split, arrows move dividers immediately. Enter or Escape keeps the sizes and exits. Ordinary typing is blocked until you leave.";

pub(super) const SWAP_REVIEW: &str = "Previews swapping the focused tile with a visible neighbor. Applying changes the shared layout for all windows, not the running jobs.";

pub(super) const AGENT_FOCUS: &str = "Focuses a visible pin in this window’s Agents list, in filtered display order. Does not inspect a session or switch terminals.";

pub(super) const TASK_POSITION: &str = "Selects an open task by position across local spaces in shared tab order, root then splits. Not a workspace or conversation number.";

pub(super) const TASK_CYCLE: &str = "Cycles open tasks across local spaces in shared layout order, including individual splits. Not a workspace or conversation switch.";
pub(super) const REMOVE_REVIEW: &str = "Opens irreversible removal review for a finished split only. Never stops a job or closes the tab.";
pub(super) const PARK_REVIEW: &str =
    "Opens Park review for the whole tab. Does not stop programs or close a single pane.";

fn warnings(chord: &str, action: &str) -> Vec<&'static str> {
    let mut notes = Vec::new();
    if action == "tab.new" {
        notes.push("Starts a new terminal in the current space, without a picker.");
    } else if action == "terminal.quote" {
        notes.push("Sends one key to the focused writer instead of running a shortcut. No clipboard access. Escape cancels.");
    } else if action == "attention.next" {
        notes.push("Checks local Gents question metadata and selects the oldest active question. No text is read.");
    } else if action == "task.hold" {
        notes.push("Hold the modifier to preview recent open tasks. Release it to switch. Escape cancels without switching.");
    } else if matches!(action, "task.next" | "task.previous") {
        notes.push(TASK_CYCLE);
    } else if task_position(action) {
        notes.push(TASK_POSITION);
    } else if action.starts_with("agent.") {
        notes.push(AGENT_FOCUS);
    } else if action == "tab.recent" {
        notes.push(RECENT_TAB);
    } else if action == "pane.last" {
        notes.push(LAST_PANE);
    } else if action == "resize.mode" {
        notes.push(RESIZE_MODE);
    } else if action == "split.best" {
        notes.push("Previews Right or Below based on this window’s docked layout. Nothing opens until confirmed.");
    } else if action == "tab.close" {
        notes.push(PARK_REVIEW);
    } else if action == "pane.close" {
        notes.push(REMOVE_REVIEW);
    } else if action.starts_with("swap.") {
        notes.push(SWAP_REVIEW);
    } else if matches!(action, "pane.transfer" | "pane.rotate") {
        notes.push("Opens a review. Confirmed layout changes affect all windows on this desk.");
    }
    if chord == "ctrl+space" {
        notes.push("An input method may claim Ctrl+Space first.");
    }
    if chord.contains("meta+")
        || matches!(
            chord,
            "alt+tab" | "alt+shift+tab" | "alt+f4" | "ctrl+alt+delete"
        )
    {
        notes.push("The desktop may reserve this shortcut before it reaches Gentrix.");
    }
    if chord.starts_with("ctrl+alt+") {
        notes.push("Printable AltGr text takes priority over this shortcut.");
    }
    if matches!(chord, "ctrl+b" | "ctrl+a") {
        notes.push("Common nested multiplexer prefix. Check the inner terminal's keymap.");
    }
    if action == "leader.alternate" {
        notes.push("Shares all leader commands. Repeat this same key to send it to the writer. Mixing leaders cancels.");
    }
    if matches!(action, "leader" | "leader.alternate")
        && (chord.contains("meta+")
            || chord
                .rsplit('+')
                .next()
                .unwrap()
                .strip_prefix('f')
                .is_some_and(|n| n.parse::<u8>().is_ok_and(|n| n > 12)))
    {
        notes
            .push("This leader has no literal terminal encoding. Choose another for pass-through.");
    }
    notes
}

pub(super) fn desktop(profile: &Resolved) -> Keyboard<'_> {
    let bindings = profile.intent["bindings"].as_object().unwrap();
    let leader = physical(bindings.iter().find(|(_, v)| *v == "leader").unwrap().0);
    let mut rules: Vec<Rule<'_>> =
        Vec::with_capacity(bindings.len() + DEFAULTS.len() + WINDOW.len());
    let mut claimed = BTreeMap::<_, usize>::new();
    let mut prefix_contexts = TERMINAL;
    let mut add = |source, action, origin, builtin| {
        let (after_leader, key) = match str::strip_prefix(source, "leader ") {
            Some(key) => (true, key),
            None => (false, source),
        };
        let chord = if key == "leader" {
            leader.clone()
        } else {
            physical(key)
        };
        match claimed.entry((after_leader, chord.clone())) {
            Entry::Occupied(prior) => {
                // Validated profile rules never collide. Only a lower layer can lose.
                rules[*prior.get()].shadows = builtin;
                return;
            }
            Entry::Vacant(entry) => {
                entry.insert(rules.len());
            }
        }
        let available = origin == "window" || implemented(action);
        let contexts = contexts(action, origin);
        if after_leader && available && contexts.len() > prefix_contexts.len() {
            prefix_contexts = contexts;
        }
        rules.push(Rule {
            source,
            origin,
            after_leader,
            action,
            shadows: None,
            available,
            contexts,
            warnings: warnings(&chord, action),
            chord,
        });
    };
    for (key, command) in bindings {
        add(
            key.as_str(),
            command.as_str().unwrap(),
            profile.origins[&format!("bindings.{key}")].as_str(),
            None,
        );
    }
    for (origin, layer) in [("desktop", DEFAULTS), ("window", WINDOW)] {
        for &(key, action) in layer {
            add(key, action, origin, Some(action));
        }
    }
    for rule in &mut rules {
        if matches!(rule.action, "leader" | "leader.alternate") {
            rule.contexts = prefix_contexts;
        }
    }
    Keyboard {
        leader,
        timeout_ms: 2200,
        rules,
        lists: lists::desktop(&profile.intent),
    }
}
