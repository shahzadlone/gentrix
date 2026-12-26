mod pipe;
use freya::{
    elements::image::ImageHandle, engine::prelude::AlphaType, prelude::*,
    winit::dpi::PhysicalPosition,
};
use pipe::{H, W};

fn scene() -> impl IntoElement {
    let mut current = use_state(|| None::<ImageHandle>);
    use_hook(move || {
        let (tx, rx) = async_channel::bounded(1);
        std::thread::spawn(move || pipe::read(|p| tx.send_blocking(p).is_ok()));
        spawn(async move {
            while let Ok(p) = rx.recv().await {
                current.set(Some(
                    ImageHandle::from_rgba(W, H, p.into(), AlphaType::Opaque).unwrap(),
                ));
            }
            Platform::get().exit();
        });
    });
    let view = rect()
        .width(Size::fill())
        .height(Size::fill())
        .on_global_key_down(|e: Event<KeyboardEventData>| {
            match &e.key {
                Key::Named(key) => pipe::key(&format!("{key:?}")),
                Key::Character(c) => pipe::key(c),
                _ => return,
            }
            e.prevent_default();
        })
        .on_mouse_down(|e: Event<MouseEventData>| {
            let p = e.global_location;
            pipe::press(p.x as i32, p.y as i32);
        });
    if let Some(pic) = current.read().as_ref() {
        view.child(
            image(pic.clone())
                .width(Size::fill())
                .height(Size::fill())
                .sampling_mode(SamplingMode::Nearest),
        )
    } else {
        view
    }
}
fn main() {
    let window = WindowConfig::new(scene)
        .with_title("Gentrix · Freya")
        .with_size(W as f64, H as f64)
        .with_window_attributes(|attrs, _| attrs.with_position(PhysicalPosition::new(0, 0)))
        .with_resizable(false)
        .with_decorations(false);
    launch(LaunchConfig::new().with_window(window));
}
