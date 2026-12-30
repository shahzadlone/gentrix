#pragma once
#include <QString>

// Untrusted input. Preserve ordinary line breaks and script joining, but make
// terminal controls and direction overrides visible rather than executing them.
inline void appendVisible(QString &result, QStringView text)
{
    for (auto c : text) {
        if ((c.category() == QChar::Other_Control && c != '\n' && c != '\t') ||
            (c.category() == QChar::Other_Format && c != QChar(0x200c) && c != QChar(0x200d)) ||
            c == QChar::LineSeparator || c == QChar::ParagraphSeparator)
            result += QString("⟨U+%1⟩").arg(uint(c.unicode()), 4, 16, QChar('0')).toUpper();
        else
            result += c;
    }
}

inline QString visibleMessage(const QString &text)
{
    QString result;
    result.reserve(text.size());
    appendVisible(result, text);
    return result;
}
