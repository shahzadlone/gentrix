use super::*;

const MAX_SECONDS: u32 = 86_400;

#[derive(Clone, Copy, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "lowercase")]
enum Until {
    Exit,
    Drain,
    Pane,
    Tab,
    Bytes,
    Bells,
    Screen,
    Recent,
}

impl Until {
    fn method(self) -> &'static str {
        match self {
            Self::Exit => "program.exit",
            Self::Drain => "program.wait",
            Self::Pane | Self::Tab => EVENTS.0,
            Self::Bytes | Self::Screen | Self::Recent => "output.wait",
            Self::Bells => "output.bells",
        }
    }
}

// Only the matching rules are transferable. Never put a pattern or its
// location in a request; the caller supplies the actual bytes separately.
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct TextOptions {
    line: bool,
    physical: bool,
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    rows: Option<u8>,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Wait<'a> {
    until: Until,
    seconds: u32,
    #[serde(
        default,
        borrow,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    after: Option<&'a str>,
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    stdin: Option<TextOptions>,
}

impl Wait<'_> {
    pub(super) fn method(&self) -> &'static str {
        self.until.method()
    }

    pub(super) fn needs_pattern(&self) -> bool {
        matches!(self.until, Until::Screen | Until::Recent)
    }

    pub(super) fn args(&self, capability: &str, scope: Pin) -> Result<Vec<String>, Refusal> {
        if self.after.is_some_and(|mark| {
            mark.rsplit_once(':')
                .is_none_or(|(_, counter)| counter.parse::<u64>().is_err())
        }) {
            return Err(Refusal::Invalid);
        }
        if self.until.method() != capability
            || self.seconds > MAX_SECONDS
            || matches!(self.until, Until::Bytes | Until::Bells) != self.after.is_some()
            || self.needs_pattern() != self.stdin.is_some()
        {
            return Err(Refusal::Invalid);
        }
        let seconds = self.seconds.to_string();
        let selector = match (self.until, scope) {
            (Until::Tab, Pin::Tab { id, .. }) => {
                return Ok(vec![
                    "wait-close".into(),
                    "--observe".into(),
                    id.to_string(),
                    seconds,
                ]);
            }
            (Until::Exit | Until::Drain | Until::Pane, Pin::Operation { id, .. }) => {
                format!("operation:{id}")
            }
            (Until::Tab, _) => return Err(Refusal::Invalid),
            (_, Pin::Task { id, .. }) => format!("task:{id}"),
            _ => return Err(Refusal::Invalid),
        };
        let mut args = match self.until {
            Until::Pane => vec!["wait-close".into(), "--observe".into(), "--pane".into()],
            Until::Bytes | Until::Bells | Until::Screen | Until::Recent => {
                vec!["wait-output".into(), "--observe".into()]
            }
            _ => vec!["wait".into(), "--observe".into()],
        };
        args.extend([selector, seconds]);
        if self.until == Until::Exit {
            args.push("--exit".into());
        }
        if let Some(after) = self.after {
            // The CLI checks the mark kind, exact occupant and counter before dispatch.
            let flag = if self.until == Until::Bells {
                "--after-bell"
            } else {
                "--after"
            };
            args.extend([flag.into(), after.into()]);
        }
        if let Some(options) = &self.stdin {
            args.push("--stdin".into());
            match (self.until, options.rows) {
                (Until::Screen, None) => args.push("--screen".into()),
                (Until::Recent, Some(rows @ 1..=64)) => {
                    args.extend(["--recent".into(), rows.to_string()])
                }
                _ => return Err(Refusal::Invalid),
            }
            if options.line {
                args.push("--line".into());
            }
            if options.physical {
                args.push("--physical".into());
            }
        }
        match scope {
            Pin::Task { target, .. } => {
                args.extend(["--target".into(), serde_json::to_string(&target).unwrap()])
            }
            Pin::Operation { instance, .. } => args.extend([
                "--instance".into(),
                instance.boot.to_string(),
                instance.keeper.to_string(),
            ]),
            _ => unreachable!("only tasks and published launches use pane selectors"),
        }
        Ok(args)
    }
}

