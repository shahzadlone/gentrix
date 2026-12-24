use super::{Scene, Studio, emit};
use gpui::{
    Bounds, Context, EntityInputHandler, KeyDownEvent, Pixels, Point, UTF16Selection, Window,
    point, px, size,
};
use std::{fmt::Write, ops::Range};

impl Studio {
    fn terminal_input(&self, bytes: &[u8]) {
        let mut out = format!("key {} ", self.selected);
        for byte in bytes {
            write!(out, "{byte:02x}").unwrap();
        }
        emit(&out);
    }
    fn accept(&mut self, text: &str) {
        if self.parked || self.overlay || text.is_empty() {
            return;
        }
        if let Some(i) = self.page {
            if let Some(b) = &mut self.browser {
                for code in text.encode_utf16() {
                    b.key(i, "key", code)
                }
            }
        } else if self.scene == Scene::Studio {
            self.terminal_input(text.as_bytes());
        }
    }
    pub fn key(&mut self, event: &KeyDownEvent, _: &mut Window, cx: &mut Context<Self>) {
        if self.parked || self.overlay {
            return;
        }
        let k = &event.keystroke;
        let key = k.key.as_str();
        let direction = match key {
            "left" => Some(37),
            "up" => Some(38),
            "right" => Some(39),
            "down" => Some(40),
            _ => None,
        };
        if let Some(i) = self.page {
            let Some(b) = &mut self.browser else { return };
            if let Some(code) = direction {
                b.key(i, "arrow", code)
            } else {
                let code = match key {
                    "backspace" => 8,
                    "tab" => 9,
                    "enter" => 13,
                    "escape" => 27,
                    "delete" => 127,
                    _ => return,
                };
                b.key(i, "key", code);
            }
        } else if self.scene == Scene::Studio {
            if k.modifiers.control && key.len() == 1 && key.as_bytes()[0].is_ascii_alphabetic() {
                self.terminal_input(&[key.as_bytes()[0] & 31])
            } else {
                let s = match key {
                    "backspace" => "\x7f",
                    "enter" => "\r",
                    "tab" => "\t",
                    "escape" => "\x1b",
                    "up" => "\x1b[A",
                    "down" => "\x1b[B",
                    "left" => "\x1b[D",
                    "right" => "\x1b[C",
                    "home" => "\x1b[H",
                    "end" => "\x1b[F",
                    "delete" => "\x1b[3~",
                    "pageup" => "\x1b[5~",
                    "pagedown" => "\x1b[6~",
                    _ => return,
                };
                self.terminal_input(s.as_bytes());
            }
        } else {
            return;
        }
        cx.stop_propagation();
    }
    pub fn pointer(
        &mut self,
        kind: &str,
        pos: Point<Pixels>,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        let x = f32::from(pos.x).round().max(0.) as u32;
        let y = f32::from(pos.y).round().max(0.) as u32;
        if self.scene == Scene::Workspace {
            if let Some(b) = &mut self.browser {
                b.send(&format!("{kind} work {x} {y}"));
            }
            self.page = Some(0);
            return;
        }
        let studio = self.scene == Scene::Studio;
        if self.drag {
            let width = x.saturating_sub(240).clamp(300, 800);
            if let Some(b) = &mut self.browser {
                if kind == "up" {
                    self.drag = false;
                    b.dragging = false;
                    emit(&format!("event split {width}"));
                }
                b.resize(width);
            }
            cx.notify();
            return;
        }
        if kind != "down" {
            return;
        }
        window.focus(&self.focus, cx);
        if self.overlay && (400..700).contains(&x) && (175..255).contains(&y) {
            emit("blocked");
            return;
        }
        if studio && x >= 1180 && y < 64 {
            self.park(!self.parked);
            cx.notify();
            return;
        }
        if self.parked {
            return;
        }
        self.preedit.clear();
        let (ox, oy) = if studio { (240, 68) } else { (0, 0) };
        if studio && x < 240 && (804..880).contains(&y) {
            self.matrix = !self.matrix;
            emit(&format!("event matrix {}", self.matrix as u8));
        } else if studio && x < 240 && (197..247).contains(&y) {
            self.inbox = x >= 119;
            emit(&format!("event inbox {}", self.inbox as u8));
        } else if studio
            && ((x < 240 && (260..385).contains(&y))
                || ((240..544).contains(&x) && (550..600).contains(&y)))
        {
            self.select(if x < 240 {
                usize::from(y >= 320)
            } else {
                usize::from(x >= 392)
            });
        } else if studio && x >= 240 && y >= 600 {
            self.page = None;
            if let Some(b) = &mut self.browser {
                b.blur();
            }
        } else if (ox..ox + 1100).contains(&x)
            && (oy..oy + 480).contains(&y)
            && let Some(b) = &mut self.browser
        {
            let x = x - ox;
            if studio && x.abs_diff(b.target) <= 6 {
                self.drag = true;
                b.dragging = b.preview;
            } else {
                let i = usize::from(x >= b.target);
                self.page = Some(i);
                self.spot = pos;
                b.click(i, if i == 0 { x } else { x - b.target }, y - oy);
            }
        }
        cx.notify();
    }
}

// Composition is transient. Committed bytes go only to the owner; rendered
// contents always come from the authoritative PTY or browser frame.
impl EntityInputHandler for Studio {
    fn text_for_range(
        &mut self,
        range: Range<usize>,
        actual: &mut Option<Range<usize>>,
        _: &mut Window,
        _: &mut Context<Self>,
    ) -> Option<String> {
        let units: Vec<_> = self.preedit.encode_utf16().collect();
        let text = String::from_utf16(units.get(range.clone())?).ok()?;
        *actual = Some(range);
        Some(text)
    }
    fn selected_text_range(
        &mut self,
        _: bool,
        _: &mut Window,
        _: &mut Context<Self>,
    ) -> Option<UTF16Selection> {
        let n = self.preedit.encode_utf16().count();
        Some(UTF16Selection {
            range: n..n,
            reversed: false,
        })
    }
    fn marked_text_range(&self, _: &mut Window, _: &mut Context<Self>) -> Option<Range<usize>> {
        (!self.preedit.is_empty()).then(|| 0..self.preedit.encode_utf16().count())
    }
    fn unmark_text(&mut self, _: &mut Window, cx: &mut Context<Self>) {
        self.preedit.clear();
        cx.notify();
    }
    fn replace_text_in_range(
        &mut self,
        _: Option<Range<usize>>,
        text: &str,
        _: &mut Window,
        cx: &mut Context<Self>,
    ) {
        if !self.preedit.is_empty() {
            self.preedit.clear();
            cx.notify();
        }
        self.accept(text);
    }
    fn replace_and_mark_text_in_range(
        &mut self,
        _: Option<Range<usize>>,
        text: &str,
        _: Option<Range<usize>>,
        _: &mut Window,
        cx: &mut Context<Self>,
    ) {
        if !self.parked {
            self.preedit = text.into();
            cx.notify();
        }
    }
    fn bounds_for_range(
        &mut self,
        _: Range<usize>,
        _: Bounds<Pixels>,
        _: &mut Window,
        _: &mut Context<Self>,
    ) -> Option<Bounds<Pixels>> {
        let (x, y) = self.grids[self.selected].caret();
        Some(Bounds::new(
            if self.page.is_some() {
                self.spot
            } else {
                point(px(x), px(y))
            },
            size(px(9.), px(21.)),
        ))
    }
    fn character_index_for_point(
        &mut self,
        _: Point<Pixels>,
        _: &mut Window,
        _: &mut Context<Self>,
    ) -> Option<usize> {
        None
    }
}
