#include "copy_mode.h"
#include "rectangle.h"
#include "selection.h"

#include <QPlainTextEdit>
#include <QScrollBar>
#include <utility>

namespace {
int column(const QTextCursor &cursor)
{
    return CellMap::get(cursor.block()).column(cursor.positionInBlock());
}

// In the held document a hard break is a real separator. A soft seam is
// only a rendering boundary and is never a selectable character of its own.
bool soft(const QTextBlock &row) { return row.isValid() && row.userState() == 1 && row.next().isValid(); }

int cellEnd(const QTextCursor &cursor)
{
    if (cursor.atBlockEnd())
        return cursor.position();
    const auto map = CellMap::get(cursor.block());
    return cursor.block().position() + map.offset(map.column(cursor.positionInBlock()) + 1, true);
}

bool step(QTextCursor &cursor, bool back, bool crossLines)
{
    auto block = cursor.block();
    if (back) {
        while (cursor.atBlockStart()) {
            block = block.previous();
            if (!block.isValid() || (!crossLines && !soft(block)))
                return false;
            cursor.setPosition(block.position() + block.length() - 1);
            if (!soft(block))
                return true;
        }
        const auto map = CellMap::get(block);
        cursor.setPosition(block.position() + map.offset(map.column(cursor.positionInBlock() - 1)));
    } else {
        if (cursor.atBlockEnd()) {
            if (!crossLines || !block.next().isValid())
                return false;
            cursor.setPosition(block.next().position());
        } else {
            cursor.setPosition(cellEnd(cursor));
        }
        while (cursor.atBlockEnd() && soft(cursor.block()))
            cursor.setPosition(cursor.block().next().position());
    }
    return true;
}

int group(const QTextCursor &cursor, bool big)
{
    if (cursor.atBlockEnd())
        return 0;
    const auto c = cursor.document()->characterAt(cursor.position());
    if (c.isSpace())
        return 0;
    const auto scalar = c.isHighSurrogate()
        ? QChar::surrogateToUcs4(c, cursor.document()->characterAt(cursor.position() + 1)) : c.unicode();
    return big || QChar::isLetterOrNumber(scalar) || c == '_' ? 1 : 2;
}

// Bound a single key even for guest output with no whitespace for megabytes.
constexpr int scanLimit = 32768;

bool words(QTextCursor &cursor, int key, bool big, int n)
{
    auto walk = cursor;
    const bool back = key == Qt::Key_B, end = key == Qt::Key_E;
    int budget = scanLimit;
    while (n--) {
        int prev = group(walk, big);
        bool moved = false;
        for (;;) {
            if (!budget--)
                return false;
            auto next = walk;
            if (!step(next, back, true)) {
                cursor = walk;
                return true;
            }
            const int current = group(next, big);
            if ((back || end) && moved && prev && prev != current)
                break;
            walk = next;
            if (!back && !end && current && current != prev)
                break;
            prev = current;
            moved = true;
        }
    }
    cursor = walk;
    return true;
}

bool blank(const QTextBlock &block)
{
    if (soft(block) || soft(block.previous()))
        return false;
    return block.length() == 1 || block.text().trimmed().isEmpty();
}
} // namespace

CopyMode::CopyMode(QPlainTextEdit *screen, Rectangle &rectangle, int columns)
    : screen(screen), rectangle(rectangle), columns(columns) {}

void CopyMode::begin()
{
    // History insertion has already restored the original screen anchor.
    saved = screen->textCursor();
    top = screen->verticalScrollBar()->value();
    left = screen->horizontalScrollBar()->value();
    tip = saved;
    tip.clearSelection();
    if (!tip.atBlockEnd()) {
        const auto map = CellMap::get(tip.block());
        tip.setPosition(tip.block().position() + map.offset(column(tip)));
    }
    show();
}

void CopyMode::restore()
{
    if (!ready())
        return;
    rectangle.clear();
    screen->setTextCursor(saved);
    screen->verticalScrollBar()->setValue(top);
    screen->horizontalScrollBar()->setValue(left);
}

void CopyMode::interrupt()
{
    prefix = count = 0;
    queued.clear();
    message.clear();
}

