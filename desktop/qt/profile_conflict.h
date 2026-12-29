#pragma once

#include <QByteArray>
#include <functional>

class QJsonObject;
class QWidget;

void compareProfile(QWidget *parent, const QJsonObject &current, const QByteArray &draft,
                    const QJsonObject &comparison, std::function<void(const QByteArray &)> stage);
