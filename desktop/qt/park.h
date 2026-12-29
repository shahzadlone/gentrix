#pragma once
#include <QStringList>
#include <functional>

class QWidget;
class QJsonObject;

void reviewEnd(QWidget *parent, const QJsonObject &tab, const QString &space);

void reviewPark(QWidget *parent, const QString &tab, const QString &revision, const QStringList &panes,
                std::function<void(QString duration)> confirm);
