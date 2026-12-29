//! `viewport.v1`: one metadata response, then exactly `lengths.len()` binary
//! rows, followed by any negotiated raster sources. Lengths include the
//! row header. All binary integers are big endian.
use super::*;
use std::sync::Arc;

pub const ROW_MAX: usize = 256 << 10;
pub const VIEW_MAX: usize = 2 << 20;
pub const DEFAULT_COLOR: u32 = u32::MAX;
const HEADER: usize = 9;
const RUN: usize = 18;
const SPAN: usize = 7;

/// Sparse exceptions to one UTF-16 unit per terminal column. The keeper's
/// parser, not a client's font metrics, defines the cluster boundaries.
#[repr(C)]
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
pub struct CellSpan(pub u16, pub u8, pub u32);

pub fn validate_spans(text: &str, cols: u16, spans: &[CellSpan]) -> Result<(), Refusal> {
    let mut units = text.encode_utf16();
    let mut column = 0;
    for &CellSpan(start, width, len) in spans {
        if !(1..=2).contains(&width)
            || len == 0
            || (width == 1 && len == 1)
            || start < column
            || start >= cols
            || u16::from(width) > cols - start
        {
            return Err(Refusal::Invalid);
        }
        for _ in column..start {
            if units.next().is_none_or(|u| (0xd800..=0xdfff).contains(&u)) {
                return Err(Refusal::Invalid);
            }
        }
        if units
            .nth(len as usize - 1)
            .is_none_or(|u| (0xd800..=0xdbff).contains(&u))
        {
            return Err(Refusal::Invalid);
        }
        column = start + u16::from(width);
    }
    for unit in units {
        if column == cols || (0xd800..=0xdfff).contains(&unit) {
            return Err(Refusal::Invalid);
        }
        column += 1;
    }
    Ok(())
}

record!(DisplayModes {
    application_cursor: bool,
    bracketed_paste: bool,
    alternate: bool,
    cursor_shape: u8,
});
record!(MouseRoute {
    epoch: Revision,
    tracking: u8,
    pixels: bool,
});
record!(Caret {
    column: u16,
    row: u16,
    utf16: u32
});

// OSC 8 destinations can be private. They are not part of row packets,
// titles, events, or captures. History uses negative active-grid offsets.
record!(LinkCell {
    target: Target,
    frame: Revision,
    row: i32,
    column: u16
});

pub const LINK_MAX: usize = 2048;

/// An inert ASCII URI for inspection, not approval to use a handler. Keep
/// encoded octets literal; never decode controls or reorder display text.
pub fn inspectable_uri(uri: &str) -> bool {
    uri.len() <= LINK_MAX
        && uri.bytes().all(|b| b.is_ascii_graphic())
        && uri.split_once(':').is_some_and(|(scheme, rest)| {
            !rest.is_empty()
                && scheme.starts_with(|c: char| c.is_ascii_alphabetic())
                && scheme
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'+' | b'-' | b'.'))
        })
}

