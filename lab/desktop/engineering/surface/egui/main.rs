mod wire;

use eframe::egui::{
    self, Align, Align2, Color32, Context, FontData, FontDefinitions, FontId, Frame, Id, Key,
    Modifiers, Rect, RichText, TextEdit, TextureHandle, TextureOptions, Ui, pos2, vec2,
};
use std::{io, process::Command};
use wire::{Inbox, Updates, View, emit};

const CANVAS: Color32 = Color32::from_gray(11);
const PANEL: Color32 = Color32::from_gray(20);
const RULE: Color32 = Color32::from_gray(54);
const INK: Color32 = Color32::from_rgb(239, 242, 240);
const MUTED: Color32 = Color32::from_rgb(161, 171, 166);
const MINT: Color32 = Color32::from_rgb(60, 228, 135);
const NAMES: [&str; 2] = ["Shell", "Build"];

fn install_cjk(ctx: &Context) -> io::Result<()> {
    // Fontconfig returns a face index as well as a path for Noto's TTCs.
    let found = Command::new("fc-match")
        .args(["-f", "%{file}\n%{index}", "Noto Sans Mono CJK SC:charset=4e2d"])
        .output()?;
    let result = String::from_utf8_lossy(&found.stdout);
    let (path, index) = result.split_once('\n').ok_or(io::ErrorKind::NotFound)?;
    let mut font = FontData::from_owned(std::fs::read(path)?);
    font.index = index.parse().map_err(|_| io::ErrorKind::InvalidData)?;
    let mut fonts = FontDefinitions::default();
    fonts.font_data.insert("cjk".into(), font.into());
    for family in fonts.families.values_mut() {
        family.push("cjk".into());
    }
    ctx.set_fonts(fonts);
    Ok(())
}

fn rect(x: f32, y: f32, w: f32, h: f32) -> Rect {
    Rect::from_min_size(pos2(x, y), vec2(w, h))
}

fn label(ui: &mut Ui, x: f32, y: f32, width: f32, text: &str, size: f32, color: Color32) {
    let mut line = ui.new_child(egui::UiBuilder::new()
        .max_rect(rect(x, y - 14., width, 28.))
        .layout(egui::Layout::left_to_right(Align::Center)));
    let text = RichText::new(text).size(size).color(color);
    line.add(egui::Label::new(text).truncate().selectable(false));
}

fn chrome(ui: &mut Ui) {
    ui.painter().rect_filled(ui.max_rect(), 0, CANVAS);
    for (y, width) in [(18., 23.), (26., 15.), (34., 20.)] {
        ui.painter().rect_filled(rect(112., y, width, 4.), 2, MINT);
    }
    label(ui, 146., 28., 90., "Gentrix", 21., INK);
    label(ui, 233., 28., 16., "/", 18., MUTED);
    label(ui, 258., 28., 180., "Ridgeline", 19., INK);
    ui.painter().circle_filled(pos2(978., 28.), 4., MINT);
    label(ui, 991., 28., 93., "SPACE  01", 13., INK);
    ui.painter().rect_filled(rect(1082., 20., 1., 16.), 0, RULE);
    label(ui, 1105., 28., 127., "egui + AccessKit", 15., MUTED);
    for (x, key, offset, action) in [
        (112., "Enter", 45., "Send"), (234., "Ctrl + F", 57., "Find"),
        (364., "Esc", 32., "Restore draft"), (539., "PgUp / PgDn", 94., "History"),
        (1068., "Ctrl + C", 60., "Copy selection"),
    ] {
        label(ui, x, 878., offset, key, 14., INK);
        label(ui, x + offset, 878., 104., action, 14., MUTED);
    }
}

#[derive(Default)]
struct Pane {
    view: View,
    draft: String,
    find: Option<String>,
    title: String,
    texture: Option<TextureHandle>,
}

impl Pane {
    fn update(&mut self, ctx: &Context, updates: Updates) {
        if let Some(view) = updates.view {
            self.view = view;
        }
        if let Some(title) = updates.title {
            self.title = title;
        }
        if let Some(image) = updates.image {
            match &mut self.texture {
                Some(texture) => texture.set(image, TextureOptions::NEAREST),
                None => self.texture = Some(ctx.load_texture("guest", image, TextureOptions::NEAREST)),
            }
        }
    }

