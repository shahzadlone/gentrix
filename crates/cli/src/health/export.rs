//! Offline export. Never sample a new desk in place of the reviewed report.
use super::*;
use serde_json::{Value, json};

pub(crate) fn run(args: &[String]) -> io::Result<()> {
    private_copy::run(
        args,
        "gentrix-diagnostics.json",
        b"gentrix.v1.diagnostics.export\0",
        16 * 1024,
        validate,
    )
}

fn validate(body: &[u8]) -> Result<(), Refusal> {
    // Reject duplicate, missing and unknown fields (including nested ones),
    // alternate array encodings of records and arbitrary version strings.
    // Preserve the actual reviewed order and whitespace, including a final LF.
    let d: Diagnostics<'_> = serde_json::from_slice(body).map_err(|_| Refusal::Invalid)?;
    if d.schema != 1
        || d.protocol != VERSION
        || d.client_version != env!("CARGO_PKG_VERSION")
        || serde_json::from_slice::<Value>(body).map_err(|_| Refusal::Invalid)? != json!(d)
    {
        return Err(Refusal::Invalid);
    }
    Ok(())
}
