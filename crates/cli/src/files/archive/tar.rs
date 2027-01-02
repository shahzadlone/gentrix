use super::{Encoding, Kind, MAX_ENTRIES, MAX_NAME, Member, Refusal};
use ::tar::{EntryType, Header};

const BLOCK: usize = 512;

// Use the crate's header views, not its streaming iterator: we need exact
// borrowed payloads, strict end markers and bounds before copying long names.
pub(super) fn list(mut input: &[u8]) -> Result<Vec<Member<'_>>, Refusal> {
    if !input.len().is_multiple_of(BLOCK) {
        return Err(Refusal::Unsupported);
    }
    let mut members = Vec::new();
    let mut next = Extensions::default();
    loop {
        let (block, data) = input
            .split_first_chunk::<BLOCK>()
            .ok_or(Refusal::Unsupported)?;
        if block == &[0; BLOCK] {
            if next.pending() || data.len() < BLOCK || data.iter().any(|&b| b != 0) {
                return Err(Refusal::Unsupported);
            }
            return Ok(members);
        }
        let header = Header::from_byte_slice(block);
        let size = checked_size(header)?;
        let padded = size
            .checked_next_multiple_of(BLOCK)
            .ok_or(Refusal::Unsupported)?;
        let (payload, rest) = data.split_at_checked(padded).ok_or(Refusal::Unsupported)?;
        let (encoded, padding) = payload.split_at(size);
        if padding.iter().any(|&b| b != 0) {
            return Err(Refusal::Unsupported);
        }
        input = rest;

        let ty = header.entry_type();
        let kind = match ty {
            EntryType::XGlobalHeader | EntryType::XHeader if !next.pending() => {
                next = pax(encoded, ty == EntryType::XGlobalHeader)?;
                continue;
            }
            EntryType::GNULongName | EntryType::GNULongLink if !next.pax => {
                let name = encoded.strip_suffix(&[0]).ok_or(Refusal::Unsupported)?;
                check_name(name)?;
                match ty {
                    EntryType::GNULongName if next.path.is_none() => next.path = Some(name),
                    EntryType::GNULongLink if !next.link => next.link = true,
                    _ => return Err(Refusal::Unsupported),
                }
                continue;
            }
            EntryType::Regular => Kind::File,
            EntryType::Directory if size == 0 => Kind::Directory,
            EntryType::Link | EntryType::Symlink if size == 0 => Kind::Link,
            EntryType::Char | EntryType::Block | EntryType::Fifo if size == 0 => Kind::Special,
            EntryType::Continuous => Kind::Special,
            _ => return Err(Refusal::Unsupported),
        };
        if members.len() == MAX_ENTRIES {
            return Err(Refusal::Exhausted);
        }
        // Don't index a layout on which the legacy and PAX sizes disagree.
        if next.size.is_some_and(|n| n != size as u64) || (next.link && !matches!(kind, Kind::Link))
        {
            return Err(Refusal::Unsupported);
        }
        let name = match next.path {
            Some(path) => path.to_vec(),
            None => {
                let path = header.path_bytes();
                check_name(&path)?;
                path.into_owned()
            }
        };
        members.push(Member {
            name,
            kind,
            size: size as u64,
            encoded,
            encoding: Encoding::Plain,
        });
        next = Extensions::default();
    }
}

fn checked_size(header: &Header) -> Result<usize, Refusal> {
    let raw = header.as_old();
    if let Some(ustar) = header.as_ustar() {
        check_padding(&ustar.prefix)?;
    } else if header.as_gnu().is_none() {
        return Err(Refusal::Unsupported);
    }
    check_padding(&raw.name)?;
    let bytes = header.as_bytes();
    // POSIX sums the entire block with eight spaces in the checksum field.
    let sum = bytes[..148]
        .iter()
        .chain(&bytes[156..])
        .fold(8 * u32::from(b' '), |sum, &b| sum + u32::from(b));
    if !octal_field(&raw.cksum) || header.cksum().ok() != Some(sum) {
        return Err(Refusal::Unsupported);
    }
    // The crate reads only the low 64 bits of a GNU base-256 size.
    if !raw.size.starts_with(&[0x80, 0, 0, 0]) && !octal_field(&raw.size) {
        return Err(Refusal::Unsupported);
    }
    let size = header.entry_size().map_err(|_| Refusal::Unsupported)?;
    usize::try_from(size).map_err(|_| Refusal::Unsupported)
}

