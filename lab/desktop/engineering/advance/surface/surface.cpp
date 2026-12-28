// A fixed, visible VT viewport: one QWidget, one vector of positioned clusters.
#include <ghostty/vt.h>
#include <QAccessibleWidget>
#include <QApplication>
#include <QClipboard>
#include <QJsonDocument>
#include <QJsonObject>
#include <QKeyEvent>
#include <QPaintEvent>
#include <QPainter>
#include <QScreen>
#include <QTest>
#include <algorithm>

extern "C" GhosttyTerminal vt_open(uint16_t, uint16_t, size_t);
extern "C" bool vt_state(GhosttyTerminal, uint16_t *, uint16_t *, size_t *);

namespace {
constexpr int cols = 58, rows = 10, cw = 12, ch = 28, pad = 20;
const QColor paper("#101619"), ink("#e6efef"), selectionBg("#99d9fc");

void require(bool ok, const char *check) {
    if (!ok) qFatal("surface: %s", check);
}
#define VT(call) require((call) == GHOSTTY_SUCCESS, #call)

QRect box(int x, int y, int cells = 1) {
    return {pad + x * cw, pad + y * ch, cells * cw, ch};
}

QColor rgb(GhosttyStyleColor value, QColor fallback) {
    if (value.tag == GHOSTTY_STYLE_COLOR_NONE) return fallback;
    require(value.tag == GHOSTTY_STYLE_COLOR_RGB, "fixture requires explicit RGB");
    const auto c = value.value.rgb;
    return {c.r, c.g, c.b};
}

struct Span {
    int start, end;
    QRect rect;
    QColor fg, bg;
    bool bold, underline;
    bool operator==(const Span &) const = default;
};

struct Frame {
    QString text;
    QVector<Span> spans;
    bool alternate;

    explicit Frame(GhosttyTerminal term) {
        uint16_t cx, cy;
        size_t history;
        alternate = vt_state(term, &cx, &cy, &history);
        for (uint16_t y = 0; y < rows; ++y) {
            int column = 0;
            for (uint16_t x = 0; x < cols; ++x) {
                GhosttyPoint point{};
                point.tag = GHOSTTY_POINT_TAG_ACTIVE;
                point.value.coordinate = {x, y};
                GhosttyGridRef ref{};
                VT(ghostty_terminal_grid_ref(term, point, &ref));
                GhosttyCell cell;
                GhosttyCellWide wide;
                VT(ghostty_grid_ref_cell(&ref, &cell));
                VT(ghostty_cell_get(cell, GHOSTTY_CELL_DATA_WIDE, &wide));
                if (wide == GHOSTTY_CELL_WIDE_SPACER_TAIL) continue;
                require(wide != GHOSTTY_CELL_WIDE_SPACER_HEAD, "no soft wraps in fixture");
                uint32_t codepoints[64];
                size_t count;
                VT(ghostty_grid_ref_graphemes(&ref, codepoints, 64, &count));
                if (!count) continue;
                while (column < x) {
                    text += u' ';
                    record(box(column++, y), {});
                }
                GhosttyStyle style;
                VT(ghostty_grid_ref_style(&ref, &style));
                const int width = wide == GHOSTTY_CELL_WIDE_WIDE ? 2 : 1;
                for (size_t i = 0; i < count; ++i) text += QChar::fromUcs4(codepoints[i]);
                record(box(x, y, width), style);
                column = x + width;
            }
            // No trailing padding in copied text. A hard break owns the next blank cell.
            if (y + 1 < rows) {
                require(column < cols, "fixture needs room for newline");
                text += u'\n';
                record(box(column, y), {});
            }
        }
    }

    void record(QRect rect, const GhosttyStyle &style) {
        const int start = spans.isEmpty() ? 0 : spans.back().end;
        spans.append({start, int(text.size()), rect, rgb(style.fg_color, ink),
                      rgb(style.bg_color, paper), bool(style.flags & GHOSTTY_STYLE_FLAG_BOLD),
                      bool(GHOSTTY_STYLE_UNDERLINE(style))});
    }

