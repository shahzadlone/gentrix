#pragma once

#include "search.h"

struct DeskCommand;

// Empty ticket: keeper only. Space without a task: an empty canvas, never
// a request to pick the first occupant. Empty reply: scope not verified.
void discoverMethods(QWidget *parent, const QJsonObject &instance, const Ticket &ticket,
                     std::function<void(QJsonObject)> done);

// Saved references may point into an earlier keeper. Only the lookup is
// current; never copy a method or extra fields from an unrelated example.
inline bool exactReference(const QJsonObject &read, const QString &name, const QJsonObject &instance,
                           const QString &task, const QJsonObject &target)
{
    if ((name != "layout.folder" && name != "gents.link") || task.isEmpty()) return false;
    const QJsonObject pin{{"instance", instance}, {"task", task}, {"target", target}};
    return read == QJsonObject{{"version", 1}, {"capability", name}, {"scope", QJsonObject{{"reference", pin}}}};
}

inline bool exactReceipt(const QJsonObject &read, const QJsonObject &instance, const QString &id)
{
    if (id.isEmpty() || instance.isEmpty()) return false;
    const QJsonObject pin{{"instance", instance}, {"id", id}};
    return read == QJsonObject{{"version", 1}, {"capability", "operation.receipt"}, {"scope", QJsonObject{{"operation", pin}}}};
}

struct ActionScope {
    QJsonObject instance;
    QString layoutRevision;
    Ticket ticket;
    QString project;
    bool readOnly;
    QString inspectorPin;
    bool hostAllowed;
    QString incomingSide;
};

void explainCommand(QWidget *parent, const DeskCommand &command, bool setting, ActionScope scope);
