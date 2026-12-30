#pragma once

#include "search.h"

void searchOutput(QWidget *parent, const QJsonObject &snapshot, const SearchFilter &scope,
                  const QJsonObject &keys, std::function<void(Ticket)> jump);
