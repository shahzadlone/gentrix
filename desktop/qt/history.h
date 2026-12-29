#pragma once

#include "gentrix.h"
#include <QJsonArray>
#include <QObject>

class QSocketNotifier;

// One complete prefix for an exact held cut, or a reason why there is none.
// Destruction closes the reader and cancels outstanding pages.
class HistoryRead final : public QObject {
    Q_OBJECT
public:
    static HistoryRead *start(QObject *parent, GxView *view, quint64 frame);
    ~HistoryRead() override;

signals:
    void finished(const QJsonArray &rows, const QString &coverage, bool available);

private:
    HistoryRead(QObject *parent, int fd);
    void receive();
    int fd;
    QByteArray pending;
    QSocketNotifier *notifier;
};