    fn terminal(&self, ui: &mut Ui, side: usize, x: f32) {
        let marker = self.view.marker;
        let step = (marker.r() / 8) % 64;
        let p = ui.painter();
        p.rect_filled(rect(x + 2., 56., 556., 304.), 8, PANEL);
        p.rect_filled(rect(x + 16., 86., 486., 2.), 1, RULE);
        p.rect_filled(rect(x + 16. + f32::from(step) * 6., 85., 24., 5.), 0, marker);
        p.rect_filled(rect(x + 508., 66., 16., 16.), 0, marker);
        label(ui, x + 16., 72., 58., NAMES[side], 17., INK);
        label(ui, x + 80., 73., 412., &self.view.status, 14., MINT);

        // Keep all ten logical rows intact, even if one is wider than the pane.
        // A borrowed &str selects egui's read-only TextBuffer, including AccessKit text runs.
        let mut layout = |ui: &Ui, text: &dyn egui::TextBuffer, _: f32| {
            let mut job = egui::text::LayoutJob::simple(
                text.as_str().to_owned(), FontId::monospace(14.), INK, f32::INFINITY,
            );
            job.sections[0].format.line_height = Some(19.);
            job.keep_trailing_whitespace = true;
            ui.fonts_mut(|fonts| fonts.layout_job(job))
        };
        let bounds = rect(x + 16., 100., 528., 200.);
        let id = Id::unique(("transcript", side));
        let mut output = self.view.transcript.as_str();
        let field = TextEdit::multiline(&mut output).id(id).frame(Frame::NONE)
            .font(FontId::monospace(14.)).align(Align2::LEFT_TOP)
            .desired_width(bounds.width()).min_size(bounds.size()).layouter(&mut layout);
        let mut region = ui.new_child(egui::UiBuilder::new().max_rect(bounds));
        region.set_clip_rect(bounds);
        region.add(field);
        ui.ctx().accesskit_node_builder(id, |node| {
            node.set_label(["Shell output", "Build output"][side]);
        });
    }

    fn editor_id(&self, side: usize) -> Id {
        // Distinct cursor and undo histories keep the query out of the saved draft.
        Id::unique(("entry", side, self.find.is_some()))
    }

    fn shortcuts(&mut self, ui: &Ui, side: usize) {
        if !ui.memory(|mem| mem.has_focus(self.editor_id(side))) {
            return;
        }
        ui.input_mut(|input| {
            for (key, delta) in [(Key::PageUp, -1), (Key::PageDown, 1)] {
                for _ in 0..input.count_and_consume_key(Modifiers::NONE, key) {
                    emit(format_args!("page {side} {delta}"));
                }
            }
        });
        if self.find.is_none() && ui.input_mut(|i| i.consume_key(Modifiers::COMMAND, Key::F)) {
            self.find = Some(String::new());
            TextEdit::store_state(ui.ctx(), self.editor_id(side), Default::default());
        } else if self.find.is_some() && ui.input_mut(|i| i.consume_key(Modifiers::NONE, Key::Escape)) {
            self.find = None;
        } else {
            return;
        }
        ui.memory_mut(|mem| mem.request_focus(self.editor_id(side)));
    }

    fn editor(&mut self, ui: &mut Ui, side: usize, x: f32) {
        self.shortcuts(ui, side);
        let id = self.editor_id(side);
        let searching = self.find.is_some();
        let text = self.find.as_mut().unwrap_or(&mut self.draft);
        let bounds = rect(x + 12., 310., 532., 42.);
        let focused = ui.memory(|mem| mem.has_focus(id));
        let frame = Frame::NONE.fill(CANVAS).corner_radius(6).inner_margin(10)
            .stroke((1., if focused { MINT } else { RULE }));
        let field = TextEdit::singleline(text).id(id).frame(frame)
            .prefix(RichText::new(if searching { "Find" } else { "$" }).monospace().color(MINT))
            .align(Align2::LEFT_CENTER).font(FontId::monospace(15.)).text_color(INK)
            .desired_width(bounds.width()).min_size(bounds.size()).return_key(None)
            .event_filter(egui::EventFilter {
                horizontal_arrows: true, vertical_arrows: true, escape: true, tab: false,
            });
        let response = ui.place(bounds, field);
        ui.ctx().accesskit_node_builder(id, |node| {
            if searching {
                node.set_role(egui::Role::SearchInput);
                node.set_label(["Find in Shell", "Find in Build"][side]);
            } else {
                node.set_label(["Shell input", "Build input"][side]);
            }
        });
        if response.changed() && !searching {
            emit(format_args!("edit {side} {text}"));
        }
        if response.has_focus() && ui.input_mut(|i| i.consume_key(Modifiers::NONE, Key::Enter)) {
            if searching {
                emit(format_args!("find {side} {text}"));
            } else {
                emit(format_args!("send {side} {text}"));
                text.clear();
                TextEdit::store_state(ui.ctx(), id, Default::default());
                ui.ctx().request_repaint();
            }
        }
    }

