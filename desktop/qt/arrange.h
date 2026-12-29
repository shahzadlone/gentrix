#pragma once

#include <QIcon>
#include <QSplitter>
#include <functional>

QSplitter *makeDivider(Qt::Orientation axis, QWidget *page, std::function<void(QSplitter *)> committed);
void moveDivider(QSplitter *branch, int percent);
class QDialog;
QDialog *chooseSplit(QWidget *parent, const QString &space, const QString &tab, const QString &pane,
                     const QString &project, const QString &best, std::function<QIcon(const QString &, int)> preview,
                     std::function<void(QString, int)> launch, const QString &selected, const class KeyTable &keys);
