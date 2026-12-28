#pragma once

#include <QAbstractScrollArea>
#include <QAccessibleWidget>
#include <QApplication>
#include <QClipboard>
#include <QJsonArray>
#include <QJsonObject>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QPaintEvent>
#include <QPainter>
#include <QScrollBar>
#include <algorithm>

// One read-only viewport. The keeper, not Qt font metrics or a second VT,
// determines grapheme boundaries, column counts, row wraps and colors.
class ShellGrid final : public QAbstractScrollArea {
    static constexpr int cw = 9, ch = 20, pad = 6;
    // GhosttyStyleFlags from the keeper. Blinking text is shown steadily.
    enum Flag { Bold = 1, Italic = 2, Faint = 4, Inverse = 16, Invisible = 32,
                Strike = 64, Overline = 128, Underline = 0x700 };
    struct Style {
        QColor fg, bg;
        int flags;
        Style(int ink, int paper, int bits, bool reverse)
            : fg(QColor::fromRgb(ink)), bg(QColor::fromRgb(paper)), flags(bits) {
            if (reverse != bool(flags & Inverse)) std::swap(fg, bg);
            if (flags & Faint) fg = QColor((fg.red() + bg.red()) / 2,
                                         (fg.green() + bg.green()) / 2,
                                         (fg.blue() + bg.blue()) / 2);
        }
        bool operator==(const Style &s) const { return fg == s.fg && bg == s.bg && flags == s.flags; }
    };
    struct Span {
        int start, end; // UTF-16 offsets; an erased background has start == end.
        QRect rect;
        Style style;
    };
    struct Frame {
        QString text;
        QVector<Span> spans;
        QColor paper{0x10, 0x15, 0x13};
        QRect cursor;
        QSize extent{0, 0};
        bool alternate = false;

        Frame() = default;
        explicit Frame(const QJsonObject &pane) {
            const auto g = pane["grid"].toObject();
            if (g.isEmpty()) return;
            const int cols = g["cols"].toInt(), rows = g["rows"].toInt();
            const bool reverse = g["reverse"].toBool();
            alternate = g["alternate"].toBool();
            const Style normal(g["fg"].toInt(), g["bg"].toInt(), 0, reverse);
            paper = normal.bg;
            if (g["cursor"].toBool()) cursor = box(g["x"].toInt(), g["y"].toInt());
            const auto wraps = g["wraps"].toArray(), clusters = g["clusters"].toArray(),
                       styles = g["styles"].toArray();
            int wi = 0, ci = 0, si = 0;
            auto cluster = clusters.at(ci).toArray(), run = styles.at(si).toArray();
            Style style = normal;
            const QString physical = pane["text"].toString();
            int last = physical.size();
            while (last && physical[last - 1] == '\n') --last;
            text.reserve(last);
            spans.reserve(last);
            int index = 0;
            for (int y = 0; y < rows; ++y) {
                const int base = y * cols;
                const int eol = physical.indexOf('\n', index);
                if (eol < 0) break;
                const int wrap = wraps.at(wi).toInt() - base;
                const bool soft = wrap > 0 && wrap <= cols;
                if (soft) ++wi;
                bool newline = !soft && eol < last;
                // A hard break after a full row owns a virtual extra column.
                // Soft breaks contribute only real cells (not spacer heads).
                for (int x = 0; x < cols || newline;) {
                    const int pos = base + x;
                    if (!run.isEmpty() && pos == run.at(0).toInt() && x < cols)
                        style = Style(run.at(2).toInt(), run.at(3).toInt(), run.at(4).toInt(), reverse);
                    const int start = text.size();
                    int width = 1;
                    if (index < eol) {
                        int units = 1;
                        if (!cluster.isEmpty() && pos == cluster.at(0).toInt()) {
                            width = cluster.at(1).toInt();
                            units = cluster.at(2).toInt();
                            cluster = clusters.at(++ci).toArray();
                        }
                        text.append(physical.constData() + index, units);
                        index += units;
                    } else if (soft && x < wrap) {
                        text += u' '; // the plain capture trims trailing spaces
                    } else if (newline) {
                        text += u'\n';
                        newline = false;
                    } else if (run.isEmpty() || pos < run.at(0).toInt()) {
                        if (run.isEmpty() || run.at(0).toInt() >= base + cols) break;
                        x = run.at(0).toInt() - base;
                        continue;
                    }
                    spans.append({start, int(text.size()), box(x, y, width), style});
                    if (!run.isEmpty() && pos + width == run.at(0).toInt() + run.at(1).toInt() && x < cols) {
                        run = styles.at(++si).toArray();
                        style = normal;
                    }
                    x += width;
                }
                index = eol + 1;
            }
            extent = QSize(cursor.right() + 1, cursor.bottom() + 1);
            for (const auto &s : std::as_const(spans))
                extent = extent.expandedTo(QSize(s.rect.right() + 1, s.rect.bottom() + 1));
            extent += QSize(pad, pad);
        }
        static QRect box(int x, int y, int width = 1) {
            return {pad + x * cw, pad + y * ch, cw * width, ch};
        }
        const Span *at(int offset) const {
            if (offset < 0 || offset >= text.size()) return nullptr;
            auto it = std::upper_bound(spans.cbegin(), spans.cend(), offset,
                                       [](int n, const Span &s) { return n < s.end; });
            return &*it;
        }
        const Span *hit(QPoint point) const {
            auto it = std::lower_bound(spans.cbegin(), spans.cend(), point,
                [](const Span &s, QPoint p) {
                    return s.rect.bottom() < p.y() || (s.rect.top() <= p.y() && s.rect.right() < p.x());
                });
            return it != spans.cend() && it->start < it->end && it->rect.contains(point) ? &*it : nullptr;
        }
    } frame;
    QJsonObject source;
    QFont normal;
    int lo = 0, hi = 0, anchor = -1;

