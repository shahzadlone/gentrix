#pragma once

#include <QJsonObject>
#include <QString>

// The CLI returns exact byte counts as decimal strings, including zero swap.
inline QString managedBudgetText(const QJsonObject &budget)
{
    const auto mib = [&budget](const char *key) {
        return QString::number(budget[key].toString().toULongLong() >> 20);
    };
    return QString("Managed shell · Reclaim %1 MiB · Limit %2 MiB · Swap limit %3 MiB\n"
                   "Separate terminal owner. No uncapped fallback.")
        .arg(mib("high"), mib("max"), mib("swap"));
}
