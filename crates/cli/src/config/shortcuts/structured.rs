use super::{Rows, error};
use crate::import_json::Json;
use std::io;
use toml::de::DeTable;

fn json(text: &str) -> io::Result<Json<'_>> {
    serde_json::from_str(text).map_err(|_| error("Invalid JSON or duplicate object key."))
}

const TABS: [&str; 9] = [
    "tab.1", "tab.2", "tab.3", "tab.4", "tab.5", "tab.6", "tab.7", "tab.8", "tab.9",
];
const AGENTS: [&str; 9] = [
    "agent.1", "agent.2", "agent.3", "agent.4", "agent.5", "agent.6", "agent.7", "agent.8",
    "agent.9",
];
const TASKS: [&str; 9] = [
    "task.1", "task.2", "task.3", "task.4", "task.5", "task.6", "task.7", "task.8", "task.9",
];

fn numbered(digit: &str, actions: &[&'static str; 9]) -> &'static str {
    match digit.as_bytes() {
        [n @ b'1'..=b'9'] => actions[usize::from(*n - b'1')],
        _ => "",
    }
}

fn t3_action(id: &str) -> &'static str {
    match id {
        "commandPalette.toggle" => "palette",
        "terminal.toggle" => "terminal.open",
        "terminal.split" => "split.right",
        "terminal.splitVertical" => "split.down",
        "terminal.new" => "tab.new",
        "terminal.close" => "tab.close",
        "terminal.previous" => "tab.previous",
        "terminal.next" => "tab.next",
        "thread.previous" => "task.previous",
        "thread.next" => "task.next",
        "chat.new" => "task.new",
        "diff.toggle" => "review.open",
        "preview.toggle" => "preview.open",
        "sidebar.toggle" => "sidebar.toggle",
        "navigation.back" => "navigation.back",
        "navigation.forward" => "navigation.forward",
        "filePicker.toggle" => "files.open",
        _ => id
            .strip_prefix("thread.jump.")
            .map_or("", |n| numbered(n, &TASKS)),
    }
}

pub(super) fn t3(text: &str, rows: &mut Rows) -> io::Result<()> {
    let Json::Array(rules) = json(text)? else {
        return Err(error("T3 expects a JSON array of key and command rules."));
    };
    for (i, rule) in rules.iter().enumerate() {
        let location = format!("rule {}", i + 1);
        let Json::Object(fields) = rule else {
            rows.skip(location, "Expected a key and command rule.")?;
            continue;
        };
        let mut key = None;
        let mut command = None;
        let mut held = false;
        for (name, value) in fields {
            match name.as_ref() {
                "key" => key = value.text(),
                "command" => command = value.text(),
                _ => held = true,
            }
        }
        let Some(key) = key else {
            rows.skip(location, "Expected a literal shortcut key.")?;
            continue;
        };
        let note = if held {
            "Condition or extra fields dropped. Select only to make this shortcut global."
        } else {
            ""
        };
        rows.add(location, key, command.map_or("", t3_action), note, held)?;
    }
    Ok(())
}

fn orca_action(id: &str) -> &'static str {
    match id {
        "worktree.palette" => "palette",
        "sidebar.left.toggle" => "sidebar.toggle",
        "sidebar.explorer.toggle" => "files.open",
        "sidebar.sourceControl.toggle" => "review.open",
        "tab.newTerminal" => "tab.new",
        "tab.close" => "tab.close",
        "tab.nextAllTypes" => "tab.next",
        "tab.previousAllTypes" => "tab.previous",
        "tab.rename" => "tab.rename",
        "terminal.expandPane" => "pane.zoom",
        "terminal.equalizePaneSizes" => "pane.equalize",
        "terminal.closePane" => "pane.close",
        "terminal.splitRight" => "split.right",
        "terminal.splitDown" => "split.down",
        "terminal.focusNextPane" => "pane.next",
        "terminal.focusPreviousPane" => "pane.previous",
        _ => "",
    }
}

