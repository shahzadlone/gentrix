#include "find.h"
#include "rectangle.h"

#include <QApplication>
#include <QComboBox>
#include <QSignalBlocker>
#include <QtConcurrentRun>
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

FindBar::FindBar(QPlainTextEdit *screen, GxView *view, uint64_t frame, bool alternate)
    : QWidget(screen->parentWidget()), screen(screen)
{
    setObjectName("terminalFind");
    setStyleSheet(R"(
        QLineEdit { background: #0b0b0b; border: 1px solid #393939; padding: 4px; selection-background-color: #216539; }
        QToolButton { border: 1px solid #393939; padding: 4px; border-radius: 4px; }
        QToolButton:disabled, QLabel#findScope { color: #aaa; }
        QToolButton:checked { background: #216539; color: white; }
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
    auto *options = new QHBoxLayout;
    box->addLayout(options);
    casing = new QComboBox;
    casing->setObjectName("findCase");
    casing->setAccessibleName("Case sensitivity");
    casing->addItems({"Smart case", "Match case", "Ignore case"});
    casing->setToolTip("Smart case matches case when the query contains an uppercase letter");
    casing->installEventFilter(this);
    options->addWidget(casing);
    regex = new QToolButton;
    regex->setObjectName("findRegex");
    regex->setText("Regex");
    regex->setAccessibleName("Use regular expressions");
    regex->setToolTip("PCRE2 · Non-empty, non-overlapping matches · ^ and $ follow logical lines");
    regex->setCheckable(true);
    regex->installEventFilter(this);
    options->addWidget(regex);
    count->setWordWrap(true);
    options->addWidget(count, 1);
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
    auto changed = [this] {
        emit queryChanged({query->text(), casing->currentIndex(), regex->isChecked()});
        search();
    };
    debounce.setSingleShot(true);
    debounce.setInterval(80);
    connect(&debounce, &QTimer::timeout, this, &FindBar::match);
    connect(query, &QLineEdit::textChanged, this, changed);
    connect(casing, &QComboBox::currentIndexChanged, this, changed);
    connect(regex, &QToolButton::toggled, this, changed);
    connect(screen, &QPlainTextEdit::selectionChanged, this, &FindBar::cancelPattern);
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

FindBar::~FindBar()
{
    cancelPattern();
    stop();
}

void FindBar::stop()
{
    if (fd >= 0) {
        notifier->setEnabled(false);
        ::close(std::exchange(fd, -1));
    }
}

void FindBar::open(const FindQuery &lastQuery)
{
    const bool restore = query->text() != lastQuery.text || casing->currentIndex() != lastQuery.casing ||
                         regex->isChecked() != lastQuery.regex;
    if (restore) {
        const QSignalBlocker a(query), b(casing), c(regex);
        casing->setCurrentIndex(lastQuery.casing);
        regex->setChecked(lastQuery.regex);
        query->setText(lastQuery.text);
    }
    show();
    if (restore || (lastQuery.regex && !hits))
        search();
    query->setFocus();
    query->selectAll();
}

void FindBar::dismiss()
{
    if (fd >= 0) {
        stop();
        pending = {};
        interrupted = true;
        index("Screen only · History loading cancelled");
    }
    cancelPattern();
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
        const auto cells = CellMap::get(first);
        const auto formats = first.layout()->formats();
        const int position = screen->textCursor().position(), anchor = screen->textCursor().anchor();
        const int top = screen->verticalScrollBar()->value(), left = screen->horizontalScrollBar()->value();
        const int shift = prefix.size();
        QTextCursor(document).insertText(displayText(std::move(prefix)));
        auto block = document->firstBlock();
        for (const auto &row : rows) {
            block.setUserState(row.toObject()["wrapped"].toBool());
            CellMap::install(block, row.toObject()["spans"]);
            block = block.next();
        }
        block.setUserState(state);
        cells.store(block);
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

void FindBar::index(const QString &coverage)
{
    description = coverage;
    scope->setText(description + "   ·   Enter next   ·   Shift+Enter previous   ·   Esc closes Find");
    search();
    emit ready();
}

void FindBar::cancelPattern()
{
    if (!worker && !debounce.isActive())
        return;
    debounce.stop();
    if (worker) {
        worker->cancel();
        delete std::exchange(worker, nullptr);
    }
    count->setText("Search cancelled");
}

void FindBar::search()
{
    cancelPattern();
    if (fd >= 0)
        return;
    const auto needle = query->text();
    // A Select All request needs the pinned blocks, not a second copy of
    // the entire scrollback. Build the logical search index only on demand.
    if (!needle.isEmpty() && text.isNull()) {
        text.reserve(screen->document()->characterCount());
        for (auto block = screen->document()->firstBlock(); block.isValid(); block = block.next()) {
            text += block.text();
            if (block.userState() == 1)
                seams.append(text.size());
            else if (block.next().isValid())
                text += '\n';
        }
    }
    const bool smart = casing->currentIndex() == 0 &&
        std::any_of(needle.cbegin(), needle.cend(), [](QChar ch) { return ch.isUpper(); });
    sensitivity = smart || casing->currentIndex() == 1 ? Qt::CaseSensitive : Qt::CaseInsensitive;
    ranges = {};
    if (regex->isChecked() && !needle.isEmpty()) {
        publish(0, "Searching…");
        debounce.start();
        return;
    }
    publish(needle.isEmpty() ? 0 : text.count(needle, sensitivity));
}

void FindBar::match()
{
    worker = new QFutureWatcher<PatternResult>(this);
    connect(worker, &QFutureWatcher<PatternResult>::finished, this, [this] {
        auto *done = std::exchange(worker, nullptr);
        done->deleteLater();
        auto result = done->result();
        ranges = std::move(result.matches);
        publish(ranges.size(), result.error);
    });
    worker->setFuture(QtConcurrent::run(matchPattern, query->text(), text, sensitivity));
}

void FindBar::publish(int total, const QString &error)
{
    hits = total;
    previous->setEnabled(hits != 0);
    next->setEnabled(hits != 0);
    if (!hits) {
        count->setText(!error.isEmpty() ? error : query->text().isEmpty() ? "" : "No match");
        if (offset >= 0) {
            auto cursor = screen->textCursor();
            cursor.clearSelection();
            screen->setTextCursor(cursor);
        }
        offset = -1;
        return;
    }
    current = 1;
    offset = ranges.isEmpty() ? text.indexOf(query->text(), 0, sensitivity) : ranges.first().start;
    select();
}

void FindBar::step(bool backwards)
{
    if (!hits)
        return;
    if (backwards)
        current = current == 1 ? hits : current - 1;
    else
        current = current == hits ? 1 : current + 1;
    if (!ranges.isEmpty())
        offset = ranges.at(current - 1).start;
    else if (backwards)
        offset = text.lastIndexOf(query->text(), current == hits ? -1 : offset - 1, sensitivity);
    else
        offset = text.indexOf(query->text(), current == 1 ? 0 : offset + 1, sensitivity);
    select();
}

void FindBar::select()
{
    // One document paragraph separator is absent from the logical text at
    // each soft wrap. A match ending on a seam excludes it; a start skips it.
    const int end = ranges.isEmpty() ? offset + query->text().size() : ranges.at(current - 1).end;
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
