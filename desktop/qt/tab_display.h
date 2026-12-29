#pragma once
#include <QByteArray>
#include <functional>

class QWidget;

void editTabDisplay(QWidget *parent, const QByteArray &draft,
                    std::function<void(const QByteArray &)> staged);
