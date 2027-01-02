#pragma once

class QWidget;
class QJsonObject;
class QString;

// The Activity cut is global. A tab narrows it at the same sequence.
void watchActivity(QWidget *desk, const QJsonObject &instance, const QString &cut, const QString &tab);
