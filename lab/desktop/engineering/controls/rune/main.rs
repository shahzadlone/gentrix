use rune::{AppSpec, Color, Cursor, El, Key, KeyEvent, TextStyle, Tx, WindowOptions, el, text_static};

const BG: u32 = 0x0d1110;
const PANEL: u32 = 0x161c1a;
const RULE: u32 = 0x303c37;
const INK: u32 = 0xf1f6f3;
const MUTED: u32 = 0x9aafa5;
const GRAY: u32 = 0x52615b;

#[derive(Default)]
struct Desk {
    inbox: bool,
    iris: bool,
    wide: bool,
    parked: bool,
    next: bool,
    motion: u8,
}

fn rect(x: f32, y: f32, w: f32, h: f32, fill: u32) -> El {
    el().absolute(x, y).size(w, h).fill(Color::srgb(fill))
}

fn label(x: f32, y: f32, text: &'static str, size: f32, color: u32) -> El {
    text_static(text).absolute(x, y).single_line()
        .font(TextStyle::new(size, 450.).lh(24.)).color(Color::srgb(color))
}

fn title(x: f32, y: f32, text: &'static str, size: f32, color: u32) -> El {
    label(x, y, text, size, color).font(TextStyle::new(size, 700.).lh(24.))
}

impl Desk {
    fn accent(&self) -> u32 {
        if self.iris { 0xbc92ff } else { 0x45e594 }
    }

    fn tint(&self) -> u32 {
        if self.iris { 0x30273e } else { 0x17392c }
    }

    fn button(&self, id: &'static str, name: &'static str, x: f32, y: f32, w: f32,
              toggle: fn(&mut Self) -> &mut bool) -> El {
        rect(x, y, w, 40., self.tint()).key(id).role("button").label_static(name)
            .focusable(true).cursor(Cursor::Pointer).center().radius(8.)
            .hover(Color::srgb(RULE))
            .on_press(move |desk: &mut Desk, tx: &mut Tx| {
                tx.instant();
                let flag = toggle(desk);
                *flag = !*flag;
            })
            .child(text_static(name).font(TextStyle::new(14., 600.)).color(Color::srgb(self.accent())))
    }

    fn sidebar(&self) -> El {
        let accent = self.accent();
        let side = rect(0., 0., 220., 640., PANEL).children([
            rect(219., 0., 1., 640., RULE),
            rect(21., 24., 6., 24., accent).radius(2.),
            rect(31., 30., 6., 18., accent).radius(2.),
            title(49., 24., "Gentrix", 22., INK),
            title(20., 81., "SPACES", 12., MUTED),
            label(21., 116., "Laptop", 15., INK),
            rect(14., 147., 191., 36., self.tint()).radius(7.),
            rect(28., 161., 8., 8., accent).radius(4.),
            title(48., 153., "Gentrix", 14., accent),
            label(21., 199., "Studio", 15., INK),
            label(48., 235., "DefraDB", 14., MUTED),
            rect(20., 278., 180., 1., RULE),
            title(20., 308., "AGENTS", 12., MUTED),
            self.button("inbox", if self.inbox { "Tree" } else { "Inbox" }, 124., 300., 82., |d| &mut d.inbox),
            rect(20., 588., 8., 8., accent).radius(4.),
            label(39., 580., "Connected", 13., MUTED),
        ]);
        if self.inbox {
            side.children([
                title(20., 357., "Codex needs you", 16., INK),
                label(20., 388., "Parent: Gents", 14., MUTED),
                label(20., 421., "Review requested", 14., accent),
            ])
        } else {
            side.children([
                title(21., 357., "Gents", 15., INK),
                rect(28., 390., 1., 72., GRAY),
                rect(28., 412., 11., 1., GRAY),
                rect(28., 461., 11., 1., GRAY),
                label(49., 400., "Codex", 15., INK),
                rect(176., 408., 8., 8., accent).radius(4.),
                label(49., 449., "OMP", 15., MUTED),
            ])
        }
    }

