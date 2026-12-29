#pragma once

#include <QByteArray>
#include <functional>

class QWidget;

void editListKeys(QWidget *parent, const QByteArray &source, std::function<void(const QByteArray &)> staged);
