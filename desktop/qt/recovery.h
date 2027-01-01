#pragma once

#include "review_log.h"
#include "search.h"
#include <QJsonArray>

QString savedThrough(const QJsonObject &checkpoint);
QString bootComparison(const QJsonObject &original, const QJsonObject &current);
bool launchTarget(const QJsonObject &target, const QJsonObject &instance);
QString scopeEvidence(const QJsonObject &record);
void inspectOwnerLoss(QWidget *parent, const Ticket &ticket, const QJsonObject &program);
struct DockedProportions {
    QJsonObject intent;
    QJsonArray branches; // Review only; never saved with focus.
};
void reviewRecoveryFocus(QWidget *parent, const Ticket &candidate = {}, const OutputAnchor &held = {}, const DockedProportions &dividers = {});
void inspectRecoveryFolder(QWidget *parent, const QJsonObject &instance, const Ticket &origin, const ReviewLog &record = {},
                           std::function<void(const QString &)> report = {});
enum class TaskReference { Folder, History };
void saveTaskReference(QDialog *owner, TaskReference kind, const ReviewLog &record, const QJsonObject &request,
                       const QString &token, class QLabel *status, std::function<void(bool)> done);
struct RecoveryLaunch {
    QJsonObject instance;
    std::function<void(QStringList)> start;
};
void inspectRecovery(QWidget *parent, const QJsonObject &checkpoint, PreviewMap map, RecoveryLaunch launch,
                     const QJsonObject &selected = {});
void inspectEarlierLayouts(QWidget *parent, const QJsonObject &instance, const QJsonObject &index, PreviewMap map, bool remember);
struct LayoutRequest {
    QString operation, action;
    static LayoutRequest address(QStringList &command, const QJsonObject &owner);
    static bool arrangementAccepted(const QStringList &command, const QJsonObject &owner, const QJsonObject &result);
};
void inspectOperations(QWidget *parent, const QJsonObject &instance, bool blocked, bool readOnly, const QList<LayoutRequest> &recent = {});
std::function<void()> watchReminders(QObject *owner, std::function<void(int, bool)> report);
