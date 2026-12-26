use super::Desk;
use gpui::{
    ClickEvent, Context, Div, HitboxBehavior, IntoElement, MouseButton, MouseUpEvent, Stateful,
    canvas, prelude::*,
};

impl Desk {
    // A visible action can change during a press (Park becomes Recover). Route
    // one source only: GPUI still dispatches keyboard, touch and AT-SPI clicks.
    pub fn control(
        &self,
        button: Stateful<Div>,
        cx: &mut Context<Self>,
        action: &'static str,
        toggle: fn(&mut Self) -> &mut bool,
    ) -> impl IntoElement {
        let activate = move |desk: &mut Self, cx: &mut Context<Self>| {
            desk.pressed = None;
            let flag = toggle(desk);
            *flag = !*flag;
            cx.notify();
        };
        let release = cx.listener(move |desk, inside: &bool, _, cx| {
            if desk.pressed == Some(action) {
                desk.pressed = None;
                if *inside && !cx.has_active_drag() {
                    activate(desk, cx);
                }
            }
        });
        button
            .on_click(cx.listener(move |desk, event, _, cx| {
                if !matches!(event, ClickEvent::Mouse(_)) {
                    activate(desk, cx);
                }
            }))
            .on_mouse_down(
                MouseButton::Left,
                cx.listener(move |desk, _, _, _| {
                    desk.pressed = Some(action);
                }),
            )
            .child(action)
            .child(
                canvas(
                    |bounds, window, _| window.insert_hitbox(bounds, HitboxBehavior::Normal),
                    move |_, hit, window, _| {
                        window.on_mouse_event(move |event: &MouseUpEvent, phase, window, cx| {
                            if phase.bubble() && event.button == MouseButton::Left {
                                // A key can suppress hover, but must not erase a physical release.
                                release(&hit.is_hovered_at(event.position, window), window, cx);
                            }
                        });
                    },
                )
                .absolute()
                .size_full(),
            )
    }
}
