use iced::{Element, Fill, Point, Rectangle, mouse, wgpu, widget::shader, window};

const ENTRY: &str = r#"
@vertex fn vert(@builtin(vertex_index) i: u32) -> @builtin(position) vec4f {
    let p = vec2f(f32((i << 1u) & 2u), f32(i & 2u));
    return vec4f(p*2.0-1.0,0.0,1.0);
}
@fragment fn frag(@builtin(position) p: vec4f) -> @location(0) vec4f {
    let c = prism(p.xy/vec2f(1120.0,448.0),PHASE);
    if (SRGB) {
        let rgb = select(pow((c.rgb+0.055)/1.055, vec3f(2.4)), c.rgb/12.92, c.rgb<=vec3f(0.04045));
        return vec4f(rgb,1.0);
    }
    return c;
}
"#;

struct Pipeline(wgpu::RenderPipeline);
impl shader::Pipeline for Pipeline {
    fn new(device: &wgpu::Device, _: &wgpu::Queue, format: wgpu::TextureFormat) -> Self {
        let source = include_str!("light.wgsl").to_owned()
            + &ENTRY
                .replace("PHASE", &std::env::var("PHASE").unwrap())
                .replace("SRGB", &format.is_srgb().to_string());
        let module = device.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("Prism"),
            source: wgpu::ShaderSource::Wgsl(source.into()),
        });
        Self(
            device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
                label: Some("Prism"),
                layout: None,
                vertex: wgpu::VertexState {
                    module: &module,
                    entry_point: Some("vert"),
                    buffers: &[],
                    compilation_options: Default::default(),
                },
                fragment: Some(wgpu::FragmentState {
                    module: &module,
                    entry_point: Some("frag"),
                    targets: &[Some(format.into())],
                    compilation_options: Default::default(),
                }),
                primitive: Default::default(),
                depth_stencil: None,
                multisample: Default::default(),
                multiview: None,
                cache: None,
            }),
        )
    }
}

#[derive(Debug)]
struct Band;
impl shader::Primitive for Band {
    type Pipeline = Pipeline;
    // The entire scene is a function of the pixel coordinates and pipeline constants.
    fn prepare(
        &self,
        _: &mut Pipeline,
        _: &wgpu::Device,
        _: &wgpu::Queue,
        _: &Rectangle,
        _: &shader::Viewport,
    ) {
    }
    fn draw(&self, pipeline: &Pipeline, pass: &mut wgpu::RenderPass<'_>) -> bool {
        pass.set_pipeline(&pipeline.0);
        pass.draw(0..3, 0..1);
        true
    }
}
impl shader::Program<()> for Band {
    type State = ();
    type Primitive = Band;
    fn draw(&self, _: &(), _: mouse::Cursor, _: Rectangle) -> Band {
        Band
    }
}
fn view(_: &()) -> Element<'_, ()> {
    shader::Shader::new(Band).width(Fill).height(Fill).into()
}
fn main() -> iced::Result {
    iced::application(|| (), |_: &mut (), ()| (), view)
        .position(window::Position::Specific(Point::ORIGIN))
        .window_size((1120., 448.))
        .decorations(false)
        .resizable(false)
        .run()
}
