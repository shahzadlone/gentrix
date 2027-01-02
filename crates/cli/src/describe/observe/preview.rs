//! Only preview verbs belong here. A review can return a proposed operation
//! ID, but no observation accepts an operation to apply or reserves a slot.
use super::*;

const PARK: &str = "tab.inspect";
const MOVE: &str = "tab.move";
const MOVE_TABS: &str = "tab.move_many";
const PARK_TABS: &str = "tab.park_many";
const SPLIT: &str = "pane.split";
const ARRANGE: &str = "pane.arrange";
const GROUP: &str = "pane.arrange_group";
const HISTORY: &str = "pane.arrange_history";
const TRANSFER: &str = "pane.transfer";

#[derive(Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "camelCase", deny_unknown_fields)]
pub(super) enum Preview {
    Move {
        revision: Revision,
        destination: SpaceId,
    },
    MoveTabs {
        tabs: Vec<TabVersion>,
        destination: SpaceId,
    },
    ParkTabs {
        tabs: Vec<TabVersion>,
    },
    Park {
        revision: Revision,
    },
    Split {
        revision: Revision,
        anchor: PaneId,
        #[serde(deserialize_with = "side")]
        side: Side,
    },
    Rotate {
        revision: Revision,
    },
    Swap {
        revision: Revision,
        first: PaneId,
        second: PaneId,
    },
    Place {
        revision: Revision,
        pane: PaneId,
        anchor: PaneId,
        #[serde(deserialize_with = "side")]
        side: Side,
    },
    PlaceGroup {
        revision: Revision,
        pane: PaneId,
        fork: Revision,
        #[serde(deserialize_with = "side")]
        side: Side,
    },
    Undo {
        revision: Revision,
    },
    Redo {
        revision: Revision,
    },
    NewTab {
        revision: Revision,
        pane: PaneId,
    },
    Beside {
        revision: Revision,
        pane: PaneId,
        destination: TabVersion,
        anchor: PaneId,
        #[serde(deserialize_with = "side")]
        side: Side,
    },
}

// The JSON spelling is a string, not Serde's alternate {"left":null}.
fn side<'de, D: serde::Deserializer<'de>>(input: D) -> Result<Side, D::Error> {
    tabs::side(<&str>::deserialize(input)?).map_err(serde::de::Error::custom)
}

fn edge(side: Side) -> String {
    match side {
        Side::Left => "left",
        Side::Right => "right",
        Side::Above => "above",
        Side::Below => "below",
    }
    .into()
}

impl Preview {
    pub(super) fn group(&self) -> bool {
        matches!(self, Self::MoveTabs { .. } | Self::ParkTabs { .. })
    }

    pub(super) fn method(&self) -> &'static str {
        match self {
            Self::Move { .. } => MOVE,
            Self::MoveTabs { .. } => MOVE_TABS,
            Self::ParkTabs { .. } => PARK_TABS,
            Self::Park { .. } => PARK,
            Self::Split { .. } => SPLIT,
            Self::Rotate { .. } | Self::Swap { .. } | Self::Place { .. } => ARRANGE,
            Self::PlaceGroup { .. } => GROUP,
            Self::Undo { .. } | Self::Redo { .. } => HISTORY,
            Self::NewTab { .. } | Self::Beside { .. } => TRANSFER,
        }
    }

    pub(super) fn args(&self, scope: Pin) -> Result<Vec<String>, Refusal> {
        let instance = scope.instance();
        let start = |verb: &str, rev: Revision| {
            let Pin::Tab { id, .. } = scope else {
                return Err(Refusal::Invalid);
            };
            Ok(vec![verb.to_owned(), id.to_string(), rev.0.to_string()])
        };
        let arrange = |rev, kind: &str| -> Result<_, Refusal> {
            let mut args = start("arrange-review", rev)?;
            args.push(kind.to_owned());
            Ok(args)
        };
        let mut args = match *self {
            Self::Park { revision } => start("park-review", revision)?,
            Self::Split {
                revision,
                anchor,
                side,
            } => {
                let mut args = start("split-review", revision)?;
                args.extend([anchor.to_string(), edge(side)]);
                args
            }
            Self::Move {
                revision,
                destination,
            } => {
                let mut args = start("move-review", revision)?;
                args.push(destination.to_string());
                args
            }
            Self::MoveTabs { ref tabs, .. } | Self::ParkTabs { ref tabs } => {
                let Pin::Space {
                    id,
                    layout_revision,
                    ..
                } = scope
                else {
                    return Err(Refusal::Invalid);
                };
                validate_tab_set(tabs)?;
                let mut args = Vec::with_capacity(8 + 2 * tabs.len());
                if let Self::MoveTabs { destination, .. } = self {
                    args.extend(["move-tabs-review".into(), destination.to_string()]);
                } else {
                    args.push("park-tabs-review".into());
                }
                args.extend([
                    "--source".into(),
                    id.to_string(),
                    layout_revision.0.to_string(),
                ]);
                for pair in tabs {
                    args.extend([pair.tab.to_string(), pair.revision.0.to_string()]);
                }
                args
            }
            Self::NewTab { revision, pane } => {
                let mut args = start("move-pane-review", revision)?;
                args.extend([pane.to_string(), "new".into()]);
                args
            }
            Self::Beside {
                revision,
                pane,
                destination,
                anchor,
                side,
            } => {
                let mut args = start("move-pane-review", revision)?;
                args.extend([
                    pane.to_string(),
                    "beside".into(),
                    destination.tab.to_string(),
                    destination.revision.0.to_string(),
                    anchor.to_string(),
                    edge(side),
                ]);
                args
            }
            Self::Swap {
                revision,
                first,
                second,
            } => {
                let mut args = arrange(revision, "swap")?;
                args.extend([first.to_string(), second.to_string()]);
                args
            }
            Self::Place {
                revision,
                pane,
                anchor,
                side,
            } => {
                let mut args = arrange(revision, "place")?;
                args.extend([pane.to_string(), edge(side), anchor.to_string()]);
                args
            }
            Self::PlaceGroup {
                revision,
                pane,
                fork,
                side,
            } => {
                if fork.0 < 2 {
                    return Err(Refusal::Invalid);
                }
                let mut args = arrange(revision, "group")?;
                args.extend([pane.to_string(), edge(side), fork.0.to_string()]);
                args
            }
            Self::Rotate { revision } => arrange(revision, "rotate")?,
            Self::Undo { revision } => arrange(revision, "undo")?,
            Self::Redo { revision } => arrange(revision, "redo")?,
        };
        args.extend([
            "--instance".into(),
            instance.boot.to_string(),
            instance.keeper.to_string(),
        ]);
        Ok(args)
    }
}

