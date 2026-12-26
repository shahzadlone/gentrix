use iced::keyboard::{self, Key};
use iced::widget::{Space, button, column, container, row, text};
use iced::{Border, Center, Color, Element, Fill, Font, Length, Point, color, font, window};

const CANVAS: Color = color!(0x0d1110);
const PANEL: Color = color!(0x161c1a);
const RULE: Color = color!(0x303d37);
const INK: Color = color!(0xeff7f3);
const MUTED: Color = color!(0x9fb3a9);
const GRAY: Color = color!(0x52615b);
const SANS: Font = Font::with_name("DejaVu Sans");
const BOLD: Font = Font { weight: font::Weight::Bold, ..SANS };
const MONO: Font = Font::with_name("DejaVu Sans Mono");

type Widget = Element<'static, Action>;

#[derive(Default)]
struct Desk {
    iris: bool,
    inbox: bool,
    wide: bool,
    parked: bool,
    second: bool,
    motion: u32,
}

#[derive(Debug, Clone, Copy)]
enum Action {
    Theme,
    Inbox,
    Resize,
    Park,
    Select,
    Advance,
}

fn update(desk: &mut Desk, action: Action) {
    match action {
        Action::Theme => desk.iris = !desk.iris,
        Action::Inbox => desk.inbox = !desk.inbox,
        Action::Resize => desk.wide = !desk.wide,
        Action::Park => desk.parked = !desk.parked,
        Action::Select => desk.second = !desk.second,
        Action::Advance => desk.motion = (desk.motion + 1) % 16,
    }
}

fn rounded(fill: Color, radius: f32) -> container::Style {
    container::Style {
        background: Some(fill.into()),
        border: Border { radius: radius.into(), ..Default::default() },
        ..Default::default()
    }
}

fn block(w: impl Into<Length>, h: impl Into<Length>, radius: f32, fill: Color) -> Widget {
    container(Space::new()).width(w).height(h)
        .style(move |_| rounded(fill, radius)).into()
}

fn label(s: &'static str, size: u32, ink: Color) -> Widget {
    text(s).size(size).color(ink).wrapping(text::Wrapping::None).into()
}

fn control(s: &'static str, action: Action, w: u32, h: u32, ink: Color, fill: Color) -> Widget {
    button(container(label(s, 15, ink)).center_x(Fill).center_y(Fill))
        .padding(0).width(w).height(h).on_press(action)
        .style(move |_, status| button::Style {
            background: Some(fill.into()),
            border: Border {
                radius: 7.0.into(), width: 1.,
                color: if status == button::Status::Active { RULE } else { ink },
            },
            ..Default::default()
        }).into()
}

fn line(x: u32, h: u32, content: impl Into<Widget>) -> Widget {
    row![Space::new().width(x), content.into()].height(h).align_y(Center).into()
}

fn agent(desk: &Desk, second: bool, accent: Color, tint: Color) -> Widget {
    let (name, status) = match (desk.inbox, second) {
        (false, false) => ("Codex", "Needs you"),
        (false, true) => ("OMP", "Running"),
        (true, false) => ("Codex needs you", "Parent: Gents"),
        (true, true) => ("OMP is running", "Parent: Gents"),
    };
    let selected = desk.second == second;
    let ink = if selected { accent } else { INK };
    let row = row![
        block(3, 38, 1., if selected { accent } else { PANEL }),
        Space::new().width(if desk.inbox { 8 } else { 27 }),
        column![label(name, 15, ink), label(status, 13, MUTED)].spacing(4),
    ].align_y(Center);
    container(row).width(192).center_y(56)
        .style(move |_| rounded(if selected { tint } else { PANEL }, 6.)).into()
}

fn rail(desk: &Desk, accent: Color, tint: Color) -> Widget {
    let brand = row![
        column![block(23, 5, 2., accent), block(15, 5, 2., accent), block(20, 5, 2., accent)].spacing(4),
        text("Gentrix").size(24).font(BOLD).color(INK),
    ].spacing(12).align_y(Center);
    let active = container(line(30, 36, label("Gentrix", 16, accent)))
        .width(192).style(move |_| rounded(tint, 6.));
    let agents = row![
        container(label("AGENTS", 12, MUTED)).width(102),
        control(if desk.inbox { "Nested" } else { "Inbox" }, Action::Inbox, 82, 36,
            accent, if desk.inbox { tint } else { CANVAS }),
    ].align_y(Center);
    let status = row![block(8, 8, 4., accent), label("Local workspace", 14, MUTED)]
        .spacing(12).align_y(Center);
    container(column![
        line(22, 71, brand), block(Fill, 1, 0., RULE),
        line(22, 54, label("SPACES", 12, MUTED)),
        line(22, 32, label("Laptop", 16, INK)),
        line(14, 36, active),
        line(22, 46, label("Studio", 16, INK)),
        line(44, 30, label("DefraDB", 16, MUTED)),
        line(20, 29, block(180, 1, 0., RULE)),
        line(22, 42, agents),
        line(22, 51, label(if desk.inbox { "Needs attention" } else { "Gents" }, 16, INK)),
        line(14, 56, agent(desk, false, accent, tint)),
        Space::new().height(4),
        line(14, 56, agent(desk, true, accent, tint)),
        Space::new().height(Fill),
        block(Fill, 1, 0., RULE), line(22, 94, status),
    ]).width(219).height(640).style(|_| PANEL.into()).into()
}

