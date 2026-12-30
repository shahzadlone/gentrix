#pragma once

#include "private_document.h"
#include "visible_message.h"

#include <QFontDatabase>

// Reindent tokens, not a decoded object: duplicate members, escape spelling,
// order, negative zero and arbitrarily precise numbers are evidence.
class JsonLayout final {
public:
    explicit JsonLayout(QStringView source) : input(source) {}

    QString format()
    {
        space();
        if (!value(0) || !input.isEmpty())
            return limited ? "JSON layout limit reached (64 levels, 4,096 lines or 262,144 display units)."
                           : "Not a complete JSON value.";
        return {};
    }

    PrivateDocument *view() const
    {
        auto *page = new PrivateDocument;
        page->setObjectName("privateJson");
        page->setAccessibleName("Private formatted JSON, read only");
        page->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
        page->setPlainText(output);
        QTextCursor cursor(page->document());
        cursor.beginEditBlock();
        QTextCharFormat key;
        key.setFontWeight(QFont::Bold);
        for (auto [start, end] : keys) {
            cursor.setPosition(start);
            cursor.setPosition(end, QTextCursor::KeepAnchor);
            cursor.mergeCharFormat(key);
        }
        cursor.endEditBlock();
        page->moveCursor(QTextCursor::Start);
        return page;
    }

private:
    bool take(QChar c)
    {
        if (!input.startsWith(c)) return false;
        input = input.sliced(1);
        return true;
    }

    void space()
    {
        while (take(' ') || take('\t') || take('\n') || take('\r')) {}
    }

    bool digits()
    {
        const auto before = input.size();
        while (!input.isEmpty() && input.front() >= '0' && input.front() <= '9') input = input.sliced(1);
        return before != input.size();
    }

    bool scalar()
    {
        for (QStringView literal : {u"true", u"false", u"null"}) {
            if (input.startsWith(literal)) {
                input = input.sliced(literal.size());
                return true;
            }
        }
        take('-');
        if (!take('0') && !digits()) return false;
        if (take('.') && !digits()) return false;
        if (take('e') || take('E')) {
            if (!take('-')) take('+');
            if (!digits()) return false;
        }
        return true;
    }

    bool string()
    {
        const auto from = input;
        if (!take('"')) return false;
        while (!input.isEmpty()) {
            if (take('"')) {
                appendVisible(output, from.first(from.size() - input.size()));
                return fits();
            }
            if (take('\\')) {
                if (take('u')) {
                    for (int i = 0; i < 4; ++i) {
                        if (input.isEmpty() || !QStringView(u"0123456789abcdefABCDEF").contains(input.front())) return false;
                        input = input.sliced(1);
                    }
                    continue;
                }
                if (input.isEmpty() || !QStringView(u"\"\\/bfnrt").contains(input.front())) return false;
            } else if (input.front().unicode() < 0x20) return false;
            input = input.sliced(1);
        }
        return false;
    }

    bool fits()
    {
        if (output.size() > 262144 || lines > 4096) limited = true;
        return !limited;
    }

    bool line(int depth)
    {
        ++lines;
        output += '\n';
        output += QString(depth * 2, ' ');
        return fits();
    }

    bool container(int depth, bool object)
    {
        if (depth == 64) {
            limited = true;
            return false;
        }
        const QChar close = object ? '}' : ']';
        output += object ? '{' : '[';
        space();
        if (!take(close)) {
            for (;;) {
                space();
                if (!line(depth + 1)) return false;
                if (object) {
                    const int start = output.size();
                    if (!string()) return false;
                    keys.append({start, int(output.size())});
                    space();
                    if (!take(':')) return false;
                    output += ": ";
                    space();
                }
                if (!value(depth + 1)) return false;
                if (take(close)) break;
                if (!take(',')) return false;
                output += ',';
            }
            if (!line(depth)) return false;
        }
        output += close;
        return true;
    }

    bool value(int depth)
    {
        if (input.startsWith('"')) {
            if (!string()) return false;
        } else if (take('{')) {
            if (!container(depth, true)) return false;
        } else if (take('[')) {
            if (!container(depth, false)) return false;
        } else {
            const auto from = input;
            if (!scalar()) return false;
            output += from.first(from.size() - input.size());
        }
        space();
        return fits();
    }

    QStringView input;
    QString output;
    QList<QPair<int, int>> keys;
    int lines = 1;
    bool limited = false;
};
