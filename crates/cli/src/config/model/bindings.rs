use super::{Map, Node, Origins, Result, Value, at, table};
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
        const BASES: &str = "`1234567890-=[]\\;',./";
        const SHIFTED: &str = "~!@#$%^&*()_+{}|:\"<>?";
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

fn action(name: &str) -> bool {
    match name.split_once('.') {
        None => matches!(name, "leader" | "palette"),
        Some(("split", "left" | "right" | "up" | "down" | "window"))
        | Some(("resize", "left" | "right" | "up" | "down"))
        | Some((
            "pane",
            "left" | "right" | "up" | "down" | "zoom" | "close" | "float" | "rotate" | "equalize",
        ))
        | Some(("tab", "picker" | "list" | "close" | "rename"))
        | Some(("task" | "tab", "new"))
        | Some(("task", "last"))
        | Some(("terminal", "find"))
        | Some(("task" | "tab" | "pane", "next" | "previous"))
        | Some(("review" | "terminal" | "preview" | "files" | "settings", "open"))
        | Some(
            ("leader", "send")
            | ("sidebar", "toggle")
            | ("attention", "next")
            | ("navigation", "back"),
        ) => true,
        Some(("tab" | "task", digit)) => matches!(digit.as_bytes(), [b'1'..=b'9']),
        _ => false,
    }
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
            let Some(command) = value.get_ref().as_str().filter(|s| action(s)) else {
                return Err(at(
                    value,
                    "unknown binding action; use a built-in action, not a command",
                ));
            };
            let raw = key.get_ref();
            if raw.len() > 96 || raw.chars().any(char::is_control) {
                return Err(at(key, "invalid binding chord"));
            }
            let normalized = raw.trim().to_ascii_lowercase();
            let prefix = normalized
                .strip_prefix("leader ")
                .or_else(|| normalized.strip_prefix("prefix+"));
            let leaf = prefix.is_some();
            let text = prefix.unwrap_or(&normalized).trim();
            let repeated = leaf && text == "leader";
            if repeated && command != "leader.send" || !leaf && command == "leader.send" {
                return Err(at(
                    key,
                    "leader leader is reserved for literal leader.send; use a prefixed chord",
                ));
            }
            if command == "leader" && (leaf || leader.replace(rules.len()).is_some()) {
                return Err(at(key, "use only one direct chord as the leader"));
            }
            let chord = if repeated {
                literal = true;
                None
            } else {
                let Some(chord) = Chord::parse(text, leaf) else {
                    return Err(at(
                        key,
                        "invalid binding; protect typing and Escape with a modifier, function key or leader",
                    ));
                };
                if chord.protected() {
                    return Err(at(
                        key,
                        "binding conflicts with protected terminal input, copy or paste",
                    ));
                }
                Some(chord)
            };
            rules.push((key, leaf, chord, command));
        }
    }

    let default = Chord {
        modifiers: CTRL,
        key: "space".into(),
    };
    let prefix = leader.and_then(|i| rules[i].2.as_ref()).unwrap_or(&default);
    let mut claimed = BTreeSet::new();
    let mut output = Map::new();
    let mut add = |name: String, command: &str, origin: &str| {
        origins.insert(format!("bindings.{name}"), origin.into());
        output.insert(name, Value::from(command));
    };
    if leader.is_none() {
        claimed.insert((false, CTRL, default.key.as_str()));
        add(default.name(), "leader", "daily-1");
    }
    if !literal {
        for modifiers in prefix.physical() {
            claimed.insert((true, modifiers, prefix.key.as_str()));
        }
        add("leader leader".into(), "leader.send", "daily-1");
    }
    for &(key, leaf, ref chord, command) in &rules {
        let physical = chord.as_ref().unwrap_or(prefix);
        for modifiers in physical.physical() {
            if !claimed.insert((leaf, modifiers, physical.key.as_str())) {
                return Err(at(
                    key,
                    "binding conflict: duplicate physical chord or shadowed leader",
                ));
            }
        }
        let name = match chord {
            None => "leader leader".into(),
            Some(c) if leaf => format!("leader {}", c.name()),
            Some(c) => c.name(),
        };
        add(name, command, "profile");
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