/// Treat titles as untrusted one-line display text. In particular, never
/// let a guest reverse or isolate the adjacent trusted tab identifier.
pub fn valid_title(text: &str) -> bool {
    !text.is_empty()
        && text.len() <= 256
        && text.trim() == text
        && !text.chars().any(|ch| {
            ch.is_control()
                || matches!(ch,
            '\u{061c}' | '\u{200e}' | '\u{200f}' | '\u{2028}'..='\u{202e}' |
            '\u{2066}'..='\u{206f}' | '\u{feff}')
        })
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Viewport {
    pub target: Target,
    /// None replaces the entire viewport, including after an invalidated base.
    pub base: Option<Revision>,
    pub frame: Revision,
    pub parsed: Revision,
    pub geometry: Revision,
    pub size: Size,
    pub modes: DisplayModes,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub title: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub mouse: Option<MouseRoute>,
    /// Positive observation of canonical PTY echo at this cut, not an input grant.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub canonical_echo: bool,
    /// Absent means clear, not unchanged. Reuse requires an exact base.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub images: Option<ImageUpdate>,
    pub cursor: Option<Caret>,
    pub finished: bool,
    /// `viewport.cells` appends packed sparse spans after each row's paints.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub mapped: bool,
    pub lengths: Vec<u32>,
    #[serde(skip)]
    pub packets: Vec<Arc<Vec<u8>>>,
}

impl Viewport {
    /// Legacy clients receive only the original row prefix. Do not copy the
    /// shared cut or remove cell boundaries from any other reader's view.
    pub fn omit_spans(&mut self) -> Result<(), Refusal> {
        if self.mapped {
            for (length, packet) in self.lengths.iter_mut().zip(&self.packets) {
                let n = prefix(packet)?;
                *length = n as u32;
            }
            self.mapped = false;
        }
        Ok(())
    }

    /// Check the complete budget before allocating any binary body.
    pub fn validate(&self) -> Result<(), Refusal> {
        self.size.validate()?;
        match &self.images {
            Some(ImageUpdate::Reuse) if self.base.is_none() => return Err(Refusal::Invalid),
            Some(ImageUpdate::Draw(scene)) => {
                scene.validate()?;
            }
            _ => (),
        }
        let rows = usize::from(self.size.rows);
        if self.lengths.len() > rows
            || (self.base.is_none() && self.lengths.len() != rows)
            || self.base.is_some_and(|b| b > self.frame)
            || self.modes.cursor_shape > 2
            || self.title.as_deref().is_some_and(|s| !valid_title(s))
            || self
                .mouse
                .is_some_and(|m| m.epoch.0 == 0 || !(1..=4).contains(&m.tracking))
            || self
                .cursor
                .is_some_and(|c| c.row >= self.size.rows || c.column >= self.size.cols)
        {
            return Err(Refusal::Invalid);
        }
        let mut bytes = 0;
        for &n in &self.lengths {
            if !(HEADER..=ROW_MAX).contains(&(n as usize)) {
                return Err(Refusal::Invalid);
            }
            bytes += n as usize;
            if bytes > VIEW_MAX {
                return Err(Refusal::Exhausted);
            }
        }
        Ok(())
    }
}

/// Style ranges index UTF-16 code units, not byte or cell positions. The
/// native client borrows this in-memory representation, not the wire layout.
#[repr(C)]
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(from = "PaintRecord", into = "PaintRecord")]
pub struct Paint {
    pub start: u32,
    pub len: u32,
    pub fg: u32,
    pub bg: u32,
    pub flags: u16,
}

// Compact on the control channel; viewport packets keep their binary layout.
type PaintRecord = (u32, u32, u32, u32, u16);

impl From<PaintRecord> for Paint {
    fn from((start, len, fg, bg, flags): PaintRecord) -> Self {
        Self {
            start,
            len,
            fg,
            bg,
            flags,
        }
    }
}

impl From<Paint> for PaintRecord {
    fn from(paint: Paint) -> Self {
        (paint.start, paint.len, paint.fg, paint.bg, paint.flags)
    }
}

pub fn validate_paints(text: &str, runs: &[Paint]) -> Result<(), Refusal> {
    if runs.len() > 512 {
        return Err(Refusal::Invalid);
    }
    let mut units = text.encode_utf16();
    let mut end = 0;
    for run in runs {
        if run.start < end
            || run.len == 0
            || run.flags & !127 != 0
            || [run.fg, run.bg]
                .into_iter()
                .any(|c| c != DEFAULT_COLOR && c > 0xffffff)
        {
            return Err(Refusal::Invalid);
        }
        for width in [run.start - end, run.len] {
            if width > 0
                && units
                    .nth(width as usize - 1)
                    .is_none_or(|u| (0xd800..=0xdbff).contains(&u))
            {
                return Err(Refusal::Invalid);
            }
        }
        end = run.start.checked_add(run.len).ok_or(Refusal::Invalid)?;
    }
    Ok(())
}

