//! Keeper-owned, ordered libghostty-vt parser. Captures read the live active
//! grid, never a replay, a formatter over scrollback, or a second responder.

mod native;

use native::Line;
use std::{io, ops::Range};

const MAX_CAPTURE_BYTES: usize = 1024 * 1024;

/// Zero-based position on the active screen, even when the cursor is hidden.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Cursor {
    pub x: u16,
    pub y: u16,
    pub visible: bool,
    pub pending_wrap: bool,
}

/// Input encodings, active screen and DECSCUSR shape at one parser cut.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Modes {
    pub application_cursor: bool,
    pub bracketed_paste: bool,
    pub alternate: bool,
    /// 0 block, 1 bar, 2 underline.
    pub cursor_shape: u8,
}

/// Routing state at the parser, not an inference from displayed text.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct MouseMode {
    /// Off, X10, normal, button motion or all motion.
    pub tracking: u8,
    /// X10, UTF-8, SGR, URxvt or SGR pixels.
    pub format: u8,
    pub alternate: bool,
}

#[derive(Debug, Clone, Copy)]
pub struct Mouse {
    pub action: u8,
    pub button: u8,
    pub mods: u8,
    pub col: u16,
    pub row: u16,
    /// Position inside the cell, in 1/256ths.
    pub x: u8,
    pub y: u8,
}

/// One displayed cluster. `bytes` indexes the owning row's UTF-8 text.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Cell {
    pub column: u16,
    pub width: u8,
    pub bytes: Range<usize>,
}

/// Owned physical row. Text includes blank columns, but not the padding at a
/// wide glyph's wrap boundary. Only occupied cells have a cluster entry.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Row {
    pub text: String,
    pub cells: Vec<Cell>,
    pub wrapped: bool,
}

/// A non-default style span. Offsets count UTF-16 code units in the row,
/// not cells. Colors are 0xRRGGBB; None leaves the display default in use.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct StyleRun {
    pub start: u32,
    pub len: u32,
    pub fg: Option<u32>,
    pub bg: Option<u32>,
    /// Bits 0..=6: bold, italic, underline, strike, faint, inverse, invisible.
    pub flags: u16,
}

/// A physical row for display, with no trailing unstyled padding beyond
/// the cursor. A visible cursor is anchored at its cluster's start.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StyledRow {
    pub text: String,
    pub wrapped: bool,
    pub runs: Vec<StyleRun>,
    /// Only clusters other than one column and one UTF-16 unit:
    /// (starting column, occupied columns, UTF-16 units).
    pub spans: Vec<(u16, u8, u32)>,
    pub cursor_utf16: Option<u32>,
}

pub struct Terminal {
    vt: native::Terminal,
    cell_pixels: (u16, u16),
    reset_gap: bool,
}

fn validate_size(cols: u16, rows: u16) -> io::Result<()> {
    if !(1..=512).contains(&cols)
        || !(1..=256).contains(&rows)
        || u32::from(cols) * u32::from(rows) > 48_000
    {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "terminal requires 1..=512 columns, 1..=256 rows and at most 48000 cells",
        ));
    }
    Ok(())
}

impl Terminal {
    pub fn new(cols: u16, rows: u16) -> io::Result<Self> {
        Self::with_cell_pixels(cols, rows, None)
    }

