#pragma once

#include "list_activation.h"
#include "output_anchor.h"
#include "preview_find.h"
#include "rectangle.h"
#include "visible_message.h"

#include <QClipboard>
#include <QJsonArray>
#include <QJsonObject>
#include <algorithm>

// Cell offsets belong to the source grid. A printed control mark in a saved
// snapshot can expand one original UTF-16 unit into many display characters.
inline int displayOffset(QStringView line, int units)
{
    QString prefix;
    appendVisible(prefix, line.left(units));
    return prefix.size();
}

// One read-only page, not a terminal or an editable selection. Keep cursors
// only while their original document is displayed. No partial rectangles.
class ReaderRectangle final : public QObject {
public:
    ReaderRectangle(QPlainTextEdit *view, QLabel *status, ButtonActivation &activation, PreviewFind *search)
        : view(view), status(status), activation(activation)
    {
        copy->setObjectName("copyRectangle");
        copy->setAutoDefault(false);
        copy->setEnabled(false);
        copy->installEventFilter(search);
        copy->hide();
        activation.bind(copy, [this] {
            QString text;
            for (int i = 0; i < parts.size(); ++i) {
                if (i) text += '\n';
                text += parts.at(i).cursor.selectedText();
            }
            QApplication::clipboard()->setText(text);
        });
        connect(view, &QPlainTextEdit::selectionChanged, this, &ReaderRectangle::dismiss);
        connect(view, &QPlainTextEdit::cursorPositionChanged, this, &ReaderRectangle::dismiss);
        view->installEventFilter(this);
    }

    QPushButton *button() const { return copy; }

    void clear()
    {
        dismiss();
        copy->hide();
        parts.clear();
    }

    // Negative rows count back from screen row zero. A retained page may
    // end before that boundary, so index history from its actual base.
    void prepare(const OutputAnchor &anchor, int base, const QJsonObject &cells,
                 const QJsonArray &history, QStringView physical = {})
    {
        clear();
        const auto screen = cells["screen"].toArray();
        const int left = qMin(anchor.start.x(), anchor.end.x()), right = qMax(anchor.start.x(), anchor.end.x());
        if (left < 0 || right >= cells["columns"].toInt() || anchor.firstRow() < base ||
            anchor.lastRow() - base >= view->blockCount()) return;
        const auto lines = physical.isNull() ? QList<QStringView>() : physical.split('\n');
        if (!physical.isNull() && (lines.size() != view->blockCount() || lines.size() != history.size() + screen.size())) return;
        QTextCharFormat format;
        format.setBackground(view->palette().highlight());
        format.setForeground(view->palette().highlightedText());
        parts.reserve(anchor.lastRow() - anchor.firstRow() + 1);
        for (int y = anchor.firstRow(); y <= anchor.lastRow(); ++y) {
            const auto index = y - base;
            if (y < 0 ? index >= history.size() : y >= screen.size()) return clear();
            const auto spans = y < 0 ? history.at(index).toObject()["spans"] : screen.at(y);
            const auto map = CellMap::fromJson(spans, false);
            if (!map.mapped) return clear();
            const auto block = view->document()->findBlockByNumber(index);
            const int length = physical.isNull() ? block.length() - 1 : lines.at(index).size();
            auto [begin, end] = map.range(length, left, right);
            if (!physical.isNull()) {
                begin = displayOffset(lines.at(index), begin);
                end = displayOffset(lines.at(index), end);
            }
            QTextCursor part(block);
            part.setPosition(block.position() + begin);
            part.setPosition(block.position() + end, QTextCursor::KeepAnchor);
            // Empty intersections still separate rows on copy. Never pad a line.
            parts.append({part, format});
        }
        copy->setVisible(std::any_of(parts.cbegin(), parts.cend(), [](const auto &row) { return row.cursor.hasSelection(); }));
    }

    QString reveal(OutputAnchor anchor, int base, const QString &prefix = {})
    {
        if (parts.isEmpty()) return restoreOutputAnchor(view, anchor, base);
        const auto &first = parts.first().cursor;
        anchor.start = anchor.end = QPoint(first.selectionStart() - first.block().position(), anchor.firstRow());
        anchor.rectangle = false;
        restoreOutputAnchor(view, anchor, base);
        if (copy->isHidden()) return "Saved rectangle · No text in these cells";
        page = prefix;
        view->setExtraSelections(parts);
        copy->setEnabled(true);
        return QString("Saved rectangle · %1 physical rows · Ctrl+C copies the highlighted text").arg(parts.size());
    }

private:
    void dismiss()
    {
        if (!copy->isEnabled()) return;
        activation.cancel();
        copy->setEnabled(false);
        view->setExtraSelections({});
        status->setText(page + "Choose Saved position to return to the rectangle.");
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object == view && copy->isEnabled() &&
            (event->type() == QEvent::ShortcutOverride || event->type() == QEvent::KeyPress)) {
            const auto *key = static_cast<QKeyEvent *>(event);
            if (key->matches(QKeySequence::Copy)) {
                event->accept();
                if (event->type() == QEvent::KeyPress && !key->isAutoRepeat()) copy->click();
                return true;
            }
        }
        return false;
    }

    QPlainTextEdit *const view;
    QLabel *const status;
    ButtonActivation &activation;
    QPushButton *const copy = new QPushButton("Copy rectangle");
    QList<QTextEdit::ExtraSelection> parts;
    QString page;
};
