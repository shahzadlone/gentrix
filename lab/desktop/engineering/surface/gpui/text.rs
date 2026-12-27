use crate::{BASE, EDGE, MINT, MUTED, caption, layout::{Layout, Selection}, rect, wire::event};
use gpui::{
    Bounds, ClipboardItem, Context, CursorStyle, DispatchPhase, ElementInputHandler, EntityInputHandler,
    FocusHandle, KeyDownEvent, MouseButton, MouseDownEvent, MouseMoveEvent, MouseUpEvent, Pixels, Point,
    Role, UTF16Selection, Window, accesskit::{Action, ActionData}, canvas, div, prelude::*, px, rgb,
};
use std::{mem, ops::Range, rc::Rc};
use unicode_segmentation::UnicodeSegmentation;

#[derive(Default)]
struct Buffer {
    value: String,
    selection: Selection,
}

pub struct Field {
    pub focus: FocusHandle,
    side: usize,
    output: bool,
    buffer: Buffer,
    draft: Option<Buffer>,
    marked: Option<Range<usize>>,
    layout: Option<Rc<Layout>>,
    dragging: bool,
}

impl Field {
    pub fn new(side: usize, output: bool, cx: &mut Context<Self>) -> Self {
        Self {
            focus: cx.focus_handle().tab_stop(true), side, output,
            buffer: Buffer::default(), draft: None, marked: None, layout: None, dragging: false,
        }
    }

    pub fn display(&mut self, value: String, cx: &mut Context<Self>) {
        if self.buffer.value == value { return; }
        self.buffer = Buffer { value, selection: Selection::default() };
        self.layout = None;
        cx.notify();
    }

    fn layout(&mut self, window: &Window) -> &Rc<Layout> {
        self.layout.get_or_insert_with(|| Rc::new(Layout::new(&self.buffer.value, window)))
    }

    fn select(&mut self, selection: Selection, window: &Window, cx: &mut Context<Self>) {
        self.buffer.selection = selection;
        window.notify_text_selection_changed(&self.focus);
        cx.notify();
    }

    fn move_to(&mut self, head: usize, extend: bool, window: &Window, cx: &mut Context<Self>) {
        let anchor = if extend { self.buffer.selection.anchor } else { head };
        self.select(Selection { anchor, head }, window, cx);
    }

    fn changed(&mut self, window: &Window, cx: &mut Context<Self>) {
        self.layout = None;
        window.notify_text_input_changed(&self.focus);
        cx.notify();
    }

    fn report_edit(&self) {
        if self.draft.is_none() { event("edit", self.side, &self.buffer.value); }
    }

    fn replace(&mut self, range: Range<usize>, text: &str, composing: bool, selected: Option<Range<usize>>,
               window: &Window, cx: &mut Context<Self>) {
        let single_line;
        let text = if text.contains(['\n', '\r']) {
            single_line = text.replace(['\n', '\r'], " ");
            &single_line
        } else { text };
        let start = range.start;
        let end = start + text.len();
        self.buffer.value.replace_range(range, text);
        self.marked = (composing && !text.is_empty()).then_some(start..end);
        self.buffer.selection = match selected {
            Some(s) => Selection { anchor: start + byte_at(text, s.start), head: start + byte_at(text, s.end) },
            None => Selection { anchor: end, head: end },
        };
        self.changed(window, cx);
        if !composing { self.report_edit(); }
    }

    fn press(&mut self, e: &MouseDownEvent, window: &mut Window, cx: &mut Context<Self>) {
        let Some(layout) = &self.layout else { return };
        let at = layout.locate(e.position);
        self.dragging = e.click_count == 1;
        if !self.output { window.request_virtual_keyboard(); }
        let text = &self.buffer.value;
        if e.click_count >= 3 {
            let anchor = text[..at].rfind('\n').map_or(0, |i| i + 1);
            let head = text[at..].find('\n').map_or(text.len(), |i| at + i);
            self.select(Selection { anchor, head }, window, cx);
        } else if e.click_count == 2 && let Some((anchor, word)) = text.split_word_bound_indices()
            .find(|(i, word)| *i + word.len() > at) {
            self.select(Selection { anchor, head: anchor + word.len() }, window, cx);
        } else {
            self.move_to(at, e.modifiers.shift, window, cx);
        }
    }

    fn release(&mut self, e: &MouseUpEvent, window: &mut Window, cx: &mut Context<Self>) {
        self.drag(e.position, window, cx);
        self.dragging = false;
    }

    fn drag(&mut self, point: Point<Pixels>, window: &Window, cx: &mut Context<Self>) {
        if self.dragging && let Some(layout) = &self.layout {
            let at = layout.locate(point);
            if at != self.buffer.selection.head { self.move_to(at, true, window, cx); }
        }
    }