fn prefix(packet: &[u8]) -> Result<usize, Refusal> {
    if !(HEADER..=ROW_MAX).contains(&packet.len()) {
        return Err(Refusal::Invalid);
    }
    let len = u32::from_be_bytes(packet[3..7].try_into().unwrap()) as usize;
    let count = u16::from_be_bytes(packet[7..9].try_into().unwrap());
    if len > ROW_MAX || HEADER + len + usize::from(count) * RUN > packet.len() {
        return Err(Refusal::Invalid);
    }
    Ok(HEADER + len + usize::from(count) * RUN)
}

pub fn encode_row(
    y: u16,
    wrapped: bool,
    text: &str,
    runs: impl ExactSizeIterator<Item = Paint>,
    spans: impl ExactSizeIterator<Item = CellSpan>,
) -> Result<Vec<u8>, Refusal> {
    if runs.len() > 512 || spans.len() > 512 || text.len() > ROW_MAX {
        return Err(Refusal::Exhausted);
    }
    let size = HEADER + text.len() + RUN * runs.len() + SPAN * spans.len();
    if size > ROW_MAX {
        return Err(Refusal::Exhausted);
    }
    let mut out = Vec::with_capacity(size);
    out.extend(y.to_be_bytes());
    out.push(u8::from(wrapped));
    out.extend((text.len() as u32).to_be_bytes());
    out.extend((runs.len() as u16).to_be_bytes());
    out.extend_from_slice(text.as_bytes());
    for run in runs {
        for field in [run.start, run.len, run.fg, run.bg] {
            out.extend(field.to_be_bytes());
        }
        out.extend(run.flags.to_be_bytes());
    }
    for CellSpan(column, width, len) in spans {
        out.extend(column.to_be_bytes());
        out.push(width);
        out.extend(len.to_be_bytes());
    }
    Ok(out)
}

#[derive(Debug)]
pub struct DisplayRow {
    pub changed: Revision,
    pub wrapped: bool,
    pub text: String,
    pub runs: Vec<Paint>,
    pub spans: Option<Vec<CellSpan>>,
}

pub fn decode_row(
    packet: &[u8],
    size: Size,
    changed: Revision,
    mapped: bool,
) -> Result<(u16, DisplayRow), Refusal> {
    let end_of_styles = prefix(packet)?;
    let packed = &packet[end_of_styles..];
    let y = u16::from_be_bytes(packet[..2].try_into().unwrap());
    let len = u32::from_be_bytes(packet[3..7].try_into().unwrap()) as usize;
    let count = u16::from_be_bytes(packet[7..9].try_into().unwrap());
    if y >= size.rows
        || packet[2] > 1
        || count > size.cols
        || (!mapped && !packed.is_empty())
        || !packed.len().is_multiple_of(SPAN)
        || packed.len() / SPAN > usize::from(size.cols)
    {
        return Err(Refusal::Invalid);
    }
    let text = str::from_utf8(&packet[HEADER..HEADER + len]).map_err(|_| Refusal::Invalid)?;
    if text.contains(['\r', '\n', '\0']) {
        return Err(Refusal::Invalid);
    }
    let mut runs = Vec::with_capacity(count.into());
    for chunk in packet[HEADER + len..end_of_styles].as_chunks::<RUN>().0 {
        let u32_at = |i: usize| u32::from_be_bytes(chunk[i..i + 4].try_into().unwrap());
        let run = Paint {
            start: u32_at(0),
            len: u32_at(4),
            fg: u32_at(8),
            bg: u32_at(12),
            flags: u16::from_be_bytes(chunk[16..].try_into().unwrap()),
        };
        runs.push(run);
    }
    validate_paints(text, &runs)?;
    let spans = if mapped {
        let spans: Vec<_> = packed
            .as_chunks::<SPAN>()
            .0
            .iter()
            .map(|chunk| {
                CellSpan(
                    u16::from_be_bytes([chunk[0], chunk[1]]),
                    chunk[2],
                    u32::from_be_bytes(chunk[3..].try_into().unwrap()),
                )
            })
            .collect();
        validate_spans(text, size.cols, &spans)?;
        Some(spans)
    } else {
        None
    };
    Ok((
        y,
        DisplayRow {
            changed,
            wrapped: packet[2] != 0,
            text: text.into(),
            runs,
            spans,
        },
    ))
}
