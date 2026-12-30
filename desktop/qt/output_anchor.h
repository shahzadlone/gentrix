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

class QPlainTextEdit;
// Only for an already verified frame, with one display block per physical row.
QString restoreOutputAnchor(QPlainTextEdit *view, const OutputAnchor &anchor, int base);
