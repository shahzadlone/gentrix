//! Native semantic pane probe. The same external provider serves all five viewers.
#[path = "../../../next/selection/bitmap.rs"]
mod bitmap;
use gpui::{
    App, Bounds, Context, FocusHandle, KeyDownEvent, RenderImage, Role, Window, WindowBounds,
    WindowOptions, div, img, point, prelude::*, px, rgb, size,
};
use image::{Frame, RgbaImage};
use std::{
    io::{self, BufRead},
    sync::Arc,
    thread,
};

struct Table {
    focus: FocusHandle,
    page: Vec<String>,
    preview: Option<Arc<RenderImage>>,
}
impl Table {
    fn new(window: &mut Window, cx: &mut Context<Self>) -> Self {
        let focus = cx.focus_handle();
        focus.focus(window, cx);
        let (tx, rx) = async_channel::bounded(2);
        thread::spawn(move || {
            for line in io::stdin().lock().lines().map_while(Result::ok) {
                let mut fields = line.split('\t');
                let page = fields.by_ref().take(17).map(str::to_owned).collect();
                let preview = fields.next().and_then(bitmap::decode).map(|mut data| {
                    // GPUI uploads BGRA.
                    for pixel in data.chunks_exact_mut(4) {
                        pixel.swap(0, 2);
                    }
                    let pixels = RgbaImage::from_raw(bitmap::WIDTH, bitmap::HEIGHT, data).unwrap();
                    Arc::new(RenderImage::new(vec![Frame::new(pixels)]))
                });
                if tx.send_blocking((page, preview)).is_err() {
                    break;
                }
            }
        });
        cx.spawn(async move |this, cx| {
            while let Ok((page, preview)) = rx.recv().await {
                if this
                    .update(cx, |s, cx| {
                        if let Some(previous) = s.preview.take() {
                            cx.drop_image(previous, None);
                        }
                        s.page = page;
                        s.preview = preview;
                        cx.notify()
                    })
                    .is_err()
                {
                    return;
                }
            }
            cx.update(|cx| cx.quit());
        })
        .detach();
        Self {
            focus,
            page: Vec::new(),
            preview: None,
        }
    }
    fn key(&mut self, event: &KeyDownEvent, _: &mut Window, cx: &mut Context<Self>) {
        let key = event.keystroke.key.as_str();
        if matches!(
            key,
            "pageup"
                | "pagedown"
                | "home"
                | "end"
                | "enter"
                | "v"
                | "up"
                | "down"
                | "a"
                | "s"
                | "c"
        ) {
            println!("{key}");
            cx.stop_propagation()
        }
    }
}
fn line(text: &str, height: f32, fg: u32, bg: u32) -> impl IntoElement {
    div()
        .h(px(height))
        .line_height(px(height))
        .w_full()
        .px(px(22.))
        .text_color(rgb(fg))
        .bg(rgb(bg))
        .whitespace_nowrap()
        .child(text.to_owned())
}
impl Render for Table {
    fn render(&mut self, _: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let mut root = div()
            .id("selection")
            .track_focus(&self.focus)
            .on_key_down(cx.listener(Self::key))
            .flex()
            .flex_col()
            .size_full()
            .font_family("DejaVu Sans Mono")
            .text_size(px(16.))
            .bg(rgb(0x0c1411));
        if self.page.is_empty() {
            return root;
        }
        let selected: usize = self.page[0].parse().unwrap();
        root = root
            .child(line(&self.page[1], 64., 0x55ed9d, 0x0c1411))
            .child(line(&self.page[2], 42., 0xabc8bb, 0x17231e));
        for (i, text) in self.page[4..16].iter().enumerate() {
            let (fg, bg) = if selected == i {
                (0x08170e, 0x41e58c)
            } else {
                (0xdbe8e1, 0x0c1411)
            };
            root = root.child(
                div()
                    .id(i)
                    .role(Role::Row)
                    .aria_label(text.clone())
                    .child(line(text, 36., fg, bg)),
            );
        }
        if let Some(preview) = &self.preview {
            root = root.child(
                img(preview.clone())
                    .absolute()
                    .left(px(618.))
                    .top(px(122.))
                    .w(px(bitmap::WIDTH as f32))
                    .h(px(bitmap::HEIGHT as f32)),
            );
        }
        root.child(line(&self.page[3], 54., 0xffd68a, 0x1a201b))
            .child(line(
            self.page.get(16).map(String::as_str).unwrap_or(
                "↑↓  Select      PgUp / PgDn  Browse      V  Change view      Enter  Pin selection",
            ),
            52.,
            0x9ec6b2,
            0x0c1411,
        ))
    }
}
fn main() {
    gpui_platform::application().run(|cx: &mut App| {
        let bounds = Bounds::new(point(px(0.), px(0.)), size(px(960.), px(644.)));
        cx.open_window(
            WindowOptions {
                window_bounds: Some(WindowBounds::Windowed(bounds)),
                titlebar: None,
                ..Default::default()
            },
            |w, cx| cx.new(|cx| Table::new(w, cx)),
        )
        .detach_and_log_err(cx);
        cx.activate(true);
    });
}
