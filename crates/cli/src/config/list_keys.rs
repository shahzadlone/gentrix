//! Inspect or patch a draft on stdin. Publication always goes through plan/apply.
use super::edit::{Section, document, rewrite};
use super::model::{lists, parse, resolve};
use super::{error, store};
use serde::Serialize;
use serde_json::{Map, Value};
use std::collections::BTreeSet;
use std::io;

#[derive(Serialize)]
struct Draft<'a> {
    source: &'a str,
    lists: lists::Lists<'a>,
    overrides: &'a Map<String, Value>,
    choices: &'static [&'static str],
}

fn update(overrides: &mut Map<String, Value>, args: &[String]) -> io::Result<()> {
    let mut seen = BTreeSet::new();
    for (i, arg) in args.iter().enumerate() {
        let assignment = i + 1;
        let Some((key, value)) = arg.split_once('=') else {
            return Err(error(format!(
                "assignment {assignment}: expected KEY=VALUE"
            )));
        };
        if !lists::keys().any(|k| k == key) {
            return Err(error(format!(
                "assignment {assignment}: unknown list_keys key"
            )));
        }
        if !seen.insert(key) {
            return Err(error(format!(
                "assignment {assignment}: duplicate list_keys.{key}"
            )));
        }
        if value == "default" {
            overrides.remove(key);
        } else if lists::CHOICES.contains(&value) {
            overrides.insert(key.to_owned(), value.into());
        } else {
            return Err(error(format!(
                "assignment {assignment}: list_keys.{key} must be default or one of: {}",
                lists::CHOICES.join(", ")
            )));
        }
    }
    Ok(())
}

pub(super) fn run(args: &[String]) -> io::Result<()> {
    let source = store::proposal("-")?;
    let (mut profile, root) = parse(&source)?;
    let edited;
    let source = if args.is_empty() {
        &source
    } else {
        let intent = profile.intent.as_object_mut().unwrap();
        let overrides = intent
            .entry("list_keys")
            .or_insert_with(|| Value::Object(Map::new()))
            .as_object_mut()
            .unwrap();
        update(overrides, args)?;
        let doc = document(&source, root.get_ref(), Section::ListKeys)?;
        let desired = overrides
            .iter()
            .map(|(key, value)| (key.as_str(), value.as_str().unwrap()))
            .collect();
        edited = rewrite(&source, &doc, desired)?;
        if overrides.is_empty() {
            intent.remove("list_keys");
        }
        // Check edits together so swaps are legal, but an ambiguous splice
        // cannot silently drop an assignment or alter unrelated settings.
        if resolve(&edited)?.intent != profile.intent {
            return Err(error(
                "edited profile does not match the requested list keys",
            ));
        }
        &edited
    };
    let empty = Map::new();
    let draft = Draft {
        source,
        lists: lists::desktop(&profile.intent),
        overrides: profile.intent["list_keys"].as_object().unwrap_or(&empty),
        choices: lists::CHOICES,
    };
    println!("{}", serde_json::to_string(&draft)?);
    Ok(())
}
