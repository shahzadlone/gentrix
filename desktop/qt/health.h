#pragma once

class QWidget;
class QJsonObject;
class QString;

QString storageAdvice(const QString &stage);

void inspectHealth(QWidget *parent, const QJsonObject &instance);
void inspectKeeperLimits(QWidget *parent, const QJsonObject &instance);
void inspectDeviceData(QWidget *parent);
