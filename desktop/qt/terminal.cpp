#include "terminal.h"
#include "find.h"
#include "gentrix.h"
#include "keys.h"
#include "rectangle.h"
#include "selection.h"
#include "sizing.h"

#include <QApplication>
#include <QClipboard>
#include <QDialog>
#include <QDialogButtonBox>
#include <QElapsedTimer>
#include <QFontDatabase>
#include <QHBoxLayout>
#include <QInputMethod>
#include <QKeyEvent>
#include <QLabel>
#include <QMimeData>
#include <QPainter>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QScrollBar>
#include <QSet>
#include <QSocketNotifier>
#include <QTextBlock>
#include <QTextLayout>
#include <QTimer>
#include <QToolButton>
#include <optional>
#include <utility>

namespace {

QByteArray terminalKey(const QKeyEvent &event, bool applicationCursor)
{
    const auto mods = event.modifiers();
    if (mods & Qt::MetaModifier)
        return {};
    const int key = event.key();
    const bool shift = mods & Qt::ShiftModifier;
    const bool alt = mods & Qt::AltModifier;
    const bool ctrl = mods & Qt::ControlModifier;
    // Preserve the platform's text for composed characters and AltGr layouts.
    if ((mods & Qt::GroupSwitchModifier) || (ctrl && alt && !event.text().isEmpty()
                                            && event.text().front().isPrint()))
        return event.text().toUtf8();
    const int modifier = 1 + shift + 2 * alt + 4 * ctrl;
    auto sequence = [modifier](int n, char suffix, bool ss3 = false) {
        if (modifier == 1 && suffix != '~')
            return QByteArray(ss3 ? "\033O" : "\033[") + suffix;
        QByteArray bytes = "\033[" + QByteArray::number(n);
        if (modifier != 1)
            bytes += ';' + QByteArray::number(modifier);
        return bytes + suffix;
    };
    QByteArray bytes;
    switch (key) {
    case Qt::Key_Up: return sequence(1, 'A', applicationCursor);
    case Qt::Key_Down: return sequence(1, 'B', applicationCursor);
    case Qt::Key_Right: return sequence(1, 'C', applicationCursor);
    case Qt::Key_Left: return sequence(1, 'D', applicationCursor);
    case Qt::Key_Home: return sequence(1, 'H', applicationCursor);
    case Qt::Key_End: return sequence(1, 'F', applicationCursor);
    case Qt::Key_Insert: return sequence(2, '~');
    case Qt::Key_Delete: return sequence(3, '~');
    case Qt::Key_PageUp: return sequence(5, '~');
    case Qt::Key_PageDown: return sequence(6, '~');
    case Qt::Key_Escape: bytes = "\033"; break;
    case Qt::Key_Backspace: bytes = ctrl ? "\b" : "\177"; break;
    case Qt::Key_Enter: case Qt::Key_Return: bytes = "\r"; break;
    case Qt::Key_Backtab: return "\033[Z";
    case Qt::Key_Tab: bytes = shift ? "\033[Z" : "\t"; break;
    default:
        if (key >= Qt::Key_F1 && key <= Qt::Key_F4)
            return sequence(1, char('P' + key - Qt::Key_F1), true);
        if (key >= Qt::Key_F5 && key <= Qt::Key_F12) {
            constexpr int codes[] = {15, 17, 18, 19, 20, 21, 23, 24};
            return sequence(codes[key - Qt::Key_F5], '~');
        }
        if (ctrl && key >= Qt::Key_At && key <= Qt::Key_Underscore)
            bytes.append(char(key & 31));
        else if (ctrl && (key == Qt::Key_Space || key == Qt::Key_2))
            bytes.append('\0');
        else if (ctrl && key == Qt::Key_Question)
            bytes = "\177";
        else
            bytes = event.text().toUtf8();
    }
    if (alt && !bytes.isEmpty())
        bytes.prepend('\033');
    return bytes;
}

class Terminal final : public QPlainTextEdit {
public:
    Terminal(QWidget *parent, const QString &id, Access access, InputFence &fence,
             QLabel *status, QLabel *reason, QPushButton *review, QPushButton *copyButton,
             QPushButton *resume, std::function<bool()> dismiss)
        : QPlainTextEdit(parent), fence(fence), dismiss(std::move(dismiss)), observer(access == Access::Observe), status(status),
          reason(reason), review(review), copyButton(copyButton), resume(resume)
    {
        setAccessibleName("Terminal " + id);
        sizing = new SizeControl(this, id, observer);
        setReadOnly(true); // Only keeper output may edit the accessible document.
        setUndoRedoEnabled(false);
        setAcceptDrops(false);
        setLineWrapMode(NoWrap);
        setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
        setCursorWidth(0);
        connect(resume, &QPushButton::clicked, this, [this] {
            if (frame.state == GX_ERROR)
                reconnect();
            else
                requestWriter(true);
            setFocus();
        });
        connect(copyButton, &QPushButton::clicked, this, &Terminal::previewCopy);
        selectionScroll.setInterval(45);
        connect(&selectionScroll, &QTimer::timeout, this, [this] {
            auto *bar = verticalScrollBar();
            bar->setValue(bar->value() + (dragPoint.y() < 0 ? -1 : 1));
            extendSelection();
        });
        connect(this, &Terminal::copyAvailable, this, [this](bool selected) {
            if (selected) {
                rectangle.clear();
                this->review->setChecked(true);
            }
            this->copyButton->setEnabled(selected || rectangle.active());
        });
        connect(review, &QPushButton::clicked, this, [this] { setFocus(); });
        connect(review, &QPushButton::toggled, this, [this](bool held) {
            resetInput();
            setCursorWidth(held ? 1 : 0);
            if (!held) {
                stopSelection();
                clearRectangle();
            }
            if (!held && finder) {
                if (finder->extended())
                    shown.reset();
                delete std::exchange(finder, nullptr);
            }
            updateMode();
            if (!held)
                present();
            viewport()->update();
        });
        const auto bytes = id.toUtf8();
        view = gx_open(GX_ABI, sizeof(GxFrame), reinterpret_cast<const uint8_t *>(bytes.constData()),
                       bytes.size(), observer ? GX_VIEW : access == Access::Write ? GX_WRITER : GX_IDLE);
        const int fd = view ? gx_notify_fd(view) : -1;
        if (fd < 0) {
            frame.state = GX_ERROR;
            explanation = "Cannot open this view. Check the pane ID and client library.";
        } else {
            listen(fd);
        }
        updateMode();
    }

