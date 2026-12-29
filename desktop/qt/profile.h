#pragma once
#include <functional>

class QWidget;
class QJsonObject;

void openProfile(QWidget *parent, std::function<void(const QJsonObject &)> applied);