fn octal_field(field: &[u8]) -> bool {
    let mut parts = field.splitn(2, |&b| b == 0);
    parts
        .next()
        .is_some_and(|s| s.iter().all(|b| matches!(b, b'0'..=b'7' | b' ')))
        && parts
            .next()
            .is_none_or(|s| s.iter().all(|&b| b == 0 || b == b' '))
}

fn check_padding(field: &[u8]) -> Result<(), Refusal> {
    if let Some(end) = field.iter().position(|&b| b == 0)
        && field[end..].iter().any(|&b| b != 0)
    {
        return Err(Refusal::Unsupported);
    }
    Ok(())
}

fn check_name(name: &[u8]) -> Result<(), Refusal> {
    if name.len() > MAX_NAME {
        return Err(Refusal::Exhausted);
    }
    if name.is_empty() || name.contains(&0) {
        return Err(Refusal::Unsupported);
    }
    Ok(())
}

#[derive(Default)]
struct Extensions<'a> {
    pax: bool,
    path: Option<&'a [u8]>,
    link: bool,
    size: Option<u64>,
}

impl Extensions<'_> {
    fn pending(&self) -> bool {
        self.pax || self.path.is_some() || self.link
    }
}

// Frame PAX records by byte count, not by newline: a path can contain newlines.
// Only accept global attributes that cannot change member identity or layout.
fn pax(mut data: &[u8], global: bool) -> Result<Extensions<'_>, Refusal> {
    if data.is_empty() {
        return Err(Refusal::Unsupported);
    }
    let mut fields = Extensions {
        pax: !global,
        ..Extensions::default()
    };
    while !data.is_empty() {
        let space = data
            .iter()
            .position(|&b| b == b' ')
            .ok_or(Refusal::Unsupported)?;
        let len = usize::try_from(decimal(&data[..space])?).map_err(|_| Refusal::Unsupported)?;
        let (record, rest) = data.split_at_checked(len).ok_or(Refusal::Unsupported)?;
        let pair = record
            .get(space + 1..)
            .and_then(|s| s.strip_suffix(b"\n"))
            .ok_or(Refusal::Unsupported)?;
        let mut parts = pair.splitn(2, |&b| b == b'=');
        let key = parts.next().ok_or(Refusal::Unsupported)?;
        let value = parts.next().ok_or(Refusal::Unsupported)?;
        match key {
            b"path" if !global && fields.path.is_none() => {
                check_name(value)?;
                fields.path = Some(value);
            }
            b"linkpath" if !global && !fields.link => {
                check_name(value)?;
                fields.link = true;
            }
            b"size" if !global && fields.size.is_none() => fields.size = Some(decimal(value)?),
            b"atime" | b"ctime" | b"mtime" | b"uid" | b"gid" | b"uname" | b"gname" | b"charset"
            | b"hdrcharset" | b"comment" => {}
            _ => return Err(Refusal::Unsupported), // Includes sparse extensions.
        }
        data = rest;
    }
    Ok(fields)
}

fn decimal(bytes: &[u8]) -> Result<u64, Refusal> {
    if !bytes.iter().all(u8::is_ascii_digit) {
        return Err(Refusal::Unsupported);
    }
    std::str::from_utf8(bytes)
        .ok()
        .and_then(|s| s.parse().ok())
        .ok_or(Refusal::Unsupported)
}
