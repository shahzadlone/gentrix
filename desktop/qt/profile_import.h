#pragma once

#include "filtered_tree.h"

#include <QByteArray>
#include <QStringList>
#include <functional>

class QJsonArray;
class QJsonObject;
class QJsonValue;
class QLabel;
class QPushButton;
class QWidget;

// Use the same controls and value notation in both stages of profile review.
namespace ProfileUi {
QPushButton *button(const QString &id, const QString &text);
QLabel *label(const QString &id);
FilteredTree *table(const QString &id, const QString &name, const QStringList &columns);
QString displayValue(const QJsonValue &value);
QString localReadiness(const QJsonObject &appearance, const QJsonArray &notes);
}

void importSettings(QWidget *parent, const QByteArray &source, std::function<void(const QByteArray &)> staged);
void migrateProfile(QWidget *parent, const QByteArray &source, std::function<void(const QByteArray &)> staged);
void reviewMigratedSettings(QWidget *parent, const QByteArray &source, const QByteArray &reply,
                            std::function<void(const QByteArray &)> staged);
