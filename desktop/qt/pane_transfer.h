#pragma once

#include "arrange.h"
#include "search.h"
#include <QJsonObject>

struct PaneTransfer {
    QJsonObject request, after;
    QStringList args;
    bool follow = false; // Window-local only; never part of the shared request.
    bool accepted(const QJsonObject &receipt) const;
    bool matches(const QJsonObject &layout) const;
};

QList<QJsonObject> transferPeers(const QJsonObject &layout, const QString &tab, const QHash<QString, QString> &names);
QDialog *reviewPaneTransfer(QWidget *parent, const QJsonObject &layout, const QString &source, const QString &pane,
                            const QString &destination, const QHash<QString, QString> &tabs, PreviewMap diagram,
                            std::function<void(PaneTransfer)> apply, const SplitPlan &split);
