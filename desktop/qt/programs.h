#pragma once

#include "tab_delivery.h"
#include <QByteArray>
#include <QJsonObject>
#include <QList>
#include <QString>
#include <functional>

class QDialog;
class QWidget;

// Only built-in labels and command names, never paths, arguments or grants.
struct AgentChoices {
    struct Item {
        QString command, name;
        bool operator==(const Item &) const = default;
    };
    QJsonObject owner;
    QList<Item> recent;
};

void showPrograms(QWidget *parent, const QJsonObject &instance);
using StartProgram = std::function<void(QString operation, QString review, QByteArray body, TabDelivery delivery)>;
struct ProgramSplit {
    QJsonObject placement;
    QString project;
    int percent = 50;
    bool floating = false;
};
QDialog *chooseProgram(QWidget *parent, const QJsonObject &layout, const QString &space, bool hasTab,
                       StartProgram start, AgentChoices *agents, const ProgramSplit &split = {});
