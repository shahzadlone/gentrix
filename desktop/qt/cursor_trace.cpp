#include "cursor_trace.h"

#include <QPainter>
#include <QWidget>

CursorTrace::CursorTrace(QWidget *surface, Kind kind)
    : QAbstractAnimation(surface), surface(surface), kind(kind)
{
    setObjectName(kind == Pointer ? "pointerShadow" : "caretEcho");
}

void CursorTrace::follow(QPoint from, QPoint to)
{
    if (from == to)
        return;
    startPoint = state() == Stopped ? from : position;
    target = to;
    if (state() == Stopped)
        start();
    else
        setCurrentTime(0);
}

void CursorTrace::updateCurrentTime(int elapsed)
{
    const double remaining = 1. - double(elapsed) / duration();
    position = target + (startPoint - target) * (remaining * remaining);
    const auto prior = bounds;
    bounds = kind == Caret ? QRect(position + QPoint(-1, -2), QSize(14, 4))
                           : QRect(position - QPoint(11, 11), QSize(23, 23));
    surface->update(QRegion(prior) + bounds);
}

void CursorTrace::updateState(State next, State)
{
    if (next == Stopped) {
        surface->update(bounds);
        bounds = {};
    }
}

void CursorTrace::paint(QPainter &painter, const QColor &color) const
{
    if (bounds.isEmpty())
        return;
    QColor ink = color;
    ink.setAlphaF((kind == Pointer ? .4 : .6) * (1. - double(currentTime()) / duration()));
    if (kind == Caret) {
        painter.fillRect(QRect(position + QPoint(0, -1), QSize(12, 2)), ink);
    } else {
        QRadialGradient soft(position, 10);
        soft.setColorAt(0, ink);
        ink.setAlpha(0);
        soft.setColorAt(1, ink);
        painter.fillRect(bounds, soft);
    }
}
