#pragma once

#include <QHash>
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

// Frozen on opening Search, never sent to the coordinator.
struct WindowNames {
    struct Report {
        QJsonObject target;
        QString title;
    };
    QHash<QString, QString> tabs;
    QHash<QString, Report> panes;
};

using PreviewMap = std::function<QIcon(const QJsonObject &, const QString &)>;
void searchTasks(QWidget *parent, const QString &keeper, const QString &filter, const QStringList &recent,
                 WindowNames names, PreviewMap map, std::function<void(Ticket, QString)> jump);
void showEvidence(QWidget *parent, const Ticket &ticket, const QString &reason);
