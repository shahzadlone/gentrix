use rune::{
    AppSpec, Color, Curve, Easing, El, Live, TextEdit, TextStyle, WindowOptions, el, row, text,
    text_input,
};
use std::io::{self, Write};

struct Compose {
    message: TextEdit,
    offset: Live<[f32; 2]>,
    reduce: bool,
}

impl Compose {
    fn changed(&self) {
        // Rune keeps IME preedit separate from the committed TextEdit buffer.
        let value = &self.message.text;
        let mut out = io::stdout().lock();
        writeln!(out, "EDIT:{value}").unwrap();
        out.flush().unwrap();

        let target = [if value.is_empty() { 0.0 } else { 620.0 }, 0.0];
        if self.reduce {
            self.offset.snap(target);
        } else {
            self.offset.set(target);
        }
    }
}

fn label(value: &str, size: f32, weight: f32, color: u32) -> El {
    text(value)
        .single_line()
        .font(TextStyle::new(size, weight).lh(size + 6.0))
        .color(Color::srgb(color))
}

fn view(state: &Compose) -> El {
    let mint = Color::srgb(0x41e58c);
    let heading = row()
        .absolute(90.0, 82.0)
        .h(34.0)
        .center_y()
        .gap(12.0)
        .children([
            label("Gentrix", 25.0, 680.0, 0xedf7f4),
            label("/", 21.0, 420.0, 0x526b69),
            label("Rune", 20.0, 500.0, 0xa2bbb7),
        ]);
    let ready = row()
        .absolute(656.0, 83.0)
        .size(94.0, 32.0)
        .center()
        .gap(9.0)
        .radius(16.0)
        .fill(Color::srgb(0x113327))
        .border(1.0, Color::srgb(0x24563f))
        .child(
            el().size(7.0, 7.0)
                .radius(3.5)
                .fill(mint)
                .shadow(0.0, 8.0, mint.alpha(0.6)),
        )
        .child(label("Ready", 14.0, 570.0, 0x9aefbd));
    let field = text_input(&state.message, TextStyle::new(20.0, 450.0).lh(28.0))
        .key("message")
        .label("Message")
        .single_line()
        .absolute(90.0, 190.0)
        .size(660.0, 58.0)
        .px(18.0)
        .py(15.0)
        .radius(13.0)
        .fill(Color::srgb(0x080f12))
        .border(1.0, Color::srgb(0x3a5753))
        .focus_ring(2.0, 2.0, mint.alpha(0.75))
        .focus_ring_always()
        .color(Color::srgb(0xedf7f4))
        .caret(mint, mint.alpha(0.3))
        .placeholder("Type a message", Color::srgb(0x809692))
        .on_edit(|state: &mut Compose| &mut state.message)
        .on_input_change(|state: &mut Compose, _| state.changed());
    let track = el()
        .absolute(96.0, 309.0)
        .size(648.0, 6.0)
        .radius(3.0)
        .fill(Color::srgb(0x243338));
    let thumb = el()
        .key("thumb")
        .absolute(99.0, 301.0)
        .size(22.0, 22.0)
        .radius(11.0)
        .fill(mint)
        .border(1.0, Color::srgb(0x8af7ba))
        .shadow(0.0, 18.0, mint.alpha(0.55))
        .live_offset(
            state
                .offset
                .smooth_with(Curve::tween(0.45, Easing::EASE_OUT)),
        );

    el().size(840.0, 420.0)
        .fill(Color::srgb(0x070d10))
        .children([
            el().absolute(48.0, 48.0)
                .size(744.0, 324.0)
                .radius(26.0)
                .gradient(Color::srgb(0x142525), Color::srgb(0x0e191e))
                .border_gradient(1.0, Color::srgb(0x35594d), Color::srgb(0x223736))
                .shadow(12.0, 32.0, Color::BLACK.alpha(0.45)),
            heading,
            ready,
            label("Message", 16.0, 570.0, 0xc2d7d1).absolute(90.0, 158.0),
            field,
            track,
            thumb,
        ])
}

fn main() {
    AppSpec::without_init("Gentrix · Rune", (840.0, 420.0), |state, _| view(state))
        .with_state(Compose {
            message: TextEdit::new(""),
            offset: Live::new([0.0, 0.0]),
            reduce: std::env::var("GENTRIX_REDUCE").as_deref() == Ok("1"),
        })
        .window_options(
            WindowOptions::default()
                .borderless(true)
                .resizable(false)
                .position((0, 0)),
        )
        .run();
}
