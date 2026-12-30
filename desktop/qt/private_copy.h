#pragma once

class QByteArray;
class QDialog;
class QString;
class QWidget;

void saveDiagnostics(QWidget *parent, const QString &report);
QDialog *saveProfileCopy(QWidget *parent, const QByteArray &source, const QString &description);
