mod layout;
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
const GUEST_TOP: f32 = 408.;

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
        let left = 112. + WIDTH as f32 * side as f32;
        let step = ((self.marker >> 16) / 8) % 64;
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
            .absolute().left(px(left)).top(px(0.)).w(px(WIDTH as f32)).h(px(856.))
            .child(rect(2., 56., 556., 304., PANEL).rounded(px(8.)))
            .child(caption(16., 62., name, 15., INK).font_weight(FontWeight::SEMIBOLD))
            .child(caption(86., 62., self.status.clone(), 13., MINT).w(px(408.)).truncate()
                .id("status").role(Role::Status).aria_label(self.status.clone()))
            .child(rect(508., 66., 16., 16., self.marker))
            .child(rect(16. + step as f32 * 6., 85., 24., 5., self.marker))
            .child(self.output.clone())
            .child(self.entry.clone())
            .child(rect(0., 371., 560., 1., EDGE))
            .child(caption(16., 379., self.title.clone(), 14., INK)
                .font_weight(FontWeight::SEMIBOLD).w(px(528.)).truncate())
            .child(guest)
    }
}

struct Desk {
    panes: [Pane; 2],
    root: FocusHandle,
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
                        Update::Title(title) => pane.title = title,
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
        Self { panes, root: cx.focus_handle() }
    }
}

impl Render for Desk {
    fn render(&mut self, _: &mut Window, _: &mut Context<Self>) -> impl IntoElement {
        div().id("ridgeline").role(Role::Application).aria_label("Gentrix · Ridgeline")
            .size_full().bg(rgb(BASE)).font_family("Noto Sans")
            .track_focus(&self.root).tab_group().tab_stop(false)
            .on_key_down(|e: &KeyDownEvent, window, cx| {
                if e.keystroke.key == "tab" {
                    if e.keystroke.modifiers.shift { window.focus_prev(cx); }
                    else { window.focus_next(cx); }
                    cx.stop_propagation();
                }
            })
            .child(rect(114., 18., 5., 20., MINT).rounded(px(2.)))
            .child(rect(123., 24., 5., 14., MINT).rounded(px(2.)))
            .child(caption(140., 16., "Gentrix", 20., INK).font_weight(FontWeight::BOLD))
            .child(caption(230., 17., "/", 18., MUTED))
            .child(caption(252., 17., "Ridgeline", 17., INK))
            .child(caption(1059., 17., "Space 01", 13., MUTED))
            .child(rect(1144., 21., 1., 15., EDGE))
            .child(caption(1172., 17., "GPUI", 14., MINT).font_weight(FontWeight::SEMIBOLD))
            .children(self.panes.iter().enumerate().map(|(side, pane)| pane.render(side)))
            .child(caption(114., 866., "Enter  Send     ·     Ctrl+F  Find     ·     Esc  Return to draft     ·     PgUp / PgDn  History     ·     Ctrl+C  Copy selection", 13., MUTED))
    }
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
