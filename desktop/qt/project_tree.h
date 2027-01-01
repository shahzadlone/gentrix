#pragma once

#include "filtered_tree.h"
#include <QResizeEvent>
#include <QScrollBar>

// Files and Changes can lose the bottom of a row when a narrower or shorter
// inspector gains a scrollbar. Follow only a visible, focused selection. A
// user who scrolled elsewhere keeps that reading position, not the selection.
class ProjectTree : public FilteredTree {
protected:
    void resizeEvent(QResizeEvent *event) override
    {
        QTreeWidget::resizeEvent(event);
        const int before = event->oldSize().height(), after = viewport()->height();
        if (after >= before || !hasFocus()) return;
        auto *row = currentItem();
        if (!row || !row->isSelected()) return;
        const auto rect = visualItemRect(row);
        if (rect.isEmpty() || rect.height() > after || rect.top() < 0 || rect.top() >= before || rect.bottom() < after)
            return;
        const int horizontal = horizontalScrollBar()->value();
        scrollToItem(row, PositionAtBottom);
        horizontalScrollBar()->setValue(horizontal);
    }
};