    fn key(&mut self, e: &KeyDownEvent, window: &mut Window, cx: &mut Context<Self>) {
        let mods = e.keystroke.modifiers;
        if mods.alt || mods.platform || mods.function { return; }
        let key = e.keystroke.key.as_str();
        let text = &self.buffer.value;
        let head = self.buffer.selection.head;
        let range = self.buffer.selection.range();
        let prev = || text[..head].grapheme_indices(true).next_back().map_or(0, |(i, _)| i);
        let next = || head + text[head..].graphemes(true).next().map_or(0, str::len);
        match (mods.control, key) {
            (true, "a") => self.select(Selection { anchor: 0, head: text.len() }, window, cx),
            (true, "c" | "x") => {
                if !range.is_empty() {
                    cx.write_to_clipboard(ClipboardItem::new_string(text[range.clone()].to_owned()));
                    if key == "x" && !self.output { self.replace(range, "", false, None, window, cx); }
                }
            }
            (true, "v") if !self.output => {
                if let Some(item) = cx.read_from_clipboard() { self.paste(item, window, cx); }
            }
            (true, "f") if !self.output => {
                if self.draft.is_none() {
                    self.draft = Some(mem::take(&mut self.buffer));
                    self.marked = None;
                    self.changed(window, cx);
                } else {
                    self.select(Selection { anchor: 0, head: text.len() }, window, cx);
                }
            }
            (false, "escape") if self.draft.is_some() => {
                self.buffer = self.draft.take().unwrap();
                self.marked = None;
                self.changed(window, cx);
            }
            (false, "pageup" | "pagedown") => event("page", self.side, if key == "pageup" { -1 } else { 1 }),
            (false, "enter") if !self.output && self.marked.is_none() => {
                if self.draft.is_some() { event("find", self.side, text); }
                else {
                    event("send", self.side, text);
                    self.buffer = Buffer::default();
                    self.changed(window, cx);
                }
            }
            (false, "delete" | "backspace") if !self.output => {
                let span = if !range.is_empty() { range }
                    else if key == "delete" { head..next() } else { prev()..head };
                if !span.is_empty() { self.replace(span, "", false, None, window, cx); }
            }
            (_, "left" | "right" | "home" | "end" | "up" | "down") => {
                let target = match key {
                    "left" if !mods.shift && !range.is_empty() => range.start,
                    "right" if !mods.shift && !range.is_empty() => range.end,
                    "left" if mods.control => text[..head].unicode_word_indices().next_back().map_or(0, |(i, _)| i),
                    "right" if mods.control => text[head..].unicode_word_indices().find(|(i, _)| *i != 0)
                        .map_or(text.len(), |(i, _)| head + i),
                    "left" => prev(),
                    "right" => next(),
                    "home" if mods.control => 0,
                    "end" if mods.control => text.len(),
                    "home" => text[..head].rfind('\n').map_or(0, |i| i + 1),
                    "end" => text[head..].find('\n').map_or(text.len(), |i| head + i),
                    _ => self.layout.as_ref().map_or(head, |layout| layout.adjacent(head, if key == "up" { -1 } else { 1 })),
                };
                self.move_to(target, mods.shift, window, cx);
            }
            _ => return,
        }
        cx.stop_propagation();
    }
}

impl Render for Field {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let output = self.output;
        let find = self.draft.is_some();
        let focused = self.focus.is_focused(window);
        let selection = self.buffer.selection;
        let marked = self.marked.clone();
        let layout = self.layout(window);
        let position = layout.clone();
        let paint = layout.clone();
        let accessible = layout.clone();
        let entity = cx.entity();
        let focus = self.focus.clone();
        let lines = canvas(
            move |bounds, _, _| position.position(bounds, selection, output),
            move |bounds, _, window, cx| {
                if focused && !output {
                    window.handle_input(&focus, ElementInputHandler::new(bounds, entity.clone()), cx);
                }
                if focused {
                    window.on_mouse_event(move |e: &MouseMoveEvent, phase, window, cx| {
                        if phase == DispatchPhase::Bubble && e.pressed_button == Some(MouseButton::Left) {
                            entity.update(cx, |field, cx| field.drag(e.position, window, cx));
                        }
                    });
                }
                paint.paint(selection, marked, focused, window, cx);
            },
        ).size_full();
        let (frame, label, role) = if output {
            (rect(12., 100., 532., 200., BASE).px(px(5.)), ["Shell output", "Build output"][self.side], Role::Terminal)
        } else {
            let label = if find { ["Shell find", "Build find"] } else { ["Shell input", "Build input"] };
            let frame = rect(12., 310., 532., 42., BASE).rounded(px(6.)).border_1()
                .border_color(rgb(if focused { MINT } else { EDGE }))
                .pl(px(if find { 55. } else { 31. })).pr(px(10.)).py(px(10.))
                .child(caption(11., 9., if find { "Find" } else { ">" }, 14., if focused { MINT } else { MUTED }));
            (frame, label[self.side], Role::TextInput)
        };
        let set_selection = cx.entity();
        frame.id(if output { "output" } else { "input" }).role(role).aria_label(label)
            .track_focus(&self.focus).cursor(CursorStyle::IBeam)
            .on_key_down(cx.listener(Self::key))
            .on_mouse_down(MouseButton::Left, cx.listener(Self::press))
            .on_mouse_up(MouseButton::Left, cx.listener(Self::release))
            .on_mouse_up_out(MouseButton::Left, cx.listener(Self::release))
            .a11y_synthetic_children(move |tree| accessible.accessible(tree, selection, output))
            .on_a11y_action(Action::SetTextSelection, move |data, window, cx| {
                if let Some(ActionData::SetTextSelection(range)) = data {
                    set_selection.update(cx, |field, cx| {
                        if let Some(layout) = &field.layout && let Some(sel) = layout.selection_from_accesskit(range) {
                            field.select(sel, window, cx);
                        }
                    });
                }
            })
            .when(!output, |mut frame| {
                for action in [Action::SetValue, Action::ReplaceSelectedText] {
                    let target = cx.entity();
                    frame = frame.on_a11y_action(action, move |data, window, cx| {
                        if let Some(ActionData::Value(value)) = data {
                            target.update(cx, |field, cx| {
                                let range = if action == Action::SetValue { 0..field.buffer.value.len() }
                                    else { field.buffer.selection.range() };
                                field.replace(range, value, false, None, window, cx);
                            });
                        }
                    });
                }
                frame
            })
            .child(div().size_full().overflow_hidden().child(lines))
    }
}