    /// Explicit cell metrics remain fixed when the grid reflows. With no
    /// display metrics, report unknown pixels instead of a fictitious font.
    pub fn with_cell_pixels(cols: u16, rows: u16, pixels: Option<(u16, u16)>) -> io::Result<Self> {
        validate_size(cols, rows)?;
        if matches!(pixels, Some((0, _) | (_, 0))) {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        let mut vt = native::Terminal::new(cols, rows)?;
        let cell_pixels = pixels.unwrap_or_default();
        if pixels.is_some() {
            vt.resize(cols, rows, cell_pixels)?;
        }
        Ok(Self {
            vt,
            cell_pixels,
            reset_gap: false,
        })
    }

    /// Process one arbitrary PTY fragment. A reply error is reported *after*
    /// parsing the fragment: never retry it or replay a previous successful cut.
    pub fn feed(&mut self, bytes: &[u8]) -> io::Result<()> {
        self.vt.feed(bytes)
    }

    /// Insert only at a complete parser boundary, never inside a guest's
    /// UTF-8 or escape sequence. These display controls produce no replies.
    fn erase_primary(&mut self, control: &[u8]) -> io::Result<()> {
        if self.modes()?.alternate {
            return Err(io::ErrorKind::Unsupported.into());
        }
        if !self.vt.ground()? || self.synchronized()? {
            return Err(io::ErrorKind::WouldBlock.into());
        }
        self.vt.feed(control)
    }

    /// Kitty ED 22 scrolls the active contents into bounded history. No
    /// prompt inference, line editing, synthetic PTY input or redraw request.
    pub fn clear_view(&mut self) -> io::Result<()> {
        self.erase_primary(b"\x1b[22J\x1b[H")
    }

    /// Erase whole rows strictly above a verified OSC 133 prompt. CUP
    /// uses physical coordinates only with origin mode off. Don't save and
    /// restore via DECSC: that would overwrite the program's saved cursor.
    pub fn clear_above_prompt(&mut self) -> io::Result<()> {
        let cursor = self.cursor()?;
        if !cursor.visible || cursor.pending_wrap {
            return Err(io::ErrorKind::Unsupported.into());
        }
        let start = self.vt.prompt_start(cursor)?;
        let (cols, _) = self.vt.size()?;
        let control = format!(
            "\x1b[{start};{cols}H\x1b[1J\x1b[{};{}H",
            cursor.y + 1,
            cursor.x + 1
        );
        self.erase_primary(control.as_bytes())?;
        self.vt.forget_command();
        Ok(())
    }

    pub fn purge_history(&mut self) -> io::Result<()> {
        self.erase_primary(b"\x1b[3J")
    }

    /// A screen reset alone does not abandon a partial OSC/UTF-8 sequence.
    /// Prepare fresh parser state before discarding anything, keeping the
    /// PTY, cell metrics and original history discontinuity distinct.
    pub fn reset(&mut self) -> io::Result<()> {
        let (cols, rows) = self.vt.size()?;
        let pixels = (self.cell_pixels != (0, 0)).then_some(self.cell_pixels);
        let mut fresh = Self::with_cell_pixels(cols, rows, pixels)?;
        fresh.reset_gap = true;
        *self = fresh;
        Ok(())
    }

    /// Encode against the live parser, including during synchronized output.
    /// Returns a complete prefix and whether the application wants releases.
    pub fn key<'a>(
        &mut self,
        code: u16,
        action: u8,
        mods: u8,
        text: &str,
        out: &'a mut [u8],
    ) -> io::Result<(&'a [u8], bool)> {
        let (written, release) = self.vt.key(code, action, mods, text, out)?;
        Ok((&out[..written], release))
    }

    pub fn mouse_mode(&self) -> io::Result<MouseMode> {
        self.vt.mouse_mode()
    }

    pub fn mouse(&mut self, event: Mouse, out: &mut [u8]) -> io::Result<usize> {
        self.vt.mouse(event, self.cell_pixels, out)
    }

    /// Drain the ordered answer bytes from both writes and resizes.
    pub fn take_replies(&mut self) -> Vec<u8> {
        self.vt.take_replies()
    }

    /// Mode 2048 can emit a size reply even for an unchanged grid.
    pub fn resize(&mut self, cols: u16, rows: u16) -> io::Result<()> {
        validate_size(cols, rows)?;
        self.vt.resize(cols, rows, self.cell_pixels)
    }

    pub fn cursor(&self) -> io::Result<Cursor> {
        self.vt.cursor()
    }

    /// Untrusted OSC 0/2 text, not an executable name or task identity.
    pub fn title(&self) -> Option<&str> {
        self.vt.title().map(str::trim).filter(|s| !s.is_empty())
    }

    pub fn modes(&self) -> io::Result<Modes> {
        self.vt.modes()
    }

    /// Whether DEC mode 2026 is holding presentation. Parsing and query
    /// replies continue during a hold; grid reads still see the live state.
    pub fn synchronized(&self) -> io::Result<bool> {
        self.vt.synchronized()
    }

    /// Physical rows retained before the active grid, zero on the alternate
    /// screen. Ghostty prunes whole pages against 8 MiB and 10,000-row targets.
    pub fn history_len(&self) -> io::Result<usize> {
        self.vt.history_len()
    }

