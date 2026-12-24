#[path = "../../../matrix/frame.rs"]
mod frame;

use gpui::{
    App, Bounds, Context, Div, ElementId, FocusHandle, FontWeight, KeyDownEvent, MouseButton,
    MouseDownEvent, ObjectFit, RenderImage, Role, SharedString, Stateful, Window, WindowBounds,
    WindowOptions, div, img, point, prelude::*, px, rgb, size,
};
use image::{Frame, RgbaImage};
use std::{sync::Arc, thread};

const MINT: u32 = 0x41e58c;
const TEXT: u32 = 0xddebe4;
const DIM: u32 = 0x9bb6aa;
const RAIL: u32 = 0x0c1512;
const LINE: u32 = 0x264036;
const KEYS: &str = "1/2  Session     3/4  Vim / Codex     Enter  View     ← →  Resize     F8  Park";

struct Panel {
    title: SharedString,
    lines: [SharedString; 10],
    image: Option<Arc<RenderImage>>,
}

impl Panel {
    fn new(mut pane: frame::Pane, width: u32) -> Self {
        let image = if pane.rgba.is_empty() {
            None
        } else {
            // The GPUI atlas expects BGRA. Convert in place on the reader thread.
            for pixel in pane.rgba.chunks_exact_mut(4) {
                pixel.swap(0, 2);
            }
            let pixels = RgbaImage::from_raw(width, 448, pane.rgba).unwrap();
            Some(Arc::new(RenderImage::new(vec![Frame::new(pixels)])))
        };
        Self {
            title: pane.title.into(),
            lines: pane.lines.map(SharedString::from),
            image,
        }
    }

    fn render(&self, id: &'static str, x: f32, width: f32, bg: u32) -> impl IntoElement {
        let mut panel = rect(x, 60., width, 448.)
            .id(id)
            .role(Role::Group)
            .aria_label(self.title.clone())
            .overflow_hidden();
        if let Some(image) = &self.image {
            return panel.child(img(image.clone()).size_full().object_fit(ObjectFit::Fill));
        }
        panel = panel
            .bg(rgb(bg))
            .child(rect(0., 0., width, 3.).bg(rgb(MINT)))
            .child(
                label("title", 16., 18., width - 32., self.title.clone(), MINT)
                    .font_weight(FontWeight::BOLD)
                    .text_size(px(17.)),
            );
        for (i, text) in self.lines.iter().enumerate() {
            let color = if matches!(i, 0 | 5) { MINT } else { TEXT };
            panel = panel.child(label(
                i,
                16.,
                63. + i as f32 * 37.,
                width - 32.,
                text.clone(),
                color,
            ));
        }
        panel
    }
}

struct Screen {
    pulse: bool,
    split: f32,
    title: SharedString,
    status: SharedString,
    agents: [SharedString; 4],
    panels: [Panel; 2],
    terminal: SharedString,
    rows: [SharedString; 14],
}

impl From<frame::Frame> for Screen {
    fn from(frame: frame::Frame) -> Self {
        Self {
            pulse: frame.pulse,
            split: frame.split as f32,
            title: frame.title.into(),
            status: frame.status.into(),
            agents: frame.agents.map(SharedString::from),
            panels: [
                Panel::new(frame.left, frame.split),
                Panel::new(frame.right, 1120 - frame.split),
            ],
            terminal: frame.terminal.into(),
            rows: frame.rows.map(SharedString::from),
        }
    }
}

fn rect(x: f32, y: f32, w: f32, h: f32) -> Div {
    div().absolute().left(px(x)).top(px(y)).w(px(w)).h(px(h))
}

fn label(
    id: impl Into<ElementId>,
    x: f32,
    y: f32,
    width: f32,
    text: impl Into<SharedString>,
    fg: u32,
) -> Stateful<Div> {
    let text = text.into();
    rect(x, y, width, 26.)
        .id(id)
        .role(Role::Label)
        .aria_label(text.clone())
        .line_height(px(26.))
        .text_color(rgb(fg))
        .whitespace_nowrap()
        .overflow_hidden()
        .child(text)
}

impl Screen {
    fn rail(&self) -> impl IntoElement {
        let mut rail = rect(0., 0., 224., 900.)
            .id("rail")
            .role(Role::Group)
            .aria_label("Spaces and agents")
            .bg(rgb(RAIL))
            .border_r_1()
            .border_color(rgb(LINE))
            .overflow_hidden()
            .child(
                label("brand", 20., 17., 190., "Gentrix", TEXT)
                    .text_size(px(22.))
                    .font_weight(FontWeight::BOLD),
            )
            .child(label("spaces", 20., 84., 190., "SPACES", DIM).text_size(px(12.)))
            .child(label("machine", 20., 119., 190., "Laptop", TEXT))
            .child(rect(14., 154., 196., 36.).rounded_md().bg(rgb(0x153628)))
            .child(label("space", 38., 159., 165., "Ridgeline", MINT).font_weight(FontWeight::BOLD))
            .child(label("agents", 20., 230., 190., "AGENTS", DIM).text_size(px(12.)));
        for (i, agent) in self.agents.iter().enumerate() {
            rail = rail.child(
                label(i, 20., 267. + 40. * i as f32, 192., agent.clone(), TEXT).text_size(px(13.)),
            );
        }
        rail.child(label("hint", 20., 849., 190., "Enter   View", DIM).text_size(px(13.)))
    }

