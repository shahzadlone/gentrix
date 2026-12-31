#pragma once

#include <QByteArray>
#include <functional>

class QJsonObject;
class QDialog;

void compareProfile(QDialog *parent, const QJsonObject &current, const QByteArray &draft,
                    const QJsonObject &comparison, std::function<void(const QByteArray &)> stage);
