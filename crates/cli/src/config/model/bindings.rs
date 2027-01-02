use super::{Map, Node, Origin, Origins, Result, Value, at, table};
use std::collections::BTreeSet;

const PRIMARY: u8 = 1;
const CTRL: u8 = 2;
const META: u8 = 4;
const ALT: u8 = 8;
const SHIFT: u8 = 16;

struct Chord {
    modifiers: u8,
    key: String,
}

impl Chord {
    fn parse(mut text: &str, leaf: bool) -> Option<Self> {
        let mut modifiers = 0;
        while text.len() > 1 {
            let Some((part, rest)) = text.split_once(['+', '-']) else {
                break;
            };
            let flag = match part.trim() {
                "primary" | "mod" | "cmdorctrl" | "commandorcontrol" => PRIMARY,
                "ctrl" | "control" | "c" => CTRL,
                "meta" | "cmd" | "command" | "super" | "win" => META,
                "alt" | "option" | "opt" | "m" => ALT,
                "shift" | "s" => SHIFT,
                _ => return None,
            };
            if modifiers & flag != 0 {
                return None;
            }
            modifiers |= flag;
            text = rest.trim();
        }
        if modifiers & PRIMARY != 0 && modifiers & (CTRL | META) != 0 {
            return None;
        }
        let function = text
            .strip_prefix('f')
            .is_some_and(|n| !n.starts_with('0') && matches!(n.parse::<u8>(), Ok(1..=24)));
        if !leaf && modifiers & !SHIFT == 0 && !function {
            return None;
        }
        let mut key = match text {
            "return" => "enter",
            "spacebar" => "space",
            "pgup" => "pageup",
            "pgdn" => "pagedown",
            "bspace" => "backspace",
            "del" => "delete",
            "arrowup" => "up",
            "arrowdown" => "down",
            "arrowleft" => "left",
            "arrowright" => "right",
            "plus" => "+",
            "minus" => "-",
            "equal" => "=",
            "comma" => ",",
            "period" => ".",
            "slash" => "/",
            "backslash" => "\\",
            "semicolon" => ";",
            "quote" => "'",
            "bracketleft" => "[",
            "bracketright" => "]",
            "backquote" => "`",
            "enter" | "space" | "tab" | "backspace" | "delete" | "insert" | "left" | "right"
            | "up" | "down" | "home" | "end" | "pageup" | "pagedown" => text,
            _ if function || text.len() == 1 && text.as_bytes()[0].is_ascii_graphic() => text,
            _ => return None,
        };
        // Use the unshifted physical key internally so Shift+5 and % collide,
        // including when Shift comes from a platform expansion of Primary.
        use crate::keys::{BASES, SHIFTED};
        if key.len() == 1
            && let Some(i) = SHIFTED.find(key)
        {
            key = &BASES[i..i + 1];
            modifiers |= SHIFT;
        }
        Some(Self {
            modifiers,
            key: key.to_owned(),
        })
    }

    fn name(&self) -> String {
        let mut name = String::new();
        for (flag, label) in [
            (PRIMARY, "primary+"),
            (CTRL, "ctrl+"),
            (META, "meta+"),
            (ALT, "alt+"),
            (SHIFT, "shift+"),
        ] {
            if self.modifiers & flag != 0 {
                name.push_str(label);
            }
        }
        name.push_str(&self.key);
        name
    }

    // Keep Primary portable in the intent, but check every supported expansion:
    // the study's Ctrl, terminal Ctrl+Shift, and Command. Don't pick based on OS.
    fn physical(&self) -> impl Iterator<Item = u8> {
        let primary = self.modifiers & PRIMARY != 0;
        let extra_shift = self.modifiers & SHIFT == 0;
        [CTRL, META, CTRL | SHIFT]
            .into_iter()
            .take(if !primary {
                1
            } else if extra_shift {
                3
            } else {
                2
            })
            .map(move |m| {
                if primary {
                    (self.modifiers & !PRIMARY) | m
                } else {
                    self.modifiers
                }
            })
    }

