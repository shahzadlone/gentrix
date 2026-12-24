#[path = "../../../../matrix/frame.rs"]
mod frame;

use anyrender_vello_cpu::VelloCpuWindowRenderer;
use blitz_dom::{net::Resource, util::ImageType};
use blitz_shell::{BlitzApplication, BlitzShellEvent, WindowConfig, create_default_event_loop};
use dioxus::prelude::*;
use dioxus_native_dom::{DioxusDocument, DocumentConfig};
use std::sync::Arc;
use winit::{
    application::ApplicationHandler,
    dpi::{LogicalPosition, LogicalSize, PhysicalPosition},
    event::{ElementState, MouseButton, WindowEvent},
    event_loop::ActiveEventLoop,
    keyboard::{Key, NamedKey},
    window::{Window, WindowId},
};

const STYLE: &str = r#"
    body { margin: 0; width: 1344px; height: 900px; background: #0c1512; color: #dae8e1;
           font: 15px 'DejaVu Sans', sans-serif; }
    div { box-sizing: border-box; overflow: hidden; white-space: pre; }
    .rail { position: absolute; top: 0; left: 0; width: 224px; height: 900px;
            background: #0c1512; border-right: 1px solid #25372e; }
    .brand { height: 72px; line-height: 72px; padding-left: 20px; color: #71efac;
             font-size: 22px; font-weight: bold; }
    .label { height: 52px; line-height: 52px; padding-left: 20px;
             color: #86a899; font-size: 12px; font-weight: bold; }
    .space, .agent { height: 40px; line-height: 40px; padding-left: 20px; }
    .selected { padding-left: 36px; color: #72efac; background: #193a2b; font-weight: bold; }
    .agent { font-size: 14px; }
    .note { position: absolute; left: 20px; top: 864px; color: #89ad9c; font-size: 13px; }
    .header { position: absolute; top: 0; left: 224px; width: 1120px; height: 60px;
              background: #101b17; line-height: 60px; }
    .title { width: 552px; height: 60px; padding-left: 18px; font-weight: bold; font-size: 17px; }
    .status { position: absolute; top: 0; left: 564px; width: 496px; height: 60px;
              text-align: right; color: #a3caba; font-size: 14px; }
    .pulse { position: absolute; top: 16px; left: 1304px; width: 24px; height: 24px; }
    .pane { position: absolute; top: 60px; height: 448px; background: #101916; }
    .stripe { height: 3px; background: #41e58c; }
    .heading { height: 58px; line-height: 58px; padding-left: 16px; color: #72efac;
               font-weight: bold; font-size: 17px; }
    .line { height: 37px; line-height: 37px; padding-left: 16px; }
    .accent { color: #77eeb0; }
    img { display: block; width: 100%; height: 448px; }
    .divider { position: absolute; top: 60px; width: 1px; height: 448px; background: #385247; }
    .terminal { position: absolute; top: 508px; left: 224px; width: 1120px; height: 392px;
                background: #080e0c; }
    .terminal-title { height: 44px; line-height: 44px; padding-left: 16px; color: #72efac;
                      font-weight: bold; }
    .row { height: 21px; padding-left: 16px; font: 14px 'DejaVu Sans Mono', monospace;
           line-height: 21px; }
    .hints { height: 54px; line-height: 54px; padding-left: 16px; color: #94bdaa;
             font-size: 14px; border-top: 1px solid #203129; }
"#;

// Blitz retains the original RGBA buffers as raster resources, without a URL or codec.
struct Workspace {
    text: frame::Frame,
    left: Option<Arc<Vec<u8>>>,
    right: Option<Arc<Vec<u8>>>,
}

impl Workspace {
    fn new(mut text: frame::Frame) -> Self {
        let pixels = |pane: &mut frame::Pane| {
            (!pane.rgba.is_empty()).then(|| Arc::new(std::mem::take(&mut pane.rgba)))
        };
        Self {
            left: pixels(&mut text.left),
            right: pixels(&mut text.right),
            text,
        }
    }
}

fn pane(content: &frame::Pane, id: &'static str, x: u32, width: u32, embedded: bool) -> Element {
    rsx! {
        div { class: "pane", style: "left: {x}px; width: {width}px;",
            if embedded {
                img { id: id }
            } else {
                div { class: "stripe" }
                div { class: "heading", "{content.title}" }
                for (index, line) in content.lines.iter().enumerate() {
                    div {
                        class: if matches!(index, 0 | 5) { "line accent" } else { "line" },
                        "{line}"
                    }
                }
            }
        }
    }
}

fn desk() -> Element {
    let Some(workspace) = try_consume_context::<Arc<Workspace>>() else {
        return rsx! {};
    };
    let frame = &workspace.text;
    let split = frame.split;
    let right_x = 224 + split;
    let pulse = if frame.pulse { "#41e58c" } else { "#76b7ff" };
    rsx! {
        div { class: "rail",
            div { class: "brand", "Gentrix" }
            div { class: "label", "SPACES" }
            div { class: "space", "Laptop" }
            div { class: "space selected", "Ridgeline" }
            div { class: "label", "AGENTS" }
            for agent in &frame.agents {
                div { class: "agent", "{agent}" }
            }
            div { class: "note", "F9   Rebind" }
        }
        div { class: "header",
            div { class: "title", "{frame.title}" }
            div { class: "status", "{frame.status}" }
        }
        div { class: "pulse", style: "background: {pulse};" }
        {pane(&frame.left, "left", 224, split, workspace.left.is_some())}
        {pane(&frame.right, "right", right_x, 1120 - split, workspace.right.is_some())}
        div { class: "divider", style: "left: {right_x}px;" }
        div { class: "terminal",
            div { class: "terminal-title", "{frame.terminal}" }
            for row in &frame.rows {
                div { class: "row", "{row}" }
            }
            div { class: "hints", "1/2  Session    3/4  Vim / Codex    Enter  View    ← →  Resize    F8  Park" }
        }
    }
}

fn key_pressed(key: &Key) {
    let mut ascii = [0; 4];
    frame::send(match key.as_ref() {
        Key::Named(NamedKey::Tab) => "tab",
        Key::Named(NamedKey::ArrowLeft) => "left",
        Key::Named(NamedKey::ArrowRight) => "right",
        Key::Named(NamedKey::ArrowUp) => "up",
        Key::Named(NamedKey::ArrowDown) => "down",
        Key::Named(NamedKey::F8) => "f8",
        Key::Named(NamedKey::F9) => "f9",
        Key::Named(NamedKey::Backspace) => "backspace",
        Key::Named(NamedKey::Enter) => "enter",
        Key::Named(NamedKey::Space) | Key::Character(" ") => "space",
        Key::Character(text) => match text.as_bytes() {
            [byte @ (b'a'..=b'z' | b'A'..=b'Z' | b'1'..=b'4')] => {
                char::from(byte.to_ascii_lowercase()).encode_utf8(&mut ascii)
            }
            _ => return,
        },
        _ => return,
    });
}

struct Desk {
    shell: BlitzApplication<VelloCpuWindowRenderer>,
    cursor: PhysicalPosition<i32>,
}

impl ApplicationHandler<BlitzShellEvent> for Desk {
    fn resumed(&mut self, events: &ActiveEventLoop) {
        self.shell.resumed(events);
    }

    fn suspended(&mut self, events: &ActiveEventLoop) {
        self.shell.suspended(events);
    }

    fn window_event(&mut self, events: &ActiveEventLoop, id: WindowId, event: WindowEvent) {
        match event {
            WindowEvent::KeyboardInput { event, .. } => {
                if event.state == ElementState::Pressed {
                    key_pressed(&event.logical_key);
                }
            }
            WindowEvent::CursorMoved { position, .. } => self.cursor = position.cast(),
            WindowEvent::MouseInput {
                state: ElementState::Pressed,
                button: MouseButton::Left,
                ..
            } => {
                frame::send(&format!("click {} {}", self.cursor.x, self.cursor.y));
            }
            _ => self.shell.window_event(events, id, event),
        }
    }

    fn user_event(&mut self, events: &ActiveEventLoop, event: BlitzShellEvent) {
        let BlitzShellEvent::Embedder(message) = event else {
            return self.shell.user_event(events, event);
        };
        if message.is::<()>() {
            return events.exit();
        }
        let workspace = message.downcast::<Workspace>().unwrap();
        let window = self.shell.windows.values_mut().next().unwrap();
        let dom = &mut window.downcast_doc_mut::<DioxusDocument>().vdom;
        dom.insert_any_root_context(Box::new(workspace.clone()));
        dom.mark_dirty(ScopeId::APP);
        window.poll();

        // Bind after the DOM diff so a view change always targets the newly mounted img.
        let split = workspace.text.split;
        for (name, width, image) in [
            ("left", split, &workspace.left),
            ("right", 1120 - split, &workspace.right),
        ] {
            if let Some(pixels) = image {
                let id = window.doc.get_element_by_id(name).unwrap();
                window.doc.load_resource(Resource::Image(
                    id,
                    ImageType::Image,
                    width,
                    448,
                    pixels.clone(),
                ));
            }
        }
    }
}

fn main() {
    let events = create_default_event_loop();
    let mut shell = BlitzApplication::new(events.create_proxy());
    let mut doc = DioxusDocument::new(VirtualDom::new(desk), DocumentConfig::default());
    doc.add_user_agent_stylesheet(STYLE);
    doc.initial_build();
    let attributes = Window::default_attributes()
        .with_position(LogicalPosition::new(0, 0))
        .with_inner_size(LogicalSize::new(1344, 900))
        .with_decorations(false)
        .with_resizable(false);
    shell.add_window(WindowConfig::with_attributes(
        Box::new(doc),
        VelloCpuWindowRenderer::new(),
        attributes,
    ));
    let proxy = events.create_proxy();
    std::thread::spawn(move || {
        frame::read(|frame| {
            proxy
                .send_event(BlitzShellEvent::embedder_event(Workspace::new(frame)))
                .is_ok()
        });
        let _ = proxy.send_event(BlitzShellEvent::embedder_event(()));
    });
    events
        .run_app(&mut Desk {
            shell,
            cursor: PhysicalPosition::default(),
        })
        .unwrap();
}
