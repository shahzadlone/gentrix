use slint::{ComponentHandle, GraphicsAPI, RenderingState};

#[link(name = "prism")]
unsafe extern "C" {
    fn paint_prism();
}

slint::slint! {
    #[edition = "1.19"]
    export component Band inherits Window {
        no-frame: true;
        width:1120px;
        height:448px;
        background:#000;
    }
}

fn main() -> Result<(), slint::PlatformError> {
    slint::BackendSelector::new()
        .backend_name("winit".into())
        .renderer_name("femtovg".into())
        .select()?;
    let ui = Band::new()?;
    ui.window().set_position(slint::PhysicalPosition::new(0, 0));
    ui.window()
        .set_rendering_notifier(|state, api| {
            if let (RenderingState::AfterRendering, GraphicsAPI::NativeOpenGL { .. }) = (state, api)
            {
                // The renderer has made its native window context current.
                unsafe {
                    paint_prism();
                }
            }
        })
        .expect("requires a programmable backend");
    ui.run()
}
