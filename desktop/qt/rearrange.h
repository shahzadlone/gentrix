#pragma once

#include <QHash>
#include <QIcon>
#include <QJsonObject>
#include <QStringList>
#include <functional>

class QWidget;
class QToolButton;

struct GripHost {
    QWidget *page;
    const QString &revision;
    const QHash<QString, QWidget *> &leaves;
    const std::function<void(QStringList)> &commit;
    const std::function<void(QString, QString)> &transfer;
};

QToolButton *makeGrip(const QString &pane);
void placeGrip(QToolButton *grip, const GripHost *host);

void reviewArrangement(QWidget *parent, const QJsonObject &tab, const QString &pane, const QString &initial,
                       const std::function<QIcon(const QJsonObject &, const QString &)> &diagram,
                       std::function<void(QStringList)> apply);
