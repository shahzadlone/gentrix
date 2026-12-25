//! Single-line GPUI editor: the platform owns text delivery (including XIM),
//! while this entity owns the selection and paints the same line it hit-tests.
use gpui::{
    App, Bounds, BoxShadow, ClipboardItem, Context, CursorStyle, Div, ElementInputHandler,
    EntityInputHandler, FocusHandle, FontWeight, KeyDownEvent, MouseButton, MouseDownEvent,
    MouseMoveEvent, Pixels, Point, Role, ShapedLine, SharedString, TextAlign, TextRun,
    UTF16Selection, Window, WindowBounds, WindowOptions, canvas, div, fill, font,
    linear_color_stop, linear_gradient, point, prelude::*, px, rgb, rgba, size,
};
use std::{
    env,
    io::{self, Write},
    ops::Range,
    time::Instant,
};
use unicode_segmentation::UnicodeSegmentation;

const MINT: u32 = 0x41e58c;
const PAPER: u32 = 0xe8f4ef;
const FONT: &str = "DejaVu Sans";

fn rect(x: f32, y: f32, w: f32, h: f32) -> Div {
    div().absolute().left(px(x)).top(px(y)).w(px(w)).h(px(h))
}

struct Thumb {
    x: f32,
    from: f32,
    to: f32,
    start: Option<Instant>,
    reduce: bool,
}

impl Thumb {
    fn set(&mut self, nonempty: bool) {
        let to = if nonempty { 730. } else { 110. };
        if to == self.to {
            return;
        }
        self.from = self.x;
        self.to = to;
        self.start = (!self.reduce && self.from != to).then(Instant::now);
    }

    fn render(&mut self, window: &Window) -> Div {
        self.x = self.to;
        if let Some(start) = self.start {
            let t = start.elapsed().as_secs_f32() / 0.45;
            if t < 1. {
                self.x = self.from + (self.to - self.from) * t * t * (3. - 2. * t);
                window.request_animation_frame();
            } else {
                self.start = None;
            }
        }
        rect(90., 290., 660., 46.)
            .child(rect(20., 20., 620., 4.).rounded_full().bg(rgb(0x294043)))
            .child(
                rect(self.x - 101., 11., 22., 22.)
                    .rounded_full()
                    .bg(rgb(MINT))
                    .shadow(vec![
                        BoxShadow::new(px(0.), px(0.), rgba(0x41e58c2a).into())
                            .spread_radius(px(5.)),
                        BoxShadow::new(px(0.), px(0.), rgba(0x41e58c90).into())
                            .blur_radius(px(20.)),
                    ]),
            )
    }
}

// All editor offsets are UTF-8 bytes. Only the platform boundary uses UTF-16.
fn bytes(text: &str, units: Range<usize>) -> Range<usize> {
    let offset = |mut n: usize| {
        for (i, ch) in text.char_indices() {
            if n == 0 {
                return i;
            }
            n = n.saturating_sub(ch.len_utf16());
        }
        text.len()
    };
    offset(units.start)..offset(units.end)
}

fn shape(text: SharedString, window: &Window) -> ShapedLine {
    let run = TextRun {
        len: text.len(),
        font: font(FONT),
        color: rgb(PAPER).into(),
        background_color: None,
        underline: None,
        strikethrough: None,
    };
    window.text_system().shape_line(text, px(21.), &[run], None)
}

struct Preedit {
    range: Range<usize>,
    // Cancellation restores the original selection, even after multiple updates.
    anchor: usize,
    head: usize,
}

struct Editor {
    focus: FocusHandle,
    line: ShapedLine,
    committed: SharedString,
    preedit: Option<Preedit>,
    anchor: usize,
    head: usize,
    dragging: bool,
    viewport: Bounds<Pixels>,
    scroll: Pixels,
    thumb: Thumb,
}

impl Editor {
    fn new(window: &mut Window, cx: &mut Context<Self>) -> Self {
        let focus = cx.focus_handle();
        window.focus(&focus, cx);
        Self {
            focus,
            line: shape("".into(), window),
            committed: "".into(),
            preedit: None,
            anchor: 0,
            head: 0,
            dragging: false,
            viewport: Bounds::default(),
            scroll: px(0.),
            thumb: Thumb {
                x: 110.,
                from: 110.,
                to: 110.,
                start: None,
                reduce: env::var("GENTRIX_REDUCE").as_deref() == Ok("1"),
            },
        }
    }

    fn selection(&self) -> Range<usize> {
        self.anchor.min(self.head)..self.anchor.max(self.head)
    }

    fn units(&self, range: Range<usize>) -> Range<usize> {
        let start = self.line.text[..range.start].encode_utf16().count();
        start..start + self.line.text[range].encode_utf16().count()
    }

