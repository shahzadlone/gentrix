use eframe::egui::{self, Color32, Event, Key, Rect, RichText, Ui, pos2, vec2};

const CANVAS: Color32 = Color32::from_rgb(13, 17, 16);
const PANEL: Color32 = Color32::from_rgb(22, 28, 26);
const RULE: Color32 = Color32::from_rgb(48, 61, 55);
const INK: Color32 = Color32::from_rgb(239, 247, 243);
const MUTED: Color32 = Color32::from_rgb(159, 179, 169);
const GRAY: Color32 = Color32::from_rgb(82, 97, 91);

fn rect(x: f32, y: f32, w: f32, h: f32) -> Rect {
    Rect::from_min_size(pos2(x, y), vec2(w, h))
}

fn block(ui: &Ui, bounds: Rect, radius: u8, color: Color32) {
    ui.painter().rect_filled(bounds, radius, color);
}

// Vertical coordinates are row centers, shared by labels, dividers and hit areas.
fn label(ui: &mut Ui, x: f32, y: f32, text: &str, size: f32, color: Color32) {
    let bounds = rect(x, y - 16., 1000. - x, 32.);
    let mut line = ui.new_child(egui::UiBuilder::new().max_rect(bounds)
        .layout(egui::Layout::left_to_right(egui::Align::Center)));
    let rich = RichText::new(text).size(size).color(color);
    let rich = if text.starts_with('$') || text == "32 passed" { rich.monospace() } else { rich };
    line.add(egui::Label::new(rich).extend().selectable(false));
}

fn toggle(ui: &mut Ui, bounds: Rect, text: &str, fill: Color32, ink: Color32, state: &mut bool) {
    let button = egui::Button::new(RichText::new(text).size(15.).color(ink))
        .fill(fill).stroke((1., RULE)).corner_radius(7).min_size(bounds.size());
    if ui.put(bounds, button).clicked() {
        *state = !*state;
        ui.ctx().request_repaint();
    }
}

#[derive(Default)]
struct Desk {
    iris: bool,
    inbox: bool,
    wide: bool,
    parked: bool,
    second: bool,
    motion: u8,
}

impl Desk {
    fn rail(&self, ui: &mut Ui, accent: Color32, tint: Color32) {
        for (y, w) in [(25., 23.), (34., 15.), (43., 20.)] {
            block(ui, rect(22., y, w, 5.), 2, accent);
        }
        label(ui, 57., 36., "Gentrix", 24., INK);
        label(ui, 22., 99., "SPACES", 12., MUTED);
        label(ui, 22., 139., "Laptop", 16., INK);
        block(ui, rect(14., 158., 192., 36.), 6, tint);
        label(ui, 44., 176., "Gentrix", 16., accent);
        label(ui, 22., 217., "Studio", 16., INK);
        label(ui, 44., 254., "DefraDB", 16., MUTED);
        block(ui, rect(20., 284., 180., 1.), 0, RULE);
        label(ui, 22., 320., "AGENTS", 12., MUTED);
        let heading = if self.inbox { "Needs attention" } else { "Gents" };
        label(ui, 22., 370., heading, 16., INK);
        let rows = if self.inbox {
            ["Codex needs you", "OMP is running"]
        } else {
            ["Codex", "OMP"]
        };
        for (i, name) in rows.iter().enumerate() {
            let top = 392. + 60. * i as f32;
            let selected = (i == 1) == self.second;
            if selected {
                block(ui, rect(14., top, 192., 56.), 6, tint);
                block(ui, rect(14., top + 9., 3., 38.), 1, accent);
            }
            let x = if self.inbox { 25. } else { 44. };
            let status = if self.inbox { "Parent: Gents" } else if i == 0 { "Needs you" } else { "Running" };
            label(ui, x, top + 17., name, 15., if selected { accent } else { INK });
            label(ui, x, top + 39., status, 13., MUTED);
        }
        block(ui, rect(22., 589., 8., 8.), 4, accent);
        label(ui, 42., 593., "Local workspace", 14., MUTED);
    }

