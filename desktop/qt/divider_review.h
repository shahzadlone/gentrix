#pragma once

#include <QPointer>
#include <QSplitter>
#include <functional>
#include <utility>

// Physical left/right or top/bottom, independent of incoming side.
QJsonValue visibleDivider(const QSplitter *split);

struct DividerSize {
    QPointer<QSplitter> split;
    QList<int> sizes;
};

// Parent before descendant. Valid only for this projection of the tree.
using DividerSizes = QList<DividerSize>;
QDialog *reviewFocusShare(QWidget *desk, QWidget *root, QWidget *active, QSplitter *initial,
                          std::function<void(const DividerSizes &)> apply);
// Local grant generations, never included in the displayed proposal.
using DividerFits = QHash<QWidget *, QString>;
enum class DividerMode { Balance, Emphasize, Share };
QDialog *reviewDividers(QWidget *page, const QString &windowId, const QJsonObject &tab, QWidget *root, QWidget *active,
                         DividerMode mode, QSplitter *initial,
                         DividerFits candidates, std::function<void(const DividerSizes &, const DividerFits &)> apply);
