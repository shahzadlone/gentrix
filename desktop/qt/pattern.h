#pragma once

#include <QList>
#include <QPromise>
#include <QString>

struct PatternResult {
    struct Range { int start, end; };
    QList<Range> matches;
    QString error;
};

void matchPattern(QPromise<PatternResult> &promise, QString pattern, QString text, Qt::CaseSensitivity mode);
