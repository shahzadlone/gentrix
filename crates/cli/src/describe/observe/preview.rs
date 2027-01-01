//! Only preview verbs belong here. A review can return a proposed operation
//! ID, but no observation accepts an operation to apply or reserves a slot.
use super::*;

const PARK: &str = "tab.inspect";
const ARRANGE: &str = "pane.arrange";
const HISTORY: &str = "pane.arrange_history";
const TRANSFER: &str = "pane.transfer";

#[derive(Clone, Copy, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "camelCase", deny_unknown_fields)]
pub(super) enum Preview {
    Park {
        revision: Revision,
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
    pub(super) fn method(self) -> &'static str {
        match self {
            Self::Park { .. } => PARK,
            Self::Rotate { .. } | Self::Swap { .. } | Self::Place { .. } => ARRANGE,
            Self::Undo { .. } | Self::Redo { .. } => HISTORY,
            Self::NewTab { .. } | Self::Beside { .. } => TRANSFER,
        }
    }

    pub(super) fn args(self, scope: Pin) -> Result<Vec<String>, Refusal> {
        let Pin::Tab { instance, id } = scope else {
            return Err(Refusal::Invalid);
        };
        let start =
            |verb: &str, rev: Revision| vec![verb.to_owned(), id.to_string(), rev.0.to_string()];
        let arrange = |rev, kind: &str| {
            let mut args = start("arrange-review", rev);
            args.push(kind.to_owned());
            args
        };
        let mut args = match self {
            Self::Park { revision } => start("park-review", revision),
            Self::NewTab { revision, pane } => {
                let mut args = start("move-pane-review", revision);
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
                let mut args = start("move-pane-review", revision);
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
                let mut args = arrange(revision, "swap");
                args.extend([first.to_string(), second.to_string()]);
                args
            }
            Self::Place {
                revision,
                pane,
                anchor,
                side,
            } => {
                let mut args = arrange(revision, "place");
                args.extend([pane.to_string(), edge(side), anchor.to_string()]);
                args
            }
            Self::Rotate { revision } => arrange(revision, "rotate"),
            Self::Undo { revision } => arrange(revision, "undo"),
            Self::Redo { revision } => arrange(revision, "redo"),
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
        ARRANGE if s.split => (
            Preview::Rotate { revision },
            "Preview a clockwise rotation of this tab. No layout, job, input or size change.",
        ),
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
            page: None,
            wait: None,
            preview: Some(preview),
        }),
    })
}

pub(super) fn schemas(info: &Description, tab: &Value, choices: &mut Vec<Value>) {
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
    for (capability, kind, mut fields) in [
        (PARK, "park", json!({})),
        (ARRANGE, "rotate", json!({})),
        (ARRANGE, "swap", json!({"first":id,"second":id})),
        (ARRANGE, "place", json!({"pane":id,"anchor":id,"side":side})),
        (HISTORY, "undo", json!({})),
        (HISTORY, "redo", json!({})),
        (TRANSFER, "newTab", json!({"pane":id})),
        (
            TRANSFER,
            "beside",
            json!({"pane":id,"destination":destination,"anchor":id,"side":side}),
        ),
    ] {
        if !available(capability) || (capability == HISTORY && !available(ARRANGE)) {
            continue;
        }
        fields["kind"] = json!({"const":kind});
        fields["revision"] = revision.clone();
        choices.push(record(json!({"version":{"const":VERSION},"capability":{"enum":[capability]},"scope":tab,"preview":record(fields)})));
    }
}
