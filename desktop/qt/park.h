#pragma once
#include <QStringList>
#include <functional>

class QWidget;

void reviewPark(QWidget *parent, const QString &tab, const QString &revision, const QStringList &panes,
                std::function<void(QString duration)> confirm);
