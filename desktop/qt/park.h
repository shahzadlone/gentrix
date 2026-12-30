#pragma once
#include <QHash>
#include <QRectF>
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

// A validated End receipt may still leave the tab parked.
struct EndReport {
    QString text;
    bool ended;
};
EndReport endReport(const QJsonObject &changed);

class DeskScene;
struct ReviewMap {
    DeskScene *scene = nullptr;
    QHash<QString, QRectF> cells;
};
using ReviewLog = std::function<void(const QString &operation, const QString &action)>;
void reviewEnd(QWidget *parent, const QJsonObject &tab, const QString &space, ReviewMap map, ReviewLog record);
enum class PaneReview { Stop, Remove, Emergency };
void reviewEmergency(QWidget *parent, const QJsonObject &scope, const QString &space, QWidget *leaf = nullptr);
void reviewPane(QWidget *parent, QWidget *leaf, const QJsonObject &tab, const QString &space, PaneReview effect,
                const QString &pane, ReviewMap map, ReviewLog record, std::function<bool()> current = {});

void reviewPark(QWidget *parent, ParkScope scope, ParkConfirmed confirm);
