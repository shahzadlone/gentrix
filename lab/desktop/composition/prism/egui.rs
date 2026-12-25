use eframe::{egui, egui_glow};
use std::sync::Arc;

#[link(name = "prism")]
unsafe extern "C" {
    fn paint_prism();
}

struct Band;
impl eframe::App for Band {
    fn ui(&mut self, ui: &mut egui::Ui, _: &mut eframe::Frame) {
        ui.painter().add(egui::PaintCallback {
            rect: ui.max_rect(),
            callback: Arc::new(egui_glow::CallbackFn::new(|_, _| {
                // The glow painter has made this window's context current.
                unsafe { paint_prism() };
            })),
        });
    }
}

fn main() -> eframe::Result {
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_position([0., 0.])
            .with_inner_size([1120., 448.])
            .with_resizable(false)
            .with_decorations(false),
        dithering: false,
        ..Default::default()
    };
    eframe::run_native("Prism", options, Box::new(|_| Ok(Box::new(Band))))
}
