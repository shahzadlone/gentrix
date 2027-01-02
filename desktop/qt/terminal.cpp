#include "colors.h"
#include "terminal.h"
#include "terminal_controls.h"
#include "copy_mode.h"
#include "cursor_trace.h"
#include "scene.h"
#include "find.h"
#include "gentrix.h"
#include "history.h"
#include "inline_images.h"
#include "keys.h"
#include "paint.h"
#include "pointer.h"
#include "rectangle.h"
#include "recovery.h"
#include "selection.h"
#include "sizing.h"
#include "typography.h"

#include <QApplication>
#include <QClipboard>
#include <QContextMenuEvent>
#include <QDialog>
#include <QDialogButtonBox>
#include <QElapsedTimer>
#include <QFontDatabase>
#include <QFontMetricsF>
#include <QHBoxLayout>
#include <QInputMethod>
#include <QJsonDocument>
#include <QJsonObject>
#include <QKeyEvent>
#include <QLabel>
#include <QMenu>
#include <QMimeData>
#include <QPainter>
#include <QPlainTextEdit>
#include <QPointer>
#include <QPushButton>
#include <QResizeEvent>
#include <QScrollBar>
#include <QHash>
#include <QtEndian>
#include <QSocketNotifier>
#include <QTextBlock>
#include <QTextLayout>
#include <QTimer>
#include <QToolButton>
#include <QWindow>
#include <cstring>
#include <memory>
#include <optional>
#include <string_view>
#include <utility>

namespace {

// Keep toolkit codes out of the protocol. Named keys use Kitty functional
// numbers; the keeper chooses the actual encoding when it processes the key.
quint16 symbol(const QKeyEvent &event)
{
    const int key = event.key();
    if (event.modifiers() & Qt::KeypadModifier) {
        if (key >= Qt::Key_0 && key <= Qt::Key_9)
            return 57399 + key - Qt::Key_0;
        switch (key) {
        case Qt::Key_Period: return 57409;
        case Qt::Key_Slash: return 57410;
        case Qt::Key_Asterisk: return 57411;
        case Qt::Key_Minus: return 57412;
        case Qt::Key_Plus: return 57413;
        case Qt::Key_Enter: case Qt::Key_Return: return 57414;
        case Qt::Key_Equal: return 57415;
        case Qt::Key_Comma: return 57416;
        }
    }
    switch (key) {
    case Qt::Key_Escape: return 27;
    case Qt::Key_Backspace: return 127;
    case Qt::Key_Enter: case Qt::Key_Return: return 13;
    case Qt::Key_Tab: case Qt::Key_Backtab: return 9;
    case Qt::Key_Insert: return 57348;
    case Qt::Key_Delete: return 57349;
    case Qt::Key_Left: return 57350;
    case Qt::Key_Right: return 57351;
    case Qt::Key_Up: return 57352;
    case Qt::Key_Down: return 57353;
    case Qt::Key_PageUp: return 57354;
    case Qt::Key_PageDown: return 57355;
    case Qt::Key_Home: return 57356;
    case Qt::Key_End: return 57357;
    }
    if (key >= Qt::Key_F1 && key <= Qt::Key_F25)
        return 57364 + key - Qt::Key_F1;
    if (key >= Qt::Key_A && key <= Qt::Key_Z)
        return 'a' + key - Qt::Key_A;
    if (key < 32 || key > 126)
        return 0;
    constexpr std::string_view shifted = "~!@#$%^&*()_+{}|:\"<>?";
    constexpr std::string_view base = "`1234567890-=[]\\;',./";
    const auto i = shifted.find(char(key));
    return i == shifted.npos ? key : base[i];
}

quint8 modifiers(const QKeyEvent &event)
{
    const auto mods = event.modifiers();
    return ((mods & Qt::ShiftModifier) || event.key() == Qt::Key_Backtab ? 1 : 0)
         | (mods & Qt::AltModifier ? 2 : 0) | (mods & Qt::ControlModifier ? 4 : 0);
}

QByteArray keyRecord(quint16 code, quint8 action, quint8 mods, const QByteArray &text = {})
{
    QByteArray data(4 + text.size(), Qt::Uninitialized);
    data[0] = char(action);
    data[1] = char(mods);
    qToBigEndian(code, data.data() + 2);
    if (!text.isEmpty())
        std::memcpy(data.data() + 4, text.constData(), text.size());
    return data;
}

QByteArray terminalKey(const QKeyEvent &event)
{
    const auto mods = event.modifiers();
    if (mods & (Qt::MetaModifier | Qt::GroupSwitchModifier))
        return {};
    const quint16 code = symbol(event);
    if (!code)
        return {};
    const auto text = event.text();
    QByteArray layout;
    if (!text.isEmpty() && text.front().isPrint())
        layout = text.toUtf8();
    else if ((mods & Qt::ControlModifier) && event.key() >= 32 && event.key() <= 126) {
        // Qt can supply an already-transformed C0/DEL. The encoder needs
        // the layout symbol before Ctrl, distinct from its underlying key.
        const auto letter = event.key() >= Qt::Key_A && event.key() <= Qt::Key_Z;
        layout.append(char(letter && !(mods & Qt::ShiftModifier) ? code : event.key()));
    }
    return keyRecord(code, event.isAutoRepeat() ? 2 : 1, modifiers(event), layout);
}

// Keep composition out of the accessible guest document. Shape once per
// change; the input method and paint must use the same visual cursor edge.
class Preedit {
public:
    bool isEmpty() const { return !layout; }
    void clear() { layout.reset(); }

    void set(const QInputMethodEvent &event, QWidget *surface)
    {
        if (event.preeditString().isEmpty()) return clear();
        layout.emplace(event.preeditString(), surface->font(), surface);
        cursor = int(event.preeditString().size());
        visible = true;
        for (const auto &attr : event.attributes()) {
            if (attr.type == QInputMethodEvent::Cursor) {
                cursor = qBound(0, attr.start, cursor);
                visible = attr.length != 0;
            }
        }
        QTextOption options;
        options.setWrapMode(QTextOption::NoWrap);
        options.setAlignment(Qt::AlignLeft | Qt::AlignAbsolute);
        layout->setTextOption(options);
        layout->setCacheEnabled(true);
        layout->beginLayout();
        layout->createLine();
        layout->endLayout();
    }

    struct Position { QRect area, caret; };
    Position place(QRect cell, QSize viewport) const
    {
        const auto line = layout->lineAt(0);
        const int offset = qRound(line.cursorToX(cursor));
        const int width = qMax(offset, qCeil(line.horizontalAdvance())) + 2;
        const int height = qMax(cell.height(), qCeil(line.height()));
        // Shift a short composition as one unit. For a line wider than the
        // view, pan the overlay around its caret, never the shared grid.
        const int room = viewport.width() - width;
        const int x = room >= 0 ? qBound(0, cell.left(), room)
                                : qBound(room, viewport.width() / 2 - offset, 0);
        const int y = qBound(0, cell.top(), qMax(0, viewport.height() - height));
        return {{x, y, width, height}, {x + offset, y, 2, height}};
    }