    ~Terminal() override
    {
        if (notifier)
            notifier->setEnabled(false);
        if (view)
            gx_close(view);
    }

    void reconnect()
    {
        if (frame.state != GX_ERROR || !frame.count)
            return;
        resetInput();
        // GX_ERROR disabled the old notifier. Keep the last cut and private
        // selection until the new observer verifies the original target.
        const int fd = gx_reconnect(view);
        if (fd < 0) {
            explanation = "Could not start a new observer. No input sent.";
        } else {
            delete notifier;
            listen(fd);
            frame.state = 0;
            explanation = "Reconnecting original terminal · Last known output";
        }
        updateMode();
    }

    void findOutput()
    {
        if (!shown || !preedit.isEmpty() || selecting)
            return;
        clearRectangle();
        review->setChecked(true);
        if (!finder) {
            finder = new FindBar(this, view, *shown, alternate);
            static_cast<QVBoxLayout *>(parentWidget()->layout())->insertWidget(0, finder);
        }
        finder->open();
        updateMode();
    }

    SizeControl *sizing;

    bool canDrain() const
    {
        return !sizing->controlling() && (writable() || (canRequest() && !requesting) ||
               (frame.state == GX_FINISHED && explanation.isEmpty()));
    }

    void drain(std::function<void(bool)> done)
    {
        if (!writable() || !gx_drain(view)) {
            done(!writable() && canDrain());
            return;
        }
        draining = std::move(done);
        resetInput();
        updateMode();
    }

    void requestWriter(bool manual)
    {
        if (!requesting && canRequest() && (manual || frame.state == GX_RELEASED) && gx_resume(view)) {
            requesting = true;
            resetInput();
            updateMode();
        }
    }

private:
    void listen(int fd)
    {
        notifier = new QSocketNotifier(fd, QSocketNotifier::Read, this);
        connect(notifier, &QSocketNotifier::activated, this, &Terminal::take);
    }

    QMimeData *createMimeDataFromSelection() const override
    {
        auto *data = new QMimeData;
        data->setText(Selection::text(textCursor()));
        return data;
    }

    bool writable() const { return !observer && !draining && frame.state == GX_WRITER; }
    bool canRequest() const { return !observer && (frame.state == GX_IDLE || frame.state == GX_RELEASED); }
    bool acceptsInput() const
    {
        return writable() && !resetting && !review->isChecked() && hasFocus() && isVisible();
    }

