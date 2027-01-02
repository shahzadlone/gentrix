use super::{Rows, canonical, direct};
use std::collections::{BTreeMap, btree_map::Entry};
use std::io;

// Neither source can spell a Gentrix leader reference inside a single key.
fn key(text: &str) -> bool {
    (1..=96).contains(&text.len())
        && text.bytes().all(|b| b.is_ascii_graphic())
        && !text.eq_ignore_ascii_case("leader")
        && !text
            .get(..7)
            .is_some_and(|s| s.eq_ignore_ascii_case("prefix+"))
}

fn directional(kind: &str, direction: &str) -> Option<&'static str> {
    Some(match (kind, direction) {
        ("split", "left") => "split.left",
        ("split", "right") => "split.right",
        ("split", "up") => "split.up",
        ("split", "down") => "split.down",
        ("focus", "left") => "pane.left",
        ("focus", "right") => "pane.right",
        ("focus", "up") => "pane.up",
        ("focus", "down") => "pane.down",
        ("resize", "left") => "resize.left",
        ("resize", "right") => "resize.right",
        ("resize", "up") => "resize.up",
        ("resize", "down") => "resize.down",
        _ => return None,
    })
}

fn positive(text: &str) -> bool {
    text.bytes().all(|b| b.is_ascii_digit()) && matches!(text.parse::<i32>(), Ok(1..))
}

const STEP: &str = "Gentrix uses its own resize step";
type Mapping = (&'static str, &'static str);

fn with_note(a: &'static str, b: &'static str) -> std::borrow::Cow<'static, str> {
    match (a, b) {
        ("", note) | (note, "") => note.into(),
        _ => format!("{a} · {b}").into(),
    }
}

// Only whole-word quotes. A broken quote or an indeterminate block boundary
// means even subsequent lines may be data rather than standalone directives.
fn tmux_words<'a>(mut line: &'a str, words: &mut Vec<&'a str>, braces: &mut usize) -> Option<bool> {
    let mut literal = true;
    loop {
        line = line.trim_start_matches([' ', '\t']);
        let Some(first) = line.chars().next() else {
            break;
        };
        if first == '#' && !line.starts_with("#{") && !line.starts_with("#(") {
            break;
        }
        let word;
        if matches!(first, '\'' | '"') {
            (word, line) = line[1..].split_once(first)?;
            if !line.is_empty() && !line.starts_with([' ', '\t']) {
                return None;
            }
            if first == '"' && word.ends_with('\\') {
                return None;
            }
        } else {
            (word, line) = line.split_at(line.find([' ', '\t']).unwrap_or(line.len()));
            if word.contains(['\'', '"']) {
                return None;
            }
            match word {
                "{" => *braces += 1,
                "}" => *braces = braces.checked_sub(1)?,
                _ if word.starts_with('{') || word.starts_with('}') => return None,
                _ => {}
            }
        }
        if word.contains([';', '\\', '$', '`'])
            || (word.len() > 1 && word.contains(['|', '&']))
            || word.chars().any(char::is_control)
            || (word.contains("#{") && word != "#{pane_current_path}")
            || word.contains("#(")
        {
            literal = false;
        }
        if words.len() < 32 {
            words.push(word);
        } else {
            literal = false;
        }
    }
    Some(literal)
}

pub(super) fn tmux(text: &str, rows: &mut Rows) -> io::Result<()> {
    let mut words = Vec::new();
    let mut braces = 0;
    let mut conditional = 0usize;
    let mut continued = false;
    let mut uncertain = false;
    for (i, line) in text.lines().enumerate() {
        let continuation = continued || line.ends_with('\\');
        continued = line.ends_with('\\');
        if !continuation && line.trim_ascii().is_empty() {
            continue;
        }
        words.clear();
        let in_block = braces != 0;
        let literal = !uncertain
            && tmux_words(line, &mut words, &mut braces).unwrap_or_else(|| {
                uncertain = true;
                false
            });
        if !uncertain && !continuation && words.is_empty() {
            continue;
        }
        let location = format!("Line {}", i + 1);
        let args = words.strip_prefix(&["tmux"]).unwrap_or(&words);
        let op = args.first().copied();
        if uncertain {
            rows.skip(
                location,
                "Unclear tmux quoting or scope · use a standalone excerpt",
            )?;
        } else if in_block || braces != 0 {
            rows.skip(location, "Multiline tmux command block · not evaluated")?;
        } else if conditional != 0 || matches!(op, Some("%if" | "%else" | "%elif" | "%endif")) {
            if op == Some("%if") {
                conditional += 1;
            } else if !continuation && args == ["%endif"] && line.trim_start().starts_with("%endif")
            {
                conditional = conditional.saturating_sub(1);
            }
            rows.skip(location, "Conditional block · not evaluated")?;
        } else if continuation {
            rows.skip(location, "Continued command · not evaluated")?;
        } else if !literal {
            uncertain = line.contains("%if");
            rows.skip(
                location,
                "Command chain, escape, expansion or excessive arguments · not evaluated",
            )?;
        } else {
            tmux_rule(rows, location, args)?;
        }
    }
    Ok(())
}

