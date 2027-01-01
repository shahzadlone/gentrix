#pragma once

#include <QAccessible>
#include <QTreeWidget>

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
