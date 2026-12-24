#[path = "../../protocol.rs"]
mod protocol;

use std::sync::{mpsc, Arc};

use floem::{
    context::{PaintCx, UpdateCx},
    event::{Event, EventListener},
    ext_event::register_ext_trigger,
    keyboard::{Key, NamedKey},
    peniko::{Blob, Format, Image},
    prelude::*,
    reactive::{create_effect, create_trigger},
    window::WindowConfig,
    Application, ViewId,
};
use floem_renderer::{Img, Renderer};
use protocol::Page;

const BACKGROUND: Color = Color::rgb8(0x0c, 0x14, 0x11);

// Floem's public img() decodes encoded files; the protocol already supplies RGBA.
struct Preview {
    id: ViewId,
    image: Option<Image>,
}

impl View for Preview {
    fn id(&self) -> ViewId {
        self.id
    }

    fn update(&mut self, _: &mut UpdateCx, state: Box<dyn std::any::Any>) {
        let pixels = *state.downcast::<Option<Vec<u8>>>().unwrap();
        self.image = pixels.map(|data| Image::new(Blob::new(Arc::new(data)), Format::Rgba8, 320, 400));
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

fn key_down(event: &Event) {
    let Event::KeyDown(event) = event else { return };
    protocol::send(match &event.key.logical_key {
        Key::Named(NamedKey::ArrowDown) => "down",
        Key::Named(NamedKey::ArrowUp) => "up",
        Key::Named(NamedKey::PageDown) => "pagedown",
        Key::Named(NamedKey::PageUp) => "pageup",
        Key::Named(NamedKey::Home) => "home",
        Key::Named(NamedKey::End) => "end",
        Key::Named(NamedKey::Enter) => "enter",
        Key::Character(key) => match key.as_str() {
            "v" | "V" => "v",
            "a" | "A" => "a",
            "s" | "S" => "s",
            "c" | "C" => "c",
            _ => return,
        },
        _ => return,
    });
}

fn presenter() -> impl IntoView {
    let selected = create_rw_signal(usize::MAX);
    let mut labels = Vec::with_capacity(16);
    let mut stripe = |field: usize, height: i32, ink: Color, background: Color| {
        let label = static_label("");
        labels.push((field, label.id()));
        label.style(move |s| {
            let s = s.width_full().height(height).padding_left(22).items_center().text_ellipsis();
            if (4..16).contains(&field) && selected.get() == field - 4 {
                s.background(Color::rgb8(0x41, 0xe5, 0x8c))
                    .color(Color::rgb8(0x08, 0x17, 0x0e))
            } else {
                s.background(background).color(ink)
            }
        })
    };
    let preview = ViewId::new();
    let root = v_stack((
        stripe(1, 64, Color::rgb8(0x55, 0xed, 0x9d), BACKGROUND),
        stripe(2, 42, Color::rgb8(0xab, 0xc8, 0xbb), Color::rgb8(0x17, 0x23, 0x1e)),
        v_stack_from_iter((4..16).map(|field| {
            stripe(field, 36, Color::rgb8(0xdb, 0xe8, 0xe1), BACKGROUND)
        })),
        stripe(3, 54, Color::rgb8(0xff, 0xd6, 0x8a), Color::rgb8(0x1a, 0x20, 0x1b)),
        stripe(16, 52, Color::rgb8(0x9e, 0xc6, 0xb2), BACKGROUND),
        Preview { id: preview, image: None }
            .style(|s| s.absolute().inset_left(618).inset_top(122).size(320, 400)),
    ))
    .style(|s| {
        s.size(960, 644)
            .background(BACKGROUND)
            .font_family("DejaVu Sans Mono".to_owned())
            .font_size(16.)
    })
    .on_event_stop(EventListener::KeyDown, key_down);

    let (tx, rx) = mpsc::sync_channel::<Page>(1);
    let trigger = create_trigger();
    create_effect(move |_| {
        trigger.track();
        if let Ok(mut page) = rx.try_recv() {
            selected.set(page.selected);
            for &(field, id) in &labels {
                id.update_state(std::mem::take(&mut page.lines[field]));
            }
            preview.update_state(page.image);
        }
    });
    std::thread::spawn(move || {
        protocol::read(|page| {
            if tx.send(page).is_err() {
                return false;
            }
            register_ext_trigger(trigger);
            true
        });
        floem::quit_app();
    });
    root
}

fn main() {
    let config = WindowConfig::default()
        .size((960., 644.))
        .undecorated(true)
        .resizable(false)
        .apply_default_theme(false);
    Application::new().window(|_| presenter(), Some(config)).run();
}
