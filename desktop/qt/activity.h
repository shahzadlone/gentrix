#pragma once

#include "search.h"
#include <QSet>

// Per desk window. The same run can change tabs; a new occupant never
// inherits a clearance. Only a verified Activity snapshot advances this cut.
struct ActivityCut {
    QJsonObject instance;
    QSet<QString> cleared, undo;
    QJsonObject listMove;
};

// A completed leader with drained output is not an interruption notice.
// Its owner evidence remains available in the full Activity snapshot.
inline bool interruptedWork(const QJsonObject &program)
{
    return program["ownerLoss"].isObject() && (program["exit"].isNull() || !program["eof"].toBool());
}

struct ActivityReading {
    Ticket selected;
    QString query, scope, state;
    SearchFilter::QueryRange range;
    TreePlace top;
    bool showCleared, cleared;
};

using DismissInterruptions = std::function<void(const QStringList &runs)>;
using ActivityHold = std::function<bool(QDialog *, const Ticket &, const QJsonObject &)>;
void openActivity(QWidget *parent, const QJsonObject &instance, const QJsonObject &keys,
                  std::optional<ActivityReading> returning, std::function<void(ActivityReading)> jump,
                  std::function<QWidget *(const Ticket &)> control,
                  ActivityHold review, DismissInterruptions dismiss, ActivityCut &cut);
