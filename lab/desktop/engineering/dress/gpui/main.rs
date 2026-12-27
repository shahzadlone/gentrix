mod layout;
mod chrome;
mod text;
mod wire;

use gpui::{
    App, Bounds, Context, Div, Entity, FocusHandle, FontWeight, KeyDownEvent, MouseButton,
    MouseDownEvent, ObjectFit,
    RenderImage, Role, SharedString, Window, WindowBounds, WindowOptions, div, img, point,
    prelude::*, px, rgb, size,
};
use std::{sync::Arc, time::Duration};
use text::Field;
use wire::{HEIGHT, Update, WIDTH};

const BASE: u32 = 0x0b0b0b;
const PANEL: u32 = 0x141414;
const EDGE: u32 = 0x333635;
const INK: u32 = 0xf0f4f1;
const MUTED: u32 = 0xa2aca6;
const MINT: u32 = 0x3ce487;
const GUEST_TOP: f32 = 436.;
const LEFT: f32 = 212.;

#[derive(Default, Clone, Copy)]
struct Motion {
    n: i32, x: i32, y: i32, zone: i32, park: i32, animate: bool,
}

fn rect(x: f32, y: f32, w: f32, h: f32, color: u32) -> Div {
    div().absolute().left(px(x)).top(px(y)).w(px(w)).h(px(h)).bg(rgb(color))
}

fn caption(x: f32, y: f32, value: impl Into<SharedString>, size: f32, color: u32) -> Div {
    div().absolute().left(px(x)).top(px(y)).whitespace_nowrap()
        .text_size(px(size)).line_height(px(22.)).text_color(rgb(color)).child(value.into())
}

struct Pane {
    marker: u32,
    status: SharedString,
    output: Entity<Field>,
    entry: Entity<Field>,
    title: SharedString,
    guest_focus: FocusHandle,
    image: Option<Arc<RenderImage>>,
}

impl Pane {
    fn new(side: usize, cx: &mut App) -> Self {
        Self {
            marker: MINT,
            status: "Ready".into(),
            output: cx.new(|cx| Field::new(side, true, cx)),
            entry: cx.new(|cx| Field::new(side, false, cx)),
            title: ["Browser", "Gents"][side].into(),
            guest_focus: cx.focus_handle(),
            image: None,
        }
    }

    fn render(&self, side: usize) -> impl IntoElement + use<> {
        let left = LEFT + WIDTH as f32 * side as f32;
        let name = ["Shell", "Build"][side];
        let guest = rect(0., GUEST_TOP, WIDTH as f32, HEIGHT as f32, PANEL)
            .id("guest").role(Role::Image).aria_label(self.title.clone())
            .track_focus(&self.guest_focus)
            .on_key_down(move |e: &KeyDownEvent, _, cx| {
                let key = &e.keystroke;
                if !key.modifiers.modified() && matches!(key.key.as_bytes(), [b'a'..=b'z']) {
                    wire::event("guestkey", side, &key.key);
                    cx.stop_propagation();
                }
            })
            .on_mouse_down(MouseButton::Left, move |e: &MouseDownEvent, _, _| {
                let x = (f32::from(e.position.x) - left) as i32;
                let y = (f32::from(e.position.y) - GUEST_TOP) as i32;
                wire::event("guest", side, format_args!("{x} {y}"));
            })
            .children(self.image.iter().map(|image| {
                img(image.clone()).size_full().object_fit(ObjectFit::Fill)
            }));
        div().id(("pane", side)).role(Role::Group).aria_label(name)
            .absolute().left(px(left)).top(px(0.)).w(px(WIDTH as f32)).h(px(884.))
            .child(rect(1., 138., 558., 262., PANEL).rounded(px(8.)))
            .child(caption(14., 145., if side == 0 { ">_" } else { "▥" }, 15., MINT))
            .child(caption(44., 145., name, 15., INK).font_weight(FontWeight::SEMIBOLD))
            .child(caption(112., 145., self.status.clone(), 13., MUTED).w(px(284.)).truncate()
                .id("status").role(Role::Status).aria_label(self.status.clone()))
            .child(caption(450., 145., "TERMINAL", 11., MUTED))
            .child(self.output.clone())
            .child(self.entry.clone())
            .child(rect(1., 402., 558., 34., PANEL))
            .child(caption(14., 408., if side == 0 { "◎" } else { "◇" }, 18., MINT))
            .child(caption(44., 408., self.title.clone(), 14., INK).font_weight(FontWeight::SEMIBOLD))
            .child(caption(466., 408., "560 × 448", 12., MUTED))
            .child(guest)
    }
}

struct Desk {
    panes: [Pane; 2],
    root: FocusHandle,
    motion: Motion,
    dragging: bool,
}

