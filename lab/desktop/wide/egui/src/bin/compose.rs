use eframe::egui::{
    self, Align2, Color32, Event, FontId, ImeEvent, Rect, Shadow, StrokeKind, Ui, pos2, vec2,
};
use std::io::{self, Write};

const MINT: Color32 = Color32::from_rgb(0x41, 0xe5, 0x8c);
const BODY: Color32 = Color32::from_rgb(0xe6, 0xf5, 0xf0);

fn rgb(value: u32) -> Color32 {
    Color32::from_rgb((value >> 16) as u8, (value >> 8) as u8, value as u8)
}

fn rect(x: f32, y: f32, width: f32, height: f32) -> Rect {
    Rect::from_min_size(pos2(x, y), vec2(width, height))
}

fn card(ui: &Ui) {
    let p = ui.painter();
    p.rect_filled(ui.max_rect(), 0, rgb(0x070d10));
    let panel = rect(48., 48., 744., 324.);
    let shadow = Shadow {
        offset: [0, 12],
        blur: 56,
        spread: 2,
        color: Color32::from_black_alpha(160),
    };
    p.add(shadow.as_shape(panel, 24));
    p.rect(
        panel,
        24,
        rgb(0x101c20),
        (1., rgb(0x305349)),
        StrokeKind::Inside,
    );

    let title = p.text(
        pos2(90., 97.),
        Align2::LEFT_CENTER,
        "Gentrix",
        FontId::proportional(26.),
        BODY,
    );
    p.text(
        pos2(title.right() + 12., 98.),
        Align2::LEFT_CENTER,
        "/  egui",
        FontId::proportional(21.),
        rgb(0x94b4af),
    );
    p.rect(
        rect(654., 81., 96., 32.),
        16,
        rgb(0x133329),
        (1., rgb(0x235340)),
        StrokeKind::Inside,
    );
    p.circle_filled(pos2(674., 97.), 4., MINT);
    p.text(
        pos2(688., 97.),
        Align2::LEFT_CENTER,
        "Ready",
        FontId::proportional(15.),
        rgb(0x90f2bc),
    );
    p.hline(90.0..=750., 134., (1., rgb(0x24373a)));
}

fn message_field(ui: &mut Ui, message: &mut String) -> egui::Response {
    let mut row = ui.new_child(
        egui::UiBuilder::new()
            .max_rect(rect(90., 150., 660., 32.))
            .layout(egui::Layout::left_to_right(egui::Align::Center)),
    );
    let label = row.add(
        egui::Label::new(egui::RichText::new("Message").size(18.).color(BODY)).selectable(false),
    );
    let bounds = rect(90., 190., 660., 58.);
    let field = egui::TextEdit::singleline(message)
        .font(FontId::proportional(21.))
        .text_color(BODY)
        .min_size(bounds.size())
        .frame(
            egui::Frame::NONE
                .fill(rgb(0x091216))
                .corner_radius(12)
                .inner_margin(egui::Margin::symmetric(18, 0)),
        );
    let response = ui.place(bounds, field).labelled_by(label.id);
    let p = ui.painter();
    let border = if response.has_focus() {
        p.rect_stroke(
            bounds.expand(2.),
            14,
            (4., rgb(0x183e31)),
            StrokeKind::Middle,
        );
        MINT
    } else if response.hovered() {
        rgb(0x679e8d)
    } else {
        rgb(0x3a5959)
    };
    p.rect_stroke(bounds, 12, (1., border), StrokeKind::Inside);
    response
}

fn indicator(ui: &Ui, active: bool, duration: f32) {
    let t = ui.ctx().animate_bool_with_time_and_easing(
        egui::Id::unique("message indicator"),
        active,
        duration,
        |t| t * t * (3. - 2. * t),
    );
    let center = pos2(110. + 620. * t, 312.);
    let p = ui.painter();
    p.rect_filled(rect(110., 309., 620., 6.), 3, rgb(0x293e45));
    let glow = Shadow {
        offset: [0, 0],
        blur: 22,
        spread: 4,
        color: MINT.gamma_multiply(0.32),
    };
    p.add(glow.as_shape(Rect::from_center_size(center, vec2(20., 20.)), 10));
    p.circle_filled(center, 10., MINT);
    p.circle_stroke(center, 9.5, (1., rgb(0x92f7b8)));
}

// TextEdit keeps transient IME text in its own editable buffer. A commit can
// follow a preedit in the same pass; only report the widget's resulting value.
fn has_preedit(ui: &Ui) -> bool {
    ui.input(|input| {
        input
            .events
            .iter()
            .rev()
            .find_map(|event| match event {
                Event::Ime(ImeEvent::Preedit { text, .. }) => Some(!text.is_empty()),
                Event::Ime(ImeEvent::Commit(_)) | Event::Text(_) | Event::Paste(_) | Event::Cut => {
                    Some(false)
                }
                _ => None,
            })
            .unwrap_or(false)
    })
}

struct Compose {
    message: String,
    committed: String,
    duration: f32,
}

impl eframe::App for Compose {
    fn ui(&mut self, ui: &mut Ui, _: &mut eframe::Frame) {
        card(ui);
        let field = message_field(ui, &mut self.message);
        if field.changed() && self.message != self.committed && !has_preedit(ui) {
            self.committed.clone_from(&self.message);
            println!("EDIT:{}", self.committed);
            io::stdout().flush().unwrap();
        }
        indicator(ui, !self.message.is_empty(), self.duration);
    }
}

fn main() -> eframe::Result {
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_position([0., 0.])
            .with_inner_size([840., 420.])
            .with_resizable(false)
            .with_decorations(false),
        dithering: false,
        ..Default::default()
    };
    let reduced = std::env::var("GENTRIX_REDUCE").as_deref() == Ok("1");
    eframe::run_native(
        "Gentrix",
        options,
        Box::new(move |cc| {
            let mut visuals = egui::Visuals::dark();
            visuals.selection.bg_fill = rgb(0x225e49);
            visuals.selection.stroke.color = MINT;
            visuals.text_cursor.stroke.color = MINT;
            visuals.text_cursor.blink = !reduced;
            cc.egui_ctx.set_visuals(visuals);
            Ok(Box::new(Compose {
                message: String::new(),
                committed: String::new(),
                duration: if reduced { 0. } else { 0.45 },
            }))
        }),
    )
}
