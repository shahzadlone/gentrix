//! The outer terminal receives only our own control sequences. Neither
//! queries, titles, links nor other guest side effects belong here.
use gentrix_client::Grid;
use gentrix_protocol::{CellSpan, DEFAULT_COLOR, DisplayRow, Paint, Revision, Size};
use std::{env, fmt::Write};

#[derive(Clone, Copy, PartialEq)]
enum Color {
    Plain,
    Mono,
    Indexed,
    Rgb,
}

impl Color {
    fn detect() -> Self {
        let term = env::var("TERM").unwrap_or_default();
        if term == "dumb" {
            Self::Plain
        } else if env::var_os("NO_COLOR").is_some_and(|s| !s.is_empty()) {
            Self::Mono
        } else if term.ends_with("-direct")
            || matches!(env::var("COLORTERM").as_deref(), Ok("truecolor" | "24bit"))
        {
            Self::Rgb
        } else if term.contains("256color") {
            Self::Indexed
        } else {
            Self::Mono
        }
    }

    fn style(self, out: &mut String, paint: &Paint) {
        if self == Self::Plain {
            return;
        }
        out.push_str("\x1b[0");
        for (bit, code) in [
            (1, ";1"),
            (16, ";2"),
            (2, ";3"),
            (4, ";4"),
            (32, ";7"),
            (8, ";9"),
        ] {
            if paint.flags & bit != 0 {
                out.push_str(code);
            }
        }
        for (plane, rgb) in [(38, paint.fg), (48, paint.bg)] {
            if rgb == DEFAULT_COLOR {
                continue;
            }
            let [_, r, g, b] = rgb.to_be_bytes();
            match self {
                Self::Rgb => write!(out, ";{plane};2;{r};{g};{b}").unwrap(),
                Self::Indexed => write!(out, ";{plane};5;{}", index(r, g, b)).unwrap(),
                _ => (),
            }
        }
        out.push('m');
    }
}

// Avoid the user-defined first 16 slots. Compare the closest gray against
// the closest xterm color cube entry, including near-neutral shades.
fn index(r: u8, g: u8, b: u8) -> u8 {
    let level = |v: u8| {
        if v < 48 {
            0
        } else if v < 115 {
            1
        } else {
            2 + (v - 115) / 40
        }
    };
    let levels = [0, 95, 135, 175, 215, 255];
    let gray = ((i32::from(r) + i32::from(g) + i32::from(b) - 9) / 30).clamp(0, 23) as u8;
    let mut cube = 16;
    let mut cube_error = 0;
    let mut gray_error = 0;
    for (v, weight) in [(r, 36), (g, 6), (b, 1)] {
        let n = level(v);
        cube += n * weight;
        cube_error += (i32::from(v) - levels[n as usize]).pow(2);
        gray_error += (i32::from(v) - i32::from(8 + gray * 10)).pow(2);
    }
    if gray_error < cube_error {
        232 + gray
    } else {
        cube
    }
}

fn row(out: &mut String, row: &DisplayRow, left: u16, right: u16, color: Color) {
    let mut spans = row.spans.as_deref().unwrap_or_default().iter().peekable();
    let mut runs = row.runs.iter().peekable();
    let mut chars = row.text.chars();
    let mut column = 0u16;
    let mut offset = 0;
    let mut styled = false;
    // The validated map counts columns and UTF-16 units, neither of which
    // need match the number of Rust chars. Never draw half a wide cluster.
    while column < right {
        let Some(first) = chars.next() else {
            break;
        };
        let (width, units) = match spans.next_if(|s| s.0 == column) {
            Some(&CellSpan(_, width, len)) => (u16::from(width), len),
            None => (1, first.len_utf16() as u32),
        };
        let end = column + width;
        while runs.next_if(|p| p.start + p.len <= offset).is_some() {
            if styled {
                out.push_str("\x1b[0m");
                styled = false;
            }
        }
        let visible = end > left;
        let paint = runs.peek().filter(|p| p.start < offset + units);
        if visible
            && !styled
            && let Some(p) = paint
        {
            color.style(out, p);
            styled = color != Color::Plain;
        }
        let mask = column < left || end > right || paint.is_some_and(|p| p.flags & 64 != 0);
        if visible && mask {
            // Do not even transmit concealed text to terminals without SGR 8.
            out.extend(std::iter::repeat_n(
                ' ',
                usize::from(end.min(right) - column.max(left)),
            ));
        }
        let mut ch = first;
        let mut remaining = units;
        loop {
            if visible && !mask && !ch.is_control() {
                out.push(ch);
            }
            remaining -= ch.len_utf16() as u32;
            if remaining == 0 {
                break;
            }
            ch = chars.next().expect("validated cell span");
        }
        offset += units;
        column = end;
    }
    if styled {
        out.push_str("\x1b[0m");
    }
}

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
            row(
                out,
                line,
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
