#[path = "../../../../matrix/frame.rs"]
mod frame;

use eframe::egui::{self, Color32, Key, Rect, TextureHandle, TextureOptions, Ui, pos2, vec2};
use std::sync::mpsc;

const MINT: u32 = 0x55ed9d;
const BODY: u32 = 0xdbe8e1;
const MUTED: u32 = 0x9ec6b2;
const RAIL: u32 = 0x0c1512;

fn rgb(value: u32) -> Color32 {
    Color32::from_rgb((value >> 16) as u8, (value >> 8) as u8, value as u8)
}

fn rect(x: f32, y: f32, width: f32, height: f32) -> Rect {
    Rect::from_min_size(pos2(x, y), vec2(width, height))
}

fn fill(ui: &Ui, bounds: Rect, color: u32) {
    ui.painter().rect_filled(bounds, 0, rgb(color));
}

// Keep each row a native label, with an independent clip at the split edge.
fn label(ui: &mut Ui, bounds: Rect, text: &str, size: f32, color: u32) {
    let rich = egui::RichText::new(text).size(size).color(rgb(color));
    row_label(ui, bounds, if size >= 17.0 { rich.strong() } else { rich });
}

fn row_label(ui: &mut Ui, bounds: Rect, rich: egui::RichText) {
    let mut row = ui.new_child(
        egui::UiBuilder::new()
            .max_rect(bounds)
            .layout(egui::Layout::left_to_right(egui::Align::Center)),
    );
    row.shrink_clip_rect(bounds);
    row.add(egui::Label::new(rich).extend().selectable(false));
}

fn draw_rail(ui: &mut Ui, agents: &[String; 4]) {
    fill(ui, rect(0., 0., 224., 900.), RAIL);
    label(ui, rect(20., 0., 190., 60.), "Gentrix", 22., MINT);
    label(ui, rect(20., 80., 190., 24.), "SPACES", 12., MUTED);
    label(ui, rect(20., 110., 190., 34.), "Laptop", 15., BODY);
    ui.painter()
        .rect_filled(rect(12., 148., 200., 36.), 6, rgb(0x193a2b));
    label(ui, rect(38., 148., 170., 36.), "Ridgeline", 15., MINT);
    label(ui, rect(20., 218., 190., 24.), "AGENTS", 12., MUTED);
    for (i, agent) in agents.iter().enumerate() {
        label(
            ui,
            rect(20., 250. + 40. * i as f32, 196., 36.),
            agent,
            14.,
            BODY,
        );
    }
    label(ui, rect(20., 854., 194., 32.), "Enter   View", 13., MUTED);
}

fn draw_pane(
    ui: &mut Ui,
    bounds: Rect,
    pane: &frame::Pane,
    image: Option<&TextureHandle>,
    background: u32,
) {
    if let Some(texture) = image {
        ui.painter()
            .image(texture.id(), bounds, rect(0., 0., 1., 1.), Color32::WHITE);
        return;
    }
    fill(ui, bounds, background);
    fill(
        ui,
        rect(bounds.left(), bounds.top(), bounds.width(), 3.),
        0x41e58c,
    );
    let row = |y, h| rect(bounds.left() + 16., y, bounds.width() - 32., h);
    label(ui, row(74., 36.), &pane.title, 17., MINT);
    for (i, line) in pane.lines.iter().enumerate() {
        let color = if matches!(i, 0 | 5) { MINT } else { BODY };
        label(ui, row(119. + i as f32 * 38., 34.), line, 15., color);
    }
}

fn draw_terminal(ui: &mut Ui, frame: &frame::Frame) {
    fill(ui, rect(224., 508., 1120., 392.), 0x080e0c);
    label(ui, rect(240., 508., 1088., 44.), &frame.terminal, 15., MINT);
    for (i, line) in frame.rows.iter().enumerate() {
        let text = egui::RichText::new(line)
            .monospace()
            .size(14.)
            .color(rgb(BODY));
        row_label(ui, rect(240., 552. + 21. * i as f32, 1088., 21.), text);
    }
    fill(ui, rect(224., 858., 1120., 42.), RAIL);
    label(
        ui,
        rect(240., 858., 1088., 42.),
        "1/2  Session      3/4  Vim / Codex      Enter  View      ← →  Resize      F8  Park",
        14.,
        MUTED,
    );
}

struct Workspace {
    frames: mpsc::Receiver<frame::Frame>,
    current: Option<frame::Frame>,
    images: [Option<TextureHandle>; 2],
    last_frame: Option<std::time::Instant>,
}

