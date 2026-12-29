#pragma once

#include <QAbstractAnimation>
#include <QRect>

class QColor;
class QPainter;
class QWidget;

// No widget, focus target, accessible object or stored pixels. The host paints
// only on the clear part of its own surface, before the real insertion point.
class CursorTrace final : public QAbstractAnimation {
public:
    enum Kind { Pointer, Caret };
    CursorTrace(QWidget *surface, Kind kind);
    int duration() const override { return kind == Caret ? 245 : 130; }
    void follow(QPoint from, QPoint to);
    void paint(QPainter &painter, const QColor &color) const;
    QRect damage() const { return bounds; }

private:
    void updateCurrentTime(int elapsed) override;
    void updateState(State next, State previous) override;
    QWidget *surface;
    Kind kind;
    QPoint startPoint, target, position;
    QRect bounds;
};
