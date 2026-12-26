use freya::{prelude::*, winit::dpi::PhysicalPosition};

const BASE: Color = Color::new(0xff0d1110);
const PANEL: Color = Color::new(0xff161c1a);
const RULE: Color = Color::new(0xff2c3833);
const GRAY: Color = Color::new(0xff52615b);
const INK: Color = Color::new(0xffeff6f3);
const MUTED: Color = Color::new(0xffa2b5ad);

#[derive(Clone, Copy)]
struct Theme {
    accent: Color,
    selected: Color,
    name: &'static str,
}

const SOURCE: Theme = Theme {
    accent: Color::new(0xff45e594),
    selected: Color::new(0xff19382b),
    name: "Source",
};
const IRIS: Theme = Theme {
    accent: Color::new(0xffbc92ff),
    selected: Color::new(0xff332a44),
    name: "Iris",
};

fn at(x: f32, y: f32, width: f32, height: f32) -> Rect {
    rect()
        .position(Position::new_absolute().left(x).top(y))
        .width(Size::px(width))
        .height(Size::px(height))
}

fn line(text: &'static str, size: i32, ink: Color) -> Rect {
    rect()
        .width(Size::fill())
        .height(Size::px(36.))
        .main_align(Alignment::Center)
        .padding((0., 20.))
        .child(label().text(text).font_size(size).color(ink).max_lines(1))
}

fn action(x: f32, y: f32, w: f32, text: &'static str, ink: Color, mut state: State<bool>) -> Rect {
    at(x, y, w, 38.).child(
        Button::new()
            .width(Size::fill())
            .height(Size::fill())
            .margin(0.)
            .padding(0.)
            .corner_radius(8.)
            .background(Color::new(0xff24302b))
            .hover_background(Color::new(0xff33423b))
            .border_fill(Color::new(0xff42524b))
            .on_press(move |_| state.toggle())
            .child(label().text(text).font_size(14).font_weight(FontWeight::BOLD).color(ink)),
    )
}

fn rail(theme: Theme, inbox: State<bool>) -> Rect {
    let sidebar = at(0., 0., 220., 640.)
        .background(PANEL)
        .child(line("Gentrix", 24, theme.accent).height(Size::px(72.)).font_weight(FontWeight::BOLD))
        .child(line("SPACES", 12, MUTED).font_weight(FontWeight::BOLD))
        .child(line("Laptop", 15, INK))
        .child(line("Gentrix", 15, theme.accent).padding((0., 40.)).font_weight(FontWeight::BOLD).background(theme.selected))
        .child(line("Studio", 15, INK))
        .child(line("DefraDB", 15, MUTED).padding((0., 40.)))
        .child(at(0., 273., 220., 1.).background(RULE))
        .child(at(0., 302., 120., 36.).child(line("AGENTS", 12, MUTED).font_weight(FontWeight::BOLD)))
        .child(action(126., 301., 78., if inbox() { "Tree" } else { "Inbox" }, INK, inbox))
        .child(at(0., 574., 220., 36.).child(line("Laptop   /   Local", 13, MUTED)))
        .child(at(219., 0., 1., 640.).background(RULE));
    let agents = at(0., 352., 219., 108.);
    sidebar.child(if inbox() {
        agents
            .child(line("Codex needs you", 15, theme.accent).font_weight(FontWeight::BOLD).background(theme.selected))
            .child(line("Gents  /  Gentrix", 13, MUTED))
            .child(line("Review the change", 15, INK))
    } else {
        agents
            .child(line("Gents", 15, INK))
            .child(line("Codex", 15, theme.accent).padding((0., 56.)))
            .child(line("OMP", 15, MUTED).padding((0., 56.)))
    })
}

fn header(theme: Theme, iris: State<bool>, wide: bool, review: bool) -> Rect {
    let map = if wide { 34. } else { 25. };
    let tab = |x, text: &'static str, selected| {
        let tab = at(x, 16., 102., 40.).center().corner_radius(7.);
        if selected {
            tab.background(theme.selected).child(
                label().text(text).font_size(15).font_weight(FontWeight::BOLD).color(theme.accent),
            )
        } else {
            tab.child(label().text(text).font_size(15).color(MUTED))
        }
    };
    at(220., 0., 780., 72.)
        .background(PANEL)
        .child(at(26., 23., map, 26.).corner_radius(4.).background(if review { GRAY } else { theme.accent }))
        .child(at(30. + map, 23., 50. - map, 26.).corner_radius(4.).background(if review { theme.accent } else { GRAY }))
        .child(tab(100., "Design", !review))
        .child(tab(212., "Review", review))
        .child(action(617., 17., 128., theme.name, theme.accent, iris))
        .child(at(0., 71., 780., 1.).background(RULE))
}

