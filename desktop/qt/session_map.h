#pragma once

#include "search.h"
#include "review_log.h"

void showSessionMap(QWidget *parent, const QJsonObject &instance, const Ticket &current, bool writable,
                    std::function<void(Ticket)> jump, const LinkedPreview &linked, const ReviewLog &record);
