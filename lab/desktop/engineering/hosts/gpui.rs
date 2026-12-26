mod pipe;
use gpui::{
    App, Bounds, Context, FocusHandle, KeyDownEvent, MouseButton, MouseDownEvent, ObjectFit,
    RenderImage, Role, Window, WindowBounds, WindowOptions, div, img, point, prelude::*, px, size,
};
use image::{Frame, RgbaImage};
use pipe::{H, W};
use std::sync::Arc;

struct Stage {
    focus: FocusHandle,
    scene: Option<Arc<RenderImage>>,
}
impl Stage {
    fn open(window: &mut Window, cx: &mut Context<Self>) -> Self {
        let focus = cx.focus_handle();
        focus.focus(window, cx);
        let (tx, rx) = async_channel::bounded(1);
        std::thread::spawn(move || {
            pipe::read(|mut bytes| {
                for px in bytes.chunks_exact_mut(4) {
                    px.swap(0, 2);
                }
                let frame = Frame::new(RgbaImage::from_raw(W, H, bytes).unwrap());
                tx.send_blocking(Arc::new(RenderImage::new(vec![frame])))
                    .is_ok()
            })
        });
        cx.spawn(async move |this, cx| {
            while let Ok(next) = rx.recv().await {
                if this
                    .update(cx, |stage, cx| {
                        if let Some(old) = stage.scene.replace(next) {
                            cx.drop_image(old, None);
                        }
                        cx.notify();
                    })
                    .is_err()
                {
                    return;
                }
            }
            cx.update(|cx| cx.quit());
        })
        .detach();
        Self { focus, scene: None }
    }
}
impl Render for Stage {
    fn render(&mut self, _: &mut Window, _: &mut Context<Self>) -> impl IntoElement {
        div()
            .id("gentrix")
            .role(Role::Application)
            .aria_label("Gentrix workspace")
            .size_full()
            .track_focus(&self.focus)
            .on_key_down(|e: &KeyDownEvent, _, _| pipe::key(e.keystroke.key.as_str()))
            .on_mouse_down(MouseButton::Left, |e: &MouseDownEvent, _, _| {
                pipe::press(
                    f32::from(e.position.x) as i32,
                    f32::from(e.position.y) as i32,
                )
            })
            .children(
                self.scene
                    .iter()
                    .map(|image| img(image.clone()).size_full().object_fit(ObjectFit::Fill)),
            )
    }
}
fn main() {
    gpui_platform::application().run(|cx: &mut App| {
        let bounds = Bounds::new(point(px(0.), px(0.)), size(px(W as f32), px(H as f32)));
        cx.open_window(
            WindowOptions {
                window_bounds: Some(WindowBounds::Windowed(bounds)),
                titlebar: None,
                is_resizable: false,
                ..Default::default()
            },
            |window, cx| cx.new(|cx| Stage::open(window, cx)),
        )
        .detach_and_log_err(cx);
        cx.activate(true);
    });
}
