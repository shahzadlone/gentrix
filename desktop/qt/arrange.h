#pragma once

#include <QIcon>
#include <QSplitter>
#include <functional>

QSplitter *makeDivider(Qt::Orientation axis, QWidget *page, std::function<void(QSplitter *)> committed);
void moveDivider(QSplitter *branch, int percent);
class QDialog;
struct SplitPlan {
    QString anchor, side;
    int percent = 50;
    bool floating = false; // Local projection; side and percent describe the retained dock seat.
};

struct SplitSource {
    QString tab, pane, label;
};

QDialog *chooseSplit(QWidget *parent, const QString &space, const QString &tab, const QString &pane,
                     const QString &project, const QString &best, std::function<QIcon(const QString &, int)> preview,
                     const QList<SplitSource> &existing, std::function<void(SplitPlan, SplitSource, bool)> commit,
                     const QString &selected, const class KeyTable &keys);
