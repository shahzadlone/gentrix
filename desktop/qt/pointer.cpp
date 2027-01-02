#include "pointer.h"
#include "rectangle.h"

#include <QMouseEvent>
#include <QPlainTextEdit>
#include <QWheelEvent>
#include <QtEndian>
#include <utility>

namespace {
quint8 code(Qt::MouseButton button)
{
    switch (button) {
    case Qt::LeftButton: return 1;
    case Qt::RightButton: return 2;
    case Qt::MiddleButton: return 3;
    default: return 0;
    }
}
}

Pointer::Pointer(QPlainTextEdit *screen, std::function<void()> refused)
    : screen(screen), refused(std::move(refused)) {}

void Pointer::project(GxView *source, const GxFrame &frame)
{
    view = source;
    if (epoch == frame.mouse_epoch && frame.state == GX_WRITER)
        return;
    // The keeper has already fenced the old mode, size or writer. No
    // synthetic release may enter the new route, even on the same pane.
    epoch = frame.state == GX_WRITER ? frame.mouse_epoch : 0;
    tracking = epoch ? frame.mouse_tracking : 0;
    pixels = frame.mouse_pixels;
    cols = frame.cols;
    rows = int(frame.count);
    if (button) {
        cancelled = true;
        button = 0;
    }
    remainder = {};
    last = {-1, -1};
    setShadowTracking(shadowTracking);
}

void Pointer::cancel()
{
    if (button) {
        cancelled = true;
        send(2, std::exchange(button, 0), last, Qt::NoModifier);
    }
    remainder = {};
    last = {-1, -1};
}

void Pointer::setEnabled(bool value)
{
    cancel();
    follow = value;
    setShadowTracking(shadowTracking);
}

void Pointer::setShadowTracking(bool value)
{
    shadowTracking = value;
    screen->viewport()->setMouseTracking(tracking ? tracking == 4 && follow : shadowTracking);
}

std::optional<QPoint> Pointer::position(QPoint pixel) const
{
    if (!screen->viewport()->rect().contains(pixel))
        return {};
    auto cursor = screen->cursorForPosition(pixel);
    const auto rect = screen->cursorRect(cursor);
    if (cursor.blockNumber() >= rows || pixel.y() < rect.top() || pixel.y() > rect.bottom())
        return {};
    const auto map = CellMap::get(cursor.block());
    if (!map.mapped)
        return {};
    if (rect.left() > pixel.x() && !cursor.atBlockStart())
        cursor.movePosition(QTextCursor::PreviousCharacter);
    const int col = map.column(cursor.positionInBlock());
    const int origin = screen->cursorRect(cursor).left();
    const int dx = pixel.x() - origin;
    if (col >= cols || dx < 0)
        return {};
    int x = col * 256;
    if (cursor.atBlockEnd()) {
        // Trailing unstyled blanks are not present in the text document.
        const qreal advance = QFontMetricsF(screen->font()).horizontalAdvance(' ');
        if (advance <= 0 || dx >= (cols - col) * advance)
            return {};
        x += int(dx * 256 / advance);
    } else {
        // Map the actual shaped glyph box to the keeper's occupied columns.
        const int end = map.offset(col + 1, true);
        cursor.setPosition(cursor.block().position() + end);
        const int width = screen->cursorRect(cursor).left() - origin;
        if (width <= dx)
            return {};
        x += dx * 256 * (map.column(end) - col) / width;
    }
    const int y = cursor.blockNumber() * 256 + (pixel.y() - rect.top()) * 256 / rect.height();
    return QPoint(x, y);
}

bool Pointer::send(quint8 action, quint8 key, QPoint point, Qt::KeyboardModifiers mods)
{
    uint8_t data[17];
    qToBigEndian(epoch, data);
    data[8] = action;
    data[9] = key;
    data[10] = (mods & Qt::ShiftModifier ? 1 : 0) | (mods & Qt::AltModifier ? 2 : 0) |
               (mods & Qt::ControlModifier ? 4 : 0);
    qToBigEndian(quint16(point.x() >> 8), data + 11);
    qToBigEndian(quint16(point.y() >> 8), data + 13);
    data[15] = quint8(point.x());
    data[16] = quint8(point.y());
    if (!gx_mouse(view, data, sizeof data)) {
        refused();
        return false;
    }
    last = point;
    return true;
}

bool Pointer::press(QMouseEvent *event, bool live, bool focusing)
{
    if (button)
        return true;
    if (event->buttons() & ~Qt::MouseButtons(event->button()))
        return cancelled;
    cancelled = false;
    appMenu = false;
    const auto key = code(event->button());
    if (!live || !active() || !key || (event->modifiers() & Qt::ShiftModifier))
        return false;
    const auto point = position(event->position().toPoint());
    if (!point)
        return false;
    appMenu = event->button() == Qt::RightButton;
    // A press used to reach this terminal never starts a guest drag.
    if (!focusing && send(1, key, *point, event->modifiers()))
        button = key;
    else
        cancelled = true;
    return true;
}

bool Pointer::move(QMouseEvent *event, bool live)
{
    if (!button) {
        if (event->buttons())
            return cancelled;
        if (!live || !active() || tracking != 4 || (event->modifiers() & Qt::ShiftModifier))
            return false;
    } else if (tracking < 3) {
        return true;
    }
    if (const auto point = position(event->position().toPoint())) {
        const int mask = pixels ? -1 : ~255;
        if (((point->x() ^ last.x()) & mask) || ((point->y() ^ last.y()) & mask))
            send(3, button, *point, event->modifiers());
    }
    return true;
}

bool Pointer::release(QMouseEvent *event)
{
    if (!button) {
        const bool consumed = cancelled;
        if (!event->buttons())
            cancelled = false;
        return consumed;
    }
    if (button == code(event->button())) {
        const auto point = position(event->position().toPoint()).value_or(last);
        send(2, std::exchange(button, 0), point, event->modifiers());
        cancelled = bool(event->buttons());
    }
    return true;
}

bool Pointer::wheel(QWheelEvent *event, bool live)
{
    if (!active() || !live || (!button && (event->buttons() || (event->modifiers() & Qt::ShiftModifier)))) {
        remainder = {};
        return cancelled && event->buttons();
    }
    const auto point = position(event->position().toPoint());
    if (!point)
        return false;
    if (event->phase() == Qt::ScrollBegin)
        remainder = {};
    for (bool horizontal : {false, true}) {
        const auto delta = horizontal ? event->angleDelta().x() : event->angleDelta().y();
        if (!delta)
            continue;
        auto &offset = horizontal ? remainder.rx() : remainder.ry();
        if ((delta < 0) != (offset < 0))
            offset = 0;
        offset += qBound(-1440, delta, 1440);
        const auto direction = horizontal ? (delta > 0 ? 6 : 7) : (delta > 0 ? 4 : 5);
        while (qAbs(offset) >= 120) {
            offset += offset > 0 ? -120 : 120;
            if (!send(1, direction, *point, event->modifiers()))
                return true;
        }
    }
    if (event->phase() == Qt::ScrollEnd)
        remainder = {};
    return true;
}