    void paint(QPainter &painter, Position pos, const QPalette &palette) const
    {
        painter.fillRect(pos.area, palette.base());
        painter.setPen(palette.text().color());
        layout->draw(&painter, pos.area.topLeft());
        painter.drawLine(pos.area.bottomLeft(), pos.area.bottomRight());
        if (visible) painter.fillRect(pos.caret, palette.link());
    }

private:
    std::optional<QTextLayout> layout;
    int cursor = 0;
    bool visible = true;
};

class Terminal final : public Selection::PlainOutput {
public:
    Terminal(QWidget *parent, const QString &id, Access access, InputFence &fence,
             QToolButton *status, QLabel *reason, QPushButton *review, QPushButton *copyButton,
             QPushButton *resume, std::function<bool()> dismiss, const QByteArray &selection)
        : PlainOutput(parent), fence(fence), dismiss(std::move(dismiss)),
          observer(access == Access::Observe || access == Access::TemporaryObserve || access == Access::ColdObserve ||
                   access == Access::BoundObserve),
          cold(access == Access::ColdObserve || access == Access::ColdRequest),
          bound(cold || access == Access::BoundObserve || access == Access::BoundRequest || access == Access::BoundWrite), status(status),
          reason(reason), review(review), copyButton(copyButton), resume(resume)
    {
        setAccessibleName("Terminal " + id);
        sizing = new SizeControl(this, id, observer);
        setReadOnly(true); // Only keeper output may edit the accessible document.
        setUndoRedoEnabled(false);
        setAcceptDrops(false);
        setLineWrapMode(NoWrap);
        setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        sizing->setType(QFontDatabase::systemFont(QFontDatabase::FixedFont), TerminalType::DefaultPadding);
        setCursorWidth(0);
        connect(verticalScrollBar(), &QScrollBar::valueChanged, this, &Terminal::clearTraces);
        connect(horizontalScrollBar(), &QScrollBar::valueChanged, this, &Terminal::clearTraces);
        for (auto *bar : {horizontalScrollBar(), verticalScrollBar()})
            connect(bar, &QScrollBar::actionTriggered, this, [this] {
                pendingReturn.reset();
                resizeAnchor.reset();
            });
        connect(resume, &QPushButton::clicked, this, [this] {
            if (recovery) return recovery();
            if (frame.state == GX_ERROR)
                reconnect();
            else
                requestWriter(true);
            setFocus();
        });
        connect(status, &QToolButton::clicked, this, [this, access] {
            if (!view || !preedit.isEmpty() || selecting || this->fence.composing || !isVisible() ||
                QApplication::activeModalWidget()) return;
            TerminalControls::Release release;
            if (writable() && !this->review->isChecked()) {
                release = [this](std::function<void(bool)> done) {
                    if (!writable() || this->review->isChecked() || !preedit.isEmpty() || this->fence.composing || !isVisible()) {
                        done(false);
                        return;
                    }
                    drain([this, done = std::move(done)](bool ok) {
                        if (ok) manualOnly = true;
                        done(ok);
                    });
                };
            }
            const bool temporary = access == Access::TemporaryObserve || access == Access::TemporaryWrite;
            controls = new TerminalControls(this, view, sizing, trail, temporary, std::move(release), [this] {
                // Delivery uncertainty fences this connection permanently. Checking an
                // interruption in a live desk must not relax that input fence.
                return isVisible() && !observer && !recovery && !requesting && !this->review->isChecked() &&
                       (canRequest() || frame.state == GX_VIEW || frame.state == GX_FINISHED);
            });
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
                rejectedInput.clear();
                pendingReturn.reset();
                motions.reset();
                copyNotice.clear();
                stopSelection();
                clearRectangle();
                allPending = false;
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
        const auto bytes = selection.isEmpty() ? id.toUtf8() : selection;
        const auto mode = access == Access::ColdObserve ? GX_COLD_VIEW
                        : access == Access::ColdRequest ? GX_COLD_IDLE
                        : access == Access::TemporaryObserve ? GX_TEMP_VIEW
                        : access == Access::TemporaryWrite ? GX_TEMP_WRITER
                        : access == Access::BoundWrite ? GX_BOUND_WRITER
                        : access == Access::BoundRequest ? GX_BOUND_IDLE
                        : access == Access::BoundObserve ? GX_BOUND_VIEW
                        : !selection.isEmpty() ? GX_SELECTED : observer ? GX_VIEW : GX_WRITER;
        view = gx_open(GX_ABI, sizeof(GxFrame), reinterpret_cast<const uint8_t *>(bytes.constData()), bytes.size(), mode);
        const int fd = gx_notify_fd(view);
        if (view && cold) {
            sleeping = true;
        } else if (fd < 0) {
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

    void interrupted(const Ticket &ticket, const QJsonObject &program)
    {
        // A move changes the inspected placement, not the terminal identity.
        const bool first = !recovery;
        recovery = [this, ticket, program] { inspectOwnerLoss(window(), ticket, program); };
        if (!first) return;
        ownerMessage = program["exit"].isNull() ? "Owner unavailable · Process state unknown" : "Owner unavailable · Exit observed";
        resetInput();
        updateMode();
    }

    bool canReconnect() const
    {
        return !recovery && frame.state == GX_ERROR && view && (frame.count || bound);
    }

    void reconnect()
    {
        if (canReconnect()) startReader();
    }

    void watchFailure(std::function<void(bool)> changed)
    {
        onFailure = std::move(changed);
        if (offline) onFailure(true);
    }

    QString displayFor(const QJsonObject &target) const
    {
        if (!observer || !shown || !matches(target)) return {};
        const auto state = frame.state == GX_ERROR ? "Offline" : !frame.state ? "Reconnecting" :
            review->isChecked() ? "Review" : frame.state == GX_FINISHED ? "Finished" : "Read-only";
        return QString("%1 · Frame %2").arg(state).arg(*shown);
    }

    QSize capacityFor(const QJsonObject &target) const
    {
        if (!observer || !shown || frame.state != GX_VIEW || !isVisible() || review->isChecked() || !matches(target))
            return {};
        return textCapacity(*this, font());
    }

    QJsonValue localControls(const QJsonObject &target) const
    {
        if (!view || !shown || sleeping || recovery || frame.state == GX_ERROR) return QJsonValue::Null;
        const auto local = terminalControlScope(view);
        if (local["target"] != target) return QJsonValue::Null;
        // Neither the writer token nor a selection, title or position is public.
        auto state = sizing->localStatus();
        state["writerHere"] = local["writer"].isString();
        state["review"] = review->isChecked();
        state["keyboardFocus"] = hasFocus();
        return state;
    }

    PaneVisit visit(const QJsonObject &target) const
    {
        if (!shown || selecting || !isVisible() || pendingReturn || !matches(target)) return {};
        const auto held = review->isChecked() ? heldPosition() : OutputAnchor{};
        return {held, sizing->textOverride(), held.left ? QFontMetricsF(font(), viewport()).horizontalAdvance('M') : 0};
    }

    OutputAnchor heldPosition() const
    {
        const int grid = document()->blockCount() - shownRows;
        const int top = firstVisibleBlock().blockNumber() - grid;
        if (rectangle.active()) {
            const QPoint base(0, grid);
            return {QString::number(*shown), rectangle.origin() - base, rectangle.end() - base,
                    top, horizontalScrollBar()->value(), true};
        }
        const auto point = [this, grid](int offset) {
            const auto block = document()->findBlock(offset);
            return QPoint(offset - block.position(), block.blockNumber() - grid);
        };
        const auto cursor = textCursor();
        const bool selected = cursor.hasSelection();
        const auto start = selected ? point(cursor.selectionStart()) : QPoint(0, top);
        return {QString::number(*shown), start, selected ? point(cursor.selectionEnd()) : start,
                top, horizontalScrollBar()->value()};
    }

    void returnTo(const QJsonObject &target, const PaneVisit &visit)
    {
        if (visit.held.frame.isEmpty() && !visit.textPixels) return;
        if (review->isChecked() && (selecting || motions || allPending || (finder && !finder->isHidden()))) {
            copyNotice = "Saved position not applied · Current review kept";
            updateMode();
            return;
        }
        pendingReturn = std::make_unique<Reading>(target, visit);
        if (shown) beginReturn();
    }

    void findOutput()
    {
        if (!shown || !preedit.isEmpty() || selecting)
            return;
        pendingReturn.reset();
        leaveMotions();
        clearRectangle();
        review->setChecked(true);
        allPending = false;
        history()->open(lastQuery);
        updateMode();
    }

    SizeControl *sizing;
    QAction *minimize = nullptr;
    QAction *removePane = nullptr;

    void watchMinimized(QAction *action)
    {
        indicator = action;
        notifyIndicator();
    }

    bool canDrain() const
    {
        return !sizing->controlling() && (writable() || (!recovery && sleeping && !observer) || (canRequest() && !requesting) ||
               (frame.state == GX_FINISHED && explanation.isEmpty()));
    }

    void drain(std::function<void(bool)> done)
    {
        pointer.cancel();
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
        if (!requesting && canRequest() && (manual || (!manualOnly && frame.state == GX_RELEASED)) && gx_resume(view)) {
            requesting = true;
            resetInput();
            updateMode();
        }
    }

    bool canLeaveOnHover() const
    {
        return hasFocus() && down.isEmpty() && !resetting && preedit.isEmpty() && !selecting &&
               !motions && !review->isChecked() && !textCursor().hasSelection();
    }

private:
    bool matches(const QJsonObject &target) const
    {
        const auto bytes = QJsonDocument(target).toJson(QJsonDocument::Compact);
        return gx_matches_target(view, reinterpret_cast<const uint8_t *>(bytes.constData()), bytes.size());
    }

    void beginReturn()
    {
        // Commit to the first actual cut only. Don't wait for a future frame
        // number to match an old or unverified position.
        auto &visit = pendingReturn->visit;
        auto &point = visit.held;
        if (!matches(pendingReturn->target) || (!point.frame.isEmpty() && point.frame != QString::number(*shown))) {
            pendingReturn.reset();
            if (review->isChecked()) {
                copyNotice = "Saved position expired · Current review kept";
                updateMode();
            } else {
                updateMode();
                setHint("Saved position expired · No selection restored · " + hint);
            }
            return;
        }
        if (visit.textPixels && sizing->textOverride() != *visit.textPixels)
            sizing->applyText(*visit.textPixels);
        if (visit.advance > 0) {
            point.left = qRound(point.left * QFontMetricsF(font(), viewport()).horizontalAdvance('M') / visit.advance);
            visit.advance = 0;
        }
        // Preserve the direction of an unchanged selection. A live visit
        // without held text never releases a later Review or requests input.
        if (point.frame.isEmpty() || (review->isChecked() && heldPosition() == point)) {
            pendingReturn.reset();
            return;
        }
        review->setChecked(true);
        if ((point.firstRow() < 0 || point.top < 0) && history()->loading()) {
            setHint("Reading saved position · Esc to cancel");
            return;
        }
        finishReturn();
    }

    void finishReturn()
    {
        const auto reading = std::move(pendingReturn);
        const int base = shownRows - document()->blockCount();
        const auto &point = reading->visit.held;
        if (point.firstRow() < base || point.top < base) {
            copyNotice = "Saved position unavailable · Earlier rows missing";
        } else if (point.rectangle) {
            const QPoint offset(0, base);
            if (rectangle.restore(point.start - offset, point.end - offset, shownColumns)) {
                copyButton->setEnabled(true);
                copyNotice = "Saved rectangle";
            } else {
                copyNotice = "Rectangle unavailable · Missing rows or terminal cells";
            }
            verticalScrollBar()->setValue(point.top - base);
            horizontalScrollBar()->setValue(point.left);
        } else {
            clearRectangle();
            copyNotice = restoreOutputAnchor(this, point, base, true);
        }
        updateMode();
    }

    FindBar *history()
    {
        if (!finder) {
            finder = new FindBar(this, view, *shown, alternate);
            finder->hide();
            static_cast<QVBoxLayout *>(parentWidget()->layout())->insertWidget(0, finder);
            connect(finder, &FindBar::queryChanged, this, [this](const FindQuery &query) { lastQuery = query; });
            connect(finder, &FindBar::ready, this, [this] {
                if (pendingReturn) return finishReturn();
                if (std::exchange(allPending, false))
                    selectAll();
                if (motions && !motions->ready())
                    startMotions();
                updateMode();
            });
        }
        return finder;
    }

    void keyboardCopy()
    {
        if (!shown || selecting || allPending || rectangle.active() || motions || !preedit.isEmpty())
            return;
        review->setChecked(true);
        if (finder && finder->cancelled())
            delete std::exchange(finder, nullptr);
        auto *bar = history();
        bar->cancelPattern();
        bar->hide();
        setFocus();
        motions.emplace(this, rectangle, shownColumns);
        if (!bar->loading())
            startMotions();
        updateMode();
    }

    void startMotions()
    {
        for (auto row = document()->firstBlock(); row.isValid(); row = row.next()) {
            if (!CellMap::get(row).mapped) {
                motions.reset();
                copyNotice = "Keyboard copy unavailable · Missing terminal cell boundaries";
                return;
            }
        }
        motions->begin();
        setCursorWidth(0);
        const auto queue = std::exchange(motions->queued, {});
        for (const auto &key : queue) {
            if (!motions || !hasFocus())
                break;
            motion(key);
        }
    }

    void leaveMotions()
    {
        if (!motions)
            return;
        motions->restore();
        motions.reset();
        setCursorWidth(1);
        copyButton->setEnabled(textCursor().hasSelection());
        viewport()->update();
        updateMode();
    }

    void motion(const CopyMode::Key &key)
    {
        if (!motions->ready()) {
            if (key.code == Qt::Key_Escape || motions->queued.size() >= 32 || key.text.size() > 64) {
                leaveMotions();
                copyNotice = "Keyboard copy cancelled · Clipboard unchanged";
            } else {
                motions->queued.append(key);
            }
        } else {
            const auto result = motions->press(key);
            copyButton->setEnabled(textCursor().hasSelection() || rectangle.active());
            if (result == CopyMode::Result::Restore) {
                leaveMotions();
            } else if (result == CopyMode::Result::Preview) {
                previewCopy();
            } else if (result == CopyMode::Result::Yank || result == CopyMode::Result::Copy) {
                const auto text = rectangle.active() ? rectangle.text() : Selection::text(textCursor());
                if (text.isEmpty()) {
                    copyNotice = "No selection · Clipboard unchanged";
                } else {
                    QApplication::clipboard()->setText(text);
                    if (result == CopyMode::Result::Yank)
                        leaveMotions();
                    copyNotice = QString("Copied %1 UTF-8 bytes").arg(text.toUtf8().size());
                }
            }
        }
        updateMode();
    }

    void selectOutput()
    {
        if (!shown || selecting || !preedit.isEmpty())
            return;
        leaveMotions();
        review->setChecked(true);
        clearRectangle();
        if (finder && finder->cancelled())
            delete std::exchange(finder, nullptr);
        auto *bar = history();
        bar->cancelPattern();
        bar->hide();
        setFocus();
        allPending = bar->loading();
        if (allPending) {
            // Do not copy an unrelated prior selection during asynchronous paging.
            auto cursor = textCursor();
            cursor.clearSelection();
            setTextCursor(cursor);
        } else {
            selectAll();
        }
        updateMode();
    }

    void cancelSelectAll()
    {
        if (!std::exchange(allPending, false))
            return;
        // No rows have been inserted. A subsequent request may start fresh.
        delete std::exchange(finder, nullptr);
        updateMode();
    }

    std::optional<QPoint> linkCell(const QTextCursor &cursor) const
    {
        if (!shown || cursor.isNull() || cursor.atBlockEnd() || !gx_supports_link(view))
            return {};
        const auto map = CellMap::get(cursor.block());
        const int column = map.column(cursor.positionInBlock());
        if (!map.mapped || column < 0 || column >= shownColumns)
            return {};
        return QPoint(column, cursor.blockNumber() - (document()->blockCount() - shownRows));
    }

    void contextMenuEvent(QContextMenuEvent *event) override
    {
        if (!shown || selecting || !preedit.isEmpty() ||
            (event->reason() == QContextMenuEvent::Mouse && pointer.suppressMenu()))
            return;
        auto *menu = new QMenu(this);
        menu->setAttribute(Qt::WA_DeleteOnClose);
        menu->addAction("Copy", this, &Terminal::copyOutput)->setEnabled(copyButton->isEnabled());
        menu->addAction(alternate ? "Select alternate screen" : "Select all retained output",
                        this, &Terminal::selectOutput);
        menu->addAction("Capture output…", this, &Terminal::previewCopy)
            ->setEnabled(!allPending && (!motions || motions->ready()));
        menu->addAction("Find in output…", this, &Terminal::findOutput);
        if (gx_supports_link(view)) {
            // Bind the menu to the cell at opening. A later repaint must
            // not redirect a request to a new URL at the same coordinates.
            const auto cell = linkCell(event->reason() == QContextMenuEvent::Mouse ? hit(event->pos()) : textCursor());
            auto *link = menu->addAction("Inspect link…", this, [this, cut = *shown, cell] {
                if (cell) HistoryRead::inspectLink(this, view, cut, cell->y(), cell->x());
            });
            link->setObjectName("inspectLink");
            link->setEnabled(cell.has_value());
        }
        if (auto *placement = findChild<QAction *>("floatFromPane", Qt::FindDirectChildrenOnly))
            menu->addAction(placement);
        if (minimize)
            menu->addAction(minimize);
        if (auto *move = findChild<QAction *>("moveFromPane", Qt::FindDirectChildrenOnly))
            menu->addAction(move);
        if (auto *stop = findChild<QAction *>("stopFromPane", Qt::FindDirectChildrenOnly))
            menu->addAction(stop);
        if (removePane && removePane->isVisible())
            menu->addAction(removePane);
        menu->addAction("Keyboard copy · Alt+K in Review", this, &Terminal::keyboardCopy)
            ->setEnabled(!rectangle.active() && !motions && !allPending);
        if (!observer) {
            menu->addSeparator();
            auto *route = menu->addAction("Send mouse to program when requested");
            route->setObjectName("followMouse");
            route->setCheckable(true);
            route->setChecked(pointer.enabled());
            connect(route, &QAction::toggled, this, [this](bool enabled) {
                pointer.setEnabled(enabled);
                updateMode();
            });
        }
        const bool maintain = !observer && gx_supports_maintenance(view);
        const bool clearAbove = !observer && gx_supports_prompt_clear(view);
        if (maintain || clearAbove) {
            menu->addSeparator();
            auto add = [this, menu](const QString &label, const QString &name, uint8_t operation) {
                auto *action = menu->addAction(label + "…", this, [this, operation, label, cut = *shown] {
                    reviewMaintenance(operation, label, cut);
                });
                action->setObjectName(name);
                action->setEnabled(writable() && !review->isChecked() && shown == frame.frame &&
                                   (!alternate || operation == GX_RESET));
            };
            if (clearAbove)
                add("Clear above prompt", "clearAbovePrompt", GX_CLEAR_ABOVE);
            if (maintain) {
                add("Clear view", "clearView", GX_CLEAR);
                add("Purge retained history", "purgeHistory", GX_PURGE);
                add("Reset terminal", "resetTerminal", GX_RESET);
            }
        }
        menu->popup(event->globalPos());
    }

    void reviewMaintenance(uint8_t operation, const QString &label, uint64_t cut)
    {
        if (!writable() || review->isChecked() || !isVisible() || cut != frame.frame) {
            setHint("Terminal changed · Open the menu again to review");
            return;
        }
        auto *dialog = new QDialog(this);
        dialog->setObjectName("terminalReview");
        dialog->setAttribute(Qt::WA_DeleteOnClose);
        dialog->setWindowTitle(label);
        auto *box = new QVBoxLayout(dialog);
        auto *title = new QLabel(label + "?");
        title->setStyleSheet("font-size: 17px; font-weight: 600");
        box->addWidget(title);
        auto *target = new QLabel(accessibleName() + QString("\n%1 screen · %2×%3 · Frame %4")
            .arg(alternate ? "Alternate" : "Primary").arg(frame.cols).arg(frame.count).arg(cut));
        target->setTextFormat(Qt::PlainText);
        box->addWidget(target);
        const QString scope = operation == GX_CLEAR
            ? "Move visible text, including any prompt, into bounded history. Older rows may be lost. "
              "Unfinished input stays in the program even when you can no longer see it."
            : operation == GX_CLEAR_ABOVE
            ? "Erase only visible rows above the marked shell prompt. These rows will not be added to history. "
              "Keep the prompt and input in place. Without a current OSC 133 prompt boundary nothing is cleared."
            : operation == GX_PURGE
            ? "Permanently remove retained rows above this screen. The visible grid and terminal modes stay as they are."
            : "Discard both screens, retained history and partial escape sequences. Restore emulator defaults. "
              "The program may need to redraw. This does not repair the program’s own input settings.";
        auto *detail = new QLabel(scope + "\n\nApplies to all live views of this pane. No input or signal is sent. "
                                   "The program keeps running. Held views and copies are not erased.");
        detail->setObjectName("terminalEffect");
        detail->setWordWrap(true);
        box->addWidget(detail);
        auto *buttons = new QDialogButtonBox(QDialogButtonBox::Cancel);
        auto *confirm = buttons->addButton(label, QDialogButtonBox::AcceptRole);
        confirm->setObjectName("terminalConfirm");
        confirm->setAutoDefault(false);
        auto *cancel = buttons->button(QDialogButtonBox::Cancel);
        cancel->setDefault(true);
        cancel->setFocus();
        box->addWidget(buttons);
        connect(buttons, &QDialogButtonBox::accepted, dialog, &QDialog::accept);
        connect(buttons, &QDialogButtonBox::rejected, dialog, &QDialog::reject);
        connect(dialog, &QDialog::accepted, this, [this, operation, cut] {
            if (!writable() || review->isChecked() || !isVisible() || !preedit.isEmpty() ||
                shown != cut || frame.frame != cut || !gx_maintain(view, cut, operation)) {
                setHint("Not applied · Terminal changed or input still pending");
                return;
            }
            maintenance = Pending{cut, operation};
            resetInput();
            updateMode();
        });
        QTimer::singleShot(60000, dialog, &QDialog::reject);
        dialog->ensurePolished();
        const int width = qMax(470, box->minimumSize().width());
        dialog->resize(width, box->totalHeightForWidth(width));
        dialog->open();
    }

    void copyOutput()
    {
        if (!rectangle.active()) {
            copy();
            return;
        }
        const auto selected = rectangle.text();
        if (!selected.isEmpty())
            QApplication::clipboard()->setText(selected);
        else
            setHint("No text in this rectangle · Clipboard unchanged");
    }

    void startReader()
    {
        resetInput();
        // The previous borrowed cut and any held selection stay intact
        // until the reader verifies the original target and frame floor.
        const int fd = gx_reconnect(view);
        if (fd < 0) {
            frame.state = GX_ERROR;
            explanation = "Could not start a new observer. No input sent.";
        } else {
            sleeping = false;
            delete notifier;
            listen(fd);
            frame.state = 0;
            explanation = frame.count ? "Reconnecting original terminal" : "Waiting for the initial view";
        }
        updateMode();
    }

    void paceReader(bool visible)
    {
        readerHidden = !visible;
        gx_projection_interval(view, visible ? 0 : scene ? scene->hiddenInterval() : 250);
    }

    void hideReader()
    {
        paceReader(false);
        if (!cold || !notifier || !notifier->isEnabled() || recovery || requesting || draining ||
            maintenance || sizing->controlling() || controls || writable())
            return;
        notifier->setEnabled(false);
        if (!gx_suspend(view)) {
            notifier->setEnabled(true);
            return;
        }
        sleeping = true;
        frame.state = 0;
    }

    void listen(int fd)
    {
        // An attached tab can remain hidden for its entire lifetime.
        bindScene();
        paceReader(isVisible());
        notifier = new QSocketNotifier(fd, QSocketNotifier::Read, this);
        connect(notifier, &QSocketNotifier::activated, this, &Terminal::take);
    }

    bool writable() const { return !recovery && !observer && !draining && !maintenance && frame.state == GX_WRITER; }
    bool canRequest() const { return !recovery && !observer && (frame.state == GX_IDLE || frame.state == GX_RELEASED); }
    bool acceptsInput() const
    {
        return writable() && !resetting && !review->isChecked() && hasFocus() && isVisible();
    }

    void notifyIndicator()
    {
        if (!indicator)
            return;
        const bool updated = shown && *shown != frame.frame;
        QString state;
        if (recovery)
            state = "Owner unavailable";
        else if (frame.state == GX_ERROR)
            state = "Offline";
        else if (frame.state == GX_FINISHED)
            state = "Finished";
        else if (!frame.state)
            state = "Connecting";
        else if (review->isChecked())
            state = updated ? "Review · Updated" : "Review";
        else
            state = updated ? "Updated" : writable() ? "Live · Writer" : "Live · Read-only";
        indicator->setText(parentWidget()->objectName().left(6) + " · " + state);
        indicator->setData(updated || frame.state == GX_ERROR || frame.state == GX_FINISHED || !explanation.isEmpty());
    }

    void controlLabel(const QString &label)
    {
        status->setText(label);
        status->setAccessibleName("Terminal controls · " + label);
        status->setToolTip("Check input, size and paste state for this terminal");
        deskStyle(status, QString("QToolButton { color: palette(%1); border: 1px solid palette(mid); padding: 4px; border-radius: 4px; }"
                                  "QToolButton:focus { border-color: palette(link); }")
                              .arg(writable() ? "link" : "window-text"));
    }

    bool cachedScreen() const
    {
        return trail.displayed && (recovery || frame.state == GX_ERROR || frame.state == 0);
    }

    void setHint(const QString &text)
    {
        hint = text;
        auto message = hint;
        if (!rejectedInput.isEmpty())
            message = rejectedInput + " · Check the program before leaving Review · " + message;
        if (cachedScreen())
            message = QString("Cached frame %1 · ").arg(*trail.displayed) + trail.firstShown() + " · " + message;
        if (imagesOmitted) message += " · Terminal images omitted (display limit)";
        reason->setText(message);
        auto description = status->text() + ". " + reason->text();
        if (!images.empty())
            description += images.count() == 1 ? ". 1 inline image placement"
                                               : QString(". %1 inline image placements").arg(images.count());
        setAccessibleDescription(description);
    }

    void updateMode()
    {
        // A stream can fail before the first paint or while covered. This
        // signal belongs to the view, not to its last presented frame.
        const bool failed = !recovery && (frame.state == GX_ERROR || (offline && !frame.state));
        if (offline != failed) {
            offline = failed;
            if (onFailure) onFailure(failed);
        }
        if (!traceAllowed())
            clearTraces();
        const bool held = review->isChecked();
        if (controls) controls->modeChanged(writable());
        sizing->project(view, frame, held || bool(draining) || requesting || bool(recovery));
        setAttribute(Qt::WA_InputMethodEnabled, writable() && !held);
        if (hasFocus())
            QGuiApplication::inputMethod()->update(Qt::ImEnabled);
        if (recovery) {
            controlLabel("Interrupted");
            resume->setText("Recovery details…");
            resume->setToolTip("Inspect the original task without starting a process or requesting input");
            resume->setEnabled(true);
            resume->show();
            setHint(ownerMessage);
            notifyIndicator();
            return;
        }
        const bool disconnected = canReconnect();
        resume->setText(disconnected ? "Reconnect view" : frame.state == GX_IDLE ? "Request input" : "Resume input");
        resume->setToolTip(disconnected ? "Check the original terminal without requesting input or restarting the job" :
                           "Request a new writer for this terminal · Nothing will be resent");
        resume->setVisible(disconnected || canRequest());
        resume->setEnabled(disconnected || (canRequest() && !requesting && !held));
        const auto label = maintenance ? "Updating" : draining ? "Releasing" :
                           frame.state == GX_ERROR ? "Unavailable" :
                           frame.state == GX_FINISHED ? "Finished" :
                           frame.state == 0 ? "Connecting" : writable() ? "Writer" : "Read-only";
        controlLabel(label);
        QString detail = requesting ? "Requesting input control…" : explanation;
        if (disconnected && !frame.count)
            detail = "No frame received · Pane " + parentWidget()->objectName() + " · " + detail;
        if (detail.isEmpty()) {
            if (maintenance)
                detail = "Input paused · Waiting for terminal confirmation…";
            else if (draining)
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
                detail = held ? "Input paused" : pointer.active() ? "Program mouse · Click to focus first · Shift for selection or menu"
                    : frame.mouse_tracking ? "Local mouse · Right-click for routing" : "Input enabled";
            else
                detail = "Waiting for the initial view";
        }
        if (held) {
            const QString activity = shown && *shown != frame.frame ? "New output" : "Output held";
            if (motions) {
                detail = activity + " · " + motions->description();
            } else if (allPending) {
                detail = activity + " · Reading retained output to select all · Esc cancels";
            } else if (rectangle.active()) {
                const auto area = rectangle.bounds();
                detail = activity + QString(" · Rectangle %1×%2 · Arrows extend · Alt+P preview · Esc clears")
                    .arg(area.width()).arg(area.height());
            } else {
                detail = activity + " · Alt+K keyboard copy · Ctrl+A all · Alt+W word · Alt+L line · Alt+R rectangle · Alt+P capture"
                         + (finder && !finder->isHidden() ? " · Review to resume  —  " : " · Esc to resume  —  ") + detail;
            }
            if (finder && !finder->loading() && finder->isHidden()) {
                detail = finder->coverage() + " · " + detail;
            }
        }
        if (!copyNotice.isEmpty() && held)
            detail = copyNotice + " · " + detail;
        setHint(detail);
        notifyIndicator();
    }

    void take()
    {
        // gx_take consumes the wake and replaces the entire borrowed snapshot.
        // Hidden and reviewing views drain too, but don't shape new text.
        const auto state = frame.state;
        const auto epochBefore = frame.mouse_epoch;
        const bool atHead = shown && *shown == frame.frame;
        if (!gx_take(view, &frame))
            return;
        pointer.project(view, frame);
        if (!frame.canonical_echo || frame.cursor_y < 0 || frame.mouse_tracking || frame.alternate ||
            shownColumns != frame.cols || shownRows != int(frame.count))
            clearTraces();
        // Only the child widget carries the reported title. The outer
        // window keeps its own trusted name and tab address.
        const QByteArrayView title(reinterpret_cast<const char *>(frame.title), frame.title_len);
        if (title != reportedTitle) {
            reportedTitle = QByteArray(title.data(), title.size());
            setWindowTitle(QString::fromUtf8(reportedTitle));
        }
        if (frame.state == GX_ERROR || frame.state == GX_FINISHED)
            notifier->setEnabled(false);
        const auto message = QString::fromUtf8(reinterpret_cast<const char *>(frame.reason), frame.reason_len);
        std::function<void(bool)> released;
        if (draining && frame.state != GX_WRITER)
            released = std::exchange(draining, {});
        const bool answered = requesting && (!canRequest() || !message.isEmpty());
        if (answered)
            requesting = false;
        if (frame.state == GX_WRITER && state != GX_WRITER)
            manualOnly = false;
        QString result;
        if (maintenance) {
            auto &change = *maintenance;
            if (frame.maintenance == 1)
                change.applied = true;
            if (change.applied && frame.frame > change.cut)
                result = change.operation == GX_CLEAR ? "View cleared" :
                         change.operation == GX_CLEAR_ABOVE ? "Cleared above prompt" :
                         change.operation == GX_PURGE ? "Retained history purged" : "Terminal reset";
            else if (frame.maintenance > 1)
                result = frame.maintenance == 2 ? "Not applied · Terminal changed" :
                         frame.maintenance == 3 ? "Not applied · Terminal busy or sequence incomplete" :
                         frame.maintenance == 4 && change.operation == GX_CLEAR_ABOVE ? "Not applied · No safe OSC 133 prompt boundary" :
                         frame.maintenance == 4 ? "Not supported by this host or screen" : "Terminal change refused";
            else if (frame.state != GX_WRITER)
                result = change.applied ? "Applied · Updated display unavailable" : "Terminal change unconfirmed · Not retried";
            if (!result.isEmpty())
                maintenance.reset();
        }
        if (!result.isEmpty() || answered || state != frame.state || epochBefore != frame.mouse_epoch || message != explanation ||
            (atHead && review->isChecked() && *shown != frame.frame)) {
            if (state != frame.state)
                resetInput();
            explanation = message;
            updateMode();
        } else {
            sizing->project(view, frame, review->isChecked() || bool(draining) || requesting);
            if (indicator && atHead && shown != frame.frame)
                notifyIndicator();
        }
        present();
        if (!result.isEmpty())
            setHint(result + " · " + hint);
        if (released)
            released(frame.state == GX_RELEASED);
    }

    void present()
    {
        if (!isVisible() || selecting || review->isChecked() || !frame.count)
            return;
        const bool advanced = shown != frame.frame;
        if (advanced) {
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
                    ranges.append({int(run.start), int(run.len), Paint::format(run, palette())});
                }
                block.setUserState(row.wrapped);
                CellMap::install(block, row);
                block.layout()->setFormats(ranges);
                document()->markContentsDirty(block.position(), block.length());
            }
            // An image-only change has no dirty blocks. A grid resize also
            // moves the clip boundary, even if the placements did not change.
            const auto oldCount = images.count();
            if (frame.image_count || !images.empty()) {
                if (images.project(frame) || reset || shownColumns != frame.cols)
                    viewport()->update();
            }
            shown = frame.frame;
            trail.display(frame.frame);
            if (oldCount != images.count() || imagesOmitted != frame.images_omitted || cachedScreen()) {
                imagesOmitted = frame.images_omitted;
                setHint(hint);
            }
            if (shownColumns != frame.cols || shownRows != int(frame.count)) {
                shownColumns = frame.cols;
                shownRows = int(frame.count);
                sizing->displayGrid({shownColumns, shownRows});
            }
            shownCursor = {frame.cursor_utf16, frame.cursor_y};
            alternate = frame.alternate;
        }
        QTextCursor cursor(document());
        if (frame.cursor_y >= 0) {
            const auto block = document()->findBlockByNumber(frame.cursor_y);
            if (block.isValid())
                cursor.setPosition(block.position() + qBound(0, frame.cursor_utf16, block.length() - 1));
        }
        if (cursor != textCursor())
            setTextCursor(cursor);
        if (hasFocus())
            QGuiApplication::inputMethod()->update(Qt::ImCursorRectangle);
        const auto rect = programCell();
        // Moving between halves need not change any text or the Qt cursor.
        if (!preedit.isEmpty()) viewport()->update();
        else {
            if (paintedCell != rect) viewport()->update(paintedCell);
            viewport()->update(rect);
        }
        if (advanced) {
            // Never animate passive program output. Consume at most one fresh
            // caret move per local press; no key or row contents are retained.
            if (pendingEcho.isValid() && !pendingEcho.hasExpired(echo.duration()) && traceAllowed() &&
                scene->caretEcho() && beforeEcho.y() == rect.bottom() && beforeEcho.x() != rect.left() &&
                qAbs(beforeEcho.x() - rect.left()) <= 2 * fontMetrics().horizontalAdvance('M'))
                echo.follow(beforeEcho + QPoint(0, 2), rect.bottomLeft() + QPoint(0, 2));
            else
                echo.stop();
            pendingEcho.invalidate();
        }
        if (pendingReturn) beginReturn();
    }

    void changeEvent(QEvent *event) override
    {
        QPlainTextEdit::changeEvent(event);
        if (event->type() != QEvent::PaletteChange || !shown)
            return;
        // Repaint held output in place. Reattaching or loading a new frame
        // would lose selection, history and the user's review position.
        const auto colors = palette();
        for (auto block = document()->begin(); block.isValid(); block = block.next()) {
            auto *layout = block.layout();
            auto formats = layout->formats();
            bool changed = false;
            for (qsizetype i = 0; i < formats.size(); ++i) {
                if (const auto roles = formats.at(i).format.intProperty(Paint::Defaults)) {
                    Paint::recolor(formats[i].format, roles, colors);
                    changed = true;
                }
            }
            if (changed) {
                layout->setFormats(formats);
                document()->markContentsDirty(block.position(), block.length());
            }
        }
        viewport()->update();
    }

    void showEvent(QShowEvent *event) override
    {
        QPlainTextEdit::showEvent(event);
        if (sleeping && !recovery && frame.state != GX_ERROR)
            startReader();
        else
            paceReader(true);
        bindScene();
        syncTraces();
        present();
    }

    void bindScene()
    {
        auto *owner = window()->findChild<DeskScene *>("deskScene", Qt::FindDirectChildrenOnly);
        if (scene != owner) {
            if (scene)
                disconnect(scene, nullptr, this, nullptr);
            scene = owner;
            if (scene) {
                connect(scene, &DeskScene::tracePolicyChanged, this, &Terminal::syncTraces);
                connect(scene, &DeskScene::renderingChanged, this, [this] {
                    if (readerHidden && !sleeping) paceReader(false);
                });
                connect(scene, &DeskScene::typeChanged, this, &Terminal::applyType);
                connect(scene, &DeskScene::finishChanged, this, [this] { update(); });
                applyType();
            }
        }
    }

    void applyType()
    {
        clearTraces();
        sizing->setType(scene->type().font, scene->type().padding);
    }

    bool traceAllowed() const
    {
        return scene && frame.canonical_echo && !frame.alternate && !frame.mouse_tracking && frame.cursor_y >= 0 &&
               livePointer() && !textCursor().hasSelection() && !rectangle.active() && isActiveWindow() &&
               !QWidget::mouseGrabber() && !(inputMethodHints() & (Qt::ImhHiddenText | Qt::ImhSensitiveData));
    }

    void clearTraces()
    {
        echo.stop();
        shadow.stop();
        pendingEcho.invalidate();
        lastPointer.reset();
    }

    void syncTraces()
    {
        clearTraces();
        pointer.setShadowTracking(scene && scene->pointerShadow() && !observer);
    }

    void paintTraces(QPainter &painter, const QRect &caret)
    {
        if ((shadow.damage().isEmpty() && echo.damage().isEmpty()) || !traceAllowed())
            return;
        // Clip the decorations out of every occupied line, including ANSI
        // backgrounds. Examine only rows intersecting the two small marks.
        QRegion clear;
        for (auto rect : {shadow.damage(), echo.damage()}) {
            rect &= viewport()->rect();
            if (rect.isEmpty())
                continue;
            QRegion allowed(rect);
            for (auto block = cursorForPosition(rect.topLeft()).block(); block.isValid(); block = block.next()) {
                const auto origin = blockBoundingGeometry(block).translated(contentOffset()).topLeft();
                if (origin.y() > rect.bottom())
                    break;
                auto *line = block.layout();
                if (line->lineCount())
                    allowed -= line->lineAt(0).naturalTextRect().translated(origin).toAlignedRect().adjusted(-1, 0, 1, 0);
            }
            clear += allowed;
        }
        painter.save();
        painter.setClipRegion(clear - caret);
        shadow.paint(painter, palette().brightText().color());
        echo.paint(painter, palette().link().color());
        painter.restore();
    }

    void previewCopy()
    {
        if (!shown || !preedit.isEmpty() || selecting || allPending || (motions && !motions->ready()))
            return;
        review->setChecked(true);
        if (finder)
            finder->cancelPattern();
        Selection::preview(this, {view, *shown, shownRows, shownCursor, alternate,
                                  finder ? finder->coverage() : QString()}, rectangle);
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
            setHint("Rectangle unavailable · This view lacks terminal cell boundaries");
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
                setHint("Range unchanged · Missing terminal cell boundaries");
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
        clearTraces();
        if (pointer.press(event, livePointer(), std::exchange(focusPress, false)))
            return;
        if (event->button() != Qt::LeftButton || !shown || !preedit.isEmpty())
            return QPlainTextEdit::mouseDoubleClickEvent(event);
        clearRectangle();
        doublePoint = event->position().toPoint();
        beginSelection(Selection::Unit::Word, doublePoint);
        doubleClick.start();
    }

    void mousePressEvent(QMouseEvent *event) override
    {
        pendingReturn.reset();
        clearTraces();
        if (event->button() == Qt::LeftButton)
            leaveMotions();
        cancelSelectAll();
        if (pointer.press(event, livePointer(), std::exchange(focusPress, false))) {
            doubleClick.invalidate();
            return;
        }
        if (event->button() == Qt::RightButton)
            return;
        const auto point = event->position().toPoint();
        const bool triple = event->button() == Qt::LeftButton && doubleClick.isValid()
            && doubleClick.elapsed() < QApplication::doubleClickInterval()
            && (doublePoint - point).manhattanLength() < QApplication::startDragDistance();
        stopSelection();
        clearRectangle();
        if (event->button() == Qt::LeftButton && (event->modifiers() == Qt::AltModifier ||
            event->modifiers() == (Qt::AltModifier | Qt::ShiftModifier))) {
            startRectangle(hit(point));
            selecting = rectangle.active();
            return;
        }
        if (triple) {
            beginSelection(Selection::Unit::Line, point);
            return;
        }
        const bool override = pointer.active() && livePointer() && (event->modifiers() & Qt::ShiftModifier);
        selecting = event->button() == Qt::LeftButton;
        if (selecting && override)
            setTextCursor(cursorForPosition(point));
        QPlainTextEdit::mousePressEvent(event);
    }

    void mouseMoveEvent(QMouseEvent *event) override
    {
        if (pointer.move(event, livePointer()))
            return;
        if (!event->buttons() && event->source() == Qt::MouseEventNotSynthesized && scene &&
            scene->pointerShadow() && traceAllowed()) {
            const auto point = event->position().toPoint();
            if (lastPointer)
                shadow.follow(*lastPointer, point);
            lastPointer = point;
        } else {
            shadow.stop();
            lastPointer.reset();
        }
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
        if (pointer.release(event))
            return;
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

    bool livePointer() const
    {
        return acceptsInput() && preedit.isEmpty() && !selecting && shown == frame.frame;
    }

    void wheelEvent(QWheelEvent *event) override
    {
        pendingReturn.reset();
        const bool live = livePointer();
        if (pointer.wheel(event, live)) {
            zoomRemainder = 0;
            event->accept();
            return;
        }
        if (event->modifiers() == Qt::ControlModifier) {
            // Don't let Qt's read-only document zoom bypass our view size,
            // or turn an unmappable program wheel into a local gesture.
            event->accept();
            if ((pointer.active() && live) || event->buttons() || selecting || !preedit.isEmpty() || fence.composing) {
                zoomRemainder = 0;
                return;
            }
            const int delta = qBound(-1440, event->angleDelta().y(), 1440);
            if (event->phase() == Qt::ScrollBegin || (delta && (delta < 0) != (zoomRemainder < 0)))
                zoomRemainder = 0;
            zoomRemainder += delta;
            if (const int steps = zoomRemainder / 120) sizing->stepText(steps);
            zoomRemainder = event->phase() == Qt::ScrollEnd ? 0 : zoomRemainder % 120;
            return;
        }
        zoomRemainder = 0;
        if (event->modifiers() & Qt::ControlModifier)
            QAbstractScrollArea::wheelEvent(event);
        else
            QPlainTextEdit::wheelEvent(event);
    }

    // QWidget commits the old input context before sending FocusOut, and
    // some input methods commit even on reset. Catch the native transition
    // before Qt chooses another widget and reset under the input fence.
    void watchComposition(QWindow *target)
    {
        if (compositionWindow == target) return;
        if (compositionWindow) compositionWindow->removeEventFilter(this);
        compositionWindow = target;
        if (target) target->installEventFilter(this);
        if (scene) scene->setComposing(target != nullptr);
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object != compositionWindow)
            return QPlainTextEdit::eventFilter(object, event);
        const auto type = event->type();
        if (type == QEvent::FocusAboutToChange) {
            resetInput();
        } else if (type == QEvent::MouseButtonPress || type == QEvent::MouseButtonDblClick ||
                   type == QEvent::TouchBegin || type == QEvent::Wheel) {
            const auto point = static_cast<QPointerEvent *>(event)->point(0).position().toPoint();
            if (!viewport()->rect().contains(viewport()->mapFrom(window(), point)))
                resetInput();
        }
        return false;
    }

    void resetInput()
    {
        pointer.cancel();
        zoomRemainder = 0;
        clearTraces();
        ++epoch;
        down.clear();
        if (fence.keys)
            fence.keys->cancel(this);
        literal.clear();
        // Posted input addressed to this widget belongs to the old focus or
        // grant, even if the same pane becomes active again before dispatch.
        QCoreApplication::removePostedEvents(this, QEvent::InputMethod);
        QCoreApplication::removePostedEvents(this, QEvent::KeyPress);
        if (!preedit.isEmpty()) {
            fence.cancelledPreedit = true;
            fence.composing = false;
            watchComposition(nullptr);
            preedit.clear();
            viewport()->update();
        } else if (!hasFocus() || !testAttribute(Qt::WA_InputMethodEnabled)) {
            return;
        }
        resetContext();
    }

    // XKB Compose consumes a dead key without a preedit event. Its prefix
    // belongs to the old focus/grant, but isn't a cancelled visible preedit:
    // the next complete accent must still be accepted as a standalone commit.
    void resetContext()
    {
        resetting = true;
        QGuiApplication::inputMethod()->reset();
        resetting = false;
    }

    void focusInEvent(QFocusEvent *event) override
    {
        // Qt focuses the editor before dispatching a native viewport press.
        // A click on its scrollbar can focus it too, without a matching press.
        focusPress = event->reason() == Qt::MouseFocusReason && QApplication::mouseButtons() && pointer.active();
        if (focusPress) QTimer::singleShot(0, this, [this] { focusPress = false; });
        QPlainTextEdit::focusInEvent(event);
        if (acceptsInput()) resetContext();
        if (!review->isChecked()) viewport()->update(programCell());
    }

    void focusOutEvent(QFocusEvent *event) override
    {
        viewport()->update(paintedCell);
        if (motions) {
            motions->interrupt();
            updateMode();
        }
        cancelSelectAll();
        resetInput();
        stopSelection();
        QPlainTextEdit::focusOutEvent(event);
    }

    void rejectInput(const QString &message)
    {
        // Older gestures may still arrive. Keep the first refusal visible
        // through repaint and selection changes until Review is dismissed.
        if (!rejectedInput.isEmpty()) return;
        rejectedInput = message;
        if (review->isChecked())
            updateMode();
        else
            review->setChecked(true);
    }

    void send(const QByteArray &bytes, bool gesture = false)
    {
        const auto submit = gesture ? gx_key : gx_send;
        if (!bytes.isEmpty() && acceptsInput() &&
            !submit(view, reinterpret_cast<const uint8_t *>(bytes.constData()), bytes.size())) {
            // Don't submit the remainder of a line after dropping a key.
            rejectInput("Input not accepted");
        }
    }

    void sendPress(quint64 stroke, const QByteArray &record, bool once = false)
    {
        if (!record.isEmpty() && acceptsInput()) {
            down.insert(stroke, {qFromBigEndian<quint16>(record.constData() + 2), once});
            send(record, true);
        }
    }

    void pasteText()
    {
        pointer.cancel();
        clearTraces();
        const auto started = epoch;
        auto text = QGuiApplication::clipboard()->text();
        if (started != epoch || !acceptsInput() || text.isEmpty())
            return;
        text.replace("\r\n", "\n");
        const bool bracketed = frame.bracketed_paste;
        const auto limit = bracketed ? 65536 : 16384;
        if (text.size() > limit) {
            setHint("Paste too large · Nothing sent");
            return;
        }
        const auto bytes = text.toUtf8();
        if (bytes.size() > limit) {
            setHint("Paste too large · Nothing sent");
            return;
        }
        bool preview = false;
        for (const QChar c : text) {
            if (c.category() != QChar::Other_Control)
                continue;
            if (!bracketed || (c != '\n' && c != '\t')) {
                setHint("Paste refused · Control character or unprotected line break");
                return;
            }
            preview = true;
        }
        auto insert = [this, bytes, bracketed, cut = frame.frame] {
            if (!isVisible() || review->isChecked() || !writable() || cut != frame.frame) {
                setHint("Paste not accepted · Check the destination and input mode");
            } else if (!gx_paste(view, reinterpret_cast<const uint8_t *>(bytes.constData()), bytes.size(), bracketed)) {
                rejectInput("Paste not accepted");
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

    void updateComposition()
    {
        if (preedit.isEmpty()) return;
        viewport()->update();
        QGuiApplication::inputMethod()->update(Qt::ImCursorRectangle);
    }

    void scrollContentsBy(int dx, int dy) override
    {
        QPlainTextEdit::scrollContentsBy(dx, dy);
        updateComposition();
    }

    void resizeEvent(QResizeEvent *event) override
    {
        // When a scrollbar appears Qt can temporarily collapse the other
        // range to zero. Preserve a deliberate pan, or keep a visible live
        // caret on screen as the viewport narrows.
        auto *bar = horizontalScrollBar();
        if (!resizeAnchor && shown) {
            const bool follow = !review->isChecked() && frame.cursor_y >= 0 &&
                                QRect(QPoint(), event->oldSize()).contains(cursorRect().center());
            if (follow || bar->value()) resizeAnchor = ResizeAnchor{bar->value(), follow};
        }
        QPlainTextEdit::resizeEvent(event);
        updateComposition();
        if (!resizeAnchor) return;
        if (resizeAnchor->follow && !review->isChecked()) {
            if (!viewport()->rect().contains(programCell())) ensureCursorVisible();
        } else {
            bar->setValue(resizeAnchor->left);
        }
        // A still visible bar with a zero range is about to hide. That
        // changes the viewport again, sometimes after an intervening paint.
        if (bar->maximum() || !bar->isVisible()) resizeAnchor.reset();
    }

    bool viewportEvent(QEvent *event) override
    {
        if (event->type() == QEvent::Resize || event->type() == QEvent::GrabMouse ||
            event->type() == QEvent::UngrabMouse || event->type() == QEvent::TouchBegin ||
            event->type() == QEvent::TouchCancel || event->type() == QEvent::Leave)
            clearTraces();
        if (event->type() == QEvent::UngrabMouse || event->type() == QEvent::TouchCancel)
            pointer.cancel();
        return QPlainTextEdit::viewportEvent(event);
    }

    bool event(QEvent *event) override
    {
        // QAbstractScrollArea paints the frame here; paintEvent belongs to
        // the viewport and must not blend decorations into terminal output.
        if (event->type() == QEvent::Paint && scene && scene->panelFinish() != "Outline") {
            const bool result = QPlainTextEdit::event(event);
            QPainter painter(this);
            paintPanelEdge(painter, rect(), palette(), scene->panelFinish(), hasFocus());
            return result;
        }
        if (event->type() == QEvent::FocusAboutToChange && acceptsInput() && preedit.isEmpty())
            resetContext();
        if (event->type() == QEvent::Hide) {
            resizeAnchor.reset();
            hideReader();
        }
        if (event->type() == QEvent::ScreenChangeInternal || event->type() == QEvent::FontChange ||
            event->type() == QEvent::GrabMouse || event->type() == QEvent::WindowDeactivate ||
            event->type() == QEvent::Hide
#if QT_VERSION >= QT_VERSION_CHECK(6, 6, 0)
            || event->type() == QEvent::DevicePixelRatioChange
#endif
        )
            clearTraces();
        if (event->type() == QEvent::WindowDeactivate || event->type() == QEvent::Hide
            || event->type() == QEvent::UngrabMouse || event->type() == QEvent::TouchCancel) {
            pointer.cancel();
            if (selecting)
                stopSelection();
        }
        if (event->type() == QEvent::ShortcutOverride && fence.keys && hasFocus()) {
            auto *key = static_cast<QKeyEvent *>(event);
            if (!preedit.isEmpty() || (acceptsInput() && layoutCommit(*key)) ||
                (key->isAutoRepeat() && down.value(strokeId(*key)).once) ||
                (!review->isChecked() && fence.keys->claims(*key))) {
                event->accept();
                return true;
            }
        }
        // QWidget takes Tab for traversal before keyPressEvent. An inactive
        // recipient must refuse the stroke, not change the next focus target.
        if (event->type() == QEvent::KeyPress) {
            auto *key = static_cast<QKeyEvent *>(event);
            if ((key->key() == Qt::Key_Tab || key->key() == Qt::Key_Backtab) &&
                (!hasFocus() || acceptsInput() || (fence.keys && !review->isChecked() && fence.keys->claims(*key)))) {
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
        if (!event->isAutoRepeat()) {
            const auto code = down.take(strokeId(*event)).code;
            if (code && acceptsInput() && preedit.isEmpty())
                send(keyRecord(code, 3, modifiers(*event)), true);
        }
    }

    void keyPressEvent(QKeyEvent *event) override
    {
        const int key = event->key();
        if (!hasFocus()) {
            // A Wayland keyboard can reenter before Qt activates the window.
            // The remembered recipient isn't authority to send this stroke.
            // Don't let the rest of the line through after activation either.
            // QWidget::isActiveWindow() can still be true with no focus window.
            if (event->spontaneous() && !event->isAutoRepeat() && writable() && !resetting &&
                !review->isChecked() && isVisible() && window()->focusWidget() == this &&
                QGuiApplication::focusWindow() != window()->windowHandle() && (symbol(*event) || !event->text().isEmpty()))
                rejectInput("Key not sent · Window was not active");
            return;
        }
        pendingReturn.reset();
        clearTraces();
        // A repeat can continue its original gesture, never start a new one.
        // In particular a cancelled resize must not become a guest arrow.
        const auto stroke = strokeId(*event);
        if (event->isAutoRepeat()) {
            const auto held = down.constFind(stroke);
            if (held == down.cend()) {
                if (fence.keys)
                    fence.keys->repeatPress(this, *event);
                return;
            }
            if (held->once)
                return;
        } else {
            down.insert(stroke, {});
        }
        // The layout can commit multiple UTF-16 units using an ASCII Qt key.
        // Never turn a surrogate pair or AltGr text into that key's shortcut.
        if (acceptsInput() && preedit.isEmpty() && layoutCommit(*event)) {
            if (fence.keys)
                fence.keys->cancel(this);
            if (!(event->modifiers() & Qt::MetaModifier))
                send(event->text().toUtf8());
            return;
        }
        if (fence.keys && !review->isChecked() && preedit.isEmpty() && isVisible() && !resetting) {
            if (event->isAutoRepeat() && fence.keys->claims(*event))
                return;
            const auto result = event->isAutoRepeat() ? KeyTable::Pass :
                fence.keys->press(this, *event, KeyTable::Scope::Terminal, acceptsInput());
            if (result != KeyTable::Pass) {
                down.remove(stroke);
                if (result == KeyTable::Find)
                    findOutput();
                else if (result == KeyTable::Quoted) {
                    const auto record = terminalKey(*event);
                    if (record.isEmpty()) {
                        down.insert(stroke, {0, true});
                        setHint("No terminal encoding for this key · Nothing sent");
                    } else {
                        sendPress(stroke, record, true);
                    }
                }
                else if (result == KeyTable::Leader)
                    literal = terminalKey(*event);
                else if (result == KeyTable::Literal) {
                    if (literal.isEmpty() || !acceptsInput())
                        setHint("Literal leader unavailable · Nothing sent");
                    else
                        sendPress(stroke, literal);
                    literal.clear();
                }
                return;
            }
        }
        const auto mods = event->modifiers();
        const bool chord = mods == (Qt::ControlModifier | Qt::ShiftModifier);
        if (!copyNotice.isEmpty() && key != Qt::Key_Shift && key != Qt::Key_Control && key != Qt::Key_Alt) {
            copyNotice.clear();
            updateMode();
        }
        if (motions) {
            if (chord && key == Qt::Key_F)
                findOutput();
            else if (!event->isAutoRepeat() || key != Qt::Key_Escape)
                motion({key, mods, event->text(), event->isAutoRepeat()});
            if (!motions)
                down.remove(stroke);
            return;
        }
        if (review->isChecked() && key == Qt::Key_I && mods == Qt::AltModifier) {
            if (!event->isAutoRepeat()) {
                if (const auto cell = linkCell(textCursor()))
                    HistoryRead::inspectLink(this, view, *shown, cell->y(), cell->x());
                else
                    setHint("Link inspection unavailable · Choose a displayed character on a compatible host");
            }
            return;
        }
        if (review->isChecked() && key == Qt::Key_K && mods == Qt::AltModifier) {
            if (!event->isAutoRepeat())
                keyboardCopy();
            return;
        }
        if ((review->isChecked() || !writable()) && event->matches(QKeySequence::SelectAll)) {
            if (!event->isAutoRepeat())
                selectOutput();
            down.remove(stroke);
            return;
        }
        if (allPending && key != Qt::Key_Control && key != Qt::Key_Shift && key != Qt::Key_Alt) {
            if (event->matches(QKeySequence::Copy) || (chord && key == Qt::Key_C))
                return;
            cancelSelectAll();
        }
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
                down.remove(stroke);
            } else if (key == Qt::Key_P && mods == Qt::AltModifier) {
                previewCopy();
            } else if ((chord && key == Qt::Key_C) || event->matches(QKeySequence::Copy)) {
                copyOutput();
            } else if (mods == Qt::NoModifier || mods == Qt::ShiftModifier) {
                const int dx = (key == Qt::Key_Right) - (key == Qt::Key_Left);
                const int dy = (key == Qt::Key_Down) - (key == Qt::Key_Up);
                if (dx || dy) {
                    if (rectangle.move(dx, dy))
                        updateMode();
                    else
                        setHint("Range unchanged · Missing terminal cell boundaries");
                }
            }
        } else if (finder && !finder->isHidden() && key == Qt::Key_Escape) {
            finder->dismiss();
            down.remove(stroke);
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
            down.remove(stroke);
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
            const auto record = terminalKey(*event);
            if (scene && scene->caretEcho() && traceAllowed() && !(mods & ~Qt::ShiftModifier) &&
                (key == Qt::Key_Backspace || (!event->text().isEmpty() && event->text().front().isPrint()))) {
                beforeEcho = programCell().bottomLeft();
                pendingEcho.start();
            }
            if (!record.isEmpty())
                sendPress(stroke, record);
            else if (!(mods & Qt::MetaModifier) && !event->text().isEmpty() &&
                     event->text().front().category() != QChar::Other_Control)
                send(event->text().toUtf8());
        }
    }

    void inputMethodEvent(QInputMethodEvent *event) override
    {
        clearTraces();
        if (fence.keys)
            fence.keys->cancel(this);
        if (!acceptsInput()) {
            event->ignore();
            return;
        }
        // Never edit the server's text, replay a preedit, or turn a candidate
        // selection into Return. The only bytes sent are the explicit commit.
        if (event->replacementLength() || event->replacementStart()) {
            setHint("The terminal cannot replace surrounding text");
            resetInput();
            return;
        }
        pointer.cancel();
        if (!event->commitString().isEmpty()) {
            if (fence.cancelledPreedit)
                setHint("Composition cancelled · Start a new composition here");
            else
                send(event->commitString().toUtf8());
        }
        // A commit and the next preedit can share a single platform event.
        // Sending the commit or cancelling a drag may have just entered Review.
        if (!acceptsInput()) {
            if (!event->preeditString().isEmpty()) fence.cancelledPreedit = true;
            event->accept();
            return;
        }
        preedit.set(*event, viewport());
        fence.composing = !preedit.isEmpty();
        watchComposition(fence.composing ? window()->windowHandle() : nullptr);
        if (!preedit.isEmpty() && fence.cancelledPreedit) {
            fence.cancelledPreedit = false;
            updateMode();
        }
        event->accept();
        viewport()->update();
        QGuiApplication::inputMethod()->update(Qt::ImCursorRectangle);
    }

    QRect programCell() const
    {
        auto rect = cursorRect();
        rect.setWidth(fontMetrics().horizontalAdvance('M'));
        if (frame.cursor_y < 0 || shown != frame.frame || review->isChecked()) return rect;
        // Keep one accessible text position for the whole cluster. Split the
        // actual shaped box just as Pointer::position does, not two guessed Ms.
        const auto &row = frame.rows[frame.cursor_y];
        for (size_t i = 0; i < row.span_count; ++i) {
            const auto &span = row.spans[i];
            if (span.column > frame.cursor_column) break;
            if (span.width != 2 || span.column + 1 < frame.cursor_column) continue;
            auto end = textCursor();
            if (end.blockNumber() != frame.cursor_y || end.positionInBlock() != frame.cursor_utf16) break;
            end.setPosition(end.position() + int(span.units));
            const int width = cursorRect(end).left() - rect.left();
            if (width < 2) break;
            const int half = (width + 1) / 2;
            if (frame.cursor_column == span.column) rect.setWidth(half);
            else rect = QRect(rect.x() + half, rect.y(), width - half, rect.height());
            break;
        }
        return rect;
    }

    QVariant inputMethodQuery(Qt::InputMethodQuery query) const override
    {
        switch (query) {
        case Qt::ImEnabled: return writable() && !review->isChecked();
        case Qt::ImCursorRectangle: {
            auto rect = programCell();
            if (!preedit.isEmpty()) rect = preedit.place(rect, viewport()->size()).caret;
            return rect.translated(viewport()->pos());
        }
        case Qt::ImSurroundingText: case Qt::ImCurrentSelection:
        case Qt::ImTextBeforeCursor: case Qt::ImTextAfterCursor: return QString();
        case Qt::ImCursorPosition: case Qt::ImAnchorPosition: case Qt::ImAbsolutePosition: return 0;
        default: return QPlainTextEdit::inputMethodQuery(query);
        }
    }

    void paintImageRows(const QRect &damage)
    {
        QPainter painter(viewport());
        const auto context = getPaintContext();
        auto origin = contentOffset();
        painter.setBrushOrigin(origin);
        painter.setPen(context.palette.text().color());
        const auto advance = QFontMetricsF(font(), viewport()).horizontalAdvance('M');
        // Review can prepend history to the document, never to the grid.
        const int first = document()->blockCount() - shownRows;
        for (auto block = firstVisibleBlock(); block.isValid() && origin.y() <= damage.bottom(); block = block.next()) {
            const auto height = blockBoundingRect(block).height();
            if (origin.y() + height >= damage.top()) {
                images.paintRow(painter, block, origin, block.blockNumber() - first, advance, shownColumns, damage, context);
                if (cursorWidth() && block.contains(context.cursorPosition))
                    block.layout()->drawCursor(&painter, origin, context.cursorPosition - block.position(), cursorWidth());
            }
            origin.ry() += height;
        }
    }

    void paintEvent(QPaintEvent *event) override
    {
        if (images.empty())
            QPlainTextEdit::paintEvent(event);
        else
            paintImageRows(event->rect());
        if (motions && motions->ready() && hasFocus()) {
            auto caret = cursorRect(motions->caret());
            caret.setWidth(3);
            QPainter(viewport()).fillRect(caret, palette().link());
            return;
        }
        // Before the first presentation the zeroed frame has cursor_y == 0,
        // but there is no program cell to draw, even on a focused pane.
        if (!shown || review->isChecked() || cachedScreen() || !hasFocus() || (frame.cursor_y < 0 && preedit.isEmpty()))
            return;
        QPainter painter(viewport());
        paintedCell = programCell();
        if (!preedit.isEmpty())
            return preedit.paint(painter, preedit.place(paintedCell, viewport()->size()), palette());
        auto caret = paintedCell;
        auto color = writable() ? palette().link().color() : palette().text().color();
        if (frame.cursor_shape == 1) caret.setWidth(2);
        else {
            if (frame.cursor_shape == 2)
                caret.setTop(caret.bottom() - 1);
            else
                color.setAlpha(145);
        }
        paintTraces(painter, caret);
        painter.fillRect(caret, color);
    }

    InputFence &fence;
    std::function<bool()> dismiss;
    QByteArray literal;
    const bool observer, cold, bound;
    bool offline = false;
    std::function<void(bool)> onFailure;
    bool sleeping = false;
    QToolButton *status;
    QPointer<TerminalControls> controls;
    bool manualOnly = false; // A voluntary release is not a temporary park drain.
    QLabel *reason;
    QPushButton *review;
    QPushButton *copyButton;
    QPushButton *resume;
    std::function<void(bool)> draining;
    QByteArray reportedTitle;
    struct Pending {
        uint64_t cut;
        uint8_t operation;
        bool applied = false;
    };
    std::optional<Pending> maintenance;
    bool requesting = false;
    GxView *view = nullptr;
    QSocketNotifier *notifier = nullptr;
    GxFrame frame{};
    QPointer<DeskScene> scene;
    bool readerHidden = true;
    QPointer<QAction> indicator;
    CursorTrace shadow{viewport(), CursorTrace::Pointer}, echo{viewport(), CursorTrace::Caret};
    std::optional<QPoint> lastPointer;
    QElapsedTimer pendingEcho;
    QPoint beforeEcho;
    FrameTrail trail;
    std::optional<uint64_t> shown;
    struct Reading { QJsonObject target; PaneVisit visit; };
    std::unique_ptr<Reading> pendingReturn;
    InlineImages images;
    bool imagesOmitted = false;
    QString hint;
    int shownColumns = 0;
    QString rejectedInput;
    Pointer pointer{this, [this] { rejectInput("Mouse input not accepted"); }};
    bool focusPress = false;
    Rectangle rectangle{this};
    std::optional<CopyMode> motions;
    QString copyNotice;
    FindBar *finder = nullptr;
    FindQuery lastQuery;
    bool allPending = false;
    bool alternate = false;
    int shownRows = 0;
    QPoint shownCursor;
    QRect paintedCell;
    QString explanation;
    Preedit preedit;
    QPointer<QWindow> compositionWindow;
    std::function<void()> recovery;
    QString ownerMessage;
    struct Stroke { quint16 code = 0; bool once = false; }; // zero for local gestures with no guest release
    QHash<quint64, Stroke> down;
    int zoomRemainder = 0;
    struct ResizeAnchor { int left; bool follow; };
    std::optional<ResizeAnchor> resizeAnchor;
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
                  std::function<bool()> dismiss, QWidget *grip, const QByteArray &selection, QAction *minimize,
                  QAction *remove)
{
    auto *page = new QWidget(parent);
    auto *layout = new QVBoxLayout(page);
    layout->setContentsMargins(0, 0, 0, 0);
    auto *status = new QToolButton;
    status->setObjectName("status");
    status->setFocusPolicy(Qt::StrongFocus);
    auto *reason = new QLabel;
    reason->setTextFormat(Qt::PlainText);
    reason->setObjectName("hint");
    reason->setWordWrap(true);
    auto *review = new QPushButton("Review");
    review->setCheckable(true);
    review->setToolTip("Hold output and use Shift + arrows to select · Ctrl + Shift + S");
    auto *copy = new QPushButton("Copy…");
    copy->setObjectName("previewCopy");
    copy->setToolTip("Preview the selection · Alt+P in Review captures output even without a selection");
    copy->setEnabled(false);
    auto *resume = new QPushButton("Resume input");
    resume->setObjectName("resumeInput");
    auto *terminal = new Terminal(page, id, access, fence, status, reason, review, copy, resume, std::move(dismiss), selection);
    terminal->minimize = minimize;
    layout->addWidget(terminal, 1);
    auto *find = new QToolButton;
    find->setObjectName("findOutput");
    find->setText("Find");
    find->setAccessibleName("Find in terminal output");
    find->setToolTip("Find in held output and retained history");
    deskStyle(find, "QToolButton { padding: 4px; border: 1px solid palette(mid); border-radius: 4px; } QToolButton:focus, QToolButton:hover { border-color: palette(link); }");
    QObject::connect(find, &QToolButton::clicked, terminal, &Terminal::findOutput);
    auto *bar = new QHBoxLayout;
    bar->setSpacing(4);
    if (grip)
        bar->addWidget(grip);
    bar->addWidget(status);
    bar->addStretch();
    for (auto *button : {review, copy})
        button->setStyleSheet("QPushButton { padding: 0 6px; min-height: 30px; border-radius: 4px; }");
    bar->addWidget(terminal->sizing);
    bar->addWidget(find);
    bar->addWidget(review);
    bar->addWidget(copy);
    if (remove) {
        terminal->removePane = remove;
        auto *button = new QToolButton;
        button->setObjectName("removeSplit");
        button->setDefaultAction(remove);
        button->setAccessibleName("Review removing this finished pane");
        button->setToolTip("Remove only this pane after exit and output drain…");
        button->setText("×");
        button->setFixedSize(24, 26);
        deskStyle(button, "QToolButton { border: 1px solid palette(mid); border-radius: 4px; }"
                          "QToolButton:focus, QToolButton:hover { border-color: palette(link); }");
        button->hide();
        QObject::connect(remove, &QAction::visibleChanged, button, [button, remove] {
            button->setVisible(remove->isVisible());
        });
        bar->addWidget(button);
    }
    layout->addLayout(bar);
    // State changes must not push the divider. Keep the longest ownership
    // label reachable and give explanations a full line of their own.
    status->setMinimumWidth(status->fontMetrics().horizontalAdvance("Unavailable") + 10);
    layout->addWidget(reason);
    layout->addWidget(resume);
    page->setFocusProxy(terminal);
    return page;
}

void watchPaneFailure(QWidget *pane, std::function<void(bool)> changed)
{
    static_cast<Terminal *>(pane->focusProxy())->watchFailure(std::move(changed));
}

void watchMinimizedPane(QWidget *pane, QAction *restore)
{
    static_cast<Terminal *>(pane->focusProxy())->watchMinimized(restore);
}

QString observerDisplay(QWidget *pane, const QJsonObject &target)
{
    return static_cast<Terminal *>(pane->focusProxy())->displayFor(target);
}

QSize observerCapacity(QWidget *pane, const QJsonObject &target)
{
    return static_cast<Terminal *>(pane->focusProxy())->capacityFor(target);
}

QJsonValue localPaneControls(QWidget *pane, const QJsonObject &target)
{
    return static_cast<Terminal *>(pane->focusProxy())->localControls(target);
}

PaneVisit paneVisit(QWidget *pane, const QJsonObject &target)
{
    return static_cast<Terminal *>(pane->focusProxy())->visit(target);
}

void restorePaneVisit(QWidget *pane, const QJsonObject &target, const PaneVisit &visit)
{
    static_cast<Terminal *>(pane->focusProxy())->returnTo(target, visit);
}

bool canDrainPane(QWidget *pane)
{
    return static_cast<Terminal *>(pane->focusProxy())->canDrain();
}

void drainPane(QWidget *pane, std::function<void(bool)> done)
{
    static_cast<Terminal *>(pane->focusProxy())->drain(std::move(done));
}

bool canLeavePaneOnHover(QWidget *pane)
{
    return static_cast<Terminal *>(pane->focusProxy())->canLeaveOnHover();
}

QString paneDividerGrant(QWidget *pane)
{
    return static_cast<Terminal *>(pane->focusProxy())->sizing->dividerGrant();
}

void commitPaneDivider(QWidget *pane)
{
    static_cast<Terminal *>(pane->focusProxy())->sizing->commitDivider();
}

void reconnectPane(QWidget *pane)
{
    static_cast<Terminal *>(pane->focusProxy())->reconnect();
}

void interruptPane(QWidget *pane, const Ticket &ticket, const QJsonObject &program)
{
    static_cast<Terminal *>(pane->focusProxy())->interrupted(ticket, program);
}

void resumePane(QWidget *pane)
{
    static_cast<Terminal *>(pane->focusProxy())->requestWriter(false);
}
