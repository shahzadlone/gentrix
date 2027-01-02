#pragma once

#include <QCoreApplication>
#include <QDir>
#include <QJsonDocument>
#include <QJsonObject>
#include <QProcess>
#include <QTimer>
#include <functional>

enum class FetchLifetime { Bounded, Subscription };

// Keep the deadline, size ceiling and cancellation bound to the requester,
// even for large snapshots whose JSON is decoded on a worker.
template<class Receive>
void fetchOutput(QObject *owner, const QStringList &args, Receive done, const QByteArray &input,
                 int limit, FetchLifetime lifetime = FetchLifetime::Bounded)
{
    auto *client = new QProcess(QCoreApplication::instance());
    client->setWorkingDirectory(QDir::homePath());
    if (input.isEmpty())
        client->setStandardInputFile(QProcess::nullDevice());
    client->setStandardErrorFile(QProcess::nullDevice());
    QObject::connect(owner, &QObject::destroyed, client, &QProcess::kill);
    QObject::connect(client, &QProcess::readyReadStandardOutput, client, [client, limit] {
        if (client->bytesAvailable() > limit)
            client->kill();
    });
    QObject::connect(client, &QProcess::finished, client, &QObject::deleteLater);
    QObject::connect(client, &QProcess::finished, owner, [client, done, limit](int code, QProcess::ExitStatus state) {
        if (state == QProcess::NormalExit && client->bytesAvailable() <= limit)
            done(code, client->readAllStandardOutput());
        else done(-1, {});
    });
    QObject::connect(client, &QProcess::errorOccurred, client, [client](QProcess::ProcessError error) {
        if (error == QProcess::FailedToStart)
            client->deleteLater();
    });
    QObject::connect(client, &QProcess::errorOccurred, owner, [done](QProcess::ProcessError error) {
        if (error == QProcess::FailedToStart)
            done(-1, {});
    });
    // An idle subscription is cancellable through its owner and the read
    // end of its stdout pipe. All ordinary requests keep a finite deadline.
    if (lifetime == FetchLifetime::Bounded)
        QTimer::singleShot(8000, client, &QProcess::kill);
    client->start(QCoreApplication::applicationDirPath() + "/gentrix", args);
    if (!input.isEmpty()) {
        client->write(input);
        client->closeWriteChannel();
    }
}

// JSON lookups, local reminders and explicit temporary or reviewed opens.
// Never wait on close, deliver to another window or retry a missing reply.
// An empty result after dispatch is uncertain, not a rejected launch.
inline void fetch(QObject *owner, const QStringList &args, std::function<void(QJsonObject)> done,
                  const QByteArray &input = {}, FetchLifetime lifetime = FetchLifetime::Bounded)
{
    // A full portable map may be 4 MiB before review labels. A folder
    // sample can include three JSON-escaped paths for each of 64 tasks.
    // The OMP index may contain 128 pairs of JSON-escaped 4096-byte paths.
    const auto limit = (args.value(0) == "map" || args.value(0) == "search-folders" ? 8 :
                        args.value(0) == "omp" && args.value(1) == "references" ? 4 : 2) * 1024 * 1024;
    fetchOutput(owner, args, [done = std::move(done)](int code, const QByteArray &raw) {
        const auto body = QJsonDocument::fromJson(raw).object();
        // Inspect also prints a typed refusal on an unsuccessful exit.
        done(!code || (body.size() == 1 && body["refused"].isString()) ? body : QJsonObject());
    }, input, limit, lifetime);
}
