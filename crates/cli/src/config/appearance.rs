//! Edit only the requested appearance leaves in a validated in-memory draft.
use super::model::{parse, resolve};
use super::{edit::splice, error, store};
use serde::Serialize;
use serde_json::Value;
use std::borrow::Cow;
use std::collections::BTreeSet;
use std::io;
use std::ops::Range;
use toml::{Spanned, de::DeValue};

type Node<'a> = Spanned<DeValue<'a>>;
type Change = (Range<usize>, String);

#[derive(Serialize)]
struct Draft<'a> {
    source: Cow<'a, str>,
    appearance: Value,
}

// Keep string payloads safe in all four TOML quote styles. The profile model
// checks the case-sensitive choices when it resolves the edited document.
fn assignment(key: &str, raw: &str, index: usize) -> io::Result<Value> {
    let invalid = |kind: &str| {
        error(format!(
            "assignment {index}: appearance.{key} must be {kind}"
        ))
    };
    match key {
        "theme" | "background" | "motion" => {
            if raw.is_empty() || !raw.bytes().all(|b| b.is_ascii_alphabetic()) {
                return Err(invalid("a choice name"));
            }
            Ok(raw.into())
        }
        "speed" | "intensity" => raw
            .parse::<u32>()
            .ok()
            .filter(|n| (10..=200).contains(n) && raw.bytes().all(|b| b.is_ascii_digit()))
            .map(Value::from)
            .ok_or_else(|| invalid("a decimal integer from 10 to 200")),
        "custom.base" | "custom.panel" | "custom.accent" | "custom.secondary" => {
            if raw.len() != 7
                || !raw.starts_with('#')
                || !raw[1..].bytes().all(|b| b.is_ascii_hexdigit())
            {
                return Err(invalid("a #RRGGBB color"));
            }
            Ok(raw.to_ascii_lowercase().into())
        }
        _ => Err(error(format!("assignment {index}: unknown appearance key"))),
    }
}

fn field<'a, 's>(group: Option<&'a Node<'s>>, key: &str) -> Option<&'a Node<'s>> {
    group?.get_ref().as_table()?.get(key)
}

// Explicit table spans cover the header or inline braces. An implicit table's
// span covers only its name in the first dotted key or child header.
fn insert(source: &str, group: Option<&Node<'_>>, fields: Vec<String>, changes: &mut Vec<Change>) {
    if fields.is_empty() {
        return;
    }
    let newline = if source.contains("\r\n") {
        "\r\n"
    } else {
        "\n"
    };
    let mut prefix = "";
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
                    prefix = "appearance.";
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
        text.push_str("[appearance]");
        text.push_str(newline);
    }
    for (i, field) in fields.iter().enumerate() {
        if i != 0 {
            text.push_str(newline);
        }
        text.push_str(prefix);
        text.push_str(field);
    }
    if !unterminated {
        text.push_str(newline);
    }
    changes.push((at..at, text));
}

fn draft<'a>(source: &'a str, args: &[String]) -> io::Result<Draft<'a>> {
    let (mut profile, root) = parse(source)?;
    let appearance = root.get_ref().get("appearance");
    let custom = field(appearance, "custom");
    let mut seen = BTreeSet::new();
    let mut changes = Vec::new();
    let mut fields = Vec::new();
    let mut swatches = Vec::new();
    for (i, arg) in args.iter().enumerate() {
        let index = i + 1;
        let Some((key, raw)) = arg.split_once('=') else {
            return Err(error(format!("assignment {index}: expected KEY=VALUE")));
        };
        let value = assignment(key, raw, index)?;
        if !seen.insert(key) {
            return Err(error(format!(
                "assignment {index}: duplicate appearance.{key}"
            )));
        }
        let expected = &mut profile.intent["appearance"];
        let swatch = key.strip_prefix("custom.");
        let (existing, target) = if let Some(name) = swatch {
            (field(custom, name), &mut expected["custom"][name])
        } else {
            let existing = if key == "background" {
                field(appearance, key).or_else(|| field(appearance, "effect"))
            } else {
                field(appearance, key)
            };
            (existing, &mut expected[key])
        };
        if let Some(node) = existing {
            if *target == value {
                continue;
            }
            let mut span = node.span();
            let replacement = if let Some(text) = value.as_str() {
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
    insert(source, appearance, fields, &mut changes);
    insert(source, custom, swatches, &mut changes);
    let source = if changes.is_empty() {
        Cow::Borrowed(source)
    } else {
        changes.sort_unstable_by_key(|(span, _)| span.start);
        let edited = splice(source, changes)?;
        if resolve(&edited)?.intent != profile.intent {
            return Err(error(
                "edited profile does not match the requested appearance",
            ));
        }
        Cow::Owned(edited)
    };
    Ok(Draft {
        source,
        appearance: profile.intent["appearance"].take(),
    })
}

pub(super) fn run(args: &[String]) -> io::Result<()> {
    let source = store::proposal("-")?;
    println!("{}", serde_json::to_string(&draft(&source, args)?)?);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn patch<'a>(source: &'a str, args: &[&str]) -> io::Result<Draft<'a>> {
        let args: Vec<_> = args.iter().map(|s| s.to_string()).collect();
        draft(source, &args)
    }

    #[test]
    fn creates_only_requested_fields_after_unterminated_comment() {
        let source = "schema=1\r\n[workspace]\r\nenvironment='Bay' # [appearance]";
        let result = patch(source, &["custom.panel=#AbCDef", "speed=010"]).unwrap();
        assert_eq!(
            result.source,
            format!("{source}\r\n[appearance]\r\ncustom.panel = \"#abcdef\"\r\nspeed = 10")
        );
        assert_eq!(result.appearance["speed"], 10);
        assert_eq!(result.appearance["custom"]["panel"], "#abcdef");
        assert_eq!(
            result.appearance,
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
