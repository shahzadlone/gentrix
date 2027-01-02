#pragma once

#include <QByteArray>
#include <QHash>
#include <QString>
#include <functional>

class QJsonObject;
class QTreeWidget;
struct PrivateFileView;

// Stored with one window's remembered Files position, never in the project.
class FileOpeners {
public:
    void bind(const QString &root);
    QString label(const QJsonObject &selection) const;
    void open(QTreeWidget *tree, const PrivateFileView &file, quint64 size, bool choose,
              std::function<void()> changed);

private:
    QString root;
    QHash<QByteArray, int> choices;
};
