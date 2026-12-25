use std::{
    io::{self, Write},
    time::Duration,
};

use floem::{
    Application,
    peniko::{Brush, Gradient},
    prelude::*,
    reactive::create_updater,
    style::{CursorStyle, InsetLeft, Transition},
    window::WindowConfig,
};

const BACKGROUND: Color = Color::rgb8(0x07, 0x0d, 0x10);
const TEXT: Color = Color::rgb8(0xe7, 0xf5, 0xf0);
const MINT: Color = Color::rgb8(0x41, 0xe5, 0x8c);

fn compose() -> impl IntoView {
    let message = create_rw_signal(String::new());
    let nonempty = create_rw_signal(false);
    let reduce = std::env::var("GENTRIX_REDUCE").as_deref() == Ok("1");
    create_updater(
        move || message.track(),
        move |_| {
            message.with_untracked(|text| {
                let mut stdout = io::stdout().lock();
                writeln!(stdout, "EDIT:{text}").unwrap();
                stdout.flush().unwrap();
                let filled = !text.is_empty();
                if filled != nonempty.get_untracked() {
                    nonempty.set(filled);
                }
            });
        },
    );

    let panel = empty().style(|s| {
        s.absolute()
            .inset(48)
            .border(1)
            .border_radius(24)
            .border_color(Color::rgb8(0x29, 0x47, 0x40))
            .background(
                Gradient::new_linear((0., 0.), (640., 420.))
                    .with_stops([Color::rgb8(0x12, 0x24, 0x23), Color::rgb8(0x0e, 0x18, 0x1e)]),
            )
            .box_shadow_blur(24)
            .box_shadow_v_offset(14)
            .box_shadow_color(Color::rgba8(0, 0, 0, 135))
    });
    let header = h_stack((
        static_label("Gentrix").style(|s| s.font_size(26).font_bold().color(TEXT)),
        static_label("/  Floem").style(|s| s.font_size(19).color(Color::rgb8(0x90, 0xab, 0xa9))),
    ))
    .style(|s| {
        s.absolute()
            .inset_left(90)
            .inset_top(80)
            .height(36)
            .items_center()
            .gap(14)
    });
    let status = h_stack((
        empty().style(|s| s.size(8, 8).border_radius(4).background(MINT)),
        static_label("Ready").style(|s| s.font_size(14).color(Color::rgb8(0xa1, 0xef, 0xc6))),
    ))
    .style(|s| {
        s.absolute()
            .inset_right(90)
            .inset_top(82)
            .size(92, 32)
            .items_center()
            .justify_center()
            .gap(9)
            .border(1)
            .border_radius(16)
            .border_color(Color::rgb8(0x2a, 0x59, 0x47))
            .background(Color::rgb8(0x15, 0x35, 0x2a))
    });

    let label = static_label("Message").style(|s| {
        s.absolute()
            .inset_left(90)
            .inset_top(155)
            .font_size(16)
            .font_bold()
            .color(Color::rgb8(0xc5, 0xd9, 0xd4))
    });
    // Floem 0.2's single-line widget owns the caret, selection and clipboard.
    // It handles KeyDown, not the IME preedit/commit events of its optional TextEditor.
    let field = text_input(message)
        .placeholder("Write a message…")
        .style(|s| {
            s.absolute()
                .inset_left(90)
                .inset_top(190)
                .size(660, 58)
                .padding_horiz(18)
                .items_center()
                .font_size(19)
                .color(TEXT)
                .class(PlaceholderTextClass, |s| {
                    s.color(Color::rgb8(0x7c, 0x95, 0x96))
                })
                .cursor(CursorStyle::Text)
                // The caret and selection overlay share the same brush in TextInput.
                .cursor_color(Brush::Solid(MINT.multiply_alpha(0.48)))
                .background(BACKGROUND)
                .border(1)
                .border_radius(13)
                .border_color(Color::rgb8(0x3e, 0x5b, 0x56))
                .focus(|s| {
                    s.border_color(MINT)
                        .box_shadow_blur(10)
                        .box_shadow_color(MINT.multiply_alpha(0.22))
                })
        });

    let track = empty().style(|s| {
        s.absolute()
            .inset_left(110)
            .inset_top(310)
            .size(620, 4)
            .border_radius(2)
            .background(Color::rgb8(0x2c, 0x40, 0x45))
    });
    let thumb = empty().style(move |s| {
        s.absolute()
            .inset_left(if nonempty.get() { 720 } else { 100 })
            .inset_top(302)
            .size(20, 20)
            .border_radius(10)
            .background(MINT)
            .box_shadow_spread(2)
            .box_shadow_blur(10)
            .box_shadow_color(MINT.multiply_alpha(0.55))
            .apply_if(!reduce, |s| {
                s.transition(
                    InsetLeft,
                    Transition::ease_in_out(Duration::from_millis(450)),
                )
            })
    });

    stack((panel, header, status, label, field, track, thumb)).style(|s| {
        s.size(840, 420)
            .background(BACKGROUND)
            .font_family("DejaVu Sans".to_owned())
    })
}

fn main() {
    let config = WindowConfig::default()
        .title("Gentrix / Floem")
        .position((0., 0.).into())
        .size((840., 420.))
        .undecorated(true)
        .resizable(false)
        .apply_default_theme(false);
    Application::new().window(|_| compose(), Some(config)).run();
}
