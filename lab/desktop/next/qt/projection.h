// Lab-only adapter: inherit Quick's focus, actions and parent traversal. Qt's
// private Quick ABI must match the installed toolkit, including minor version.
#include <QtQuick/private/qaccessiblequickitem_p.h>

inline void TerminalInput::project(const QString &grid, int row, int column) {
    // The owner trims trailing blank cells. Restore the cursor cell if it falls
    // beyond the last glyph. Interior wide-character padding is already present.
    int start = 0;
    for (int i = 0; i < row; ++i)
        start = grid.indexOf('\n', start) + 1;
    int end = grid.indexOf('\n', start);
    if (end < 0)
        end = grid.size();
    const int oldCaret = caret;
    caret = start + column;
    QString old = std::move(contents);
    contents = grid;
    if (caret >= end)
        contents.insert(end, QString(caret - end + 1, ' '));
    if (!hasActiveFocus() || !QAccessible::isActive())
        return;
    if (old != contents) {
        // Notify only the changed span; a full replacement reads the status bar
        // on every key. The underlying PTY alone is allowed to move the caret.
        int prefix = 0, suffix = 0;
        const int n = qMin(old.size(), contents.size());
        while (prefix < n && old[prefix] == contents[prefix])
            ++prefix;
        while (suffix < n - prefix && old[old.size() - 1 - suffix] == contents[contents.size() - 1 - suffix])
            ++suffix;
        QAccessibleTextUpdateEvent change(this, prefix, old.mid(prefix, old.size() - prefix - suffix),
                                           contents.mid(prefix, contents.size() - prefix - suffix));
        change.setCursorPosition(caret);
        QAccessible::updateAccessibility(&change);
    }
    if (caret != oldCaret) {
        QAccessibleTextCursorEvent moved(this, caret);
        QAccessible::updateAccessibility(&moved);
    }
}

class TerminalView final : public QAccessibleQuickItem {
    const TerminalInput *pane() const { return static_cast<TerminalInput *>(item()); }
    const QString &grid() const { return pane()->contents; }
    int lineStart(int pos) const { return pos > 0 ? grid().lastIndexOf('\n', pos - 1) + 1 : 0; }
    int lineEnd(int pos) const {
        const int end = grid().indexOf('\n', pos);
        return end < 0 ? characterCount() : end + 1;
    }
    QString line(int pos, int delta, int *start, int *end) const {
        if (pos == -2)
            pos = cursorPosition();
        else if (pos == -1)
            pos = characterCount();
        if (pos >= 0 && pos <= characterCount()) {
            if (delta < 0)
                pos = lineStart(pos) - 1;
            if (delta > 0)
                pos = lineEnd(pos);
            if (pos >= 0 && pos < characterCount()) {
                *start = lineStart(pos);
                *end = lineEnd(pos);
                return text(*start, *end);
            }
        }
        *start = *end = -1;
        return {};
    }

public:
    using QAccessibleQuickItem::QAccessibleQuickItem;
    QAccessible::Role role() const override { return QAccessible::Terminal; }
    QAccessible::State state() const override {
        auto state = QAccessibleQuickItem::state();
        state.multiLine = state.focusable = true;
        state.focused = item()->hasActiveFocus();
        return state;
    }
    void *interface_cast(QAccessible::InterfaceType t) override {
        if (t == QAccessible::TextInterface)
            return static_cast<QAccessibleTextInterface *>(this);
        return QAccessibleQuickItem::interface_cast(t);
    }
    QString text(QAccessible::Text type) const override {
        return type == QAccessible::Value ? grid() : QAccessibleQuickItem::text(type);
    }
    int characterCount() const override { return grid().size(); }
    int cursorPosition() const override { return pane()->caret; }
    QString text(int start, int end) const override {
        return grid().mid(start, end < 0 ? -1 : end - start);
    }
    QString textAtOffset(int pos, QAccessible::TextBoundaryType type, int *start, int *end) const override {
        return type == QAccessible::LineBoundary ? line(pos, 0, start, end)
            : QAccessibleTextInterface::textAtOffset(pos, type, start, end);
    }
    QString textBeforeOffset(int pos, QAccessible::TextBoundaryType type, int *start, int *end) const override {
        return type == QAccessible::LineBoundary ? line(pos, -1, start, end)
            : QAccessibleTextInterface::textBeforeOffset(pos, type, start, end);
    }
    QString textAfterOffset(int pos, QAccessible::TextBoundaryType type, int *start, int *end) const override {
        return type == QAccessible::LineBoundary ? line(pos, 1, start, end)
            : QAccessibleTextInterface::textAfterOffset(pos, type, start, end);
    }
    QRect characterRect(int pos) const override {
        if (pos < 0 || pos >= characterCount())
            return {};
        const int row = QStringView(grid()).first(pos).count('\n');
        const int col = pos - lineStart(pos);
        const auto advance = item()->property("advance").toReal();
        const auto pitch = item()->property("pitch").toInt();
        return {item()->mapToGlobal(QPointF(20 + qRound(col * advance), 19 + row * pitch)).toPoint(),
                QSize(qCeil(advance), pitch)};
    }
    int offsetAtPoint(const QPoint &point) const override {
        const auto p = item()->mapFromGlobal(point) - QPointF(20, 19);
        if (p.x() < 0 || p.y() < 0)
            return -1;
        int pos = 0;
        for (int row = p.y() / item()->property("pitch").toInt(); row && pos < characterCount(); --row)
            pos = lineEnd(pos);
        const int offset = pos + int(p.x() / item()->property("advance").toReal());
        return offset < lineEnd(pos) ? offset : -1;
    }
};
