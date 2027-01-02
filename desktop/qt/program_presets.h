#pragma once

#include <QJsonArray>
#include <QJsonObject>
#include <functional>

class QDialog;

namespace ProgramInput {
bool safeText(const QString &value);
bool programPath(const QString &path);
bool validArguments(const QJsonArray &args);
QString parseArguments(const QString &raw, QJsonArray &args);
QString argumentText(const QJsonArray &args);
QString executableDetails(const QJsonObject &data, bool reviewed);
} // namespace ProgramInput

using ProgramDraft = std::function<void(const QString &path, const QJsonArray &args, const QString &expectedVersion)>;
void showProgramPresets(QDialog *picker, ProgramDraft draft);