    QPoint scroll() const { return {horizontalScrollBar()->value(), verticalScrollBar()->value()}; }
    void reveal(QRect rect) {
        if (rect.isEmpty()) return;
        auto show = [](QScrollBar *bar, int first, int last) {
            // Returning from a long line should reveal the entire prompt, not
            // leave its first cells just outside the left edge.
            if (last + pad < bar->pageStep()) bar->setValue(0);
            else if (first - pad < bar->value()) bar->setValue(first - pad);
            else if (last + pad >= bar->value() + bar->pageStep())
                bar->setValue(last + pad + 1 - bar->pageStep());
        };
        show(horizontalScrollBar(), rect.left(), rect.right());
        show(verticalScrollBar(), rect.top(), rect.bottom());
    }
    void layoutGrid() {
        const QSize page = viewport()->size();
        horizontalScrollBar()->setPageStep(page.width());
        verticalScrollBar()->setPageStep(page.height());
        horizontalScrollBar()->setRange(0, qMax(0, frame.extent.width() - page.width()));
        verticalScrollBar()->setRange(0, qMax(0, frame.extent.height() - page.height()));
    }
    void resizeEvent(QResizeEvent *e) override {
        QAbstractScrollArea::resizeEvent(e);
        layoutGrid();
        reveal(frame.cursor);
    }
    void scrollContentsBy(int, int) override { viewport()->update(); }
    void paintEvent(QPaintEvent *event) override {
        QPainter p(viewport());
        p.fillRect(event->rect(), frame.paper);
        const QPoint pos = scroll();
        p.translate(-pos);
        const QRegion dirty = event->region().translated(pos);
        int fontFlags = -1;
        for (const auto &s : std::as_const(frame.spans)) {
            if (!dirty.intersects(s.rect)) continue;
            const bool selected = s.start < s.end && lo <= s.start && s.start < hi;
            if (selected || s.style.bg != frame.paper)
                p.fillRect(s.rect, selected ? QColor(0x99, 0xd9, 0xfc) : s.style.bg);
            const int flags = s.style.flags;
            if (s.start == s.end || frame.text[s.start] == '\n' || (flags & Invisible)) continue;
            const int face = flags & (Bold | Italic | Strike | Overline);
            if (face != fontFlags) {
                QFont font = normal;
                font.setBold(flags & Bold);
                font.setItalic(flags & Italic);
                font.setStrikeOut(flags & Strike);
                font.setOverline(flags & Overline);
                p.setFont(font);
                fontFlags = face;
            }
            p.setPen(selected ? QColor(0x10, 0x15, 0x13) : s.style.fg);
            p.drawText(s.rect, Qt::AlignCenter | Qt::TextSingleLine,
                       QString::fromRawData(frame.text.constData() + s.start, s.end - s.start));
            if (flags & Underline) p.fillRect(s.rect.adjusted(0, ch - 3, 0, -2), p.pen().color());
        }
        if (!frame.cursor.isEmpty())
            p.fillRect(frame.cursor.adjusted(0, ch - 3, 0, -1), QColor(0x47, 0xe7, 0x8e));
    }
    void select(int start, int end) {
        if (start < 0 || end < start || end > frame.text.size()) return;
        // Raw accessibility offsets are UTF-16 units. Copy and selection always
        // cover complete keeper clusters, including low surrogates and accents.
        const auto *first = frame.at(start);
        const int left = first ? first->start : start;
        const int right = start == end ? left : frame.at(end - 1)->end;
        if (lo == left && hi == right) return;
        QRegion dirty;
        for (const auto &s : std::as_const(frame.spans)) {
            if (s.start < s.end && ((lo <= s.start && s.start < hi) != (left <= s.start && s.start < right)))
                dirty |= s.rect;
        }
        lo = left;
        hi = right;
        viewport()->update(dirty.translated(-scroll()));
        QAccessibleTextSelectionEvent event(this, lo, hi);
        QAccessible::updateAccessibility(&event);
    }
    void mousePressEvent(QMouseEvent *e) override {
        if (e->button() != Qt::LeftButton) return;
        const auto *s = frame.hit(e->pos() + scroll());
        anchor = s ? s->start : -1;
        select(qMax(0, anchor), qMax(0, anchor));
    }
    void drag(QPoint point) {
        const auto *a = frame.at(anchor), *b = frame.hit(point + scroll());
        if (a && b) select(qMin(a->start, b->start), qMax(a->end, b->end));
    }
    void mouseMoveEvent(QMouseEvent *e) override { if (anchor >= 0) drag(e->pos()); }
    void mouseReleaseEvent(QMouseEvent *e) override { drag(e->pos()); anchor = -1; }
    void keyPressEvent(QKeyEvent *e) override {
        if (e->matches(QKeySequence::Copy) && hi > lo)
            QApplication::clipboard()->setText(frame.text.mid(lo, hi - lo));
        else if (e->matches(QKeySequence::SelectAll)) select(0, frame.text.size());
        else if (e->key() == Qt::Key_End) reveal(frame.cursor);
        else QAbstractScrollArea::keyPressEvent(e);
    }

