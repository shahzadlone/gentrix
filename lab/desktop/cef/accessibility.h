#pragma once

#include <algorithm>
#include <memory>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>

#include <atk/atk.h>
#include <atk-bridge.h>
#include "include/capi/cef_accessibility_handler_capi.h"
#include "include/cef_version.h"

// Linux OSR has an AX tree but no native widget. Export the two documents
// under the sidecar's AT-SPI application, without creating a GTK window.
namespace ax {
inline bool enabled = false;

struct Node;
struct GuestObject { AtkObject base; Node* node; };
struct GuestText { GuestObject base; };
using GuestObjectClass = AtkObjectClass;
using GuestTextClass = GuestObjectClass;
G_DEFINE_TYPE(GuestObject, guest_object, ATK_TYPE_OBJECT)
static void text_interface(AtkTextIface*);
G_DEFINE_TYPE_WITH_CODE(GuestText, guest_text, guest_object_get_type(),
                        G_IMPLEMENT_INTERFACE(ATK_TYPE_TEXT, text_interface))

// The AX id owns a stable accessible, not vice versa. A reader may keep a
// reference beyond removal; such an object is defunct and exposes no data.
struct Node {
    AtkObject* object = nullptr;
    Node* parent = nullptr;
    std::vector<Node*> children;
    std::vector<int> ids;
    size_t next = 0;
    AtkRole role = ATK_ROLE_UNKNOWN;
    std::string name, value;
    int caret = -1;
    bool focusable = false, editable = false, focused = false;
    bool ignored = false, invisible = false, reachable = false, exposed = false;

    bool field() const { return role == ATK_ROLE_ENTRY || role == ATK_ROLE_PASSWORD_TEXT; }
    const char* text() const { return (field() ? value : name).c_str(); }

    void create() {
        GType type = field() || role == ATK_ROLE_STATIC ? guest_text_get_type() : guest_object_get_type();
        object = ATK_OBJECT(g_object_new(type, nullptr));
        reinterpret_cast<GuestObject*>(object)->node = this;
        atk_object_initialize(object, nullptr);
        atk_object_set_role(object, role);
    }

    int index() const {
        if (!parent) return -1;
        const auto& siblings = parent->children;
        return std::find(siblings.begin(), siblings.end(), this) - siblings.begin();
    }

    void detach() {
        if (!parent) return;
        int i = index();
        auto* old = parent;
        old->children.erase(old->children.begin() + i);
        parent = nullptr;
        g_signal_emit_by_name(old->object, "children-changed::remove", i, object);
    }

    void attach(Node& to, size_t i) {
        if (parent == &to && i < to.children.size() && to.children[i] == this) return;
        detach();
        if (!object) create();
        parent = &to;
        to.children.insert(to.children.begin() + i, this);
        g_signal_emit_by_name(to.object, "children-changed::add", int(i), object);
    }

    void focus(bool on) {
        if (focused == on) return;
        focused = on;
        atk_object_notify_state_change(object, ATK_STATE_FOCUSED, on);
    }

    void discard() {
        if (!object) return;
        focus(false);
        detach();
        while (!children.empty()) children.back()->detach();
        reinterpret_cast<GuestObject*>(object)->node = nullptr;
        atk_object_notify_state_change(object, ATK_STATE_DEFUNCT, true);
        g_clear_object(&object);
    }

