#pragma once

#include <QKeyEvent>
#include <QLayout>
#include <QMouseEvent>
#include <QPainter>
#include <QPointer>
#include <QSlider>

// A preferred width, not a fixed minimum. The window manager must be able
// to reach the folding threshold even when the rail is currently wide.
class WorkspaceRail final : public QWidget {
public:
    QSize sizeHint() const override { return {maximumWidth(), QWidget::sizeHint().height()}; }
    QSize minimumSizeHint() const override { return {1, QWidget::minimumSizeHint().height()}; }
};

// Deliberately separate from pane dividers: navigation width never commits
// geometry to an application or changes any branch of a tab's layout.
class RailWidth final : public QSlider {
public:
    explicit RailWidth(QWidget *rail, Qt::Edge edge = Qt::RightEdge, int preferred = 188) : QSlider(Qt::Horizontal, rail),
        left(edge == Qt::LeftEdge), initial(preferred)
    {
        setObjectName(left ? "changesWidth" : "railWidth");
        setAccessibleName(left ? "Changes panel width" : "Workspace navigation width");
        setAccessibleDescription("Preferred width in pixels. Left and Right move the divider. Escape cancels a drag.");
        setToolTip("Resize panel · Left / Right · Double-click to reset · Esc to cancel drag");
        setCursor(Qt::SplitHCursor);
        setFocusPolicy(Qt::TabFocus);
        setSizePolicy(QSizePolicy::Fixed, QSizePolicy::Expanding);
        setFixedWidth(9);
        setRange(left ? 300 : 180, left ? 680 : 420);
        setSingleStep(12);
        setPageStep(48);
        connect(this, &QSlider::valueChanged, rail, [rail](int width) {
            rail->setMaximumWidth(width);
            if (rail->isVisible())
                rail->window()->layout()->activate();
        });
        setValue(initial);
    }

    // Files and Changes share the handle, not their width or a pending drag.
    int switchWidth(int preferred, int reset)
    {
        cancel();
        const int saved = value();
        initial = reset;
        setValue(preferred);
        return saved;
    }

protected:
    void paintEvent(QPaintEvent *) override
    {
        QPainter painter(this);
        const auto color = dragging || hasFocus() || underMouse() ? palette().link().color() : palette().mid().color();
        painter.fillRect(width() / 2, 4, 1, height() - 8, color);
        painter.fillRect(width() / 2 - 1, height() / 2 - 18, 3, 36, color);
    }

    bool event(QEvent *event) override
    {
        switch (event->type()) {
        case QEvent::Enter: case QEvent::Leave: update(); break;
        case QEvent::ShortcutOverride:
            // A drag owns Escape before the inspector's close shortcut.
            if (dragging && static_cast<QKeyEvent *>(event)->key() == Qt::Key_Escape) {
                event->accept();
                return true;
            }
            break;
        case QEvent::FocusOut: case QEvent::LayoutDirectionChange: case QEvent::TouchCancel:
        case QEvent::UngrabMouse: case QEvent::WindowDeactivate: case QEvent::Hide:
            cancel();
            break;
        default: break;
        }
        return QSlider::event(event);
    }

    void mousePressEvent(QMouseEvent *event) override
    {
        if (event->button() != Qt::LeftButton)
            return;
        dragging = true;
        start = event->globalPosition().toPoint().x();
        original = value();
        previous = window()->focusWidget();
        setFocus(Qt::MouseFocusReason);
        update();
    }

    void mouseMoveEvent(QMouseEvent *event) override
    {
        if (dragging)
            setValue(original + direction() * (event->globalPosition().toPoint().x() - start));
    }

    void mouseReleaseEvent(QMouseEvent *event) override
    {
        if (event->button() == Qt::LeftButton && dragging) {
            mouseMoveEvent(event);
            finish();
        }
    }

    void mouseDoubleClickEvent(QMouseEvent *event) override
    {
        if (event->button() == Qt::LeftButton)
            setValue(initial);
    }

    void wheelEvent(QWheelEvent *event) override { event->ignore(); }

    void keyPressEvent(QKeyEvent *event) override
    {
        if (dragging) {
            if (event->key() == Qt::Key_Escape) cancel();
            return;
        }
        if (event->key() == Qt::Key_Left || event->key() == Qt::Key_Right) {
            const int delta = event->key() == Qt::Key_Left ? -singleStep() : singleStep();
            setValue(value() + direction() * delta);
            return;
        }
        QSlider::keyPressEvent(event);
    }

private:
    // A horizontal layout mirrors its children in RTL. A rightward gesture
    // grows whichever panel has its divider on the physical right.
    int direction() const { return left == isRightToLeft() ? 1 : -1; }
    void cancel()
    {
        if (dragging) {
            setValue(original);
            finish();
        }
    }

    void finish()
    {
        dragging = false;
        if (hasFocus() && previous && previous->isVisible())
            previous->setFocus();
        previous.clear();
        update();
    }

    const bool left;
    int initial;
    QPointer<QWidget> previous;
    int start = 0, original = 0;
    bool dragging = false;
};
