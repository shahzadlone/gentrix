#pragma once

#include "search.h"

// A completed leader with drained output is not an interruption notice.
// Its owner evidence remains available in the full Activity snapshot.
inline bool interruptedWork(const QJsonObject &program)
{
    return program["ownerLoss"].isObject() && (program["exit"].isNull() || !program["eof"].toBool());
}

using DismissInterruptions = std::function<void(const QStringList &runs)>;
using ActivityHold = std::function<bool(QDialog *, const Ticket &, const QJsonObject &)>;
void openActivity(QWidget *parent, const QJsonObject &instance, const QJsonObject &keys,
                  std::function<void(Ticket)> jump, std::function<QWidget *(const Ticket &)> control,
                  ActivityHold review, DismissInterruptions dismiss);
