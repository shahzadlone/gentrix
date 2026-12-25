use iced::animation::Easing;
use iced::time::{Duration, Instant};
use iced::widget::{Space, column, container, row, stack, text, text_input};
use iced::{
    Animation, Border, Center, Color, Degrees, Element, Fill, Font, Pixels, Point, Shadow,
    Subscription, Vector, color, font, gradient, window,
};
use std::io::{self, Write};

const SANS: Font = Font::with_name("DejaVu Sans");
const BOLD: Font = Font {
    weight: font::Weight::Bold,
    ..SANS
};
const MINT: Color = color!(0x41e58c);
const INK: Color = color!(0xe6f4ee);
const MUTED: Color = color!(0x93aba9);

struct Card {
    value: String,
    thumb: Animation<bool>,
    now: Instant,
    reduced: bool,
}

#[derive(Clone, Debug)]
enum Message {
    Edited(String),
    Frame(Instant),
}

fn boot() -> Card {
    Card {
        value: String::new(),
        thumb: Animation::new(false)
            .duration(Duration::from_millis(450))
            .easing(Easing::EaseOutQuad),
        now: Instant::now(),
        reduced: std::env::var("GENTRIX_REDUCE").as_deref() == Ok("1"),
    }
}

fn update(card: &mut Card, message: Message) {
    match message {
        Message::Frame(now) => card.now = now,
        Message::Edited(value) => {
            if value == card.value {
                return;
            }
            if value.is_empty() != card.value.is_empty() {
                let filled = !value.is_empty();
                if card.reduced {
                    card.thumb = Animation::new(filled);
                } else {
                    card.now = Instant::now();
                    card.thumb.go_mut(filled, card.now);
                }
            }
            card.value = value;
            let mut out = io::stdout().lock();
            writeln!(out, "EDIT:{}", card.value).unwrap();
            out.flush().unwrap();
        }
    }
}

fn subscription(card: &Card) -> Subscription<Message> {
    if card.thumb.is_animating(card.now) {
        window::frames().map(Message::Frame)
    } else {
        Subscription::none()
    }
}

fn outline(color: Color, radius: f32) -> Border {
    Border {
        color,
        radius: radius.into(),
        width: 1.0,
    }
}

fn header() -> Element<'static, Message> {
    let dot = container(Space::new())
        .width(8)
        .height(8)
        .style(|_| container::Style {
            background: Some(MINT.into()),
            border: outline(MINT, 4.0),
            ..Default::default()
        });
    let ready = container(
        row![dot, text("Ready").size(13).color(MINT)]
            .spacing(8)
            .align_y(Center),
    )
    .padding([0, 14])
    .center_y(32)
    .style(|_| container::Style {
        background: Some(color!(0x103328).into()),
        border: outline(color!(0x23573f), 16.0),
        ..Default::default()
    });
    row![
        text("Gentrix").font(BOLD).size(26).color(INK),
        text("/  Iced").size(20).color(MUTED),
        Space::new().width(Fill),
        ready,
    ]
    .spacing(12)
    .height(40)
    .align_y(Center)
    .into()
}

fn indicator(offset: f32) -> Element<'static, Message> {
    let track = container(Space::new())
        .width(620)
        .height(6)
        .style(|_| container::Style {
            background: Some(color!(0x253439).into()),
            border: outline(color!(0x2d3e42), 3.0),
            ..Default::default()
        });
    let thumb = container(Space::new())
        .width(20)
        .height(20)
        .style(|_| container::Style {
            background: Some(MINT.into()),
            border: outline(color!(0x86f5b8), 10.0),
            ..Default::default()
        });
    // Out-of-bounds blur leaves stale pixels with partial damage. Keep the
    // entire halo inside the moving widget, including its translucent edges.
    let halo = |size: f32, alpha| {
        container(Space::new())
            .width(size)
            .height(size)
            .style(move |_| container::Style {
                background: Some(MINT.scale_alpha(alpha).into()),
                border: Border::default().rounded(size / 2.0),
                ..Default::default()
            })
    };
    let marker = stack![
        container(halo(40.0, 0.06)).center(40),
        container(halo(34.0, 0.12)).center(40),
        container(halo(28.0, 0.22)).center(40),
        container(thumb).center(40)
    ];
    stack![
        container(track).center_x(660).center_y(40),
        row![Space::new().width(offset), marker],
    ]
    .into()
}

fn view(card: &Card) -> Element<'_, Message> {
    // TextInput handles selection and preedit; on_input supplies the edited value.
    let entry = text_input("Write a message…", &card.value)
        .on_input(Message::Edited)
        .width(660)
        .size(20)
        .line_height(Pixels(26.0))
        .padding([16, 18])
        .style(|_, status| {
            let stroke = match status {
                text_input::Status::Focused { .. } => MINT,
                text_input::Status::Hovered => color!(0x497568),
                _ => color!(0x304749),
            };
            text_input::Style {
                background: color!(0x081114).into(),
                border: outline(stroke, 13.0),
                icon: MUTED,
                placeholder: color!(0x79918f),
                value: INK,
                selection: color!(0x226348),
            }
        });
    let content = column![
        header(),
        Space::new().height(34),
        container(text("Message").size(15).font(BOLD).color(INK)).center_y(24),
        Space::new().height(12),
        entry,
        Space::new().height(44),
        indicator(card.thumb.interpolate(0.0, 620.0, card.now)),
    ];
    let panel = container(content)
        .padding([32, 42])
        .width(744)
        .height(324)
        .style(|_| container::Style {
            background: Some(
                gradient::Linear::new(Degrees(130.0))
                    .add_stop(0.0, color!(0x142524))
                    .add_stop(1.0, color!(0x0e181e))
                    .into(),
            ),
            border: outline(color!(0x25423d), 26.0),
            ..Default::default()
        });
    // Limit the software renderer's shadow rasterization to the panel's base.
    let base = container(Space::new())
        .width(698)
        .height(8)
        .style(|_| container::Style {
            shadow: Shadow {
                color: Color::BLACK,
                offset: Vector::new(0.0, 6.0),
                blur_radius: 22.0,
            },
            ..Default::default()
        });
    container(stack![
        container(base).center_x(744).align_bottom(324),
        panel
    ])
    .center(Fill)
    .style(|_| color!(0x070d10).into())
    .into()
}

fn main() -> iced::Result {
    iced::application(boot, update, view)
        .title("Gentrix / Iced")
        .position(window::Position::Specific(Point::ORIGIN))
        .window_size((840.0, 420.0))
        .decorations(false)
        .resizable(false)
        .default_font(SANS)
        .subscription(subscription)
        .run()
}
