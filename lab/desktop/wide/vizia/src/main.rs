#[path = "../../protocol.rs"]
mod protocol;

use vizia::{prelude::*, vg};

const STYLE: &str = r#"
    label {
        width: 1s; height: 36px; padding-left: 22px; alignment: left;
        font-family: "DejaVu Sans Mono"; font-size: 16px;
        background-color: #0c1411; color: #dbe8e1;
    }
    .title   { height: 64px; color: #55ed9d; }
    .columns { height: 42px; background-color: #17231e; color: #abc8bb; }
    .current { background-color: #41e58c; color: #08170e; }
    .pin     { height: 54px; background-color: #1a201b; color: #ffd68a; }
    .hints   { height: 52px; color: #9ec6b2; }
"#;

struct Preview(Option<vg::Image>);

impl View for Preview {
    fn event(&mut self, cx: &mut EventContext, event: &mut Event) {
        event.take(|pixels: Option<Vec<u8>>, _| {
            if pixels.is_none() && self.0.is_none() {
                return;
            }
            self.0 = pixels.map(|bytes| {
                let info = vg::ImageInfo::new(
                    (320, 400),
                    vg::ColorType::RGBA8888,
                    vg::AlphaType::Opaque,
                    None,
                );
                vg::images::raster_from_data(&info, vg::Data::new_with_owner(bytes), 320 * 4)
                    .expect("320x400 RGBA preview")
            });
            cx.needs_redraw();
        });
    }

    fn draw(&self, cx: &mut DrawContext, canvas: &Canvas) {
        if let Some(image) = &self.0 {
            let bounds = cx.bounds();
            canvas.draw_image(image, (bounds.x, bounds.y), None);
        }
    }
}

struct Viewport {
    labels: [Signal<String>; 16],
    selected: Signal<usize>,
    preview: Entity,
}

impl Model for Viewport {
    fn event(&mut self, cx: &mut EventContext, event: &mut Event) {
        event.take(|page: protocol::Page, _| {
            for (label, line) in self.labels.iter().zip(page.lines.into_iter().skip(1)) {
                if label.with(|old| old != &line) {
                    label.set(line);
                }
            }
            if self.selected.get() != page.selected {
                self.selected.set(page.selected);
            }
            cx.emit_to(self.preview, page.image);
        });
    }
}

fn viewport(cx: &mut Context) {
    cx.add_global_listener(|_, event| {
        event.map(|event, _| {
            if let WindowEvent::KeyDown(code, _) = event {
                protocol::send(match code {
                    Code::ArrowDown => "down",
                    Code::ArrowUp => "up",
                    Code::PageDown => "pagedown",
                    Code::PageUp => "pageup",
                    Code::Home => "home",
                    Code::End => "end",
                    Code::Enter | Code::NumpadEnter => "enter",
                    Code::KeyV => "v",
                    Code::KeyA => "a",
                    Code::KeyS => "s",
                    Code::KeyC => "c",
                    _ => return,
                });
            }
        });
    });

    let labels = std::array::from_fn(|_| Signal::new(String::new()));
    let selected = Signal::new(usize::MAX);
    Label::new(cx, labels[0]).text_wrap(false).class("title");
    Label::new(cx, labels[1]).text_wrap(false).class("columns");
    for (index, &label) in labels[3..15].iter().enumerate() {
        let current = selected.map(move |row| *row == index);
        Label::new(cx, label)
            .text_wrap(false)
            .role(Role::Row)
            .focused_with_visibility(current, false)
            .accessibility_selected(current)
            .toggle_class("current", current);
    }
    Label::new(cx, labels[2]).text_wrap(false).class("pin");
    Label::new(cx, labels[15]).text_wrap(false).class("hints");
    let preview = Preview(None)
        .build(cx, |_| {})
        .position_type(PositionType::Absolute)
        .left(Pixels(618.0))
        .top(Pixels(122.0))
        .width(Pixels(320.0))
        .height(Pixels(400.0))
        .entity();
    Viewport { labels, selected, preview }.build(cx);
    cx.spawn(|proxy| {
        protocol::read(|page| proxy.emit(page).is_ok());
        let _ = proxy.emit(WindowEvent::WindowClose);
    });
}

fn main() -> Result<(), ApplicationError> {
    Application::new(|cx| {
        cx.add_stylesheet(STYLE).unwrap();
        Window::new(cx, viewport)
            .title("Gentrix")
            .inner_size((960, 644))
            .resizable(false)
            .decorations(false);
    })
    .run()
}
