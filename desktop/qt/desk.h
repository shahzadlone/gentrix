#pragma once

#include <QApplication>
#include <QMap>
#include <QPointer>
#include <QStringList>
#include <QWidget>
#include <memory>

std::unique_ptr<QWidget> makeDesk(const QStringList &panes, bool readOnly, const QString &directory = {});
void showDesk(std::unique_ptr<QWidget> desk);
struct Ticket;
void openObserver(const Ticket &selection);

struct OpenViewer {
    QPointer<QWidget> window;
    quint64 number;
    QString display;
};
QList<OpenViewer> openViewers(const Ticket &selection, const QWidgetList &windows = QApplication::topLevelWidgets());
// One capacity per numbered, visible live reader in this application.
QMap<quint64, QSize> viewerCapacities(const QJsonObject &target);
