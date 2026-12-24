#[path = "../../protocol.rs"]
mod protocol;

use eframe::egui::{self, Color32, FontId, Key, Rect, TextureOptions, pos2, vec2};
use std::sync::{Arc, mpsc};

struct Presenter {
    pages: mpsc::Receiver<protocol::Page>,
    selected: usize,
    labels: Vec<Arc<egui::Galley>>,
    image: Option<egui::TextureHandle>,
}

impl Presenter {
    fn new(ctx: egui::Context) -> Self {
        let (tx, pages) = mpsc::sync_channel(1);
        std::thread::spawn(move || {
            protocol::read(|page| {
                if tx.send(page).is_err() {
                    return false;
                }
                ctx.request_repaint();
                true
            });
            ctx.send_viewport_cmd(egui::ViewportCommand::Close);
        });
        Self {
            pages,
            selected: 0,
            labels: Vec::new(),
            image: None,
        }
    }

    fn update_page(&mut self, painter: &egui::Painter, page: protocol::Page) {
        self.selected = page.selected;
        self.labels.clear();
        self.labels.extend(page.lines.into_iter().skip(1).map(|text| {
            painter.layout_no_wrap(text, FontId::monospace(16.0), Color32::PLACEHOLDER)
        }));
        if let Some(rgba) = page.image {
            let pixels = egui::ColorImage::from_rgba_unmultiplied([320, 400], &rgba);
            if let Some(texture) = &mut self.image {
                texture.set(pixels, TextureOptions::NEAREST);
            } else {
                self.image = Some(painter.ctx().load_texture(
                    "preview",
                    pixels,
                    TextureOptions::NEAREST,
                ));
            }
        } else {
            self.image = None;
        }
    }
}

fn rgb(value: u32) -> Color32 {
    Color32::from_rgb((value >> 16) as u8, (value >> 8) as u8, value as u8)
}

impl eframe::App for Presenter {
    fn raw_input_hook(&mut self, _: &egui::Context, input: &mut egui::RawInput) {
        for event in &input.events {
            if let egui::Event::Key { key, pressed: true, .. } = event {
                protocol::send(match key {
                    Key::ArrowDown => "down",
                    Key::ArrowUp => "up",
                    Key::PageDown => "pagedown",
                    Key::PageUp => "pageup",
                    Key::Home => "home",
                    Key::End => "end",
                    Key::Enter => "enter",
                    Key::V => "v",
                    Key::A => "a",
                    Key::S => "s",
                    Key::C => "c",
                    _ => continue,
                });
            }
        }
    }

    fn clear_color(&self, _: &egui::Visuals) -> [f32; 4] {
        rgb(0x0c1411).to_normalized_gamma_f32()
    }

    fn ui(&mut self, ui: &mut egui::Ui, _: &mut eframe::Frame) {
        let painter = ui.painter();
        if let Some(page) = self.pages.try_iter().last() {
            self.update_page(painter, page);
        }
        if self.labels.is_empty() {
            return;
        }
        let mut y = 0.0;
        let mut stripe = |field: usize, height, ink, background: Option<u32>| {
            if let Some(color) = background {
                let rect = Rect::from_min_size(pos2(0.0, y), vec2(960.0, height));
                painter.rect_filled(rect, 0, rgb(color));
            }
            let label = &self.labels[field - 1];
            let top = y + (height - label.size().y) * 0.5;
            painter.galley(pos2(22.0, top), Arc::clone(label), rgb(ink));
            y += height;
        };
        stripe(1, 64.0, 0x55ed9d, None);
        stripe(2, 42.0, 0xabc8bb, Some(0x17231e));
        for i in 0..12 {
            if i == self.selected {
                stripe(i + 4, 36.0, 0x08170e, Some(0x41e58c));
            } else {
                stripe(i + 4, 36.0, 0xdbe8e1, None);
            }
        }
        stripe(3, 54.0, 0xffd68a, Some(0x1a201b));
        stripe(16, 52.0, 0x9ec6b2, None);
        if let Some(image) = &self.image {
            let rect = Rect::from_min_size(pos2(618.0, 122.0), vec2(320.0, 400.0));
            let uv = Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0));
            painter.image(image.id(), rect, uv, Color32::WHITE);
        }
    }
}

fn main() -> eframe::Result {
    let mut options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_inner_size([960.0, 644.0])
            .with_resizable(false)
            .with_decorations(false),
        dithering: false,
        ..Default::default()
    };
    options.glow_options.vsync = false;
    eframe::run_native(
        "Gentrix",
        options,
        Box::new(|cc| Ok(Box::new(Presenter::new(cc.egui_ctx.clone())))),
    )
}
