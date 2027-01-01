#pragma once

class QByteArray;
class QDialog;
class QJsonObject;
class QString;
class QWidget;

void saveDiagnostics(QWidget *parent, const QString &report);
void backupProfile(QWidget *parent);
void saveSnapshotCopy(QWidget *parent, const QJsonObject &entry, const QString &scope);
QDialog *saveProfileCopy(QWidget *parent, const QByteArray &source, const QString &description);
