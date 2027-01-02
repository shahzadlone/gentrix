//! Directory names are evidence, never filesystem paths. Only a one-based
//! ordinal in a verified version can address a payload, including duplicates.
mod tar;
mod zip;

use super::{Engine, Name, Refusal, Revision, STANDARD, Serialize};
use flate2::{Decompress, FlushDecompress, Status, bufread::GzDecoder};
use std::{borrow::Cow, io::Read};

const MAX_ENTRIES: usize = 512;
const MAX_NAME: usize = 1024;
const MAX_NAMES: usize = 128 << 10;
const MAX_TAR: u64 = 8 << 20;
const MAX_NESTED: u64 = 2 << 20;
const MAX_PREVIEW: u64 = 64 << 10;

#[derive(Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
enum Kind {
    File,
    Directory,
    Link,
    Special,
    Unsafe,
}

enum Encoding {
    Plain,
    Stored(u32),
    Deflated(u32),
}

struct Member<'a> {
    name: Vec<u8>,
    kind: Kind,
    size: u64,
    encoded: &'a [u8],
    encoding: Encoding,
}

#[derive(Serialize)]
struct Entry {
    name: Name,
    kind: Kind,
    size: Revision,
}

#[derive(Serialize)]
#[serde(untagged)]
enum Evidence {
    Directory {
        kind: &'static str,
        entries: Vec<Entry>,
    },
    Bytes {
        size: Revision,
        bytes: String,
    },
}

#[derive(Serialize)]
pub(super) struct ResultView<'a> {
    route: &'a [usize],
    #[serde(flatten)]
    evidence: Evidence,
}

impl Member<'_> {
    fn classification(&self) -> Kind {
        let name = &self.name;
        if name.starts_with(b"/")
            || name.contains(&b'\\')
            || (name[0].is_ascii_alphabetic() && name.get(1) == Some(&b':'))
            || name.split(|&c| c == b'/').any(|part| part == b"..")
        {
            Kind::Unsafe
        } else {
            self.kind
        }
    }

    fn read(&self, limit: u64) -> Result<Cow<'_, [u8]>, Refusal> {
        if self.classification() != Kind::File {
            return Err(Refusal::Denied);
        }
        if self.size > limit {
            return Err(Refusal::Exhausted);
        }
        let (bytes, crc) = match self.encoding {
            Encoding::Plain => return Ok(Cow::Borrowed(self.encoded)),
            Encoding::Stored(crc) => (Cow::Borrowed(self.encoded), crc),
            Encoding::Deflated(crc) => {
                // One extra byte detects overrun even at the exact preview limit.
                let mut bytes = vec![0; self.size as usize + 1];
                let mut stream = Decompress::new(false);
                let status = stream
                    .decompress(self.encoded, &mut bytes, FlushDecompress::Finish)
                    .map_err(|_| Refusal::Unsupported)?;
                if status != Status::StreamEnd
                    || stream.total_in() != self.encoded.len() as u64
                    || stream.total_out() != self.size
                {
                    return Err(Refusal::Unsupported);
                }
                bytes.pop();
                (Cow::Owned(bytes), crc)
            }
        };
        if bytes.len() as u64 != self.size || crc32fast::hash(&bytes) != crc {
            return Err(Refusal::Unsupported);
        }
        Ok(bytes)
    }
}

fn tar_stream(input: &[u8]) -> Result<Vec<u8>, Refusal> {
    let mut reader = GzDecoder::new(input);
    let mut data = Vec::new();
    reader
        .by_ref()
        .take(MAX_TAR + 1)
        .read_to_end(&mut data)
        .map_err(|_| Refusal::Unsupported)?;
    if data.len() as u64 > MAX_TAR {
        return Err(Refusal::Exhausted);
    }
    if !reader.into_inner().is_empty() {
        return Err(Refusal::Unsupported);
    }
    Ok(data)
}

fn inspect(input: &[u8], route: &[usize], preview: bool) -> Result<Evidence, Refusal> {
    let stream;
    let (kind, members) = if input.starts_with(b"PK\x03\x04") || input.starts_with(b"PK\x05\x06") {
        ("zip", zip::list(input)?)
    } else if input.starts_with(b"\x1f\x8b") {
        stream = tar_stream(input)?;
        ("tar.gz", tar::list(&stream)?)
    } else {
        ("tar", tar::list(input)?)
    };
    if members.iter().map(|m| m.name.len()).sum::<usize>() > MAX_NAMES {
        return Err(Refusal::Exhausted);
    }
    let Some((&index, rest)) = route.split_first() else {
        let entries = members
            .into_iter()
            .map(|m| Entry {
                kind: m.classification(),
                name: Name {
                    display: Name::display(&m.name),
                    bytes: STANDARD.encode(m.name),
                },
                size: Revision(m.size),
            })
            .collect();
        return Ok(Evidence::Directory { kind, entries });
    };
    let selected = members.get(index - 1).ok_or(Refusal::Missing)?;
    if preview && rest.is_empty() {
        return Ok(Evidence::Bytes {
            size: Revision(selected.size),
            bytes: STANDARD.encode(selected.read(MAX_PREVIEW)?),
        });
    }
    inspect(&selected.read(MAX_NESTED)?, rest, preview)
}

pub(super) fn read<'a>(
    input: &[u8],
    route: &'a [usize],
    preview: bool,
) -> Result<ResultView<'a>, Refusal> {
    Ok(ResultView {
        route,
        evidence: inspect(input, route, preview)?,
    })
}
