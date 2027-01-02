#include "local_field.h"
#include "keys.h"

#include <QInputMethodEvent>
#include <QKeyEvent>
#include <QTextBoundaryFinder>

bool LocalField::event(QEvent *event)
{
    if (event->type() == QEvent::InputMethod)
        composing = !static_cast<QInputMethodEvent *>(event)->preeditString().isEmpty();
    if (event->type() == QEvent::FocusOut) composing = false;
    if (event->type() == QEvent::Hide) lastCut.clear();
    // List and form filters have first refusal. Leave platform input and
    // standard copy, cut, paste, selection and navigation with QLineEdit.
    if ((event->type() == QEvent::ShortcutOverride || event->type() == QEvent::KeyPress) &&
        !isReadOnly() && echoMode() == Normal) {
        auto &stroke = *static_cast<QKeyEvent *>(event);
        const auto key = stroke.key();
        const auto mods = stroke.modifiers();
        const bool erase = mods == Qt::NoModifier && (key == Qt::Key_Backspace || key == Qt::Key_Delete);
        const bool cut = (mods == Qt::ControlModifier &&
            (key == Qt::Key_K || key == Qt::Key_U || key == Qt::Key_W || key == Qt::Key_Y)) ||
            (mods == Qt::AltModifier && key == Qt::Key_D);
        if ((erase || cut) && !layoutCommit(stroke)) {
            event->accept();
            if (!composing && event->type() == QEvent::KeyPress) edit(key);
            return true;
        }
    }
    return QLineEdit::event(event);
}

void LocalField::edit(int key)
{
    const auto value = text();
    const auto position = cursorPosition();
    auto start = hasSelectedText() ? selectionStart() : position;
    auto end = hasSelectedText() ? selectionEnd() : position;
    if (key == Qt::Key_Y) {
        // Never let the native limit truncate a cluster or a surrogate pair.
        if (!lastCut.isEmpty() && value.size() - (end - start) + lastCut.size() <= maxLength())
            insert(lastCut);
        return;
    }
    if (start == end) {
        if (key == Qt::Key_U) start = 0;
        if (key == Qt::Key_K) end = value.size();
        if (key == Qt::Key_W || key == Qt::Key_D) {
            QTextBoundaryFinder words(QTextBoundaryFinder::Word, value);
            words.setPosition(position);
            if (key == Qt::Key_W) {
                while (start > 0) {
                    start = words.toPreviousBoundary();
                    if (words.boundaryReasons() & QTextBoundaryFinder::StartOfItem) break;
                }
            } else {
                while (end < value.size()) {
                    end = words.toNextBoundary();
                    if (words.boundaryReasons() & QTextBoundaryFinder::EndOfItem) break;
                }
            }
        }
        if (key == Qt::Key_Backspace && start > 0) --start;
        if (key == Qt::Key_Delete && end < value.size()) ++end;
    }
    if (start == end) return;
    // Selection endpoints from accessibility or the IME can be inside a
    // cluster. Expand both edges, including combining marks and joiners.
    QTextBoundaryFinder clusters(QTextBoundaryFinder::Grapheme, value);
    clusters.setPosition(start);
    if (!clusters.isAtBoundary()) start = clusters.toPreviousBoundary();
    clusters.setPosition(end);
    if (!clusters.isAtBoundary()) end = clusters.toNextBoundary();
    if (key != Qt::Key_Backspace && key != Qt::Key_Delete) lastCut = value.mid(start, end - start);
    setSelection(start, end - start);
    del();
}
