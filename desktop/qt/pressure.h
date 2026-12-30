#pragma once

#include <QJsonObject>
#include <QToolButton>

// One non-interrupting warning surface per workspace, never per terminal.
class PressureNotice final : public QToolButton {
    Q_OBJECT
public:
    PressureNotice();
    void follow(const QJsonObject &instance);
    bool receive(const QJsonObject &instance, const QJsonObject &data);
    void inspect(QWidget *parent);
    const QJsonObject &report() const { return snapshot; }
    bool current() const { return verified; }

signals:
    void changed();

private:
    void next();
    QJsonObject owner, snapshot;
    QObject *subscription = nullptr;
    bool verified = false;
};
