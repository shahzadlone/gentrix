#pragma once

#include <QString>
#include <functional>

class QJsonObject;
class QWidget;

void newSpace(QWidget *parent, std::function<void(QString)> submit);
void moveTab(QWidget *parent, const QJsonObject &layout, const QString &tab,
             std::function<void(QString)> moved);
