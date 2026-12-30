#pragma once

#include "search.h"

struct DeskCommand;

// Empty ticket: keeper only. Space without a task: an empty canvas, never
// a request to pick the first occupant. Empty reply: scope not verified.
void discoverMethods(QWidget *parent, const QJsonObject &instance, const Ticket &ticket,
                     std::function<void(QJsonObject)> done);

struct ActionScope {
    QJsonObject instance;
    QString layoutRevision;
    Ticket ticket;
    QString project;
    bool readOnly;
    QString inspectorPin;
};

void explainCommand(QWidget *parent, const DeskCommand &command, bool setting, ActionScope scope);
