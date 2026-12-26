use gpui::{
    App, Bounds, Context, Div, FocusHandle, FontWeight, KeyDownEvent, Role, Window,
    WindowBounds, WindowOptions, div, point, prelude::*, px, rgb, size,
};

const BG: u32 = 0x0d1110;
const PANEL: u32 = 0x161c1a;
const RULE: u32 = 0x303c37;
const INK: u32 = 0xf1f6f3;
const MUTED: u32 = 0x9aafa5;
const GRAY: u32 = 0x52615b;

struct Desk {
    focus: FocusHandle,
    inbox: bool,
    iris: bool,
    wide: bool,
    parked: bool,
    next: bool,
    motion: u8,
}

fn rect(x: f32, y: f32, w: f32, h: f32, fill: u32) -> Div {
    div().absolute().left(px(x)).top(px(y)).w(px(w)).h(px(h)).bg(rgb(fill))
}

fn label(x: f32, y: f32, text: &'static str, size: f32, color: u32) -> Div {
    div().absolute().left(px(x)).top(px(y)).whitespace_nowrap()
        .text_size(px(size)).line_height(px(24.)).text_color(rgb(color)).child(text)
}

fn title(x: f32, y: f32, text: &'static str, size: f32, color: u32) -> Div {
    label(x, y, text, size, color).font_weight(FontWeight::BOLD)
}

impl Desk {
    fn accent(&self) -> u32 {
        if self.iris { 0xbc92ff } else { 0x45e594 }
    }

    fn tint(&self) -> u32 {
        if self.iris { 0x30273e } else { 0x17392c }
    }

    fn button(&self, cx: &mut Context<Self>, name: &'static str, x: f32, y: f32, w: f32,
              toggle: fn(&mut Self) -> &mut bool) -> impl IntoElement {
        rect(x, y, w, 40., self.tint()).rounded(px(8.)).id(name)
            .role(Role::Button).aria_label(name).cursor_pointer()
            .flex().items_center().justify_center().text_size(px(14.))
            .font_weight(FontWeight::SEMIBOLD).text_color(rgb(self.accent()))
            .on_click(cx.listener(move |desk, _, _, cx| {
                let flag = toggle(desk);
                *flag = !*flag;
                cx.notify();
            }))
            .child(name)
    }

    fn sidebar(&self, cx: &mut Context<Self>) -> Div {
        let accent = self.accent();
        let mut side = rect(0., 0., 220., 640., PANEL)
            .child(rect(219., 0., 1., 640., RULE))
            .child(rect(21., 24., 6., 24., accent).rounded(px(2.)))
            .child(rect(31., 30., 6., 18., accent).rounded(px(2.)))
            .child(title(49., 24., "Gentrix", 22., INK))
            .child(title(20., 81., "SPACES", 12., MUTED))
            .child(label(21., 116., "Laptop", 15., INK))
            .child(rect(14., 147., 191., 36., self.tint()).rounded(px(7.)))
            .child(rect(28., 161., 8., 8., accent).rounded(px(4.)))
            .child(title(48., 153., "Gentrix", 14., accent))
            .child(label(21., 199., "Studio", 15., INK))
            .child(label(48., 235., "DefraDB", 14., MUTED))
            .child(rect(20., 278., 180., 1., RULE))
            .child(title(20., 308., "AGENTS", 12., MUTED))
            .child(self.button(cx, if self.inbox { "Tree" } else { "Inbox" }, 124., 300., 82., |d| &mut d.inbox))
            .child(rect(20., 588., 8., 8., accent).rounded(px(4.)))
            .child(label(39., 580., "Connected", 13., MUTED));
        if self.inbox {
            side = side.child(title(20., 357., "Codex needs you", 16., INK))
                .child(label(20., 388., "Parent: Gents", 14., MUTED))
                .child(label(20., 421., "Review requested", 14., accent));
        } else {
            side = side.child(title(21., 357., "Gents", 15., INK))
                .child(rect(28., 390., 1., 72., GRAY))
                .child(rect(28., 412., 11., 1., GRAY))
                .child(rect(28., 461., 11., 1., GRAY))
                .child(label(49., 400., "Codex", 15., INK))
                .child(rect(176., 408., 8., 8., accent).rounded(px(4.)))
                .child(label(49., 449., "OMP", 15., MUTED));
        }
        side
    }

    fn header(&self, cx: &mut Context<Self>) -> Div {
        let first = if self.wide { 26. } else { 19. };
        rect(220., 0., 780., 72., BG)
            .child(rect(0., 71., 780., 1., RULE))
            .child(rect(24., 14., 151., 44., self.tint()).rounded(px(8.)))
            .child(rect(38., 25., first, 22., self.accent()).rounded(px(3.)))
            .child(rect(41. + first, 25., 38. - first, 22., MUTED).rounded(px(3.)))
            .child(title(94., 24., "Design", 15., self.accent()))
            .child(label(204., 24., "Review", 15., MUTED))
            .child(self.button(cx, if self.iris { "Iris" } else { "Source" }, 611., 16., 140., |d| &mut d.iris))
    }

