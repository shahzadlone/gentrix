#[path = "../../../../matrix/frame.rs"]
mod frame;

use vizia::{prelude::*, vg};

const STYLE: &str = r#"
    label {
        width: 1s; height: 36px; padding-left: 16px; alignment: left;
        font-family: "DejaVu Sans"; font-size: 14px; color: #dbe8e1;
        text-wrap: false; overflow: hidden;
    }
    .rail { width: 224px; height: 1s; background-color: #0c1512; }
    .brand { height: 68px; font-size: 22px; font-weight: bold; color: #76efaf; }
    .section { height: 48px; font-size: 12px; font-weight: bold; color: #8fae9f; }
    .selected { padding-left: 32px; background-color: #173629; color: #73f1ac; }
    .hint { height: 54px; color: #9ec6b2; font-size: 13px; }
    .header { height: 60px; background-color: #101b17; }
    .title { height: 60px; font-size: 18px; font-weight: bold; }
    .status { height: 60px; padding-right: 56px; alignment: right; color: #a5d9bf; }
    .stripe { height: 3px; background-color: #41e58c; }
    .session { height: 57px; font-size: 17px; font-weight: bold; color: #73efac; }
    .accent { color: #75e7ad; font-weight: bold; }
    .terminal { height: 1s; background-color: #080e0c; }
    .terminal-title { height: 44px; font-weight: bold; color: #73efac; }
    .row { height: 21px; font-family: "DejaVu Sans Mono"; font-size: 14px; }
    .keys { background-color: #101b17; }
"#;

const MAIN_WIDTH: u32 = 1120;
const PANE_HEIGHT: i32 = 448;

struct Surface(Signal<Option<vg::Image>>);

impl View for Surface {
    fn draw(&self, cx: &mut DrawContext, canvas: &Canvas) {
        self.0.with(|image| {
            if let Some(image) = image {
                let bounds = cx.bounds();
                canvas.draw_image(image, (bounds.x, bounds.y), None);
            } else {
                cx.draw_background(canvas);
            }
        });
    }
}

#[derive(Default)]
struct Session {
    title: Signal<String>,
    lines: [Signal<String>; 10],
    embedded: Signal<bool>,
    image: Signal<Option<vg::Image>>,
}

impl Session {
    fn update(&self, pane: frame::Pane, width: u32) {
        self.title.set_if_changed(pane.title);
        if pane.rgba.is_empty() {
            if self.embedded.get() {
                self.image.set(None);
                self.embedded.set(false);
            }
            update_labels(&self.lines, pane.lines);
        } else {
            let info = vg::ImageInfo::new(
                (width as i32, PANE_HEIGHT),
                vg::ColorType::RGBA8888,
                vg::AlphaType::Opaque,
                None,
            );
            let data = vg::Data::new_with_owner(pane.rgba);
            let image = vg::images::raster_from_data(&info, data, width as usize * 4)
                .expect("session RGBA frame");
            self.image.set(Some(image));
            self.embedded.set_if_changed(true);
        }
    }

    fn view<'a>(&self, cx: &'a mut Context) -> Handle<'a, Surface> {
        Surface(self.image)
            .build(cx, |cx| {
                VStack::new(cx, |cx| {
                    Element::new(cx).class("stripe").hidden(true);
                    Label::new(cx, self.title)
                        .class("session")
                        .role(Role::Heading);
                    for (index, &line) in self.lines.iter().enumerate() {
                        Label::new(cx, line).toggle_class("accent", matches!(index, 0 | 5));
                    }
                })
                .display(self.embedded.map(|value| !*value))
                .hidden(self.embedded);
            })
            .bind(self.image, |mut view| view.needs_redraw())
            .height(Stretch(1.0))
            .overflow(Overflow::Hidden)
            .role(Role::Region)
            .name(self.title)
    }
}

#[derive(Default)]
struct Workspace {
    title: Signal<String>,
    status: Signal<String>,
    pulse: Signal<bool>,
    agents: [Signal<String>; 4],
    split: Signal<u32>,
    left: Session,
    right: Session,
    terminal: Signal<String>,
    rows: [Signal<String>; 14],
}

fn update_labels<const N: usize>(labels: &[Signal<String>; N], values: [String; N]) {
    for (label, value) in labels.iter().zip(values) {
        label.set_if_changed(value);
    }
}

impl Model for Workspace {
    fn event(&mut self, _: &mut EventContext, event: &mut Event) {
        event.take(|frame: frame::Frame, _| {
            self.title.set_if_changed(frame.title);
            self.status.set_if_changed(frame.status);
            update_labels(&self.agents, frame.agents);
            self.split.set_if_changed(frame.split);
            self.left.update(frame.left, frame.split);
            self.right.update(frame.right, MAIN_WIDTH - frame.split);
            self.terminal.set_if_changed(frame.terminal);
            update_labels(&self.rows, frame.rows);
            self.pulse.set_if_changed(frame.pulse);
        });
    }
}

impl Workspace {
    fn rail(&self, cx: &mut Context) {
        VStack::new(cx, |cx| {
            Label::new(cx, "Gentrix").class("brand").role(Role::Heading);
            Label::new(cx, "SPACES")
                .class("section")
                .role(Role::Heading);
            Label::new(cx, "Laptop");
            Label::new(cx, "Ridgeline")
                .class("selected")
                .accessibility_selected(true);
            Label::new(cx, "AGENTS")
                .class("section")
                .role(Role::Heading);
            for agent in self.agents {
                Label::new(cx, agent);
            }
            Element::new(cx).height(Stretch(1.0));
            Label::new(cx, "F8  Park   ·   F9   Rebind").class("hint");
        })
        .class("rail")
        .role(Role::Navigation)
        .name("Workspace");
    }

    fn header(&self, cx: &mut Context) {
        HStack::new(cx, |cx| {
            Label::new(cx, self.title)
                .class("title")
                .role(Role::Heading);
            Label::new(cx, self.status)
                .class("status")
                .role(Role::Status);
            Element::new(cx)
                .position_type(PositionType::Absolute)
                .left(Pixels(1080.0))
                .top(Pixels(16.0))
                .size(Pixels(24.0))
                .background_color(self.pulse.map(|pulse| {
                    if *pulse {
                        Color::rgb(0x41, 0xe5, 0x8c)
                    } else {
                        Color::rgb(0x76, 0xb7, 0xff)
                    }
                }))
                .hidden(true);
        })
        .class("header");
    }

    fn sessions(&self, cx: &mut Context) {
        let split = self.split.map(|width| Pixels(*width as f32));
        HStack::new(cx, |cx| {
            self.left
                .view(cx)
                .width(split)
                .background_color(Color::rgb(0x10, 0x19, 0x16));
            self.right
                .view(cx)
                .width(Stretch(1.0))
                .background_color(Color::rgb(0x0c, 0x15, 0x12));
            Element::new(cx)
                .position_type(PositionType::Absolute)
                .left(split)
                .top(Pixels(0.0))
                .width(Pixels(1.0))
                .height(Pixels(PANE_HEIGHT as f32))
                .background_color(Color::rgb(0x36, 0x54, 0x47))
                .hidden(true);
        })
        .height(Pixels(PANE_HEIGHT as f32));
    }

    fn terminal(&self, cx: &mut Context) {
        VStack::new(cx, |cx| {
            Label::new(cx, self.terminal)
                .class("terminal-title")
                .role(Role::Heading);
            for row in self.rows {
                Label::new(cx, row).class("row");
            }
            Label::new(
                cx,
                "1/2  Session      3/4  Vim / Codex      Enter  View      ← →  Resize      F8  Park",
            )
            .class("hint")
            .class("keys");
        })
        .class("terminal")
        .role(Role::Terminal)
        .name(self.terminal);
    }
}

fn input(cx: &mut EventContext, event: &mut Event) {
    event.map(|event, _| match event {
        WindowEvent::KeyDown(code, key) => frame::send(match code {
            Code::Tab => "tab",
            Code::ArrowLeft => "left",
            Code::ArrowRight => "right",
            Code::ArrowUp => "up",
            Code::ArrowDown => "down",
            Code::F8 => "f8",
            Code::F9 => "f9",
            Code::Backspace => "backspace",
            Code::Enter | Code::NumpadEnter => "enter",
            Code::Space => "space",
            _ => {
                let Some(Key::Character(text)) = key else {
                    return;
                };
                let [byte @ (b'a'..=b'z' | b'A'..=b'Z' | b'1'..=b'4')] = text.as_bytes() else {
                    return;
                };
                return frame::send(char::from(byte.to_ascii_lowercase()).encode_utf8(&mut [0; 4]));
            }
        }),
        WindowEvent::MouseDown(MouseButton::Left) => {
            let mouse = cx.mouse();
            frame::send(&format!(
                "click {} {}",
                mouse.cursor_x as i32, mouse.cursor_y as i32
            ));
        }
        _ => {}
    });
}

fn desktop(cx: &mut Context) {
    cx.add_global_listener(input);
    let workspace = Workspace::default();
    workspace.split.set(MAIN_WIDTH / 2);
    HStack::new(cx, |cx| {
        workspace.rail(cx);
        VStack::new(cx, |cx| {
            workspace.header(cx);
            workspace.sessions(cx);
            workspace.terminal(cx);
        })
        .height(Stretch(1.0));
    })
    .height(Stretch(1.0));
    workspace.build(cx);
    cx.spawn(|proxy| {
        frame::read(|frame| proxy.emit(frame).is_ok());
        let _ = proxy.emit(WindowEvent::WindowClose);
    });
}

fn main() -> Result<(), ApplicationError> {
    Application::new(|cx| {
        cx.add_stylesheet(STYLE).unwrap();
        Window::new(cx, desktop)
            .title("Gentrix")
            .position((0, 0))
            .inner_size((1344, 900))
            .resizable(false)
            .decorations(false);
    })
    .run()
}
