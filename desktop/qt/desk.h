#pragma once

#include <QApplication>
#include <QHash>
#include <QMap>
#include <QPointer>
#include <QStringList>
#include <QWidget>
#include <memory>

std::unique_ptr<QWidget> makeDesk(const QStringList &panes, bool readOnly, const QString &directory = {});
std::unique_ptr<QWidget> makeSafeMode();
void showDesk(std::unique_ptr<QWidget> desk);
struct Ticket;
void openObserver(const Ticket &selection);

struct OpenViewer {
    QPointer<QWidget> window;
    quint64 number;
    QString display;
};
// Synchronous candidate index only. Validate the complete occupant with openViewers.
QHash<QString, QWidgetList> viewerWindows();
QList<OpenViewer> openViewers(const Ticket &selection, const QWidgetList &windows = QApplication::topLevelWidgets());
// One capacity per numbered, visible live reader in this application.
QMap<quint64, QSize> viewerCapacities(const QJsonObject &target);
