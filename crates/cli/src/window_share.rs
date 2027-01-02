//! A copied window is evidence for a proposal, never permission to change a view.
use super::*;
use serde::{Deserialize, Serialize};

// Read only the fields needed to resolve one visible pair. In particular, no
// caller, local control flags or run targets are forwarded to the clipboard.
#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Snapshot {
    version: u16,
    window: ViewId,
    instance: Instance,
    selected_tab: TabId,
    tabs: Vec<WindowTab>,
}

#[derive(Deserialize)]
struct WindowTab {
    id: TabId,
    revision: Revision,
    parked: bool,
    panes: Vec<Member>,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Member {
    fork: Option<Revision>,
    visible_divider: Option<Pair>,
    #[serde(default)]
    fixed_divider: bool,
}

// Sorted keys: the desktop accepts only the compact wire spelling, so even
// duplicate JSON fields cannot silently replace a target or percentage.
#[derive(Deserialize, Serialize)]
#[serde(untagged, deny_unknown_fields)]
enum Pair {
    Columns { left: Span, right: Span },
    Rows { bottom: Span, top: Span },
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Span {
    minimum: u32,
    pixels: u32,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Proposal<'a> {
    action: &'static str,
    fork: Revision,
    instance: Instance,
    percent: u8,
    side: &'a str,
    tab: TabId,
    tab_revision: Revision,
    version: u16,
    visible_divider: &'a Pair,
    window: ViewId,
}

pub(super) fn run(args: &[String]) -> io::Result<()> {
    let [window, tab, revision, fork, side, percent] = args else {
        return Err(invalid());
    };
    let window = window.parse::<ViewId>().map_err(io::Error::other)?;
    let tab = tab.parse::<TabId>().map_err(io::Error::other)?;
    let counter = |s: &str| {
        s.parse::<u64>()
            .ok()
            .filter(|_| !s.starts_with(['+', '0']))
            .ok_or_else(invalid)
    };
    let revision = Revision(counter(revision)?);
    let fork = Revision(counter(fork)?);
    let percent = counter(percent)?;
    if fork.0 < 2 || !matches!(side.as_str(), "left" | "top") || !(10..=90).contains(&percent) {
        return Err(invalid());
    }
    let snapshot: Snapshot = bounded_request(CONTROL_MAX)
        .map_err(|_| io::Error::other("Expected window JSON with a selected tab (up to 1 MiB)"))?;
    let mut tabs = snapshot.tabs.iter().filter(|item| item.id == tab);
    let stale = || {
        io::Error::other("Window, selected tab or revision mismatch; copy a fresh window snapshot")
    };
    let selected = tabs.next().ok_or_else(stale)?;
    if snapshot.version != 1
        || snapshot.window != window
        || snapshot.selected_tab != tab
        || selected.parked
        || selected.revision != revision
        || tabs.next().is_some()
    {
        return Err(stale());
    }
    let mut pairs = selected.panes.iter().filter(|item| item.fork == Some(fork));
    let mismatch = || io::Error::other("Expected one visible divider on the requested axis");
    let member = pairs.next().ok_or_else(mismatch)?;
    if pairs.next().is_some() {
        return Err(mismatch());
    }
    if member.fixed_divider {
        return Err(io::Error::other("Divider share is fixed in this window"));
    }
    let pair = member.visible_divider.as_ref().ok_or_else(mismatch)?;
    let spans = match (pair, side.as_str()) {
        (Pair::Columns { left, right }, "left") => [left, right],
        (Pair::Rows { top, bottom }, "top") => [top, bottom],
        _ => return Err(mismatch()),
    };
    if spans.iter().any(|s| s.pixels == 0 || s.minimum > s.pixels) {
        return Err(mismatch());
    }
    println!(
        "{}",
        serde_json::to_string(&Proposal {
            action: "pane.share",
            fork,
            instance: snapshot.instance,
            percent: percent as u8,
            side,
            tab,
            tab_revision: revision,
            version: 1,
            visible_divider: pair,
            window,
        })?
    );
    Ok(())
}
