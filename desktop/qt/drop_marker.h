#pragma once

#include <QLabel>
#include <QPaintEvent>

// Showing a widget, moving it and changing the proposed action can all
// precede the next paint. A mouse release must not approve that new offer.
class DropMarker : public QLabel {
public:
    using QLabel::QLabel;

    void invalidate()
    {
        painted = {};
        update();
    }

    bool displayed() const
    {
        return isVisible() && !painted.isEmpty() && painted == bounds() && visibleRegion().contains(rect().center());
    }

private:
    QRect bounds() const { return {mapTo(window(), QPoint()), size()}; }

    void paintEvent(QPaintEvent *event) override
    {
        QLabel::paintEvent(event);
        if (event->region().contains(rect().center())) painted = bounds();
    }

    void hideEvent(QHideEvent *event) override
    {
        painted = {};
        QLabel::hideEvent(event);
    }

    QRect painted;
};
