#pragma once

#include <QJsonArray>
#include <QJsonDocument>
#include <QStringView>

// JSON distinguishes a literal backslash from an escape. Also escape Unicode
// controls and separators that Qt may reorder, hide or normalize in plain text.
inline QString quotedLiteral(const QJsonValue &value)
{
    const auto encoded = QJsonDocument(QJsonArray{value}).toJson(QJsonDocument::Compact);
    auto text = QString::fromUtf8(encoded.constData() + 1, encoded.size() - 2);
    QString result;
    qsizetype start = 0;
    for (qsizetype i = 0; i < text.size(); ++i) {
        const auto c = text.at(i);
        if (c.unicode() < 0x7f) continue;
        const auto first = i;
        const auto code = c.isHighSurrogate() ? QChar::surrogateToUcs4(c, text.at(++i)) : char32_t(c.unicode());
        switch (QChar::category(code)) {
        case QChar::Other_Control:
        case QChar::Other_Format:
        case QChar::Separator_Space:
        case QChar::Separator_Line:
        case QChar::Separator_Paragraph:
            result += QStringView(text).sliced(start, first - start);
            for (auto unit = first; unit <= i; ++unit)
                result += QStringLiteral("\\u%1").arg(uint(text.at(unit).unicode()), 4, 16, QChar('0'));
            start = i + 1;
            break;
        default:
            break;
        }
    }
    if (!start) return text;
    result += QStringView(text).sliced(start);
    return result;
}
