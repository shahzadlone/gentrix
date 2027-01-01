//! Offline export. Never sample a new desk in place of the reviewed report.
use super::*;
use serde_json::{Value, json};

pub(crate) fn run(args: &[String]) -> io::Result<()> {
    const LIMIT: u64 = 16 * 1024;
    if let [verb, rest @ ..] = args
        && verb == "investigate"
    {
        return investigate::run(rest, LIMIT);
    }
    private_copy::run(
        args,
        "gentrix-diagnostics.json",
        b"gentrix.v1.diagnostics.export\0",
        LIMIT,
        |bytes| report(bytes).map(drop),
    )
}

pub(super) fn report(body: &[u8]) -> Result<Diagnostics<'_>, Refusal> {
    // Reject duplicate, missing and unknown fields (including nested ones),
    // alternate array encodings of records and arbitrary version strings.
    // Preserve the actual reviewed order and whitespace, including a final LF.
    let d: Diagnostics<'_> = serde_json::from_slice(body).map_err(|_| Refusal::Invalid)?;
    if d.schema != 1
        || d.protocol != VERSION
        || d.client_version != env!("CARGO_PKG_VERSION")
        || d.node_version.is_some_and(|v| !release(v))
        || d.keeper_version
            .is_some_and(|v| d.node_version.is_none() || !release(v))
        || serde_json::from_slice::<Value>(body).map_err(|_| Refusal::Invalid)? != json!(d)
    {
        return Err(Refusal::Invalid);
    }
    Ok(d)
}
