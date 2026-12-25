#include <gtk/gtk.h>

extern "C" void paint_prism();
static gboolean render(GtkGLArea *, GdkGLContext *, gpointer) {
    paint_prism();
    return TRUE;
}

int main() {
    gtk_init();
    GtkWindow *window = GTK_WINDOW(gtk_window_new());
    gtk_window_set_decorated(window, FALSE);
    gtk_window_set_default_size(window, 1120, 448);
    auto area = gtk_gl_area_new();
    gtk_gl_area_set_allowed_apis(GTK_GL_AREA(area), GDK_GL_API_GL);
    gtk_gl_area_set_required_version(GTK_GL_AREA(area), 3, 3);
    g_signal_connect(area, "render", G_CALLBACK(render), nullptr);
    gtk_window_set_child(window, area);
    gtk_window_present(window);
    g_main_loop_run(g_main_loop_new(nullptr, FALSE));
}
