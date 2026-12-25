use std::io::{self, Write};
use vizia::prelude::*;

const STYLE: &str = r#"
    .stage { width: 840px; height: 420px; background-color: #070d10; }
    .stage > * { position-type: absolute; }
    .panel {
        left: 48px; top: 48px; width: 744px; height: 324px; corner-radius: 24px;
        background-image: linear-gradient(to right, #10221f, #101a1e);
        border-width: 1px; border-color: #2a4c42;
        box-shadow: 0px 14px 32px #00000070;
    }
    label, textbox { font-family: "DejaVu Sans"; alignment: left; color: #e7f3ee; }
    label { text-wrap: false; height: 32px; }
    .brand {
        left: 90px; top: 80px; width: 118px;
        font-size: 26px; font-weight: bold; color: #81f1b4;
    }
    .toolkit { left: 211px; top: 82px; width: 180px; font-size: 18px; color: #9db5b0; }
    .ready {
        left: 656px; top: 80px; width: 94px; padding-left: 32px;
        background-color: #14372b; corner-radius: 16px; border-width: 1px; border-color: #265a43;
        color: #9cecc3; font-size: 14px; font-weight: bold;
    }
    .light {
        left: 671px; top: 92px; size: 8px; corner-radius: 50%;
        background-color: #41e58c; box-shadow: 0px 0px 8px #41e58c99;
    }
    .caption { left: 90px; top: 151px; width: 180px; font-size: 16px; font-weight: bold; }
    textbox {
        left: 90px; top: 190px; width: 660px; height: 58px; font-size: 20px;
        padding-left: 18px; padding-right: 18px; corner-radius: 13px;
        border-width: 1px; border-color: #3e5e55; background-color: #081312;
        selection-color: #235e47;
    }
    textbox:focus-visible, textbox:focus {
        outline-width: 0px; border-color: #41e58c; box-shadow: 0px 0px 12px #41e58c33;
    }
    textbox:focus.caret { caret-color: #81f1b4; }
    .rail {
        left: 110px; top: 309px; width: 620px; height: 6px; corner-radius: 3px;
        background-color: #29383e;
    }
    .thumb {
        top: 300px; size: 24px; corner-radius: 50%; background-color: #41e58c;
        border-width: 2px; border-color: #8af9bd; box-shadow: 0px 0px 16px #41e58c99;
    }
"#;

// Vizia associates a transition with the destination rule, in each direction.
const MOTION: &str = r#"
    .thumb { left: 98px; transition: left 450ms ease-out; }
    .thumb.filled { left: 718px; transition: left 450ms ease-out; }
"#;
const SNAP: &str = ".thumb { left: 98px; } .thumb.filled { left: 718px; }";

fn card(cx: &mut Context) {
    let message = Signal::new(String::new());
    VStack::new(cx, move |cx| {
        Element::new(cx).class("panel");
        Label::new(cx, "Gentrix").class("brand").role(Role::Heading);
        Label::new(cx, "/ Vizia").class("toolkit");
        Label::new(cx, "Ready").class("ready");
        Element::new(cx).class("light");
        Label::new(cx, "Message").class("caption");
        Textbox::new(cx, message)
            .name("Message")
            .on_edit(move |_, text| {
                if message.with(|old| old == &text) {
                    return;
                }
                let mut out = io::stdout().lock();
                writeln!(out, "EDIT:{text}").unwrap();
                out.flush().unwrap();
                message.set(text);
            });
        Element::new(cx).class("rail");
        Element::new(cx)
            .class("thumb")
            .toggle_class("filled", message.map(|text| !text.is_empty()));
    })
    .class("stage");
}

fn main() -> Result<(), ApplicationError> {
    Application::new(|cx| {
        let reduced = std::env::var("GENTRIX_REDUCE").as_deref() == Ok("1");
        cx.add_stylesheet(STYLE).unwrap();
        cx.add_stylesheet(if reduced { SNAP } else { MOTION })
            .unwrap();
        Window::new(cx, card)
            .title("Gentrix")
            .position((0, 0))
            .inner_size((840, 420))
            .resizable(false)
            .decorations(false);
    })
    .run()
}
