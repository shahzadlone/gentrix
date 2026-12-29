#pragma once

#include <QCoreApplication>
#include <QDir>
#include <QJsonDocument>
#include <QJsonObject>
#include <QProcess>
#include <QTimer>
#include <functional>

// JSON lookups, local reminders and explicit temporary or reviewed opens.
// Never wait on close, deliver to another window or retry a missing reply.
// An empty result after dispatch is uncertain, not a rejected launch.
inline void fetch(QObject *owner, const QStringList &args, std::function<void(QJsonObject)> done,
                  const QByteArray &input = {})
{
    auto *client = new QProcess(QCoreApplication::instance());
    client->setWorkingDirectory(QDir::homePath());
    if (input.isEmpty())
        client->setStandardInputFile(QProcess::nullDevice());
    client->setStandardErrorFile(QProcess::nullDevice());
    QObject::connect(owner, &QObject::destroyed, client, &QProcess::kill);
    QObject::connect(client, &QProcess::readyReadStandardOutput, client, [client] {
        if (client->bytesAvailable() > 2 * 1024 * 1024)
            client->kill();
    });
    QObject::connect(client, &QProcess::finished, client, &QObject::deleteLater);
    QObject::connect(client, &QProcess::finished, owner, [client, done](int code, QProcess::ExitStatus state) {
        const auto body = state == QProcess::NormalExit && client->bytesAvailable() <= 2 * 1024 * 1024
            ? QJsonDocument::fromJson(client->readAllStandardOutput()).object() : QJsonObject();
        // Inspect also prints a typed refusal on an unsuccessful exit.
        done(!code || (body.size() == 1 && body["refused"].isString()) ? body : QJsonObject());
    });
    QObject::connect(client, &QProcess::errorOccurred, client, [client](QProcess::ProcessError error) {
        if (error == QProcess::FailedToStart)
            client->deleteLater();
    });
    QObject::connect(client, &QProcess::errorOccurred, owner, [done](QProcess::ProcessError error) {
        if (error == QProcess::FailedToStart)
            done({});
    });
    QTimer::singleShot(8000, client, &QProcess::kill);
    client->start(QCoreApplication::applicationDirPath() + "/gentrix", args);
    if (!input.isEmpty()) {
        client->write(input);
        client->closeWriteChannel();
    }
}
