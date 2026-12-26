use floem::{
    Application,
    event::{Event, EventListener, EventPropagation},
    keyboard::Key,
    prelude::*,
    style::CursorStyle,
    window::WindowConfig,
};

const BG: Color = Color::rgb8(0x0d, 0x11, 0x10);
const PANEL: Color = Color::rgb8(0x16, 0x1c, 0x1a);
const RULE: Color = Color::rgb8(0x30, 0x3c, 0x37);
const INK: Color = Color::rgb8(0xf1, 0xf6, 0xf3);
const MUTED: Color = Color::rgb8(0x9a, 0xaf, 0xa5);
const GRAY: Color = Color::rgb8(0x52, 0x61, 0x5b);

#[derive(Clone, Copy)]
struct Desk {
    inbox: RwSignal<bool>,
    iris: RwSignal<bool>,
    wide: RwSignal<bool>,
    parked: RwSignal<bool>,
    next: RwSignal<bool>,
    motion: RwSignal<i32>,
}

fn rect(x: i32, y: i32, w: i32, h: i32, fill: Color) -> impl IntoView {
    empty().style(move |s| s.absolute().inset_left(x).inset_top(y).size(w, h).background(fill))
}

fn line(x: i32, y: i32, text: &'static str, size: i32, color: Color) -> Label {
    static_label(text).style(move |s| {
        s.absolute().inset_left(x).inset_top(y).height(24).items_center().font_size(size).color(color)
    })
}

fn title(x: i32, y: i32, text: &'static str, size: i32, color: Color) -> Label {
    line(x, y, text, size, color).style(|s| s.font_bold())
}

impl Desk {
    fn accent(self) -> Color {
        if self.iris.get() { Color::rgb8(0xbc, 0x92, 0xff) } else { Color::rgb8(0x45, 0xe5, 0x94) }
    }

    fn tint(self) -> Color {
        if self.iris.get() { Color::rgb8(0x30, 0x27, 0x3e) } else { Color::rgb8(0x17, 0x39, 0x2c) }
    }

    fn button(self, caption: Label, x: i32, y: i32, w: i32, flag: RwSignal<bool>) -> Button {
        button(caption)
            .action(move || flag.update(|v| *v = !*v))
            .style(move |s| {
                s.absolute().inset_left(x).inset_top(y).size(w, 40).border_radius(8)
                    .background(self.tint()).color(self.accent()).items_center().justify_center()
                    .font_size(14).font_bold().cursor(CursorStyle::Pointer)
                    .hover(|s| s.background(RULE))
            })
    }

    fn dot(self, x: i32, y: i32) -> impl IntoView {
        empty().style(move |s| {
            s.absolute().inset_left(x).inset_top(y).size(8, 8).border_radius(4).background(self.accent())
        })
    }

    fn sidebar(self) -> Stack {
        let spaces = stack((
            rect(21, 24, 6, 24, BG).style(move |s| s.background(self.accent()).border_radius(2)),
            rect(31, 30, 6, 18, BG).style(move |s| s.background(self.accent()).border_radius(2)),
            title(49, 24, "Gentrix", 22, INK),
            title(20, 81, "SPACES", 12, MUTED),
            line(21, 116, "Laptop", 15, INK),
            rect(14, 147, 191, 36, BG).style(move |s| s.background(self.tint()).border_radius(7)),
            self.dot(28, 161),
            title(48, 153, "Gentrix", 14, INK).style(move |s| s.color(self.accent())),
            line(21, 199, "Studio", 15, INK),
            line(48, 235, "DefraDB", 14, MUTED),
            rect(20, 278, 180, 1, RULE),
            title(20, 308, "AGENTS", 12, MUTED),
            self.button(label(move || if self.inbox.get() { "Tree" } else { "Inbox" }), 124, 300, 82, self.inbox),
        )).style(|s| s.absolute().inset(0).height(340));
        let tree = stack((
            title(21, 7, "Gents", 15, INK),
            rect(28, 40, 1, 72, GRAY),
            rect(28, 62, 11, 1, GRAY),
            rect(28, 111, 11, 1, GRAY),
            line(49, 50, "Codex", 15, INK),
            self.dot(176, 58),
            line(49, 99, "OMP", 15, MUTED),
        )).style(move |s| s.absolute().inset_top(350).size(220, 180).apply_if(self.inbox.get(), |s| s.hide()));
        let inbox = stack((
            title(20, 7, "Codex needs you", 16, INK),
            line(20, 38, "Parent: Gents", 14, MUTED),
            line(20, 71, "Review requested", 14, INK).style(move |s| s.color(self.accent())),
        )).style(move |s| s.absolute().inset_top(350).size(220, 180).apply_if(!self.inbox.get(), |s| s.hide()));
        stack((
            spaces, tree, inbox,
            self.dot(20, 588),
            line(39, 580, "Connected", 13, MUTED),
            rect(219, 0, 1, 640, RULE),
        )).style(|s| s.size(220, 640).background(PANEL))
    }

    fn header(self) -> Stack {
        let first = move || if self.wide.get() { 26 } else { 19 };
        stack((
            rect(0, 71, 780, 1, RULE),
            rect(24, 14, 151, 44, BG).style(move |s| s.background(self.tint()).border_radius(8)),
            empty().style(move |s| s.absolute().inset_left(38).inset_top(25).size(first(), 22)
                .background(self.accent()).border_radius(3)),
            empty().style(move |s| s.absolute().inset_left(41 + first()).inset_top(25).size(38 - first(), 22)
                .background(MUTED).border_radius(3)),
            title(94, 24, "Design", 15, INK).style(move |s| s.color(self.accent())),
            line(204, 24, "Review", 15, MUTED),
            self.button(label(move || if self.iris.get() { "Iris" } else { "Source" }), 611, 16, 140, self.iris),
        )).style(|s| s.size(780, 72))
    }