    fn panes(&self) -> Div {
        let accent = self.accent();
        let stage = rect(220., 72., 780., 473., BG);
        if self.parked {
            return stage.child(title(32., 36., "Parked tabs", 22., INK))
                .child(rect(32., 89., 716., 98., PANEL).rounded(px(10.))
                    .child(rect(0., 15., 4., 68., accent))
                    .child(title(25., 17., "Design", 17., accent))
                    .child(label(25., 52., "Terminal and Gents saved together", 15., MUTED))
                    .child(rect(572., if self.next { 52. } else { 14. }, 120., 32., self.tint()).rounded(px(6.)))
                    .child(label(588., 18., "Terminal", 14., if self.next { MUTED } else { accent }))
                    .child(label(588., 56., "Gents", 14., if self.next { accent } else { MUTED })));
        }
        let split = if self.wide { 530. } else { 390. };
        let right = 780. - split;
        let console = rect(0., 0., split, 473., BG)
            .child(title(24., 21., "Terminal", 17., INK))
            .child(label(split - 80., 21., "main", 14., MUTED))
            .child(rect(24., 63., split - 48., 1., RULE))
            .child(div().font_family("DejaVu Sans Mono")
                .child(label(24., 98., "$ cargo test", 16., INK))
                .child(label(24., 144., "running 32 tests", 15., MUTED))
                .child(label(24., 177., "32 passed", 16., accent))
                .child(label(24., 224., "$ _", 16., INK))
                .child(rect(if self.next { 76. } else { 56. }, 227., 10., 19., accent)));
        let assistant = rect(split, 0., right, 473., PANEL)
            .child(rect(0., 0., 1., 473., RULE))
            .child(title(24., 21., "Gents", 17., INK))
            .child(rect(right - 36., 29., 8., 8., accent).rounded(px(4.)))
            .child(rect(24., 63., right - 48., 1., RULE))
            .child(label(24., 98., "You", 14., MUTED))
            .child(title(24., 130., "Review the change", 16., INK))
            .child(rect(24., 194., right - 48., 115., BG).rounded(px(8.))
                .child(title(16., 14., "Codex", 14., accent))
                .child(label(16., 47., "All checks passed.", 15., INK))
                .child(label(16., 76., "Ready for review.", 14., MUTED)));
        stage.child(console).child(assistant)
    }

    fn footer(&self, cx: &mut Context<Self>) -> Div {
        rect(220., 545., 780., 95., PANEL)
            .child(rect(0., 0., 780., 1., RULE))
            .child(self.button(cx, "Resize", 24., 28., 132., |d| &mut d.wide))
            .child(label(171., 36., if self.wide { "68:32" } else { "50:50" }, 14., MUTED))
            .child(self.button(cx, if self.parked { "Recover" } else { "Park tab" }, 232., 28., 136., |d| &mut d.parked))
            .child(rect(395., 46., 220., 2., RULE))
            .child(rect(395. + 14. * self.motion as f32, 37., 10., 20., self.accent()))
            .child(rect(651., 27., 88., 40., if self.next { GRAY } else { self.accent() }))
    }

    fn key(&mut self, e: &KeyDownEvent, _: &mut Window, cx: &mut Context<Self>) {
        if e.keystroke.modifiers.modified() { return; }
        match e.keystroke.key.as_str() {
            "j" => self.next = !self.next,
            "k" => self.motion = (self.motion + 1) % 16,
            _ => return,
        }
        cx.stop_propagation();
        cx.notify();
    }
}

impl Render for Desk {
    fn render(&mut self, _: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        div().id("gentrix").role(Role::Application).aria_label("Gentrix")
            .size_full().bg(rgb(BG)).font_family("DejaVu Sans")
            .track_focus(&self.focus).on_key_down(cx.listener(Self::key))
            .child(self.sidebar(cx)).child(self.header(cx)).child(self.panes()).child(self.footer(cx))
    }
}

fn main() {
    gpui_platform::application().run(|cx: &mut App| {
        let bounds = Bounds::new(point(px(0.), px(0.)), size(px(1000.), px(640.)));
        cx.on_window_closed(|cx, _| cx.quit()).detach();
        cx.open_window(WindowOptions {
            window_bounds: Some(WindowBounds::Windowed(bounds)),
            titlebar: None,
            is_resizable: false,
            ..Default::default()
        }, |window, cx| {
            window.set_window_title("Gentrix Lab");
            cx.new(|cx| {
                let focus = cx.focus_handle();
                focus.focus(window, cx);
                Desk { focus, inbox: false, iris: false, wide: false, parked: false, next: false, motion: 0 }
            })
        }).detach_and_log_err(cx);
        cx.activate(true);
    });
}