    fn header(&self) -> impl IntoElement {
        rect(224., 0., 1120., 60.)
            .bg(rgb(0x101b17))
            .child(
                label("workspace", 18., 17., 520., self.title.clone(), TEXT)
                    .text_size(px(18.))
                    .font_weight(FontWeight::BOLD),
            )
            .child(label("status", 550., 17., 505., self.status.clone(), DIM).text_right())
            .child(rect(1080., 16., 24., 24.).bg(rgb(if self.pulse { MINT } else { 0x76b7ff })))
    }

    fn terminal(&self) -> impl IntoElement {
        let mut terminal = rect(224., 508., 1120., 392.)
            .id("terminal")
            .role(Role::Group)
            .aria_label(self.terminal.clone())
            .bg(rgb(0x080e0c))
            .overflow_hidden()
            .child(
                label("title", 16., 9., 1088., self.terminal.clone(), MINT)
                    .font_weight(FontWeight::BOLD),
            );
        for (i, row) in self.rows.iter().enumerate() {
            terminal = terminal.child(
                label(i, 16., 42. + 21. * i as f32, 1088., row.clone(), TEXT)
                    .font_family("DejaVu Sans Mono")
                    .text_size(px(14.))
                    .h(px(21.))
                    .line_height(px(21.)),
            );
        }
        terminal
            .child(rect(0., 349., 1120., 1.).bg(rgb(LINE)))
            .child(label("keys", 16., 358., 1088., KEYS, DIM).text_size(px(13.)))
    }
}

struct Desk {
    focus: FocusHandle,
    screen: Option<Screen>,
}

impl Desk {
    fn new(window: &mut Window, cx: &mut Context<Self>) -> Self {
        let focus = cx.focus_handle();
        focus.focus(window, cx);
        let (tx, rx) = async_channel::bounded(2);
        thread::spawn(move || frame::read(|frame| tx.send_blocking(Screen::from(frame)).is_ok()));
        cx.spawn(async move |this, cx| {
            while let Ok(next) = rx.recv().await {
                if this
                    .update(cx, |desk, cx| {
                        if let Some(previous) = desk.screen.replace(next) {
                            for panel in previous.panels {
                                if let Some(image) = panel.image {
                                    cx.drop_image(image, None);
                                }
                            }
                        }
                        cx.notify();
                    })
                    .is_err()
                {
                    return;
                }
            }
            cx.update(|cx| cx.quit());
        })
        .detach();
        Self {
            focus,
            screen: None,
        }
    }

    fn key(&mut self, event: &KeyDownEvent, _: &mut Window, cx: &mut Context<Self>) {
        let key = event.keystroke.key.as_str();
        if matches!(key.as_bytes(), [b'a'..=b'z' | b'1'..=b'4'])
            || matches!(
                key,
                "tab"
                    | "left"
                    | "right"
                    | "up"
                    | "down"
                    | "f8"
                    | "f9"
                    | "backspace"
                    | "enter"
                    | "space"
            )
        {
            frame::send(key);
            cx.stop_propagation();
        }
    }
}

impl Render for Desk {
    fn render(&mut self, _: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let root = div()
            .id("gentrix")
            .role(Role::Application)
            .aria_label("Gentrix")
            .size_full()
            .overflow_hidden()
            .font_family("DejaVu Sans")
            .text_size(px(15.))
            .bg(rgb(RAIL))
            .track_focus(&self.focus)
            .on_key_down(cx.listener(Self::key))
            .on_mouse_down(MouseButton::Left, |e: &MouseDownEvent, _, _| {
                let x = f32::from(e.position.x) as u32;
                let y = f32::from(e.position.y) as u32;
                frame::send(&format!("click {x} {y}"));
            });
        let Some(screen) = &self.screen else {
            return root;
        };
        let edge = 224. + screen.split;
        root.child(screen.rail())
            .child(screen.header())
            .child(screen.panels[0].render("left", 224., screen.split, 0x101916))
            .child(screen.panels[1].render("right", edge, 1120. - screen.split, RAIL))
            .child(rect(edge, 60., 1., 448.).bg(rgb(LINE)))
            .child(screen.terminal())
    }
}

fn main() {
    gpui_platform::application().run(|cx: &mut App| {
        let bounds = Bounds::new(point(px(0.), px(0.)), size(px(1344.), px(900.)));
        cx.open_window(
            WindowOptions {
                window_bounds: Some(WindowBounds::Windowed(bounds)),
                titlebar: None,
                is_resizable: false,
                ..Default::default()
            },
            |window, cx| cx.new(|cx| Desk::new(window, cx)),
        )
        .detach_and_log_err(cx);
        cx.activate(true);
    });
}
