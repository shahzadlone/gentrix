//! A single ZIP32 directory, with one contiguous local record per central entry.
//! Never search a member's bytes for a boundary, even with data descriptors.
use super::{Encoding, Kind, MAX_ENTRIES, MAX_NAME, Member, Refusal};
use Refusal::{Exhausted, Unsupported};

fn take<'a>(input: &mut &'a [u8], len: usize) -> Result<&'a [u8], Refusal> {
    let (bytes, rest) = input.split_at_checked(len).ok_or(Unsupported)?;
    *input = rest;
    Ok(bytes)
}

// Offsets below are within fixed headers, taken in full before reading fields.
fn word(header: &[u8], at: usize) -> u16 {
    u16::from_le_bytes([header[at], header[at + 1]])
}

fn dword(header: &[u8], at: usize) -> u32 {
    u32::from_le_bytes([header[at], header[at + 1], header[at + 2], header[at + 3]])
}

fn directory(input: &[u8]) -> Result<(&[u8], &[u8], usize), Refusal> {
    // An EOCD in the comment must not present a second apparent end record.
    let start = input.len().saturating_sub(22 + u16::MAX as usize);
    let mut ends = input[start..].windows(22).enumerate().filter(|(i, end)| {
        end.starts_with(b"PK\x05\x06") && start + i + 22 + word(end, 20) as usize == input.len()
    });
    let (i, end) = ends.next().ok_or(Unsupported)?;
    let count = word(end, 10);
    if ends.next().is_some() || dword(end, 4) != 0 || word(end, 8) != count || count == u16::MAX {
        return Err(Unsupported);
    }
    let (locals, central) = input[..start + i]
        .split_at_checked(dword(end, 16) as usize)
        .ok_or(Unsupported)?;
    if central.len() != dword(end, 12) as usize {
        return Err(Unsupported);
    }
    if count as usize > MAX_ENTRIES {
        return Err(Exhausted);
    }
    Ok((locals, central, count as usize))
}

fn metadata(mut extra: &[u8]) -> Result<(), Refusal> {
    // Opaque timestamps, Unix ownership and the JAR marker only. No ZIP64,
    // alternate paths, link targets, encryption or other format extensions.
    while !extra.is_empty() {
        let field = take(&mut extra, 4)?;
        match word(field, 0) {
            0x000a | 0x5455 | 0x5855 | 0x7855 | 0x7875 | 0xcafe => (),
            _ => return Err(Unsupported),
        }
        take(&mut extra, word(field, 2) as usize)?;
    }
    Ok(())
}

fn kind(name: &[u8], attrs: u32) -> Kind {
    // Honor Unix type bits even if the creator OS is missing or inconsistent.
    match attrs >> 28 {
        0xa => Kind::Link,
        4 => Kind::Directory,
        0 | 8 if attrs & 0x448 != 0 => Kind::Special, // DOS volume, device, reparse point
        0 | 8 if attrs & 0x10 != 0 || name.ends_with(b"/") => Kind::Directory,
        0 | 8 => Kind::File,
        _ => Kind::Special,
    }
}

fn local<'a>(
    input: &mut &'a [u8],
    entry: &[u8],
    name: &[u8],
) -> Result<(&'a [u8], &'a [u8]), Refusal> {
    let header = take(input, 30)?;
    let descriptor = word(entry, 8) & 8 != 0;
    let sizes = &entry[16..28]; // CRC, compressed size, uncompressed size
    if !header.starts_with(b"PK\x03\x04")
        || header[4..14] != entry[6..16] // version, flags, method, timestamp
        || (&header[14..26] != sizes && !(descriptor && header[14..26] == [0; 12]))
        || word(header, 26) as usize != name.len()
        || take(input, name.len())? != name
    {
        return Err(Unsupported);
    }
    let extra = take(input, word(header, 28) as usize)?;
    let encoded = take(input, dword(entry, 20) as usize)?;
    if descriptor {
        *input = input
            .strip_prefix(sizes)
            .or_else(|| input.strip_prefix(b"PK\x07\x08")?.strip_prefix(sizes))
            .ok_or(Unsupported)?;
    }
    Ok((encoded, extra))
}

pub(super) fn list(input: &[u8]) -> Result<Vec<Member<'_>>, Refusal> {
    let (locals, mut central, count) = directory(input)?;
    let mut members = Vec::new();
    let mut spans = Vec::new();
    for _ in 0..count {
        let entry = take(&mut central, 46)?;
        if !entry.starts_with(b"PK\x01\x02")
            || !(10..=20).contains(&word(entry, 6))
            || word(entry, 34) != 0
        {
            return Err(Unsupported);
        }
        let flags = word(entry, 8);
        let crc = dword(entry, 16);
        let size = dword(entry, 24);
        // UTF-8 hint, data descriptor and (only on deflate) compression level.
        let encoding = match word(entry, 10) {
            0 if flags & !0x0808 == 0 && dword(entry, 20) == size => Encoding::Stored(crc),
            8 if flags & !0x080e == 0 => Encoding::Deflated(crc),
            _ => return Err(Unsupported),
        };
        if size == u32::MAX {
            return Err(Unsupported);
        }
        let len = word(entry, 28) as usize;
        if len > MAX_NAME {
            return Err(Exhausted);
        }
        let name = take(&mut central, len)?;
        if name.is_empty() || name.contains(&0) {
            return Err(Unsupported);
        }
        metadata(take(&mut central, word(entry, 30) as usize)?)?;
        take(&mut central, word(entry, 32) as usize)?; // comment
        let start = dword(entry, 42) as usize;
        let mut remaining = locals.get(start..).ok_or(Unsupported)?;
        let (encoded, extra) = local(&mut remaining, entry, name)?;
        spans.push((start, locals.len() - remaining.len(), extra));
        members.push(Member {
            name: name.to_vec(),
            kind: kind(name, dword(entry, 38)),
            size: u64::from(size),
            encoded,
            encoding,
        });
    }
    if !central.is_empty() {
        return Err(Unsupported);
    }
    // Keep central order for ordinals. Require exact coverage in physical order
    // and only walk variable-length local metadata once its span is disjoint.
    spans.sort_unstable_by_key(|span| span.0);
    let mut next = 0;
    for (start, end, extra) in spans {
        if start != next {
            return Err(Unsupported);
        }
        metadata(extra)?;
        next = end;
    }
    if next != locals.len() {
        return Err(Unsupported);
    }
    Ok(members)
}
