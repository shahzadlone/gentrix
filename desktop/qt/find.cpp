#include "find.h"

#include <QApplication>
#include <QHBoxLayout>
#include <QInputMethodEvent>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QScrollBar>
#include <QSocketNotifier>
#include <QTextBlock>
#include <QTextLayout>
#include <QToolButton>
#include <QVBoxLayout>
#include <algorithm>
#include <cerrno>
#include <unistd.h>
#include <utility>

// QTextDocument interprets these as structure. Keep one UTF-16 unit per
// separator, both in the live grid and in the retained prefix.
QString FindBar::displayText(QString text)
{
    for (auto &ch : text)
        if (ch == QChar::ParagraphSeparator || ch == QChar::LineSeparator ||
            ch.unicode() == 0xfdd0 || ch.unicode() == 0xfdd1)
            ch = QChar::ReplacementCharacter;
    return text;
}

QString FindBar::copyText(const QTextCursor &selection)
{
    const int start = selection.selectionStart(), end = selection.selectionEnd();
    QString result;
    result.reserve(end - start);
    for (auto block = selection.document()->findBlock(start); block.isValid() && block.position() < end;
         block = block.next()) {
        const int first = qMax(0, start - block.position());
        const int limit = end - block.position();
        result += QStringView(block.text()).sliced(first, qMin(limit, block.length() - 1) - first);
        if (limit >= block.length() && block.userState() != 1)
            result += '\n';
    }
    return result;
}