QString CopyMode::description() const
{
    if (!ready())
        return QString("Keyboard copy · Reading held rows · %1 keys pending · Esc cancels").arg(queued.size());
    auto label = QString("Keyboard copy · Row %1 · Column %2").arg(tip.blockNumber() + 1).arg(column(tip) + 1);
    if (count)
        label += QString(" · Count %1").arg(count);
    if (prefix)
        label += prefix == Qt::Key_G ? " · g again for row" : " · Type a character";
    else if (!message.isEmpty())
        label += " · " + message;
    else if (shape == Shape::None)
        label += " · h j k l move · w b word · v select · V line · Ctrl+V box · Esc return";
    else
        label += " · o swap ends · y copy and exit · Esc clear selection";
    return label;
}

void CopyMode::show()
{
    if (shape == Shape::Box) {
        if (!rectangle.active())
            rectangle.start(anchor, columns);
        rectangle.extend(tip);
    } else {
        rectangle.clear();
        auto cursor = tip;
        if (shape != Shape::None) {
            const bool back = tip.position() < anchor.position();
            auto first = back ? tip : anchor;
            auto last = back ? anchor : tip;
            int start = first.position(), end = cellEnd(last);
            if (shape == Shape::Lines) {
                start = Selection::expand(first, Selection::Unit::Line).selectionStart();
                end = Selection::expand(last, Selection::Unit::Line).selectionEnd();
            }
            cursor.setPosition(back ? end : start);
            cursor.setPosition(back ? start : end, QTextCursor::KeepAnchor);
        }
        screen->setTextCursor(cursor);
    }
    screen->viewport()->update();
}

bool CopyMode::seek(QString needle, bool backwards, bool stopBefore, int n, bool repeat)
{
    if (needle.isEmpty())
        return false;
    auto walk = tip;
    // A 't' stops just before its match. Skip that same match on repeat.
    if (repeat && stopBefore && !step(walk, backwards, false))
        return false;
    for (int i = 0; i < scanLimit && step(walk, backwards, false); ++i) {
        if (walk.atBlockEnd() || walk.document()->characterAt(walk.position()) != needle.front())
            continue;
        auto cell = walk;
        cell.setPosition(cellEnd(walk), QTextCursor::KeepAnchor);
        if (cell.selectedText() != needle || --n)
            continue;
        if (stopBefore)
            step(walk, !backwards, false);
        tip = walk;
        return true;
    }
    return false;
}

bool CopyMode::move(const Key &key, int n, bool counted)
{
    const auto code = key.code;
    const bool shift = key.mods.testFlag(Qt::ShiftModifier);
    const bool ctrl = key.mods.testFlag(Qt::ControlModifier);
    auto *doc = screen->document();
    const int rows = doc->blockCount();
    const int page = qMax(1, screen->verticalScrollBar()->pageStep());
    auto jump = [&](int row, int col) {
        auto block = doc->findBlockByNumber(qBound(0, row, rows - 1));
        tip.setPosition(block.position() + qMin(block.length() - 1, CellMap::get(block).offset(col)));
    };
    const int oldColumn = std::exchange(goal, -1);
    if (code == Qt::Key_Down || code == Qt::Key_Up || code == Qt::Key_J || code == Qt::Key_K ||
        code == Qt::Key_PageUp || code == Qt::Key_PageDown ||
        (ctrl && (code == Qt::Key_D || code == Qt::Key_U || code == Qt::Key_F || code == Qt::Key_B))) {
        const bool back = code == Qt::Key_Up || code == Qt::Key_K || code == Qt::Key_PageUp ||
                          code == Qt::Key_B || code == Qt::Key_U;
        const int stride = ctrl && (code == Qt::Key_D || code == Qt::Key_U) ? qMax(1, page / 2) :
            ctrl || code == Qt::Key_PageUp || code == Qt::Key_PageDown ? page : 1;
        goal = oldColumn < 0 ? column(tip) : oldColumn;
        jump(tip.blockNumber() + (back ? -1 : 1) * n * stride, goal);
    } else if (shift && (code == Qt::Key_H || code == Qt::Key_M || code == Qt::Key_L)) {
        const int top = screen->verticalScrollBar()->value();
        const int bottom = qMin(rows - 1, top + page - 1);
        jump(code == Qt::Key_H ? qMin(bottom, top + n - 1) : code == Qt::Key_L ? qMax(top, bottom - n + 1)
             : (top + bottom) / 2, 0);
    } else if (code == Qt::Key_G) {
        jump(counted ? n - 1 : shift ? rows - 1 : 0, 0);
    } else if (code == Qt::Key_0 || code == Qt::Key_Home || code == Qt::Key_Dollar || code == Qt::Key_End) {
        auto line = Selection::expand(tip, Selection::Unit::Line);
        const bool end = code == Qt::Key_Dollar || code == Qt::Key_End;
        tip.setPosition(end ? line.selectionEnd() : line.selectionStart());
        if (end && line.hasSelection())
            step(tip, true, false);
    } else if (code == Qt::Key_Left || code == Qt::Key_Right || code == Qt::Key_H || code == Qt::Key_L) {
        while (n-- && step(tip, code == Qt::Key_Left || code == Qt::Key_H, false)) {}
    } else if (code == Qt::Key_W || code == Qt::Key_B || code == Qt::Key_E) {
        if (!words(tip, code, shift, n))
            message = "Motion exceeds scan limit";
    } else if (code == Qt::Key_BraceLeft || code == Qt::Key_BraceRight) {
        const bool back = code == Qt::Key_BraceLeft;
        auto row = tip.block();
        while (n--) {
            bool content = !blank(row);
            for (;;) {
                auto next = back ? row.previous() : row.next();
                if (!next.isValid()) {
                    n = 0;
                    break;
                }
                row = next;
                if (!blank(row))
                    content = true;
                else if (content)
                    break;
            }
        }
        tip.setPosition(row.position());
    } else if (code == Qt::Key_Semicolon || code == Qt::Key_Comma) {
        if (!seek(last, reverse != (code == Qt::Key_Comma), till, n, true))
            message = "No character match";
    } else {
        return false;
    }
    return true;
}

