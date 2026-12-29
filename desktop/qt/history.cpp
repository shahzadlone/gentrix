#include "history.h"

#include <QJsonDocument>
#include <QSocketNotifier>
#include <cerrno>
#include <unistd.h>
#include <utility>

HistoryRead *HistoryRead::start(QObject *parent, GxView *view, quint64 frame)
{
    const int fd = gx_history(view, frame);
    return fd < 0 ? nullptr : new HistoryRead(parent, fd);
}

HistoryRead::HistoryRead(QObject *parent, int fd)
    : QObject(parent), fd(fd), notifier(new QSocketNotifier(fd, QSocketNotifier::Read, this))
{
    connect(notifier, &QSocketNotifier::activated, this, &HistoryRead::receive);
}

HistoryRead::~HistoryRead()
{
    notifier->setEnabled(false);
    ::close(fd);
}

void HistoryRead::receive()
{
    char bytes[32768];
    for (;;) {
        const auto n = ::read(fd, bytes, sizeof(bytes));
        if (n < 0 && errno == EINTR)
            continue;
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK))
            return;
        if (n <= 0 || pending.size() + n > 8 * 1024 * 1024) {
            if (n != 0)
                pending.clear();
            break;
        }
        pending.append(bytes, n);
    }
    notifier->setEnabled(false);
    deleteLater();
    auto data = std::move(pending);
    if (data == "changed") {
        emit finished({}, "Screen only · Output changed before history loaded", false);
        return;
    }
    const bool gap = data.endsWith('~');
    QJsonDocument doc;
    if (gap || data.endsWith('+')) {
        data.chop(1);
        doc = QJsonDocument::fromJson(data);
    }
    if (!doc.isArray()) {
        emit finished({}, "Screen only · History unavailable", false);
        return;
    }
    const auto rows = doc.array();
    emit finished(rows, QString("Screen + %1 history rows").arg(rows.size()) +
                        (gap ? " · Earlier output lost" : ""), true);
}
