#pragma once

#include <QJsonObject>
#include <QSet>
#include <QToolButton>
#include <functional>

// One non-interrupting warning surface per workspace, never per terminal.
class PressureNotice final : public QToolButton {
    Q_OBJECT
public:
    explicit PressureNotice(bool writable = false);
    const bool writable;
    void follow(const QJsonObject &instance);
    bool receive(const QJsonObject &instance, const QJsonObject &data);
    void inspect(QWidget *parent);
    const QJsonObject &report() const { return snapshot; }
    const QJsonObject &instance() const { return owner; }
    bool checking() const { return connecting; }
    bool canInspect() const { return attempted && !owner.isEmpty(); }
    bool current() const { return verified; }
    bool sharedPressure() const { return !sharedEpisodes.isEmpty(); }
    // A read-only desk supplies no stop route. The final predicate stays
    // bound to this warning and the same member through confirmation.
    std::function<bool(QWidget *, const QString &, std::function<bool()>)> reviewStop;

signals:
    void changed();

private:
    void next();
    QJsonObject owner, snapshot;
    QSet<QString> sharedEpisodes;
    QObject *subscription = nullptr;
    bool verified = false;
    bool connecting = false;
    bool attempted = false;
};
