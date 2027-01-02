#pragma once

#include <QKeyEvent>
#include <QMouseEvent>
#include <QPainter>
#include <QPointer>
#include <QSlider>
#include <utility>

// Window-local dividers preview a preference. Only a clean primary-button
// release commits it; losing the gesture must not rewrite either panel.
class RailDivider : public QSlider {
protected:
    RailDivider(Qt::Orientation axis, int reset, QWidget *parent = nullptr)
        : QSlider(axis, parent), initial(reset)
    {
        setFocusPolicy(Qt::TabFocus);
        setMouseTracking(true);
        setCursor(axis == Qt::Horizontal ? Qt::SplitHCursor : Qt::SplitVCursor);
        if (axis == Qt::Horizontal) {
            setSizePolicy(QSizePolicy::Fixed, QSizePolicy::Expanding);
            setFixedWidth(9);
        } else {
            setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
            setFixedHeight(12);
        }
    }

    int initial, original = 0;
    void cancel() { finish(true); }
    virtual int dragOrigin() const { return value(); }
    virtual int dragged(int from, qreal delta) const = 0;
    virtual void adjust(QKeyEvent *event) { QSlider::keyPressEvent(event); }

private:
    void paintEvent(QPaintEvent *) override
    {
        QPainter painter(this);
        const auto color = dragging || hasFocus() || underMouse() ? palette().link().color() : palette().mid().color();
        if (orientation() == Qt::Horizontal) {
            painter.fillRect(width() / 2, 4, 1, height() - 8, color);
            painter.fillRect(width() / 2 - 1, height() / 2 - 18, 3, 36, color);
        } else {
            painter.fillRect(4, height() / 2, width() - 8, 1, color);
            painter.fillRect(width() / 2 - 15, height() / 2 - 1, 30, 3, color);
        }
    }

    bool event(QEvent *event) override
    {
        switch (event->type()) {
        case QEvent::Enter: case QEvent::Leave: update(); break;
        case QEvent::ShortcutOverride:
            // The drag owns Escape before the inspector's close shortcut.
            if (dragging && static_cast<QKeyEvent *>(event)->key() == Qt::Key_Escape) {
                event->accept();
                return true;
            }
            break;
        case QEvent::FocusOut: case QEvent::Hide: case QEvent::LayoutDirectionChange:
        case QEvent::TouchCancel: case QEvent::UngrabMouse: case QEvent::WindowBlocked:
        case QEvent::WindowDeactivate: case QEvent::EnabledChange:
            cancel();
            break;
        default: break;
        }
        return QSlider::event(event);
    }

    void mousePressEvent(QMouseEvent *event) override
    {
        if (dragging || event->button() != Qt::LeftButton || event->buttons() != Qt::LeftButton) return cancel();
        original = value();
        from = dragOrigin();
        start = event->globalPosition();
        previous = window()->focusWidget();
        dragging = true;
        setFocus(Qt::MouseFocusReason);
        update();
    }

    void preview(QMouseEvent *event)
    {
        const auto delta = event->globalPosition() - start;
        const auto next = orientation() == Qt::Horizontal ? delta.x() : delta.y();
        setValue(next == 0 ? original : dragged(from, next));
    }

    void mouseMoveEvent(QMouseEvent *event) override
    {
        if (!dragging) return;
        if (event->buttons() != Qt::LeftButton) return cancel();
        preview(event);
    }

    void mouseReleaseEvent(QMouseEvent *event) override
    {
        if (!dragging) return;
        if (event->button() != Qt::LeftButton || event->buttons()) return cancel();
        preview(event);
        finish(false);
    }

    void mouseDoubleClickEvent(QMouseEvent *event) override
    {
        if (dragging) return cancel();
        if (event->button() == Qt::LeftButton && event->buttons() == Qt::LeftButton) setValue(initial);
    }

    void wheelEvent(QWheelEvent *event) override { event->ignore(); }

    void keyPressEvent(QKeyEvent *event) override
    {
        if (!dragging) return adjust(event);
        if (event->key() == Qt::Key_Escape) cancel();
    }

    void finish(bool rollback)
    {
        // Restoring geometry can synchronously hide the handle or move focus.
        if (!std::exchange(dragging, false)) return;
        auto restore = std::exchange(previous, {});
        if (rollback) setValue(original);
        if (hasFocus() && isActiveWindow() && restore && restore->isVisible() && restore->isEnabled()) restore->setFocus();
        update();
    }

    QPointer<QWidget> previous;
    QPointF start;
    int from = 0;
    bool dragging = false;
};
