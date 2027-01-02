#pragma once

#include "private_document.h"

#include <QByteArrayView>
#include <QFontDatabase>

// Both sources are capped at 64 KiB. The final row pads the hex column,
// never the ASCII evidence. No decoding, markup or directional controls.
class PrivateHex final : public PrivateDocument {
public:
    explicit PrivateHex(QByteArrayView bytes)
    {
        setObjectName("privateHex");
        setAccessibleName("Private bytes, read only. Hex offset, 16 hexadecimal bytes per row, printable ASCII");
        setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
        setLineWrapMode(QTextEdit::NoWrap);
        setLayoutDirection(Qt::LeftToRight);
        QString out;
        out.reserve((bytes.size() + 15) / 16 * 73);
        constexpr auto digits = u"0123456789abcdef";
        for (qsizetype offset = 0; offset < bytes.size(); offset += 16) {
            if (offset) out += '\n';
            for (int shift = 12; shift >= 0; shift -= 4)
                out += digits[(offset >> shift) & 15];
            out += "  ";
            const auto row = bytes.sliced(offset, qMin<qsizetype>(16, bytes.size() - offset));
            for (unsigned char byte : row) {
                out += digits[byte >> 4];
                out += digits[byte & 15];
                out += ' ';
            }
            for (int pad = 0; pad < 2 + 3 * (16 - row.size()); ++pad) out += ' ';
            for (unsigned char byte : row) out += QChar(byte >= 32 && byte <= 126 ? byte : '.');
        }
        setPlainText(out);
    }

    static QString description()
    {
        return "Hex byte offsets · 16 bytes per row · Dots replace non-printable or non-ASCII bytes on the right. Copy gives displayed text, not binary data.";
    }
};