impl Desk {
    fn open(window: &mut Window, cx: &mut Context<Self>) -> Self {
        let panes = std::array::from_fn(|side| Pane::new(side, cx));
        panes[0].entry.read(cx).focus.clone().focus(window, cx);
        let rx = wire::updates();
        cx.spawn(async move |this, cx| {
            let mut burst = 0;
            while let Ok((side, update)) = rx.recv().await {
                if this.update(cx, |desk, cx| {
                    let pane = &mut desk.panes[side];
                    match update {
                        Update::View { marker, status, text } => {
                            pane.marker = marker;
                            pane.status = status;
                            pane.output.update(cx, |field, cx| field.display(text, cx));
                        }
                        Update::Image(image) => {
                            if let Some(old) = pane.image.replace(image) { cx.drop_image(old, None); }
                        }
                        Update::Motion(frame) => desk.motion = frame,
                    }
                    cx.notify();
                }).is_err() { return; }
                // Bound one foreground turn even when stdin remains continuously readable.
                burst += 1;
                if rx.is_empty() {
                    burst = 0;
                } else if burst == 8 {
                    cx.background_executor().timer(Duration::from_millis(1)).await;
                    burst = 0;
                }
            }
            cx.update(|cx| cx.quit());
        }).detach();
        Self { panes, root: cx.focus_handle(), motion: Motion::default(), dragging: false }
    }
}

impl Render for Desk {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let frame = self.motion;
        let visible = frame.park == 0;
        if !visible && !self.root.is_focused(window) {
            self.root.focus(window, cx);
        }
        div().id("ridgeline").role(Role::Application).aria_label("Gentrix · Ridgeline")
            .size_full().bg(rgb(BASE)).font_family("Noto Sans")
            .track_focus(&self.root).tab_group().tab_stop(false)
            .capture_key_down(cx.listener(|desk, e: &KeyDownEvent, _, cx| {
                match e.keystroke.key.as_str() {
                    "f8" => println!("park"),
                    "escape" => {
                        desk.dragging = false;
                        println!("cancel");
                    }
                    "pageup" | "pagedown" => (),
                    "f" if e.keystroke.modifiers.control => (),
                    _ => return,
                }
                cx.stop_propagation();
            }))
            .on_mouse_down(MouseButton::Left, cx.listener(|desk, e: &MouseDownEvent, window, cx| {
                let x = f32::from(e.position.x) as i32;
                let y = f32::from(e.position.y) as i32;
                if visible_input(x, y, desk.motion.park) { return; }
                desk.root.focus(window, cx);
                if desk.motion.park == 0 && (212..772).contains(&x) && (138..174).contains(&y) {
                    desk.dragging = true;
                    println!("grab {x} {y}");
                }
            }))
            .on_mouse_move(cx.listener(|desk, e: &gpui::MouseMoveEvent, _, _| {
                if desk.dragging && e.pressed_button == Some(MouseButton::Left) {
                    println!("drag {} {}", f32::from(e.position.x) as i32, f32::from(e.position.y) as i32);
                }
            }))
            .on_mouse_up(MouseButton::Left, cx.listener(|desk, e: &gpui::MouseUpEvent, _, _| {
                if std::mem::take(&mut desk.dragging) {
                    println!("drop {} {}", f32::from(e.position.x) as i32, f32::from(e.position.y) as i32);
                }
            }))
            .child(frame.shell())
            .when(visible, |root| root
                .children(self.panes.iter().enumerate().map(|(side, pane)| pane.render(side)))
                .when(frame.zone != 0, |root| root.child(frame.preview())))
            .when(!visible, |root| root.child(frame.parking()))
            .when(frame.animate, |root| root.child(frame.trail()))
            .when(visible, |root| root.children(self.panes.iter().enumerate().map(|(side, pane)| {
                rect(620. + side as f32 * 560., 148., 16., 16., pane.marker)
            })))
            .child(rect(1315., 20., 10., 10., (60 + 12 * (frame.n as u32 % 16)) << 16 | 0xdc64))
    }
}

fn visible_input(x: i32, y: i32, park: i32) -> bool {
    park == 0 && (212..1332).contains(&x) && ((436..884).contains(&y)
        || ((5..555).contains(&((x - 212) % 560))
            && ((175..352).contains(&y) || (355..397).contains(&y))))
}

fn main() {
    gpui_platform::application().run(|cx: &mut App| {
        // gpui_platform_linux 0.3.0 adds two device pixels to x on X11.
        // At the study's scale of one this places the client at exactly (0, 0).
        let bounds = Bounds::new(point(px(-2.), px(0.)), size(px(1344.), px(900.)));
        cx.on_window_closed(|cx, _| cx.quit()).detach();
        cx.open_window(WindowOptions {
            window_bounds: Some(WindowBounds::Windowed(bounds)),
            titlebar: None,
            is_resizable: false,
            ..Default::default()
        }, |window, cx| {
            window.set_window_title("Gentrix · GPUI");
            cx.new(|cx| Desk::open(window, cx))
        }).detach_and_log_err(cx);
        cx.activate(true);
    });
}
