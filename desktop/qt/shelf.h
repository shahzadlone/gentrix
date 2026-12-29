#pragma once

#include <QIcon>
#include <QJsonObject>
#include <functional>

class QWidget;

void showShelf(QWidget *parent, const QJsonObject &layout, const QString &space,
               const std::function<QIcon(const QJsonObject &)> &map,
               std::function<void(QJsonObject)> recover, std::function<void(QJsonObject)> end);
