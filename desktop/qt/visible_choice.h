#pragma once

#include "list_activation.h"

#include <QScrollBar>

// The reading position can differ from the selection. A held gesture may
// not follow the selection out of view and back, even if its ID never changes.
class VisibleChoice final : public QObject {
public:
    VisibleChoice(QTreeWidget *rows, ListActivation &activation) : rows(rows), activation(activation)
    {
        rows->viewport()->installEventFilter(this);
        // A button press can also begin while the choice is offscreen.
        // Bringing it into view during that press is not a confirmation.
        connect(rows->verticalScrollBar(), &QScrollBar::valueChanged, &activation, &ListActivation::cancel);
    }

    bool reveal()
    {
        if (!offscreen()) return false;
        activation.cancel();
        rows->scrollToItem(rows->currentItem(), QAbstractItemView::PositionAtCenter);
        return true;
    }

private:
    bool offscreen() const
    {
        const auto *item = rows->currentItem();
        if (!item || !item->isSelected() || item->isHidden()) return false;
        const auto rect = rows->visualItemRect(item);
        return rect.isEmpty() || !rows->viewport()->rect().contains(rect.center());
    }

    bool eventFilter(QObject *, QEvent *event) override
    {
        if (event->type() == QEvent::Resize && offscreen()) activation.cancel();
        return false;
    }

    QTreeWidget *const rows;
    ListActivation &activation;
};