// Parse grouped switches and attached or separate option values. Never let an
// unrecognized option consume an argument and expose a different command.
fn flags<'a>(
    args: &mut &[&'a str],
    switches: &str,
    values: &str,
) -> Option<BTreeMap<char, &'a str>> {
    let mut out = BTreeMap::new();
    while let Some(&word) = args.first().filter(|s| s.starts_with('-') && s.len() > 1) {
        *args = &args[1..];
        if word == "--" {
            break;
        }
        let mut group = word[1..].chars();
        while let Some(flag) = group.next() {
            if switches.contains(flag) {
                out.insert(flag, "");
            } else if values.contains(flag) {
                let mut value = group.as_str();
                if value.is_empty() {
                    let (&next, rest) = args.split_first()?;
                    value = next;
                    *args = rest;
                }
                if value.is_empty() || value.starts_with('-') || out.insert(flag, value).is_some() {
                    return None;
                }
                break;
            } else {
                return None;
            }
        }
    }
    Some(out)
}

fn tmux_key(raw: &str, leaf: bool) -> String {
    let mut parts = raw.rsplit(['+', '-']);
    let base = parts.next().unwrap_or_default();
    let shifted = matches!(base.as_bytes(), [b'A'..=b'Z'])
        && !parts.any(|m| {
            ["c", "ctrl", "control", "s", "shift"]
                .iter()
                .any(|s| m.eq_ignore_ascii_case(s))
        });
    let prefix = if leaf { "leader " } else { "" };
    let shift = if shifted { "shift+" } else { "" };
    format!("{prefix}{shift}{raw}")
}

fn tmux_rule(rows: &mut Rows, location: String, words: &[&str]) -> io::Result<()> {
    let Some((&op, mut args)) = words.split_first() else {
        return rows.skip(location, "Missing tmux directive");
    };
    let unbind = match op {
        "set" | "set-option" => {
            if flags(&mut args, "gq", "").is_some()
                && let [name @ ("prefix" | "prefix2"), raw] = args
                && key(raw)
                && !raw.eq_ignore_ascii_case("none")
            {
                let action = if *name == "prefix2" {
                    "leader.alternate"
                } else {
                    "leader"
                };
                return rows.add(location, &tmux_key(raw, false), action, "", false);
            }
            return rows.skip(location, "Setting is not a supported literal prefix");
        }
        "bind" | "bind-key" => false,
        "unbind" | "unbind-key" => true,
        "source" | "source-file" => return rows.skip(location, "Included files are not read"),
        _ => {
            return rows.skip(
                location,
                "Not a supported binding directive · never executed",
            );
        }
    };
    let options = if unbind {
        flags(&mut args, "nq", "T")
    } else {
        flags(&mut args, "nr", "TN")
    };
    let (Some(options), [raw, body @ ..]) = (options, args) else {
        return rows.skip(location, "Unsupported binding flags or missing key");
    };
    if !key(raw) {
        return rows.skip(location, "Expected a single literal tmux key");
    }
    let root = options.contains_key(&'n');
    let root = match options.get(&'T').copied() {
        Some("root") => true,
        Some("prefix") if !root => false,
        None => root,
        _ => return rows.skip(location, "Unsupported key table or conflicting table flags"),
    };
    let chord = tmux_key(raw, !root);
    let (action, note) = if unbind {
        if body.is_empty() {
            ("remove", "")
        } else {
            ("", "Unbind expects exactly one key")
        }
    } else {
        tmux_action(body)
    };
    if root && action == "leader.send" {
        return rows.add(
            location,
            &chord,
            "",
            "Sending the leader requires a prefixed key",
            false,
        );
    }
    let extra = match (options.contains_key(&'r'), options.contains_key(&'N')) {
        (true, true) => "tmux repeat timing and key description are not imported",
        (true, false) => "tmux repeat timing is not imported",
        (false, true) => "Key description is not imported",
        _ => "",
    };
    rows.add(location, &chord, action, &with_note(note, extra), false)
}

