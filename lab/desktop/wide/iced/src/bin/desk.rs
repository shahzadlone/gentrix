#[path = "../../../../matrix/frame.rs"]
mod frame;

use frame::{Frame, Pane};
use iced::futures::{SinkExt, channel::mpsc, executor::block_on};
use iced::keyboard::{self, Key, key::Named};
use iced::widget::{Column, Space, container, image, row, text};
use iced::{Color, Element, Fill, Font, Point, Task, color, font, mouse, window};

const RAIL: Color = color!(0x0c1512);
const PANEL: Color = color!(0x101916);
const HEADER: Color = color!(0x101b17);
const SHELL: Color = color!(0x080e0c);
const INK: Color = color!(0xdbe8e1);
const MUTED: Color = color!(0x92b5a5);
const MINT: Color = color!(0x55ed9d);
const SANS: Font = Font::with_name("DejaVu Sans");
const BOLD: Font = Font {
    weight: font::Weight::Bold,
    ..SANS
};
const MONO: Font = Font::with_name("DejaVu Sans Mono");

struct Workspace {
    data: Frame,
    left: Option<image::Handle>,
    right: Option<image::Handle>,
    cursor: Option<Point>,
}

#[derive(Debug)]
enum Message {
    Draw(Box<Frame>),
    Key(Key),
    Cursor(Option<Point>),
    Press,
}

fn boot() -> (Option<Workspace>, Task<Message>) {
    let (mut tx, frames) = mpsc::channel(1);
    std::thread::spawn(move || {
        frame::read(|data| block_on(tx.send(Box::new(data))).is_ok());
    });
    (None, Task::run(frames, Message::Draw).chain(iced::exit()))
}

fn send(key: Key) {
    let mut byte = [0];
    frame::send(match key.as_ref() {
        Key::Named(Named::ArrowDown) => "down",
        Key::Named(Named::ArrowUp) => "up",
        Key::Named(Named::ArrowLeft) => "left",
        Key::Named(Named::ArrowRight) => "right",
        Key::Named(Named::Tab) => "tab",
        Key::Named(Named::Space) | Key::Character(" ") => "space",
        Key::Named(Named::Enter) => "enter",
        Key::Named(Named::Backspace) => "backspace",
        Key::Named(Named::F8) => "f8",
        Key::Named(Named::F9) => "f9",
        Key::Character(s) => match s.as_bytes() {
            [c @ (b'a'..=b'z' | b'A'..=b'Z' | b'1'..=b'4')] => {
                char::from(c.to_ascii_lowercase()).encode_utf8(&mut byte)
            }
            _ => return,
        },
        _ => return,
    });
}

fn texture(pane: &mut Pane, width: u32) -> Option<image::Handle> {
    (!pane.rgba.is_empty())
        .then(|| image::Handle::from_rgba(width, 448, std::mem::take(&mut pane.rgba)))
}

fn update(state: &mut Option<Workspace>, message: Message) {
    match message {
        Message::Draw(data) => {
            let mut data = *data;
            *state = Some(Workspace {
                left: texture(&mut data.left, data.split),
                right: texture(&mut data.right, 1120 - data.split),
                cursor: state.as_ref().and_then(|s| s.cursor),
                data,
            });
        }
        Message::Key(key) => send(key),
        Message::Cursor(position) => {
            if let Some(desk) = state {
                desk.cursor = position;
            }
        }
        Message::Press => {
            if let Some(point) = state.as_ref().and_then(|s| s.cursor) {
                frame::send(&format!("click {} {}", point.x as i32, point.y as i32));
            }
        }
    }
}

fn line(label: &str, height: u32, size: u32, font: Font, ink: Color) -> Element<'_, Message> {
    container(
        text(label)
            .size(size)
            .font(font)
            .color(ink)
            .wrapping(text::Wrapping::None),
    )
    .width(Fill)
    .center_y(height)
    .padding([0, 16])
    .clip(true)
    .into()
}