    class Reader final : public QAccessibleWidget, public QAccessibleTextInterface {
        ShellGrid &view;
    public:
        explicit Reader(ShellGrid *w) : QAccessibleWidget(w, QAccessible::StaticText), view(*w) {}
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
        void setCursorPosition(int pos) override { view.select(pos, pos); }
        int characterCount() const override { return view.frame.text.size(); }
        QString text(int a, int b) const override {
            if (b == -1) b = characterCount();
            if (a < 0 || b < a || b > characterCount()) return {};
            return view.frame.text.mid(a, b - a);
        }
        QRect characterRect(int offset) const override {
            auto *s = view.frame.at(offset);
            return s ? s->rect.translated(view.viewport()->mapToGlobal(-view.scroll())) : QRect{};
        }
        int offsetAtPoint(const QPoint &p) const override {
            const auto pos = view.viewport()->mapFromGlobal(p);
            if (!view.viewport()->rect().contains(pos)) return -1;
            auto *s = view.frame.hit(pos + view.scroll());
            return s ? s->start : -1;
        }
        void scrollToSubstring(int a, int b) override {
            auto *start = view.frame.at(a), *end = view.frame.at(qMax(a, b - 1));
            if (start && end) view.reveal(start->rect | end->rect);
        }
        QString attributes(int offset, int *a, int *b) const override {
            auto *s = view.frame.at(offset);
            if (!s) { *a = *b = -1; return {}; }
            *a = s->start;
            *b = s->end;
            return QString("color:%1;background-color:%2;font-weight:%3;text-underline-style:%4;font-style:%5;")
                .arg(s->style.fg.name(), s->style.bg.name(), s->style.flags & Bold ? "bold" : "normal",
                     s->style.flags & Underline ? "solid" : "none", s->style.flags & Italic ? "italic" : "normal");
        }
    };
public:
    ShellGrid() {
        QAccessible::registerAccessibleInterface(new Reader(this));
        setAccessibleName("Shell output");
        setFrameShape(QFrame::NoFrame);
        setFocusPolicy(Qt::StrongFocus);
        viewport()->setAttribute(Qt::WA_OpaquePaintEvent);
        viewport()->setCursor(Qt::IBeamCursor);
        normal.setFamilies({"Noto Sans Mono", "Noto Sans Math", "Noto Sans Mono CJK KR", "monospace"});
        normal.setPixelSize(14);
        horizontalScrollBar()->setSingleStep(cw);
        verticalScrollBar()->setSingleStep(ch);
    }
    void display(const QJsonObject &pane) {
        if (source == pane) return;
        source = pane;
        Frame next(pane);
        const bool replaced = frame.text != next.text || frame.alternate != next.alternate;
        const bool follow = replaced || frame.cursor != next.cursor;
        QRegion dirty;
        if (replaced || frame.paper != next.paper || frame.spans.size() != next.spans.size()) {
            dirty = viewport()->rect().translated(scroll());
        } else {
            for (int i = 0; i < frame.spans.size(); ++i) {
                const auto &a = frame.spans.at(i), &b = next.spans.at(i);
                if (a.start != b.start || a.end != b.end || a.rect != b.rect || !(a.style == b.style))
                    dirty |= a.rect | b.rect;
            }
        }
        if (frame.cursor != next.cursor) dirty |= frame.cursor | next.cursor;
        if (replaced) {
            anchor = -1;
            select(0, 0);
        }
        const QString previous = frame.text;
        frame = std::move(next);
        layoutGrid();
        if (follow) reveal(frame.cursor);
        if (!dirty.isEmpty()) viewport()->update(dirty.translated(-scroll()));
        if (replaced) {
            QAccessibleTextUpdateEvent event(this, 0, previous, frame.text);
            QAccessible::updateAccessibility(&event);
        } else if (!dirty.isEmpty()) {
            QAccessibleEvent event(this, QAccessible::TextAttributeChanged);
            QAccessible::updateAccessibility(&event);
        }
    }
};