fn tmux_action(words: &[&str]) -> Mapping {
    const UNSUPPORTED: Mapping = ("", "Unsupported command, target, flags or arguments");
    let nested;
    let words = match words {
        [single] if single.contains(' ') => {
            nested = single.split_ascii_whitespace().take(33).collect::<Vec<_>>();
            if nested.len() > 32 {
                return UNSUPPORTED;
            }
            &nested[..]
        }
        ["{", body @ .., "}"] => body,
        _ => words,
    };
    let Some((&command, mut args)) = words.split_first() else {
        return UNSUPPORTED;
    };
    match command {
        "split-window" | "splitw" | "new-window" | "neww" => {
            let split = command.starts_with("split");
            let options = if split {
                flags(&mut args, "hvbdZf", "cpl")
            } else {
                flags(&mut args, "ad", "cn")
            };
            let Some(f) = options else { return UNSUPPORTED };
            if !args.is_empty() {
                return (
                    "",
                    "Launching a program is not a plain split or tab · never run",
                );
            }
            if f.contains_key(&'h') && f.contains_key(&'v')
                || f.contains_key(&'l') && f.contains_key(&'p')
                || f.get(&'p')
                    .is_some_and(|n| !positive(n) || !matches!(n.parse::<u8>(), Ok(1..=100)))
                || f.get(&'l')
                    .is_some_and(|n| !positive(n.strip_suffix('%').unwrap_or(n)))
            {
                return UNSUPPORTED;
            }
            if !split {
                let note = if f.is_empty() {
                    ""
                } else {
                    "Gentrix uses its own tab name, position, path and focus"
                };
                return ("tab.new", note);
            }
            let action = match (f.contains_key(&'h'), f.contains_key(&'b')) {
                (true, true) => "split.left",
                (true, false) => "split.right",
                (false, true) => "split.up",
                (false, false) => "split.down",
            };
            let note = if f.keys().any(|&c| !"hvb".contains(c)) {
                "Gentrix splits the active pane with its own path, size, focus and zoom defaults"
            } else {
                ""
            };
            (action, note)
        }
        "select-pane" | "selectp" if args == ["-l"] => ("pane.last", ""),
        "select-pane" | "selectp" | "resize-pane" | "resizep" => {
            let resize = command.starts_with("resize");
            let Some(f) = flags(&mut args, "LRUDZ", "t") else {
                return UNSUPPORTED;
            };
            if f.len() != 1 {
                return UNSUPPORTED;
            }
            if let Some(target) = f.get(&'t') {
                return match (resize, *target, args) {
                    (false, ":.+" | ".+", []) => ("pane.next", ""),
                    (false, ":.-" | ".-", []) => ("pane.previous", ""),
                    _ => UNSUPPORTED,
                };
            }
            let direction = match f.keys().next() {
                Some('L') => "left",
                Some('R') => "right",
                Some('U') => "up",
                Some('D') => "down",
                Some('Z') if resize && args.is_empty() => return ("pane.zoom", ""),
                _ => return UNSUPPORTED,
            };
            let note = match args {
                [] => "",
                [step] if resize && positive(step) => STEP,
                _ => return UNSUPPORTED,
            };
            let kind = if resize { "resize" } else { "focus" };
            (directional(kind, direction).unwrap_or_default(), note)
        }
        "select-layout" | "selectl"
            if matches!(args, ["even-horizontal" | "even-vertical" | "tiled"]) =>
        {
            (
                "pane.equalize",
                "Balances the current tree rather than changing its layout",
            )
        }
        "choose-tree" | "choose-window"
            if flags(&mut args, "wZ", "").is_some() && args.is_empty() =>
        {
            ("tab.list", "Shows Gentrix tabs instead of a tmux tree")
        }
        "confirm-before" | "confirm" => ("", "Confirmation is not portable · choose a replacement"),
        "if-shell" | "if" => ("", "Conditional command · not evaluated"),
        "run-shell" | "run" | "send-keys" | "send" | "source" | "source-file" | "display-popup"
        | "popup" => ("", "Command, file or keystrokes · never run"),
        _ if !args.is_empty() => UNSUPPORTED,
        "kill-pane" | "killp" => ("pane.close", ""),
        "kill-window" | "killw" => ("tab.close", ""),
        "next-window" | "next" => ("tab.next", ""),
        "previous-window" | "prev" => ("tab.previous", ""),
        "last-window" | "last" => ("tab.recent", ""),
        "last-pane" | "lastp" => ("pane.last", ""),
        "rotate-window" | "rotatew" => ("pane.rotate", ""),
        "send-prefix" => ("leader.send", ""),
        "choose-session" => (
            "palette",
            "Opens the command palette rather than a session chooser",
        ),
        "list-windows" => ("tab.list", ""),
        "rename-window" => ("tab.rename", ""),
        _ => UNSUPPORTED,
    }
}

