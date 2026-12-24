#[path = "../../protocol.rs"]
mod protocol;

use anyrender_vello_cpu::VelloCpuWindowRenderer;
use blitz_dom::{net::Resource, util::ImageType};
use blitz_shell::{BlitzApplication, BlitzShellEvent, WindowConfig, create_default_event_loop};
use dioxus::prelude::*;
use dioxus_native_dom::{DioxusDocument, DocumentConfig};
use std::sync::Arc;
use winit::{
    application::ApplicationHandler,
    dpi::LogicalSize,
    event::{ElementState, WindowEvent},
    event_loop::ActiveEventLoop,
    keyboard::{Key, NamedKey},
    window::{Window, WindowId},
};

const STYLE: &str = r#"
    body { margin: 0; background: #0c1411; color: #dbe8e1;
           font: 16px 'DejaVu Sans Mono', monospace; }
    div { white-space: pre; overflow: hidden; padding-left: 22px;
          height: 36px; line-height: 36px; }
    .title { height: 64px; line-height: 64px; color: #55ed9d; }
    .columns { height: 42px; line-height: 42px; background: #17231e; color: #abc8bb; }
    .selected { background: #41e58c; color: #08170e; }
    .pin { height: 54px; line-height: 54px; background: #1a201b; color: #ffd68a; }
    .hints { height: 52px; line-height: 52px; color: #9ec6b2; }
    img { position: absolute; top: 122px; left: 618px; width: 320px; height: 400px; }
"#;

// Share the received pixels directly with Blitz's raster resource, without a URL or codec.
struct Frame {
    selected: usize,
    lines: Vec<String>,
    image: Option<Arc<Vec<u8>>>,
}

fn picker() -> Element {
    let Some(frame) = try_consume_context::<Arc<Frame>>() else {
        return rsx! {};
    };
    let lines = &frame.lines;
    rsx! {
        div { class: "title", "{lines[1]}" }
        div { class: "columns", "{lines[2]}" }
        for (index, line) in lines[4..16].iter().enumerate() {
            div {
                class: if frame.selected == index { "selected" } else { "record" },
                role: "row",
                aria_selected: frame.selected == index,
                "{line}"
            }
        }
        div { class: "pin", "{lines[3]}" }
        div { class: "hints", "{lines[16]}" }
        if frame.image.is_some() {
            img { id: "preview" }
        }
    }
}

fn key_pressed(key: &Key) {
    protocol::send(match key.as_ref() {
        Key::Named(NamedKey::ArrowDown) => "down",
        Key::Named(NamedKey::ArrowUp) => "up",
        Key::Named(NamedKey::PageDown) => "pagedown",
        Key::Named(NamedKey::PageUp) => "pageup",
        Key::Named(NamedKey::Home) => "home",
        Key::Named(NamedKey::End) => "end",
        Key::Named(NamedKey::Enter) => "enter",
        Key::Character("v" | "V") => "v",
        Key::Character("a" | "A") => "a",
        Key::Character("s" | "S") => "s",
        Key::Character("c" | "C") => "c",
        _ => return,
    });
}

struct Picker(BlitzApplication<VelloCpuWindowRenderer>);

impl ApplicationHandler<BlitzShellEvent> for Picker {
    fn resumed(&mut self, events: &ActiveEventLoop) {
        self.0.resumed(events);
    }

    fn suspended(&mut self, events: &ActiveEventLoop) {
        self.0.suspended(events);
    }

    fn window_event(&mut self, events: &ActiveEventLoop, id: WindowId, event: WindowEvent) {
        if let WindowEvent::KeyboardInput { event, .. } = &event {
            if event.state == ElementState::Pressed {
                key_pressed(&event.logical_key);
            }
            return;
        }
        self.0.window_event(events, id, event);
    }

    fn user_event(&mut self, events: &ActiveEventLoop, event: BlitzShellEvent) {
        let BlitzShellEvent::Embedder(message) = event else {
            return self.0.user_event(events, event);
        };
        if message.is::<()>() {
            return events.exit();
        }
        let frame = message.downcast::<Frame>().unwrap();
        let window = self.0.windows.values_mut().next().unwrap();
        let dom = &mut window.downcast_doc_mut::<DioxusDocument>().vdom;
        let image = frame.image.clone();
        dom.insert_any_root_context(Box::new(frame));
        dom.mark_dirty(ScopeId::APP);
        window.poll();
        if let Some(pixels) = image {
            let id = window.doc.get_element_by_id("preview").unwrap();
            window.doc.load_resource(Resource::Image(id, ImageType::Image, 320, 400, pixels));
        }
    }
}

fn main() {
    let events = create_default_event_loop();
    let mut shell = BlitzApplication::new(events.create_proxy());
    let mut doc = DioxusDocument::new(VirtualDom::new(picker), DocumentConfig::default());
    doc.add_user_agent_stylesheet(STYLE);
    doc.initial_build();
    let attributes = Window::default_attributes()
        .with_inner_size(LogicalSize::new(960, 644))
        .with_decorations(false)
        .with_resizable(false);
    shell.add_window(WindowConfig::with_attributes(
        Box::new(doc),
        VelloCpuWindowRenderer::new(),
        attributes,
    ));
    let proxy = events.create_proxy();
    std::thread::spawn(move || {
        protocol::read(|page| {
            let frame = Frame {
                selected: page.selected,
                lines: page.lines,
                image: page.image.map(Arc::new),
            };
            proxy.send_event(BlitzShellEvent::embedder_event(frame)).is_ok()
        });
        let _ = proxy.send_event(BlitzShellEvent::embedder_event(()));
    });
    events.run_app(&mut Picker(shell)).unwrap();
}
