#[path = "../../protocol.rs"]
mod protocol;

use freya::{elements::image::ImageHandle, engine::prelude::AlphaType, prelude::*};

const BASE: Color = Color::new(0xff0c1411);

fn key_down(event: Event<KeyboardEventData>) {
    let command = match &event.key {
        Key::Named(NamedKey::ArrowDown) => "down",
        Key::Named(NamedKey::ArrowUp) => "up",
        Key::Named(NamedKey::PageDown) => "pagedown",
        Key::Named(NamedKey::PageUp) => "pageup",
        Key::Named(NamedKey::Home) => "home",
        Key::Named(NamedKey::End) => "end",
        Key::Named(NamedKey::Enter) => "enter",
        Key::Character(key) => match key.as_str() {
            "v" | "V" => "v",
            "a" | "s" | "c" => key.as_str(),
            _ => return,
        },
        _ => return,
    };
    protocol::send(command);
}

fn stripe(text: &str, height: f32, background: Color, ink: u32) -> Rect {
    rect()
        .width(Size::fill())
        .height(Size::px(height))
        .padding((0., 22.))
        .main_align(Alignment::Center)
        .background(background)
        .child(
            label()
                .text(text.to_owned())
                .font_family("DejaVu Sans Mono")
                .font_size(16)
                .color(Color::new(ink))
                .max_lines(1)
                .text_overflow(TextOverflow::Ellipsis),
        )
}

fn app() -> impl IntoElement {
    let mut current = use_state(|| None);
    use_hook(move || {
        let (tx, rx) = async_channel::bounded(1);
        std::thread::spawn(move || protocol::read(|page| tx.send_blocking(page).is_ok()));
        spawn(async move {
            while let Ok(page) = rx.recv().await {
                let preview = page.image.map(|pixels| {
                    ImageHandle::from_rgba(320, 400, pixels.into(), AlphaType::Opaque)
                        .expect("validated RGBA thumbnail")
                });
                current.set(Some((page.selected, page.lines, preview)));
            }
            Platform::get().exit();
        });
    });

    let mut view = rect()
        .width(Size::fill())
        .height(Size::fill())
        .background(BASE)
        .on_global_key_down(key_down);
    let page = current.read();
    let Some((selected, lines, preview)) = page.as_ref() else {
        return view;
    };
    view = view
        .child(stripe(&lines[1], 64., BASE, 0xff55ed9d))
        .child(stripe(&lines[2], 42., Color::new(0xff17231e), 0xffabc8bb))
        .children(lines[4..16].iter().enumerate().map(|(i, text)| {
            let active = i == *selected;
            let (bg, ink) = if active {
                (Color::new(0xff41e58c), 0xff08170e)
            } else {
                (BASE, 0xffdbe8e1)
            };
            stripe(text, 36., bg, ink)
                .a11y_role(AccessibilityRole::Row)
                .a11y_alt(text)
                .a11y_builder(|node| node.set_selected(active))
        }))
        .child(stripe(&lines[3], 54., Color::new(0xff1a201b), 0xffffd68a))
        .child(stripe(&lines[16], 52., BASE, 0xff9ec6b2));
    if let Some(handle) = preview {
        view = view.child(
            image(handle.clone())
                .width(Size::px(320.))
                .height(Size::px(400.))
                .position(Position::new_absolute().left(618.).top(122.))
                .sampling_mode(SamplingMode::Nearest)
                .layer(Layer::Overlay),
        );
    }
    view
}

fn main() {
    let window = WindowConfig::new(app)
        .with_title("Gentrix · Freya")
        .with_size(960., 644.)
        .with_background(BASE)
        .with_resizable(false)
        .with_decorations(false);
    launch(LaunchConfig::new().with_window(window));
}