    fn protected(&self) -> bool {
        self.physical().any(|m| {
            matches!(
                (m, self.key.as_str()),
                (CTRL, "c" | "d" | "z" | "v" | "[" | "\\" | "insert")
                    | (SHIFT, "insert")
                    | (META, "c" | "v")
            ) || (m == (CTRL | SHIFT) && matches!(self.key.as_str(), "v" | "c" | "s"))
        })
    }
}

#[rustfmt::skip]
pub(in crate::config) const ACTIONS: &[&str] = &[
    "leader", "leader.alternate", "leader.send", "palette", "keyboard.help", "refresh",
    "split.left", "split.right", "split.up", "split.down", "split.window", "split.best",
    "swap.left", "swap.right", "swap.up", "swap.down",
    "resize.mode", "resize.left", "resize.right", "resize.up", "resize.down",
    "pane.left", "pane.right", "pane.up", "pane.down", "pane.zoom", "pane.close",
    "pane.float", "pane.moveFloat", "pane.minimize", "pane.minimizeAll", "pane.restoreAll",
    "pane.rotate", "pane.transfer", "pane.equalize", "pane.emphasize", "pane.share", "pane.undoSizes",
    "pane.next", "pane.previous", "pane.last", "pane.alias",
    "tab.picker", "tab.all", "tab.list", "tab.panes", "tab.close", "tab.rename", "tab.new", "tab.next", "tab.previous",
    "tab.1", "tab.2", "tab.3", "tab.4", "tab.5", "tab.6", "tab.7", "tab.8", "tab.9", "tab.last", "tab.recent",
    "task.new", "task.last", "task.switch", "task.hold", "task.next", "task.previous",
    "task.1", "task.2", "task.3", "task.4", "task.5", "task.6", "task.7", "task.8", "task.9",
    "agent.next", "agent.previous",
    "agent.1", "agent.2", "agent.3", "agent.4", "agent.5", "agent.6", "agent.7", "agent.8", "agent.9",
    "terminal.find", "terminal.quote", "review.open", "terminal.open", "preview.open", "files.open", "settings.open",
    "sidebar.toggle", "attention.next", "navigation.back", "navigation.forward",
];

fn parse(raw: &str) -> Result<(bool, Option<Chord>), &'static str> {
    if raw.len() > 96 || raw.chars().any(char::is_control) {
        return Err("invalid binding chord");
    }
    let normalized = raw.trim().to_ascii_lowercase();
    let prefix = normalized
        .strip_prefix("leader ")
        .or_else(|| normalized.strip_prefix("prefix+"));
    let leaf = prefix.is_some();
    let text = prefix.unwrap_or(&normalized).trim();
    if leaf && text == "leader" {
        return Ok((true, None));
    }
    let chord = Chord::parse(text, leaf).ok_or(
        "invalid binding; protect typing and Escape with a modifier, function key or leader",
    )?;
    if chord.protected() {
        return Err("binding conflicts with protected terminal input, copy or paste");
    }
    Ok((leaf, Some(chord)))
}

fn name(leaf: bool, chord: Option<&Chord>) -> String {
    match chord {
        None => "leader leader".into(),
        Some(c) if leaf => format!("leader {}", c.name()),
        Some(c) => c.name(),
    }
}

pub(in crate::config) fn canonical(raw: &str) -> Result<String, &'static str> {
    let (leaf, chord) = parse(raw)?;
    Ok(name(leaf, chord.as_ref()))
}

