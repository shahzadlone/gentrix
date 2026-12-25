// Coordinates are top-left normalized. No textures or clock reads: the caller
// can freeze the effect, seek, or supply a reduced-motion still.
vec3 prism(vec2 uv, float phase) {
    float x = uv.x;
    float y = uv.y;
    float arc = 0.55 - 0.14*sin(x*5.2+phase) + 0.07*cos(x*10.0-phase*0.6);
    float spread = 0.095 + 0.085*cos(phase+x*7.0);
    float d = y-arc;
    vec3 jade = vec3(0.12,0.98,0.6);
    vec3 iris = vec3(0.48,0.3,1.0);
    vec3 color = vec3(0.016,0.04,0.039) + vec3(0.019,0.09,0.095)*exp(-6.0*abs(d));
    for (int i=0; i<24; ++i) {
        float f = float(i)/23.0;
        float ray = d + (f-0.5)*spread*2.8 - 0.035*sin(f*4.0+7.0*x+phase);
        float energy = 0.052 + 0.46*pow(abs(2.0*f-1.0),9.0);
        vec3 hue = mix(jade,iris,smoothstep(0.05,0.97,0.72*f+0.28*x));
        color += hue*energy*(exp(-420.0*abs(ray)) + 0.057*exp(-26.0*abs(ray)));
    }
    vec2 cell = uv * vec2(80.0,32.0);
    float grid = 1.0-smoothstep(0.02,0.10,length(fract(cell)-vec2(0.5)));
    color += vec3(0.055,0.087,0.084)*grid;
    return color;
}
