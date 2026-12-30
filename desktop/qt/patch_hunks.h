#pragma once

#include <QRegularExpression>
#include <QSet>
#include <QTextBlock>
#include <QTextDocument>

// Only the hunk section comes from the private diff commands. Lines that
// happen to contain patch syntax in a file still have their original prefix.
struct PatchHunks {
    struct Hunk {
        QString range;
        int start, original, unified;
        int split = 0;
    };
    QList<Hunk> hunks;
    int additions = 0, deletions = 0;

    bool index(const QTextDocument *document)
    {
        static const QRegularExpression header(R"(^@@ (-[0-9]+(?:,([0-9]+))? \+[0-9]+(?:,([0-9]+))?) @@)");
        int left = 0, right = 0;
        for (auto block = document->begin(); block.isValid(); block = block.next()) {
            const auto sign = document->characterAt(block.position());
            if (sign == '@') {
                const auto match = header.match(block.text());
                if (left || right || !match.hasMatch()) return false;
                left = match.capturedStart(2) < 0 ? 1 : match.captured(2).toInt();
                right = match.capturedStart(3) < 0 ? 1 : match.captured(3).toInt();
                hunks.append({match.captured(1), block.position(), block.blockNumber(), block.blockNumber()});
            } else if (sign == '+') {
                ++additions;
                --right;
            } else if (sign == '-') {
                ++deletions;
                --left;
            } else if (sign == ' ' || (block.length() == 1 && block.next().isValid())) {
                // Git can omit the space prefix on blank context lines.
                --left;
                --right;
            } else if (sign != '\\' && block.length() != 1) {
                return false;
            }
            if (left < 0 || right < 0) return false;
        }
        return !hunks.isEmpty() && !left && !right;
    }

    // Hiding QTextBlocks leaves the underlying lines selectable and copyable.
    // Instead expose only the folded projection to the editor and accessibility.
    QString project(const QString &full, const QSet<QString> &folded)
    {
        QString text;
        int start = 0, omitted = 0;
        for (int i = 0; i < hunks.size(); ++i) {
            auto &hunk = hunks[i];
            hunk.unified = hunk.original - omitted;
            if (!folded.contains(hunk.range)) continue;
            text.append(QStringView(full).mid(start, hunk.start - start));
            text += "@@ " + hunk.range + " @@  [folded]\n";
            if (i + 1 == hunks.size()) return text;
            const auto &next = hunks.at(i + 1);
            omitted += next.original - hunk.original - 1;
            start = next.start;
        }
        if (!start) return full;
        text.append(QStringView(full).mid(start));
        return text;
    }

    // Build on demand. A real empty line still carries a prefix;
    // an empty row is padding. End-of-file notices belong to the preceding
    // side and do not participate in replacement pairing or line counts.
    void align(const QTextDocument *document, QString &before, QString &after)
    {
        int left = 0, right = 0, next = 0;
        QChar previous;
        QString leftNotice, rightNotice;
        const auto flush = [&] {
            while (left < right) { before += '\n'; ++left; }
            while (right < left) { after += '\n'; ++right; }
            if (!leftNotice.isEmpty() || !rightNotice.isEmpty()) {
                before += leftNotice;
                before += '\n';
                after += rightNotice;
                after += '\n';
                leftNotice.clear();
                rightNotice.clear();
                ++left;
                ++right;
            }
        };
        for (auto block = document->begin(); block.isValid(); block = block.next()) {
            const auto sign = document->characterAt(block.position());
            if (sign == '\\') {
                if (previous != '+') leftNotice = block.text();
                if (previous != '-') rightNotice = block.text();
                continue;
            }
            if (sign != '-' && sign != '+') flush();
            if (sign == '@') hunks[next++].split = left;
            if (block.length() == 1 && !block.next().isValid()) break;
            const auto text = block.length() == 1 ? QString(" ") : block.text();
            if (sign != '+') {
                before += text;
                before += '\n';
                ++left;
            }
            if (sign != '-') {
                after += text;
                after += '\n';
                ++right;
            }
            previous = sign;
        }
        flush();
    }
};
