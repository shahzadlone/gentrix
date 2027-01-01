#pragma once

#include <QHash>
#include <QJsonObject>
#include <QRectF>
#include <functional>

class QWidget;

// Pane IDs locate candidates. Only the complete original occupant can
// supply evidence or settle a saved placement.
class SavedObservations {
public:
    explicit SavedObservations(const QJsonObject &checkpoint);
    QJsonObject decision(const QJsonObject &target) const;
    QJsonObject exit(const QJsonObject &target) const;
    QJsonObject loss(const QJsonObject &target) const;
    QJsonObject tabView(QJsonObject tab) const;
    bool settled(const QJsonObject &tab, const QJsonObject &target) const;
    bool interrupted(const QJsonObject &layout) const;

private:
    QHash<QString, QJsonObject> decisions, exits, losses;
    const QJsonObject dividers;
};

using SavedCells = QHash<QString, QRectF> (*)(const QJsonObject &tab);
QWidget *coldLayout(QWidget *parent, const QJsonObject &checkpoint, SavedCells cells,
                    std::function<void(QJsonObject)> inspect);
