#pragma once

#include <QString>

class QJsonObject;
class QWidget;

void showResourceOverview(QWidget *parent, const QJsonObject &instance, const QString &run = {});