fn orca_keys(
    rows: &mut Rows,
    location: &str,
    id: &str,
    value: &Json<'_>,
    held: bool,
) -> io::Result<()> {
    let keys = match value {
        Json::Array(keys) if keys.is_empty() => {
            return rows.skip(location, "Empty shortcut list; no keys removed.");
        }
        Json::Array(keys) => keys.as_slice(),
        _ => std::slice::from_ref(value),
    };
    let note = if held {
        "Platform scope dropped. Select only to make this shortcut global."
    } else {
        ""
    };
    let action = orca_action(id);
    for (i, key) in keys.iter().enumerate() {
        let at = format!("{location}, key {}", i + 1);
        if let Some(key) = key.text() {
            rows.add(at, key, action, note, held)?;
        } else {
            rows.skip(at, "Expected a literal shortcut key.")?;
        }
    }
    Ok(())
}

pub(super) fn orca(text: &str, rows: &mut Rows) -> io::Result<()> {
    let Json::Object(root) = json(text)? else {
        return Err(error("Orca expects a JSON object of shortcuts."));
    };
    for (i, (name, value)) in root.iter().enumerate() {
        match name.as_ref() {
            "version" if !matches!(value, Json::Unsigned(1)) => {
                return Err(error("Only Orca keybindings version 1 is supported."));
            }
            "version" => (),
            "$schema" | "migrations" => rows.skip(
                format!("field {}", i + 1),
                "Schema or migration metadata is not loaded or applied.",
            )?,
            "keybindings" => {
                let Json::Object(bindings) = value else {
                    return Err(error("Orca keybindings must be an object."));
                };
                for (j, (id, keys)) in bindings.iter().enumerate() {
                    orca_keys(rows, &format!("binding {}", j + 1), id, keys, false)?;
                }
            }
            "platforms" => {
                let Json::Object(platforms) = value else {
                    return Err(error("Orca platforms must be an object."));
                };
                for (j, (_, entries)) in platforms.iter().enumerate() {
                    let scope = format!("platform {}", j + 1);
                    let Json::Object(bindings) = entries else {
                        rows.skip(scope, "Expected a platform shortcut map.")?;
                        continue;
                    };
                    for (k, (id, keys)) in bindings.iter().enumerate() {
                        let location = format!("{scope}, binding {}", k + 1);
                        orca_keys(rows, &location, id, keys, true)?;
                    }
                }
            }
            _ => orca_keys(rows, &format!("field {}", i + 1), name, value, false)?,
        }
    }
    Ok(())
}

fn desktop_action(id: &str) -> &'static str {
    match id {
        "tab.new" => "tab.new",
        "tab.next" => "tab.next",
        "tab.prev" => "tab.previous",
        "tab.close" => "tab.close",
        "tab.rename" => "tab.rename",
        "pane.close" => "pane.close",
        "pane.zoom" => "pane.zoom",
        "space.next" => "task.next",
        "space.prev" => "task.previous",
        "app.palette" => "palette",
        "app.settings" => "settings.open",
        "layout.toggle:sidebar" => "sidebar.toggle",
        "pane.go:left" => "pane.left",
        "pane.go:right" => "pane.right",
        "pane.go:up" => "pane.up",
        "pane.go:down" => "pane.down",
        "pane.split:left" => "split.left",
        "pane.split:right" => "split.right",
        "pane.split:up" => "split.up",
        "pane.split:down" => "split.down",
        _ => match id.split_once(':') {
            Some(("space.select", n)) => numbered(n, &TASKS),
            Some(("tab.select", n)) => numbered(n, &TABS),
            _ => "",
        },
    }
}

fn desktop(text: &str, rows: &mut Rows) -> io::Result<()> {
    let Json::Object(scopes) = json(text)? else {
        return Err(error("Herdr desktop expects a JSON object of scopes."));
    };
    for (i, (name, entries)) in scopes.iter().enumerate() {
        let scope = format!("scope {}", i + 1);
        let Json::Object(bindings) = entries else {
            rows.skip(scope, "Expected a desktop shortcut map.")?;
            continue;
        };
        let held = name != "global";
        let note = if held {
            "Desktop scope dropped. Select only to make this shortcut global."
        } else {
            ""
        };
        for (j, (key, value)) in bindings.iter().enumerate() {
            let location = format!("{scope}, binding {}", j + 1);
            let action = value.text().map_or("", desktop_action);
            rows.add(location, key, action, note, held)?;
        }
    }
    Ok(())
}