    fn select(&mut self, anchor: usize, head: usize, window: &Window, cx: &mut Context<Self>) {
        self.anchor = anchor;
        self.head = head;
        window.notify_text_selection_changed(&self.focus);
        cx.notify();
    }

    fn replacement(&self, range: Option<Range<usize>>) -> Range<usize> {
        range
            .map(|r| bytes(&self.line.text, r))
            .or_else(|| self.preedit.as_ref().map(|mark| mark.range.clone()))
            .unwrap_or_else(|| self.selection())
    }

    fn insert(&mut self, range: Range<usize>, text: &str, window: &Window) -> Range<usize> {
        let mut value = String::with_capacity(self.line.text.len() - range.len() + text.len());
        value.push_str(&self.line.text[..range.start]);
        if text.contains(['\r', '\n']) {
            value.push_str(&text.replace(['\r', '\n'], " "));
        } else {
            value.push_str(text);
        }
        self.head = value.len();
        self.anchor = self.head;
        value.push_str(&self.line.text[range.end..]);
        self.line = shape(value.into(), window);
        range.start..self.head
    }

    fn commit(&mut self, window: &Window, cx: &mut Context<Self>) {
        self.preedit = None;
        if self.line.text != self.committed {
            self.committed = self.line.text.clone();
            self.thumb.set(!self.committed.is_empty());
            let mut out = io::stdout().lock();
            writeln!(out, "EDIT:{}", self.committed).unwrap();
            out.flush().unwrap();
        }
        window.notify_text_input_changed(&self.focus);
        cx.notify();
    }

    fn cancel(&mut self, window: &Window, cx: &mut Context<Self>) {
        if let Some(mark) = self.preedit.take() {
            self.line = shape(self.committed.clone(), window);
            self.anchor = mark.anchor;
            self.head = mark.head;
            window.notify_text_input_changed(&self.focus);
            cx.notify();
        }
    }

    fn boundary(&self, left: bool, word: bool) -> usize {
        let text = &self.line.text;
        match (left, word) {
            (true, true) => text[..self.head]
                .unicode_word_indices()
                .next_back()
                .map_or(0, |(i, _)| i),
            (false, true) => text[self.head..]
                .unicode_word_indices()
                .next()
                .map_or(text.len(), |(i, w)| self.head + i + w.len()),
            (true, false) => text[..self.head]
                .grapheme_indices(true)
                .next_back()
                .map_or(0, |(i, _)| i),
            (false, false) => text[self.head..]
                .graphemes(true)
                .next()
                .map_or(text.len(), |g| self.head + g.len()),
        }
    }

    fn key(&mut self, event: &KeyDownEvent, window: &mut Window, cx: &mut Context<Self>) {
        let key = event.keystroke.key.as_str();
        let mods = &event.keystroke.modifiers;
        let range = self.selection();
        match key {
            "a" if mods.control => self.select(0, self.line.text.len(), window, cx),
            "x" | "c" if mods.control => {
                if !range.is_empty() {
                    cx.write_to_clipboard(ClipboardItem::new_string(
                        self.line.text[range].to_owned(),
                    ));
                    if key == "x" {
                        self.replace_text_in_range(None, "", window, cx);
                    }
                }
            }
            "v" if mods.control => {
                if let Some(item) = cx.read_from_clipboard() {
                    self.paste(item, window, cx);
                }
            }
            "left" | "right" | "home" | "end" => {
                let head = match key {
                    "home" => 0,
                    "end" => self.line.text.len(),
                    "left" if !mods.shift && !range.is_empty() => range.start,
                    "right" if !mods.shift && !range.is_empty() => range.end,
                    _ => self.boundary(key == "left", mods.control),
                };
                self.select(
                    if mods.shift { self.anchor } else { head },
                    head,
                    window,
                    cx,
                );
            }
            "backspace" | "delete" => {
                if range.is_empty() {
                    self.anchor = self.boundary(key == "backspace", mods.control);
                }
                if self.head != self.anchor {
                    self.replace_text_in_range(None, "", window, cx);
                }
            }
            "enter" | "tab" => (),
            _ => return, // GPUI sends printable text through EntityInputHandler.
        }
        cx.stop_propagation();
    }

    fn index(&self, x: Pixels) -> usize {
        self.line
            .closest_index_for_x(x - self.viewport.left() + self.scroll)
    }

    fn down(&mut self, event: &MouseDownEvent, window: &mut Window, cx: &mut Context<Self>) {
        window.focus(&self.focus, cx);
        self.dragging = true;
        let at = self.index(event.position.x);
        if event.click_count >= 3 {
            self.select(0, self.line.text.len(), window, cx);
        } else if event.click_count == 2
            && let Some((start, word)) = self
                .line
                .text
                .split_word_bound_indices()
                .find(|(s, w)| at < s + w.len())
        {
            self.select(start, start + word.len(), window, cx);
        } else {
            self.select(
                if event.modifiers.shift {
                    self.anchor
                } else {
                    at
                },
                at,
                window,
                cx,
            );
        }
    }