    /// True once the primary screen's original grid anchor has been discarded,
    /// even while the alternate screen is active. This signals a break in
    /// continuity, not an eviction count: clearing history or resetting the
    /// terminal can also invalidate the anchor.
    pub fn history_lost(&self) -> bool {
        self.reset_gap || self.vt.history_lost()
    }

    /// Displayed cells between the latest completed OSC 133 B/C/D marks.
    /// Never consult the shell's optional command string or join separate
    /// submissions. Refuse an incomplete, overwritten or oversized interval.
    pub fn marked(&self, output: bool) -> io::Result<Vec<(String, bool)>> {
        if self.modes()?.alternate {
            return Err(io::ErrorKind::Unsupported.into());
        }
        let ((top, left), (bottom, right)) = self.vt.marked(output)?;
        if (top, left) >= (bottom, right) {
            return Err(io::ErrorKind::NotFound.into());
        }
        let (cols, _) = self.vt.size()?;
        if bottom - top >= 512 || (bottom - top + 1) * u32::from(cols) > 128 * 1024 {
            return Err(io::ErrorKind::FileTooLarge.into());
        }
        let mut rows = Vec::with_capacity((bottom - top + 1) as usize);
        let mut remaining = 64 * 1024;
        let mut scratch = native::Cluster::default();
        for y in top..=bottom {
            let start = if y == top { left } else { 0 };
            let line = Line::Marked {
                row: y,
                start,
                output,
            };
            let stop = if y == bottom { right } else { cols };
            let mut text = String::new();
            let mut keep = 0;
            let mut wrapped = false;
            for x in start..stop {
                let (width, scalars) = self.vt.cell(x, line, &mut wrapped, &mut scratch)?;
                if width == 0 {
                    if x == start {
                        return Err(io::ErrorKind::NotFound.into());
                    }
                    continue;
                }
                if x + u16::from(width) > stop {
                    return Err(io::ErrorKind::NotFound.into());
                }
                if scalars.is_empty() {
                    text.push(' ');
                } else {
                    for &scalar in scalars {
                        text.push(char::from_u32(scalar).ok_or(io::ErrorKind::InvalidData)?);
                    }
                    keep = text.len();
                }
                if text.len() > remaining {
                    return Err(io::ErrorKind::FileTooLarge.into());
                }
            }
            wrapped &= y != bottom;
            if !wrapped {
                text.truncate(keep);
            }
            remaining -= text.len();
            rows.push((text, wrapped));
        }
        Ok(rows)
    }

