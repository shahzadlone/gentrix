#pragma once

#include <QPoint>
#include <QString>

class QJsonObject;

// Window history or explicit private focus. Negative rows count back from
// the grid. Linear ranges are ordered UTF-16 offsets; rectangles preserve
// both inclusive cell corners in gesture order. No text, query or grant.
struct OutputAnchor {
    QString frame;
    QPoint start, end;
    int top = 0;
    int left = 0;
    bool rectangle = false;
    bool operator==(const OutputAnchor &) const = default;

    int firstRow() const { return qMin(start.y(), end.y()); }
    int lastRow() const { return qMax(start.y(), end.y()); }

    QJsonObject json() const;
    static OutputAnchor fromJson(const QJsonObject &position);
};

class QPlainTextEdit;
// Only for an already verified frame, with one display block per physical row.
QString restoreOutputAnchor(QPlainTextEdit *view, const OutputAnchor &anchor, int base, bool passive = false);
