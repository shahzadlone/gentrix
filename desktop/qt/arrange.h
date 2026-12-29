#pragma once

#include <QIcon>
#include <QSplitter>
#include <functional>

QSplitter *makeDivider(Qt::Orientation axis, QWidget *page);
void chooseSplit(QWidget *parent, const QString &space, const QString &tab, const QString &pane,
                 const QString &project, const std::function<QIcon(const QString &)> &preview,
                 std::function<void(QString)> launch);
