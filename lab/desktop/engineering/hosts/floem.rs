mod pipe;
use floem::{
    Application, ViewId,
    context::{PaintCx, UpdateCx},
    event::{Event, EventListener},
    ext_event::register_ext_trigger,
    keyboard::Key,
    peniko::{Blob, Format, Image},
    prelude::*,
    reactive::{create_effect, create_trigger},
    window::WindowConfig,
};
use floem_renderer::{Img, Renderer};
use pipe::{H, W};
use std::sync::{Arc, mpsc};
struct Stage {
    id: ViewId,
    image: Option<Image>,
}
impl View for Stage {
    fn id(&self) -> ViewId {
        self.id
    }
    fn update(&mut self, _: &mut UpdateCx, state: Box<dyn std::any::Any>) {
        let pixels = *state.downcast::<Vec<u8>>().unwrap();
        self.image = Some(Image::new(Blob::new(Arc::new(pixels)), Format::Rgba8, W, H));
        self.id.request_paint();
    }
    fn paint(&mut self, cx: &mut PaintCx) {
        if let Some(image) = &self.image {
            cx.draw_img(
                Img {
                    img: image.clone(),
                    hash: &image.data.id().to_ne_bytes(),
                },
                self.id.get_content_rect(),
            );
        }
    }
}
fn open() -> impl IntoView {
    let id = ViewId::new();
    let (tx, rx) = mpsc::sync_channel(1);
    let trigger = create_trigger();
    create_effect(move |_| {
        trigger.track();
        if let Ok(bytes) = rx.try_recv() {
            id.update_state(bytes);
        }
    });
    std::thread::spawn(move || {
        pipe::read(|bytes| {
            if tx.send(bytes).is_err() {
                return false;
            }
            register_ext_trigger(trigger);
            true
        });
        floem::quit_app();
    });
    Stage { id, image: None }
        .style(|s| s.size_full())
        .on_event_stop(EventListener::KeyDown, |event| {
            if let Event::KeyDown(e) = event {
                match &e.key.logical_key {
                    Key::Named(k) => pipe::key(&format!("{k:?}")),
                    Key::Character(c) => pipe::key(c),
                    _ => {}
                }
            }
        })
        .on_event_stop(EventListener::PointerDown, |event| {
            if let Some(p) = event.point() {
                pipe::press(p.x as i32, p.y as i32);
            }
        })
}
fn main() {
    let config = WindowConfig::default()
        .position((0., 0.).into())
        .size((W as f64, H as f64))
        .undecorated(true)
        .resizable(false)
        .apply_default_theme(false);
    Application::new().window(|_| open(), Some(config)).run();
}
