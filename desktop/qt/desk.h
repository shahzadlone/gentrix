#pragma once

#include <QStringList>
#include <QWidget>
#include <memory>

std::unique_ptr<QWidget> makeDesk(const QStringList &panes, bool readOnly, const QString &directory = {});
void showDesk(std::unique_ptr<QWidget> desk);
struct Ticket;
void openObserver(const Ticket &selection);