impl Workspace {
    fn new(ctx: egui::Context) -> Self {
        let (tx, frames) = mpsc::sync_channel(1);
        std::thread::spawn(move || {
            frame::read(|frame| {
                if tx.send(frame).is_err() {
                    return false;
                }
                ctx.request_repaint();
                true
            });
            ctx.send_viewport_cmd(egui::ViewportCommand::Close);
        });
        Self {
            frames,
            current: None,
            images: [None, None],
            last_frame: None,
        }
    }

    fn present(&mut self, ctx: &egui::Context, mut frame: frame::Frame) {
        let left = frame.split as usize;
        for (slot, (pane, width)) in self
            .images
            .iter_mut()
            .zip([(&mut frame.left, left), (&mut frame.right, 1120 - left)])
        {
            if pane.rgba.is_empty() {
                *slot = None;
                continue;
            }
            // The protocol guarantees opaque pixels, so no alpha conversion is needed.
            let image = egui::ColorImage::from_rgba_premultiplied(
                [width, 448],
                &std::mem::take(&mut pane.rgba),
            );
            if let Some(texture) = slot {
                texture.set(image, TextureOptions::NEAREST);
            } else {
                *slot = Some(ctx.load_texture("session", image, TextureOptions::NEAREST));
            }
        }
        self.current = Some(frame);
    }
}

fn key_down(key: Key) {
    let name = key.name();
    if let [letter @ b'A'..=b'Z'] = name.as_bytes() {
        frame::send(char::from(letter.to_ascii_lowercase()).encode_utf8(&mut [0; 4]));
        return;
    }
    frame::send(match key {
        Key::Num1 => "1",
        Key::Num2 => "2",
        Key::Num3 => "3",
        Key::Num4 => "4",
        Key::Tab => "tab",
        Key::ArrowLeft => "left",
        Key::ArrowRight => "right",
        Key::ArrowUp => "up",
        Key::ArrowDown => "down",
        Key::F8 => "f8",
        Key::F9 => "f9",
        Key::Backspace => "backspace",
        Key::Enter => "enter",
        Key::Space => "space",
        _ => return,
    });
}

impl eframe::App for Workspace {
    fn raw_input_hook(&mut self, _: &egui::Context, input: &mut egui::RawInput) {
        for event in &input.events {
            match event {
                egui::Event::Key {
                    key, pressed: true, ..
                } => key_down(*key),
                egui::Event::PointerButton {
                    pos,
                    pressed: true,
                    button: egui::PointerButton::Primary,
                    ..
                } => {
                    frame::send(&format!("click {} {}", pos.x as i32, pos.y as i32));
                }
                _ => {}
            }
        }
    }

    fn ui(&mut self, ui: &mut Ui, _: &mut eframe::Frame) {
        if let Some(frame) = self.frames.try_iter().last() {
            self.present(ui.ctx(), frame);
            self.last_frame = Some(std::time::Instant::now());
        }
        // A worker wake during the preceding swap can be coalesced with that
        // swap. Keep the next pass scheduled during a burst, then go idle.
        if self
            .last_frame
            .is_some_and(|at| at.elapsed().as_millis() < 50)
        {
            ui.ctx()
                .request_repaint_after(std::time::Duration::from_millis(8));
        }
        let Some(frame) = &self.current else { return };
        draw_rail(ui, &frame.agents);
        fill(ui, rect(224., 0., 1120., 60.), 0x101b17);
        label(ui, rect(240., 0., 496., 60.), &frame.title, 18., BODY);
        label(ui, rect(752., 0., 536., 60.), &frame.status, 14., MUTED);
        fill(
            ui,
            rect(1304., 16., 24., 24.),
            if frame.pulse { 0x41e58c } else { 0x76b7ff },
        );
        let split = frame.split as f32;
        draw_pane(
            ui,
            rect(224., 60., split, 448.),
            &frame.left,
            self.images[0].as_ref(),
            0x101916,
        );
        draw_pane(
            ui,
            rect(224. + split, 60., 1120. - split, 448.),
            &frame.right,
            self.images[1].as_ref(),
            RAIL,
        );
        fill(ui, rect(224. + split, 60., 1., 448.), 0x345044);
        draw_terminal(ui, frame);
    }
}

fn main() -> eframe::Result {
    let mut options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_position([0., 0.])
            .with_inner_size([1344., 900.])
            .with_resizable(false)
            .with_decorations(false),
        dithering: false,
        ..Default::default()
    };
    options.glow_options.vsync = false;
    eframe::run_native(
        "Gentrix",
        options,
        Box::new(|cc| Ok(Box::new(Workspace::new(cc.egui_ctx.clone())))),
    )
}
