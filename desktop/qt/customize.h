#pragma once
#include <QByteArray>
#include <functional>

class QWidget;

void editAppearance(QWidget *parent, const QByteArray &draft,
                    std::function<void(const QByteArray &)> staged);
