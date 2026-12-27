mod chrome;
mod wire;

use chrome::*;
use eframe::egui::{
    self, Align2, Color32, Context, Event, FontData, FontDefinitions, FontId, Frame, Id, Key,
    Modifiers, PointerButton, Rect, RichText, TextEdit, TextureHandle, TextureOptions, Ui, pos2,
};
use std::{io, process::Command, time::{Duration, Instant}};
use wire::{Inbox, Motion, View, emit};

fn install_cjk(ctx: &Context) -> io::Result<()> {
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

#[derive(Default)]
struct Pane {
    view: View,
    draft: String,
    texture: Option<TextureHandle>,
}

impl Pane {
    fn terminal(&mut self, ui: &mut Ui, side: usize, x: f32) {
        let p = ui.painter();
        panel(p, rect(x + 2., 138., 556., 260.), 8, PANEL, RULE);
        p.rect_filled(rect(x + 3., 173., 554., 1.), 0, RULE);
        for i in 0..3 {
            for j in 0..2 {
                p.circle_filled(pos2(x + 15. + j as f32 * 5., 151. + i as f32 * 5.), 1., MUTED);
            }
        }
        label(ui, x + 32., 155., 60., ["Shell", "Build"][side], 16., INK);
        label(ui, x + 98., 155., 294., &self.view.status, 14., MINT);
        label(ui, x + 442., 155., 100., "TERMINAL", 11., MUTED);

        // A borrowed &str gives egui a read-only TextBuffer: selection and
        // AccessKit text runs refer to the same unmodified ten logical lines.
        let mut layout = |ui: &Ui, text: &dyn egui::TextBuffer, _: f32| {
            let mut job = egui::text::LayoutJob::simple(
                text.as_str().to_owned(), FontId::monospace(14.), INK, f32::INFINITY,
            );
            job.sections[0].format.line_height = Some(17.);
            job.keep_trailing_whitespace = true;
            ui.fonts_mut(|fonts| fonts.layout_job(job))
        };
        let bounds = rect(x + 14., 176., 532., 175.);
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

        let id = Id::unique(("entry", side));
        let bounds = rect(x + 10., 355., 540., 36.);
        let focused = ui.memory(|mem| mem.has_focus(id));
        let frame = Frame::NONE.fill(CANVAS).corner_radius(6).inner_margin(8)
            .stroke((1., if focused { MINT } else { RULE }));
        let field = TextEdit::singleline(&mut self.draft).id(id).frame(frame)
            .prefix(RichText::new("$").monospace().color(MINT))
            .align(Align2::LEFT_CENTER).font(FontId::monospace(15.)).text_color(INK)
            .desired_width(bounds.width()).min_size(bounds.size()).return_key(None);
        let response = ui.place(bounds, field);
        ui.ctx().accesskit_node_builder(id, |node| {
            node.set_label(["Shell input", "Build input"][side]);
        });
        if response.changed() {
            emit(format_args!("edit {side} {}", self.draft));
        }
        if response.has_focus() && ui.input_mut(|i| i.consume_key(Modifiers::NONE, Key::Enter)) {
            emit(format_args!("send {side} {}", self.draft));
            self.draft.clear();
            TextEdit::store_state(ui.ctx(), id, Default::default());
            ui.ctx().request_repaint();
        }
    }

    fn guest(&self, ui: &mut Ui, side: usize, x: f32) {
        let name = ["Browser", "Gents"][side];
        let p = ui.painter();
        p.rect_filled(rect(x + 2., 402., 556., 34.), 6, PANEL);
        p.circle_filled(pos2(x + 17., 419.), 3., MINT);
        label(ui, x + 30., 418., 160., name, 16., INK);
        label(ui, x + 442., 418., 100., ["GUEST  01", "GUEST  02"][side], 11., MUTED);
        let bounds = rect(x, 436., 560., 448.);
        if let Some(texture) = &self.texture {
            ui.painter().image(texture.id(), bounds, Rect::from_min_max(pos2(0., 0.), pos2(1., 1.)), Color32::WHITE);
        } else {
            ui.painter().rect_filled(bounds, 0, PANEL);
        }
        let id = Id::unique(("guest", side));
        let response = ui.interact(bounds, id, egui::Sense::click());
        ui.ctx().accesskit_node_builder(id, |node| {
            node.set_role(egui::Role::Image);
            node.set_label(name);
        });
        if response.clicked() && let Some(pos) = response.interact_pointer_pos()
            && bounds.contains(pos) && pos.x < bounds.right() && pos.y < bounds.bottom()
        {
            response.request_focus();
            let local = pos - bounds.min;
            emit(format_args!("guest {side} {} {}", local.x as usize, local.y as usize));
        }
        if response.has_focus() {
            ui.input(|input| {
                for event in &input.events {
                    if let Event::Key { key, pressed: true, modifiers, .. } = event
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
    }
}

struct Desk {
    inbox: Inbox,
    panes: [Pane; 2],
    motion: Motion,
    held: bool,
    last_update: Option<Instant>,
}

impl Desk {
    fn receive(&mut self, ctx: &Context) {
        let updates = std::mem::take(&mut *self.inbox.lock().unwrap());
        // Keep the event loop awake for the tail of a burst. A worker wake
        // during presentation can be coalesced with the frame already in flight.
        if updates.motion.is_some() || updates.views.iter().any(Option::is_some)
            || updates.images.iter().any(Option::is_some) {
            self.last_update = Some(Instant::now());
        }
        if self.last_update.is_some_and(|t| t.elapsed() < Duration::from_millis(50)) {
            ctx.request_repaint_after(Duration::from_millis(8));
        }
        if let Some(motion) = updates.motion {
            if motion.parking > 0 && self.motion.parking == 0 {
                self.held = false;
                ctx.memory_mut(|mem| {
                    if let Some(id) = mem.focused() {
                        mem.surrender_focus(id);
                    }
                });
            }
            self.motion = motion;
        }
        for ((pane, view), image) in self.panes.iter_mut().zip(updates.views).zip(updates.images) {
            if let Some(view) = view {
                pane.view = view;
            }
            if let Some(image) = image {
                match &mut pane.texture {
                    Some(texture) => texture.set(image, TextureOptions::NEAREST),
                    None => pane.texture = Some(ctx.load_texture("guest", image, TextureOptions::NEAREST)),
                }
            }
        }
    }

    fn controls(&mut self, ui: &Ui) {
        // Inspect pointer events in order: the grab protocol has no widget
        // drag threshold, and an entire gesture may arrive in one UI pass.
        ui.input(|input| {
            for event in &input.events {
                match event {
                    Event::Key { key: Key::F8, pressed: true, repeat: false, .. } => emit(format_args!("park")),
                    Event::Key { key: Key::Escape, pressed: true, repeat: false, .. } => {
                        self.held = false;
                        emit(format_args!("cancel"));
                    }
                    Event::PointerButton { pos, button: PointerButton::Primary, pressed: true, .. }
                        if self.motion.parking == 0 && rect(212., 138., 559., 35.).contains(*pos) => {
                        self.held = true;
                        emit(format_args!("grab {} {}", pos.x as i32, pos.y as i32));
                    }
                    Event::PointerMoved(pos) if self.held => {
                        emit(format_args!("drag {} {}", pos.x as i32, pos.y as i32));
                    }
                    Event::PointerButton { pos, button: PointerButton::Primary, pressed: false, .. } if self.held => {
                        self.held = false;
                        emit(format_args!("drop {} {}", pos.x as i32, pos.y as i32));
                    }
                    _ => {}
                }
            }
        });
    }
}

impl eframe::App for Desk {
    fn ui(&mut self, ui: &mut Ui, _: &mut eframe::Frame) {
        self.receive(ui.ctx());
        self.controls(ui);
        surround(ui, &self.motion);
        if self.motion.parking == 0 {
            for (side, pane) in self.panes.iter_mut().enumerate() {
                let x = 212. + side as f32 * 560.;
                pane.guest(ui, side, x);
                pane.terminal(ui, side, x);
            }
        } else {
            parking(ui, &self.motion, &self.panes);
        }
        effects(ui, &self.motion);
        if self.motion.parking == 0 {
            for (side, pane) in self.panes.iter().enumerate() {
                ui.painter().rect_filled(rect(620. + side as f32 * 560., 148., 16., 16.), 0, pane.view.marker);
            }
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
        install_cjk(ctx)?;
        let mut visuals = egui::Visuals::dark();
        visuals.text_cursor.stroke.color = MINT;
        visuals.text_cursor.blink = false;
        visuals.selection.bg_fill = Color32::from_rgb(27, 85, 57);
        visuals.selection.stroke.color = INK;
        ctx.set_visuals(visuals);
        ctx.memory_mut(|mem| mem.request_focus(Id::unique(("entry", 0_usize))));
        Ok(Box::new(Desk {
            inbox: wire::listen(ctx.clone()), panes: Default::default(),
            motion: Motion::default(), held: false, last_update: None,
        }))
    }))
}
