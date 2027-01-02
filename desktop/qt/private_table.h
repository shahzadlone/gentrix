#pragma once

#include <QJsonObject>
#include <QStringList>

class QWidget;

// A small snapshot never needs its original file again. Larger tables must
// come from a separate, explicitly chosen read of the original Files key.
void showPrivateTable(QWidget *parent, const QString &source, char delimiter, const QString &text);
void readPrivateTable(QWidget *parent, const QString &source, char delimiter, const QStringList &guard,
                      const QString &project, const QJsonObject &selection, int size);