    fn header(&self) -> El {
        let first = if self.wide { 26. } else { 19. };
        rect(220., 0., 780., 72., BG).children([
            rect(0., 71., 780., 1., RULE),
            rect(24., 14., 151., 44., self.tint()).radius(8.),
            rect(38., 25., first, 22., self.accent()).radius(3.),
            rect(41. + first, 25., 38. - first, 22., MUTED).radius(3.),
            title(94., 24., "Design", 15., self.accent()),
            label(204., 24., "Review", 15., MUTED),
            self.button("theme", if self.iris { "Iris" } else { "Source" }, 611., 16., 140., |d| &mut d.iris),
        ])
    }

    fn panes(&self) -> El {
        let accent = self.accent();
        let stage = rect(220., 72., 780., 473., BG);
        if self.parked {
            return stage.children([
                title(32., 36., "Parked tabs", 22., INK),
                rect(32., 89., 716., 98., PANEL).radius(10.).children([
                    rect(0., 15., 4., 68., accent),
                    title(25., 17., "Design", 17., accent),
                    label(25., 52., "Terminal and Gents saved together", 15., MUTED),
                    rect(572., if self.next { 52. } else { 14. }, 120., 32., self.tint()).radius(6.),
                    label(588., 18., "Terminal", 14., if self.next { MUTED } else { accent }),
                    label(588., 56., "Gents", 14., if self.next { accent } else { MUTED }),
                ]),
            ]);
        }
        let split = if self.wide { 530. } else { 390. };
        let right = 780. - split;
        let mono = |y, text, ink| {
            text_static(text).absolute(24., y).single_line()
                .font(TextStyle::new(16., 400.).mono().lh(24.)).color(Color::srgb(ink))
        };
        let console = rect(0., 0., split, 473., BG).children([
            title(24., 21., "Terminal", 17., INK),
            label(split - 80., 21., "main", 14., MUTED),
            rect(24., 63., split - 48., 1., RULE),
            mono(98., "$ cargo test", INK),
            mono(144., "running 32 tests", MUTED),
            mono(177., "32 passed", accent),
            mono(224., "$ _", INK),
            rect(if self.next { 76. } else { 56. }, 227., 10., 19., accent),
        ]);
        let assistant = rect(split, 0., right, 473., PANEL).children([
            rect(0., 0., 1., 473., RULE),
            title(24., 21., "Gents", 17., INK),
            rect(right - 36., 29., 8., 8., accent).radius(4.),
            rect(24., 63., right - 48., 1., RULE),
            label(24., 98., "You", 14., MUTED),
            title(24., 130., "Review the change", 16., INK),
            rect(24., 194., right - 48., 115., BG).radius(8.).children([
                title(16., 14., "Codex", 14., accent),
                label(16., 47., "All checks passed.", 15., INK),
                label(16., 76., "Ready for review.", 14., MUTED),
            ]),
        ]);
        stage.children([console, assistant])
    }

    fn footer(&self) -> El {
        rect(220., 545., 780., 95., PANEL).children([
            rect(0., 0., 780., 1., RULE),
            self.button("resize", "Resize", 24., 28., 132., |d| &mut d.wide),
            label(171., 36., if self.wide { "68:32" } else { "50:50" }, 14., MUTED),
            self.button("park", if self.parked { "Recover" } else { "Park tab" }, 232., 28., 136., |d| &mut d.parked),
            rect(395., 46., 220., 2., RULE),
            rect(395. + 14. * self.motion as f32, 37., 10., 20., self.accent()),
            rect(651., 27., 88., 40., if self.next { GRAY } else { self.accent() }),
        ])
    }

    fn key(&mut self, event: &KeyEvent, tx: &mut Tx) -> bool {
        if event.mods != Default::default() { return false; }
        let Key::Text(text) = &event.key else { return false };
        match text.as_str() {
            "j" => self.next = !self.next,
            "k" => self.motion = (self.motion + 1) % 16,
            _ => return false,
        }
        tx.instant();
        true
    }
}

fn main() {
    AppSpec::without_init("Gentrix Lab", (1000., 640.), |desk: &Desk, _| {
        el().w_full().h_full().fill(Color::srgb(BG)).children([
            desk.sidebar(), desk.header(), desk.panes(), desk.footer(),
        ])
    })
    .with_state(Desk::default())
    .on_key_capture(Desk::key)
    .window_options(WindowOptions::default().borderless(true).resizable(false).position((0, 0)))
    .run();
}