CopyMode::Result CopyMode::press(const Key &key)
{
    const auto code = key.code;
    const bool shift = key.mods.testFlag(Qt::ShiftModifier);
    const bool ctrl = key.mods.testFlag(Qt::ControlModifier);
    if (code == Qt::Key_Control || code == Qt::Key_Alt || code == Qt::Key_Shift || code == Qt::Key_Meta)
        return Result::Stay;
    message.clear();
    if (code == Qt::Key_Escape) {
        if (prefix || count)
            interrupt();
        else if (shape != Shape::None) {
            shape = Shape::None;
            show();
        } else {
            return Result::Restore;
        }
        return Result::Stay;
    }
    if (prefix == Qt::Key_F || prefix == Qt::Key_T) {
        if (key.repeat)
            return Result::Stay;
        prefix = 0;
        last = key.text;
        if (ctrl || !seek(last, reverse, till, qMax(1, count), false))
            message = "No character match";
        count = 0;
        goal = -1;
    } else if (code == Qt::Key_C && ctrl) {
        prefix = count = 0;
        return Result::Copy;
    } else if (code == Qt::Key_P && key.mods == Qt::AltModifier) {
        return Result::Preview;
    } else if (key.mods & (Qt::AltModifier | Qt::MetaModifier | Qt::GroupSwitchModifier)) {
        interrupt();
    } else if (prefix == Qt::Key_G && (code != Qt::Key_G || shift)) {
        interrupt();
        message = "Motion cancelled";
    } else if (code == Qt::Key_G && !shift && !prefix && !ctrl) {
        prefix = code;
    } else if ((code == Qt::Key_F || code == Qt::Key_T) && !ctrl) {
        prefix = code;
        reverse = shift;
        till = code == Qt::Key_T;
    } else if (code >= Qt::Key_0 && code <= Qt::Key_9 && (count || code != Qt::Key_0) && !ctrl) {
        count = qMin(9999, 10 * count + code - Qt::Key_0);
    } else if (code == Qt::Key_Y && !ctrl) {
        if (!key.repeat)
            return Result::Yank;
    } else if (code == Qt::Key_V) {
        if (key.repeat)
            return Result::Stay;
        const auto next = ctrl ? Shape::Box : shift ? Shape::Lines : Shape::Cells;
        if (shape == Shape::None)
            anchor = tip;
        shape = shape == next ? Shape::None : next;
        count = 0;
    } else if (code == Qt::Key_O && shape != Shape::None && !ctrl) {
        if (!key.repeat) {
            std::swap(anchor, tip);
            rectangle.clear();
            goal = -1;
        }
    } else {
        const auto before = tip;
        const int n = std::exchange(count, 0);
        prefix = 0;
        if (!move(key, qMax(1, n), n != 0))
            message = "Unknown motion · Esc returns";
        else if (shape == Shape::None && shift && code >= Qt::Key_Home && code <= Qt::Key_PageDown) {
            anchor = before;
            shape = Shape::Cells;
        }
    }
    if (!prefix && !count)
        show();
    return Result::Stay;
}
