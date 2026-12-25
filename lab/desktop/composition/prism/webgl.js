function makePrism(canvas, kernel) {
  const gl = canvas.getContext("webgl2", {
    alpha: false,
    antialias: false,
    depth: false,
  });
  if (!gl) return null;
  const program = gl.createProgram();
  function attach(stage, source) {
    const shader = gl.createShader(stage);
    gl.shaderSource(
      shader,
      "#version 300 es\nprecision highp float;\n" + source,
    );
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS))
      throw Error(gl.getShaderInfoLog(shader));
    gl.attachShader(program, shader);
    gl.deleteShader(shader);
  }
  attach(
    gl.VERTEX_SHADER,
    `void main(){
    vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);
    gl_Position=vec4(p*2.0-1.0,0.0,1.0);
  }`,
  );
  attach(
    gl.FRAGMENT_SHADER,
    kernel +
      `
uniform float t;
uniform vec2 size;
out vec4 color;
void main(){
  vec2 uv=gl_FragCoord.xy/size;
  color=vec4(prism(vec2(uv.x,1.0-uv.y),t),1.0);
}`,
  );
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS))
    throw Error(gl.getProgramInfoLog(program));
  gl.useProgram(program);
  gl.uniform2f(
    gl.getUniformLocation(program, "size"),
    canvas.width,
    canvas.height,
  );
  const clock = gl.getUniformLocation(program, "t");
  return (t) => {
    gl.uniform1f(clock, t);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  };
}
