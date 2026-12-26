mod pipe;
use pipe::{H, W};
use rune::{AppSpec, Key, WindowOptions, el};
use rune_image::Pixels;

fn main() {
    // The workspace, not the focusable canvas, decides what Space activates.
    let keys = |_: &mut Option<Pixels>, event: &rune::KeyEvent, tx: &mut rune::Tx| {
        let key = match &event.key {
            Key::Tab => "tab",
            Key::Left => "left",
            Key::Right => "right",
            Key::Enter => "enter",
            Key::Backspace => "backspace",
            Key::Function(8) => "f8",
            Key::Function(9) => "f9",
            Key::Text(s) if !event.is_command_chord() => s.as_str(),
            _ => return false,
        };
        pipe::key(key);
        tx.live_only();
        true
    };
    let app = AppSpec::without_init(
        "Gentrix · Rune",
        (W as f32, H as f32),
        |scene: &Option<Pixels>, _| {
            let view = el()
                .w_full()
                .h_full()
                .key("stage")
                .focusable(true)
                .hit()
                .on_drag(|_: &mut Option<Pixels>, drag: &mut rune::Drag, tx| {
                    if drag.phase == rune::Phase::Down
                        && tx.button() == rune::PointerButton::Primary
                    {
                        pipe::press(drag.x as i32, drag.y as i32);
                    }
                    tx.live_only();
                });
            if let Some(pixels) = scene {
                view.pixels(pixels)
            } else {
                view
            }
        },
    )
    .with_state(None)
    .on_key_capture(keys)
    .window_options(
        WindowOptions::default()
            .borderless(true)
            .resizable(false)
            .position((0, 0)),
    );
    let handle = app.handle();
    std::thread::spawn(move || {
        pipe::read(|bytes| {
            handle.update(move |scene, tx| {
                tx.settle();
                if scene.is_none() {
                    tx.focus("stage", false);
                }
                scene.get_or_insert_with(Pixels::new).replace(W, H, bytes);
            });
            true
        });
        handle.update(|_, tx| tx.quit());
    });
    app.run();
}
