#pragma once

#include "gentrix.h"
#include <QJsonArray>
#include <QObject>

class QSocketNotifier;
class QWidget;

// One complete prefix for an exact held cut, or a reason why there is none.
// Destruction closes the reader and cancels outstanding pages.
class HistoryRead final : public QObject {
    Q_OBJECT
public:
    static HistoryRead *start(QObject *parent, GxView *view, quint64 frame, uint8_t scope = GX_HISTORY);
    static void inspectLink(QWidget *parent, GxView *view, quint64 frame, int row, int column);
    ~HistoryRead() override;

signals:
    void finished(const QJsonArray &rows, const QString &coverage, bool available);

private:
    enum class Kind { History, Marked, Link };
    HistoryRead(QObject *parent, int fd, Kind kind);
    Kind kind;
    void receive();
    int fd;
    QByteArray pending;
    QSocketNotifier *notifier;
};
