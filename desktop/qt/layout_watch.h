#pragma once

#include "gentrix.h"

#include <QSocketNotifier>
#include <QString>
#include <unistd.h>
#include <utility>

// One outstanding wait per displayed snapshot. Closing the socket cancels
// the worker. EOF is a lost watch, never a successful layout observation.
class LayoutWatch final : public QObject {
public:
    ~LayoutWatch() override { stop(); }

    template<class F> void arm(const QString &keeper, quint64 revision, qsizetype unavailable, F notify)
    {
        if (socket) return;
        const auto id = keeper.toLatin1();
        const int fd = gx_watch_layout(reinterpret_cast<const uint8_t *>(id.constData()), id.size(), revision, unavailable);
        if (fd < 0) return notify(false);
        socket = new QSocketNotifier(fd, QSocketNotifier::Read, this);
        connect(socket, &QSocketNotifier::activated, this, [this, fd, notify = std::move(notify)] {
            char token;
            const bool changed = ::read(fd, &token, 1) == 1 && token == 1;
            stop();
            notify(changed);
        });
    }

private:
    void stop()
    {
        if (!socket) return;
        socket->setEnabled(false);
        ::close(int(socket->socket()));
        socket->deleteLater();
        socket = nullptr;
    }

    QSocketNotifier *socket = nullptr;
};
