#pragma once

class QJsonObject;
class QString;
class QWidget;

void reviewTemporary(QWidget *parent, const QJsonObject &instance, const QString &fault, bool readOnly);
void showTemporary(const QJsonObject &session, bool readOnly);