    fn span(&self, range: Range<usize>, bounds: Bounds<Pixels>) -> Bounds<Pixels> {
        let x = |i| bounds.left() + self.line.x_for_index(i) - self.scroll;
        Bounds::from_corners(
            point(x(range.start), bounds.top()),
            point(x(range.end), bounds.bottom()),
        )
    }

    fn paint(&mut self, bounds: Bounds<Pixels>, window: &mut Window, cx: &mut Context<Self>) {
        self.viewport = bounds;
        let caret = self.line.x_for_index(self.head);
        let width = bounds.size.width - px(2.);
        self.scroll = self
            .scroll
            .min(self.line.width() - width)
            .max(caret - width)
            .max(px(0.))
            .min(caret);
        let mut selection = self.span(self.selection(), bounds);
        if self.head != self.anchor {
            window.paint_quad(fill(selection, rgb(0x215d4f)));
        } else if self.focus.is_focused(window) {
            selection.size.width = px(2.);
            window.paint_quad(fill(selection, rgb(MINT)));
        }
        if let Some(mark) = &self.preedit {
            let mut underline = self.span(mark.range.clone(), bounds);
            underline.origin.y = bounds.bottom() - px(2.);
            underline.size.height = px(1.);
            window.paint_quad(fill(underline, rgb(MINT)));
        }
        self.line
            .paint(
                point(bounds.left() - self.scroll, bounds.top()),
                bounds.size.height,
                TextAlign::Left,
                None,
                window,
                cx,
            )
            .unwrap();
    }
}

impl EntityInputHandler for Editor {
    fn text_for_range(
        &mut self,
        range: Range<usize>,
        actual: &mut Option<Range<usize>>,
        _: &mut Window,
        _: &mut Context<Self>,
    ) -> Option<String> {
        let range = bytes(&self.line.text, range);
        *actual = Some(self.units(range.clone()));
        Some(self.line.text[range].to_owned())
    }

    fn text_length_utf16(&mut self, _: &mut Window, _: &mut Context<Self>) -> Option<usize> {
        Some(self.line.text.encode_utf16().count())
    }

    fn selected_text_range(
        &mut self,
        _: bool,
        _: &mut Window,
        _: &mut Context<Self>,
    ) -> Option<UTF16Selection> {
        Some(UTF16Selection {
            range: self.units(self.selection()),
            reversed: self.head < self.anchor,
        })
    }

    fn set_selected_text_range(
        &mut self,
        range: Range<usize>,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        let range = bytes(&self.line.text, range);
        self.select(range.start, range.end, window, cx);
    }

    fn marked_text_range(&self, _: &mut Window, _: &mut Context<Self>) -> Option<Range<usize>> {
        self.preedit
            .as_ref()
            .map(|mark| self.units(mark.range.clone()))
    }

    fn unmark_text(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        self.commit(window, cx);
    }

    fn replace_text_in_range(
        &mut self,
        range: Option<Range<usize>>,
        text: &str,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        let range = self.replacement(range);
        // GPUI's X11 backend deletes just the marked range on focus loss.
        if text.is_empty() && self.preedit.as_ref().is_some_and(|m| m.range == range) {
            self.cancel(window, cx);
            return;
        }
        self.insert(range, text, window);
        self.commit(window, cx);
    }

    fn replace_and_mark_text_in_range(
        &mut self,
        range: Option<Range<usize>>,
        text: &str,
        selected: Option<Range<usize>>,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        if text.is_empty() {
            self.cancel(window, cx);
            return;
        }
        let range = self.replacement(range);
        let (anchor, head) = (self.anchor, self.head);
        let inserted = self.insert(range, text, window);
        if let Some(selection) = selected {
            let selection = bytes(text, selection);
            self.anchor = inserted.start + selection.start;
            self.head = inserted.start + selection.end;
        }
        if let Some(mark) = &mut self.preedit {
            mark.range = inserted;
        } else {
            self.preedit = Some(Preedit {
                range: inserted,
                anchor,
                head,
            });
        }
        window.notify_text_input_changed(&self.focus);
        cx.notify();
    }

    fn bounds_for_range(
        &mut self,
        range: Range<usize>,
        bounds: Bounds<Pixels>,
        _: &mut Window,
        _: &mut Context<Self>,
    ) -> Option<Bounds<Pixels>> {
        Some(self.span(bytes(&self.line.text, range), bounds))
    }

