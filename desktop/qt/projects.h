#pragma once

#include <QString>
#include <functional>

class QWidget;
class QJsonObject;

void openProjects(QWidget *parent, const QString &space, const QString &spaceName,
                  const QJsonObject &instance, bool writable, std::function<void(QString)> openShell);
