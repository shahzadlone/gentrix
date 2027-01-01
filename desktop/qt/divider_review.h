#pragma once

#include <QPointer>
#include <QSplitter>
#include <functional>

struct DividerSize {
    QPointer<QSplitter> split;
    QList<int> sizes;
};

// Parent before descendant. Valid only for this projection of the tree.
using DividerSizes = QList<DividerSize>;
enum class DividerMode { Balance, Emphasize, Share };
QDialog *reviewDividers(QWidget *page, QWidget *root, QWidget *active, DividerMode mode, QSplitter *initial,
                         std::function<void(const DividerSizes &, const DividerSizes &)> apply);