    fn guest(&self, ui: &mut Ui, side: usize, x: f32) {
        label(ui, x + 16., 385., 442., &self.title, 17., INK);
        label(ui, x + 476., 385., 76., ["GUEST  01", "GUEST  02"][side], 12., MUTED);
        let bounds = rect(x, 408., 560., 448.);
        if let Some(texture) = &self.texture {
            ui.painter().image(texture.id(), bounds, Rect::from_min_max(pos2(0., 0.), pos2(1., 1.)), Color32::WHITE);
            let id = Id::unique(("guest", side));
            let response = ui.interact(bounds, id, egui::Sense::click());
            ui.ctx().accesskit_node_builder(id, |node| {
                node.set_role(egui::Role::Image);
                node.set_label(self.title.as_str());
            });
            if response.clicked() && let Some(pos) = response.interact_pointer_pos() {
                response.request_focus();
                let local = pos - bounds.min;
                emit(format_args!("guest {side} {} {}", local.x as usize, local.y as usize));
            }
            if response.has_focus() {
                ui.input(|input| {
                    for event in &input.events {
                        if let egui::Event::Key { key, pressed: true, modifiers, .. } = event
                            && modifiers.is_none()
                            && let [letter] = key.name().as_bytes()
                            && letter.is_ascii_alphabetic()
                        {
                            let ch = char::from(letter.to_ascii_lowercase());
                            emit(format_args!("guestkey {side} {ch}"));
                        }
                    }
                });
            }
        } else {
            ui.painter().rect_filled(bounds, 0, PANEL);
        }
    }
}

struct Desk {
    inbox: Inbox,
    panes: [Pane; 2],
}

impl eframe::App for Desk {
    fn ui(&mut self, ui: &mut Ui, _: &mut eframe::Frame) {
        let updates = std::mem::take(&mut *self.inbox.lock().unwrap());
        chrome(ui);
        for (side, (pane, pending)) in self.panes.iter_mut().zip(updates).enumerate() {
            let x = 112. + side as f32 * 560.;
            pane.update(ui.ctx(), pending);
            pane.guest(ui, side, x);
        }
        for (side, pane) in self.panes.iter_mut().enumerate() {
            let x = 112. + side as f32 * 560.;
            pane.terminal(ui, side, x);
            pane.editor(ui, side, x);
        }
    }
}

fn main() -> eframe::Result {
    let mut options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_position([0., 0.]).with_inner_size([1344., 900.])
            .with_resizable(false).with_decorations(false),
        dithering: false,
        ..Default::default()
    };
    options.glow_options.vsync = false;
    eframe::run_native("Gentrix · egui", options, Box::new(|cc| {
        let ctx = &cc.egui_ctx;
        ctx.set_pixels_per_point(1.);
        if let Err(error) = install_cjk(ctx) {
            eprintln!("CJK fallback unavailable: {error}");
        }
        let mut visuals = egui::Visuals::dark();
        visuals.text_cursor.stroke.color = MINT;
        visuals.selection.bg_fill = Color32::from_rgb(27, 85, 57);
        visuals.selection.stroke.color = INK;
        ctx.set_visuals(visuals);
        let panes = ["Browser", "Gents"].map(|title| Pane { title: title.into(), ..Pane::default() });
        ctx.memory_mut(|mem| mem.request_focus(panes[0].editor_id(0)));
        Ok(Box::new(Desk { inbox: wire::listen(ctx.clone()), panes }))
    }))
}