    const Span *at(int offset) const {
        if (offset < 0 || offset >= text.size()) return nullptr;
        auto it = std::lower_bound(spans.cbegin(), spans.cend(), offset,
                                   [](const Span &s, int n) { return s.end <= n; });
        return &*it;
    }
    const Span *hit(QPoint point) const {
        for (const Span &s : spans) if (s.rect.contains(point)) return &s;
        return nullptr;
    }
};

class Surface final : public QWidget {
    GhosttyTerminal term = vt_open(cols, rows, 0);
    int anchor = -1;
    QFont normal{"Noto Sans Mono"};

    void paintEvent(QPaintEvent *event) override {
        painted |= event->region();
        QPainter p(this);
        p.fillRect(event->rect(), paper);
        for (const Span &s : std::as_const(frame.spans)) {
            if (!event->region().intersects(s.rect)) continue;
            bool selected = lo <= s.start && s.start < hi;
            p.fillRect(s.rect, selected ? selectionBg : s.bg);
            if (frame.text[s.start] == '\n') continue;
            QFont font = normal;
            font.setBold(s.bold);
            p.setFont(font);
            p.setPen(selected ? paper : s.fg);
            p.drawText(s.rect, Qt::AlignCenter, frame.text.mid(s.start, s.end - s.start));
            if (s.underline) p.fillRect(s.rect.adjusted(0, ch - 4, 0, -3), p.pen().color());
        }
    }
    void mousePressEvent(QMouseEvent *e) override {
        const auto *s = frame.hit(e->pos());
        anchor = e->button() == Qt::LeftButton && s ? s->start : -1;
        select(std::max(0, anchor), std::max(0, anchor));
    }
    void drag(QPoint pos) {
        auto *a = frame.at(anchor), *b = frame.hit(pos);
        if (a && b) select(std::min(a->start, b->start), std::max(a->end, b->end));
    }
    void mouseMoveEvent(QMouseEvent *e) override { drag(e->pos()); }
    void mouseReleaseEvent(QMouseEvent *e) override { drag(e->pos()); anchor = -1; }
    void keyPressEvent(QKeyEvent *e) override {
        if (e->matches(QKeySequence::Copy) && hi > lo)
            QApplication::clipboard()->setText(frame.text.mid(lo, hi - lo));
        else QWidget::keyPressEvent(e);
    }

public:
    Frame frame{term};
    int lo = 0, hi = 0;
    QRegion painted;
    Surface() {
        normal.setFamilies({"Noto Sans Mono", "Noto Sans Math", "Noto Sans Mono CJK KR"});
        normal.setPixelSize(18);
        setFixedSize(cols * cw + 2 * pad, rows * ch + 2 * pad);
        setAttribute(Qt::WA_OpaquePaintEvent);
        setFocusPolicy(Qt::StrongFocus);
        setAccessibleName("Terminal viewport");
    }
    ~Surface() override { ghostty_terminal_free(term); }

    void select(int start, int end) {
        if (start < 0 || end < start || end > frame.text.size()) return;
        // A partial UTF-16 range expands to the cluster; collapse snaps left.
        int left = start < frame.text.size() ? frame.at(start)->start : start;
        int right = start == end ? left : frame.at(end - 1)->end;
        if (lo == left && hi == right) return;
        QRegion dirty;
        for (const Span &s : std::as_const(frame.spans)) {
            if ((lo <= s.start && s.start < hi) != (left <= s.start && s.start < right))
                dirty |= s.rect;
        }
        lo = left;
        hi = right;
        if (!dirty.isEmpty()) update(dirty);
        QAccessibleTextSelectionEvent event(this, lo, hi);
        QAccessible::updateAccessibility(&event);
    }

