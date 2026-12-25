#include <epoxy/gl.h>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <string>

static GLuint compile(GLenum stage, const char *text) {
    GLuint shader = glCreateShader(stage);
    glShaderSource(shader, 1, &text, nullptr);
    glCompileShader(shader);
    GLint ok;
    glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        char error[2048];
        glGetShaderInfoLog(shader, sizeof error, nullptr, error);
        std::fprintf(stderr, "%s\n", error);
        std::exit(1);
    }
    return shader;
}

// One immutable scene and one GL context per short-lived test process. Leave
// the host FBO and viewport in place; don't change the toolkit's blend state.
extern "C" void paint_prism() {
    static GLuint program, vao;
    GLint previous, array;
    glGetIntegerv(GL_CURRENT_PROGRAM, &previous);
    glGetIntegerv(GL_VERTEX_ARRAY_BINDING, &array);
    if (!program) {
        std::fprintf(stderr, "GL: %s · %s\n", glGetString(GL_RENDERER), glGetString(GL_VERSION));
        const std::string prefix = epoxy_is_desktop_gl() ? "#version 330 core\n" :
            "#version 300 es\nprecision highp float;\n";
        const std::string vert = prefix + R"(
void main() {
    vec2 p = vec2((gl_VertexID<<1)&2,gl_VertexID&2);
    gl_Position = vec4(p*2.0-1.0,0.0,1.0);
})";
        std::ifstream source(std::getenv("LIGHT_GLSL"));
        std::string frag = prefix + "out vec4 color; uniform float t;\n";
        frag.append(std::istreambuf_iterator<char>(source), {});
        frag += "\nvoid main(){ color = vec4(prism(vec2(gl_FragCoord.x/1120.0,1.0-gl_FragCoord.y/448.0), t),1.0); }";
        program = glCreateProgram();
        for (GLuint shader : {compile(GL_VERTEX_SHADER, vert.c_str()), compile(GL_FRAGMENT_SHADER, frag.c_str())}) {
            glAttachShader(program, shader);
            glDeleteShader(shader);
        }
        glLinkProgram(program);
        GLint ok;
        glGetProgramiv(program, GL_LINK_STATUS, &ok);
        if (!ok) std::exit(2);
        glGenVertexArrays(1, &vao);
        glUseProgram(program);
        glUniform1f(glGetUniformLocation(program, "t"), std::atof(std::getenv("PHASE")));
    } else glUseProgram(program);
    bool srgb = epoxy_is_desktop_gl() && glIsEnabled(GL_FRAMEBUFFER_SRGB);
    if (srgb) glDisable(GL_FRAMEBUFFER_SRGB);
    glBindVertexArray(vao);
    glDrawArrays(GL_TRIANGLES, 0, 3);
    glBindVertexArray(array);
    if (srgb) glEnable(GL_FRAMEBUFFER_SRGB);
    glUseProgram(previous);
}
