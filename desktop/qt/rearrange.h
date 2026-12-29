#pragma once

#include <QIcon>
#include <QJsonObject>
#include <QStringList>
#include <functional>

class QWidget;

void reviewArrangement(QWidget *parent, const QJsonObject &tab, const QString &pane, const QString &initial,
                       const std::function<QIcon(const QJsonObject &, const QString &)> &diagram,
                       std::function<void(QStringList)> apply);
