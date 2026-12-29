#include "selection.h"
#include "rectangle.h"

#include <QApplication>
#include <QCheckBox>
#include <QClipboard>
#include <QDialog>
#include <QDialogButtonBox>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTextBlock>
#include <QVBoxLayout>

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
public:
    Preview(QPlainTextEdit *screen, quint64 frame, bool alternate, const Rectangle &rectangle)
        : QDialog(screen), original(rectangle.active() ? rectangle.text() : extract(screen->textCursor(), &seams))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("copyPreview");
        setWindowTitle("Copy terminal selection");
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
        const auto range = rectangle.active()
            ? QString("rows %1–%2 · columns %3–%4 · whole clusters")
                .arg(area.top() + 1).arg(area.bottom() + 1).arg(area.left() + 1).arg(area.right() + 1)
            : QString("rows %1–%2").arg(screen->document()->findBlock(selection.selectionStart()).blockNumber() + 1)
                .arg(screen->document()->findBlock(selection.selectionEnd()).blockNumber() + 1);
        auto *heading = new QLabel(QString("%1\n%2 · held frame %3 · %4")
            .arg(screen->accessibleName(), alternate ? "Alternate screen" : "Terminal output")
            .arg(frame).arg(range));
        heading->setTextFormat(Qt::PlainText);
        box->addWidget(heading);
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
        physical = option("copyPhysical", QString("Insert line breaks at soft wraps (%1)").arg(seams.size()));
        physical->setEnabled(!seams.isEmpty());
        clean = option("copyClean", "Remove trailing spaces from each line · keep indentation");
        newline = option("copyNewline", "End with a line break");
        newline->setChecked(original.endsWith('\n'));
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
        resize(650, 410);
        render();
    }

private:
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
        if (newline->isChecked() && !output.endsWith('\n'))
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

    QList<int> seams;
    const QString original;
    QString output;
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

void preview(QPlainTextEdit *screen, quint64 frame, bool alternate, const Rectangle &rectangle)
{
    if (!rectangle.active() && !screen->textCursor().hasSelection())
        return;
    auto *dialog = new Preview(screen, frame, alternate, rectangle);
    QObject::connect(dialog, &QDialog::finished, screen, [screen] { screen->setFocus(); });
    dialog->open();
}
} // namespace Selection
