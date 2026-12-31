#pragma once

#include "keys.h"

#include <QHBoxLayout>
#include <QInputMethodEvent>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTextEdit>
#include <QToolButton>

// Search only the displayed snapshot. Positions and query text are private
// to the current document, even if another page displays the same bytes.
class PreviewFind final : public QWidget {
public:
    PreviewFind(QPlainTextEdit *initial, QPushButton *open) : open(open)
    {
        auto *bar = new QHBoxLayout(this);
        bar->setContentsMargins(0, 0, 0, 0);
        query->setObjectName("previewQuery");
        query->setAccessibleName("Find in displayed text");
        query->setPlaceholderText("Find in displayed text");
        query->setMaxLength(256);
        query->setClearButtonEnabled(true);
        count->setObjectName("previewMatches");
        bar->addWidget(query, 1);
        bar->addWidget(count);
        auto *done = new QToolButton;
        previous->setText("Prev");
        previous->setToolTip("Previous match · Shift+F3 or Shift+Enter");
        next->setText("Next");
        next->setToolTip("Next match · F3 or Enter");
        done->setText("Done");
        done->setToolTip("Close Find · Esc");
        for (auto *button : {previous, next, done}) {
            button->setAccessibleName(button->toolTip());
            button->installEventFilter(this);
            bar->addWidget(button);
        }
        connect(previous, &QToolButton::clicked, this, [this] { step(true); });
        connect(next, &QToolButton::clicked, this, [this] { step(false); });
        connect(done, &QToolButton::clicked, this, &PreviewFind::dismiss);
        connect(open, &QPushButton::clicked, this, &PreviewFind::start);
        connect(query, &QLineEdit::textChanged, this, &PreviewFind::match);
        open->setEnabled(false);
        query->installEventFilter(this);
        setPage(initial);
    }

    void setPage(QWidget *current)
    {
        reset();
        if (page) page->removeEventFilter(this);
        page = current;
        rich = qobject_cast<QTextEdit *>(page);
        raw = qobject_cast<QPlainTextEdit *>(page);
        page->installEventFilter(this);
    }

    void reset()
    {
        hide();
        composing = false;
        text.clear();
        offset = -1;
        // clear() is undoable. A new page must not recover the old query.
        query->setText({});
        count->clear();
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object == query && event->type() == QEvent::InputMethod)
            composing = !static_cast<QInputMethodEvent *>(event)->preeditString().isEmpty();
        if (object == query && event->type() == QEvent::FocusOut) composing = false;
        if (event->type() != QEvent::ShortcutOverride && event->type() != QEvent::KeyPress) return false;
        const auto &key = *static_cast<QKeyEvent *>(event);
        if (layoutCommit(key)) return false;
        const bool find = key.matches(QKeySequence::Find);
        const bool escape = key.key() == Qt::Key_Escape && key.modifiers() == Qt::NoModifier;
        const bool enter = object == query && (key.key() == Qt::Key_Enter || key.key() == Qt::Key_Return);
        const bool navigate = (key.key() == Qt::Key_F3 || enter) &&
                              !(key.modifiers() & ~(Qt::ShiftModifier | Qt::KeypadModifier));
        if (!find && (isHidden() || (!escape && !navigate))) return false;
        event->accept();
        if (event->type() == QEvent::ShortcutOverride || composing || key.isAutoRepeat()) return true;
        if (find) open->click();
        else if (escape) dismiss();
        else step(key.modifiers().testFlag(Qt::ShiftModifier));
        return true;
    }

    void start()
    {
        if (isHidden()) {
            text = (rich ? rich->document() : raw->document())->toPlainText();
            show();
            match();
        }
        query->setFocus();
        query->selectAll();
    }

    void dismiss()
    {
        reset();
        page->setFocus();
    }

    void match()
    {
        if (isHidden()) return;
        const auto term = query->text();
        hits = term.isEmpty() ? 0 : text.count(term, Qt::CaseInsensitive);
        previous->setEnabled(hits > 1);
        next->setEnabled(hits > 1);
        if (!hits) {
            count->setText(term.isEmpty() ? QString() : QString("No matches"));
            auto cursor = rich ? rich->textCursor() : raw->textCursor();
            if (offset >= 0 && cursor.selectionStart() == offset && cursor.selectionEnd() == end) {
                cursor.clearSelection();
                select(cursor);
            }
            offset = -1;
            return;
        }
        current = 1;
        offset = text.indexOf(term, 0, Qt::CaseInsensitive);
        reveal(false);
    }

    void step(bool backwards)
    {
        if (!hits) return;
        const bool wrap = backwards ? current == 1 : current == hits;
        if (backwards) {
            current = wrap ? hits : current - 1;
            offset = text.lastIndexOf(query->text(), wrap ? -1 : offset - 1, Qt::CaseInsensitive);
        } else {
            current = wrap ? 1 : current + 1;
            offset = text.indexOf(query->text(), wrap ? 0 : offset + 1, Qt::CaseInsensitive);
        }
        reveal(wrap);
    }

    void select(const QTextCursor &cursor)
    {
        if (rich) rich->setTextCursor(cursor);
        else raw->setTextCursor(cursor);
    }

    void reveal(bool wrapped)
    {
        end = offset + query->text().size();
        QTextCursor cursor(rich ? rich->document() : raw->document());
        cursor.setPosition(offset);
        cursor.setPosition(end, QTextCursor::KeepAnchor);
        select(cursor);
        count->setText(QString("%1 / %2").arg(current).arg(hits) + (wrapped ? " · Wrapped" : ""));
    }

    QWidget *page = nullptr;
    QPlainTextEdit *raw = nullptr;
    QTextEdit *rich = nullptr;
    QPushButton *open;
    QLineEdit *query = new QLineEdit;
    QLabel *count = new QLabel;
    QToolButton *previous = new QToolButton, *next = new QToolButton;
    QString text;
    int offset = -1, end = 0, current = 0, hits = 0;
    bool composing = false;
};
