#pragma once

#include <QJsonObject>
#include <QObject>
#include <QQueue>
#include <functional>

class QDialog;

// One sequence per desk. A second startup must not consume the first one's
// layout revision between creating an empty space and placing its shell.
class SpaceStarts final : public QObject {
    Q_OBJECT
public:
    using QObject::QObject;
    bool full() const { return pending.size() >= 8; }
    bool busy() const { return !pending.isEmpty(); }
    QString status() const;
    void remember(const QJsonObject &instance, const QString &mode);
    QString recent(const QJsonObject &instance) const;
    void submit(const QJsonObject &instance, const QString &name, const QString &review);

signals:
    void changed();
    void settingsChanged(const QJsonObject &instance, const QString &review);

private:
    struct Request {
        QJsonObject instance;
        QString name, review;
    };
    void dispatch();
    QQueue<Request> pending;
    QString last;
    QJsonObject recentOwner;
    QString recentMode;
};

void showSpaceDrafts(QDialog *parent, const QJsonObject &instance, bool empty, std::function<void(QString)> reopen);
