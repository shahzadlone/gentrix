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
    explicit RailWidth(QWidget *rail) : QSlider(Qt::Horizontal, rail)
    {
        setObjectName("railWidth");
        setAccessibleName("Workspace navigation width");
        setToolTip("Resize navigation · Left / Right · Double-click to reset · Esc to cancel drag");
        setCursor(Qt::SplitHCursor);
        setFocusPolicy(Qt::TabFocus);
        setSizePolicy(QSizePolicy::Fixed, QSizePolicy::Expanding);
        setFixedWidth(9);
        setRange(180, 420);
        setSingleStep(12);
        setPageStep(48);
        connect(this, &QSlider::valueChanged, rail, [rail](int width) {
            rail->setMaximumWidth(width);
            if (rail->isVisible())
                rail->window()->layout()->activate();
        });
        setValue(188);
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
            setValue(original + event->globalPosition().toPoint().x() - start);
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
            setValue(188);
    }

    void wheelEvent(QWheelEvent *event) override { event->ignore(); }

    void keyPressEvent(QKeyEvent *event) override
    {
        if (!dragging)
            QSlider::keyPressEvent(event);
        else if (event->key() == Qt::Key_Escape)
            cancel();
    }

private:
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

    QPointer<QWidget> previous;
    int start = 0, original = 0;
    bool dragging = false;
};
