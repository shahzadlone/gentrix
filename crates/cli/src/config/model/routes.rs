use super::{
    Map, Node, Origin, Origins, Result, Table, Value, array, at, check_keys, integer, list, table,
};
use std::collections::BTreeSet;

pub(in crate::config) const MAX_ROUTES: usize = 512;

pub(in crate::config) fn id(name: &str) -> bool {
    name.len() <= 64
        && name
            .as_bytes()
            .first()
            .is_some_and(u8::is_ascii_alphanumeric)
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_'))
}

// Layouts are trees by construction. A string is a tool role, never a template
// inclusion, command or executable name. The root owns the compact policy.
pub(super) fn layouts(node: &Node<'_>, origins: &mut Origins) -> Result<Value> {
    let layouts = table(node, "layout")?;
    if layouts.len() > 128 {
        return Err(at(node, "at most 128 named layouts are allowed"));
    }
    let mut output = Map::new();
    for (key, layout) in layouts.iter() {
        let name = key.get_ref().as_ref();
        if !id(name) {
            return Err(at(
                key,
                "invalid layout ID; use 1–64 letters, digits, - or _",
            ));
        }
        let mut leaves = 0;
        let mut value = split(layout, 1, &mut leaves)?;
        let compact = layout.get_ref().get("compact");
        if let Some(n) = compact
            && n.get_ref().as_str() != Some("tabs")
        {
            return Err(at(n, "layout.compact must be tabs"));
        }
        value["compact"] = "tabs".into();
        for field in ["axis", "panes", "weights", "compact"] {
            origins.insert(
                format!("layout.{name}.{field}"),
                Origin::of(layout.get_ref().get(field)),
            );
        }
        output.insert(name.into(), value);
    }
    Ok(Value::Object(output))
}

fn split(node: &Node<'_>, depth: usize, leaves: &mut usize) -> Result<Value> {
    if depth > 12 {
        return Err(at(node, "layout exceeds 12 split levels"));
    }
    let fields = table(node, "layout split")?;
    let names = ["axis", "weights", "panes", "compact"];
    let keys = if depth == 1 { &names[..] } else { &names[..3] };
    check_keys(fields, "layout split", keys.iter().copied())?;
    let required = |key: &str| {
        fields
            .get(key)
            .ok_or_else(|| at(node, format!("missing layout.{key}")))
    };
    let axis = required("axis")?;
    let Some(axis @ ("columns" | "rows")) = axis.get_ref().as_str() else {
        return Err(at(axis, "layout.axis must be columns or rows"));
    };
    let weights = required("weights")?;
    let proportions = array(weights, "layout.weights")?;
    let children = array(required("panes")?, "layout.panes")?;
    if children.len() != proportions.len() || !(2..=64).contains(&children.len()) {
        return Err(at(
            weights,
            "layout needs 2–64 panes with one weight per pane",
        ));
    }
    let mut total = 0;
    let mut normalized = Vec::with_capacity(proportions.len());
    for weight in proportions {
        let Some(n @ 1..=99) = integer(weight) else {
            return Err(at(
                weight,
                "layout weights must be positive whole percentages",
            ));
        };
        total += n;
        normalized.push(n.into());
    }
    if total != 100 {
        return Err(at(weights, "layout weights must add up to 100"));
    }
    let mut panes = Vec::with_capacity(children.len());
    for child in children {
        if child.get_ref().is_table() {
            panes.push(split(child, depth + 1, leaves)?);
            continue;
        }
        *leaves += 1;
        if *leaves > 64 {
            return Err(at(child, "at most 64 panes per layout are allowed"));
        }
        let role = match child.get_ref().as_str() {
            Some("preview") => "browser",
            Some("shell") => "terminal",
            Some(
                role @ ("work" | "terminal" | "changes" | "browser" | "files" | "agent"
                | "services" | "activity" | "recovery" | "board"),
            ) => role,
            _ => {
                return Err(at(
                    child,
                    "unknown layout pane role; expected a built-in role or split",
                ));
            }
        };
        panes.push(role.into());
    }
    let mut result = Map::new();
    result.insert("axis".into(), axis.into());
    result.insert("weights".into(), Value::Array(normalized));
    result.insert("panes".into(), Value::Array(panes));
    Ok(Value::Object(result))
}

pub(super) fn routes(input: &Table<'_>) -> Result<Option<Value>> {
    let layouts = input.get("layout");
    let routes = input.get("route");
    let entries = routes
        .map(|n| array(n, "route"))
        .transpose()?
        .unwrap_or_default();
    if let Some(excess) = entries.get(MAX_ROUTES) {
        return Err(at(excess, "at most 512 routes are allowed"));
    }
    let mut ids = BTreeSet::new();
    let mut output = Vec::with_capacity(entries.len());
    for entry in entries {
        let fields = table(entry, "route")?;
        let required = ["id", "label", "place", "workspace", "entry", "layout"];
        check_keys(fields, "route", required.into_iter().chain(["tags"]))?;
        let mut result = Map::new();
        for field in required {
            let n = fields
                .get(field)
                .ok_or_else(|| at(entry, format!("missing route.{field}")))?;
            let Some(text) = n.get_ref().as_str() else {
                return Err(at(n, format!("route.{field} must be a string")));
            };
            if field == "label" {
                if text.trim().is_empty()
                    || text.chars().count() > 128
                    || text.chars().any(char::is_control)
                {
                    return Err(at(n, "route.label must be 1–128 visible characters"));
                }
            } else if !id(text) {
                return Err(at(
                    n,
                    format!("invalid route.{field}; expected a portable ID, not a path or command"),
                ));
            }
            if field == "id" && !ids.insert(text) {
                return Err(at(n, "duplicate route ID"));
            }
            if field == "layout" && layouts.and_then(|l| l.get_ref().get(text)).is_none() {
                return Err(at(n, "route.layout refers to a missing layout"));
            }
            result.insert(field.into(), text.into());
        }
        if let Some(tags) = fields.get("tags") {
            result.insert("tags".into(), list(tags, "route.tags", 64, id)?);
        }
        output.push(Value::Object(result));
    }
    // Check after all declarations, so pins can precede routes and labels need not be unique.
    if let Some(pins) = input
        .get("navigation")
        .and_then(|n| n.get_ref().get("pinned"))
    {
        for pin in array(pins, "navigation.pinned")? {
            if !pin.get_ref().as_str().is_some_and(|id| ids.contains(id)) {
                return Err(at(pin, "navigation.pinned refers to a missing route ID"));
            }
        }
    }
    Ok(routes.map(|_| Value::Array(output)))
}
