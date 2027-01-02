#pragma once

#include "rail_divider.h"
#include <QLayout>

class WorkspaceRail final : public QWidget {
public:
    static constexpr int minimum = 180;
    QSize sizeHint() const override { return {maximumWidth(), QWidget::sizeHint().height()}; }
    QSize minimumSizeHint() const override { return {minimum, QWidget::minimumSizeHint().height()}; }
};

// Deliberately separate from pane dividers: navigation width never commits
// geometry to an application or changes any branch of a tab's layout.
class RailWidth final : public RailDivider {
public:
    static constexpr int inspectorMinimum = 300;
    explicit RailWidth(QWidget *rail, Qt::Edge edge = Qt::RightEdge, int preferred = 188)
        : RailDivider(Qt::Horizontal, preferred, rail), left(edge == Qt::LeftEdge)
    {
        setObjectName(left ? "changesWidth" : "railWidth");
        setAccessibleName(left ? "Changes panel width" : "Workspace navigation width");
        rail->installEventFilter(this);
        setRange(left ? inspectorMinimum : WorkspaceRail::minimum, left ? 680 : 420);
        setSingleStep(12);
        setPageStep(48);
        connect(this, &QSlider::valueChanged, this, [this, rail](int width) {
            rail->setMaximumWidth(width);
            if (rail->isVisible())
                rail->window()->layout()->activate();
            describe();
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

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object == parentWidget() && event->type() == QEvent::Resize) describe();
        return false;
    }

    void describe()
    {
        const int shown = parentWidget()->width();
        const QString limit = shown < value() ? QString("Showing %1 pixels. ").arg(shown) : QString();
        setAccessibleDescription("Preferred width in pixels. " + limit + "Left and Right move the divider. Escape cancels a drag.");
        setToolTip(limit + "Resize panel · Left / Right · Double-click to reset · Esc to cancel drag");
    }

    // The handle moves in physical screen coordinates, including in RTL.
    int direction() const { return left == isRightToLeft() ? 1 : -1; }
    int dragOrigin() const override { return qMin(value(), parentWidget()->width()); }
    int dragged(int from, qreal delta) const override
    {
        const int pixels = direction() * qRound(delta);
        // Start an inward drag at the visible edge, not hundreds of pixels
        // beyond it. Returning to the press point retains the preference.
        return pixels < 0 ? from + pixels : qMax(original, from + pixels);
    }

    void adjust(QKeyEvent *event) override
    {
        const int key = event->key();
        if (key == Qt::Key_Left || key == Qt::Key_Right) {
            const int delta = direction() * (key == Qt::Key_Left ? -singleStep() : singleStep());
            setValue((delta < 0 ? dragOrigin() : value()) + delta);
        } else if (key == Qt::Key_PageDown) {
            setValue(dragOrigin() - pageStep());
        } else RailDivider::adjust(event);
    }

    const bool left;
};