    void updateMode()
    {
        const bool held = review->isChecked();
        sizing->project(view, frame, held || bool(draining) || requesting);
        setAttribute(Qt::WA_InputMethodEnabled, writable() && !held);
        if (hasFocus())
            QGuiApplication::inputMethod()->update(Qt::ImEnabled);
        const bool disconnected = frame.state == GX_ERROR && frame.count;
        resume->setText(disconnected ? "Reconnect view" : frame.state == GX_IDLE ? "Request input" : "Resume input");
        resume->setToolTip(disconnected ? "Check the original terminal without requesting input or restarting the job" :
                           "Request a new writer for this terminal · Nothing will be resent");
        resume->setVisible(disconnected || canRequest());
        resume->setEnabled(disconnected || (canRequest() && !requesting && !held));
        const auto label = draining ? "Releasing" :
                           frame.state == GX_ERROR ? "Unavailable" :
                           frame.state == GX_FINISHED ? "Finished" :
                           frame.state == 0 ? "Connecting" : writable() ? "Writer" : "Read-only";
        status->setText(label);
        status->setStyleSheet(writable() ? "color: #39e265" : "color: #ebebeb");
        QString detail = requesting ? "Requesting input control…" : explanation;
        if (detail.isEmpty()) {
            if (draining)
                detail = "Confirming queued input and writer release…";
            else if (frame.state == GX_IDLE)
                detail = "Viewing only · Input not requested";
            else if (frame.state == GX_RELEASED)
                detail = "Input control released";
            else if (frame.state == GX_FINISHED)
                detail = "Job ended · Final output";
            else if (observer)
                detail = "Opened without requesting input control";
            else if (writable())
                detail = held ? "Input paused" : "Input enabled";
            else
                detail = "Waiting for the initial view";
        }
        if (held) {
            const QString activity = shown && *shown != frame.frame ? "New output" : "Output held";
            if (rectangle.active()) {
                const auto area = rectangle.bounds();
                detail = activity + QString(" · Rectangle %1×%2 · Arrows extend · Alt+P preview · Esc clears")
                    .arg(area.width()).arg(area.height());
            } else {
                detail = activity + " · Alt+W word · Alt+L line · Alt+R rectangle · Alt+P preview"
                         + (finder ? " · Review to resume  —  " : " · Esc to resume  —  ") + detail;
            }
        }
        reason->setText(detail);
        setAccessibleDescription(status->text() + ". " + reason->text());
    }

    void take()
    {
        // gx_take consumes the wake and replaces the entire borrowed snapshot.
        // Hidden and reviewing views drain too, but don't shape new text.
        const auto state = frame.state;
        const bool atHead = shown && *shown == frame.frame;
        if (!gx_take(view, &frame))
            return;
        if (frame.state == GX_ERROR || frame.state == GX_FINISHED)
            notifier->setEnabled(false);
        const auto message = QString::fromUtf8(reinterpret_cast<const char *>(frame.reason), frame.reason_len);
        std::function<void(bool)> released;
        if (draining && frame.state != GX_WRITER)
            released = std::exchange(draining, {});
        const bool answered = requesting && (!canRequest() || !message.isEmpty());
        if (answered)
            requesting = false;
        if (answered || state != frame.state || message != explanation ||
            (atHead && review->isChecked() && *shown != frame.frame)) {
            if (state != frame.state)
                resetInput();
            explanation = message;
            updateMode();
        } else {
            sizing->project(view, frame, review->isChecked() || bool(draining) || requesting);
        }
        present();
        if (released)
            released(frame.state == GX_RELEASED);
    }

    QTextCharFormat format(const GxPaint &run) const
    {
        auto fg = run.fg == UINT32_MAX ? palette().text().color() : QColor::fromRgb(run.fg);
        auto bg = run.bg == UINT32_MAX ? palette().base().color() : QColor::fromRgb(run.bg);
        if (run.flags & 32)
            std::swap(fg, bg);
        if (run.flags & 16)
            fg.setAlpha(140);
        QTextCharFormat result;
        result.setForeground((run.flags & 64) ? bg : fg);
        result.setBackground(bg);
        if (run.flags & 1)
            result.setFontWeight(QFont::Bold);
        if (run.flags & 2)
            result.setFontItalic(true);
        if (run.flags & 4)
            result.setFontUnderline(true);
        if (run.flags & 8)
            result.setFontStrikeOut(true);
        return result;
    }