fn tui_action(id: &str) -> &'static str {
    match id {
        "prefix" => "leader",
        "split_vertical" => "split.right",
        "split_horizontal" => "split.down",
        "close_pane" => "pane.close",
        "zoom" => "pane.zoom",
        "cycle_pane_next" => "pane.next",
        "cycle_pane_previous" => "pane.previous",
        "last_pane" => "pane.last",
        "new_tab" => "tab.new",
        "close_tab" => "tab.close",
        "next_tab" => "tab.next",
        "previous_tab" => "tab.previous",
        "rename_tab" => "tab.rename",
        "toggle_sidebar" => "sidebar.toggle",
        "next_workspace" => "task.next",
        "previous_workspace" => "task.previous",
        "next_agent" => "agent.next",
        "previous_agent" => "agent.previous",
        "goto" => "palette",
        "settings" => "settings.open",
        "focus_pane_left" => "pane.left",
        "focus_pane_right" => "pane.right",
        "focus_pane_up" => "pane.up",
        "focus_pane_down" => "pane.down",
        "swap_pane_left" => "swap.left",
        "swap_pane_right" => "swap.right",
        "swap_pane_up" => "swap.up",
        "swap_pane_down" => "swap.down",
        "resize_mode" => "resize.mode",
        "resize_pane_left" => "resize.left",
        "resize_pane_right" => "resize.right",
        "resize_pane_up" => "resize.up",
        "resize_pane_down" => "resize.down",
        _ => "",
    }
}

// Herdr TUI's Meta means Alt, unlike Gentrix and desktop JSON. An uppercase
// character (not a named key) also carries Shift. Translate before canonical().
fn tui_chord(raw: &str, legacy: bool) -> Option<(String, &str)> {
    if raw.len() > 96 || raw.chars().any(char::is_control) {
        return None;
    }
    let raw = raw.trim();
    let mut chord = String::new();
    let mut key = None;
    let mut body = raw;
    if !legacy {
        if let Some(rest) = raw.strip_prefix("prefix+") {
            chord.push_str("leader ");
            body = rest;
        }
        if body == "+" {
            return Some((chord, "+"));
        }
        if let Some(rest) = body.strip_suffix("++") {
            key = Some("+");
            body = rest;
        }
    } else {
        // [keys.indexed] accepts only modifiers and implies all nine keys.
        key = Some("1..9");
    }
    for part in body.split('+').map(str::trim) {
        let modifier = match part.to_ascii_lowercase().as_str() {
            "ctrl" | "control" => "ctrl+",
            "alt" | "meta" | "option" => "alt+",
            "cmd" | "command" | "super" => "meta+",
            "shift" => "shift+",
            _ if part.is_empty() || key.is_some() => return None,
            _ => {
                key = Some(part);
                continue;
            }
        };
        if !chord.contains(modifier) {
            chord.push_str(modifier);
        }
    }
    let key = key?;
    if matches!(key.as_bytes(), [b'A'..=b'Z']) && !chord.contains("shift+") {
        chord.push_str("shift+");
    }
    let key = match key.to_ascii_lowercase().as_str() {
        "bs" => "backspace",
        "double_quote" | "double-quote" => "\"",
        "colon" => ":",
        "percent" => "%",
        "ampersand" => "&",
        "backtick" => "backquote",
        "space" | "enter" | "return" | "tab" | "backspace" | "left" | "right" | "up" | "down"
        | "minus" | "comma" | "period" | "slash" | "backslash" | "quote" | "semicolon" | "plus"
        | "1..9" => key,
        k if k.len() == 1 || k.strip_prefix('f').is_some_and(|n| n.parse::<u8>().is_ok()) => key,
        _ => return None,
    };
    Some((chord, key))
}

