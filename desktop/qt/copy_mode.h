#pragma once

#include <QTextCursor>
#include <QList>
#include <QString>

class QPlainTextEdit;
class Rectangle;

// A private keyboard layer on a pinned Review document. Never accepts a
// newer frame or sends a gesture to a terminal, including on cancellation.
class CopyMode {
public:
    struct Key {
        int code;
        Qt::KeyboardModifiers mods;
        QString text;
        bool repeat;
    };
    enum class Result { Stay, Restore, Copy, Preview, Yank };

    CopyMode(QPlainTextEdit *screen, Rectangle &rectangle, int columns);
    void begin();
    void restore();
    void interrupt();
    bool ready() const { return !tip.isNull(); }
    QTextCursor caret() const { return tip; }
    QString description() const;
    Result press(const Key &key);
    QList<Key> queued;

private:
    enum class Shape { None, Cells, Lines, Box };
    void show();
    bool move(const Key &key, int count, bool counted);
    bool seek(QString needle, bool backwards, bool till, int count, bool repeat);
    QPlainTextEdit *screen;
    Rectangle &rectangle;
    const int columns;
    QTextCursor saved, anchor, tip;
    int top = 0, left = 0, goal = -1;
    Shape shape = Shape::None;
    int count = 0, prefix = 0;
    QString last, message;
    bool reverse = false, till = false;
};