    void present()
    {
        if (!isVisible() || selecting || review->isChecked() || !frame.count)
            return;
        if (shown != frame.frame) {
            const bool reset = !shown || size_t(document()->blockCount()) != frame.count;
            if (reset)
                setPlainText(QString(qsizetype(frame.count - 1), '\n'));
            for (size_t y = 0; y < frame.count; ++y) {
                const auto &row = frame.rows[y];
                if (!reset && row.changed <= *shown)
                    continue;
                auto block = document()->findBlockByNumber(int(y));
                const auto text = FindBar::displayText(QString::fromUtf8(reinterpret_cast<const char *>(row.text), row.len));
                if (block.text() != text) {
                    QTextCursor edit(block);
                    edit.movePosition(QTextCursor::EndOfBlock, QTextCursor::KeepAnchor);
                    if (text.isEmpty())
                        edit.removeSelectedText();
                    else
                        edit.insertText(text);
                }
                QList<QTextLayout::FormatRange> ranges;
                ranges.reserve(row.count);
                for (size_t i = 0; i < row.count; ++i) {
                    const auto &run = row.runs[i];
                    ranges.append({int(run.start), int(run.len), format(run)});
                }
                block.setUserState(row.wrapped);
                CellMap::install(block, row);
                block.layout()->setFormats(ranges);
                document()->markContentsDirty(block.position(), block.length());
            }
            shown = frame.frame;
            shownColumns = frame.cols;
            alternate = frame.alternate;
        }
        QTextCursor cursor(document());
        if (frame.cursor_y >= 0) {
            const auto block = document()->findBlockByNumber(frame.cursor_y);
            if (block.isValid())
                cursor.setPosition(block.position() + qBound(0, frame.cursor_x, block.length() - 1));
        }
        if (cursor != textCursor())
            setTextCursor(cursor);
        if (hasFocus())
            QGuiApplication::inputMethod()->update(Qt::ImCursorRectangle);
        viewport()->update(cursorRect().adjusted(-1, 0, 3, 0));
    }

    void showEvent(QShowEvent *event) override
    {
        QPlainTextEdit::showEvent(event);
        present();
    }

    void previewCopy()
    {
        if (shown && review->isChecked())
            Selection::preview(this, *shown, alternate, rectangle);
    }

    void clearRectangle()
    {
        if (!rectangle.active())
            return;
        rectangle.clear();
        copyButton->setEnabled(textCursor().hasSelection());
        if (review->isChecked())
            updateMode();
    }

    void startRectangle(const QTextCursor &hit)
    {
        if (!shown || !preedit.isEmpty())
            return;
        review->setChecked(true);
        if (finder && !finder->isHidden())
            finder->dismiss();
        if (!rectangle.start(hit, shownColumns)) {
            reason->setText("Rectangle unavailable · This view lacks terminal cell boundaries");
            return;
        }
        copyButton->setEnabled(true);
        updateMode();
    }

    void stopSelection()
    {
        selectionScroll.stop();
        selecting = false;
        unit.reset();
        origin = {};
        doubleClick.invalidate();
    }

    QTextCursor hit(QPoint point) const
    {
        auto cursor = cursorForPosition(point);
        // Qt returns the nearer insertion boundary. Select the character
        // underneath the pointer, including the second half of a wide glyph.
        if (!cursor.atBlockStart() && cursorRect(cursor).left() > point.x())
            cursor.movePosition(QTextCursor::PreviousCharacter);
        return cursor;
    }

    void beginSelection(Selection::Unit kind, QPoint point)
    {
        selecting = true;
        unit = kind;
        review->setChecked(true);
        origin = Selection::expand(hit(point), kind);
        setTextCursor(origin);
    }

    void extendSelection()
    {
        if (rectangle.active()) {
            if (rectangle.extend(hit(dragPoint)))
                updateMode();
            else
                reason->setText("Range unchanged · Missing terminal cell boundaries");
            return;
        }
        if (!unit)
            return;
        const auto target = Selection::expand(hit(dragPoint), *unit);
        auto cursor = origin;
        if (target.selectionStart() < origin.selectionStart()) {
            cursor.setPosition(origin.selectionEnd());
            cursor.setPosition(target.selectionStart(), QTextCursor::KeepAnchor);
        } else {
            cursor.setPosition(target.selectionEnd(), QTextCursor::KeepAnchor);
        }
        setTextCursor(cursor);
    }

    void mouseDoubleClickEvent(QMouseEvent *event) override
    {
        if (event->button() != Qt::LeftButton || !shown || !preedit.isEmpty())
            return QPlainTextEdit::mouseDoubleClickEvent(event);
        clearRectangle();
        doublePoint = event->position().toPoint();
        beginSelection(Selection::Unit::Word, doublePoint);
        doubleClick.start();
    }