    /// Read a retained physical row, oldest first. Indices are valid only
    /// until the next feed or resize; the returned row is owned.
    pub fn history_row(&self, index: usize) -> io::Result<Row> {
        if index >= self.history_len()? {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        let y = u32::try_from(index).map_err(|_| io::ErrorKind::InvalidInput)?;
        self.read_row(Line::History(y), self.vt.size()?.0)
    }

    fn row_cols(&self, y: u16) -> io::Result<u16> {
        let (cols, rows) = self.vt.size()?;
        if y >= rows {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "row outside grid",
            ));
        }
        Ok(cols)
    }

    pub fn row(&self, y: u16) -> io::Result<Row> {
        self.read_row(Line::Active(y), self.row_cols(y)?)
    }

    /// Read the live active row with palette colors resolved at this cut.
    /// Retain blank columns before the visible cursor and all styled blanks.
    pub fn styled_row(&self, y: u16) -> io::Result<StyledRow> {
        let cols = self.row_cols(y)?;
        let cursor = self.cursor()?;
        let (mut render, wrapped) = self.vt.render_row(y)?;
        let mut text = String::with_capacity(cols.into());
        let mut runs: Vec<StyleRun> = Vec::new();
        let mut spans = Vec::new();
        let mut scratch = native::Cluster::default();
        let mut cursor_utf16 = None;
        let mut utf16 = 0;
        let mut keep = 0;
        for column in 0..cols {
            let (width, scalars, paint) = render.cell(column, &mut scratch)?;
            if cursor.visible
                && cursor.y == y
                && cursor_utf16.is_none()
                && (cursor.x == column || (width == 2 && cursor.x == column + 1))
            {
                cursor_utf16 = Some(utf16);
                keep = text.len();
            }
            if width == 0 {
                continue;
            }

            let start = utf16;
            if scalars.is_empty() {
                text.push(' ');
                utf16 += 1;
            } else {
                for &scalar in scalars {
                    let ch = char::from_u32(scalar).ok_or(io::ErrorKind::InvalidData)?;
                    text.push(ch);
                    utf16 += ch.len_utf16() as u32;
                }
            }
            if text.len() > MAX_CAPTURE_BYTES {
                return Err(io::ErrorKind::FileTooLarge.into());
            }
            if width != 1 || utf16 - start != 1 {
                spans.push((column, width, utf16 - start));
            }
            if paint.fg.is_none() && paint.bg.is_none() && paint.flags == 0 {
                if !scalars.is_empty() && scalars != [32] {
                    keep = text.len();
                }
                continue;
            }

            keep = text.len();
            if let Some(last) = runs.last_mut()
                && last.start + last.len == start
                && last.fg == paint.fg
                && last.bg == paint.bg
                && last.flags == paint.flags
            {
                last.len += utf16 - start;
            } else {
                runs.push(StyleRun {
                    start,
                    len: utf16 - start,
                    fg: paint.fg,
                    bg: paint.bg,
                    flags: paint.flags,
                });
            }
        }
        // The next physical row continues this text. Even unstyled trailing
        // blanks occupy columns inside that logical line.
        if !wrapped {
            text.truncate(keep);
        }
        Ok(StyledRow {
            text,
            wrapped,
            runs,
            spans,
            cursor_utf16,
        })
    }

    fn read_row(&self, line: Line, cols: u16) -> io::Result<Row> {
        let mut text = String::with_capacity(cols.into());
        let mut cells = Vec::new();
        let wrapped = self.append_row(line, cols, &mut text, |cell| cells.push(cell))?;
        Ok(Row {
            text,
            cells,
            wrapped,
        })
    }

    /// All visible physical rows separated by LF. Trim only trailing ASCII
    /// spaces on each row, preserving empty rows and interior column gaps.
    pub fn capture(&mut self) -> io::Result<String> {
        self.projection().map(|(text, _, _)| text)
    }

    /// Return both cursor coordinate systems from the same parser cut. Anchor
    /// at a cluster boundary; blank columns beyond trimmed text still count.
    pub fn projection(&self) -> io::Result<(String, Cursor, Option<u32>)> {
        let cursor = self.cursor()?;
        let (cols, rows) = self.vt.size()?;
        let mut text = String::with_capacity(usize::from(cols) * usize::from(rows));
        let mut utf16 = None;
        for y in 0..rows {
            if y != 0 {
                text.push('\n');
            }
            if cursor.visible && y == cursor.y {
                let start = text.len();
                let (mut end, mut blanks) = (start, cursor.x);
                self.append_row(Line::Active(y), cols, &mut text, |cell| {
                    if cell.column <= cursor.x {
                        if cursor.x < cell.column + u16::from(cell.width) {
                            end = cell.bytes.start;
                            blanks = 0;
                        } else {
                            end = cell.bytes.end;
                            blanks = cursor.x - cell.column - u16::from(cell.width);
                        }
                    }
                })?;
                utf16 = Some(text[start..end].encode_utf16().count() as u32 + u32::from(blanks));
            } else {
                self.append_row(Line::Active(y), cols, &mut text, |_| {})?;
            }
            text.truncate(text.trim_end_matches(' ').len());
        }
        Ok((text, cursor, utf16))
    }

    fn append_row(
        &self,
        line: Line,
        cols: u16,
        text: &mut String,
        mut record: impl FnMut(Cell),
    ) -> io::Result<bool> {
        let mut wrapped = false;
        let mut scratch = native::Cluster::default();
        for column in 0..cols {
            let (width, scalars) = self.vt.cell(column, line, &mut wrapped, &mut scratch)?;
            if width == 0 {
                continue;
            }
            if scalars.is_empty() {
                text.push(' ');
            } else {
                let start = text.len();
                for &scalar in scalars {
                    text.push(char::from_u32(scalar).ok_or(io::ErrorKind::InvalidData)?);
                }
                record(Cell {
                    column,
                    width,
                    bytes: start..text.len(),
                });
            }
            if text.len() > MAX_CAPTURE_BYTES {
                return Err(io::ErrorKind::FileTooLarge.into());
            }
        }
        Ok(wrapped)
    }
}

#[cfg(test)]
mod tests;
