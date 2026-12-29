#pragma once

#include "search.h"

void showSessionMap(QWidget *parent, const QJsonObject &instance, const Ticket &current, std::function<void(Ticket)> jump);