/// A removal still claims a physical key during shortcut review. Check
/// against every selected removal and every custom rule that would remain.
/// Never guess which portable spelling to remove, or remove a built-in.
pub(in crate::config) fn check_removals<'a>(
    leader: &str,
    chords: impl Iterator<Item = &'a str>,
) -> Result<(), &'static str> {
    let (false, Some(prefix)) = parse(leader)? else {
        return Err("use only one direct chord as the leader");
    };
    let mut claims = std::collections::BTreeMap::new();
    for raw in chords {
        let (leaf, chord) = parse(raw)?;
        let key = chord.as_ref().unwrap_or(&prefix);
        // A modifier combination uses at most five bits. Collect all
        // supported platform expansions, not just the current desktop's.
        let mask = key.physical().fold(0u32, |mask, m| mask | (1 << m));
        let key = chord.map_or_else(|| prefix.key.clone(), |c| c.key);
        let prior = claims.entry((leaf, key)).or_insert(0u32);
        if *prior & mask != 0 {
            return Err(
                "shortcut conflict: select one physical chord and use its exact profile spelling for removal",
            );
        }
        *prior |= mask;
    }
    Ok(())
}

pub(super) fn resolve(node: Option<&Node<'_>>, origins: &mut Origins) -> Result<Value> {
    let mut rules = Vec::new();
    let mut leader = None;
    let mut literal = false;
    if let Some(node) = node {
        let fields = table(node, "bindings")?;
        if fields.len() > 512 {
            return Err(at(node, "at most 512 bindings are allowed"));
        }
        rules.reserve(fields.len());
        for (key, value) in fields.iter() {
            let Some(command) = value.get_ref().as_str().filter(|s| ACTIONS.contains(s)) else {
                return Err(at(
                    value,
                    "unknown binding action; use a built-in action, not a command",
                ));
            };
            let (leaf, chord) = parse(key.get_ref()).map_err(|reason| at(key, reason))?;
            let repeated = chord.is_none();
            if repeated && command != "leader.send" || !leaf && command == "leader.send" {
                return Err(at(
                    key,
                    "leader leader is reserved for literal leader.send; use a prefixed chord",
                ));
            }
            if command == "leader" && (leaf || leader.replace(rules.len()).is_some()) {
                return Err(at(key, "use only one direct chord as the leader"));
            }
            if command == "leader.alternate" && leaf {
                return Err(at(key, "use a direct chord for an alternate leader"));
            }
            if command == "task.hold"
                && (leaf || !matches!(chord.as_ref().map(|c| c.modifiers), Some(CTRL | ALT | META)))
            {
                return Err(at(
                    key,
                    "task.hold needs a direct chord with exactly one of Ctrl, Alt or Meta",
                ));
            }
            literal |= repeated;
            rules.push((key, leaf, chord, command, value));
        }
    }

    let default = Chord {
        modifiers: CTRL,
        key: "space".into(),
    };
    let prefix = leader.and_then(|i| rules[i].2.as_ref()).unwrap_or(&default);
    let mut claimed = BTreeSet::new();
    let mut output = Map::new();
    let mut add = |name: String, command: &str, value: Option<&Node<'_>>| {
        origins.insert(format!("bindings.{name}"), Origin::of(value));
        output.insert(name, Value::from(command));
    };
    if leader.is_none() {
        claimed.insert((false, CTRL, default.key.as_str()));
        add(default.name(), "leader", None);
    }
    if !literal {
        for modifiers in prefix.physical() {
            claimed.insert((true, modifiers, prefix.key.as_str()));
        }
        add("leader leader".into(), "leader.send", None);
    }
    for &(key, leaf, ref chord, command, value) in &rules {
        let physical = chord.as_ref().unwrap_or(prefix);
        for modifiers in physical.physical() {
            // Repeating any prefix is its literal escape. Reserve that leaf
            // on every platform, independent of declaration order.
            if !claimed.insert((leaf, modifiers, physical.key.as_str()))
                || command == "leader.alternate"
                    && !claimed.insert((true, modifiers, physical.key.as_str()))
            {
                return Err(at(
                    key,
                    "binding conflict: duplicate physical chord or shadowed leader",
                ));
            }
        }
        add(name(leaf, chord.as_ref()), command, Some(value));
    }
    if let Some(node) = node
        && output.len() > 512
    {
        return Err(at(
            node,
            "at most 512 bindings including leader and literal leader are allowed",
        ));
    }
    Ok(Value::Object(output))
}
