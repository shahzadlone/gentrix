#pragma once

#include "search.h"
#include <QJsonObject>

struct PaneTransfer {
    QJsonObject request, after;
    QStringList args;
    bool accepted(const QJsonObject &receipt) const;
    bool matches(const QJsonObject &layout) const;
};

void reviewPaneTransfer(QWidget *parent, const QJsonObject &layout, const QString &source, const QString &pane,
                        const QString &destination, const QHash<QString, QString> &tabs, PreviewMap diagram,
                        std::function<void(PaneTransfer)> apply);
