#include "draft_request.h"

#include <QCoreApplication>
#include <QDialog>
#include <QDir>
#include <QJsonDocument>
#include <QProcess>
#include <QTimer>

void requestDraft(QDialog *dialog, const QStringList &args, const QByteArray &input,
                  std::function<void(const QJsonObject &, const QString &)> result)
{
    auto *proc = new QProcess(QCoreApplication::instance());
    proc->setWorkingDirectory(QDir::homePath());
    QObject::connect(dialog, &QDialog::rejected, proc, &QProcess::kill);
    QObject::connect(dialog, &QObject::destroyed, proc, &QProcess::kill);
    QObject::connect(proc, &QProcess::started, proc, [proc, input] {
        proc->write(input);
        proc->closeWriteChannel();
    });
    QObject::connect(proc, &QProcess::errorOccurred, proc, [proc](QProcess::ProcessError error) {
        if (error == QProcess::FailedToStart)
            proc->deleteLater();
    });
    QObject::connect(proc, &QProcess::errorOccurred, dialog, [result](QProcess::ProcessError error) {
        if (error == QProcess::FailedToStart)
            result({}, "Cannot start the adjacent gentrix client.");
    });
    QObject::connect(proc, &QProcess::finished, proc, &QObject::deleteLater);
    QObject::connect(proc, &QProcess::finished, dialog, [proc, dialog, result](int code, QProcess::ExitStatus status) {
        if (!dialog->isVisible())
            return;
        if (code || status != QProcess::NormalExit) {
            const auto error = QString::fromUtf8(proc->readAllStandardError()).trimmed();
            result({}, error.isEmpty() ? "No confirmed response. Draft unchanged." : error);
        } else {
            result(QJsonDocument::fromJson(proc->readAllStandardOutput()).object(), {});
        }
    });
    QTimer::singleShot(5000, proc, &QProcess::kill);
    proc->start(QCoreApplication::applicationDirPath() + "/gentrix", QStringList{"config"} + args);
}
