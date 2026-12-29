#pragma once

#include <QPoint>
#include <QString>

// Window history only. Positions use UTF-16 offsets on physical rows;
// negative rows count back from the grid. No query, selection text or grant.
struct OutputAnchor {
    QString frame;
    QPoint start, end;
    int top = 0;
    int left = 0;
};
