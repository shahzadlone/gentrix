#pragma once

class QWidget;
class QJsonObject;
class QString;

void watchActivity(QWidget *desk, const QJsonObject &instance, const QString &cursor);