fn pane(x: f32, width: f32, title: &'static str, bg: Color, stripe: Color) -> Rect {
    at(x, 90., width, 437.)
        .corner_radius(12.)
        .overflow(Overflow::Clip)
        .background(bg)
        .border(Border::new().width(1.).fill(RULE))
        .child(rect().width(Size::fill()).height(Size::px(3.)).background(stripe))
        .child(line(title, 17, INK).font_weight(FontWeight::BOLD).height(Size::px(56.)))
        .child(rect().width(Size::fill()).height(Size::px(1.)).background(RULE))
        .child(rect().height(Size::px(18.)))
}

fn footer(theme: Theme, wide: State<bool>, parked: State<bool>, review: bool, motion: u16) -> Rect {
    at(220., 545., 780., 95.)
        .background(PANEL)
        .child(at(0., 0., 780., 1.).background(RULE))
        .child(action(26., 29., 128., "Resize", INK, wide))
        .child(at(171., 30., 60., 36.).main_align(Alignment::Center).child(
            label().text(if wide() { "68:32" } else { "50:50" }).font_size(13).color(MUTED),
        ))
        .child(action(236., 29., 128., if parked() { "Recover" } else { "Park tab" }, INK, parked))
        .child(at(395. + 14. * motion as f32, 37., 10., 20.).background(theme.accent))
        .child(at(658., 31., 74., 32.).background(if review { GRAY } else { theme.accent }))
}

fn workspace() -> impl IntoElement {
    let iris = use_state(|| false);
    let inbox = use_state(|| false);
    let wide = use_state(|| false);
    let parked = use_state(|| false);
    let mut review = use_state(|| false);
    let mut motion = use_state(|| 0u16);
    let theme = if iris() { IRIS } else { SOURCE };
    let root = rect()
        .expanded()
        .background(BASE)
        .font_family("DejaVu Sans")
        .on_global_key_down(move |e: Event<KeyboardEventData>| {
            if !e.modifiers.is_empty() {
                return;
            }
            match &e.key {
                Key::Character(key) if key == "j" => review.toggle(),
                Key::Character(key) if key == "k" => motion.set((motion() + 1) % 16),
                _ => return,
            }
            e.prevent_default();
        })
        .child(rail(theme, inbox))
        .child(header(theme, iris, wide(), review()))
        .child(footer(theme, wide, parked, review(), motion()));
    if parked() {
        return root.child(
            pane(238., 744., "Parked tabs", PANEL, theme.accent)
                .child(line("Design    /    Gentrix", 15, theme.accent))
                .child(line("Terminal   +   Gents", 15, INK))
                .child(line("Recover to restore this split.", 15, MUTED)),
        );
    }
    let left = if wide() { 498. } else { 366. };
    let terminal = pane(238., left, "Terminal", Color::new(0xff0a0e0d), theme.accent)
        .child(line("~/Gentrix   main", 15, MUTED).font_family("DejaVu Sans Mono"))
        .child(line("$ cargo test", 15, INK).font_family("DejaVu Sans Mono"))
        .child(line("running 32 tests", 15, MUTED).font_family("DejaVu Sans Mono").height(Size::px(30.)))
        .child(line("32 passed    0 failed", 15, theme.accent).font_family("DejaVu Sans Mono").height(Size::px(30.)))
        .child(line(if review() { "$    _" } else { "$ _" }, 15, theme.accent).font_family("DejaVu Sans Mono"));
    let gents = pane(250. + left, 732. - left, "Gents", PANEL, GRAY)
        .child(line("CODEX", 12, theme.accent).font_weight(FontWeight::BOLD))
        .child(line("Review the change", 15, INK).font_weight(FontWeight::BOLD))
        .child(rect().height(Size::px(14.)))
        .child(line("Tests are green.", 15, MUTED))
        .child(line("Ready for your review.", 15, MUTED))
        .child(at(18., 255., 696. - left, 36.).corner_radius(7.).background(theme.selected)
            .child(line("Waiting for you", 13, theme.accent).padding((0., 12.)).font_weight(FontWeight::BOLD)));
    root.child(terminal).child(gents)
}

fn main() {
    let window = WindowConfig::new(workspace)
        .with_title("Gentrix Lab")
        .with_size(1000., 640.)
        .with_window_attributes(|attrs, _| attrs.with_position(PhysicalPosition::new(0, 0)))
        .with_background(BASE)
        .with_resizable(false)
        .with_decorations(false);
    launch(LaunchConfig::new().with_window(window));
}
