#include "delimited.h"

#include <QByteArrayView>
#include <QStringDecoder>
#include <utility>

Delimited Delimited::parse(QByteArray bytes, char delimiter)
{
    auto fail = [](QString message) {
        Delimited invalid;
        invalid.error_ = std::move(message);
        return invalid;
    };
    if (bytes.size() > 8 * 1024 * 1024)
        return fail("Table exceeds 8 MiB");
    const int size = int(bytes.size());
    int pos = bytes.startsWith("\xef\xbb\xbf") ? 3 : 0;
    if (pos == size)
        return fail("Table is empty");

    Delimited table;
    auto reject = [&](const QString &reason) {
        return fail(QString("Record %1: %2").arg(table.rows_ + 1).arg(reason));
    };
    auto tooLong = [&] { return reject("field exceeds 16,384 bytes"); };
    const char *data = bytes.constData();
    while (pos < size) {
        if (table.rows_ == 200'000)
            return reject("table exceeds 200,000 rows");
        int fields = 0;
        for (;;) {
            if (fields == 128)
                return reject("table exceeds 128 columns");
            if (table.starts_.size() == 2'000'000)
                return reject("table exceeds 2,000,000 cells");
            ++fields;
            table.starts_.append(pos);
            const int limit = pos + 16'384; // Includes enclosing and doubled quotes.
            if (pos < size && data[pos] == '"') {
                ++pos;
                for (;;) {
                    if (pos >= limit) return tooLong();
                    if (pos == size) return reject("unclosed quoted field");
                    if (data[pos++] != '"') continue;
                    if (pos == size || data[pos] != '"') break;
                    ++pos;
                }
            } else {
                while (pos < size && data[pos] != delimiter && data[pos] != '\r' && data[pos] != '\n') {
                    if (pos == limit) return tooLong();
                    if (data[pos] == '"') return reject("stray quote in unquoted field");
                    ++pos;
                }
            }
            if (pos == size || data[pos] == '\r' || data[pos] == '\n') break;
            if (data[pos] != delimiter) return reject("unexpected text after closing quote");
            ++pos;
        }
        if (!table.rows_)
            table.columns_ = fields;
        else if (fields != table.columns_)
            return reject(QString("expected %1 fields, found %2").arg(table.columns_).arg(fields));
        ++table.rows_;

        const int end = pos;
        if (pos < size) {
            const char newline = data[pos++];
            if (newline == '\r' && pos < size && data[pos] == '\n') ++pos;
        }
        // Give the last field a virtual one-byte separator even at EOF.
        if (pos == size) table.starts_.append(end + 1);
    }
    table.bytes_ = std::move(bytes);
    return table;
}

QString Delimited::cell(int row, int column) const
{
    const int index = row * columns_ + column;
    const int start = starts_.at(index);
    int end = starts_.at(index + 1) - 1;
    // Only CRLF takes two separator bytes. A literal CR would be inside quotes.
    if (end > start && bytes_.at(end - 1) == '\r') --end;
    QByteArrayView field(bytes_.constData() + start, end - start);
    const bool quoted = field.startsWith('"');
    if (quoted) field = field.sliced(1, field.size() - 2);

    // Only the file's initial BOM is metadata. U+FEFF inside a field is data.
    QStringDecoder decode(QStringDecoder::Utf8, QStringDecoder::Flag::ConvertInitialBom);
    QString value = decode(field);
    if (quoted) value.replace(QStringLiteral("\"\""), QStringLiteral("\""));
    return value;
}
