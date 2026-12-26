use vizia::prelude::*;

const STYLE: &str = r#"
    .desk { width: 1000px; height: 640px; background-color: #0d1110; }
    .desk > *, .header > *, .footer > * { position-type: absolute; }
    .rail, .header, .footer, .pane { background-color: #161c1a; }
    label { width: 1s; height: 36px; padding-left: 20px; alignment: left;
            font-family: "DejaVu Sans"; font-size: 15px; color: #eff6f3;
            text-wrap: false; overflow: hidden; }
    .muted, .section, .small { color: #a2b5ad; }
    .section { font-size: 12px; font-weight: bold; }
    .small { font-size: 13px; }
    .active { background-color: #19382b; font-weight: bold; }
    .iris .active { background-color: #332a44; }
    .accent, .active { color: #45e594; }
    .iris .accent, .iris .active { color: #bc92ff; }
    .off { background-color: #52615b; }
    .fill { background-color: #45e594; }
    .iris .fill { background-color: #bc92ff; }
    .rail { left: 0px; top: 0px; width: 219px; height: 640px; }
    .separator { left: 219px; top: 0px; width: 1px; height: 640px; background-color: #2c3833; }
    .brand { height: 72px; font-size: 24px; font-weight: bold; }
    .project { padding-left: 40px; }
    .child { padding-left: 56px; }
    .rule { height: 1px; background-color: #2c3833; }
    .desk button { height: 38px; width: 128px; padding: 0px; border-width: 1px;
                   border-color: #42524b; corner-radius: 8px; background-color: #24302b; }
    .desk button:hover { border-color: #9db1a8; }
    .desk button label { padding-left: 0px; font-size: 14px; alignment: center; font-weight: bold; }
    .desk button.inbox { position-type: absolute; left: 126px; top: 301px; width: 78px; }
    .header { left: 220px; top: 0px; width: 780px; height: 72px; }
    .map { top: 23px; height: 26px; corner-radius: 4px; }
    .tab { top: 16px; height: 40px; width: 102px; corner-radius: 7px; alignment: center; padding-left: 0px; }
    .theme { top: 17px; left: 617px; }
    .canvas { left: 238px; top: 90px; width: 744px; height: 437px; }
    .pane { height: 437px; border-width: 1px; border-color: #2c3833; corner-radius: 12px; overflow: hidden; }
    .stripe { height: 3px; }
    .title { height: 56px; font-size: 17px; font-weight: bold; }
    .term { background-color: #0a0e0d; }
    .mono { font-family: "DejaVu Sans Mono"; }
    .result { height: 30px; }
    .message { font-weight: bold; }
    .status-row { padding: 18px; height: 72px; }
    .status { padding-left: 12px; font-size: 13px; corner-radius: 7px; }
    .footer { left: 220px; top: 545px; width: 780px; height: 95px; }
    .footer button { top: 29px; }
    .footer .small { top: 30px; left: 171px; padding-left: 0px; width: 60px; }
    .pulse { top: 31px; left: 658px; width: 74px; height: 32px; }
    .playhead { top: 37px; width: 10px; height: 20px; }
"#;

#[derive(Default)]
struct Workspace {
    iris: Signal<bool>,
    inbox: Signal<bool>,
    wide: Signal<bool>,
    parked: Signal<bool>,
    review: Signal<bool>,
    motion: Signal<u16>,
}

fn gap(cx: &mut Context, height: f32) {
    Element::new(cx).height(Pixels(height)).hidden(true);
}

fn heading(cx: &mut Context, title: &'static str, accent: bool) {
    Element::new(cx).class("stripe").class(if accent { "fill" } else { "off" });
    Label::new(cx, title).class("title").role(Role::Heading);
    Element::new(cx).class("rule");
    gap(cx, 18.);
}

impl Workspace {
    fn sidebar(&self, cx: &mut Context) {
        let inbox = self.inbox;
        VStack::new(cx, |cx| {
            Label::new(cx, "Gentrix").class("brand").class("accent").role(Role::Heading);
            Label::new(cx, "SPACES").class("section").role(Role::Heading);
            Label::new(cx, "Laptop");
            Label::new(cx, "Gentrix").class("project").class("active");
            Label::new(cx, "Studio");
            Label::new(cx, "DefraDB").class("project").class("muted");
            gap(cx, 21.);
            Element::new(cx).class("rule");
            gap(cx, 28.);
            Label::new(cx, "AGENTS").class("section").role(Role::Heading);
            Button::new(cx, |cx| Label::new(cx, inbox.map(|v| if *v { "Tree" } else { "Inbox" })))
                .class("inbox")
                .on_press(move |_| inbox.set(!inbox.get()));
            gap(cx, 14.);
            VStack::new(cx, |cx| {
                Label::new(cx, "Gents");
                Label::new(cx, "Codex").class("child").class("accent");
                Label::new(cx, "OMP").class("child").class("muted");
            })
            .display(inbox.map(|v| !*v)).hidden(inbox);
            VStack::new(cx, |cx| {
                Label::new(cx, "Codex needs you").class("active");
                Label::new(cx, "Gents  /  Gentrix").class("small");
                Label::new(cx, "Review the change");
            })
            .display(inbox).hidden(inbox.map(|v| !*v));
            Label::new(cx, "Laptop   /   Local").class("small")
                .position_type(PositionType::Absolute).top(Pixels(574.));
        })
        .class("rail").role(Role::Navigation).name("Workspace");
        Element::new(cx).class("separator");
    }

    fn header(&self, cx: &mut Context) {
        let iris = self.iris;
        HStack::new(cx, |cx| {
            for (right, title, x) in [(false, "Design", 100.), (true, "Review", 212.)] {
                let selected = self.review.map(move |r| *r == right);
                Element::new(cx)
                    .class("map")
                    .class("off")
                    .toggle_class("fill", selected)
                    .left(self.wide.map(move |w| Pixels(if right { if *w { 64. } else { 55. } } else { 26. })))
                    .width(self.wide.map(move |w| Pixels(if !*w { 25. } else if right { 16. } else { 34. })));
                Label::new(cx, title)
                    .class("tab").class("muted").left(Pixels(x))
                    .toggle_class("active", selected).accessibility_selected(selected);
            }
            Button::new(cx, |cx| {
                Label::new(cx, iris.map(|v| if *v { "Iris" } else { "Source" })).class("accent")
            })
            .class("theme").on_press(move |_| iris.set(!iris.get()));
            Element::new(cx).class("rule").top(Pixels(71.)).width(Pixels(780.));
        })
        .class("header");
    }

    fn panes(&self, cx: &mut Context) {
        let visible = self.parked.map(|p| !*p);
        HStack::new(cx, |cx| {
            VStack::new(cx, |cx| {
                heading(cx, "Terminal", true);
                Label::new(cx, "~/Gentrix   main").class("mono").class("muted");
                Label::new(cx, "$ cargo test").class("mono");
                Label::new(cx, "running 32 tests").class("mono").class("result").class("muted");
                Label::new(cx, "32 passed    0 failed").class("mono").class("result").class("accent");
                Label::new(cx, self.review.map(|v| if *v { "$    _" } else { "$ _" }))
                    .class("mono").class("accent");
            })
            .class("pane").class("term").role(Role::Terminal)
            .width(self.wide.map(|w| Pixels(if *w { 498. } else { 366. })));
            Element::new(cx).width(Pixels(12.));
            VStack::new(cx, |cx| {
                heading(cx, "Gents", false);
                Label::new(cx, "CODEX").class("section").class("accent");
                Label::new(cx, "Review the change").class("message");
                gap(cx, 14.);
                Label::new(cx, "Tests are green.").class("muted");
                Label::new(cx, "Ready for your review.").class("muted");
                HStack::new(cx, |cx| {
                    Label::new(cx, "Waiting for you").class("status").class("active");
                })
                .class("status-row");
            })
            .class("pane");
        })
        .class("canvas").display(visible).hidden(self.parked);
        VStack::new(cx, |cx| {
            heading(cx, "Parked tabs", true);
            Label::new(cx, "Design    /    Gentrix").class("accent");
            Label::new(cx, "Terminal   +   Gents");
            Label::new(cx, "Recover to restore this split.").class("muted");
        })
        .class("canvas").class("pane").display(self.parked).hidden(visible);
    }

    fn footer(&self, cx: &mut Context) {
        let wide = self.wide;
        let parked = self.parked;
        HStack::new(cx, |cx| {
            Element::new(cx).class("rule").width(Pixels(780.));
            Button::new(cx, |cx| Label::new(cx, "Resize"))
                .left(Pixels(26.)).on_press(move |_| wide.set(!wide.get()));
            Label::new(cx, wide.map(|w| if *w { "68:32" } else { "50:50" })).class("small");
            Button::new(cx, |cx| Label::new(cx, parked.map(|p| if *p { "Recover" } else { "Park tab" })))
                .left(Pixels(236.)).on_press(move |_| parked.set(!parked.get()));
            Element::new(cx).class("playhead").class("fill")
                .left(self.motion.map(|m| Pixels(395. + 14. * *m as f32)));
            Element::new(cx).class("pulse").class("off").toggle_class("fill", self.review.map(|r| !*r));
        })
        .class("footer");
    }
}

fn workspace(cx: &mut Context) {
    let desk = Workspace::default();
    let review = desk.review;
    let motion = desk.motion;
    cx.add_global_listener(move |cx, event| {
        event.map(|event, _| {
            if let WindowEvent::KeyDown(_, Some(Key::Character(key))) = event
                && cx.modifiers().is_empty()
            {
                match key.as_str() {
                    "j" => review.set(!review.get()),
                    "k" => motion.set((motion.get() + 1) % 16),
                    _ => {}
                }
            }
        })
    });
    VStack::new(cx, |cx| {
        desk.sidebar(cx);
        desk.header(cx);
        desk.panes(cx);
        desk.footer(cx);
    })
    .class("desk").toggle_class("iris", desk.iris);
}

fn main() -> Result<(), ApplicationError> {
    Application::new(|cx| {
        cx.add_stylesheet(STYLE).unwrap();
        Window::new(cx, workspace)
            .title("Gentrix Lab")
            .position((0, 0))
            .inner_size((1000, 640))
            .resizable(false)
            .decorations(false);
    })
    .run()
}