    fn panes(&self, ui: &mut Ui, accent: Color32, tint: Color32) {
        if self.parked {
            label(ui, 248., 110., "PARKED TABS", 13., MUTED);
            block(ui, rect(248., 143., 724., 116.), 9, PANEL);
            label(ui, 272., 179., "Design", 21., accent);
            label(ui, 272., 220., "Terminal  /  Gents     ·     Layout saved", 16., INK);
            return;
        }
        let split = if self.wide { 750. } else { 610. };
        block(ui, rect(split, 72., 1000. - split, 473.), 0, PANEL);
        block(ui, rect(split, 72., 1., 473.), 0, RULE);
        block(ui, rect(220., 128., 780., 1.), 0, RULE);
        label(ui, 244., 100., "Terminal", 18., INK);
        label(ui, split - 75., 100., "main", 14., MUTED);
        label(ui, 244., 166., "$ cargo test", 17., INK);
        label(ui, 244., 202., "32 passed", 17., accent);
        label(ui, 244., 245., "$ _", 17., INK);
        label(ui, 244., 512., "gentrix  /  workspace", 14., MUTED);
        let x = split + 24.;
        label(ui, x, 100., "Gents", 18., INK);
        block(ui, rect(968., 96., 8., 8.), 4, accent);
        label(ui, x, 165., "CODEX", 12., accent);
        label(ui, x, 199., "Review the change", 19., INK);
        label(ui, x, 235., "All checks passed.", 15., MUTED);
        block(ui, rect(x, 263., 159., 34.), 6, tint);
        label(ui, x + 14., 280., "Awaiting review", 15., accent);
        label(ui, x, 512., "2 sub-agents", 14., MUTED);
    }
}

impl eframe::App for Desk {
    fn raw_input_hook(&mut self, _: &egui::Context, input: &mut egui::RawInput) {
        for event in &input.events {
            if let Event::Key { key, pressed: true, modifiers, .. } = event
                && modifiers.is_none()
            {
                match key {
                    Key::J => self.second = !self.second,
                    Key::K => self.motion = (self.motion + 1) % 16,
                    _ => {}
                }
            }
        }
    }

    fn ui(&mut self, ui: &mut Ui, _: &mut eframe::Frame) {
        let (accent, tint) = if self.iris {
            (Color32::from_rgb(188, 146, 255), Color32::from_rgb(49, 39, 66))
        } else {
            (Color32::from_rgb(69, 229, 148), Color32::from_rgb(24, 57, 43))
        };
        block(ui, rect(0., 0., 1000., 640.), 0, CANVAS);
        block(ui, rect(0., 0., 219., 640.), 0, PANEL);
        block(ui, rect(219., 0., 1., 640.), 0, RULE);
        block(ui, rect(0., 71., 1000., 1.), 0, RULE);
        block(ui, rect(0., 545., 1000., 1.), 0, RULE);
        toggle(ui, rect(124., 302., 82., 36.), if self.inbox { "Nested" } else { "Inbox" },
            if self.inbox { tint } else { CANVAS }, accent, &mut self.inbox);
        self.rail(ui, accent, tint);
        block(ui, rect(240., 14., 152., 44.), 7, tint);
        let w = if self.wide { 24. } else { 18. };
        block(ui, rect(254., 26., w, 20.), 2, accent);
        block(ui, rect(258. + w, 26., 36. - w, 20.), 2, accent);
        label(ui, 308., 36., "Design", 17., accent);
        label(ui, 418., 36., "Review", 16., MUTED);
        toggle(ui, rect(830., 16., 142., 40.), if self.iris { "Iris" } else { "Source" },
            tint, accent, &mut self.iris);
        toggle(ui, rect(240., 570., 140., 46.), "Resize", PANEL, INK, &mut self.wide);
        toggle(ui, rect(450., 570., 140., 46.), if self.parked { "Recover" } else { "Park tab" },
            tint, accent, &mut self.parked);
        block(ui, rect(615. + 14. * f32::from(self.motion), 582., 10., 20.), 0, accent);
        block(ui, rect(875., 574., 80., 36.), 0, if self.second { GRAY } else { accent });
        self.panes(ui, accent, tint);
    }
}

fn main() -> eframe::Result {
    let mut options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_position([0., 0.]).with_inner_size([1000., 640.])
            .with_resizable(false).with_decorations(false),
        dithering: false,
        ..Default::default()
    };
    options.glow_options.vsync = false;
    eframe::run_native("Gentrix Lab", options, Box::new(|_| Ok(Box::new(Desk::default()))))
}
