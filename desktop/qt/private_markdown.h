#pragma once

#include "visible_message.h"

#include <QFontDatabase>
#include <QImage>
#include <QMimeData>
#include <QTextBlock>
#include <QTextDocumentFragment>
#include <QTextEdit>
#include <QTextList>

// Never display or export the parser's document. Keep image objects, link
// targets, titles and other imported attributes out of the viewer entirely.
class PrivateMarkdown final : public QTextEdit {
    class Source final : public QTextDocument {
        QVariant loadResource(int type, const QUrl &) override
        {
            // An invalid image can cause a file lookup by Qt's image handler.
            if (type != ImageResource) return QByteArray{};
            QImage blank(1, 1, QImage::Format_ARGB32);
            blank.fill(Qt::transparent);
            return blank;
        }
    };

public:
    explicit PrivateMarkdown(const QString &text)
    {
        setObjectName("privateMarkdown");
        setAccessibleName("Private Markdown, read only, images omitted and links inactive");
        setReadOnly(true);
        setAcceptDrops(false);
        setTabChangesFocus(true);
        setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        setUndoRedoEnabled(false);
        Source source;
        source.setMarkdown(text, QTextDocument::MarkdownNoHTML);
        const auto mono = QFontDatabase::systemFont(QFontDatabase::FixedFont);
        QTextCursor out(document());
        out.beginEditBlock();
        for (auto block = source.begin(); block.isValid(); block = block.next()) {
            const auto format = block.blockFormat();
            const int level = format.headingLevel();
            const bool code = format.hasProperty(QTextFormat::BlockCodeLanguage) || format.nonBreakableLines();
            QTextBlockFormat line;
            line.setHeadingLevel(level);
            line.setTopMargin(code ? 0 : level ? 12 : 5);
            line.setLeftMargin(qMin(6, format.intProperty(QTextFormat::BlockQuoteLevel)) * 16);
            if (block == source.begin()) out.setBlockFormat(line);
            else out.insertBlock(line, {});
            if (const auto *list = block.textList()) {
                const auto style = list->format().style();
                const bool ordered = style != QTextListFormat::ListDisc && style != QTextListFormat::ListCircle &&
                                     style != QTextListFormat::ListSquare;
                out.insertText(QString(qBound(0, list->format().indent() - 1, 6) * 3, ' ') +
                               (ordered ? list->itemText(block) + " " : QString("• ")));
            }
            for (auto it = block.begin(); !it.atEnd(); ++it) {
                const auto fragment = it.fragment();
                const auto imported = fragment.charFormat();
                if (imported.isImageFormat()) {
                    out.insertText("[image omitted]", QTextCharFormat{});
                    continue;
                }
                QTextCharFormat safe;
                if (code || imported.fontFixedPitch()) safe.setFont(mono);
                if (level || imported.fontWeight() >= QFont::Bold) safe.setFontWeight(QFont::Bold);
                if (level) safe.setProperty(QTextFormat::FontSizeAdjustment, qMax(0, 4 - level));
                if (imported.fontItalic()) safe.setFontItalic(true);
                // Entities can introduce new direction marks after parsing.
                out.insertText(visibleMessage(fragment.text()), safe);
            }
        }
        out.endEditBlock();
        moveCursor(QTextCursor::Start);
    }

private:
    QMimeData *createMimeDataFromSelection() const override
    {
        auto *data = new QMimeData;
        data->setText(textCursor().selection().toPlainText());
        return data;
    }
};
