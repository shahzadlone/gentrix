#pragma once

#include <QByteArray>
#include <functional>

class QWidget;
class QJsonObject;

void checkShortcuts(QWidget *parent, const QJsonObject &keyboard, const QString &scope);

// Returns only the edited source to the parent Settings review. No save here.
void editShortcuts(QWidget *parent, const QByteArray &source, std::function<void(const QByteArray &)> staged);
void reviewMigratedShortcuts(QWidget *parent, const QByteArray &source, const QByteArray &reply,
                             std::function<void(const QByteArray &)> staged);
