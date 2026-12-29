#pragma once

#include <QIcon>
#include <QJsonObject>
#include <QStringList>
#include <functional>

class QWidget;

// A private route identifies the original occupant, not a title or a slot.
struct Ticket {
    QString space, tab, task;
    QJsonObject target;
    QString revision;
    QString pane() const { return target["pane"].toString(); }
    bool operator==(const Ticket &) const = default;
};

using PreviewMap = std::function<QIcon(const QJsonObject &, const QString &)>;
void searchTasks(QWidget *parent, const QString &keeper, const QString &filter, const QStringList &recent,
                 PreviewMap map, std::function<void(Ticket, QString)> jump);
void showEvidence(QWidget *parent, const Ticket &ticket, const QString &reason);
