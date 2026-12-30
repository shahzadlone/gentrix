#pragma once

#include "fetch.h"
#include <QFileInfo>
#include <QFileSystemWatcher>
#include <utility>

// Notifications are hints only. The adjacent client checks the private
// directory, lock and seal. Never use a provider query as the watched read.
class PrivateWatch final : public QObject {
public:
    using Report = std::function<void(const QJsonObject &, bool)>;
    PrivateWatch(QObject *owner, QString name, QStringList command, Report report, QByteArray input = {})
        : QObject(owner), name(std::move(name)), command(std::move(command)), report(std::move(report)), input(std::move(input))
    {
        auto state = qEnvironmentVariable("XDG_STATE_HOME");
        if (state.isEmpty())
            state = QDir::homePath() + "/.local/state";
        dir = state + "/gentrix-desktop";
        timer.setSingleShot(true);
        connect(&timer, &QTimer::timeout, this, &PrivateWatch::read);
        connect(&watch, &QFileSystemWatcher::directoryChanged, this, [this] { request(); });
        connect(&watch, &QFileSystemWatcher::fileChanged, this, [this] { request(); });
        request();
    }

    void request()
    {
        dirty = true;
        if (!running)
            timer.start(250);
    }

private:
    bool arm()
    {
        if (!QDir::isAbsolutePath(dir) || QFileInfo(dir).isSymLink() ||
            (!watch.directories().contains(dir) && !watch.addPath(dir)))
            return false;
        const auto file = dir + '/' + name;
        const QFileInfo info(file);
        return !info.exists() || (!info.isSymLink() && info.isFile() &&
                                  (watch.files().contains(file) || watch.addPath(file)));
    }

    void read()
    {
        // Watch the directory for atomic replacements and the file for
        // in-place damage. The first lookup may create the private directory.
        const bool armed = arm();
        dirty = false;
        running = true;
        fetch(this, command, [this, armed](const QJsonObject &data) {
            running = false;
            if (dirty || (!armed && arm()))
                return request();
            report(data, armed);
        }, input);
    }

    const QString name;
    const QStringList command;
    const Report report;
    const QByteArray input;
    QString dir;
    QFileSystemWatcher watch;
    QTimer timer;
    bool dirty = false, running = false;
};
