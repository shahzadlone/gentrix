#include "colors.h"
#include "selection.h"
#include "find.h"
#include "history.h"
#include "paint.h"
#include "rectangle.h"

#include <QApplication>
#include <QCheckBox>
#include <QClipboard>
#include <QComboBox>
#include <QJsonObject>
#include <QDialog>
#include <QDialogButtonBox>
#include <QLabel>
#include <QMimeData>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QSignalBlocker>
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

struct Text {
    QString content;
    QList<int> seams;
    Paint paint;
};

Text extract(const QTextCursor &selection, bool capture = true)
{
    const int start = selection.selectionStart(), end = selection.selectionEnd();
    Text result;
    result.content.reserve(end - start);
    for (auto block = selection.document()->findBlock(start); block.isValid() && block.position() < end;
         block = block.next()) {
        const int first = qMax(0, start - block.position());
        const int limit = end - block.position();
        const int last = qMin(limit, block.length() - 1);
        if (capture)
            result.paint.append(block, CellMap::get(block).painted, first, last, result.content.size());
        result.content += QStringView(block.text()).sliced(first, last - first);
        if (limit >= block.length()) {
            if (!more(block))
                result.content += '\n';
            else if (capture)
                result.seams.append(result.content.size());
        }
    }
    return result;
}

QString cssColor(QColor color)
{
    if (color.alpha() == 255)
        return color.name();
    return QStringLiteral("rgba(%1,%2,%3,%4)").arg(color.red()).arg(color.green()).arg(color.blue())
        .arg(color.alphaF(), 0, 'f', 3);
}

QString styledHtml(const QString &text, const Paint::Ranges &ranges, const QPalette &palette)
{
    constexpr int limit = 16 * 1024 * 1024;
    if (text.size() > limit)
        return {};
    QString html = QStringLiteral("<pre style=\"white-space:pre;font-family:monospace;color:%1;background-color:%2\">")
        .arg(cssColor(palette.text().color()), cssColor(palette.base().color()));
    html.reserve(text.size());
    // Wrap even default text: HTML drops an initial LF directly inside
    // <pre>, and Qt's importer also strips a final LF before </pre>.
    auto span = [&](int first, int end, const QTextCharFormat *style) {
        if (first == end)
            return true;
        if (style) {
            html += QStringLiteral("<span style=\"color:%1;background-color:%2;")
                .arg(cssColor(style->foreground().color()), cssColor(style->background().color()));
            if (style->fontWeight() == QFont::Bold)
                html += QLatin1String("font-weight:bold;");
            if (style->fontItalic())
                html += QLatin1String("font-style:italic;");
            if (style->fontUnderline() || style->fontStrikeOut()) {
                html += QLatin1String("text-decoration:");
                if (style->fontUnderline())
                    html += QLatin1String(" underline");
                if (style->fontStrikeOut())
                    html += QLatin1String(" line-through");
                html += ';';
            }
            html += QLatin1String("\">");
        } else {
            html += QLatin1String("<span>");
        }
        // Bound temporary escaping storage even for a single long plain run.
        constexpr int chunk = 16384;
        for (int i = first; i < end; i += chunk) {
            html += text.mid(i, qMin(chunk, end - i)).toHtmlEscaped();
            if (html.size() > limit)
                return false;
        }
        html += QLatin1String("</span>");
        return true;
    };
    int at = 0;
    for (const auto &run : ranges) {
        if (!span(at, run.start, nullptr) || !span(run.start, run.start + run.length, &run.format))
            return {};
        at = run.start + run.length;
    }
    if (!span(at, text.size(), nullptr))
        return {};
    html += QLatin1String("</pre>");
    return html.size() <= limit ? html : QString();
}