    void replace(std::string& text, std::string next) {
        if (next == text) return;
        if (object && ATK_IS_TEXT(object)) {
            // Diff by Unicode characters, not UTF-8 bytes or Blink UTF-16 units.
            auto *a = text.c_str(), *b = next.c_str();
            auto *end_a = a + text.size(), *end_b = b + next.size();
            int pos = 0;
            while (*a && *b && g_utf8_get_char(a) == g_utf8_get_char(b)) {
                a = g_utf8_next_char(a);
                b = g_utf8_next_char(b);
                ++pos;
            }
            while (end_a > a && end_b > b &&
                   g_utf8_get_char(g_utf8_prev_char(end_a)) == g_utf8_get_char(g_utf8_prev_char(end_b))) {
                end_a = g_utf8_prev_char(end_a);
                end_b = g_utf8_prev_char(end_b);
            }
            int removed = g_utf8_strlen(a, end_a - a), added = g_utf8_strlen(b, end_b - b);
            if (removed) g_signal_emit_by_name(object, "text-changed::delete", pos, removed);
            text = std::move(next);
            if (added) g_signal_emit_by_name(object, "text-changed::insert", pos, added);
        } else {
            text = std::move(next);
        }
        if (object && &text == &name) g_object_notify(G_OBJECT(object), "accessible-name");
    }
};

static Node* node(void* obj) { return static_cast<GuestObject*>(obj)->node; }
static void guest_object_init(GuestObject*) {}
static void guest_text_init(GuestText*) {}
static void guest_text_class_init(GuestTextClass*) {}
static void guest_object_class_init(GuestObjectClass* c) {
    c->get_name = [](AtkObject* o) { return node(o) ? node(o)->name.c_str() : ""; };
    c->get_parent = [](AtkObject* o) {
        auto* n = node(o);
        return n && n->parent ? n->parent->object : nullptr;
    };
    c->get_index_in_parent = [](AtkObject* o) { return node(o) ? node(o)->index() : -1; };
    c->get_n_children = [](AtkObject* o) { return node(o) ? int(node(o)->children.size()) : 0; };
    c->ref_child = [](AtkObject* o, int i) -> AtkObject* {
        auto* n = node(o);
        if (!n || i < 0 || size_t(i) >= n->children.size()) return nullptr;
        return ATK_OBJECT(g_object_ref(n->children[i]->object));
    };
    c->ref_state_set = [](AtkObject* o) {
        auto* set = atk_state_set_new();
        auto* n = node(o);
        if (!n) {
            atk_state_set_add_state(set, ATK_STATE_DEFUNCT);
            return set;
        }
        for (auto s : {ATK_STATE_ENABLED, ATK_STATE_SENSITIVE, ATK_STATE_VISIBLE, ATK_STATE_SHOWING})
            atk_state_set_add_state(set, s);
        if (n->focusable) atk_state_set_add_state(set, ATK_STATE_FOCUSABLE);
        if (n->focused) atk_state_set_add_state(set, ATK_STATE_FOCUSED);
        if (n->editable) atk_state_set_add_state(set, ATK_STATE_EDITABLE);
        return set;
    };
}

static const char* content(AtkText* o) { return node(o) ? node(o)->text() : ""; }
static void text_interface(AtkTextIface* t) {
    t->get_character_count = [](AtkText* o) { return int(g_utf8_strlen(content(o), -1)); };
    t->get_character_at_offset = [](AtkText* o, int pos) -> gunichar {
        const char* text = content(o);
        if (pos < 0 || pos >= g_utf8_strlen(text, -1)) return 0;
        return g_utf8_get_char(g_utf8_offset_to_pointer(text, pos));
    };
    t->get_text = [](AtkText* o, int start, int end) {
        const char* text = content(o);
        int size = g_utf8_strlen(text, -1);
        start = std::clamp(start, 0, size);
        return g_utf8_substring(text, start, end == -1 ? size : std::clamp(end, start, size));
    };
    t->get_caret_offset = [](AtkText* o) { return node(o) ? node(o)->caret : -1; };
}

// CEF getters return one reference. Use borrowed UTF-16 literals for keys.
struct Release {
    template<class T> void operator()(T* v) const { v->base.release(&v->base); }
};
using List = std::unique_ptr<cef_list_value_t, Release>;
static std::string utf8(cef_string_userfree_t s) {
    if (!s) return {};
    cef_string_utf8_t out{};
    cef_string_to_utf8(s->str, s->length, &out);
    std::string result(out.str ? out.str : "", out.length);
    cef_string_utf8_clear(&out);
    cef_string_userfree_free(s);
    return result;
}
struct Key {
    cef_string_t key;
    template<size_t N> Key(const char16_t (&s)[N]) : key{const_cast<char16_t*>(s), N - 1, nullptr} {}
};
struct Dict {
    std::unique_ptr<cef_dictionary_value_t, Release> d;
    explicit Dict(cef_dictionary_value_t* data) : d(data) {}
    int number(Key k) const { return d->get_int(d.get(), &k.key); }
    std::string string(Key k) const { return utf8(d->get_string(d.get(), &k.key)); }
    Dict dict(Key k) const { return Dict(d->get_dictionary(d.get(), &k.key)); }
    List list(Key k) const { return List(d->get_list(d.get(), &k.key)); }
    template<class F> void each(Key k, F f) const {
        auto items = list(k);
        if (!items) return;
        for (size_t i = 0, n = items->get_size(items.get()); i < n; ++i)
            f(Dict(items->get_dictionary(items.get(), i)));
    }
};

static AtkRole role(const std::string& r) {
    if (r == "rootWebArea") return ATK_ROLE_DOCUMENT_WEB;
    if (r == "textField" || r == "searchBox") return ATK_ROLE_ENTRY;
    if (r == "staticText") return ATK_ROLE_STATIC;
    if (r == "labelText") return ATK_ROLE_LABEL;
    if (r == "button") return ATK_ROLE_BUTTON;
    if (r == "heading") return ATK_ROLE_HEADING;
    if (r == "header") return ATK_ROLE_HEADER;
    if (r == "footer") return ATK_ROLE_FOOTER;
    if (r == "link") return ATK_ROLE_LINK;
    if (r == "image") return ATK_ROLE_IMAGE;
    if (r == "paragraph") return ATK_ROLE_PARAGRAPH;
    if (r == "list") return ATK_ROLE_LIST;
    if (r == "listItem") return ATK_ROLE_LIST_ITEM;
    if (r == "checkBox") return ATK_ROLE_CHECK_BOX;
    if (r == "form") return ATK_ROLE_FORM;
    if (r == "section" || r == "sectionWithoutName") return ATK_ROLE_SECTION;
    return ATK_ROLE_GROUPING;
}

static void read_node(Node& n, const Dict& data) {
    auto id = data.string(u"role");
    auto type = role(id);
    n.focusable = n.editable = n.ignored = n.invisible = false;
    auto states = data.list(u"state");
    for (size_t i = 0, count = states->get_size(states.get()); i < count; ++i) {
        auto state = utf8(states->get_string(states.get(), i));
        if (state == "ignored") n.ignored = true;
        if (state == "invisible") n.invisible = true;
        if (state == "focusable") n.focusable = true;
        if (state == "editable") n.editable = true;
        if (state == "protected") type = ATK_ROLE_PASSWORD_TEXT;
    }
    if (type != n.role) n.discard();
    n.role = type;
    auto attrs = data.dict(u"attributes");
    n.replace(n.name, attrs.string(u"name"));
    if (type == ATK_ROLE_GROUPING && n.name.empty() && !n.focusable) n.ignored = true;
    if (n.field()) {
        n.replace(n.value, type == ATK_ROLE_PASSWORD_TEXT ? std::string{} : attrs.string(u"value"));
        int units = attrs.number(u"textSelEnd"), caret = 0;
        for (auto* p = n.value.c_str(); *p && units > 0; p = g_utf8_next_char(p)) {
            units -= g_utf8_get_char(p) > 0xffff ? 2 : 1;
            ++caret;
        }
        if (n.caret != caret) {
            n.caret = caret;
            if (n.object) g_signal_emit_by_name(n.object, "text-caret-moved", caret);
        }
    }
    n.ids.clear();
    if (auto children = data.list(u"child_ids")) {
        size_t count = children->get_size(children.get());
        n.ids.reserve(count);
        for (size_t i = 0; i < count; ++i) n.ids.push_back(children->get_int(children.get(), i));
    }
}

// CEF's multi-threaded UI loop does not drive the GLib default context.
// Queue references in order and confine the entire ATK tree to that loop.
static GMainLoop* loop;
static std::thread bridge;
static int opened;
static Node application;

template<class F> static void post(F fn) {
    g_idle_add_full(G_PRIORITY_DEFAULT, [](gpointer p) -> gboolean {
        (*static_cast<F*>(p))();
        return G_SOURCE_REMOVE;
    }, new F(std::move(fn)), [](gpointer p) { delete static_cast<F*>(p); });
}

static void run() {
    application.role = ATK_ROLE_APPLICATION;
    application.name = "cef-host";
    application.create();
    auto* util = static_cast<AtkUtilClass*>(g_type_class_ref(ATK_TYPE_UTIL));
    util->get_root = [] { return application.object; };
    util->get_toolkit_name = [] { return "CEF"; };
    util->get_toolkit_version = [] { return CEF_VERSION; };
    if (atk_bridge_adaptor_init(nullptr, nullptr) != 0) fputs("AT-SPI bridge unavailable\n", stderr);
    g_main_loop_run(loop);
    atk_bridge_adaptor_cleanup();
    application.discard();
    g_type_class_unref(util);
}

class Document {
    bool active = false, visible = true; // CEF UI thread only
    bool has_focus = false;
    int root = 0, focus_id = 0;
    std::string tree_id;
    std::unordered_map<int, Node> nodes;