FindBar::FindBar(QPlainTextEdit *screen, GxView *view, uint64_t frame, bool alternate)
    : QWidget(screen->parentWidget()), screen(screen)
{
    setObjectName("terminalFind");
    setStyleSheet(R"(
        QLineEdit { background: #0b0b0b; border: 1px solid #393939; padding: 4px; selection-background-color: #216539; }
        QToolButton { border: 1px solid #393939; padding: 4px; border-radius: 4px; }
        QToolButton:disabled, QLabel#findScope { color: #aaa; }
        QLineEdit:focus, QToolButton:focus { border-color: #39e265; }
        QLabel#findCount { color: #39e265; }
    )");
    auto *box = new QVBoxLayout(this);
    box->setContentsMargins(0, 0, 0, 0);
    box->setSpacing(2);
    auto *line = new QHBoxLayout;
    line->setSpacing(6);
    box->addLayout(line);
    query = new QLineEdit;
    query->setObjectName("findQuery");
    query->setAccessibleName("Find in terminal output");
    query->setPlaceholderText("Find in output");
    query->setClearButtonEnabled(true);
    query->setMaxLength(4096);
    query->installEventFilter(this);
    line->addWidget(query, 1);
    count = new QLabel;
    count->setObjectName("findCount");
    line->addWidget(count);
    auto button = [&](const QString &label, const QString &name) {
        auto *control = new QToolButton;
        control->setText(label);
        control->setAccessibleName(name);
        control->setToolTip(name);
        control->installEventFilter(this);
        line->addWidget(control);
        return control;
    };
    previous = button("↑", "Previous match · Shift+Enter");
    next = button("↓", "Next match · Enter");
    auto *close = button("×", "Close Find and keep output held · Esc");
    scope = new QLabel("Reading history…");
    scope->setObjectName("findScope");
    scope->setWordWrap(true);
    box->addWidget(scope);
    connect(query, &QLineEdit::textChanged, this, &FindBar::search);
    connect(previous, &QToolButton::clicked, this, [this] { step(true); });
    connect(next, &QToolButton::clicked, this, [this] { step(false); });
    connect(close, &QToolButton::clicked, this, &FindBar::dismiss);
    previous->setEnabled(false);
    next->setEnabled(false);
    if (alternate) {
        index("Alternate screen only");
    } else if ((fd = gx_history(view, frame)) >= 0) {
        notifier = new QSocketNotifier(fd, QSocketNotifier::Read, this);
        connect(notifier, &QSocketNotifier::activated, this, &FindBar::readHistory);
    } else {
        index("Screen only · History unavailable");
    }
}

FindBar::~FindBar() { stop(); }

void FindBar::stop()
{
    if (fd >= 0) {
        notifier->setEnabled(false);
        ::close(std::exchange(fd, -1));
    }
}

void FindBar::open()
{
    show();
    query->setFocus();
    query->selectAll();
}

void FindBar::dismiss()
{
    if (fd >= 0) {
        stop();
        pending = {};
        index("Screen only · History loading cancelled");
    }
    hide();
    screen->setFocus();
}

bool FindBar::eventFilter(QObject *object, QEvent *event)
{
    if (object == query && event->type() == QEvent::InputMethod)
        composing = !static_cast<QInputMethodEvent *>(event)->preeditString().isEmpty();
    if (object == query && event->type() == QEvent::FocusOut)
        composing = false;
    if (event->type() != QEvent::KeyPress || composing)
        return false;
    const auto *k = static_cast<QKeyEvent *>(event);
    if (k->key() == Qt::Key_Escape) {
        dismiss();
    } else if (k->key() == Qt::Key_F3 || (object == query && (k->key() == Qt::Key_Return || k->key() == Qt::Key_Enter))) {
        step(k->modifiers().testFlag(Qt::ShiftModifier));
    } else if (k->key() == Qt::Key_C && k->modifiers() == (Qt::ControlModifier | Qt::ShiftModifier)) {
        screen->copy();
    } else {
        return false;
    }
    return true;
}

void FindBar::readHistory()
{
    char bytes[32768];
    for (;;) {
        const auto n = ::read(fd, bytes, sizeof(bytes));
        if (n < 0 && errno == EINTR)
            continue;
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK))
            return;
        if (n <= 0 || pending.size() + n > 8 * 1024 * 1024) {
            if (n != 0)
                pending.clear();
            break;
        }
        pending.append(bytes, n);
    }
    stop();
    auto data = std::exchange(pending, QByteArray());
    if (data == "changed") {
        index("Screen only · Output changed before history loaded");
        return;
    }
    const bool gap = data.endsWith('~');
    if (!gap && !data.endsWith('+')) {
        index("Screen only · History unavailable");
        return;
    }
    data.chop(1);
    const auto doc = QJsonDocument::fromJson(data);
    if (!doc.isArray()) {
        index("Screen only · History unavailable");
        return;
    }
    const auto rows = doc.array();
    historyRows = rows.size();
    if (historyRows) {
        QString prefix;
        prefix.reserve(data.size());
        for (const auto &row : rows) {
            prefix += row.toObject()["text"].toString();
            prefix += '\n';
        }
        // Inserting at zero changes the first block's layout and shifts the
        // selection. Restore the exact screen anchor, including a zero offset.
        auto *document = screen->document();
        auto first = document->firstBlock();
        const int state = first.userState();
        const auto formats = first.layout()->formats();
        const int position = screen->textCursor().position(), anchor = screen->textCursor().anchor();
        const int top = screen->verticalScrollBar()->value(), left = screen->horizontalScrollBar()->value();
        const int shift = prefix.size();
        QTextCursor(document).insertText(displayText(std::move(prefix)));
        auto block = document->firstBlock();
        for (const auto &row : rows) {
            block.setUserState(row.toObject()["wrapped"].toBool());
            block = block.next();
        }
        block.setUserState(state);
        block.layout()->setFormats(formats);
        QTextCursor cursor(document);
        cursor.setPosition(shift + anchor);
        cursor.setPosition(shift + position, QTextCursor::KeepAnchor);
        screen->setTextCursor(cursor);
        screen->verticalScrollBar()->setValue(top + historyRows);
        screen->horizontalScrollBar()->setValue(left);
    }
    index(QString("Screen + %1 history rows").arg(historyRows) + (gap ? " · Earlier output lost" : ""));
}

void FindBar::index(const QString &description)
{
    scope->setText(description + "   ·   Enter next   ·   Shift+Enter previous   ·   Esc closes Find");
    text.reserve(screen->document()->characterCount());
    for (auto block = screen->document()->firstBlock(); block.isValid(); block = block.next()) {
        text += block.text();
        if (block.userState() == 1)
            seams.append(text.size());
        else
            text += '\n';
    }
    search();
}

void FindBar::search()
{
    if (fd >= 0)
        return;
    const auto needle = query->text();
    hits = needle.isEmpty() ? 0 : text.count(needle, Qt::CaseInsensitive);
    previous->setEnabled(hits != 0);
    next->setEnabled(hits != 0);
    if (!hits) {
        count->setText(needle.isEmpty() ? "" : "No match");
        if (offset >= 0) {
            auto cursor = screen->textCursor();
            cursor.clearSelection();
            screen->setTextCursor(cursor);
        }
        offset = -1;
        return;
    }
    current = 1;
    offset = text.indexOf(needle, 0, Qt::CaseInsensitive);
    select();
}

void FindBar::step(bool backwards)
{
    if (!hits)
        return;
    const auto needle = query->text();
    if (backwards) {
        current = current == 1 ? hits : current - 1;
        offset = text.lastIndexOf(needle, current == hits ? -1 : offset - 1, Qt::CaseInsensitive);
    } else {
        current = current == hits ? 1 : current + 1;
        offset = text.indexOf(needle, current == 1 ? 0 : offset + 1, Qt::CaseInsensitive);
    }
    select();
}

void FindBar::select()
{
    // One document paragraph separator is absent from the logical text at
    // each soft wrap. A match ending on a seam excludes it; a start skips it.
    const int end = offset + query->text().size();
    const auto begin = seams.cbegin(), limit = seams.cend();
    QTextCursor cursor(screen->document());
    cursor.setPosition(offset + (std::upper_bound(begin, limit, offset) - begin));
    cursor.setPosition(end + (std::lower_bound(begin, limit, end) - begin), QTextCursor::KeepAnchor);
    screen->setTextCursor(cursor);
    // ensureCursorVisible alone can leave the start of a wrapped match above
    // the viewport when moving backwards through history.
    screen->centerCursor();
    count->setText(QString("%1 / %2").arg(current).arg(hits));
}
