#pragma once

#include <QHash>
#include <QIcon>
#include <QJsonObject>
#include <QStringList>
#include <functional>

class QWidget;
class QToolButton;

QToolButton *makeGrip(QWidget *page, const QString &pane, const QString &revision,
                      const QHash<QString, QWidget *> &leaves, std::function<void(QStringList)> commit);

void reviewArrangement(QWidget *parent, const QJsonObject &tab, const QString &pane, const QString &initial,
                       const std::function<QIcon(const QJsonObject &, const QString &)> &diagram,
                       std::function<void(QStringList)> apply);
