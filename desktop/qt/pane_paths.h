#pragma once

#include <QHash>
#include <QJsonObject>
#include <QPointer>
#include <QPushButton>

class ButtonActivation;
class QDialog;

QJsonObject tabTarget(const QJsonObject &tab, QLatin1StringView field, const QString &id);
QString dockedPanePath(const QJsonObject &tab, QString pane);
void indexDockedRoutes(const QJsonObject &tab, QHash<QString, QString> &routes);

// The two tabs in a transfer are one observation. Only the selected pane
// can change tabs; its exact proposed destination may not exist yet.
class PanePaths final : public QPushButton {
public:
    PanePaths(QDialog *review, ButtonActivation &activation, const QString &selected);
    void reset();
    void verified(const QJsonObject &source, const QJsonObject &proposedSource,
                  const QJsonObject &destination = {}, const QJsonObject &proposedDestination = {});

private:
    void inspect();
    const QString selected;
    QJsonObject source, proposedSource, destination, proposedDestination;
    QPointer<QDialog> reader;
};
