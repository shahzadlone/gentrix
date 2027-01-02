use crate::cells::{Color, Line};
use gentrix_client::Grid;
use gentrix_protocol::{Revision, Size};
use std::fmt::Write;

#[derive(PartialEq, Clone, Copy)]
struct Window {
    left: u16,
    top: u16,
    size: Size,
    geometry: Revision,
    alternate: bool,
}

impl Window {
    fn position(
        grid: &Grid,
        outer: Size,
        previous: Option<Self>,
        anchor: Option<(u16, u16)>,
    ) -> Self {
        let axis = |limit: u16, full: u16, caret: Option<u16>, last: u16| {
            let visible = if limit == 0 { full } else { limit.min(full) };
            let start = last.min(full - visible);
            (
                visible,
                caret.map_or(start, |at| {
                    start.clamp((at + 1).saturating_sub(visible), at)
                }),
            )
        };
        let geometry = grid.geometry;
        let alternate = grid.modes.alternate;
        let old = previous.filter(|w| w.geometry == geometry && w.alternate == alternate);
        let cursor = grid.cursor.filter(|_| anchor.is_none());
        let (x, y) = anchor
            .or_else(|| old.map(|w| (w.left, w.top)))
            .unwrap_or_default();
        let (cols, left) = axis(outer.cols, grid.size.cols, cursor.map(|c| c.column), x);
        let (rows, top) = axis(outer.rows, grid.size.rows, cursor.map(|c| c.row), y);
        Self {
            left,
            top,
            size: Size { cols, rows },
            geometry,
            alternate,
        }
    }
}

pub(super) struct Painter {
    color: Color,
    buffer: String,
    window: Option<Window>,
    // The reader's preference survives an outer resize that temporarily
    // shows more of the grid. The actual window is always clamped.
    anchor: Option<(u16, u16)>,
    through: Revision,
    omitted: bool,
}

impl Painter {
    pub fn new() -> Self {
        Self {
            color: Color::detect(),
            buffer: String::new(),
            window: None,
            anchor: None,
            through: Revision(0),
            omitted: false,
        }
    }

    pub(super) fn pan(&mut self, grid: &Grid, key: u8) -> bool {
        let Some(window) = self.window else {
            return false;
        };
        if key == b'c' {
            if self.anchor.take().is_none() {
                return false;
            }
            self.window = None;
            return true;
        }
        let right = grid.size.cols - window.size.cols;
        let bottom = grid.size.rows - window.size.rows;
        if right == 0 && bottom == 0 {
            return false;
        }
        let (x, y) = self.anchor.unwrap_or((window.left, window.top));
        let (mut left, mut top) = (x.min(right), y.min(bottom));
        match key {
            b'h' => left = left.saturating_sub(1),
            b'l' => left = (left + 1).min(right),
            b'k' => top = top.saturating_sub(1),
            b'j' => top = (top + 1).min(bottom),
            b'g' => left = 0,
            b'G' => left = right,
            b'b' => top = top.saturating_sub(window.size.rows),
            b'f' => top = (top + window.size.rows).min(bottom),
            _ => return false,
        }
        self.anchor.replace((left, top)) != Some((left, top))
    }

    pub fn draw(
        &mut self,
        grid: &Grid,
        mut outer: Size,
        resized: bool,
        preview: Option<&str>,
    ) -> &[u8] {
        // Keep the only row of a one-line attachment available to the
        // program. A notice never resizes the guest or covers its caret.
        let omitted = grid.images.is_some() && outer.rows != 1;
        let mut footer = 0;
        if preview.is_some() || omitted {
            footer = match outer.rows {
                0 if preview.is_some() => 24,
                0 => grid.size.rows + 1,
                rows => rows,
            };
            if footer == 1 {
                self.window = None;
                return b"\x1b[?25l\x1b[0m\x1b[H\x1b[2JCtrl+] Back";
            }
            outer.rows = footer - 1;
        }
        // Coordinates in an alternate buffer or a reflowed guest do not
        // identify the same cells. Resume following on the new surface.
        if self
            .window
            .is_none_or(|w| w.geometry != grid.geometry || w.alternate != grid.modes.alternate)
        {
            self.anchor = None;
        }
        let window = Window::position(grid, outer, self.window, self.anchor);
        // A layer can appear or clear without any text damage. A larger
        // outer terminal can even keep the same text window throughout.
        let notice_changed = self.omitted != omitted;
        self.omitted = omitted;
        let full = resized || self.window != Some(window) || (preview.is_none() && notice_changed);
        let out = &mut self.buffer;
        out.clear();
        out.push_str("\x1b[?25l");
        if full {
            out.push_str("\x1b[0m\x1b[H\x1b[2J");
        }
        for y in 0..window.size.rows {
            let line = &grid.rows[usize::from(window.top + y)];
            if full {
                if y != 0 {
                    out.push_str("\r\n");
                }
            } else if line.changed > self.through {
                write!(out, "\x1b[{};1H\x1b[2K", y + 1).unwrap();
            } else {
                continue;
            }
            Line::screen(line, &line.text).render(
                out,
                window.left,
                window.left + window.size.cols,
                self.color,
            );
        }
        if footer != 0 && (full || notice_changed || grid.finished) {
            write!(out, "\x1b[{footer};1H\x1b[2K\x1b[7m").unwrap();
            if omitted {
                out.push_str("Images omitted | ");
            }
            if let Some(task) = preview {
                out.push_str("Ctrl+] Back | ");
                if self.anchor.is_some() {
                    write!(
                        out,
                        "Pan {},{} | c Follow | ",
                        window.left + 1,
                        window.top + 1
                    )
                    .unwrap();
                }
                let state = if grid.finished {
                    "Finished"
                } else {
                    "Read only"
                };
                write!(out, "{state} | {task}").unwrap();
                if self.anchor.is_none() && window.size != grid.size {
                    out.push_str(" | Arrows pan");
                }
            } else {
                out.push_str("Ctrl+] Detach");
            }
            out.push_str("\x1b[0m");
        }
        if let Some(c) = grid.cursor
            && (window.left..window.left + window.size.cols).contains(&c.column)
            && (window.top..window.top + window.size.rows).contains(&c.row)
        {
            write!(
                out,
                "\x1b[{};{}H\x1b[?25h",
                c.row - window.top + 1,
                c.column - window.left + 1
            )
            .unwrap();
        }
        self.window = Some(window);
        self.through = grid.frame;
        out.as_bytes()
    }
}