    // Blink sends replacement node records, not snapshots. Follow the root
    // after each batch to retire removed subtrees, promoting ignored wrappers
    // and keeping native text fields atomic (no duplicate shadow-tree text).
    void visit(int id, Node* parent) {
        auto it = nodes.find(id);
        if (it == nodes.end() || it->second.reachable) return;
        auto& n = it->second;
        n.reachable = true;
        if (n.invisible) parent = nullptr;
        if (parent && !n.ignored) {
            n.exposed = true;
            n.next = 0;
            size_t i = parent == &application ? (n.parent ? n.index() : application.children.size()) : parent->next++;
            n.attach(*parent, i);
            n.focus(has_focus && focus_id == id);
            parent = n.field() || n.role == ATK_ROLE_STATIC || n.role == ATK_ROLE_BUTTON ? nullptr : &n;
        }
        for (int child : n.ids) visit(child, parent);
    }

    void project() {
        visit(root, &application);
        for (auto it = nodes.begin(); it != nodes.end();) {
            auto& n = it->second;
            if (!n.exposed) n.discard();
            if (!n.reachable) it = nodes.erase(it);
            else {
                n.reachable = n.exposed = false;
                ++it;
            }
        }
    }

    void clear() {
        for (auto& entry : nodes) entry.second.discard();
        nodes.clear();
        root = focus_id = 0;
    }

