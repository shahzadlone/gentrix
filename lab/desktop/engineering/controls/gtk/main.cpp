#include <gtk/gtk.h>

static const char css[] = R"(
    window, .paper { background: #0d1110; color: #f3f7f5; font-family: "Noto Sans"; }
    .panel, .shelf { background: #161c1a; }
    .shelf { border-radius: 10px; }
    .edge { background: #303b36; }
    .gray { background: #52615b; }
    .fill { background: #45e594; }
    .iris .fill { background: #bc92ff; }
    .fill.off, .iris .fill.off { background: #52615b; }
    .rounded { border-radius: 6px; }
    .dot { border-radius: 50%; }
    .small { border-radius: 2px; }
    .selected { background: #18372a; border-radius: 5px; }
    .iris .selected { background: #322741; }
    .dark { color: #0d1110; }
    .muted { color: #a0b1a9; }
    .accent { color: #45e594; }
    .iris .accent { color: #bc92ff; }
    button {
        color: #f3f7f5; font: bold 14px "Noto Sans";
        border-radius: 6px; padding: 0; margin: 0; border: 0;
        min-width: 0; min-height: 0; background: #303b36;
        box-shadow: none; text-shadow: none; transition: none;
    }
    button:hover { background: #405049; }
    button:active { background: #52615b; }
    button:focus-visible { outline: 1px solid currentColor; outline-offset: -2px; }
)";

static GtkWidget *put(GtkWidget *parent, GtkWidget *child, int x, int y, int w, int h,
                      const char *style = nullptr) {
    gtk_widget_set_size_request(child, w, h);
    if (style) gtk_widget_add_css_class(child, style);
    gtk_fixed_put(GTK_FIXED(parent), child, x, y);
    return child;
}

static GtkWidget *box(GtkWidget *parent, int x, int y, int w, int h, const char *style,
                      const char *shape = nullptr) {
    auto *frame = put(parent, gtk_fixed_new(), x, y, w, h, style);
    if (shape) gtk_widget_add_css_class(frame, shape);
    return frame;
}

static GtkWidget *line(GtkWidget *parent, int x, int cy, const char *text, int size,
                       const char *style = nullptr, bool bold = false, bool mono = false) {
    auto *label = put(parent, gtk_label_new(text), x, cy - 16, -1, 32, style);
    auto *attrs = pango_attr_list_new();
    pango_attr_list_insert(attrs, pango_attr_size_new_absolute(size * PANGO_SCALE));
    if (bold) pango_attr_list_insert(attrs, pango_attr_weight_new(PANGO_WEIGHT_BOLD));
    if (mono) pango_attr_list_insert(attrs, pango_attr_family_new("Noto Sans Mono"));
    gtk_label_set_attributes(GTK_LABEL(label), attrs);
    pango_attr_list_unref(attrs);
    return label;
}

static void toggle(GtkWidget *widget, const char *style, bool enabled) {
    if (enabled) gtk_widget_add_css_class(widget, style);
    else gtk_widget_remove_css_class(widget, style);
}

struct Desk {
    GtkWidget *root = gtk_fixed_new();
    GtkWidget *tree, *alerts, *mapLeft, *mapRight, *canvas, *shelf, *terminal, *gents;
    GtkWidget *rows[2], *labels[2], *stripe, *caret, *ratio, *marker, *playhead;
    bool wide = false, second = false, iris = false;
    int step = 0;

    GtkWidget *button(GtkWidget *parent, int x, int y, const char *title, GCallback action,
                      int width = 128, int height = 40, const char *style = nullptr) {
        auto *control = put(parent, gtk_button_new_with_label(title), x, y, width, height, style);
        g_signal_connect(control, "clicked", action, this);
        return control;
    }

    static void inbox(GtkButton *button, Desk *desk) {
        bool show = !gtk_widget_get_visible(desk->alerts);
        gtk_widget_set_visible(desk->alerts, show);
        gtk_widget_set_visible(desk->tree, !show);
        gtk_button_set_label(button, show ? "Tree" : "Inbox");
    }

    static void theme(GtkButton *button, Desk *desk) {
        desk->iris = !desk->iris;
        toggle(desk->root, "iris", desk->iris);
        gtk_button_set_label(button, desk->iris ? "Iris" : "Source");
    }

    static void park(GtkButton *button, Desk *desk) {
        bool parked = !gtk_widget_get_visible(desk->shelf);
        gtk_widget_set_visible(desk->shelf, parked);
        gtk_widget_set_visible(desk->canvas, !parked);
        gtk_button_set_label(button, parked ? "Recover" : "Park tab");
    }

    static void resize(GtkButton *, Desk *desk) {
        desk->wide = !desk->wide;
        const int split = desk->wide ? 530 : 390;
        gtk_widget_set_size_request(desk->terminal, split, 473);
        gtk_fixed_move(GTK_FIXED(desk->canvas), desk->gents, split, 0);
        gtk_widget_set_size_request(desk->gents, 780 - split, 473);
        for (auto *row : desk->rows) gtk_widget_set_size_request(row, 742 - split, 44);
        gtk_widget_set_size_request(desk->mapLeft, desk->wide ? 25 : 18, 21);
        gtk_fixed_move(GTK_FIXED(desk->root), desk->mapRight, desk->wide ? 275 : 268, 25);
        gtk_widget_set_size_request(desk->mapRight, desk->wide ? 11 : 18, 21);
        gtk_label_set_text(GTK_LABEL(desk->ratio), desk->wide ? "68:32" : "50:50");
    }

    static gboolean key(GtkEventControllerKey *, guint value, guint, GdkModifierType mods, Desk *desk) {
        if (mods & gtk_accelerator_get_default_mod_mask()) return FALSE;
        if (value == GDK_KEY_k) {
            desk->step = (desk->step + 1) % 16;
            gtk_fixed_move(GTK_FIXED(desk->root), desk->playhead, 615 + 14*desk->step, 582);
            return TRUE;
        }
        if (value != GDK_KEY_j) return FALSE;
        desk->second = !desk->second;
        toggle(desk->marker, "off", desk->second);
        gtk_fixed_move(GTK_FIXED(desk->terminal), desk->caret, desk->second ? 66 : 56, 219);
        gtk_fixed_move(GTK_FIXED(desk->gents), desk->stripe, 19, desk->second ? 269 : 215);
        for (int i = 0; i < 2; ++i) {
            const bool selected = i == desk->second;
            toggle(desk->rows[i], "selected", selected);
            toggle(desk->labels[i], "accent", selected);
            toggle(desk->labels[i], "muted", !selected);
        }
        return TRUE;
    }

    Desk() {
        auto *rail = box(root, 0, 0, 219, 640, "panel");
        box(root, 219, 0, 1, 640, "edge");
        box(rail, 22, 28, 8, 16, "fill", "small");
        box(rail, 34, 21, 8, 23, "fill", "small");
        line(rail, 54, 34, "Gentrix", 23, nullptr, true);
        line(rail, 22, 83, "SPACES", 12, "muted", true);
        line(rail, 22, 115, "Laptop", 14, "muted");
        box(rail, 14, 134, 191, 36, "fill", "rounded");
        line(rail, 42, 152, "Gentrix", 15, "dark", true);
        line(rail, 22, 201, "Studio", 14, "muted");
        line(rail, 42, 236, "DefraDB", 15, nullptr, true);
        box(rail, 18, 275, 183, 1, "edge");
        line(rail, 22, 320, "AGENTS", 12, "muted", true);
        button(rail, 125, 302, "Inbox", G_CALLBACK(inbox), 80, 36, "accent");
        tree = box(rail, 0, 350, 219, 146, "panel");
        line(tree, 22, 23, "Gents", 16, nullptr, true);
        box(tree, 29, 43, 1, 62, "gray");
        box(tree, 30, 64, 12, 1, "gray");
        box(tree, 30, 104, 12, 1, "gray");
        line(tree, 54, 64, "Codex", 15);
        line(tree, 54, 104, "OMP", 15);
        box(tree, 179, 60, 8, 8, "fill", "dot");
        alerts = box(rail, 0, 350, 219, 146, "panel");
        box(alerts, 14, 5, 191, 73, "selected");
        line(alerts, 26, 27, "Codex needs you", 15, "accent", true);
        line(alerts, 26, 55, "Gents  /  Laptop", 14);
        line(alerts, 26, 107, "OMP is ready", 14, "muted");
        gtk_widget_set_visible(alerts, FALSE);
        box(rail, 22, 589, 8, 8, "fill", "dot");
        line(rail, 41, 593, "Local session", 14, "muted");

        mapLeft = box(root, 246, 25, 18, 21, "fill", "small");
        mapRight = box(root, 268, 25, 18, 21, "gray", "small");
        line(root, 303, 36, "Design", 16, "accent", true);
        line(root, 414, 36, "Review", 16, "muted");
        box(root, 220, 71, 780, 1, "edge");
        box(root, 246, 69, 119, 3, "fill");
        button(root, 837, 16, "Source", G_CALLBACK(theme), 128, 40, "accent");
        shelf = box(root, 248, 182, 724, 202, "shelf");
        line(shelf, 32, 41, "PARKED TABS", 12, "accent", true);
        line(shelf, 32, 88, "Design", 25, nullptr, true);
        line(shelf, 32, 136, "Terminal and Gents are parked together.", 16, "muted");
        gtk_widget_set_visible(shelf, FALSE);
        canvas = box(root, 220, 72, 780, 473, "paper");
        terminal = box(canvas, 0, 0, 390, 473, "paper");
        line(terminal, 24, 30, "01", 14, "accent", false, true);
        line(terminal, 58, 30, "Terminal", 17, nullptr, true);
        line(terminal, 24, 108, "$ cargo test", 17, nullptr, false, true);
        line(terminal, 24, 150, "running 32 tests", 15, "muted", false, true);
        line(terminal, 24, 181, "32 passed", 16, "accent", false, true);
        line(terminal, 24, 228, "$ _", 17, nullptr, false, true);
        caret = box(terminal, 56, 219, 9, 20, "fill");
        gents = box(canvas, 390, 0, 390, 473, "panel");
        box(gents, 0, 0, 1, 473, "edge");
        line(gents, 23, 30, "02", 14, "accent", false, true);
        line(gents, 57, 30, "Gents", 17, nullptr, true);
        line(gents, 23, 106, "CODEX", 12, "accent", true);
        line(gents, 23, 141, "Review the change", 18, nullptr, true);
        line(gents, 23, 170, "Two checks are ready.", 14, "muted");
        for (int i = 0; i < 2; ++i) {
            rows[i] = box(gents, 19, 208 + i*54, 352, 44, "paper", "rounded");
            labels[i] = line(rows[i], 17, 22, i ? "Test results" : "File changes", 14,
                             i ? "muted" : "accent", true);
        }
        gtk_widget_add_css_class(rows[0], "selected");
        stripe = box(gents, 19, 215, 3, 30, "fill");
        box(canvas, 0, 59, 780, 1, "edge");
        box(root, 220, 545, 780, 1, "edge");
        button(root, 246, 573, "Resize", G_CALLBACK(resize));
        ratio = line(root, 392, 593, "50:50", 14, "muted", false, true);
        button(root, 456, 573, "Park tab", G_CALLBACK(park));
        playhead = box(root, 615, 582, 10, 20, "fill");
        marker = box(root, 874, 576, 82, 32, "fill");
    }
};

int main() {
    gtk_init();
    auto *provider = gtk_css_provider_new();
    gtk_css_provider_load_from_string(provider, css);
    gtk_style_context_add_provider_for_display(gdk_display_get_default(), GTK_STYLE_PROVIDER(provider),
                                               GTK_STYLE_PROVIDER_PRIORITY_APPLICATION);
    g_object_unref(provider);
    auto *loop = g_main_loop_new(nullptr, FALSE);
    auto *window = GTK_WINDOW(gtk_window_new());
    gtk_window_set_title(window, "Gentrix Lab");
    gtk_window_set_decorated(window, FALSE);
    gtk_window_set_resizable(window, FALSE);
    gtk_window_set_default_size(window, 1000, 640);
    Desk desk;
    gtk_window_set_child(window, desk.root);
    auto *keys = gtk_event_controller_key_new();
    gtk_event_controller_set_propagation_phase(keys, GTK_PHASE_CAPTURE);
    g_signal_connect(keys, "key-pressed", G_CALLBACK(Desk::key), &desk);
    gtk_widget_add_controller(GTK_WIDGET(window), keys);
    g_signal_connect_swapped(window, "destroy", G_CALLBACK(g_main_loop_quit), loop);
    gtk_window_present(window);
    g_main_loop_run(loop);
    g_main_loop_unref(loop);
}