pub(super) fn can_read_receipt(info: &Description) -> bool {
    info.methods
        .iter()
        .any(|m| m.capability == RECEIPT.0 && !m.blocked)
}

pub(super) fn can_track_pane(info: &Description) -> bool {
    info.methods.iter().any(|m| m.capability == "pane.close")
}

pub(super) fn example(method: &str, scope: Pin) -> Option<Example> {
    let (until, boundary) = match method {
        "program.exit" => (
            Until::Exit,
            "Poll for leader exit only. Output may still be open.",
        ),
        "program.wait" => (
            Until::Drain,
            "Poll once for exit and drain. Check observed, not the command’s exit code.",
        ),
        "events.subscribe" if matches!(scope, Pin::Operation { .. }) => (
            Until::Pane,
            "Follow a published launch across moves until pane removal or End. Exit is not closure. Check observed; never retry the launch.",
        ),
        _ => return None,
    };
    let boundary = match scope {
        Pin::Operation { .. } if until == Until::Pane => boundary,
        Pin::Task { .. } => boundary,
        Pin::Operation { .. } => {
            "Only a published launch identifies a terminal. No reconciliation or retry. Check observed, not the command’s exit code."
        }
        _ => return None,
    };
    let wait = Wait {
        until,
        seconds: 0,
        after: None,
        stdin: None,
    };
    let capability = until.method();
    let args = wait.args(capability, scope).ok()?;
    Some(Example {
        command: command(scope, args),
        boundary,
        request: Some(Request {
            version: VERSION,
            capability,
            scope,
            tab: None,
            state: None,
            page: None,
            wait: Some(wait),
            preview: None,
        }),
    })
}

pub(super) fn schemas(
    info: &Description,
    task: &Value,
    tab: &Value,
    operation: &Value,
    choices: &mut Vec<Value>,
) {
    for until in [
        Until::Exit,
        Until::Drain,
        Until::Pane,
        Until::Tab,
        Until::Bytes,
        Until::Bells,
        Until::Screen,
        Until::Recent,
    ] {
        let capability = until.method();
        if !info
            .methods
            .iter()
            .any(|m| !m.blocked && m.capability == capability)
            || (until == Until::Pane && !can_track_pane(info))
        {
            continue;
        }
        let mut fields = json!({"until":{"const":until},"seconds":{"type":"integer","minimum":0,"maximum":MAX_SECONDS}});
        if matches!(until, Until::Bytes | Until::Bells) {
            let prefix = if until == Until::Bells { "bells:" } else { "" };
            let mark =
                "([a-f0-9]{32}:){3}(0|[1-9][0-9]{0,19}):([a-f0-9]{32}:){2}(0|[1-9][0-9]{0,19})$";
            fields["after"] = json!({"type":"string","description":format!("Exact resume mark from {capability} for this occupant"),
                "pattern":format!("^{prefix}{mark}")});
        }
        if matches!(until, Until::Screen | Until::Recent) {
            let mut options = json!({"line":{"type":"boolean"},"physical":{"type":"boolean"}});
            if until == Until::Recent {
                options["rows"] = json!({"type":"integer","minimum":1,"maximum":64});
            }
            fields["stdin"] = record(options);
            fields["stdin"]["description"] = json!(
                "Use observe --file PATH --pattern-stdin. Supply 1–4096 literal UTF-8 bytes on stdin without controls or trailing newline, never in the request."
            );
        }
        let scope = if until == Until::Tab { tab } else { task };
        let wait = record(fields);
        let variant = |scope: &Value| {
            record(
                json!({"version":{"const":VERSION},"capability":{"enum":[capability]},"scope":scope,"wait":wait}),
            )
        };
        choices.push(variant(scope));
        if matches!(until, Until::Exit | Until::Drain | Until::Pane) && can_read_receipt(info) {
            choices.push(variant(operation));
        }
    }
}
