fn prism(uv: vec2<f32>, phase: f32) -> vec4<f32> {
    let x = uv.x;
    let arc = 0.55 - 0.14*sin(x*5.2+phase) + 0.07*cos(x*10.0-phase*0.6);
    let spread = 0.095 + 0.085*cos(phase+x*7.0);
    let d = uv.y-arc;
    let jade = vec3<f32>(0.12,0.98,0.6);
    let iris = vec3<f32>(0.48,0.3,1.0);
    var color = vec3<f32>(0.016,0.04,0.039) + vec3<f32>(0.019,0.09,0.095)*exp(-6.0*abs(d));
    for (var i=0; i<24; i=i+1) {
        let f = f32(i)/23.0;
        let ray = d + (f-0.5)*spread*2.8 - 0.035*sin(f*4.0+7.0*x+phase);
        let energy = 0.052 + 0.46*pow(abs(2.0*f-1.0),9.0);
        let hue = mix(jade,iris,smoothstep(0.05,0.97,0.72*f+0.28*x));
        color = color + hue*energy*(exp(-420.0*abs(ray)) + 0.057*exp(-26.0*abs(ray)));
    }
    let cell = uv * vec2<f32>(80.0,32.0);
    let grid = 1.0-smoothstep(0.02,0.10,length(fract(cell)-vec2<f32>(0.5)));
    return vec4<f32>(color + vec3<f32>(0.055,0.087,0.084)*grid,1.0);
}
