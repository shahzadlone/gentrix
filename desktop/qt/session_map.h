#pragma once

#include "search.h"
#include "review_log.h"

#include <QSet>

// Window history only. No file path, pasted scope, library revision or approval.
struct MapReading {
    Ticket destination;
    QJsonObject entry;
    QString project, query;
    SearchFilter::QueryRange range;
    QSet<QString> folds;
    TreePlace top;
};

void showSessionMap(QWidget *parent, const QJsonObject &instance, const Ticket &current, bool writable,
                    std::optional<MapReading> returning, std::function<void(MapReading)> jump,
                    const LinkedPreview &linked, const ReviewLog &record);