// GPUI's native text service speaks UTF-16; never split a surrogate pair.
fn byte_at(text: &str, utf16: usize) -> usize {
    let mut n = 0;
    for (byte, ch) in text.char_indices() {
        if n >= utf16 { return byte; }
        n += ch.len_utf16();
    }
    text.len()
}

impl Buffer {
    fn bytes(&self, range: Range<usize>) -> Range<usize> {
        byte_at(&self.value, range.start)..byte_at(&self.value, range.end)
    }

    fn utf16(&self, range: Range<usize>) -> Range<usize> {
        let start = self.value[..range.start].encode_utf16().count();
        start..start + self.value[range].encode_utf16().count()
    }
}

impl EntityInputHandler for Field {
    fn text_for_range(&mut self, range: Range<usize>, adjusted: &mut Option<Range<usize>>,
                      _: &mut Window, _: &mut Context<Self>) -> Option<String> {
        let bytes = self.buffer.bytes(range);
        *adjusted = Some(self.buffer.utf16(bytes.clone()));
        Some(self.buffer.value[bytes].to_owned())
    }

    fn text_length_utf16(&mut self, _: &mut Window, _: &mut Context<Self>) -> Option<usize> {
        Some(self.buffer.value.encode_utf16().count())
    }

    fn selected_text_range(&mut self, _: bool, _: &mut Window, _: &mut Context<Self>) -> Option<UTF16Selection> {
        let selection = self.buffer.selection;
        Some(UTF16Selection { range: self.buffer.utf16(selection.range()), reversed: selection.head < selection.anchor })
    }

    fn set_selected_text_range(&mut self, range: Range<usize>, window: &mut Window, cx: &mut Context<Self>) {
        let bytes = self.buffer.bytes(range);
        self.select(Selection { anchor: bytes.start, head: bytes.end }, window, cx);
    }

    fn marked_text_range(&self, _: &mut Window, _: &mut Context<Self>) -> Option<Range<usize>> {
        self.marked.clone().map(|span| self.buffer.utf16(span))
    }

    fn unmark_text(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        if self.marked.take().is_some() {
            window.notify_text_input_changed(&self.focus);
            self.report_edit();
            cx.notify();
        }
    }

    fn replace_text_in_range(&mut self, range: Option<Range<usize>>, text: &str, window: &mut Window, cx: &mut Context<Self>) {
        let bytes = range.map(|r| self.buffer.bytes(r)).or_else(|| self.marked.take())
            .unwrap_or_else(|| self.buffer.selection.range());
        self.replace(bytes, text, false, None, window, cx);
    }

    fn replace_and_mark_text_in_range(&mut self, range: Option<Range<usize>>, text: &str,
                                      selected: Option<Range<usize>>, window: &mut Window, cx: &mut Context<Self>) {
        let bytes = range.map(|r| self.buffer.bytes(r)).or_else(|| self.marked.take())
            .unwrap_or_else(|| self.buffer.selection.range());
        self.replace(bytes, text, true, selected, window, cx);
    }

    fn bounds_for_range(&mut self, range: Range<usize>, bounds: Bounds<Pixels>,
                        window: &mut Window, _: &mut Context<Self>) -> Option<Bounds<Pixels>> {
        // X11 asks for candidate placement synchronously after preedit, before prepaint.
        let selection = self.buffer.selection;
        let bytes = self.buffer.bytes(range);
        let layout = self.layout(window);
        layout.position(bounds, selection, false);
        Some(layout.editor_bounds(bytes))
    }

    fn selection_bounds_for_range(&mut self, range: Range<usize>, bounds: Bounds<Pixels>,
                                  window: &mut Window, cx: &mut Context<Self>) -> Vec<Bounds<Pixels>> {
        self.bounds_for_range(range, bounds, window, cx).into_iter().collect()
    }

    fn character_index_for_point(&mut self, point: Point<Pixels>, _: &mut Window, _: &mut Context<Self>) -> Option<usize> {
        let offset = self.layout.as_ref()?.locate(point);
        Some(self.buffer.value[..offset].encode_utf16().count())
    }
}
