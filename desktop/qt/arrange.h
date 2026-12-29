#pragma once

#include <QIcon>
#include <QSplitter>
#include <functional>

QSplitter *makeDivider(Qt::Orientation axis, QWidget *page, std::function<void(QSplitter *)> committed);
void moveDivider(QSplitter *branch, int percent);
void chooseSplit(QWidget *parent, const QString &space, const QString &tab, const QString &pane,
                 const QString &project, const std::function<QIcon(const QString &)> &preview,
                 std::function<void(QString)> launch, const QString &selected, const class KeyTable &keys);
