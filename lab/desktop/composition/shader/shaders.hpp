// The broker's X rows and GL readback both start at y = 0, i.e. the top in these coordinates.
constexpr auto fullscreen = R"glsl(#version 430 core
void main() {
    vec2 v = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    gl_Position = vec4(2. * v - 1., 0., 1.);
}
)glsl";

constexpr auto suction = R"glsl(#version 430 core
layout(binding=0) uniform sampler2D source;
layout(location=0) uniform vec2 pane;
layout(location=1) uniform float t;
out vec4 color;
void main() {
    // Inverse map each column onto a ribbon. The leading edge reaches the dock
    // before the trailing edge; the widths stay positive through reversal.
    vec2 target = pane + vec2(128, 76);
    vec2 halfDock = pane / 16.;
    float left = mix(32., target.x - halfDock.x, t*t);
    float right = mix(32. + pane.x, target.x + halfDock.x, sqrt(t));
    float u = (gl_FragCoord.x - left) / (right - left);
    float arc = 4. * t * (1. - t);
    float pull = smoothstep(0., 1., t + .93 * arc * (clamp(u, 0., 1.) - .5));
    float top = mix(32., target.y - halfDock.y, pull);
    float span = mix(pane.y, 2.*halfDock.y, pull);
    vec2 uv = vec2(u, (gl_FragCoord.y - top) / span);
    vec2 outside = (abs(uv - .5) - .5) * vec2(right - left, span);
    float edge = max(outside.x, outside.y);
    vec3 base = edge < 0. ? textureLod(source, uv, 0.).rgb : vec3(8,12,22)/255.;
    float light = exp(-abs(edge)*.095) * .36 + exp(-abs(edge)*.7) * .62;
    vec3 tint = mix(vec3(.38,.36,1.), vec3(.16,1.,.84), clamp(u,0.,1.));
    color = vec4(base + arc * tint * light, 1.);
}
)glsl";

constexpr auto trace = R"glsl(#version 430 core
layout(binding=0) uniform sampler2D source;
layout(location=0) uniform vec2 pane;
layout(location=1) uniform int count;
layout(location=2) uniform vec2 path[12];
out vec4 color;
void main() {
    vec2 p = gl_FragCoord.xy - 32.;
    if (any(lessThan(p, vec2(0))) || any(greaterThanEqual(p, pane))) discard;
    float glow = 0.;
    for (int i=1; i<count; ++i) {
        vec2 v = path[i] - path[i-1];
        float u = clamp(dot(p-path[i-1],v) / max(dot(v,v),1.), 0., 1.);
        float d = distance(p, path[i-1] + u*v);
        float age = (float(i-1) + u) / float(count-1);
        glow = max(glow, age * (.6*exp(-d*d*.24) + .48*exp(-d*d*.006)));
    }
    float head = distance(p, path[count-1]);
    vec3 base = texelFetch(source, ivec2(p), 0).rgb;
    vec3 light = vec3(.19,.86,1.) * glow + vec3(.7,1.,.87) *
        (exp(-abs(head-9.)*1.1) + exp(-head*head*.11));
    color = vec4(base + light, 1.);
}
)glsl";

constexpr auto scatter = R"glsl(#version 430 core
layout(location=0) uniform vec2 pane;
layout(location=1) uniform float t;
layout(location=2) uniform uint seed;
out vec2 uv;
flat out float age;
flat out float heat;
float noise(uint n) {
    n ^= n >> 16u; n *= 0x7feb352du; n ^= n >> 15u; n *= 0x846ca68bu; n ^= n >> 16u;
    return float(n) / 4294967296.;
}
void main() {
    // Tile ownership is by source texel, independent of draw order and elapsed wall time.
    int cols = int(pane.x)/8;
    vec2 center = 8.*vec2(gl_InstanceID%cols, gl_InstanceID/cols) + 4.;
    vec2 corners[6] = vec2[6](vec2(-1,-1),vec2(1,-1),vec2(-1,1),
                             vec2(-1,1),vec2(1,-1),vec2(1,1));
    vec2 corner = 4.*corners[gl_VertexID];
    uv = (center+corner)/pane;
    uint n = uint(gl_InstanceID)*3u + seed;
    float jitter = noise(n);
    float spin = noise(n+1u)*2.-1.;
    heat = noise(n+2u);
    float start = .48*(1.-center.x/pane.x) + .19*jitter;
    age = clamp((t-start)/.33, 0., 1.);
    float theta = age*spin*5.;
    mat2 rot = mat2(cos(theta),sin(theta),-sin(theta),cos(theta));
    vec2 velocity = vec2(55.+160.*heat, -125.+215.*spin);
    vec2 p = 32. + center + (1.-age)*rot*corner + velocity*age*age;
    gl_Position = vec4(2.*p/(pane+vec2(208,136)) - 1., 0., 1.);
}
)glsl";

constexpr auto ember = R"glsl(#version 430 core
layout(binding=0) uniform sampler2D source;
in vec2 uv;
flat in float age;
flat in float heat;
out vec4 color;
void main() {
    vec3 glow = mix(vec3(1.,.16,.09), vec3(1.,.85,.31), heat);
    vec3 rgb = mix(texture(source, uv).rgb, glow, smoothstep(0.,.24,age));
    color = vec4(rgb, 1.-smoothstep(.48,1.,age));
}
)glsl";
