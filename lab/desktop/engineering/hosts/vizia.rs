mod pipe;
use pipe::{H, W};
use vizia::{prelude::*, vg};

#[derive(Default)]
struct Stage(Signal<Option<vg::Image>>);
impl Model for Stage {
    fn event(&mut self, _: &mut EventContext, event: &mut Event) {
        event.take(|bytes: Vec<u8>, _| {
            let format = vg::ImageInfo::new(
                (W as i32, H as i32),
                vg::ColorType::RGBA8888,
                vg::AlphaType::Opaque,
                None,
            );
            self.0.set(vg::images::raster_from_data(
                &format,
                vg::Data::new_with_owner(bytes),
                W as usize * 4,
            ));
        });
    }
}
struct Screen(Signal<Option<vg::Image>>);
impl View for Screen {
    fn draw(&self, cx: &mut DrawContext, canvas: &Canvas) {
        self.0.with(|image| {
            if let Some(image) = image {
                let b = cx.bounds();
                canvas.save();
                canvas.translate((b.x, b.y));
                canvas.scale((b.w / W as f32, b.h / H as f32));
                canvas.draw_image(image, (0., 0.), None);
                canvas.restore();
            }
        });
    }
}
fn open(cx: &mut Context) {
    cx.add_global_listener(|cx, event| {
        event.map(|event, _| match event {
            WindowEvent::KeyDown(code, key) => match code {
                Code::Tab
                | Code::ArrowLeft
                | Code::ArrowRight
                | Code::F8
                | Code::F9
                | Code::Backspace
                | Code::Enter
                | Code::Space => pipe::key(&format!("{code:?}")),
                _ => {
                    if let Some(Key::Character(c)) = key {
                        pipe::key(c);
                    }
                }
            },
            WindowEvent::MouseDown(MouseButton::Left) => {
                let p = cx.mouse();
                let scale = cx.scale_factor() as f32;
                pipe::press(
                    (p.cursor_x / scale).round() as i32,
                    (p.cursor_y / scale).round() as i32,
                );
            }
            _ => {}
        })
    });
    let view = Stage::default();
    Screen(view.0)
        .build(cx, |_| {})
        .width(Stretch(1.))
        .height(Stretch(1.))
        .bind(view.0, |mut v| v.needs_redraw());
    view.build(cx);
    cx.spawn(|proxy| {
        pipe::read(|bytes| proxy.emit(bytes).is_ok());
        let _ = proxy.emit(WindowEvent::WindowClose);
    });
}
fn main() -> Result<(), ApplicationError> {
    Application::new(|cx| {
        Window::new(cx, open)
            .title("Gentrix · Vizia")
            .position((0, 0))
            .inner_size((W, H))
            .resizable(false)
            .decorations(false);
    })
    .run()
}