    void mousePressEvent(QMouseEvent *event) override
    {
        const auto point = event->position().toPoint();
        const bool triple = event->button() == Qt::LeftButton && doubleClick.isValid()
            && doubleClick.elapsed() < QApplication::doubleClickInterval()
            && (doublePoint - point).manhattanLength() < QApplication::startDragDistance();
        stopSelection();
        clearRectangle();
        if (event->button() == Qt::LeftButton && event->modifiers() == Qt::AltModifier) {
            startRectangle(hit(point));
            selecting = rectangle.active();
            return;
        }
        if (triple) {
            beginSelection(Selection::Unit::Line, point);
            return;
        }
        selecting = event->button() == Qt::LeftButton;
        QPlainTextEdit::mousePressEvent(event);
    }

    void mouseMoveEvent(QMouseEvent *event) override
    {
        if (!unit && !(selecting && rectangle.active()))
            return QPlainTextEdit::mouseMoveEvent(event);
        dragPoint = event->position().toPoint();
        if ((doublePoint - dragPoint).manhattanLength() >= QApplication::startDragDistance())
            doubleClick.invalidate();
        if (dragPoint.y() < 0 || dragPoint.y() >= viewport()->height()) {
            if (!selectionScroll.isActive())
                selectionScroll.start();
        } else {
            selectionScroll.stop();
        }
        extendSelection();
    }

    void mouseReleaseEvent(QMouseEvent *event) override
    {
        if (!unit && !rectangle.active())
            QPlainTextEdit::mouseReleaseEvent(event);
        if (event->button() == Qt::LeftButton) {
            selectionScroll.stop();
            unit.reset();
            origin = {};
            selecting = false;
            present();
            if (event->source() == Qt::MouseEventSynthesizedByQt && acceptsInput())
                QGuiApplication::inputMethod()->show();
        }
    }

    void resetInput()
    {
        ++epoch;
        down.clear();
        if (fence.keys)
            fence.keys->cancel(this);
        literal.clear();
        // Posted input addressed to this widget belongs to the old focus or
        // grant, even if the same pane becomes active again before dispatch.
        QCoreApplication::removePostedEvents(this, QEvent::InputMethod);
        QCoreApplication::removePostedEvents(this, QEvent::KeyPress);
        if (preedit.isEmpty())
            return;
        resetting = true;
        fence.cancelledPreedit = true;
        fence.composing = false;
        preedit.clear();
        QGuiApplication::inputMethod()->reset();
        resetting = false;
        viewport()->update();
    }

    void focusOutEvent(QFocusEvent *event) override
    {
        resetInput();
        stopSelection();
        QPlainTextEdit::focusOutEvent(event);
    }

    void send(const QByteArray &bytes)
    {
        if (!bytes.isEmpty() && acceptsInput() &&
            !gx_send(view, reinterpret_cast<const uint8_t *>(bytes.constData()), bytes.size())) {
            // Don't submit the remainder of a line after dropping a key.
            review->setChecked(true);
            reason->setText("Input not accepted · Check the line before resuming with Esc");
        }
    }

    void pasteText()
    {
        const auto started = epoch;
        auto text = QGuiApplication::clipboard()->text();
        if (started != epoch || !acceptsInput() || text.isEmpty())
            return;
        text.replace("\r\n", "\n");
        const bool bracketed = frame.bracketed_paste;
        const auto limit = bracketed ? 65536 : 16384;
        if (text.size() > limit) {
            reason->setText("Paste too large · Nothing sent");
            return;
        }
        const auto bytes = text.toUtf8();
        if (bytes.size() > limit) {
            reason->setText("Paste too large · Nothing sent");
            return;
        }
        bool preview = false;
        for (const QChar c : text) {
            if (c.category() != QChar::Other_Control)
                continue;
            if (!bracketed || (c != '\n' && c != '\t')) {
                reason->setText("Paste refused · Control character or unprotected line break");
                return;
            }
            preview = true;
        }
        auto insert = [this, bytes, bracketed, cut = frame.frame] {
            if (!isVisible() || review->isChecked() || !writable() || cut != frame.frame ||
                !gx_paste(view, reinterpret_cast<const uint8_t *>(bytes.constData()), bytes.size(), bracketed)) {
                reason->setText("Paste not accepted · Check the destination and input mode");
            }
        };
        if (!preview) {
            insert();
            return;
        }
        auto *dialog = new QDialog(this);
        dialog->setAttribute(Qt::WA_DeleteOnClose);
        dialog->setWindowTitle("Review paste");
        auto *layout = new QVBoxLayout(dialog);
        auto *title = new QLabel("Insert in " + accessibleName() + "?\nNo Return key will be sent. The program controls how it handles the text.");
        title->setTextFormat(Qt::PlainText);
        layout->addWidget(title);
        auto *contents = new QPlainTextEdit;
        contents->setReadOnly(true);
        contents->setPlainText(text);
        contents->setAccessibleName("Clipboard text");
        layout->addWidget(contents);
        auto *buttons = new QDialogButtonBox(QDialogButtonBox::Cancel);
        auto *accept = buttons->addButton("Insert", QDialogButtonBox::AcceptRole);
        accept->setAutoDefault(false);
        auto *cancel = buttons->button(QDialogButtonBox::Cancel);
        cancel->setDefault(true);
        cancel->setFocus();
        layout->addWidget(buttons);
        connect(buttons, &QDialogButtonBox::accepted, dialog, &QDialog::accept);
        connect(buttons, &QDialogButtonBox::rejected, dialog, &QDialog::reject);
        connect(dialog, &QDialog::accepted, this, insert);
        dialog->open();
    }