fn tui_indexed(
    rows: &mut Rows,
    location: &str,
    actions: &[&'static str; 9],
    mut chord: String,
    key: &str,
) -> io::Result<()> {
    if key == "1..9" {
        for (i, action) in actions.iter().enumerate() {
            chord.push(char::from(b'1' + i as u8));
            rows.add(location, &chord, action, "", false)?;
            chord.pop();
        }
    } else {
        let action = numbered(key, actions);
        if action.is_empty() {
            return rows.skip(
                location,
                "Expected a digit from 1 to 9 or a 1..9 key range.",
            );
        }
        chord.push_str(key);
        rows.add(location, &chord, action, "", false)?;
    }
    Ok(())
}

fn tui_key(rows: &mut Rows, location: &str, id: &str, raw: &str, index: usize) -> io::Result<()> {
    let Some((mut chord, key)) = tui_chord(raw, false) else {
        return rows.skip(location, "Unsupported Herdr key or modifier.");
    };
    match id {
        "switch_tab" => tui_indexed(rows, location, &TABS, chord, key),
        "switch_workspace" => tui_indexed(rows, location, &TASKS, chord, key),
        "focus_agent" => tui_indexed(rows, location, &AGENTS, chord, key),
        _ => {
            if key == "1..9" || (id == "prefix" && chord.starts_with("leader ")) {
                return rows.skip(location, "Expected a single key, direct for a prefix.");
            }
            let action = if id == "prefix" && index > 0 {
                "leader.alternate"
            } else {
                tui_action(id)
            };
            chord.push_str(key);
            rows.add(location, &chord, action, "", false)
        }
    }
}

pub(super) fn herdr(text: &str, rows: &mut Rows) -> io::Result<()> {
    if text.trim_start().starts_with('{') {
        return desktop(text, rows);
    }
    let document =
        DeTable::parse(text).map_err(|_| error("Invalid Herdr TOML or duplicate key."))?;
    let root = document.get_ref();
    let keys = root
        .get("keys")
        .and_then(|node| node.get_ref().as_table())
        .ok_or_else(|| error("Herdr TOML expects a [keys] table."))?;

    // Use spans, not configuration names or values, to locate review rows.
    let breaks: Vec<_> = text.match_indices('\n').map(|(offset, _)| offset).collect();
    let line = |offset| 1 + breaks.partition_point(|&n| n < offset);
    for name in root.keys() {
        let id: &str = name.get_ref();
        if id != "keys" {
            rows.skip(
                format!("line {}", line(name.span().start)),
                "Outside [keys]; setting or section ignored.",
            )?;
        }
    }
    // TOML tables iterate by name. Keep the excerpt's order in review,
    // including indexed sections that otherwise precede the prefix.
    let mut fields: Vec<_> = keys.iter().collect();
    fields.sort_unstable_by_key(|(name, _)| name.span().start);
    for (name, value) in fields {
        let id: &str = name.get_ref();
        if id == "indexed" {
            let Some(groups) = value.get_ref().as_table() else {
                rows.skip(
                    format!("line {}", line(name.span().start)),
                    "Expected a [keys.indexed] table.",
                )?;
                continue;
            };
            let mut groups: Vec<_> = groups.iter().collect();
            groups.sort_unstable_by_key(|(name, _)| name.span().start);
            for (group, modifiers) in groups {
                let location = format!("line {}", line(group.span().start));
                let group: &str = group.get_ref();
                let actions = match group {
                    "tabs" => Some(&TABS),
                    "workspaces" => Some(&TASKS),
                    "agents" => Some(&AGENTS),
                    _ => None,
                };
                let trigger = modifiers
                    .get_ref()
                    .as_str()
                    .and_then(|s| tui_chord(s, true));
                if let (Some(actions), Some((chord, key))) = (actions, trigger) {
                    tui_indexed(rows, &location, actions, chord, key)?;
                } else {
                    rows.skip(
                        location,
                        "Expected modifiers for tabs, workspaces or agents.",
                    )?;
                }
            }
            continue;
        }
        let items = match value.get_ref().as_array() {
            Some(items) if items.is_empty() => {
                rows.skip(
                    format!("line {}", line(name.span().start)),
                    "Empty shortcut list; no keys removed.",
                )?;
                continue;
            }
            Some(items) => items.as_ref(),
            None => std::slice::from_ref(value),
        };
        for (i, item) in items.iter().enumerate() {
            let location = format!("line {}", line(item.span().start));
            if let Some(key) = item.get_ref().as_str() {
                tui_key(rows, &location, id, key, i)?;
            } else {
                rows.skip(location, "Expected a literal shortcut key.")?;
            }
        }
    }
    Ok(())
}
