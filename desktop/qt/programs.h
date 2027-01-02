#pragma once

#include <QByteArray>
#include <QJsonObject>
#include <QList>
#include <QString>
#include <functional>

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
void chooseProgram(QWidget *parent, const QJsonObject &layout, const QString &space,
                   std::function<void(QString operation, QString review, QByteArray body)> start,
                   AgentChoices *agents = nullptr);