    bool event(QEvent *event) override
    {
        if (selecting && (event->type() == QEvent::WindowDeactivate || event->type() == QEvent::Hide
                          || event->type() == QEvent::UngrabMouse || event->type() == QEvent::TouchCancel))
            stopSelection();
        if (event->type() == QEvent::ShortcutOverride && fence.keys && hasFocus()) {
            auto *key = static_cast<QKeyEvent *>(event);
            if (!preedit.isEmpty() || (!review->isChecked() && fence.keys->claims(*key))) {
                event->accept();
                return true;
            }
        }
        // QWidget normally takes Tab for focus traversal before keyPressEvent.
        if (event->type() == QEvent::KeyPress) {
            auto *key = static_cast<QKeyEvent *>(event);
            if ((key->key() == Qt::Key_Tab || key->key() == Qt::Key_Backtab) &&
                (acceptsInput() || (fence.keys && !review->isChecked() && fence.keys->claims(*key)))) {
                keyPressEvent(key);
                return true;
            }
        }
        return QPlainTextEdit::event(event);
    }

    void keyReleaseEvent(QKeyEvent *event) override
    {
        if (fence.keys)
            fence.keys->release(this, *event);
        if (!event->isAutoRepeat())
            down.remove(event->key());
    }

    void keyPressEvent(QKeyEvent *event) override
    {
        const int key = event->key();
        if (!hasFocus())
            return;
        // A repeat can continue its original gesture, never start a new one.
        // In particular a cancelled resize must not become a guest arrow.
        if (event->isAutoRepeat() && !down.contains(key)) {
            if (fence.keys)
                fence.keys->repeatPress(this, *event);
            return;
        }
        down.insert(key);
        if (fence.keys && !review->isChecked() && preedit.isEmpty() && isVisible() && !resetting) {
            if (event->isAutoRepeat() && fence.keys->claims(*event))
                return;
            const auto result = event->isAutoRepeat() ? KeyTable::Pass : fence.keys->press(this, *event);
            if (result != KeyTable::Pass) {
                down.remove(key);
                if (result == KeyTable::Find)
                    findOutput();
                else if (result == KeyTable::Leader)
                    literal = terminalKey(*event, frame.application_cursor);
                else if (result == KeyTable::Literal) {
                    if (literal.isEmpty() || !acceptsInput())
                        reason->setText("Literal leader unavailable · Nothing sent");
                    else
                        send(literal);
                    literal.clear();
                }
                return;
            }
        }
        const auto mods = event->modifiers();
        const bool chord = mods == (Qt::ControlModifier | Qt::ShiftModifier);
        if (chord && key == Qt::Key_F && preedit.isEmpty()) {
            if (!event->isAutoRepeat())
                findOutput();
        } else if (finder && key == Qt::Key_F3 && (mods == Qt::NoModifier || mods == Qt::ShiftModifier)) {
            clearRectangle();
            finder->step(mods == Qt::ShiftModifier);
        } else if (review->isChecked() && mods == Qt::AltModifier && key == Qt::Key_R) {
            if (!event->isAutoRepeat()) {
                if (rectangle.active())
                    clearRectangle();
                else
                    startRectangle(textCursor());
            }
        } else if (rectangle.active()) {
            if (key == Qt::Key_Escape) {
                stopSelection();
                clearRectangle();
                down.remove(key);
            } else if (key == Qt::Key_P && mods == Qt::AltModifier) {
                previewCopy();
            } else if ((chord && key == Qt::Key_C) || event->matches(QKeySequence::Copy)) {
                const auto selected = rectangle.text();
                if (!selected.isEmpty())
                    QApplication::clipboard()->setText(selected);
                else
                    reason->setText("No text in this rectangle · Clipboard unchanged");
            } else if (mods == Qt::NoModifier || mods == Qt::ShiftModifier) {
                const int dx = (key == Qt::Key_Right) - (key == Qt::Key_Left);
                const int dy = (key == Qt::Key_Down) - (key == Qt::Key_Up);
                if (dx || dy) {
                    if (rectangle.move(dx, dy))
                        updateMode();
                    else
                        reason->setText("Range unchanged · Missing terminal cell boundaries");
                }
            }
        } else if (finder && !finder->isHidden() && key == Qt::Key_Escape) {
            finder->dismiss();
            down.remove(key);
        } else if (review->isChecked() && mods == Qt::AltModifier &&
                   (key == Qt::Key_W || key == Qt::Key_L || key == Qt::Key_P)) {
            if (!event->isAutoRepeat()) {
                if (key == Qt::Key_P)
                    previewCopy();
                else
                    setTextCursor(Selection::expand(textCursor(), key == Qt::Key_W
                        ? Selection::Unit::Word : Selection::Unit::Line));
            }
        } else if (chord && key == Qt::Key_C) {
            copy();
        } else if ((chord && key == Qt::Key_S) || (key == Qt::Key_Escape && review->isChecked())) {
            if (!event->isAutoRepeat())
                review->toggle();
        } else if (key == Qt::Key_Escape && mods == Qt::NoModifier && preedit.isEmpty()
                   && dismiss && dismiss()) {
            // Holding the key that dismissed zoom must not send a later Esc.
            down.remove(key);
        } else if (!acceptsInput()) {
            QPlainTextEdit::keyPressEvent(event);
        } else if (!preedit.isEmpty()) {
            if (key == Qt::Key_Escape)
                resetInput();
            else if (key == Qt::Key_Enter || key == Qt::Key_Return)
                QGuiApplication::inputMethod()->commit();
        } else if ((chord && key == Qt::Key_V) || (mods == Qt::ShiftModifier && key == Qt::Key_Insert)) {
            if (!event->isAutoRepeat())
                pasteText();
        } else {
            send(terminalKey(*event, frame.application_cursor));
        }
    }

