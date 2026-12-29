#pragma once

#include <QCoreApplication>
#include <QDialog>
#include <QDir>
#include <QJsonDocument>
#include <QJsonObject>
#include <QProcess>
#include <QTimer>
#include <functional>

// For JSON lookups only. Closing the dialog must never wait for a client or
// let a late answer act on a replacement window. No implicit retry.
inline void fetch(QDialog *dialog, const QStringList &args, std::function<void(QJsonObject)> done)
{
    auto *client = new QProcess(QCoreApplication::instance());
    client->setWorkingDirectory(QDir::homePath());
    client->setStandardInputFile(QProcess::nullDevice());
    client->setStandardErrorFile(QProcess::nullDevice());
    QObject::connect(dialog, &QObject::destroyed, client, &QProcess::kill);
    QObject::connect(client, &QProcess::readyReadStandardOutput, client, [client] {
        if (client->bytesAvailable() > 2 * 1024 * 1024)
            client->kill();
    });
    QObject::connect(client, &QProcess::finished, client, &QObject::deleteLater);
    QObject::connect(client, &QProcess::finished, dialog, [client, done](int code, QProcess::ExitStatus state) {
        const auto body = state == QProcess::NormalExit && client->bytesAvailable() <= 2 * 1024 * 1024
            ? QJsonDocument::fromJson(client->readAllStandardOutput()).object() : QJsonObject();
        // Inspect also prints a typed refusal on an unsuccessful exit.
        done(!code || (body.size() == 1 && body["refused"].isString()) ? body : QJsonObject());
    });
    QObject::connect(client, &QProcess::errorOccurred, client, [client](QProcess::ProcessError error) {
        if (error == QProcess::FailedToStart)
            client->deleteLater();
    });
    QObject::connect(client, &QProcess::errorOccurred, dialog, [done](QProcess::ProcessError error) {
        if (error == QProcess::FailedToStart)
            done({});
    });
    QTimer::singleShot(8000, client, &QProcess::kill);
    client->start(QCoreApplication::applicationDirPath() + "/gentrix", args);
}