// Retain delimiters so identifiers can never be mistaken for Lua strings.
fn rex_tokens<'a>(mut line: &'a str, tokens: &mut Vec<&'a str>) -> bool {
    loop {
        line = line.trim_start_matches([' ', '\t']);
        let Some(first) = line.chars().next() else {
            return true;
        };
        if let Some(comment) = line.strip_prefix("--") {
            return !comment
                .strip_prefix('[')
                .is_some_and(|s| s.trim_start_matches('=').starts_with('['));
        }
        if tokens.len() >= 32 {
            return false;
        }
        let len = match first {
            '\'' | '"' => {
                let Some(end) = line[1..].find(first) else {
                    return false;
                };
                if line[1..1 + end].ends_with('\\') {
                    return false;
                }
                end + 2
            }
            '(' | ')' | '{' | '}' | ',' | '=' | ';' | '-' => 1,
            'a'..='z' | 'A'..='Z' | '_' | '0'..='9' => line
                .bytes()
                .take_while(|&b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.'))
                .count(),
            _ => return false,
        };
        tokens.push(&line[..len]);
        line = &line[len..];
    }
}

fn quoted(token: &str) -> Option<&str> {
    if !token.starts_with(['\'', '"']) || token.contains('\\') {
        return None;
    }
    Some(&token[1..token.len() - 1])
}

fn rex_action(args: &[&str]) -> Option<Mapping> {
    let [",", name, rest @ ..] = args else {
        return None;
    };
    let name = quoted(name)?;
    if rest.is_empty() {
        let action = match name {
            "pane.zoom" => "pane.zoom",
            "pane.close" => "pane.close",
            "pane.balance" => "pane.equalize",
            "pane.focus_next" => "pane.next",
            "pane.focus_previous" => "pane.previous",
            "client.palette.toggle" => "palette",
            "client.tab.new" => "tab.new",
            "client.tab.next" => "tab.next",
            "client.tab.previous" => "tab.previous",
            "client.tab.close" => "tab.close",
            "client.tab.rename" => "tab.rename",
            _ => {
                let (kind, dir) = name.strip_prefix("pane.")?.split_once('.')?;
                directional(kind, dir)?
            }
        };
        return Some((action, ""));
    }
    let [",", "{", fields @ .., "}"] = rest else {
        return None;
    };
    let fields = fields.strip_suffix(&[","]).unwrap_or(fields);
    if let ("client.tab.goto", ["index", "=", "-", "1"]) = (name, fields) {
        return Some(("tab.last", ""));
    }
    if let ("client.tab.goto", ["index", "=", index]) = (name, fields) {
        let [n @ b'1'..=b'9'] = index.as_bytes() else {
            return None;
        };
        let tabs = [
            "tab.1", "tab.2", "tab.3", "tab.4", "tab.5", "tab.6", "tab.7", "tab.8", "tab.9",
        ];
        return Some((tabs[usize::from(n - b'1')], ""));
    }
    let ["direction", "=", dir, tail @ ..] = fields else {
        return None;
    };
    let kind = name.strip_prefix("pane.")?;
    let note = match tail {
        [] => "",
        [",", "amount", "=", n] if kind == "resize" && positive(n) => STEP,
        _ => return None,
    };
    Some((directional(kind, quoted(dir)?)?, note))
}

