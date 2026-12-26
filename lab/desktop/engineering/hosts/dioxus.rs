mod pipe;
use anyrender_vello_cpu::VelloCpuWindowRenderer;
use blitz_dom::{net::Resource, util::ImageType};
use blitz_shell::{BlitzApplication, BlitzShellEvent, WindowConfig, create_default_event_loop};
use dioxus::prelude::*;
use dioxus_native_dom::{DioxusDocument, DocumentConfig};
use pipe::{H, W};
use winit::{
    application::ApplicationHandler,
    dpi::{LogicalPosition, LogicalSize, PhysicalPosition},
    event::{ElementState, MouseButton, WindowEvent},
    event_loop::ActiveEventLoop,
    keyboard::Key,
    window::{Window, WindowId},
};

fn root() -> Element {
    rsx! {img{id:"stage",alt:"Gentrix workspace"}}
}
struct Stage {
    shell: BlitzApplication<VelloCpuWindowRenderer>,
    pointer: PhysicalPosition<f64>,
    scale: f64,
}
impl ApplicationHandler<BlitzShellEvent> for Stage {
    fn resumed(&mut self, events: &ActiveEventLoop) {
        self.shell.resumed(events);
    }
    fn suspended(&mut self, events: &ActiveEventLoop) {
        self.shell.suspended(events);
    }
    fn window_event(&mut self, events: &ActiveEventLoop, id: WindowId, event: WindowEvent) {
        match event {
            WindowEvent::KeyboardInput { event, .. } if event.state == ElementState::Pressed => {
                match event.logical_key {
                    Key::Named(k) => pipe::key(&format!("{k:?}")),
                    Key::Character(c) => pipe::key(&c),
                    _ => {}
                }
            }
            WindowEvent::ScaleFactorChanged { scale_factor, .. } => {
                self.scale = scale_factor;
                self.shell.window_event(events, id, event);
            }
            WindowEvent::CursorMoved { position, .. } => self.pointer = position,
            WindowEvent::MouseInput {
                state: ElementState::Pressed,
                button: MouseButton::Left,
                ..
            } => {
                let p = self.pointer.to_logical::<i32>(self.scale);
                pipe::press(p.x, p.y);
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
        let pixels = message.downcast::<Vec<u8>>().unwrap();
        let w = self.shell.windows.values_mut().next().unwrap();
        let id = w.doc.get_element_by_id("stage").unwrap();
        w.doc
            .load_resource(Resource::Image(id, ImageType::Image, W, H, pixels));
        // A new resource for the same image node is not a virtual DOM diff.
        w.request_redraw();
    }
}
fn main() {
    let events = create_default_event_loop();
    let mut shell = BlitzApplication::new(events.create_proxy());
    let mut doc = DioxusDocument::new(VirtualDom::new(root), DocumentConfig::default());
    doc.add_user_agent_stylesheet("body{margin:0}img{display:block;width:1344px;height:900px}");
    doc.initial_build();
    let attrs = Window::default_attributes()
        .with_title("Gentrix · Dioxus")
        .with_position(LogicalPosition::new(0, 0))
        .with_inner_size(LogicalSize::new(W, H))
        .with_decorations(false)
        .with_resizable(false);
    shell.add_window(WindowConfig::with_attributes(
        Box::new(doc),
        VelloCpuWindowRenderer::new(),
        attrs,
    ));
    let proxy = events.create_proxy();
    std::thread::spawn(move || {
        pipe::read(|data| {
            proxy
                .send_event(BlitzShellEvent::embedder_event(data))
                .is_ok()
        });
        let _ = proxy.send_event(BlitzShellEvent::embedder_event(()));
    });
    events
        .run_app(&mut Stage {
            shell,
            pointer: PhysicalPosition::default(),
            scale: 1.,
        })
        .unwrap();
}
