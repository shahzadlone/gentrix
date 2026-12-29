#pragma once
#include <QJsonObject>
#include <QStringList>
#include <functional>

class QWidget;

struct ParkScope {
    struct Tab {
        QString id, revision;
        QStringList panes;
    };
    QJsonObject instance;
    QString source, layout;
    bool empties;
    QList<Tab> tabs;

    QStringList pairs() const;
    QStringList command(const QString &duration) const;
};
using ParkConfirmed = std::function<void(const ParkScope &, const QString &)>;

void reviewEnd(QWidget *parent, const QJsonObject &tab, const QString &space);
enum class PaneReview { Stop, Remove };
void reviewPane(QWidget *leaf, const QJsonObject &tab, const QString &space, PaneReview effect);

void reviewPark(QWidget *parent, ParkScope scope, ParkConfirmed confirm);