    void inputMethodEvent(QInputMethodEvent *event) override
    {
        if (fence.keys)
            fence.keys->cancel(this);
        if (!acceptsInput()) {
            event->ignore();
            return;
        }
        // Never edit the server's text, replay a preedit, or turn a candidate
        // selection into Return. The only bytes sent are the explicit commit.
        if (event->replacementLength() || event->replacementStart()) {
            reason->setText("The terminal cannot replace surrounding text");
            resetInput();
            return;
        }
        if (!event->commitString().isEmpty()) {
            if (fence.cancelledPreedit)
                reason->setText("Composition cancelled · Start a new composition here");
            else
                send(event->commitString().toUtf8());
        }
        preedit = event->preeditString();
        fence.composing = !preedit.isEmpty();
        if (!preedit.isEmpty() && fence.cancelledPreedit) {
            fence.cancelledPreedit = false;
            updateMode();
        }
        preeditCursor = int(preedit.size());
        for (const auto &attr : event->attributes()) {
            if (attr.type == QInputMethodEvent::Cursor)
                preeditCursor = qBound(0, attr.start, int(preedit.size()));
        }
        event->accept();
        viewport()->update();
        QGuiApplication::inputMethod()->update(Qt::ImCursorRectangle);
    }

    QVariant inputMethodQuery(Qt::InputMethodQuery query) const override
    {
        switch (query) {
        case Qt::ImEnabled: return writable() && !review->isChecked();
        case Qt::ImCursorRectangle: {
            auto rect = cursorRect().translated(viewport()->pos());
            rect.translate(fontMetrics().horizontalAdvance(preedit, preeditCursor), 0);
            return rect;
        }
        case Qt::ImSurroundingText: case Qt::ImCurrentSelection:
        case Qt::ImTextBeforeCursor: case Qt::ImTextAfterCursor: return QString();
        case Qt::ImCursorPosition: case Qt::ImAnchorPosition: case Qt::ImAbsolutePosition: return 0;
        default: return QPlainTextEdit::inputMethodQuery(query);
        }
    }

    void paintEvent(QPaintEvent *event) override
    {
        QPlainTextEdit::paintEvent(event);
        if (review->isChecked() || frame.cursor_y < 0 || !hasFocus())
            return;
        QPainter painter(viewport());
        auto caret = cursorRect();
        caret.setWidth(2);
        if (!preedit.isEmpty()) {
            auto area = caret;
            area.setWidth(fontMetrics().horizontalAdvance(preedit));
            painter.fillRect(area, palette().base());
            painter.setPen(palette().text().color());
            painter.drawText(area, Qt::AlignLeft | Qt::AlignVCenter, preedit);
            painter.drawLine(area.bottomLeft(), area.bottomRight());
            caret.translate(fontMetrics().horizontalAdvance(preedit, preeditCursor), 0);
        }
        auto color = writable() ? QColor("#39e265") : palette().text().color();
        if (preedit.isEmpty() && frame.cursor_shape != 1) {
            caret.setWidth(fontMetrics().horizontalAdvance('M'));
            if (frame.cursor_shape == 2)
                caret.setTop(caret.bottom() - 1);
            else
                color.setAlpha(145);
        }
        painter.fillRect(caret, color);
    }

