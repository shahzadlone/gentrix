#pragma once

#include <QByteArray>
#include <QJsonObject>
#include <QStringList>
#include <functional>

class QDialog;

// Never pass a publication command. Closing the editor cancels the read.
void requestDraft(QDialog *dialog, const QStringList &args, const QByteArray &input,
                  std::function<void(const QJsonObject &, const QString &)> result);