pub(super) fn example(method: &str, context: &Scope) -> Option<Example> {
    let Scope::Task(s) = context else { return None };
    if !s.active {
        return None;
    }
    let revision = s.tab_revision;
    let (preview, boundary) = match method {
        PARK => (
            Preview::Park { revision },
            "Preview the whole tab and its processes at this revision. Does not park it.",
        ),
        SPLIT => (
            Preview::Split {
                revision,
                anchor: s.target.pane,
                side: Side::Right,
            },
            "Preview a new pane to the right of this anchor. No launch, reservation, folder access or input request.",
        ),
        ARRANGE if s.split => (
            Preview::Rotate { revision },
            "Preview a clockwise rotation of this tab. No layout, job, input or size change.",
        ),
        GROUP => {
            let (fork, side) = s.group?;
            (
                Preview::PlaceGroup {
                    revision,
                    pane: s.target.pane,
                    fork,
                    side,
                },
                "Preview moving this pane beside an intact split group. No launch, layout or input change.",
            )
        }
        TRANSFER if s.split => (
            Preview::NewTab {
                revision,
                pane: s.target.pane,
            },
            "Preview a new tab without moving this pane. Proposed IDs are not reservations. May include private project paths.",
        ),
        _ => return None,
    };
    let scope = Pin::Tab {
        instance: s.target.instance,
        id: s.tab,
    };
    Some(Example {
        command: command(scope, preview.args(scope).ok()?),
        boundary,
        request: Some(Request {
            version: VERSION,
            capability: preview.method(),
            scope,
            tab: None,
            state: None,
            page: None,
            wait: None,
            preview: Some(preview),
        }),
    })
}

pub(super) fn schemas(info: &Description, tab: &Value, space: &Value, choices: &mut Vec<Value>) {
    if info.storage_fault.is_some() {
        return;
    }
    let id = json!({"$ref":"#/$defs/id"});
    let revision = json!({"$ref":"#/$defs/revision"});
    let side = json!({"enum":["left","right","above","below"]});
    let destination = record(json!({"tab":id,"revision":revision}));
    let available = |name: &str| {
        info.methods
            .iter()
            .any(|m| !m.blocked && m.capability == name)
    };
    let selection = json!({"type":"array","minItems":2,"maxItems":MAX_TAB_SET,"uniqueItems":true,
        "description":"Distinct tab IDs in review order; positive revisions. Maximum request size 16384 UTF-8 bytes.",
        "items":record(json!({"tab":id,"revision":{"type":"string","pattern":"^[1-9][0-9]{0,19}$"}}))});
    for (capability, kind, mut fields) in [
        (PARK, "park", json!({})),
        (MOVE, "move", json!({"destination":id})),
        (
            MOVE_TABS,
            "moveTabs",
            json!({"destination":id,"tabs":selection}),
        ),
        (PARK_TABS, "parkTabs", json!({"tabs":selection})),
        (SPLIT, "split", json!({"anchor":id,"side":side})),
        (ARRANGE, "rotate", json!({})),
        (ARRANGE, "swap", json!({"first":id,"second":id})),
        (ARRANGE, "place", json!({"pane":id,"anchor":id,"side":side})),
        (
            GROUP,
            "placeGroup",
            json!({"pane":id,"fork":{"$ref":"#/$defs/revision","not":{"enum":["0","1"]}},"side":side}),
        ),
        (HISTORY, "undo", json!({})),
        (HISTORY, "redo", json!({})),
        (TRANSFER, "newTab", json!({"pane":id})),
        (
            TRANSFER,
            "beside",
            json!({"pane":id,"destination":destination,"anchor":id,"side":side}),
        ),
    ] {
        if !available(capability) || (matches!(capability, HISTORY | GROUP) && !available(ARRANGE))
        {
            continue;
        }
        fields["kind"] = json!({"const":kind});
        let scope = if matches!(capability, MOVE_TABS | PARK_TABS) {
            space
        } else {
            fields["revision"] = revision.clone();
            tab
        };
        choices.push(record(json!({"version":{"const":VERSION},"capability":{"enum":[capability]},"scope":scope,"preview":record(fields)})));
    }
}
