#pragma once

#include <QJsonDocument>
#include <QJsonObject>
#include <QString>

bool canonicalId(const QString &text);
bool launchTarget(const QJsonObject &target, const QJsonObject &instance);

// One announcement per adjacent launch client. It identifies a saved
// reminder, not a reservation, a live pane or permission to request input.
struct LaunchProgress {
    QString operation, space, kind;
    QJsonObject instance;

    bool read(QByteArray &errors, const QString &expected, const QJsonObject &owner = {}, const QString &destination = {})
    {
        if (!operation.isEmpty()) return false;
        // A space creation can report its separate operation first. Keep
        // ordinary diagnostics intact and wait for a complete JSON line.
        for (qsizetype start = 0; start < errors.size();) {
            const auto end = errors.indexOf('\n', start);
            if (end < 0) break;
            if (errors.at(start) == '{' && end - start <= 512) {
                const auto line = QJsonDocument::fromJson(errors.mid(start, end - start)).object();
                const auto entry = line["launchPending"].toObject();
                const auto id = entry["operation"].toString(), target = entry["space"].toString();
                const auto peer = entry["instance"].toObject();
                if (line.size() == 1 && entry.size() == 4 && entry["kind"] == expected &&
                    canonicalId(id) && canonicalId(target) && peer.size() == 2 &&
                    canonicalId(peer["keeper"].toString()) && canonicalId(peer["boot"].toString()) &&
                    (owner.isEmpty() || owner == peer) && (destination.isEmpty() || destination == target)) {
                    operation = id;
                    space = target;
                    kind = expected;
                    instance = peer;
                    errors.remove(start, end - start + 1);
                    return true;
                }
            }
            start = end + 1;
        }
        return false;
    }

    bool matches(const QJsonObject &result, const QString &destination, const QJsonObject &owner) const
    {
        return !operation.isEmpty() && operation == result["operation"] && space == destination && instance == owner &&
               launchTarget(result["target"].toObject(), owner);
    }

    QString description() const
    {
        const QString action = kind == "initial" ? "First shell" : kind == "split" ? "Split" :
                               kind == "space" ? "New space shell" : "New tab";
        return action + " pending · Operation " + operation + " · Not yet confirmed";
    }
};
