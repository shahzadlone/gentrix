use anyrender_vello_cpu::VelloCpuWindowRenderer;
use blitz_shell::{BlitzApplication, BlitzShellEvent, WindowConfig, create_default_event_loop};
use dioxus::prelude::*;
use dioxus_native_dom::{DioxusDocument, DocumentConfig};
use winit::{
    application::ApplicationHandler,
    dpi::{LogicalPosition, LogicalSize},
    event::{ElementState, WindowEvent},
    event_loop::ActiveEventLoop,
    keyboard::{Key, ModifiersState},
    window::{Window, WindowId},
};

const STYLE: &str = r#"
    body { margin: 0; width: 1000px; height: 640px; background: #0d1110;
           color: #eff6f3; font: 15px 'DejaVu Sans', sans-serif; }
    div, button { box-sizing: border-box; overflow: hidden; white-space: pre; }
    div { line-height: 36px; height: 36px; }
    .desk { height: 640px; }
    .rail, .header, .footer, .pane, .map, .tab, .pulse, button { position: absolute; }
    .rail, .header, .footer, .pane { background: #161c1a; }
    .muted, .section, .small { color: #a2b5ad; }
    .section { font-size: 12px; font-weight: bold; }
    .small { font-size: 13px; }
    .accent, .active { color: #45e594; }
    .iris .accent, .iris .active { color: #bc92ff; }
    .fill { background: #45e594; }
    .iris .fill { background: #bc92ff; }
    .active { background: #19382b; font-weight: bold; }
    .iris .active { background: #332a44; }
    .rail { top: 0; left: 0; width: 220px; height: 640px; border-right: 1px solid #2c3833; }
    .rail div, .pane div { padding-left: 20px; }
    .brand { height: 72px; line-height: 72px; font-size: 24px; font-weight: bold; }
    .rail .project { padding-left: 40px; }
    .rail .child { padding-left: 56px; }
    .rail .rule { margin-top: 21px; height: 1px; background: #2c3833; }
    .rail .agents { margin-top: 28px; margin-bottom: 14px; }
    .rail .note { position: absolute; top: 574px; }
    button { height: 38px; width: 128px; margin: 0; padding: 0; border: 1px solid #42524b;
             border-radius: 8px; background: #24302b; color: #eff6f3; text-align: center;
             font: bold 14px 'DejaVu Sans', sans-serif; line-height: 36px; cursor: pointer; }
    button:hover { border-color: #9db1a8; }
    .inbox { left: 126px; top: 301px; width: 78px; }
    .header { left: 220px; top: 0; width: 780px; height: 72px; border-bottom: 1px solid #2c3833; }
    .map { top: 23px; height: 26px; border-radius: 4px; }
    .tab { top: 16px; height: 40px; line-height: 40px; width: 102px; border-radius: 7px; text-align: center; }
    .theme { top: 17px; left: 617px; }
    .pane { top: 90px; height: 437px; border: 1px solid #2c3833; border-radius: 12px; }
    .pane .stripe { height: 3px; }
    .title { height: 56px; line-height: 56px; border-bottom: 1px solid #2c3833;
             font-size: 17px; font-weight: bold; margin-bottom: 18px; }
    .term { left: 238px; background: #0a0e0d; font-family: 'DejaVu Sans Mono', monospace; }
    .term .title { font-family: 'DejaVu Sans', sans-serif; }
    .pane .result { height: 30px; line-height: 30px; }
    .message { font-weight: bold; margin-bottom: 14px; }
    .pane .status { margin: 18px; padding-left: 12px; font-size: 13px; border-radius: 7px; }
    .shelf { left: 238px; width: 744px; }
    .footer { left: 220px; top: 545px; width: 780px; height: 95px; border-top: 1px solid #2c3833; }
    .footer button { top: 28px; }
    .footer .small { position: absolute; top: 29px; }
    .pulse { top: 30px; left: 658px; width: 74px; height: 32px; }
    .playhead { position: absolute; top: 36px; width: 10px; height: 20px; }
    .off { background: #52615b; }
"#;

#[derive(Clone, Copy, Default)]
struct Shortcuts {
    review: bool,
    motion: u16,
}

fn workspace() -> Element {
    let mut iris = use_hook(|| Signal::new(false));
    let mut inbox = use_hook(|| Signal::new(false));
    let mut wide = use_hook(|| Signal::new(false));
    let mut parked = use_hook(|| Signal::new(false));
    let Shortcuts { review, motion } = try_consume_context().unwrap_or_default();
    let left = if wide() { 498 } else { 366 };
    let right = 732 - left;
    let x = 250 + left;
    let map = if wide() { 34 } else { 25 };
    rsx! {
        div { class: if iris() { "desk iris" } else { "desk" },
            div { class: "rail",
                div { class: "brand accent", "Gentrix" }
                div { class: "section", "SPACES" }
                div { "Laptop" }
                div { class: "project active", "Gentrix" }
                div { "Studio" }
                div { class: "project muted", "DefraDB" }
                div { class: "rule" }
                div { class: "section agents", "AGENTS" }
                button { class: "inbox", onclick: move |_| inbox.toggle(),
                    aria_label: if inbox() { "Tree" } else { "Inbox" },
                    if inbox() { "Tree" } else { "Inbox" }
                }
                if inbox() {
                    div { class: "active", "Codex needs you" }
                    div { class: "small", "Gents  /  Gentrix" }
                    div { "Review the change" }
                } else {
                    div { "Gents" }
                    div { class: "child accent", "Codex" }
                    div { class: "child muted", "OMP" }
                }
                div { class: "small note", "Laptop   /   Local" }
            }
            div { class: "header",
                div { class: if review { "map off" } else { "map fill" },
                      style: "left: 26px; width: {map}px;" }
                div { class: if review { "map fill" } else { "map off" },
                      style: "left: {30 + map}px; width: {50 - map}px;" }
                div { class: if review { "tab muted" } else { "tab active" },
                      style: "left: 100px;", "Design" }
                div { class: if review { "tab active" } else { "tab muted" },
                      style: "left: 212px;", "Review" }
                button { class: "theme accent", onclick: move |_| iris.toggle(),
                    aria_label: if iris() { "Iris" } else { "Source" },
                    if iris() { "Iris" } else { "Source" }
                }
            }
            if parked() {
                div { class: "pane shelf",
                    div { class: "stripe fill" }
                    div { class: "title", "Parked tabs" }
                    div { class: "accent", "Design    /    Gentrix" }
                    div { "Terminal   +   Gents" }
                    div { class: "muted", "Recover to restore this split." }
                }
            } else {
                div { class: "pane term", style: "width: {left}px;",
                    div { class: "stripe fill" }
                    div { class: "title", "Terminal" }
                    div { class: "muted", "~/Gentrix   main" }
                    div { "$ cargo test" }
                    div { class: "result muted", "running 32 tests" }
                    div { class: "result accent", "32 passed    0 failed" }
                    div { class: "accent", if review { "$    _" } else { "$ _" } }
                }
                div { class: "pane", style: "left: {x}px; width: {right}px;",
                    div { class: "stripe off" }
                    div { class: "title", "Gents" }
                    div { class: "section accent", "CODEX" }
                    div { class: "message", "Review the change" }
                    div { class: "muted", "Tests are green." }
                    div { class: "muted", "Ready for your review." }
                    div { class: "status active", "Waiting for you" }
                }
            }
            div { class: "footer",
                button { style: "left: 26px;", aria_label: "Resize", onclick: move |_| wide.toggle(), "Resize" }
                div { class: "small", style: "left: 171px;", if wide() { "68:32" } else { "50:50" } }
                button { style: "left: 236px;", onclick: move |_| parked.toggle(),
                    aria_label: if parked() { "Recover" } else { "Park tab" },
                    if parked() { "Recover" } else { "Park tab" }
                }
                div { class: "playhead fill", style: "left: {395 + 14 * motion}px;" }
                div { class: if review { "pulse off" } else { "pulse fill" } }
            }
        }
    }
}

struct Desk {
    shell: BlitzApplication<VelloCpuWindowRenderer>,
    modifiers: ModifiersState,
    shortcuts: Shortcuts,
}

impl ApplicationHandler<BlitzShellEvent> for Desk {
    fn resumed(&mut self, events: &ActiveEventLoop) {
        self.shell.resumed(events);
    }

    fn suspended(&mut self, events: &ActiveEventLoop) {
        self.shell.suspended(events);
    }

    fn user_event(&mut self, events: &ActiveEventLoop, event: BlitzShellEvent) {
        self.shell.user_event(events, event);
    }

    // Handle the workspace shortcut even when no individual DOM node has focus.
    fn window_event(&mut self, events: &ActiveEventLoop, id: WindowId, event: WindowEvent) {
        match &event {
            WindowEvent::ModifiersChanged(m) => self.modifiers = m.state(),
            WindowEvent::KeyboardInput { event, .. }
                if event.state == ElementState::Pressed
                    && self.modifiers.is_empty()
                    && matches!(event.logical_key.as_ref(), Key::Character("j" | "k")) =>
            {
                if event.logical_key.as_ref() == Key::Character("j") {
                    self.shortcuts.review = !self.shortcuts.review;
                } else {
                    self.shortcuts.motion = (self.shortcuts.motion + 1) % 16;
                }
                let window = self.shell.windows.get_mut(&id).unwrap();
                let dom = &mut window.downcast_doc_mut::<DioxusDocument>().vdom;
                dom.insert_any_root_context(Box::new(self.shortcuts));
                dom.mark_dirty(ScopeId::APP);
                window.poll();
                return;
            }
            _ => {}
        }
        self.shell.window_event(events, id, event);
    }
}

fn main() {
    let events = create_default_event_loop();
    let mut shell = BlitzApplication::new(events.create_proxy());
    let mut doc = DioxusDocument::new(VirtualDom::new(workspace), DocumentConfig::default());
    doc.add_user_agent_stylesheet(STYLE);
    doc.initial_build();
    let attrs = Window::default_attributes()
        .with_title("Gentrix Lab")
        .with_position(LogicalPosition::new(0, 0))
        .with_inner_size(LogicalSize::new(1000, 640))
        .with_decorations(false)
        .with_resizable(false);
    shell.add_window(WindowConfig::with_attributes(
        Box::new(doc), VelloCpuWindowRenderer::new(), attrs,
    ));
    events.run_app(&mut Desk {
        shell,
        modifiers: ModifiersState::empty(),
        shortcuts: Shortcuts::default(),
    }).unwrap();
}
