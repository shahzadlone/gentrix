#pragma once

class QWidget;
class QString;
class QJsonObject;

void reviewOutputSave(QWidget *parent, const QString &task, const QJsonObject &target);
void manageSavedOutput(QWidget *parent);
void inspectSavedOutput(QWidget *parent, const QString &task, const QJsonObject &target);