    fn selection_bounds_for_range(
        &mut self,
        range: Range<usize>,
        bounds: Bounds<Pixels>,
        _: &mut Window,
        _: &mut Context<Self>,
    ) -> Vec<Bounds<Pixels>> {
        vec![self.span(bytes(&self.line.text, range), bounds)]
    }

    fn character_index_for_point(
        &mut self,
        point: Point<Pixels>,
        _: &mut Window,
        _: &mut Context<Self>,
    ) -> Option<usize> {
        self.viewport.localize(&point)?;
        Some(self.line.text[..self.index(point.x)].encode_utf16().count())
    }
}

impl Render for Editor {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let entity = cx.entity();
        let focus = self.focus.clone();
        let field = rect(90., 190., 660., 58.)
            .id("message")
            .role(Role::TextInput)
            .aria_label("Message")
            .aria_value(self.line.text.clone())
            .track_focus(&self.focus)
            .cursor(CursorStyle::IBeam)
            .on_key_down(cx.listener(Self::key))
            .on_mouse_down(MouseButton::Left, cx.listener(Self::down))
            .on_mouse_up(
                MouseButton::Left,
                cx.listener(|s, _, _, _| s.dragging = false),
            )
            .on_mouse_up_out(
                MouseButton::Left,
                cx.listener(|s, _, _, _| s.dragging = false),
            )
            .rounded(px(13.))
            .bg(rgb(0x080f12))
            .border_1()
            .border_color(rgb(if self.focus.is_focused(window) {
                0x4cbd89
            } else {
                0x385151
            }))
            .shadow(vec![
                BoxShadow::new(px(0.), px(0.), rgba(0x41e58c14).into()).spread_radius(px(4.)),
            ])
            .child(
                rect(17., 13., 624., 30.).overflow_hidden().child(
                    canvas(
                        |_, _, _| (),
                        move |bounds, _, window, cx| {
                            window.handle_input(
                                &focus,
                                ElementInputHandler::new(bounds, entity.clone()),
                                cx,
                            );
                            entity.update(cx, |editor, cx| editor.paint(bounds, window, cx));
                        },
                    )
                    .size_full(),
                ),
            );

        div()
            .id("gentrix")
            .role(Role::Application)
            .aria_label("Gentrix")
            .size_full()
            .overflow_hidden()
            .bg(rgb(0x070d10))
            .font_family(FONT)
            .text_color(rgb(PAPER))
            .on_mouse_move(cx.listener(|s, event: &MouseMoveEvent, window, cx| {
                if s.dragging && event.dragging() {
                    s.select(s.anchor, s.index(event.position.x), window, cx);
                }
            }))
            .child(
                rect(48., 48., 744., 324.)
                    .rounded(px(26.))
                    .border_1()
                    .border_color(rgb(0x284c43))
                    .bg(linear_gradient(
                        130.,
                        linear_color_stop(rgb(0x122823), 0.),
                        linear_color_stop(rgb(0x0f191f), 1.),
                    ))
                    .shadow_2xl(),
            )
            .child(
                rect(90., 80., 400., 38.)
                    .flex()
                    .items_center()
                    .gap(px(14.))
                    .child(
                        div()
                            .text_size(px(26.))
                            .font_weight(FontWeight::BOLD)
                            .child("Gentrix"),
                    )
                    .child(
                        div()
                            .text_size(px(19.))
                            .text_color(rgb(0x97b9b0))
                            .child("/  GPUI"),
                    ),
            )
            .child(
                rect(650., 82., 100., 32.)
                    .rounded_full()
                    .border_1()
                    .border_color(rgb(0x256047))
                    .flex()
                    .items_center()
                    .justify_center()
                    .gap(px(9.))
                    .bg(rgb(0x133828))
                    .child(div().size(px(7.)).rounded_full().bg(rgb(MINT)))
                    .child(
                        div()
                            .text_size(px(14.))
                            .text_color(rgb(0x98f3bf))
                            .child("Ready"),
                    ),
            )
            .child(
                rect(90., 154., 200., 26.)
                    .text_size(px(16.))
                    .font_weight(FontWeight::SEMIBOLD)
                    .child("Message"),
            )
            .child(field)
            .child(self.thumb.render(window))
    }
}

fn main() {
    gpui_platform::application().run(|cx: &mut App| {
        let bounds = Bounds::new(point(px(0.), px(0.)), size(px(840.), px(420.)));
        cx.open_window(
            WindowOptions {
                window_bounds: Some(WindowBounds::Windowed(bounds)),
                titlebar: None,
                is_resizable: false,
                ..Default::default()
            },
            |window, cx| cx.new(|cx| Editor::new(window, cx)),
        )
        .detach_and_log_err(cx);
        cx.activate(true);
    });
}
