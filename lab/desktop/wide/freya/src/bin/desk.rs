#[path = "../../../../matrix/frame.rs"]
mod frame;

use frame::{Frame, Pane};
use freya::{
    elements::image::ImageHandle, engine::prelude::AlphaType, prelude::*,
    winit::dpi::PhysicalPosition,
};
use std::borrow::Cow;

const RAIL: Color = Color::new(0xff0c1512);
const HEADER: Color = Color::new(0xff101b17);
const PANEL: Color = Color::new(0xff101916);
const TERM: Color = Color::new(0xff080e0c);
const MINT: Color = Color::new(0xff65edaa);
const INK: Color = Color::new(0xffdeebe4);
const MUTED: Color = Color::new(0xff9ebcae);
const GREEN: Color = Color::new(0xff41e58c);

fn key_down(event: Event<KeyboardEventData>) {
    let mut buf = [0; 4];
    let command = match &event.key {
        Key::Named(NamedKey::ArrowLeft) => "left",
        Key::Named(NamedKey::ArrowRight) => "right",
        Key::Named(NamedKey::ArrowUp) => "up",
        Key::Named(NamedKey::ArrowDown) => "down",
        Key::Named(NamedKey::Tab) => "tab",
        Key::Named(NamedKey::F8) => "f8",
        Key::Named(NamedKey::F9) => "f9",
        Key::Named(NamedKey::Backspace) => "backspace",
        Key::Named(NamedKey::Enter) => "enter",
        Key::Character(text) => match text.as_bytes() {
            b" " => "space",
            [b'1'..=b'4'] => text.as_str(),
            [c] if c.is_ascii_alphabetic() => {
                char::from(c.to_ascii_lowercase()).encode_utf8(&mut buf)
            }
            _ => return,
        },
        _ => return,
    };
    event.prevent_default();
    frame::send(command);
}

fn block(width: f32, height: f32) -> Rect {
    rect()
        .width(Size::px(width))
        .height(Size::px(height))
        .overflow(Overflow::Clip)
}

fn line(text: impl Into<Cow<'static, str>>, height: f32, size: i32, ink: Color) -> Rect {
    rect()
        .width(Size::fill())
        .height(Size::px(height))
        .main_align(Alignment::Center)
        .padding((0., 16.))
        .child(label().text(text).font_size(size).color(ink).max_lines(1))
}

fn rail(agents: &[String; 4]) -> Rect {
    block(224., 900.)
        .background(RAIL)
        .child(line("Gentrix", 70., 22, MINT).font_weight(FontWeight::BOLD))
        .child(line("SPACES", 36., 12, MUTED))
        .child(line("Laptop", 36., 15, INK))
        .child(
            line("Ridgeline", 38., 15, MINT)
                .padding((0., 32.))
                .background(Color::new(0xff193728))
                .font_weight(FontWeight::BOLD),
        )
        .child(line("AGENTS", 56., 12, MUTED))
        .children(agents.iter().map(|name| line(name.clone(), 40., 14, INK)))
        .child(
            line("F8   Park session", 54., 13, MUTED)
                .position(Position::new_absolute().left(0.).top(846.)),
        )
}

fn header(frame: &Frame) -> Rect {
    block(1120., 60.)
        .horizontal()
        .background(HEADER)
        .child(
            line(frame.title.clone(), 60., 17, INK)
                .width(Size::px(480.))
                .font_weight(FontWeight::BOLD),
        )
        .child(line(frame.status.clone(), 60., 14, MINT).width(Size::px(600.)))
        .child(
            block(24., 24.)
                .position(Position::new_absolute().left(1080.).top(16.))
                .background(if frame.pulse {
                    GREEN
                } else {
                    Color::new(0xff76b7ff)
                }),
        )
}

fn surface(pane: &mut Pane, width: u32) -> Option<ImageHandle> {
    if pane.rgba.is_empty() {
        return None;
    }
    let pixels = std::mem::take(&mut pane.rgba);
    Some(
        ImageHandle::from_rgba(width, 448, pixels.into(), AlphaType::Opaque)
            .expect("validated workspace surface"),
    )
}

fn pane(data: &Pane, handle: &Option<ImageHandle>, width: f32, background: Color) -> Rect {
    let panel = block(width, 448.);
    if let Some(handle) = handle {
        return panel.child(
            image(handle.clone())
                .width(Size::px(width))
                .height(Size::px(448.))
                .sampling_mode(SamplingMode::Nearest),
        );
    }
    panel
        .background(background)
        .child(block(width, 3.).background(GREEN))
        .child(line(data.title.clone(), 55., 17, MINT).font_weight(FontWeight::BOLD))
        .children(data.lines.iter().enumerate().map(|(i, text)| {
            let color = if matches!(i, 0 | 5) { MINT } else { INK };
            line(text.clone(), 37., 15, color)
        }))
}

fn terminal(frame: &Frame) -> Rect {
    block(1120., 392.)
        .background(TERM)
        .child(line(frame.terminal.clone(), 44., 15, MINT).font_weight(FontWeight::BOLD))
        .children(
            frame
                .rows
                .iter()
                .map(|row| line(row.clone(), 21., 14, INK).font_family("DejaVu Sans Mono")),
        )
        .child(
            line(
                "1/2  Session     3/4  Vim / Codex     Enter  View     ← →  Resize     F8  Park",
                54.,
                14,
                MUTED,
            )
            .background(HEADER),
        )
}

fn app() -> impl IntoElement {
    let mut current = use_state(|| None);
    use_hook(move || {
        let (tx, rx) = async_channel::bounded(1);
        std::thread::spawn(move || frame::read(|packet| tx.send_blocking(packet).is_ok()));
        spawn(async move {
            while let Ok(mut packet) = rx.recv().await {
                let left = surface(&mut packet.left, packet.split);
                let right = surface(&mut packet.right, 1120 - packet.split);
                current.set(Some((packet, left, right)));
            }
            Platform::get().exit();
        });
    });

    let root = block(1344., 900.)
        .horizontal()
        .background(RAIL)
        .on_global_key_down(key_down)
        .on_mouse_down(|event: Event<MouseEventData>| {
            let point = event.global_location;
            frame::send(&format!("click {} {}", point.x as i32, point.y as i32));
        });
    let state = current.read();
    let Some((frame, left, right)) = state.as_ref() else {
        return root;
    };
    let split = frame.split as f32;
    let panes = block(1120., 448.)
        .horizontal()
        .child(pane(&frame.left, left, split, PANEL))
        .child(pane(&frame.right, right, 1120. - split, RAIL))
        .child(
            block(1., 448.)
                .position(Position::new_absolute().left(split).top(0.))
                .layer(Layer::Overlay)
                .background(Color::new(0xff43705c)),
        );
    root.child(rail(&frame.agents)).child(
        block(1120., 900.)
            .child(header(frame))
            .child(panes)
            .child(terminal(frame)),
    )
}

fn main() {
    let window = WindowConfig::new(app)
        .with_title("Gentrix · Freya")
        .with_size(1344., 900.)
        .with_window_attributes(|attrs, _| attrs.with_position(PhysicalPosition::new(0, 0)))
        .with_background(RAIL)
        .with_resizable(false)
        .with_decorations(false);
    launch(LaunchConfig::new().with_window(window));
}
