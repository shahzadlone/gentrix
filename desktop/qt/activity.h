#pragma once

#include "search.h"

void openActivity(QWidget *parent, const QJsonObject &instance, const QJsonObject &keys,
                  std::function<void(Ticket)> jump, std::function<QWidget *(const Ticket &)> control);
