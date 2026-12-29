#include "selection.h"
#include "find.h"
#include "history.h"
#include "rectangle.h"

#include <QApplication>
#include <QCheckBox>
#include <QClipboard>
#include <QComboBox>
#include <QJsonObject>
#include <QDialog>
#include <QDialogButtonBox>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTextBlock>
#include <QVBoxLayout>
#include <utility>

namespace Selection {
namespace {
// Use the held document, not the latest terminal frame. A block marked 1
// continues directly into its successor, even at the history/grid boundary.
bool more(const QTextBlock &row) { return row.isValid() && row.userState() == 1; }

enum class Kind { Text, Space, Symbol };
Kind kind(const QTextCursor &at)
{
    const auto c = at.document()->characterAt(at.position());
    if (c.isSpace())
        return Kind::Space;
    if (c.isLetterOrNumber() || c.isMark() || QStringView(u"_./-~:+@%#\\").contains(c))
        return Kind::Text;
    return Kind::Symbol;
}

bool adjacent(QTextCursor &at, bool forward)
{
    if (forward) {
        if (!at.movePosition(QTextCursor::NextCharacter))
            return false;
        while (at.atBlockEnd()) {
            if (!more(at.block()) || !at.movePosition(QTextCursor::NextBlock))
                return false;
        }
    } else {
        while (at.atBlockStart()) {
            if (!more(at.block().previous()) || !at.movePosition(QTextCursor::PreviousCharacter))
                return false;
        }
        if (!at.movePosition(QTextCursor::PreviousCharacter))
            return false;
    }
    return true;
}

QString extract(const QTextCursor &selection, QList<int> *seams)
{
    const int start = selection.selectionStart(), end = selection.selectionEnd();
    QString result;
    result.reserve(end - start);
    for (auto block = selection.document()->findBlock(start); block.isValid() && block.position() < end;
         block = block.next()) {
        const int first = qMax(0, start - block.position());
        const int limit = end - block.position();
        result += QStringView(block.text()).sliced(first, qMin(limit, block.length() - 1) - first);
        if (limit >= block.length()) {
            if (!more(block))
                result += '\n';
            else if (seams)
                seams->append(result.size());
        }
    }
    return result;
}

class Preview final : public QDialog {
    enum Scope { Selected, Grid, Before, Retained, Command, Output };
    struct Text {
        QString content;
        QList<int> seams;
    };

public:
    Preview(QPlainTextEdit *screen, Cut held, const Rectangle &rectangle)
        : QDialog(screen), cut(std::move(held))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("copyPreview");
        setWindowTitle("Capture terminal output");
        setStyleSheet(R"(
            QCheckBox:focus { outline: 1px solid #39e265; }
            QCheckBox:disabled { color: #888; }
            QCheckBox::indicator { width: 15px; height: 15px; background: #0b0b0b; border: 1px solid #ababab; }
            QCheckBox::indicator:checked { background: #39e265; border: 3px double #0b0b0b; }
            QLabel#copySummary { color: #b5b5b5; }
            QPushButton#copyConfirm:enabled { background: #10271a; color: #39e265; }
        )");
        auto *box = new QVBoxLayout(this);
        const auto area = rectangle.bounds();
        const auto selection = screen->textCursor();
        range = rectangle.active()
            ? QString("rows %1–%2 · columns %3–%4 · whole clusters")
                .arg(area.top() + 1).arg(area.bottom() + 1).arg(area.left() + 1).arg(area.right() + 1)
            : QString("rows %1–%2").arg(screen->document()->findBlock(selection.selectionStart()).blockNumber() + 1)
                .arg(screen->document()->findBlock(selection.selectionEnd()).blockNumber() + 1);
        auto *heading = new QLabel(QString("%1\n%2 · held frame %3")
            .arg(screen->accessibleName(), cut.alternate ? "Alternate screen only" : "Terminal output")
            .arg(cut.frame));
        heading->setTextFormat(Qt::PlainText);
        box->addWidget(heading);
        scope = new QComboBox;
        scope->setObjectName("copyScope");
        scope->setAccessibleName("Output to capture");
        if (rectangle.active() || selection.hasSelection()) {
            selected.content = rectangle.active() ? rectangle.text() : extract(selection, &selected.seams);
            scope->addItem(rectangle.active() ? "Rectangle" : "Selection", Selected);
        }
        scope->addItem("Screen grid", Grid);
        if (cut.cursor.y() >= 0)
            scope->addItem("Screen before program cursor", Before);
        if (!cut.alternate)
            scope->addItem("Retained history + screen", Retained);
        if (!cut.alternate && gx_supports_marked(cut.view)) {
            scope->addItem("Last marked command", Command);
            scope->addItem("Last marked output", Output);
        }
        box->addWidget(scope);
        coverage = new QLabel;
        coverage->setObjectName("copyCoverage");
        coverage->setWordWrap(true);
        box->addWidget(coverage);

        // Freeze the original grid and its cursor, independently of both the
        // movable Review cursor and any later frame published by the reader.
        auto *doc = screen->document();
        const int preceding = doc->blockCount() - cut.rows;
        const auto first = doc->findBlockByNumber(preceding);
        QTextCursor heldGrid(first);
        heldGrid.movePosition(QTextCursor::End, QTextCursor::KeepAnchor);
        grid.content = extract(heldGrid, &grid.seams);
        if (cut.cursor.y() >= 0) {
            auto row = first;
            for (int i = 0; i < cut.cursor.y(); ++i, row = row.next())
                before += row.length() - int(more(row));
            before += cut.cursor.x();
        }
        if (preceding) {
            history = QTextCursor(doc);
            history.setPosition(first.position(), QTextCursor::KeepAnchor);
        }
        contents = new QPlainTextEdit;
        contents->setObjectName("copyText");
        contents->setAccessibleName("Text to copy");
        contents->setFont(screen->font());
        contents->setReadOnly(true);
        contents->setLineWrapMode(QPlainTextEdit::NoWrap);
        box->addWidget(contents, 1);
        auto option = [&](const QString &name, const QString &label) {
            auto *check = new QCheckBox(label);
            check->setObjectName(name);
            box->addWidget(check);
            connect(check, &QCheckBox::clicked, this, &Preview::render);
            return check;
        };
        physical = option("copyPhysical", {});
        clean = option("copyClean", "Remove trailing spaces from each line · keep indentation");
        newline = option("copyNewline", "End with a line break");
        receipt = new QLabel;
        receipt->setObjectName("copySummary");
        box->addWidget(receipt);
        auto *buttons = new QDialogButtonBox(QDialogButtonBox::Cancel);
        confirm = buttons->addButton("Copy", QDialogButtonBox::AcceptRole);
        confirm->setObjectName("copyConfirm");
        confirm->setAutoDefault(false);
        auto *cancel = buttons->button(QDialogButtonBox::Cancel);
        cancel->setDefault(true);
        connect(buttons, &QDialogButtonBox::rejected, this, &QDialog::reject);
        connect(buttons, &QDialogButtonBox::accepted, this, [this] {
            QApplication::clipboard()->setText(output);
            accept();
        });
        box->addWidget(buttons);
        cancel->setFocus();
        resize(650, 490);
        connect(scope, &QComboBox::currentIndexChanged, this, &Preview::choose);
        choose();
    }

private:
    void choose()
    {
        delete std::exchange(reader, nullptr);
        const auto choice = Scope(scope->currentData().toInt());
        const auto &source = choice == Selected ? selected : grid;
        original = source.content;
        seams = source.seams;
        if (choice == Selected) {
            coverage->setText(range + (cut.coverage.isEmpty() ? QString() : " · " + cut.coverage));
        } else if (choice == Grid) {
            coverage->setText(QString("All %1 grid rows · No history").arg(cut.rows) +
                              (cut.cursor.y() < 0 ? " · Program cursor hidden" : ""));
        } else if (choice == Before) {
            original.truncate(before);
            while (!seams.isEmpty() && seams.last() >= before)
                seams.removeLast();
            coverage->setText(QString("Grid start to row %1 · Cursor cell excluded · No history")
                              .arg(cut.cursor.y() + 1));
        } else if (choice == Command || choice == Output) {
            auto &held = choice == Command ? command : outputRows;
            original = held.content;
            seams = held.seams;
            if (held.content.isNull()) {
                reader = HistoryRead::start(this, cut.view, cut.frame, choice == Command ? GX_COMMAND : GX_OUTPUT);
                coverage->setText(reader ? "Reading marked rows for this frame…" : "Marked text unavailable");
                if (reader)
                    connect(reader, &HistoryRead::finished, this, &Preview::readHistory);
            } else {
                coverage->setText("OSC 133 · Displayed cells only · Not shell history");
            }
        } else {
            if (!history.isNull()) {
                retained.content = extract(history, &retained.seams);
                history = {};
                finishHistory();
            }
            if (!loaded) {
                original.clear();
                seams.clear();
                reader = HistoryRead::start(this, cut.view, cut.frame);
                if (reader) {
                    coverage->setText("Reading retained rows for this frame…");
                    connect(reader, &HistoryRead::finished, this, &Preview::readHistory);
                } else {
                    coverage->setText("History unavailable · Choose Screen grid for visible rows only");
                }
            } else {
                original = retained.content;
                seams = retained.seams;
                coverage->setText(cut.coverage + " · Not a recording");
            }
        }
        adjust();
    }

    void readHistory(const QJsonArray &rows, const QString &description, bool available)
    {
        reader = nullptr;
        if (!available) {
            coverage->setText(description + " · Choose Screen grid to copy only that scope");
            return;
        }
        const auto choice = Scope(scope->currentData().toInt());
        auto &target = choice == Command ? command : choice == Output ? outputRows : retained;
        target.content = QStringLiteral("");
        for (qsizetype i = 0; i < rows.size(); ++i) {
            const auto row = rows.at(i).toObject();
            target.content += FindBar::displayText(row["text"].toString());
            if (row["wrapped"].toBool())
                target.seams.append(target.content.size());
            else if (choice == Retained || i + 1 < rows.size())
                target.content += '\n';
        }
        if (choice == Retained) {
            cut.coverage = description;
            finishHistory();
        }
        choose();
    }

    void finishHistory()
    {
        for (int seam : grid.seams)
            retained.seams.append(retained.content.size() + seam);
        retained.content += grid.content;
        loaded = true;
    }

    void adjust()
    {
        physical->setText(QString("Insert line breaks at soft wraps (%1)").arg(seams.size()));
        physical->setEnabled(!seams.isEmpty());
        physical->setChecked(false);
        clean->setChecked(false);
        newline->setChecked(original.endsWith('\n'));
        render();
    }

    void render()
    {
        const bool trim = clean->isChecked(), split = physical->isChecked();
        if (!split && !trim) {
            output = original;
        } else {
            output.clear();
            output.reserve(original.size() + seams.size());
            auto append = [&](qsizetype start, qsizetype end) {
                while (trim && end > start && original[end - 1] == ' ')
                    --end;
                output += QStringView(original).sliced(start, end - start);
            };
            qsizetype start = 0, seam = 0;
            for (qsizetype i = 0; i <= original.size(); ++i) {
                while (split && seam < seams.size() && seams[seam] == i) {
                    append(start, i);
                    output += '\n';
                    start = i;
                    ++seam;
                }
                if (i < original.size() && original[i] == '\n') {
                    append(start, i);
                    output += '\n';
                    start = i + 1;
                }
            }
            append(start, original.size());
        }
        if (!original.isEmpty() && newline->isChecked() && !output.endsWith('\n'))
            output += '\n';
        else if (!newline->isChecked())
            while (output.endsWith('\n'))
                output.chop(1);
        contents->setPlainText(output);
        receipt->setText(QString("%1 · %2 UTF-8 bytes · %3")
            .arg(output == original ? "Exact displayed text" : "Adjusted text").arg(output.toUtf8().size())
            .arg(output.endsWith('\n') ? "Final line break" : "No final line break"));
        confirm->setEnabled(!output.isEmpty());
    }

    Cut cut;
    QString range, original, output;
    QTextCursor history;
    Text selected, grid, retained, command, outputRows;
    int before = 0;
    bool loaded = false;
    HistoryRead *reader = nullptr;
    QComboBox *scope;
    QLabel *coverage;
    QList<int> seams;
    QPlainTextEdit *contents;
    QCheckBox *physical, *clean, *newline;
    QPushButton *confirm;
    QLabel *receipt;
};
} // namespace

QTextCursor expand(QTextCursor hit, Unit unit)
{
    hit.clearSelection();
    auto first = hit.block(), last = first;
    if (unit == Unit::Line) {
        while (more(first.previous()))
            first = first.previous();
        while (more(last) && last.next().isValid())
            last = last.next();
        hit.setPosition(first.position());
        hit.setPosition(last.position() + last.length() - 1, QTextCursor::KeepAnchor);
        return hit;
    }
    if (hit.atBlockEnd() && !adjacent(hit, false))
        return hit;
    const auto group = kind(hit);
    auto head = hit, tail = hit;
    if (group != Kind::Symbol) {
        auto walk = hit;
        while (adjacent(walk, false) && kind(walk) == group)
            head = walk;
        walk = hit;
        while (adjacent(walk, true) && kind(walk) == group)
            tail = walk;
    }
    tail.movePosition(QTextCursor::NextCharacter);
    head.setPosition(tail.position(), QTextCursor::KeepAnchor);
    return head;
}

QString text(const QTextCursor &selection) { return extract(selection, nullptr); }

void preview(QPlainTextEdit *screen, Cut cut, const Rectangle &rectangle)
{
    auto *dialog = new Preview(screen, std::move(cut), rectangle);
    QObject::connect(dialog, &QDialog::finished, screen, [screen] { screen->setFocus(); });
    dialog->open();
}
} // namespace Selection
