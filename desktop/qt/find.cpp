#include "colors.h"
#include "find.h"
#include "history.h"
#include "local_field.h"
#include "paint.h"
#include "rectangle.h"

#include <QApplication>
#include <QComboBox>
#include <QSignalBlocker>
#include <QtConcurrentRun>
#include <QHBoxLayout>
#include <QInputMethodEvent>
#include <QJsonArray>
#include <QJsonObject>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QScrollBar>
#include <QTextBlock>
#include <QTextLayout>
#include <QToolButton>
#include <QVBoxLayout>
#include <algorithm>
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
    deskStyle(this, R"(
        QLineEdit { background: palette(base); border: 1px solid palette(mid); padding: 4px; selection-background-color: palette(highlight); selection-color: palette(highlighted-text); }
        QToolButton { border: 1px solid palette(mid); padding: 4px; border-radius: 4px; }
        QToolButton:disabled, QLabel#findScope { color: palette(light); }
        QToolButton:checked { background: palette(highlight); color: palette(highlighted-text); }
        QLineEdit:focus, QToolButton:focus { border-color: palette(bright-text); }
        QLabel#findCount { color: palette(link); }
    )");
    auto *box = new QVBoxLayout(this);
    box->setContentsMargins(0, 0, 0, 0);
    box->setSpacing(2);
    auto *line = new QHBoxLayout;
    line->setSpacing(6);
    box->addLayout(line);
    query = new LocalField;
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
    } else if ((reader = HistoryRead::start(this, view, frame))) {
        connect(reader, &HistoryRead::finished, this, &FindBar::readHistory);
    } else {
        index("Screen only · History unavailable");
    }
}

FindBar::~FindBar()
{
    cancelPattern();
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
    if (reader) {
        delete std::exchange(reader, nullptr);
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

void FindBar::readHistory(const QJsonArray &rows, const QString &coverage)
{
    reader = nullptr;
    historyRows = rows.size();
    if (historyRows) {
        QString prefix;
        prefix.reserve(historyRows * 80);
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
            const auto source = row.toObject();
            Paint paint;
            paint.append(source["paint"], screen->palette(), 0);
            block.setUserState(source["wrapped"].toBool());
            CellMap::fromJson(source["spans"], paint.available).store(block);
            block.layout()->setFormats(paint.ranges);
            block = block.next();
        }
        block.setUserState(state);
        cells.store(block);
        block.layout()->setFormats(formats);
        document->markContentsDirty(0, shift + block.length());
        QTextCursor cursor(document);
        cursor.setPosition(shift + anchor);
        cursor.setPosition(shift + position, QTextCursor::KeepAnchor);
        screen->setTextCursor(cursor);
        screen->verticalScrollBar()->setValue(top + historyRows);
        screen->horizontalScrollBar()->setValue(left);
    }
    index(coverage);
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
    if (reader)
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
