use freya::{
    engine::prelude::{Data, RuntimeEffect},
    prelude::*,
    winit::dpi::PhysicalPosition,
};

fn app() -> impl IntoElement {
    let source = include_str!("light.sksl");
    let effect = RuntimeEffect::make_for_shader(source, None).unwrap();
    let phase: f32 = std::env::var("PHASE").unwrap().parse().unwrap();
    let fill = ShaderFill::new(source, effect, move |effect, _| {
        effect.make_shader(Data::new_copy(&phase.to_ne_bytes()), &[], None)
    });
    rect()
        .width(Size::fill())
        .height(Size::fill())
        .background(fill)
}

fn main() {
    let window = WindowConfig::new(app)
        .with_title("Prism")
        .with_size(1120., 448.)
        .with_window_attributes(|attrs, _| attrs.with_position(PhysicalPosition::new(0, 0)))
        .with_resizable(false)
        .with_decorations(false);
    launch(LaunchConfig::new().with_window(window));
}
