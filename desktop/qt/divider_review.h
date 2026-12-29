#pragma once

#include <QSplitter>
#include <functional>

struct DividerSize {
    QSplitter *split;
    QList<int> sizes;
};

// Parent before descendant. Valid only for this projection of the tree.
using DividerSizes = QList<DividerSize>;
QDialog *reviewDividers(QWidget *page, QWidget *root, QWidget *active, bool emphasize,
                         std::function<void(const DividerSizes &, const DividerSizes &)> apply);
