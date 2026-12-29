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

pub struct Terminal {
    vt: native::Terminal,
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
        validate_size(cols, rows)?;
        Ok(Self {
            vt: native::Terminal::new(cols, rows)?,
        })
    }

    /// Process one arbitrary PTY fragment. A reply error is reported *after*
    /// parsing the fragment: never retry it or replay a previous successful cut.
    pub fn feed(&mut self, bytes: &[u8]) -> io::Result<()> {
        self.vt.feed(bytes)
    }

    /// Drain the ordered answer bytes from both writes and resizes.
    pub fn take_replies(&mut self) -> Vec<u8> {
        self.vt.take_replies()
    }

    /// Mode 2048 can emit a size reply even for an unchanged grid.
    pub fn resize(&mut self, cols: u16, rows: u16) -> io::Result<()> {
        validate_size(cols, rows)?;
        self.vt.resize(cols, rows)
    }

    pub fn cursor(&self) -> io::Result<Cursor> {
        self.vt.cursor()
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
        self.vt.history_lost()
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

    pub fn row(&self, y: u16) -> io::Result<Row> {
        let (cols, rows) = self.vt.size()?;
        if y >= rows {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "row outside grid",
            ));
        }
        self.read_row(Line::Active(y), cols)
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
