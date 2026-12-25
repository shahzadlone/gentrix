use vizia::{prelude::*, vg};

struct Band(vg::Paint);
impl View for Band {
    fn draw(&self, _cx: &mut DrawContext, canvas: &Canvas) {
        canvas.draw_paint(&self.0);
    }
}

fn main() -> Result<(), ApplicationError> {
    Application::new(|cx| {
        Window::new(cx, |cx| {
            let effect =
                vg::RuntimeEffect::make_for_shader(include_str!("light.sksl"), None).unwrap();
            let phase: f32 = std::env::var("PHASE").unwrap().parse().unwrap();
            let shader = effect
                .make_shader(vg::Data::new_copy(&phase.to_ne_bytes()), &[], None)
                .unwrap();
            let mut paint = vg::Paint::default();
            paint.set_shader(shader);
            Band(paint)
                .build(cx, |_| {})
                .width(Stretch(1.))
                .height(Stretch(1.));
        })
        .title("Prism")
        .position((0, 0))
        .inner_size((1120, 448))
        .resizable(false)
        .decorations(false);
    })
    .run()
}
