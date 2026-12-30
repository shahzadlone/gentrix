#pragma once

#include "search.h"

QString savedThrough(const QJsonObject &checkpoint);
QString scopeEvidence(const QJsonObject &record);
void inspectOwnerLoss(QWidget *parent, const Ticket &ticket, const QJsonObject &program);
void reviewRecoveryFocus(QWidget *parent, const Ticket &candidate = {}, const OutputAnchor &held = {});
void inspectRecoveryFolder(QWidget *parent, const QJsonObject &instance, const Ticket &origin, bool writable);
struct RecoveryLaunch {
    QJsonObject instance;
    std::function<void(QStringList)> start;
};
void inspectRecovery(QWidget *parent, const QJsonObject &checkpoint, PreviewMap map, RecoveryLaunch launch);
void inspectEarlierLayouts(QWidget *parent, const QJsonObject &instance, const QJsonObject &index, PreviewMap map, bool remember);
struct HoldRequest {
    QString operation;
    bool recovering;
};
void inspectOperations(QWidget *parent, const QJsonObject &instance, bool blocked, bool readOnly, const QList<HoldRequest> &holds = {});
std::function<void()> watchReminders(QObject *owner, std::function<void(int, bool)> report);
