#pragma once

#include "search.h"
#include <QString>
#include <functional>

class QWidget;
class QJsonObject;

struct ProjectVisit {
    Ticket origin;
    QHash<QString, QString> names;
    PreviewMap map;
    std::function<void(Ticket)> jump;
};

void openProjects(QWidget *parent, const QString &space, const QString &spaceName, const QJsonObject &instance,
                  ProjectVisit visit, bool writable, std::function<void(QString)> openShell);