    InputFence &fence;
    std::function<bool()> dismiss;
    QByteArray literal;
    const bool observer;
    QLabel *status;
    QLabel *reason;
    QPushButton *review;
    QPushButton *copyButton;
    QPushButton *resume;
    std::function<void(bool)> draining;
    bool requesting = false;
    GxView *view = nullptr;
    QSocketNotifier *notifier = nullptr;
    GxFrame frame{};
    std::optional<uint64_t> shown;
    int shownColumns = 0;
    Rectangle rectangle{this};
    FindBar *finder = nullptr;
    bool alternate = false;
    QString explanation, preedit;
    QSet<int> down;
    int preeditCursor = 0;
    uint64_t epoch = 0;
    bool resetting = false;
    bool selecting = false;
    QElapsedTimer doubleClick;
    QTimer selectionScroll;
    QPoint doublePoint, dragPoint;
    std::optional<Selection::Unit> unit;
    QTextCursor origin;
};

} // namespace

QWidget *makePane(QWidget *parent, const QString &id, Access access, InputFence &fence,
                  std::function<bool()> dismiss, QWidget *grip)
{
    auto *page = new QWidget(parent);
    auto *layout = new QVBoxLayout(page);
    layout->setContentsMargins(0, 0, 0, 0);
    auto *status = new QLabel;
    status->setObjectName("status");
    auto *reason = new QLabel;
    reason->setTextFormat(Qt::PlainText);
    reason->setObjectName("hint");
    reason->setWordWrap(true);
    auto *review = new QPushButton("Review");
    review->setCheckable(true);
    review->setToolTip("Hold output and use Shift + arrows to select · Ctrl + Shift + S");
    auto *copy = new QPushButton("Copy…");
    copy->setObjectName("previewCopy");
    copy->setToolTip("Preview the selection · Alt+P in Review · Ctrl+Shift+C copies exact text directly");
    copy->setEnabled(false);
    auto *resume = new QPushButton("Resume input");
    resume->setObjectName("resumeInput");
    auto *terminal = new Terminal(page, id, access, fence, status, reason, review, copy, resume, std::move(dismiss));
    layout->addWidget(terminal, 1);
    auto *find = new QToolButton;
    find->setObjectName("findOutput");
    find->setText("Find");
    find->setAccessibleName("Find in terminal output");
    find->setToolTip("Find in held output and retained history");
    find->setStyleSheet("QToolButton { padding: 4px; border: 1px solid #393939; border-radius: 4px; } QToolButton:focus, QToolButton:hover { border-color: #39e265; }");
    QObject::connect(find, &QToolButton::clicked, terminal, &Terminal::findOutput);
    auto *bar = new QHBoxLayout;
    bar->setSpacing(4);
    if (grip)
        bar->addWidget(grip);
    bar->addWidget(status, 1);
    for (auto *button : {review, copy})
        button->setStyleSheet("QPushButton { padding: 0 6px; min-height: 30px; border-radius: 4px; }");
    bar->addWidget(terminal->sizing);
    bar->addWidget(find);
    bar->addWidget(review);
    bar->addWidget(copy);
    layout->addLayout(bar);
    // State changes must not push the divider. Keep the longest ownership
    // label reachable and give explanations a full line of their own.
    status->setMinimumWidth(status->fontMetrics().horizontalAdvance("Unavailable"));
    layout->addWidget(reason);
    layout->addWidget(resume);
    page->setFocusProxy(terminal);
    return page;
}

bool canDrainPane(QWidget *pane)
{
    return static_cast<Terminal *>(pane->focusProxy())->canDrain();
}

void drainPane(QWidget *pane, std::function<void(bool)> done)
{
    static_cast<Terminal *>(pane->focusProxy())->drain(std::move(done));
}

void commitPaneDivider(QWidget *pane)
{
    static_cast<Terminal *>(pane->focusProxy())->sizing->commitDivider();
}

void reconnectPane(QWidget *pane)
{
    static_cast<Terminal *>(pane->focusProxy())->reconnect();
}

void resumePane(QWidget *pane)
{
    static_cast<Terminal *>(pane->focusProxy())->requestWriter(false);
}