fn rail(data: &Frame) -> Element<'_, Message> {
    let mut items = Column::with_capacity(12)
        .push(line("Gentrix", 76, 22, BOLD, MINT))
        .push(line("SPACES", 36, 12, BOLD, MUTED))
        .push(line("Laptop", 38, 15, SANS, INK))
        .push(
            container(line("    Ridgeline", 40, 15, BOLD, MINT)).style(|_| color!(0x173529).into()),
        )
        .push(line("AGENTS", 64, 12, BOLD, MUTED));
    for agent in &data.agents {
        items = items.push(line(agent, 40, 14, SANS, INK));
    }
    container(
        items
            .push(Space::new().height(Fill))
            .push(line("F9   Rebind", 52, 13, MONO, MUTED)),
    )
    .width(224)
    .height(Fill)
    .style(|_| RAIL.into())
    .into()
}

fn header(data: &Frame) -> Element<'_, Message> {
    let pulse = if data.pulse {
        color!(0x41e58c)
    } else {
        color!(0x76b7ff)
    };
    let marker = container(Space::new())
        .width(24)
        .height(24)
        .style(move |_| pulse.into());
    container(row![
        line(&data.title, 60, 18, BOLD, INK),
        container(line(&data.status, 60, 14, SANS, MINT)).width(400),
        container(marker).padding(16),
    ])
    .height(60)
    .style(|_| HEADER.into())
    .into()
}

fn pane<'a>(
    data: &'a Pane,
    handle: Option<&image::Handle>,
    width: u32,
    right: bool,
) -> Element<'a, Message> {
    if let Some(handle) = handle {
        return image(handle.clone())
            .width(width)
            .height(448)
            .filter_method(image::FilterMethod::Nearest)
            .into();
    }
    let stripe = container(Space::new())
        .width(Fill)
        .height(3)
        .style(|_| color!(0x2ebc77).into());
    let mut lines =
        Column::with_capacity(12)
            .push(stripe)
            .push(line(&data.title, 54, 17, BOLD, MINT));
    for (i, label) in data.lines.iter().enumerate() {
        let ink = if matches!(i, 0 | 5) { MINT } else { INK };
        lines = lines.push(line(label, 37, 15, SANS, ink));
    }
    let background = if right { RAIL } else { PANEL };
    let divider = container(Space::new())
        .width(u32::from(right))
        .height(Fill)
        .style(|_| color!(0x295441).into());
    container(row![divider, lines])
        .width(width)
        .height(448)
        .clip(true)
        .style(move |_| background.into())
        .into()
}

fn terminal(data: &Frame) -> Element<'_, Message> {
    let mut lines = Column::with_capacity(16).push(line(&data.terminal, 44, 15, BOLD, MINT));
    for label in &data.rows {
        lines = lines.push(line(label, 21, 14, MONO, INK));
    }
    container(lines.push(line(
        "1/2  Session    3/4  Vim / Codex    Enter  View    ← →  Resize    F8  Park",
        54,
        14,
        MONO,
        MUTED,
    )))
    .height(392)
    .width(Fill)
    .clip(true)
    .style(|_| SHELL.into())
    .into()
}

fn view(state: &Option<Workspace>) -> Element<'_, Message> {
    let Some(workspace) = state else {
        return container(Space::new())
            .width(Fill)
            .height(Fill)
            .style(|_| RAIL.into())
            .into();
    };
    let data = &workspace.data;
    let panes = row![
        pane(&data.left, workspace.left.as_ref(), data.split, false),
        pane(
            &data.right,
            workspace.right.as_ref(),
            1120 - data.split,
            true
        ),
    ];
    row![
        rail(data),
        iced::widget::column![header(data), panes, terminal(data)].width(1120)
    ]
    .into()
}

fn main() -> iced::Result {
    iced::application(boot, update, view)
        .title("Gentrix")
        .position(window::Position::Specific(Point::ORIGIN))
        .window_size((1344.0, 900.0))
        .decorations(false)
        .resizable(false)
        .default_font(SANS)
        .subscription(|_| {
            iced::event::listen().filter_map(|event| match event {
                iced::Event::Keyboard(keyboard::Event::KeyPressed { key, .. }) => {
                    Some(Message::Key(key))
                }
                iced::Event::Mouse(mouse::Event::CursorMoved { position }) => {
                    Some(Message::Cursor(Some(position)))
                }
                iced::Event::Mouse(mouse::Event::CursorLeft) => Some(Message::Cursor(None)),
                iced::Event::Mouse(mouse::Event::ButtonPressed(mouse::Button::Left)) => {
                    Some(Message::Press)
                }
                _ => None,
            })
        })
        .run()
}
