mod pipe;
use eframe::egui::{self, Color32, Event, Key, Rect, TextureHandle, TextureOptions, Ui, pos2};
use pipe::{H, W};
use std::{
    sync::mpsc,
    time::{Duration, Instant},
};
struct Stage {
    inbox: mpsc::Receiver<Vec<u8>>,
    scene: Option<TextureHandle>,
    painted: Option<Instant>,
}
impl eframe::App for Stage {
    fn raw_input_hook(&mut self, _: &egui::Context, input: &mut egui::RawInput) {
        for e in &input.events {
            match e {
                Event::Text(s) => pipe::key(s),
                Event::Key {
                    key, pressed: true, ..
                } if matches!(
                    key,
                    Key::F8
                        | Key::F9
                        | Key::Enter
                        | Key::Backspace
                        | Key::ArrowLeft
                        | Key::ArrowRight
                        | Key::Tab
                ) =>
                {
                    pipe::key(&format!("{key:?}"))
                }
                Event::PointerButton {
                    pos,
                    pressed: true,
                    button: egui::PointerButton::Primary,
                    ..
                } => pipe::press(pos.x as i32, pos.y as i32),
                _ => {}
            }
        }
    }
    fn ui(&mut self, ui: &mut Ui, _: &mut eframe::Frame) {
        if let Some(bytes) = self.inbox.try_iter().last() {
            let image = egui::ColorImage::from_rgba_premultiplied([W as usize, H as usize], &bytes);
            match &mut self.scene {
                Some(texture) => texture.set(image, TextureOptions::NEAREST),
                None => {
                    self.scene = Some(ui.ctx().load_texture(
                        "workspace",
                        image,
                        TextureOptions::NEAREST,
                    ))
                }
            }
            self.painted = Some(Instant::now());
        }
        if self
            .painted
            .is_some_and(|t| t.elapsed() < Duration::from_millis(50))
        {
            ui.ctx().request_repaint_after(Duration::from_millis(8));
        }
        if let Some(texture) = &self.scene {
            ui.painter().image(
                texture.id(),
                ui.max_rect(),
                Rect::from_min_max(pos2(0., 0.), pos2(1., 1.)),
                Color32::WHITE,
            );
        }
    }
}
fn main() -> eframe::Result {
    let mut options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_position([0., 0.])
            .with_inner_size([W as f32, H as f32])
            .with_resizable(false)
            .with_decorations(false),
        dithering: false,
        ..Default::default()
    };
    options.glow_options.vsync = false;
    eframe::run_native(
        "Gentrix · egui",
        options,
        Box::new(|cc| {
            let (tx, inbox) = mpsc::sync_channel(1);
            let ctx = cc.egui_ctx.clone();
            std::thread::spawn(move || {
                pipe::read(|pixels| {
                    if tx.send(pixels).is_err() {
                        return false;
                    }
                    ctx.request_repaint();
                    true
                });
                ctx.send_viewport_cmd(egui::ViewportCommand::Close);
            });
            Ok(Box::new(Stage {
                inbox,
                scene: None,
                painted: None,
            }))
        }),
    )
}
