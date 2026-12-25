use rune::{AppSpec, Color, ElementShader, ShaderSpec, WindowOptions, el};

// This WGSL translation uses Rune's sRGB conversion on return. Compile an
// alternate phase per process so a cached pipeline cannot mask a missing effect.
const WGSL: &str = r#"
@fragment
fn fs_main(input: RuneShaderIn) -> @location(0) vec4<f32> {
    return rune_from_srgb(prism(input.uv,PHASE));
}
"#;

fn main() {
    let source = include_str!("light.wgsl").to_owned()
        + &WGSL.replace("PHASE", &std::env::var("PHASE").unwrap());
    AppSpec::without_init("Prism", (1120.0, 448.0), |spec: &ShaderSpec, _| {
        el().w_full()
            .h_full()
            .fill(Color::BLACK)
            .shader(ElementShader::new(spec))
    })
    .with_state(ShaderSpec::new(source))
    .window_options(
        WindowOptions::default()
            .position((0, 0))
            .borderless(true)
            .resizable(false),
    )
    .run();
}