    void apply(const Dict& tree) {
        auto id = tree.string(u"ax_tree_id");
        if (tree_id != id) {
            clear();
            tree_id = std::move(id);
        }
        tree.each(u"updates", [this](const Dict& change) {
            if (int r = change.number(u"root_id")) root = r;
            if (auto info = change.dict(u"tree_data"); info.d) focus_id = info.number(u"focus_id");
            change.each(u"nodes", [this](const Dict& data) {
                read_node(nodes[data.number(u"id")], data);
            });
        });
        project();
    }

public:
    void open() {
        active = true;
        if (!opened++) {
            loop = g_main_loop_new(nullptr, false);
            bridge = std::thread(run);
        }
    }
    void update(cef_value_t* tree) {
        if (!active || !visible) return;
        tree->base.add_ref(&tree->base);
        post([this, tree] {
            apply(Dict(tree->get_dictionary(tree)));
            tree->base.release(&tree->base);
        });
    }
    void focus(bool on) {
        if (active && visible) post([this, on] {
            has_focus = on;
            auto it = nodes.find(focus_id);
            if (it != nodes.end() && it->second.object) it->second.focus(on);
        });
    }
    void show(bool on) {
        visible = on;
        if (!on) post([this] {
            has_focus = false;
            clear();
        });
    }
    void close() {
        if (!active) return;
        active = false;
        post([this] { clear(); });
        if (!--opened) {
            post([] { g_main_loop_quit(loop); });
            bridge.join();
            g_main_loop_unref(loop);
        }
    }
};
} // namespace ax