fn rex_rule(
    rows: &mut Rows,
    leaders: &mut BTreeMap<String, (usize, bool)>,
    line: usize,
    op: &str,
    args: &[&str],
) -> io::Result<()> {
    let location = format!("Line {line}");
    let Some((sequence, args)) = args
        .split_first()
        .and_then(|(s, rest)| quoted(s).map(|k| (k, rest)))
    else {
        return rows.skip(
            location,
            "Expected a literal Rex key sequence without escapes",
        );
    };
    let (action, note) = if op == "rex.unbind" {
        if args.is_empty() {
            ("remove", "")
        } else {
            ("", "Action-specific or extended unbind · review manually")
        }
    } else {
        rex_action(args).unwrap_or(("", "Unsupported Rex action, options or arguments"))
    };
    let Some((prefix, leaf)) = sequence.split_once('>') else {
        if !key(sequence) {
            return rows.skip(location, "Expected a literal Rex key");
        }
        return rows.add(location, sequence, action, note, false);
    };
    let Some(leader) = direct(prefix).filter(|_| key(prefix)) else {
        return rows.skip(location, "Rex sequence requires a safe direct leader");
    };
    if !key(leaf) || leaf.contains('>') {
        return rows.skip(location, "Expected a two-step Rex sequence");
    }
    let chord = format!("leader {leaf}");
    if action.is_empty() || canonical(&chord).is_err() {
        return rows.add(location, &chord, action, note, false);
    }
    let alternate = !leaders.is_empty();
    let (source, held) = match leaders.entry(leader) {
        Entry::Occupied(entry) => *entry.get(),
        Entry::Vacant(entry) => {
            let warning = if alternate {
                "Different Rex prefix"
            } else {
                "Implied by a Rex sequence"
            };
            rows.add(
                format!("Line {line} (leader)"),
                entry.key(),
                if alternate {
                    "leader.alternate"
                } else {
                    "leader"
                },
                warning,
                alternate,
            )?;
            *entry.insert((line, alternate))
        }
    };
    let warning = if held {
        "Different Rex prefix · selecting makes this command available after every leader"
    } else {
        ""
    };
    rows.add(
        format!("Line {line} (leader on line {source})"),
        &chord,
        action,
        &with_note(note, warning),
        held,
    )
}

pub(super) fn rex(text: &str, rows: &mut Rows) -> io::Result<()> {
    let mut leaders = BTreeMap::new();
    let mut tokens = Vec::new();
    let mut start = 0;
    let mut uncertain = false;
    for (i, line) in text.lines().enumerate() {
        if tokens.is_empty() {
            start = i + 1;
        }
        if uncertain {
            if !line.trim_ascii().is_empty() {
                rows.skip(
                    format!("Line {start}"),
                    "Unknown Lua scope · use a standalone literal excerpt",
                )?;
            }
            continue;
        }
        // Arbitrary Lua can open a scope, expression, long string or comment.
        // Never infer a return to top level from a later `end` or `]]`.
        let literal = !line.contains('\r') && rex_tokens(line, &mut tokens);
        let call = tokens.strip_suffix(&[";"]).unwrap_or(&tokens);
        if literal && tokens.is_empty() {
            continue;
        }
        if literal
            && let [op @ ("rex.bind" | "rex.unbind"), "(", rest @ ..] = call
            && !rest.iter().any(|s| {
                matches!(
                    *s,
                    "(" | "function" | "if" | "do" | "repeat" | "for" | "while" | "end"
                )
            })
        {
            if !rest.contains(&")") {
                continue;
            }
            if let [args @ .., ")"] = rest
                && !args.contains(&")")
            {
                rex_rule(rows, &mut leaders, start, op, args)?;
                tokens.clear();
                continue;
            }
        }
        rows.skip(
            format!("Line {start}"),
            "Lua or dynamic call · not evaluated; following scope is unknown",
        )?;
        tokens.clear();
        uncertain = true;
    }
    if !tokens.is_empty() {
        rows.skip(format!("Line {start}"), "Incomplete Rex call")?;
    }
    Ok(())
}
