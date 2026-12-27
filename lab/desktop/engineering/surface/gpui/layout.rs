use crate::{INK, MINT};
use gpui::{
    A11ySubtreeBuilder, App, Bounds, Pixels, Point, ShapedLine, TextAlign, TextRun, Window,
    accesskit::{Node, NodeId, Rect, Role, TextDirection, TextPosition, TextSelection},
    fill, font, point, px, rgb, size,
};
use std::{cell::Cell, ops::Range};
use unicode_segmentation::UnicodeSegmentation;

const HEIGHT: f32 = 20.;

#[derive(Clone, Copy, Default)]
pub struct Selection {
    pub anchor: usize,
    pub head: usize,
}

impl Selection {
    pub fn range(self) -> Range<usize> {
        self.anchor.min(self.head)..self.anchor.max(self.head)
    }
}

struct Row {
    start: usize,
    line: ShapedLine,
    node: Cell<Option<NodeId>>,
}

impl Row {
    fn end(&self) -> usize { self.start + self.line.len() }

    fn x(&self, index: usize) -> Pixels {
        self.line.x_for_index(index.clamp(self.start, self.end()) - self.start)
    }
}

// All positions in the editor are UTF-8 offsets. The same GPUI glyph layout drives
// drawing, mouse and keyboard selection, native IME rectangles and AccessKit.
pub struct Layout {
    rows: Vec<Row>,
    origin: Cell<Point<Pixels>>,
    scroll: Cell<Pixels>,
}

impl Layout {
    pub fn new(text: &str, window: &Window) -> Self {
        let mut start = 0;
        let mut style = TextRun {
            len: 0, font: font("Noto Sans Mono CJK SC"), color: rgb(INK).into(),
            background_color: None, underline: None, strikethrough: None,
        };
        let rows = text.split('\n').map(|s| {
            style.len = s.len();
            let line = window.text_system().shape_line(s.to_owned().into(), px(14.), std::slice::from_ref(&style), None);
            let row = Row { start, line, node: Cell::new(None) };
            start += s.len() + 1;
            row
        }).collect();
        Self { rows, origin: Cell::default(), scroll: Cell::default() }
    }

    fn row_index(&self, index: usize) -> usize {
        self.rows.partition_point(|row| row.start <= index) - 1
    }

    pub fn locate(&self, point: Point<Pixels>) -> usize {
        let relative = point - self.origin.get();
        let row = (f32::from(relative.y) / HEIGHT) as usize;
        let row = &self.rows[row.min(self.rows.len() - 1)];
        row.start + row.line.closest_index_for_x(relative.x)
    }

    pub fn adjacent(&self, index: usize, delta: isize) -> usize {
        let current = self.row_index(index);
        let next = current.saturating_add_signed(delta).min(self.rows.len() - 1);
        let row = &self.rows[next];
        row.start + row.line.closest_index_for_x(self.rows[current].x(index))
    }

    pub fn editor_bounds(&self, range: Range<usize>) -> Bounds<Pixels> {
        let row = &self.rows[0];
        let left = row.x(range.start);
        Bounds::new(self.origin.get() + point(left, px(0.)), size(row.x(range.end) - left, px(HEIGHT)))
    }

    pub fn position(&self, bounds: Bounds<Pixels>, selection: Selection, output: bool) {
        let mut origin = bounds.origin;
        if !output {
            let caret = self.rows[0].x(selection.head);
            let min_scroll = (caret + px(2.) - bounds.size.width).max(px(0.));
            let scroll = self.scroll.get().max(min_scroll).min(caret);
            self.scroll.set(scroll);
            origin.x -= scroll;
        }
        self.origin.set(origin);
    }

