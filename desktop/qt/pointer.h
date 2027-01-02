#pragma once

#include "gentrix.h"
#include <QPoint>
#include <functional>
#include <optional>

class QPlainTextEdit;
class QMouseEvent;
class QWheelEvent;

// The press chooses the recipient. A cancelled application drag consumes its
// remaining events rather than handing a half gesture to text selection.
class Pointer {
public:
    Pointer(QPlainTextEdit *screen, std::function<void()> refused);
    void project(GxView *source, const GxFrame &frame);
    void cancel();
    void setEnabled(bool value);
    void setShadowTracking(bool value);
    bool enabled() const { return follow; }
    bool active() const { return follow && tracking; }
    bool suppressMenu() const { return appMenu; }
    bool press(QMouseEvent *event, bool live, bool focusing);
    bool move(QMouseEvent *event, bool live);
    bool release(QMouseEvent *event);
    bool wheel(QWheelEvent *event, bool live);

private:
    std::optional<QPoint> position(QPoint pixel) const;
    bool send(quint8 action, quint8 code, QPoint point, Qt::KeyboardModifiers mods);
    QPlainTextEdit *screen;
    std::function<void()> refused;
    GxView *view = nullptr;
    quint64 epoch = 0;
    int cols = 0, rows = 0;
    quint8 tracking = 0, button = 0;
    bool pixels = false, follow = true, appMenu = false, cancelled = false;
    bool shadowTracking = false;
    QPoint last{-1, -1}; // fixed point, 8 fractional bits per cell
    QPoint remainder;
};
