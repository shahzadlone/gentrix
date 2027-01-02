#pragma once

#include <QByteArray>
#include <QString>
#include <functional>

class QJsonObject;
class QWidget;

void showPrograms(QWidget *parent, const QJsonObject &instance);
void chooseProgram(QWidget *parent, const QJsonObject &layout, const QString &space,
                   std::function<void(QString operation, QString review, QByteArray body)> start);
