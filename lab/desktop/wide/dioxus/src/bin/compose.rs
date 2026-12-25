use anyrender_vello_cpu::VelloCpuWindowRenderer;
use blitz_shell::{BlitzApplication, WindowConfig, create_default_event_loop};
use dioxus::prelude::*;
use dioxus_native_dom::{DioxusDocument, DocumentConfig};
use std::io::{self, Write};
use winit::{
    dpi::{LogicalPosition, LogicalSize},
    window::Window,
};

// Blitz Paint draws a black caret, so use a light inset writing surface.
const STYLE: &str = r#"
    body { margin: 0; width: 840px; height: 420px; background: #070d10;
           color: #effff8; font: 16px 'DejaVu Sans', sans-serif; }
    main { position: relative; width: 840px; height: 420px; }
    div, label, input { position: absolute; box-sizing: border-box; white-space: pre; }
    .panel { left: 48px; top: 48px; width: 744px; height: 324px;
             background: #102120;
             border: 1px solid #305449; border-radius: 26px; }
    .brand { left: 90px; top: 84px; font-size: 24px; font-weight: bold; line-height: 32px; }
    .toolkit { left: 210px; top: 84px; color: #9dbdb5; line-height: 32px; }
    .status { left: 654px; top: 84px; width: 96px; height: 32px;
              color: #9cf9c6; background: #173c30; border: 1px solid #296044;
              border-radius: 16px; font-size: 14px; line-height: 30px; text-align: center; }
    label { left: 90px; top: 158px; line-height: 22px; font-weight: bold; color: #c6ddd6; }
    input { left: 90px; top: 190px; width: 660px; height: 58px; margin: 0;
            padding: 14px 18px; border: 2px solid #8ebaaa; border-radius: 12px;
            font: 20px 'DejaVu Sans', sans-serif; line-height: 26px;
            color: #091d18; background: #dceee9; }
    input:focus { outline: none; border-color: #41e58c; }
    .track { left: 90px; top: 309px; width: 660px; height: 6px;
             background: #30454a; border-radius: 3px; }
    .thumb { top: 294px; left: 92px; width: 36px; height: 36px; border-radius: 18px;
             background: #41e58c33; }
    .core { left: 7px; top: 7px; width: 22px; height: 22px; border-radius: 11px;
            background: #41e58c; }
    .filled { left: 712px; }
"#;

fn compose() -> Element {
    let mut previous = use_hook(|| Signal::new(String::new()));
    let mut filled = use_hook(|| Signal::new(false));
    rsx! {
        div { class: "panel" }
        div { class: "brand", "Gentrix" }
        div { class: "toolkit", "/  Dioxus Native" }
        div { class: "status", "Ready" }
        label { r#for: "message", "Message" }
        // Blitz 0.2 initializes a missing value to a space. Seed it once, then
        // leave the editor, selection and IME composition entirely to Blitz.
        input {
            id: "message", aria_label: "Message", r#type: "text", value: "",
            oninput: move |event| {
                let text = event.value();
                // Blitz can dispatch input for a copy or a deletion at the boundary.
                if *previous.peek() == text {
                    return;
                }
                let mut out = io::stdout().lock();
                writeln!(out, "EDIT:{text}").unwrap();
                out.flush().unwrap();
                if previous.peek().is_empty() != text.is_empty() {
                    filled.set(!text.is_empty());
                }
                previous.set(text);
            }
        }
        div { class: "track" }
        div { class: if filled() { "thumb filled" } else { "thumb" },
            div { class: "core" }
        }
    }
}

fn main() {
    let events = create_default_event_loop();
    let mut shell = BlitzApplication::new(events.create_proxy());
    let mut doc = DioxusDocument::new(VirtualDom::new(compose), DocumentConfig::default());
    doc.add_user_agent_stylesheet(STYLE);
    // Blitz Shell ticks Stylo transitions on redraw only while active.
    if std::env::var("GENTRIX_REDUCE").as_deref() != Ok("1") {
        doc.add_user_agent_stylesheet(".thumb { transition: left 450ms ease-out; }");
    }
    doc.initial_build();
    let attributes = Window::default_attributes()
        .with_title("Gentrix / Dioxus Native")
        .with_position(LogicalPosition::new(0, 0))
        .with_inner_size(LogicalSize::new(840, 420))
        .with_decorations(false)
        .with_resizable(false);
    shell.add_window(WindowConfig::with_attributes(
        Box::new(doc),
        VelloCpuWindowRenderer::new(),
        attributes,
    ));
    events.run_app(&mut shell).unwrap();
}