    void feed(const QByteArray &bytes) {
        ghostty_terminal_vt_write(term, reinterpret_cast<const uint8_t *>(bytes.constData()), bytes.size());
        Frame next(term);
        if (frame.text != next.text || frame.alternate != next.alternate ||
            frame.spans.size() != next.spans.size()) {
            anchor = -1;
            select(0, 0);
            QAccessibleTextUpdateEvent event(this, 0, frame.text, next.text);
            frame = std::move(next);
            update();
            QAccessible::updateAccessibility(&event);
            return;
        }
        QRegion dirty;
        for (int i = 0; i < frame.spans.size(); ++i) {
            const auto &before = frame.spans[i], &after = next.spans[i];
            if (before != after) dirty |= before.rect | after.rect;
        }
        if (!dirty.isEmpty()) {
            frame = std::move(next);
            update(dirty);
            QAccessibleEvent event(this, QAccessible::TextAttributeChanged);
            QAccessible::updateAccessibility(&event);
        }
    }
};

class Reader final : public QAccessibleWidget, public QAccessibleTextInterface {
    Surface &view;
public:
    explicit Reader(Surface *w) : QAccessibleWidget(w, QAccessible::StaticText), view(*w) {}
    void *interface_cast(QAccessible::InterfaceType t) override {
        if (t == QAccessible::TextInterface) return static_cast<QAccessibleTextInterface *>(this);
        return QAccessibleWidget::interface_cast(t);
    }
    QAccessible::State state() const override {
        auto s = QAccessibleWidget::state();
        s.selectableText = s.readOnly = s.multiLine = true;
        return s;
    }
    QString text(QAccessible::Text t) const override {
        return t == QAccessible::Value ? view.frame.text : QAccessibleWidget::text(t);
    }
    int selectionCount() const override { return view.lo < view.hi; }
    void selection(int index, int *a, int *b) const override {
        *a = *b = -1;
        if (!index && selectionCount()) { *a = view.lo; *b = view.hi; }
    }
    void addSelection(int a, int b) override { view.select(a, b); }
    void setSelection(int i, int a, int b) override { if (!i) view.select(a, b); }
    void removeSelection(int i) override { if (!i) view.select(view.hi, view.hi); }
    int cursorPosition() const override { return view.hi; }
    void setCursorPosition(int position) override { view.select(position, position); }
    int characterCount() const override { return view.frame.text.size(); }
    QString text(int a, int b) const override {
        if (b == -1) b = characterCount();
        if (a < 0 || b < a || b > characterCount()) return {};
        return view.frame.text.mid(a, b - a);
    }
    QRect characterRect(int offset) const override {
        auto *s = view.frame.at(offset);
        return s ? s->rect.translated(view.mapToGlobal(QPoint{})) : QRect{};
    }
    int offsetAtPoint(const QPoint &p) const override {
        auto *s = view.frame.hit(view.mapFromGlobal(p));
        return s ? s->start : -1;
    }
    void scrollToSubstring(int, int) override { /* The entire viewport is always visible. */ }
    QString attributes(int offset, int *a, int *b) const override {
        auto *s = view.frame.at(offset);
        if (!s) { *a = *b = -1; return {}; }
        *a = s->start;
        *b = s->end;
        return QString("color:%1;background-color:%2;font-weight:%3;text-underline-style:%4;")
            .arg(s->fg.name(), s->bg.name(), s->bold ? "bold" : "normal", s->underline ? "solid" : "none");
    }
};

const QByteArray primary =
    "\033[1;38;2;103;231;179m  gentrix\033[0m  /  cell inspector               \033[38;2;140;163;170mPRIMARY\033[0m\r\n"
    "\r\n"
    "  $ inspect --sample 07\r\n"
    "\r\n"
    "  \033[38;2;140;163;170msource    \033[0mCafé / 𝕏\r\n"
    "  \033[38;2;140;163;170mroute     \033[0m界 / \033[4;38;2;103;231;179mdelta\033[0m\r\n"
    "  \033[38;2;140;163;170mcodec     \033[0mUTF-8\r\n"
    "\r\n"
    "  CHECK    \033[1;38;2;16;22;25;48;2;255;193;99m PASS \033[0m   3 clusters  /  4 cells\r\n"
    "  \033[38;2;103;231;179m$\033[0m";
const QByteArray recolor = "\033[9;12H\033[1;38;2;16;22;25;48;2;103;231;179m PASS \033[0m";
const QByteArray alternate =
    "\033[?1049h\033[2J\033[H\033[1;38;2;255;193;99m  gentrix\033[0m  /  cell inspector               \033[38;2;140;163;170mALTERNATE\033[0m\r\n"
    "\r\n  $ inspect --detail 07\r\n\r\n"
    "  \033[4;38;2;255;193;99mcluster\033[0m    UTF-16    cells\r\n"
    "  é             2        1\r\n  𝕏             2        1\r\n  界            1        2\r\n\r\n"
    "  \033[38;2;140;163;170mq  return to primary\033[0m";

QImage capture(Surface &w, const char *path = nullptr) {
    QApplication::processEvents();
    QApplication::sync();
    QPoint p = w.mapToGlobal(QPoint{});
    auto img = w.screen()->grabWindow(0, p.x(), p.y(), w.width(), w.height()).toImage();
    require(img.size() == w.size(), "root window crop");
    if (path) require(img.save(path), "save capture");
    return img;
}

int diff(const QImage &a, const QImage &b, const QRegion &allowed) {
    int changed = 0;
    for (int y = 0; y < a.height(); ++y) for (int x = 0; x < a.width(); ++x) {
        if (a.pixel(x, y) == b.pixel(x, y)) continue;
        require(allowed.contains(QPoint(x, y)), "changed pixel outside expected cells");
        ++changed;
    }
    require(changed > 0, "expected a visible change");
    return changed;
}

QJsonObject run(Surface &w) {
    w.feed(primary);
    w.show();
    require(QTest::qWaitForWindowExposed(&w, 2000), "window exposure");
    auto *iface = QAccessible::queryAccessibleInterface(&w);
    require(iface && iface->childCount() == 0 && iface->state().selectableText &&
            iface->state().readOnly, "one selectable read-only widget");
    auto *api = iface->textInterface();
    require(api, "QAccessibleTextInterface");
    const QString plain = api->text(0, api->characterCount());
    const QString wanted = "é / 𝕏\n  route     界";
    const int start = plain.indexOf(wanted), end = start + wanted.size();
    const int math = plain.indexOf("𝕏"), badge = plain.indexOf("PASS");
    require(start > 0 && math > 0 && badge > 0 && plain == iface->text(QAccessible::Value), "primary text");
    const QPoint origin = w.mapToGlobal(QPoint{});
    auto geometry = [&](int pos, int units, QRect local) {
        auto global = local.translated(origin);
        for (int i = 0; i < units; ++i) require(api->characterRect(pos + i) == global, "cluster geometry");
        for (int i = 0; i < local.width(); i += cw)
            require(api->offsetAtPoint(global.topLeft() + QPoint(i + cw/2, ch/2)) == pos, "cell hit test");
        return QJsonObject{{"offset", pos}, {"units", units}, {"pixels", api->characterRect(pos).width()}};
    };
    QJsonObject clusters{{"combining", geometry(start, 2, box(15, 4))},
                         {"supplementary", geometry(math, 2, box(19, 4))},
                         {"wide", geometry(end - 1, 1, box(12, 5, 2))}};
    // Contrast raw UTF-16 slicing with selection, which expands partial clusters.
    auto mark = api->text(start + 1, start + 2), half = api->text(math + 1, math + 2);
    bool markOnly = mark == QChar(0x0301);
    bool halfOnly = half.size() == 1 && half.at(0).isLowSurrogate();
    require(api->offsetAtPoint(origin) == -1, "padding hit");
    auto readRange = [&](int left, int right, const QString &expected) {
        int a, b;
        api->selection(0, &a, &b);
        require(api->selectionCount() == 1 && a == left && b == right && api->text(a, b) == expected,
                "selection round trip");
        QApplication::clipboard()->clear();
        QTest::keyClick(&w, Qt::Key_C, Qt::ControlModifier);
        require(QApplication::clipboard()->text() == expected, "clipboard readback");
    };
    const auto base = capture(w);
    QTest::mousePress(&w, Qt::LeftButton, {}, box(13, 5).center());
    QTest::mouseMove(&w, box(15, 4).center());
    QTest::mouseRelease(&w, Qt::LeftButton, {}, box(15, 4).center());
    readRange(start, end, wanted);
    auto selected = capture(w, "selected.png");
    const QRegion selection = QRegion(box(15, 4, 6)) | box(0, 5, 14);
    int selectedPixels = diff(base, selected, selection);
    require(selected.pixelColor(box(13, 5).topLeft()) == selectionBg, "wide tail selected");
    api->removeSelection(0);
    require(!api->selectionCount() && capture(w) == base, "unselect restores pixels");
    api->addSelection(math + 1, math + 2);
    readRange(math, math + 2, "𝕏");
    api->setSelection(0, math, math + 1);
    readRange(math, math + 2, "𝕏");
    api->setSelection(0, start + 1, end);
    readRange(start, end, wanted);
    require(capture(w) == selected, "drag and API paint identically");
    auto badgeColor = [&](const QImage &image, const char *expected) {
        int a, b;
        auto style = api->attributes(badge, &a, &b);
        auto color = image.pixelColor(box(12, 8).topLeft()).name();
        require(color == expected && style.contains("background-color:" + color + ";") &&
                style.contains("font-weight:bold;") && a == badge && b == badge + 1, "VT / accessible / pixel RGB");
        return color;
    };
    QString oldColor = badgeColor(selected, "#ffc163");
    w.painted = {};
    w.feed(recolor);
    auto updated = capture(w, "updated.png");
    const QRect strip = box(11, 8, 6);
    require(w.painted == QRegion(strip), "six-cell Qt paint region");
    int changed = diff(selected, updated, strip);
    QString newColor = badgeColor(updated, "#67e7b3");
    require(api->text(0, -1) == plain, "style-only write preserves text");
    readRange(start, end, wanted);
    w.painted = {};
    w.feed(recolor);
    require(capture(w) == updated && w.painted.isEmpty(), "identical style rewrite is idle");
    auto idle = w.painted.boundingRect().size();
    w.feed(alternate);
    QString other = api->text(0, -1);
    int altStart = other.indexOf("cluster");
    require(w.frame.alternate && !api->selectionCount() && altStart > 0 && !other.contains("route"), "alternate isolation");
    api->addSelection(altStart, altStart + 7);
    readRange(altStart, altStart + 7, "cluster");
    auto alt = capture(w, "alternate.png");
    require(alt.pixelColor(box(2, 4).topLeft()) == selectionBg, "alternate selection visible");
    w.feed("\033[?1049l");
    require(!w.frame.alternate && !api->selectionCount() && api->text(0, -1) == plain, "primary restored");
    require(diff(base, capture(w), strip) == changed, "restore with updated badge only");
    api->addSelection(start, end);
    bool identical = capture(w) == updated;
    require(identical, "restored primary has identical pixels on reselection");
    return {{"qt", qVersion()}, {"ghostty_headers", GHOSTTY_VT_VERSION}, {"platform", QApplication::platformName()},
            {"width", w.width()}, {"height", w.height()}, {"primary_units", plain.size()}, {"alternate_units", other.size()},
            {"start", start}, {"end", end}, {"clusters", clusters}, {"copied", wanted}, {"selection_pixels", selectedPixels},
            {"raw_mark_only", markOnly}, {"raw_low_surrogate_only", halfOnly},
            {"before", oldColor}, {"after", newColor}, {"paint_area", strip.width() * strip.height()},
            {"changed_pixels", changed}, {"identical_write_area", idle.width() * idle.height()},
            {"alternate_copied", other.mid(altStart, 7)}, {"restored_reselection_equal", identical}};
}
} // namespace

int main(int argc, char **argv) {
    QApplication app(argc, argv);
    QAccessible::installFactory([](const QString &, QObject *obj) -> QAccessibleInterface * {
        if (auto *surface = dynamic_cast<Surface *>(obj)) return new Reader(surface);
        return nullptr;
    });
    Surface surface;
    auto json = QJsonDocument(run(surface)).toJson();
    return fwrite(json.constData(), 1, json.size(), stdout) != size_t(json.size());
}
