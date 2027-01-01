#pragma once

#include <QAccessible>
#include <QTreeWidget>

// Qt emits cell focus when the current index changes inside the tree, not
// when entering a selection made from a filter or another control. Its
// selectedCells can use model rows even though cellAt uses visible rows.
inline void announceListSelection(QTreeWidget *rows)
{
    if (!rows->hasFocus() || !QAccessible::isActive()) return;
    auto *item = rows->currentItem();
    if (!item || !item->isSelected() || item->isHidden()) return;
    auto *tree = QAccessible::queryAccessibleInterface(rows);
    auto *table = tree ? tree->tableInterface() : nullptr;
    if (!table) return;
    int row = 0;
    while ((item = rows->itemAbove(item))) ++row;
    if (auto *cell = table->cellAt(row, rows->currentColumn())) {
        QAccessibleEvent focused(cell, QAccessible::Focus);
        QAccessible::updateAccessibility(&focused);
    }
}

inline void focusListSelection(QTreeWidget *rows)
{
    if (rows->hasFocus()) return;
    rows->setFocus();
    announceListSelection(rows);
}

class FilteredTree : public QTreeWidget {
public:
    using QTreeWidget::QTreeWidget;

    // After a batch of hides or moves, before selecting. Qt caches accessible
    // tree cells by visible slot. The model can keep the same rows (and the
    // same visible count) while a slot refers to a different persistent index.
    void publishOrder()
    {
        executeDelayedItemsLayout();
        QAccessibleTableModelChangeEvent reset(this, QAccessibleTableModelChangeEvent::ModelReset);
        if (QAccessible::isActive()) {
            QAccessible::updateAccessibility(&reset);
        } else if (auto *view = QAccessible::queryAccessibleInterface(this); view && view->tableInterface()) {
            // Without a platform bridge Qt skips modelChange, but an
            // in-process reader can still hold cells from the last filter.
            view->tableInterface()->modelChange(&reset);
        }
    }
};
