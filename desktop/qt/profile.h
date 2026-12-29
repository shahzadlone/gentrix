#pragma once
#include <functional>

class QObject;
class QString;
class QWidget;
class QJsonObject;

void openProfile(QWidget *parent, std::function<void(const QJsonObject &)> applied);

// The returned function requests a fresh read even if file watching failed.
std::function<void()> watchProfile(QObject *parent, std::function<bool()> blocked,
                                   std::function<void(const QJsonObject &, const QString &)> result);
