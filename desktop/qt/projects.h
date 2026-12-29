#pragma once

#include <QString>
#include <functional>

class QWidget;

void openProjects(QWidget *parent, const QString &space, const QString &spaceName,
                  bool writable, std::function<void(QString)> opened);
