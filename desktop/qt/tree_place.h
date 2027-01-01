#pragma once

#include <QListWidget>
#include <QScrollBar>
#include <QTreeWidget>

// Never retain an index or a pixel address across a model reset. The model
// supplies a stable identity in column zero, independent of the active row.
struct TreePlace {
    QVariant key;
    int offset = 0, horizontal = 0;

    static TreePlace capture(QAbstractItemView *tree, int role = Qt::UserRole)
    {
        const auto top = tree->indexAt(QPoint(1, 0));
        if (!top.isValid()) return {};
        return {top.siblingAtColumn(0).data(role), -tree->visualRect(top).top(),
                tree->horizontalScrollBar()->value()};
    }

    void restore(QTreeView *tree, const QModelIndex &target) const
    {
        if (!target.isValid()) return;
        for (auto parent = target.parent(); parent.isValid(); parent = parent.parent())
            if (!tree->isExpanded(parent)) return;
        restorePosition(tree, target);
    }

    void restore(QListWidget *list, int role = Qt::UserRole) const
    {
        if (!key.isValid()) return;
        for (int i = 0; i < list->count(); ++i) {
            const auto *row = list->item(i);
            if (!row->isHidden() && row->data(role) == key) {
                restorePosition(list, list->indexFromItem(row));
                return;
            }
        }
    }

private:
    void restorePosition(QAbstractItemView *tree, const QModelIndex &target) const
    {
        tree->scrollTo(target, QAbstractItemView::PositionAtTop);
        auto *bar = tree->verticalScrollBar();
        const auto rect = tree->visualRect(target);
        bar->setValue(bar->value() + rect.top() + qBound(0, offset, qMax(0, rect.height() - 1)));
        tree->horizontalScrollBar()->setValue(horizontal);
    }

public:
    // Bounded, flat snapshots. Never reveal a filtered row or use its
    // successor as a substitute when the saved identity disappears.
    void restore(QTreeWidget *tree) const
    {
        if (!key.isValid()) return;
        for (int i = 0; i < tree->topLevelItemCount(); ++i) {
            const auto *row = tree->topLevelItem(i);
            if (!row->isHidden() && row->data(0, Qt::UserRole) == key) {
                restore(tree, tree->indexFromItem(row));
                return;
            }
        }
    }
};
