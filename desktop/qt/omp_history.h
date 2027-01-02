#pragma once

class QJsonObject;
class QPushButton;
class QString;
class QWidget;

void manageOmpReferences(QWidget *parent);
QPushButton *ompHistoryButton(const QString &name);
void inspectOmpHistory(QWidget *parent, const QJsonObject &instance, const QString &task, const QJsonObject &target);