    fn panes(self) -> Stack {
        let left = move || if self.wide.get() { 530 } else { 390 };
        let terminal = stack((
            title(24, 21, "Terminal", 17, INK),
            line(0, 21, "main", 14, MUTED).style(move |s| s.inset_left(left() - 80)),
            rect(24, 63, 1, 1, RULE).style(move |s| s.width(left() - 48)),
            stack((
                line(24, 8, "$ cargo test", 16, INK),
                line(24, 54, "running 32 tests", 15, MUTED),
                line(24, 87, "32 passed", 16, INK).style(move |s| s.color(self.accent())),
                line(24, 134, "$ _", 16, INK),
                empty().style(move |s| s.absolute().inset_left(if self.next.get() { 76 } else { 56 })
                    .inset_top(137).size(10, 19).background(self.accent())),
            )).style(|s| s.absolute().inset_top(90).width_full().height(200).font_family("DejaVu Sans Mono".to_owned())),
        )).style(move |s| s.size(left(), 473));
        let assistant = stack((
            rect(0, 0, 1, 473, RULE),
            title(24, 21, "Gents", 17, INK),
            self.dot(0, 29).style(move |s| s.inset_left(780 - left() - 36)),
            rect(24, 63, 1, 1, RULE).style(move |s| s.width(780 - left() - 48)),
            line(24, 98, "You", 14, MUTED),
            title(24, 130, "Review the change", 16, INK),
            stack((
                title(16, 14, "Codex", 14, INK).style(move |s| s.color(self.accent())),
                line(16, 47, "All checks passed.", 15, INK),
                line(16, 76, "Ready for review.", 14, MUTED),
            )).style(|s| s.absolute().inset_left(24).inset_right(24).inset_top(194)
                .height(115).background(BG).border_radius(8)),
        )).style(move |s| s.size(780 - left(), 473).background(PANEL));
        let shelf = stack((
            title(32, 36, "Parked tabs", 22, INK),
            stack((
                rect(0, 15, 4, 68, BG).style(move |s| s.background(self.accent())),
                title(25, 17, "Design", 17, INK).style(move |s| s.color(self.accent())),
                line(25, 52, "Terminal and Gents saved together", 15, MUTED),
                empty().style(move |s| s.absolute().inset_left(572).inset_top(if self.next.get() { 52 } else { 14 })
                    .size(120, 32).background(self.tint()).border_radius(6)),
                line(588, 18, "Terminal", 14, MUTED)
                    .style(move |s| s.color(if self.next.get() { MUTED } else { self.accent() })),
                line(588, 56, "Gents", 14, MUTED)
                    .style(move |s| s.color(if self.next.get() { self.accent() } else { MUTED })),
            )).style(|s| s.absolute().inset_left(32).inset_top(89).size(716, 98).background(PANEL).border_radius(10)),
        )).style(move |s| s.size_full().apply_if(!self.parked.get(), |s| s.hide()));
        stack((
            h_stack((terminal, assistant)).style(move |s| s.size_full().apply_if(self.parked.get(), |s| s.hide())),
            shelf,
        )).style(|s| s.size(780, 473))
    }

    fn footer(self) -> Stack {
        stack((
            rect(0, 0, 780, 1, RULE),
            self.button(static_label("Resize"), 24, 28, 132, self.wide),
            label(move || if self.wide.get() { "68:32" } else { "50:50" })
                .style(|s| s.absolute().inset_left(171).inset_top(36).height(24).items_center().font_size(14).color(MUTED)),
            self.button(label(move || if self.parked.get() { "Recover" } else { "Park tab" }), 232, 28, 136, self.parked),
            rect(395, 46, 220, 2, RULE),
            empty().style(move |s| s.absolute().inset_left(395 + 14 * self.motion.get()).inset_top(37)
                .size(10, 20).background(self.accent())),
            empty().style(move |s| s.absolute().inset_left(651).inset_top(27).size(88, 40)
                .background(if self.next.get() { GRAY } else { self.accent() })),
        )).style(|s| s.size(780, 95).background(PANEL))
    }

    fn key(self, event: &Event) -> EventPropagation {
        if let Event::KeyDown(e) = event {
            if let Key::Character(text) = &e.key.logical_key {
                if e.modifiers.is_empty() {
                    match text.as_str() {
                        "j" => self.next.update(|v| *v = !*v),
                        "k" => self.motion.update(|i| *i = (*i + 1) % 16),
                        _ => return EventPropagation::Continue,
                    }
                    return EventPropagation::Stop;
                }
            }
        }
        EventPropagation::Continue
    }
}

fn workspace() -> impl IntoView {
    let desk = Desk {
        inbox: create_rw_signal(false),
        iris: create_rw_signal(false),
        wide: create_rw_signal(false),
        parked: create_rw_signal(false),
        next: create_rw_signal(false),
        motion: create_rw_signal(0),
    };
    h_stack((
        desk.sidebar(),
        v_stack((desk.header(), desk.panes(), desk.footer())).style(|s| s.size(780, 640)),
    ))
    .style(|s| s.size(1000, 640).background(BG).font_family("DejaVu Sans".to_owned()))
    .on_event(EventListener::KeyDown, move |event| desk.key(event))
}

fn main() {
    let config = WindowConfig::default()
        .title("Gentrix Lab")
        .position((0., 0.).into())
        .size((1000., 640.))
        .undecorated(true)
        .resizable(false)
        .apply_default_theme(false);
    Application::new().window(|_| workspace(), Some(config)).run();
}
