//! Local consumers, not portable intent. These describe when a valid
//! setting can take effect, never permission or a promise of readiness.
use serde::Serialize;

#[derive(Serialize)]
pub(super) struct Effect {
    paths: &'static [&'static str],
    owner: &'static str,
    when: &'static str,
    detail: &'static str,
}

pub(super) const ALL: &[Effect] = &[
    Effect {
        paths: &["schema", "preset"],
        owner: "Profile reader",
        when: "On validation",
        detail: "Selects the format or versioned defaults. No jobs restart.",
    },
    Effect {
        paths: &[
            "appearance.theme",
            "appearance.background",
            "appearance.density",
            "appearance.motion",
            "appearance.pointer_shadow",
            "appearance.caret_echo",
            "appearance.finish",
            "appearance.intensity",
            "appearance.speed",
        ],
        owner: "Desktop",
        when: "On reload",
        detail: "Updates the window. Accessibility and motion limits still apply.",
    },
    Effect {
        paths: &["appearance.custom"],
        owner: "Desktop",
        when: "On reload",
        detail: "Used only with the Custom theme. Contrast may be adjusted.",
    },
    Effect {
        paths: &["appearance.font", "appearance.size"],
        owner: "Desktop",
        when: "On reload",
        detail: "Terminal cells can resize. Check the local face and size in This window.",
    },
    Effect {
        paths: &["appearance.ligatures"],
        owner: "Desktop",
        when: "On reload",
        detail: "Optional operator shapes depend on the terminal font and Qt version. Text and PTY cells do not change.",
    },
    Effect {
        paths: &["appearance.padding"],
        owner: "Desktop",
        when: "On reload",
        detail: "Inner terminal spacing changes the local view, not the shared PTY grid.",
    },
    Effect {
        paths: &["bindings", "list_keys"],
        owner: "Desktop",
        when: "On reload",
        detail: "Built-in shortcut mode overrides the profile until restored in that window.",
    },
    Effect {
        paths: &[
            "navigation.tabs",
            "navigation.tab_wheel",
            "navigation.tab_labels",
            "navigation.tab_edge",
            "navigation.tab_visibility",
            "navigation.tab_fill",
            "navigation.tab_width",
            "navigation.tab_text",
            "navigation.status_order",
            "navigation.agents",
        ],
        owner: "Desktop",
        when: "On reload",
        detail: "Changes the view, not tab membership or running jobs.",
    },
    Effect {
        paths: &["navigation.sort"],
        owner: "Spaces rail",
        when: "On reload",
        detail: "Orders spaces in this window only. Does not reorder tabs or change the saved layout.",
    },
    Effect {
        paths: &["attention", "navigation.alerts"],
        owner: "Desktop Inbox",
        when: "On reload",
        detail: "Question summaries only. Saving does not start checks or enable other alerts.",
    },
    Effect {
        paths: &["navigation.park_seconds"],
        owner: "Park",
        when: "Next hold",
        detail: "Default duration only. Existing holds keep their deadlines.",
    },
    Effect {
        paths: &["workspace.environment"],
        owner: "Local launcher",
        when: "Next launch",
        detail: "Rechecked before launch. Bay never falls back to Host. Existing jobs stay put.",
    },
    Effect {
        paths: &["workspace.startup"],
        owner: "Local launcher",
        when: "Next startup",
        detail: "Only Host with Plain shell can start automatically. Manual choices are separate.",
    },
    Effect {
        paths: &["workspace.auto_start"],
        owner: "New space",
        when: "On creation",
        detail: "Affects new spaces only, not first desk launch or existing spaces.",
    },
    Effect {
        paths: &["route", "layout"],
        owner: "Route checker",
        when: "Next match check",
        detail: "Review private matches separately. No layout is launched or rebound on save.",
    },
    Effect {
        paths: &[
            "appearance.leading",
            "bay",
            "navigation.bay_empty_seconds",
            "navigation.group_by",
            "navigation.pinned",
            "navigation.show_empty",
        ],
        owner: "Portable profile",
        when: "Stored only",
        detail: "Unavailable in this build. Saving or restarting will not activate it.",
    },
];

pub(super) fn for_key(key: &str) -> Vec<&'static Effect> {
    fn covers(path: &str, key: &str) -> bool {
        key.strip_prefix(path)
            .is_some_and(|tail| tail.is_empty() || tail.starts_with('.'))
    }
    ALL.iter()
        .filter(|group| {
            group
                .paths
                .iter()
                .any(|path| covers(path, key) || covers(key, path))
        })
        .collect()
}
