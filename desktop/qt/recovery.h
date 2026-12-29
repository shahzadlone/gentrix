#pragma once

#include "search.h"

QString savedThrough(const QJsonObject &checkpoint);
void reviewRecoveryFocus(QWidget *parent, const Ticket &candidate = {});
void inspectRecovery(QWidget *parent, const QJsonObject &checkpoint, PreviewMap map);
void inspectOperations(QWidget *parent, const QJsonObject &instance, bool blocked, bool readOnly);
std::function<void()> watchReminders(QObject *owner, std::function<void(int, bool)> report);
