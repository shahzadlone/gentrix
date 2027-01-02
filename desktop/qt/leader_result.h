#pragma once

#include <QJsonValue>
#include <QString>

// Only a recorded wait result belongs here. A stop receipt is not an exit,
// and a negative result identifies the signal, not who sent it.
inline QString leaderResult(const QJsonValue &result)
{
    if (!result.isDouble()) return QStringLiteral("No leader exit observed");
    const auto code = result.toInteger();
    return code < 0 ? QString("Leader ended by signal %1").arg(-code) : QString("Leader exited (%1)").arg(code);
}

inline QString shortLeaderResult(const QJsonValue &result)
{
    if (!result.isDouble()) return QStringLiteral("No exit observed");
    const auto code = result.toInteger();
    return code < 0 ? QString("Signal %1").arg(-code) : QString("Exited (%1)").arg(code);
}
