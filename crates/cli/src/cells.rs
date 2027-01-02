//! The outer terminal receives only our own control sequences. Neither
//! queries, titles, links nor other guest side effects belong here.
use gentrix_protocol::{CellSpan, DEFAULT_COLOR, DisplayRow, HistoryRow, Paint};
use std::{env, fmt::Write};

#[derive(Clone, Copy, PartialEq)]
pub(crate) enum Color {
    Plain,
    Mono,
    Indexed,
    Rgb,
    Html,
}

impl Color {
    pub(crate) fn detect() -> Self {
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
        if self == Self::Html {
            html_style(out, paint);
            return;
        }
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

    fn reset(self, out: &mut String) {
        out.push_str(if self == Self::Html {
            "</span>"
        } else {
            "\x1b[0m"
        });
    }

    fn glyph(self, out: &mut String, ch: char) {
        if ch.is_control() {
            return;
        }
        match (self, ch) {
            (Self::Html, '<') => out.push_str("&lt;"),
            (Self::Html, '>') => out.push_str("&gt;"),
            (Self::Html, '&') => out.push_str("&amp;"),
            _ => out.push(ch),
        }
    }
}

// Default terminal colors are roles, not RGB values. Resolve them locally
// so inverse and faint text still work outside a running desk.
const INK: u32 = 0xe6edf3;
const PAPER: u32 = 0x0d1117;

pub(crate) fn html_start(out: &mut String) {
    // The span prevents HTML's initial-newline rule from eating a blank row.
    write!(out, "<!doctype html><meta charset=\"utf-8\"><title>Gentrix capture</title><pre style=\"color:#{INK:06x};background-color:#{PAPER:06x}\"><span>").unwrap();
}

fn html_style(out: &mut String, paint: &Paint) {
    let mut fg = if paint.fg == DEFAULT_COLOR {
        INK
    } else {
        paint.fg
    };
    let mut bg = if paint.bg == DEFAULT_COLOR {
        PAPER
    } else {
        paint.bg
    };
    if paint.flags & 32 != 0 {
        std::mem::swap(&mut fg, &mut bg);
    }
    write!(out, "<span style=\"color:#{fg:06x}").unwrap();
    if paint.flags & 16 != 0 {
        out.push_str("8c");
    }
    write!(out, ";background-color:#{bg:06x};").unwrap();
    if paint.flags & 1 != 0 {
        out.push_str("font-weight:bold;");
    }
    if paint.flags & 2 != 0 {
        out.push_str("font-style:italic;");
    }
    if paint.flags & 12 != 0 {
        out.push_str("text-decoration:");
        if paint.flags & 4 != 0 {
            out.push_str(" underline");
        }
        if paint.flags & 8 != 0 {
            out.push_str(" line-through");
        }
        out.push(';');
    }
    out.push_str("\">");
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

pub(crate) struct Line<'a> {
    pub text: &'a str,
    spans: &'a [CellSpan],
    runs: &'a [Paint],
}

impl<'a> Line<'a> {
    pub fn screen(row: &'a DisplayRow, text: &'a str) -> Self {
        Self {
            text,
            spans: row.spans.as_deref().unwrap_or_default(),
            runs: &row.runs,
        }
    }

    pub fn retained(row: &'a HistoryRow) -> Self {
        Self {
            text: &row.text,
            spans: row.spans.as_deref().unwrap_or_default(),
            runs: row.paint.as_deref().unwrap_or_default(),
        }
    }

    pub fn render(self, out: &mut String, left: u16, right: u16, color: Color) {
        let mut spans = self.spans.iter().peekable();
        let mut runs = self.runs.iter().peekable();
        let mut chars = self.text.chars();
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
                    color.reset(out);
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
                if visible && !mask {
                    color.glyph(out, ch);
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
            color.reset(out);
        }
    }
}