    pub fn paint(&self, selection: Selection, marked: Option<Range<usize>>, focused: bool,
                 window: &mut Window, cx: &mut App) {
        let range = selection.range();
        let mut origin = self.origin.get();
        for row in &self.rows {
            if !range.is_empty() && range.start <= row.end() && range.end > row.start {
                let left = row.x(range.start);
                let right = row.x(range.end) + if range.end > row.end() { px(5.) } else { px(0.) };
                let span = Bounds::new(origin + point(left, px(0.)), size(right - left, px(HEIGHT)));
                window.paint_quad(fill(span, rgb(if focused { 0x17593e } else { 0x34453d })));
            }
            row.line.paint(origin, px(HEIGHT), TextAlign::Left, None, window, cx).unwrap();
            if focused && range.is_empty() && (row.start..=row.end()).contains(&selection.head) {
                let caret = Bounds::new(origin + point(row.x(selection.head), px(1.)), size(px(1.5), px(18.)));
                window.paint_quad(fill(caret, rgb(MINT)));
            }
            origin.y += px(HEIGHT);
        }
        if let Some(marked) = marked {
            let mut underline = self.editor_bounds(marked);
            underline.origin.y += px(HEIGHT - 1.);
            underline.size.height = px(1.);
            window.paint_quad(fill(underline, rgb(MINT)));
        }
    }

    pub fn accessible(&self, builder: &mut A11ySubtreeBuilder, selection: Selection, output: bool) {
        let origin = self.origin.get();
        if output { builder.parent_node().set_read_only(); }
        builder.parent_node().set_text_direction(TextDirection::LeftToRight);
        for (i, row) in self.rows.iter().enumerate() {
            let id = builder.synthetic_node_id(i);
            row.node.set(Some(id));
            let mut run = Node::new(Role::TextRun);
            let mut value = row.line.text.to_string();
            if i + 1 < self.rows.len() { value.push('\n'); }
            let x0 = f32::from(origin.x) as f64;
            let y0 = (f32::from(origin.y) + HEIGHT * i as f32) as f64;
            run.set_bounds(Rect { x0, y0, x1: x0 + f32::from(row.line.width()) as f64, y1: y0 + HEIGHT as f64 });
            run.set_text_direction(TextDirection::LeftToRight);
            // Native text services can select individual Unicode scalars. The keyboard
            // moves by whole graphemes, including any following combining marks.
            let mut lengths = Vec::new();
            let mut positions = Vec::new();
            let mut widths = Vec::new();
            let mut words = Vec::new();
            let mut starts = value.unicode_word_indices().peekable();
            let mut glyphs = row.line.runs.iter().flat_map(|r| &r.glyphs).peekable();
            let mut x = px(0.);
            for (offset, ch) in value.char_indices() {
                if starts.next_if(|(start, _)| *start == offset).is_some()
                    && let Ok(index) = u8::try_from(lengths.len()) { words.push(index); }
                lengths.push(ch.len_utf8() as u8);
                positions.push(f32::from(x));
                while glyphs.next_if(|g| g.index <= offset).is_some() {}
                let end = glyphs.peek().map_or(row.line.width(), |g| g.position.x);
                widths.push(if ch == '\n' { 5. } else { f32::from(end - x) });
                x = end;
            }
            run.set_character_lengths(lengths);
            run.set_character_positions(positions);
            run.set_character_widths(widths);
            run.set_word_starts(words);
            run.set_value(value);
            builder.push_child(id, run);
        }
        let position = |byte| {
            let row = &self.rows[self.row_index(byte)];
            TextPosition {
                node: row.node.get().unwrap(),
                character_index: row.line.text[..byte - row.start].chars().count(),
            }
        };
        builder.parent_node().set_text_selection(TextSelection {
            anchor: position(selection.anchor), focus: position(selection.head),
        });
    }

    pub fn selection_from_accesskit(&self, range: &TextSelection) -> Option<Selection> {
        let offset = |pos: TextPosition| {
            let row = self.rows.iter().find(|r| r.node.get() == Some(pos.node))?;
            let byte = row.line.text.char_indices().nth(pos.character_index).map_or(row.line.len(), |(i, _)| i);
            Some(row.start + byte)
        };
        Some(Selection { anchor: offset(range.anchor)?, head: offset(range.focus)? })
    }
}
