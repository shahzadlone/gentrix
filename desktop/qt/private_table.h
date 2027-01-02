#pragma once

#include <QJsonObject>
#include <QStringList>

#include <optional>

class KeptFiles;
class QDialog;

struct TableFile {
    QString source, origin;
    QStringList guard;
    QString project;
    QJsonObject selection;
    KeptFiles *kept;
};

// A small snapshot never needs its original file again. Larger tables must
// come from a separate, explicitly chosen read of the original Files key.
void openPrivateTable(QDialog *parent, const TableFile &file, char delimiter, const std::optional<QString> &text, int size);