class Preview final : public QDialog {
    enum Scope { Selected, Grid, Before, Retained, Command, Output };

public:
    Preview(QPlainTextEdit *screen, Cut held, const Rectangle &rectangle)
        : QDialog(screen), cut(std::move(held)), colors(screen->palette())
    {
        setAttribute(Qt::WA_WindowPropagation);
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("copyPreview");
        setWindowTitle("Capture terminal output");
        deskStyle(this, R"(
            QCheckBox:focus { outline: 1px solid palette(bright-text); }
            QCheckBox:disabled { color: palette(shadow); }
            QCheckBox::indicator { width: 15px; height: 15px; background: palette(base); border: 1px solid palette(light); }
            QCheckBox::indicator:checked { background: palette(bright-text); border: 3px double palette(base); }
            QLabel#copySummary { color: palette(light); }
            QPushButton#copyConfirm:enabled { background: palette(alternate-base); color: palette(link); }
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
            if (rectangle.active())
                selected.content = rectangle.text(&selected.paint);
            else
                selected = extract(selection);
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
        grid = extract(heldGrid);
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
        contents = new PlainOutput;
        contents->setObjectName("copyText");
        contents->setAccessibleName("Text to copy");
        contents->setFont(screen->font());
        contents->setPalette(colors);
        contents->setReadOnly(true);
        contents->setLineWrapMode(QPlainTextEdit::NoWrap);
        box->addWidget(contents, 1);
        auto option = [&](const QString &name, const QString &label) {
            auto *check = new QCheckBox(label);
            check->setObjectName(name);
            box->addWidget(check);
            return check;
        };
        physical = option("copyPhysical", {});
        clean = option("copyClean", "Remove trailing spaces from each line · keep indentation");
        newline = option("copyNewline", "End with a line break");
        styled = option("copyStyled", {});
        for (auto *flag : {physical, clean, newline})
            connect(flag, &QCheckBox::clicked, this, &Preview::render);
        connect(styled, &QCheckBox::toggled, this, &Preview::render);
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
            auto *data = new QMimeData;
            data->setText(output);
            if (!html.isEmpty() && styled->isChecked())
                data->setHtml(html);
            QApplication::clipboard()->setMimeData(data);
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
        source = choice == Selected ? selected : grid;
        if (choice == Selected) {
            coverage->setText(range + (cut.coverage.isEmpty() ? QString() : " · " + cut.coverage));
        } else if (choice == Grid) {
            coverage->setText(QString("All %1 grid rows · No history").arg(cut.rows) +
                              (cut.cursor.y() < 0 ? " · Program cursor hidden" : ""));
        } else if (choice == Before) {
            source.content.truncate(before);
            while (!source.seams.isEmpty() && source.seams.last() >= before)
                source.seams.removeLast();
            source.paint.ranges = {};
            qsizetype next = 0;
            Paint::clip(source.paint.ranges, grid.paint.ranges, next, 0, before, 0);
            coverage->setText(QString("Grid start to row %1 · Cursor cell excluded · No history")
                              .arg(cut.cursor.y() + 1));
        } else if (choice == Command || choice == Output) {
            auto &held = choice == Command ? command : outputRows;
            source = held;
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
                retained = extract(history);
                history = {};
                finishHistory();
            }
            if (!loaded) {
                source = {};
                reader = HistoryRead::start(this, cut.view, cut.frame);
                if (reader) {
                    coverage->setText("Reading retained rows for this frame…");
                    connect(reader, &HistoryRead::finished, this, &Preview::readHistory);
                } else {
                    coverage->setText("History unavailable · Choose Screen grid for visible rows only");
                }
            } else {
                source = retained;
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
            target.paint.append(row["paint"], colors, target.content.size());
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
        retained.paint.append(grid.paint, retained.content.size());
        retained.content += grid.content;
        loaded = true;
    }

    void adjust()
    {
        physical->setText(QString("Insert line breaks at soft wraps (%1)").arg(source.seams.size()));
        physical->setEnabled(!source.seams.isEmpty());
        physical->setChecked(false);
        clean->setChecked(false);
        newline->setChecked(source.content.endsWith('\n'));
        const QSignalBlocker blocker(styled);
        styled->setChecked(false);
        styled->setEnabled(source.paint.available && !source.content.isEmpty());
        styled->setText(!source.paint.available ? "Include styled HTML · Styles unavailable for this range" :
                        source.content.isEmpty() ? "Include styled HTML · No text loaded" :
                        "Include styled HTML alongside plain text");
        render();
    }

    void render()
    {
        const auto &original = source.content;
        const auto &seams = source.seams;
        const bool trim = clean->isChecked(), split = physical->isChecked();
        const bool rich = styled->isEnabled() && styled->isChecked();
        Paint::Ranges formats;
        if (!split && !trim) {
            output = original;
            if (rich)
                formats = source.paint.ranges;
        } else {
            output.clear();
            output.reserve(original.size() + seams.size());
            qsizetype next = 0;
            auto append = [&](qsizetype start, qsizetype end) {
                while (trim && end > start && original[end - 1] == ' ')
                    --end;
                if (rich)
                    Paint::clip(formats, source.paint.ranges, next, start, end, output.size());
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
        html.clear();
        if (rich) {
            // Apply the same adjusted ranges directly. Never ask a rich-text
            // parser or resource loader to interpret terminal output.
            auto *doc = contents->document();
            qsizetype next = 0;
            for (auto row = doc->firstBlock(); row.isValid() && next < formats.size(); row = row.next()) {
                Paint::Ranges line;
                Paint::clip(line, formats, next, row.position(), row.position() + row.length() - 1, 0);
                row.layout()->setFormats(line);
            }
            doc->markContentsDirty(0, doc->characterCount());
            html = styledHtml(output, formats, colors);
            if (html.isEmpty()) {
                receipt->setText("Styled HTML too large · Choose a smaller range or uncheck styled HTML");
                confirm->setEnabled(false);
                return;
            }
        }
        receipt->setText(QString("%1 · %2 UTF-8 bytes · %3")
            .arg(output == original ? "Exact displayed text" : "Adjusted text").arg(output.toUtf8().size())
            .arg(output.endsWith('\n') ? "Final line break" : "No final line break"));
        confirm->setEnabled(!output.isEmpty());
    }

    Cut cut;
    const QPalette colors;
    QString range, output, html;
    QTextCursor history;
    Text source, selected, grid, retained, command, outputRows;
    int before = 0;
    bool loaded = false;
    HistoryRead *reader = nullptr;
    QComboBox *scope;
    QLabel *coverage;
    QPlainTextEdit *contents;
    QCheckBox *physical, *clean, *newline, *styled;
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

QString text(const QTextCursor &selection) { return extract(selection, false).content; }

QMimeData *PlainOutput::createMimeDataFromSelection() const
{
    auto *data = new QMimeData;
    data->setText(Selection::text(textCursor()));
    return data;
}

void preview(QPlainTextEdit *screen, Cut cut, const Rectangle &rectangle)
{
    auto *dialog = new Preview(screen, std::move(cut), rectangle);
    QObject::connect(dialog, &QDialog::finished, screen, [screen] { screen->setFocus(); });
    dialog->open();
}
} // namespace Selection
