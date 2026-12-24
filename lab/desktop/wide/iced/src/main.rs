#[path = "../../protocol.rs"]
mod protocol;

use iced::futures::{SinkExt, channel::mpsc, executor::block_on};
use iced::keyboard::{self, Key, key::Named};
use iced::widget::{Column, container, image, stack, text};
use iced::{Color, Element, Fill, Font, Task, color};

const BASE: Color = color!(0x0c1411);

struct Viewport {
    selected: usize,
    lines: Vec<String>,
    preview: Option<image::Handle>,
}

#[derive(Debug)]
enum Message {
    Page(protocol::Page),
    Command(&'static str),
}

fn boot() -> (Option<Viewport>, Task<Message>) {
    let (mut tx, pages) = mpsc::channel(1);
    std::thread::spawn(move || {
        protocol::read(|page| block_on(tx.send(page)).is_ok());
    });
    (None, Task::run(pages, Message::Page).chain(iced::exit()))
}

fn command(event: keyboard::Event) -> Option<Message> {
    let keyboard::Event::KeyPressed { key, .. } = event else {
        return None;
    };
    Some(Message::Command(match key.as_ref() {
        Key::Named(Named::ArrowDown) => "down",
        Key::Named(Named::ArrowUp) => "up",
        Key::Named(Named::PageDown) => "pagedown",
        Key::Named(Named::PageUp) => "pageup",
        Key::Named(Named::Home) => "home",
        Key::Named(Named::End) => "end",
        Key::Named(Named::Enter) => "enter",
        Key::Character("v" | "V") => "v",
        Key::Character("a" | "A") => "a",
        Key::Character("s" | "S") => "s",
        Key::Character("c" | "C") => "c",
        _ => return None,
    }))
}

fn update(state: &mut Option<Viewport>, message: Message) {
    match message {
        Message::Page(page) => {
            *state = Some(Viewport {
                selected: page.selected,
                lines: page.lines,
                preview: page.image.map(|rgba| image::Handle::from_rgba(320, 400, rgba)),
            });
        }
        Message::Command(key) => protocol::send(key),
    }
}

fn stripe(label: &str, height: u32, ink: Color, background: Color) -> Element<'_, Message> {
    let label = text(label).size(16).color(ink).wrapping(text::Wrapping::None);
    container(label)
        .width(Fill)
        .center_y(height)
        .padding([0, 22])
        .style(move |_| background.into())
        .into()
}

fn view(state: &Option<Viewport>) -> Element<'_, Message> {
    let Some(page) = state else {
        return stripe("", 644, BASE, BASE);
    };
    let lines = &page.lines;
    let mut layout = Column::with_capacity(16)
        .push(stripe(&lines[1], 64, color!(0x55ed9d), BASE))
        .push(stripe(&lines[2], 42, color!(0xabc8bb), color!(0x17231e)));
    for (index, label) in lines[4..16].iter().enumerate() {
        let (ink, background) = if index == page.selected {
            (color!(0x08170e), color!(0x41e58c))
        } else {
            (color!(0xdbe8e1), BASE)
        };
        layout = layout.push(stripe(label, 36, ink, background));
    }
    layout = layout
        .push(stripe(&lines[3], 54, color!(0xffd68a), color!(0x1a201b)))
        .push(stripe(&lines[16], 52, color!(0x9ec6b2), BASE));

    if let Some(handle) = &page.preview {
        let overlay = container(image(handle.clone()))
            .align_right(Fill)
            .center_y(Fill)
            .padding([0, 22]);
        stack![layout, overlay].into()
    } else {
        layout.into()
    }
}

fn main() -> iced::Result {
    iced::application(boot, update, view)
        .title("Gentrix")
        .window_size((960.0, 644.0))
        .decorations(false)
        .resizable(false)
        .default_font(Font::with_name("DejaVu Sans Mono"))
        .subscription(|_| keyboard::listen().filter_map(command))
        .run()
}