fn header(desk: &Desk, accent: Color, tint: Color) -> Widget {
    let width = if desk.wide { 24 } else { 18 };
    let mini = row![block(width, 20, 2., accent), block(36 - width, 20, 2., accent)].spacing(4);
    let tab = container(row![mini, label("Design", 17, accent)].spacing(14).align_y(Center))
        .padding([0, 14]).width(152).center_y(44).style(move |_| rounded(tint, 7.));
    row![
        Space::new().width(20), tab, Space::new().width(26), label("Review", 16, MUTED),
        Space::new().width(Fill),
        control(if desk.iris { "Iris" } else { "Source" }, Action::Theme, 142, 40, accent, tint),
        Space::new().width(28),
    ].height(71).align_y(Center).into()
}

fn panes(desk: &Desk, accent: Color, tint: Color) -> Widget {
    if desk.parked {
        let shelf = container(column![
            line(24, 65, label("Design", 21, accent)),
            line(24, 26, label("Terminal  /  Gents     ·     Layout saved", 16, INK)),
        ]).width(724).height(116).style(|_| rounded(PANEL, 9.));
        return column![
            line(28, 71, label("PARKED TABS", 13, MUTED)),
            line(28, 116, shelf),
        ].height(473).into();
    }
    let left = if desk.wide { 530 } else { 390 };
    let terminal = column![
        row![
            Space::new().width(24), label("Terminal", 18, INK), Space::new().width(Fill),
            container(label("main", 14, MUTED)).width(75),
        ].height(56).align_y(Center),
        block(Fill, 1, 0., RULE), Space::new().height(19),
        line(24, 36, text("$ cargo test").size(17).font(MONO).color(INK)),
        line(24, 36, text("32 passed").size(17).font(MONO).color(accent)),
        line(24, 50, text("$ _").size(17).font(MONO).color(INK)),
        Space::new().height(Fill), line(24, 66, label("gentrix  /  workspace", 14, MUTED)),
    ].width(left);
    let badge = container(line(14, 34, label("Awaiting review", 15, accent)))
        .width(159).style(move |_| rounded(tint, 6.));
    let gents = container(column![
        row![
            Space::new().width(23), label("Gents", 18, INK), Space::new().width(Fill),
            block(8, 8, 4., accent), Space::new().width(24),
        ].height(56).align_y(Center),
        block(Fill, 1, 0., RULE), Space::new().height(20),
        line(23, 32, label("CODEX", 12, accent)),
        line(23, 36, label("Review the change", 19, INK)),
        line(23, 36, label("All checks passed.", 15, MUTED)),
        Space::new().height(10), line(23, 34, badge),
        Space::new().height(Fill), line(23, 66, label("2 sub-agents", 14, MUTED)),
    ]).width(Fill).style(|_| PANEL.into());
    row![terminal, block(1, Fill, 0., RULE), gents].height(473).into()
}

fn footer(desk: &Desk, accent: Color, tint: Color) -> Widget {
    let playhead = row![Space::new().width(25 + 14 * desk.motion), block(10, 20, 0., accent)]
        .width(285);
    row![
        Space::new().width(20), control("Resize", Action::Resize, 140, 46, INK, PANEL),
        Space::new().width(70),
        control(if desk.parked { "Recover" } else { "Park tab" }, Action::Park, 140, 46, accent, tint),
        playhead, block(80, 36, 0., if desk.second { GRAY } else { accent }),
    ].height(92).align_y(Center).into()
}

fn view(desk: &Desk) -> Element<'_, Action> {
    let (accent, tint) = if desk.iris {
        (color!(0xbc92ff), color!(0x312742))
    } else {
        (color!(0x45e594), color!(0x18392b))
    };
    let main = column![
        header(desk, accent, tint), block(Fill, 1, 0., RULE),
        panes(desk, accent, tint), block(Fill, 1, 0., RULE), footer(desk, accent, tint),
    ].width(780).height(640);
    container(row![rail(desk, accent, tint), block(1, 640, 0., RULE), main])
        .style(|_| CANVAS.into()).into()
}

fn main() -> iced::Result {
    iced::application(Desk::default, update, view)
        .title("Gentrix Lab")
        .position(window::Position::Specific(Point::ORIGIN))
        .window_size((1000., 640.))
        .resizable(false).decorations(false).default_font(SANS)
        .subscription(|_| iced::event::listen().filter_map(|event| match event {
            iced::Event::Keyboard(keyboard::Event::KeyPressed { key, modifiers, .. })
                if modifiers.is_empty() => match key.as_ref() {
                    Key::Character("j") => Some(Action::Select),
                    Key::Character("k") => Some(Action::Advance),
                    _ => None,
                },
            _ => None,
        }))
        .run()
}
