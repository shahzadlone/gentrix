#include "saved_output.h"
#include "confirm_choice.h"
#include "fetch.h"
#include "find.h"
#include "local_field.h"
#include "visible_choice.h"
#include "private_copy.h"
#include "preview_find.h"
#include "rectangle.h"
#include "visible_message.h"

#include <QClipboard>
#include <QDateTime>
#include <QDialog>
#include <QFileDialog>
#include <QLineEdit>
#include <QFontDatabase>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QShortcut>
#include <QTabWidget>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <algorithm>
#include <utility>

namespace {
QString when(const QJsonObject &entry, const QString &field = "savedUnixMs")
{
    bool ok;
    auto ms = entry[field].toString().toLongLong(&ok);
    return ok ? QDateTime::fromMSecsSinceEpoch(ms).toUTC().toString(Qt::ISODateWithMs) : "Unknown time";
}

QString provenance(const QJsonObject &entry)
{
    const auto restored = entry["restored"].toObject();
    if (restored.isEmpty()) return {};
    const auto source = restored["source"].toString(), original = restored["original"].toString();
    return "Restored " + when(restored, "restoredUnixMs") + " · From " + source +
           (source == original ? QString() : " · Original " + original);
}

SavedTextMark savedMark(const QJsonObject &entry)
{
    if (entry.isEmpty()) return {};
    const auto id = entry["id"].toString();
    const auto cut = entry["cut"].toObject();
    return {id, entry["restored"].toObject()["original"].toString(id),
            cut["frame"].toString().toULongLong(), cut["parsed"].toString().toULongLong()};
}

QString failure(const QJsonObject &data, bool writing = false)
{
    const auto reason = data["refused"].toString();
    if (reason == "denied")
        return "Could not unlock saved text. Check the original login keyring. No plaintext fallback.";
    if (reason == "offline")
        return "Cannot reach the session keyring or terminal. Check the original services.";
    if (reason == "unsupported")
        return "Requires the ordinary screen, a compatible keeper and Linux Secret Service tools.";
    if (reason == "missing")
        return "This snapshot is no longer available. Refresh the list.";
    if (reason == "gap" || reason == "stale")
        return "The terminal or collection changed. Close and review again.";
    if (reason == "exhausted")
        return "Collection full (8 snapshots) or capture too large (128 KiB). Check Saved text in Data health.";
    if (reason == "storage_blocked")
        return "Private storage blocked. Preserve the files. Check the keyring, permissions and free space, then inspect Saved text.";
    return writing ? "Result unknown. Inspect Saved text before trying again." : "Could not verify this snapshot. No text loaded.";
}

QLabel *note(const QString &name)
{
    auto *label = new QLabel;
    label->setObjectName(name);
    label->setTextFormat(Qt::PlainText);
    label->setWordWrap(true);
    label->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
    return label;
}

// No live terminal, command handling, automatic copying or restore actions.
// Resolve terminal columns before rendering control marks. A printed mark
// can expand one original UTF-16 unit into many display characters.
int displayOffset(QStringView line, int units)
{
    QString prefix;
    appendVisible(prefix, line.left(units));
    return prefix.size();
}

QList<QTextEdit::ExtraSelection> savedRectangle(QPlainTextEdit *view, const OutputAnchor &anchor,
                                               const QJsonObject &cells, const QJsonArray &history,
                                               const QString &physical)
{
    const auto screen = cells["screen"].toArray();
    const int left = qMin(anchor.start.x(), anchor.end.x()), right = qMax(anchor.start.x(), anchor.end.x());
    if (left < 0 || right >= cells["columns"].toInt() || anchor.firstRow() < -history.size() ||
        anchor.lastRow() >= screen.size()) return {};
    const auto lines = QStringView(physical).split('\n');
    if (lines.size() != history.size() + screen.size() || lines.size() != view->blockCount()) return {};
    QTextCharFormat format;
    format.setBackground(view->palette().highlight());
    format.setForeground(view->palette().highlightedText());
    QList<QTextEdit::ExtraSelection> result;
    result.reserve(anchor.lastRow() - anchor.firstRow() + 1);
    for (int y = anchor.firstRow(); y <= anchor.lastRow(); ++y) {
        const auto index = y + history.size();
        const auto spans = y < 0 ? history.at(index).toObject()["spans"] : screen.at(y);
        const auto map = CellMap::fromJson(spans, false);
        if (!map.mapped) return {};
        const auto line = lines.at(index);
        const auto [begin, end] = map.range(line.size(), left, right);
        const auto block = view->document()->findBlockByNumber(index);
        QTextCursor part(block);
        part.setPosition(block.position() + displayOffset(line, begin));
        part.setPosition(block.position() + displayOffset(line, end), QTextCursor::KeepAnchor);
        // Empty intersections still separate rows on copy. Never pad a line.
        result.append({part, format});
    }
    return result;
}

class Snapshot final : public QDialog {
public:
    enum Mode { Save, Manage, ReadOnly, Salvage, Copy, Match };
    Snapshot(QWidget *parent, const QJsonObject &selection, Mode mode, const OutputAnchor &anchor = {}, const QString &file = {})
        : QDialog(parent), entry(selection), id(entry["id"].toString()), saving(mode == Save)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("outputSnapshot");
        setWindowTitle(saving ? "Review terminal text · Save locally" :
                       mode == Copy ? "Encrypted copy · Read only" : "Saved terminal text · Not live");
        resize(820, 585);
        auto *box = new QVBoxLayout(this);
        const auto cut = entry["cut"].toObject();
        const auto target = cut["target"].toObject();
        scope->setText("task:" + cut["task"].toString() + "\nRun: " + target["run"].toString() +
                       (saving ? QString() : "\nSaved " + when(entry) + " · ID: " + id));
        if (const auto from = provenance(entry); !from.isEmpty()) scope->setText(scope->text() + "\n" + from);
        box->addWidget(scope);
        auto *warning = note("snapshotWarning");
        warning->setText(saving ? "Check both tabs for secrets, commands and drafts. Save once, encrypted with a key in your login keyring. No automatic expiry or upload."
                                : mode == Copy ? "Separate encrypted copy. Nothing restored to the collection. No commands will run."
                                : "Private local snapshot. This does not verify exit, newer output or backup status. Nothing will run.");
        box->addWidget(warning);
        auto *tabs = new QTabWidget;
        tabs->setObjectName("snapshotPages");
        for (auto *view : {screen, history}) {
            view->setReadOnly(true);
            view->setTabChangesFocus(true);
            view->setLineWrapMode(QPlainTextEdit::NoWrap);
            view->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
        }
        screen->setObjectName("snapshotScreen");
        history->setObjectName("snapshotHistory");
        screen->setAccessibleName("Screen text");
        history->setAccessibleName("Recent history text");
        tabs->addTab(screen, "Screen");
        tabs->addTab(history, "Recent history");
        auto *find = new QPushButton("Find…");
        find->setObjectName("snapshotFind");
        find->setAutoDefault(false);
        find->setToolTip("Find in the displayed text only · Ctrl+F");
        auto *search = new PreviewFind(screen, find);
        box->addWidget(search);
        connect(find, &QPushButton::clicked, this, [this] { activation.cancel(); });
        connect(tabs, &QTabWidget::currentChanged, this, [this, search, tabs] {
            activation.cancel();
            search->setPage(tabs->currentWidget());
        });
        box->addWidget(tabs, 1);
        box->addWidget(boundary);
        box->addWidget(status);
        auto *actions = new QHBoxLayout;
        copy->setObjectName("snapshotCopy");
        copy->setAutoDefault(false);
        copy->setVisible(mode == Manage || mode == Salvage);
        copy->setEnabled(false);
        activation.bind(copy, [this] { saveSnapshotCopy(this, entry, scope->text() + "\n\n" + boundary->text()); });
        actions->addWidget(find);
        actions->addWidget(copy);
        actions->addStretch();
        apply->setObjectName("snapshotApply");
        apply->setAutoDefault(false);
        apply->setVisible(saving || mode == Manage);
        apply->setEnabled(false);
        apply->setText(saving ? "Save encrypted snapshot" : "Review discard…");
        actions->addWidget(apply);
        closeButton->setObjectName("snapshotClose");
        closeButton->setDefault(true);
        actions->addWidget(closeButton);
        box->addLayout(actions);
        connect(closeButton, &QPushButton::clicked, this, &QDialog::reject);
        activation.bind(apply, [this] { act(); });
        for (auto *control : QList<QWidget *>{this, tabs, copy, apply, find, closeButton, scope, warning, boundary, status})
            control->installEventFilter(search);
        open();
        closeButton->setFocus();
        status->setText(saving ? "Checking this task and current screen…" : "Checking the selected snapshot…");
        const auto args = saving ? command("review") : mode == Copy ? QStringList{"archive", "read-copy", file} :
                          QStringList{"archive", "read", id};
        opening = new QObject(this);
        fetch(opening, args, [this, cut, tabs, anchor, mode, find, actions, search](const QJsonObject &data) {
            std::exchange(opening, nullptr)->deleteLater();
            const auto text = data["text"].toObject();
            const auto actual = text["cut"].toObject();
            const auto rows = text["history"].toArray();
            if (saving)
                review = data["review"].toString().toLatin1();
            const bool same = saving ? actual["target"] == cut["target"] && actual["task"] == cut["task"] && review.size() == 64
                                     : matches(data, actual);
            if (!same || !text["screen"].isString() || !text["history"].isArray() || actual["savedRows"].toInt(-1) != rows.size()) {
                status->setText(mode == Copy ? "Copy changed or unavailable. Close and check the file again. No text loaded." : failure(data));
                return;
            }
            const bool exact = !anchor.frame.isEmpty() && anchor.frame == actual["frame"];
            const bool restore = exact && anchor.firstRow() >= -rows.size();
            QString prior;
            for (const auto &value : rows) {
                const auto row = value.toObject();
                prior += row["text"].toString();
                if (restore || !row["wrapped"].toBool())
                    prior += '\n';
            }
            auto grid = text["screen"].toString();
            QString position;
            if (restore) {
                // Held selections use physical UTF-16 positions, not logical
                // lines. Preserve wraps across the scrollback/grid boundary.
                tabs->setTabText(0, "History + screen · Physical rows");
                tabs->setTabVisible(1, false);
                prior += grid;
                auto adjusted = anchor;
                if (!anchor.rectangle) {
                    const auto lines = QStringView(prior).split('\n');
                    const auto adjust = [&](QPoint &point) {
                        const auto index = point.y() + rows.size();
                        if (index < 0 || index >= lines.size() || point.x() > lines[index].size()) {
                            point.setX(-1);
                            return;
                        }
                        point.setX(displayOffset(lines[index], point.x()));
                    };
                    adjust(adjusted.start);
                    adjust(adjusted.end);
                }
                screen->setPlainText(FindBar::displayText(visibleMessage(prior)));
                const int base = -rows.size();
                if (anchor.rectangle) {
                    rectangle = savedRectangle(screen, anchor, text["cells"].toObject(), rows, prior);
                    if (!rectangle.isEmpty()) {
                        adjusted.start = adjusted.end = QPoint(rectangle.first().cursor.selectionStart() -
                            rectangle.first().cursor.block().position(), anchor.firstRow());
                        adjusted.rectangle = false;
                        prepareRectangle(actions, search);
                    }
                }
                const auto reveal = [this, adjusted, base, mode] {
                    const auto result = restoreOutputAnchor(screen, adjusted, base);
                    if (!rectangle.isEmpty()) {
                        if (!copyRectangle) return QString("Saved rectangle · No text in these cells");
                        screen->setExtraSelections(rectangle);
                        copyRectangle->setEnabled(true);
                        return QString("Saved rectangle · %1 physical rows · Ctrl+C copies the highlighted text").arg(rectangle.size());
                    }
                    return mode == Match && screen->textCursor().hasSelection() ? QString("First match · Physical rows") : result;
                };
                position = reveal();
                // Reuse the verified document and display offsets, not the
                // current cursor, which can move during Find or selection.
                if (adjusted.rectangle ? adjusted.firstRow() - base < screen->blockCount() : adjusted.start.x() >= 0) {
                    auto *saved = new QPushButton(mode == Match ? "Return to match" : "Saved position");
                    saved->setObjectName("snapshotPosition");
                    saved->setAutoDefault(false);
                    saved->installEventFilter(search);
                    actions->insertWidget(1, saved);
                    activation.bind(saved, [this, search, reveal] {
                        search->reset();
                        status->setText(reveal());
                    });
                }
            } else {
                const auto wraps = text["screenWraps"].toArray();
                if (!wraps.isEmpty()) {
                    // The ordinary reader joins only recorded soft breaks.
                    // Saved selections and scan matches above use physical rows.
                    QString joined;
                    joined.reserve(grid.size());
                    int row = 0, next = 0;
                    for (const auto line : QStringView(grid).tokenize(u'\n')) {
                        if (row) {
                            if (next < wraps.size() && wraps.at(next).toInt() == row - 1) ++next;
                            else joined += '\n';
                        }
                        joined += line;
                        ++row;
                    }
                    grid = std::move(joined);
                    tabs->setTabText(0, "Screen · Soft wraps joined");
                }
                screen->setPlainText(FindBar::displayText(visibleMessage(grid)));
                history->setPlainText(FindBar::displayText(visibleMessage(prior)));
                if (!anchor.frame.isEmpty())
                    position = exact ? "Saved position outside this snapshot. No selection restored."
                                     : "Different frame. No selection restored.";
            }
            boundary->setText(QString("Frame %1 · %2 text bytes · %3 history rows · %4 older rows omitted%5")
                .arg(actual["frame"].toString()).arg(actual["bytes"].toInt()).arg(rows.size()).arg(actual["omittedRows"].toInt())
                .arg(actual["historyGap"].toBool() ? " · Earlier history lost" : ""));
            status->setText(!position.isEmpty() ? position :
                saving ? "Text and terminal cell boundaries only. No images or styles. Changes require a new review."
                       : "Read only. Direction and control marks are shown as code points.");
            find->setEnabled(true);
            apply->setEnabled(saving || mode == Manage);
            copy->setEnabled(mode == Manage || mode == Salvage);
        }, mode == Copy ? entry["review"].toString().toLatin1() : QByteArray());
    }

    void reject() override
    {
        if (!writing)
            QDialog::reject();
    }

private:
    bool event(QEvent *event) override
    {
        // A keyring prompt outside this process can take focus. Only a
        // covering modal here or dismissal revokes the pending disclosure.
        // Never lose track of an already dispatched save or discard.
        if ((event->type() == QEvent::WindowBlocked || event->type() == QEvent::Hide) && opening) {
            delete std::exchange(opening, nullptr);
            status->setText("Opening canceled. Close and review again. No text loaded.");
        }
        return QDialog::event(event);
    }

    void prepareRectangle(QHBoxLayout *actions, PreviewFind *search)
    {
        if (std::none_of(rectangle.cbegin(), rectangle.cend(), [](const auto &row) { return row.cursor.hasSelection(); }))
            return;
        copyRectangle = new QPushButton("Copy rectangle");
        copyRectangle->setObjectName("copySnapshotRectangle");
        copyRectangle->setAutoDefault(false);
        copyRectangle->installEventFilter(search);
        actions->insertWidget(1, copyRectangle);
        activation.bind(copyRectangle, [this] {
            QString text;
            for (int i = 0; i < rectangle.size(); ++i) {
                if (i) text += '\n';
                text += rectangle.at(i).cursor.selectedText();
            }
            QApplication::clipboard()->setText(text);
        });
        const auto clear = [this] {
            if (!copyRectangle->isEnabled()) return;
            activation.cancel();
            copyRectangle->setEnabled(false);
            screen->setExtraSelections({});
            status->setText("Choose Saved position to return to the rectangle.");
        };
        connect(screen, &QPlainTextEdit::selectionChanged, this, clear);
        connect(screen, &QPlainTextEdit::cursorPositionChanged, this, clear);
        screen->installEventFilter(this);
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object == screen && copyRectangle && copyRectangle->isEnabled() &&
            (event->type() == QEvent::ShortcutOverride || event->type() == QEvent::KeyPress)) {
            const auto *key = static_cast<QKeyEvent *>(event);
            if (key->matches(QKeySequence::Copy)) {
                event->accept();
                if (event->type() == QEvent::KeyPress && !key->isAutoRepeat()) copyRectangle->click();
                return true;
            }
        }
        return QDialog::eventFilter(object, event);
    }

    QStringList command(const QString &verb) const
    {
        const auto cut = entry["cut"].toObject();
        return {"archive", verb, "task:" + cut["task"].toString(), "--target",
                QString::fromUtf8(QJsonDocument(cut["target"].toObject()).toJson(QJsonDocument::Compact)), "--cells"};
    }

    bool matches(const QJsonObject &data, const QJsonObject &cut) const
    {
        return data["id"] == id && data["savedUnixMs"] == entry["savedUnixMs"] && cut == entry["cut"];
    }

    void act()
    {
        copy->setEnabled(false);
        apply->setEnabled(false);
        closeButton->setFocus();
        if (!saving && review.isEmpty()) {
            status->setText("Checking the saved copy before discard…");
            fetch(this, {"archive", "discard-review", id}, [this](const QJsonObject &data) {
                const auto token = data["review"].toString().toLatin1();
                if (!matches(data, data["cut"].toObject()) || token.size() != 64) {
                    status->setText(failure(data));
                    return;
                }
                review = token;
                status->setText("Permanently remove this snapshot from the collection? No undo. Live history and other copies will not change.");
                apply->setText("Discard permanently");
                closeButton->setText("Cancel");
                apply->setEnabled(true);
                closeButton->setFocus();
            });
            return;
        }
        writing = true;
        closeButton->setEnabled(false);
        status->setText(saving ? "Saving this snapshot…" : "Discarding this snapshot…");
        fetch(this, saving ? command("save") : QStringList{"archive", "discard", id}, [this](const QJsonObject &data) {
            writing = false;
            closeButton->setText("Close");
            closeButton->setEnabled(true);
            closeButton->setFocus();
            apply->hide();
            if (saving && data["id"].toString().size() == 32)
                status->setText("Saved locally · " + when(data) + "\nID: " + data["id"].toString());
            else if (!saving && data["discarded"] == id)
                accept();
            else
                status->setText(failure(data, true));
        }, review);
    }

    const QJsonObject entry;
    const QString id;
    const bool saving;
    QObject *opening = nullptr;
    bool writing = false;
    QByteArray review;
    QLabel *scope = note("snapshotScope"), *boundary = note("snapshotRange"), *status = note("snapshotStatus");
    QPlainTextEdit *screen = new QPlainTextEdit, *history = new QPlainTextEdit;
    ButtonActivation activation{this};
    QList<QTextEdit::ExtraSelection> rectangle;
    QPushButton *copyRectangle = nullptr;
    QPushButton *copy = new QPushButton("Save encrypted copy…");
    QPushButton *apply = new QPushButton, *closeButton = new QPushButton("Close");
};

// The collection and an independent copy must enforce the same return
// ticket, even when the collection itself cannot be opened.
struct SavedScope {
    QString task;
    QJsonObject target;
    OutputAnchor anchor;

    bool matches(const QJsonObject &cut) const
    {
        return task.isEmpty() || (cut["task"] == task && cut["target"] == target);
    }

    QStringList command(const QString &verb) const
    {
        QStringList args{"archive", verb};
        if (!task.isEmpty())
            args << "task:" + task << "--target" << QString::fromUtf8(QJsonDocument(target).toJson(QJsonDocument::Compact));
        return args;
    }

    QString frame(const QJsonObject &cut) const
    {
        const auto id = cut["frame"].toString();
        if (anchor.frame.isEmpty()) return id;
        if (id != anchor.frame) return id + " · Different frame";
        return id + (anchor.firstRow() < -cut["savedRows"].toInt() ? " · Row omitted" : " · Same frame");
    }
};

class CheckCopy final : public QDialog {
public:
    CheckCopy(QWidget *parent, const SavedScope &selection, SavedTextReport report = {})
        : QDialog(parent), scope(selection), report(std::move(report))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("verifySnapshotCopy");
        setWindowTitle(scope.task.isEmpty() ? "Check encrypted copy · This device" : "Check encrypted copy · Read only");
        resize(700, 365);
        auto *box = new QVBoxLayout(this);
        auto *warning = note("copyWarning");
        warning->setText("Choose a private copy you trust. Checking requires the original login keyring. It does not change Saved text or verify that this is the latest copy.");
        if (!scope.task.isEmpty())
            warning->setText("Only the original run of task:" + scope.task + " can be opened here.\n" + warning->text());
        box->addWidget(warning);
        auto *source = new QHBoxLayout;
        path->setObjectName("copyFile");
        path->setAccessibleName("Encrypted snapshot file");
        path->setPlaceholderText("Absolute path to gentrix-saved-text.json");
        source->addWidget(path, 1);
        source->addWidget(browse);
        box->addLayout(source);
        box->addWidget(status, 1);
        auto *bar = new QHBoxLayout;
        check->setObjectName("checkCopy");
        read->setObjectName("readCopy");
        for (auto *button : {browse, check, read, close}) button->setAutoDefault(false);
        bar->addWidget(check);
        bar->addStretch();
        if (scope.task.isEmpty()) {
            restore = new QPushButton("Review restore…");
            restore->setObjectName("restoreCopy");
            restore->setAutoDefault(false);
            bar->addWidget(restore);
            activation.bind(restore, [this] { reviewRestore(); });
        }
        bar->addWidget(read);
        bar->addWidget(close);
        box->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(browse, &QPushButton::clicked, this, [this] {
            auto *picker = new QFileDialog(this, "Choose an encrypted copy", QDir::homePath());
            picker->setAttribute(Qt::WA_DeleteOnClose);
            picker->setFileMode(QFileDialog::ExistingFile);
            picker->setSupportedSchemes({"file"});
            picker->setOption(QFileDialog::ReadOnly);
            picker->setOption(QFileDialog::DontResolveSymlinks);
            connect(picker, &QFileDialog::fileSelected, path, &QLineEdit::setText);
            picker->open();
        });
        connect(path, &QLineEdit::textChanged, this, [this] { invalidate(); });
        connect(path, &QLineEdit::returnPressed, check, &QPushButton::click);
        activation.bind(check, [this] {
            invalidate();
            check->setEnabled(false);
            status->setText("Checking file and keyring…");
            fetch(this, {"archive", "check-copy", path->text()}, [this, issued = generation](const QJsonObject &data) {
                if (issued != generation || !isVisible()) return;
                check->setEnabled(true);
                const auto cut = data["cut"].toObject();
                if (data["id"].toString().size() != 32 || data["review"].toString().size() != 64 || cut.isEmpty()) {
                    publish("Copy not verified. Check the owner-only file, format and original keyring. No text loaded.");
                    return;
                }
                if (!scope.matches(cut)) {
                    publish("This copy belongs to a different task or run. No text loaded.");
                    return;
                }
                verified = data;
                publish("Readable copy · Saved " + when(data) + " · Frame " + scope.frame(cut) +
                        "\nSnapshot: " + data["id"].toString() +
                        QString("\n%1 history rows · %2 older rows omitted").arg(cut["savedRows"].toInt()).arg(cut["omittedRows"].toInt()) +
                        (cut["historyGap"].toBool() ? " · Earlier history lost" : ""));
                status->setText(status->text() + "\ntask:" + cut["task"].toString() +
                                "\nRun: " + cut["target"].toObject()["run"].toString() +
                                "\nOpen only in private. This may contain secrets or drafts.");
                read->setEnabled(true);
                if (restore) restore->setEnabled(true);
            });
        });
        activation.bind(read, [this] { new Snapshot(this, verified, Snapshot::Copy, scope.anchor, path->text()); });
        invalidate();
        open();
        path->setFocus();
    }
    bool attemptedRestore() const { return attempted; }
private:
    void reject() override
    {
        if (!writing) QDialog::reject();
    }

    void reviewRestore()
    {
        const auto issued = generation;
        const auto summary = status->text();
        restore->setEnabled(false);
        read->setEnabled(false);
        status->setText("Checking this copy and available space in Saved text…");
        fetch(this, {"archive", "restore", "review", path->text()}, [this, issued, summary](const QJsonObject &plan) {
            if (issued != generation || !isVisible()) return;
            const auto token = plan["review"].toString().toLatin1();
            if (token.size() != 64 || plan["source"] != verified["id"] || plan["cut"] != verified["cut"] ||
                plan["savedUnixMs"] != verified["savedUnixMs"] || !plan["first"].isBool()) {
                invalidate();
                status->setText(plan["refused"] == "conflict" ? "This snapshot is already in Saved text. Refresh the list to inspect it." :
                    plan["refused"] == "stale" ? "The copy changed. Check the file again." : failure(plan));
                return;
            }
            status->setText(summary);
            read->setEnabled(true);
            restore->setEnabled(true);
            const QString destination = plan["first"].toBool() ? "Create a collection with a new key in your login keyring." :
                "Use one free slot in this device’s encrypted collection.";
            confirmChoice(this, "restoreText", "Restore to Saved text", summary + "\n\n" + destination +
                "\nKeep the original save time under a new snapshot ID. Nothing is replaced. The separate file stays unchanged."
                "\nNo terminal, files or jobs will be restored. No commands will run.", "Restore snapshot",
                [this, issued, token] {
                    if (issued != generation) return;
                    const auto source = verified;
                    invalidate();
                    attempted = writing = true;
                    for (auto *button : {browse, check, close}) button->setEnabled(false);
                    path->setEnabled(false);
                    status->setText("Restoring and verifying the encrypted snapshot…");
                    fetch(this, {"archive", "restore", "save", path->text()}, [this, source](const QJsonObject &result) {
                        writing = false;
                        close->setEnabled(true);
                        close->setFocus();
                        const auto from = result["restored"].toObject();
                        if (result["id"].toString().size() == 32 && result["id"] != source["id"] &&
                            from["source"] == source["id"] && result["savedUnixMs"] == source["savedUnixMs"] &&
                            result["cut"] == source["cut"] && from["restoredUnixMs"].isString()) {
                            status->setText("Verified in Saved text · ID: " + result["id"].toString() + "\n" + provenance(result) +
                                            "\nOriginal save: " + when(result) + " · No commands run.");
                        } else {
                            status->setText("Restore not confirmed. Check Saved text before trying again.\nSource: " + source["id"].toString() +
                                            "\n" + failure(result, true));
                        }
                    }, token);
                });
        }, verified["review"].toString().toLatin1());
    }

    // A card may retain the observation, never the file path, review token
    // or authority to read the copy. Date the check separately from the cut.
    void publish(const QString &summary)
    {
        status->setText(summary);
        if (report) report("Text copy checked " + QDateTime::currentDateTimeUtc().toString(Qt::ISODateWithMs) + "\n" + summary,
                           savedMark(verified));
    }

    void invalidate()
    {
        ++generation;
        activation.cancel();
        verified = {};
        read->setEnabled(false);
        if (restore) restore->setEnabled(false);
        check->setEnabled(QDir::isAbsolutePath(path->text()) && !path->text().contains(QChar::Null));
        status->setText("Check identity and readability before opening the text.");
    }
    ButtonActivation activation{this};
    quint64 generation = 0;
    const SavedScope scope;
    const SavedTextReport report;
    QJsonObject verified;
    QLineEdit *path = new QLineEdit;
    QLabel *status = note("copyStatus");
    QPushButton *check = new QPushButton("Check file"), *read = new QPushButton("Read copy…");
    QPushButton *restore = nullptr, *browse = new QPushButton("Browse…"), *close = new QPushButton("Close");
    bool writing = false, attempted = false;
};

// A scan returns locations, not the snapshot text. Open a separate, inert
// reader only after an explicit choice and a fresh check of the saved cut.
class SavedSearch final : public QDialog {
public:
    SavedSearch(QWidget *parent, const SavedScope &selection) : QDialog(parent), scope(selection)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("savedSearch");
        setWindowTitle("Find in saved text · Read only");
        resize(810, 430);
        auto *box = new QVBoxLayout(this);
        auto *about = note("savedSearchScope");
        about->setText((scope.task.isEmpty() ? QString("All saved snapshots on this device.") : "Original run of task:" + scope.task) +
                       "\nScan checks private text locally. Only recorded soft wraps join. Older screens keep physical breaks. "
                       "Reading a match opens the whole snapshot, which may include secrets.");
        box->addWidget(about);
        auto *bar = new QHBoxLayout;
        query->setObjectName("savedSearchQuery");
        query->setAccessibleName("Case-sensitive saved text");
        query->setPlaceholderText("Exact text · case sensitive · spaces count");
        query->setInputMethodHints(Qt::ImhSensitiveData | Qt::ImhNoPredictiveText);
        scan->setObjectName("savedSearchScan");
        scan->setAutoDefault(false);
        bar->addWidget(query, 1);
        bar->addWidget(scan);
        box->addLayout(bar);
        box->addWidget(status);
        rows->setObjectName("savedSearchRows");
        rows->setAccessibleName("Matching snapshots without text");
        rows->setRootIsDecorated(false);
        rows->setHeaderLabels({"Saved (UTC)", "First row", "Frame", "Task", "Snapshot ID"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        box->addWidget(rows, 1);
        details->setMinimumHeight(2 * details->fontMetrics().lineSpacing());
        box->addWidget(details);
        auto *hint = choiceHint(rows);
        auto *actions = new QHBoxLayout;
        actions->addWidget(hint, 1);
        read->setObjectName("readSavedMatch");
        auto *close = new QPushButton("Back to Saved text");
        for (auto *button : {read, close}) {
            button->setAutoDefault(false);
            actions->addWidget(button);
        }
        box->addLayout(actions);
        installListKeys(query, rows, {}, ListEntry::FirstIfEmpty);
        query->installEventFilter(this);
        rows->installEventFilter(this);
        connect(query, &QLineEdit::textChanged, this, &SavedSearch::invalidate);
        connect(rows, &QTreeWidget::currentItemChanged, this, &SavedSearch::select);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &SavedSearch::select);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        activation.bind(scan, [this] { start(); });
        choice.bind(read, hint, [this] {
            const auto entry = rows->currentItem()->data(0, Qt::UserRole).toJsonObject();
            const auto point = [](const QJsonObject &p) { return QPoint(p["column"].toInt(), p["row"].toInt()); };
            const auto start = point(entry["start"].toObject());
            new Snapshot(this, entry, Snapshot::Match,
                         {entry["cut"].toObject()["frame"].toString(), start, point(entry["end"].toObject()), start.y() - 3});
        });
        invalidate();
        open();
        query->setFocus();
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        return activation.filter(object, event, object == query ? scan : nullptr);
    }

    bool event(QEvent *event) override
    {
        if (pending && (event->type() == QEvent::WindowBlocked || event->type() == QEvent::Hide)) invalidate();
        return QDialog::event(event);
    }

    void select()
    {
        activation.cancel();
        auto *row = rows->currentItem();
        read->setEnabled(row && row->isSelected());
        details->setText(read->isEnabled() ? row->data(0, Qt::AccessibleDescriptionRole).toString() : QString());
    }

    void invalidate()
    {
        delete std::exchange(pending, nullptr);
        rows->clear();
        select();
        scan->setEnabled(!query->text().isEmpty());
        status->setText("Choose Scan or release Enter to search. No automatic reads.");
    }

    void start()
    {
        invalidate();
        const auto literal = query->text();
        const auto input = literal.toUtf8();
        if (input.size() > 4096 || std::any_of(literal.cbegin(), literal.cend(), [](QChar c) { return c.category() == QChar::Other_Control; })) {
            status->setText("Use up to 4096 UTF-8 bytes without control characters.");
            return;
        }
        scan->setEnabled(false);
        status->setText("Checking encrypted snapshots…");
        pending = new QObject(this);
        fetch(pending, scope.command("search"), [this](const QJsonObject &data) {
            std::exchange(pending, nullptr)->deleteLater();
            scan->setEnabled(true);
            if (!scope.matches(data["scope"].toObject()) || !data["entries"].isArray() || !data["scanned"].isDouble()) {
                status->setText(failure(data));
            } else {
                const auto entries = data["entries"].toArray();
                for (const auto &value : entries) {
                    const auto entry = value.toObject(), cut = entry["cut"].toObject();
                    if (!scope.matches(cut)) {
                        rows->clear();
                        status->setText("Different task or run. Search again.");
                        return;
                    }
                    const int first = entry["start"].toObject()["row"].toInt();
                    const auto position = first < 0 ? QString("History %1").arg(first) : QString("Screen %1").arg(first + 1);
                    auto *row = new QTreeWidgetItem(rows, {when(entry), position, cut["frame"].toString(),
                                                          cut["task"].toString(), entry["id"].toString()});
                    row->setData(0, Qt::UserRole, entry);
                    row->setData(0, Qt::AccessibleDescriptionRole,
                        QString("Match %1 of %2 · %3 · Frame %4 · Snapshot %5").arg(rows->topLevelItemCount()).arg(entries.size())
                        .arg(position, row->text(2), row->text(4)) + "\ntask:" + row->text(3) + " · Run: " + cut["target"].toObject()["run"].toString());
                }
                const auto summary = QString("%1 matching · %2 scanned · %3 with missing or omitted history · %4 unavailable in collection")
                    .arg(entries.size()).arg(data["scanned"].toInt()).arg(data["partialHistory"].toInt()).arg(data["unavailable"].toInt());
                status->setText(summary + (entries.isEmpty() ? "" : " · Down to choose"));
            }
            if (isActiveWindow() && QApplication::activeModalWidget() == this) announce(status, status->text());
        }, input);
    }

    const SavedScope scope;
    QObject *pending = nullptr;
    LocalField *query = new LocalField;
    QLabel *status = note("savedSearchCoverage"), *details = note("savedSearchDetails");
    QTreeWidget *rows = new QTreeWidget;
    QPushButton *scan = new QPushButton("Scan"), *read = new QPushButton("Read match…");
    ListActivation activation{this, rows, read};
    VisibleChoice choice{rows, activation};
};

class Collection final : public QDialog {
public:
    explicit Collection(QWidget *parent, SavedScope selection = {}, SavedTextReport report = {})
        : QDialog(parent), scope(std::move(selection)), show(report ? new QPushButton("Show on card") : nullptr)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("savedOutput");
        setWindowTitle("Saved text · This device");
        resize(870, 540);
        auto *box = new QVBoxLayout(this);
        auto *about = note("outputScope");
        about->setText(scope.task.isEmpty() ? "Up to 8 encrypted snapshots. No automatic saving or eviction. Open a snapshot to read or review discard."
                                            : "Read only · Original run of task:" + scope.task + "\nOnly separately saved text is shown. The layout does not contain output.");
        box->addWidget(about);
        rows->setObjectName("outputRows");
        rows->setAccessibleName("Saved text snapshots");
        rows->installEventFilter(this);
        rows->setStyleSheet("QTreeWidget::item { padding: 5px 8px; }");
        rows->setRootIsDecorated(false);
        if (!scope.anchor.frame.isEmpty())
            about->setText(about->text() + "\nReturn point: frame " + scope.anchor.frame + ". Only the same frame can restore a position.");
        rows->setHeaderLabels({"Saved (UTC)", "Frame", "History rows", "Task", "Snapshot ID", "Restored from"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        box->addWidget(rows, 1);
        details->setAccessibleName("Selected snapshot metadata");
        box->addWidget(details);
        box->addWidget(status);
        box->addWidget(hint);
        auto *actions = new QHBoxLayout;
        refresh->setObjectName("refreshOutput");
        refresh->setAutoDefault(false);
        actions->addWidget(refresh);
        auto *find = new QPushButton("Find in saved text…");
        find->setObjectName("findSavedText");
        find->setAutoDefault(false);
        find->setToolTip("Search encrypted snapshots in this list’s scope · Ctrl+F");
        actions->addWidget(find);
        activation.bind(find, [this] { new SavedSearch(this, scope); });
        auto *search = new QShortcut(QKeySequence::Find, this, find, &QPushButton::click);
        search->setAutoRepeat(false);
        auto *check = new QPushButton("Check encrypted copy…");
        check->setObjectName("checkOutputCopy");
        check->setAutoDefault(false);
        actions->addWidget(check);
        activation.bind(check, [this] {
            auto *dialog = new CheckCopy(this, scope);
            connect(dialog, &QDialog::finished, this, [this, dialog] {
                if (dialog->attemptedRestore()) load(false);
            });
        });
        actions->addStretch();
        copy->setObjectName("copySnapshotId");
        copy->setAutoDefault(false);
        copy->setToolTip("Copy this snapshot ID, not its contents · Ctrl+C");
        actions->addWidget(copy);
        choice.bind(copy, hint, [this] {
            QApplication::clipboard()->setText(rows->currentItem()->data(0, Qt::UserRole).toJsonObject()["id"].toString());
        });
        if (show) {
            show->setObjectName("showSnapshotEvidence");
            show->setAutoDefault(false);
            show->setToolTip("Show when this snapshot was checked, saved and, if applicable, restored. No text will open.");
            actions->addWidget(show);
            choice.bind(show, hint, [this, report = std::move(report)] {
                const auto summary = "Saved text checked " + checkedAt + (complete ? "" : " · Collection incomplete") +
                                     "\n" + details->text();
                const auto mark = savedMark(rows->currentItem()->data(0, Qt::UserRole).toJsonObject());
                if (acceptLayer(this, qobject_cast<QDialog *>(parentWidget()))) report(summary, mark);
            });
        }
        view->setObjectName("readOutput");
        view->setAutoDefault(false);
        actions->addWidget(view);
        auto *close = new QPushButton("Close");
        close->setDefault(true);
        actions->addWidget(close);
        box->addLayout(actions);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        refresh->setToolTip("Check Saved text again · F5");
        auto *reload = new QShortcut(QKeySequence(Qt::Key_F5), this, refresh, &QPushButton::click);
        reload->setAutoRepeat(false);
        connect(refresh, &QPushButton::clicked, this, [this] { load(false); });
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &Collection::describe);
        connect(rows, &QTreeWidget::currentItemChanged, this, &Collection::describe);
        choice.bind(view, hint, [this] {
            const auto entry = rows->currentItem()->data(0, Qt::UserRole).toJsonObject();
            const auto mode = !scope.task.isEmpty() ? Snapshot::ReadOnly : complete ? Snapshot::Manage : Snapshot::Salvage;
            auto *snapshot = new Snapshot(this, entry, mode, scope.anchor);
            connect(snapshot, &QDialog::accepted, this, [this] { load(false); });
        });
        open();
        rows->setFocus();
        load(true);
    }
private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (activation.filter(object, event)) return true;
        if (event->type() != QEvent::KeyPress || activation.composing()) return false;
        const auto &key = *static_cast<QKeyEvent *>(event);
        if (!key.matches(QKeySequence::Copy) || layoutCommit(key)) return false;
        if (!key.isAutoRepeat()) copy->click();
        return true;
    }

    void describe()
    {
        activation.cancel();
        const auto *row = rows->currentItem();
        const bool selected = row && row->isSelected() && !row->isHidden();
        details->setText(selected ? row->data(0, Qt::AccessibleDescriptionRole).toString() : QString());
        view->setEnabled(selected);
        copy->setEnabled(selected);
        if (show) show->setEnabled(selected);
    }

    void load(bool initial)
    {
        // A frame can be saved more than once. Only the same slot revision,
        // timestamp and complete cut can retain the private read action.
        const auto *selected = rows->currentItem();
        const auto previous = selected && selected->isSelected() ? selected->data(0, Qt::UserRole).toJsonObject() : QJsonObject{};
        const auto issued = ++generation;
        activation.cancel();
        refresh->setEnabled(false);
        rows->clear();
        describe();
        status->setText("Checking this device’s saved text. The keyring may ask you to unlock it…");
        fetch(this, scope.command("list"), [this, initial, previous, issued](const QJsonObject &data) {
            if (issued != generation) return;
            refresh->setEnabled(true);
            if (!scope.matches(data["scope"].toObject()) || !data["entries"].isArray() || !data["unavailable"].isDouble()) {
                status->setText(failure(data));
                return;
            }
            complete = data["unavailable"].toInt() == 0;
            if (show) checkedAt = QDateTime::currentDateTimeUtc().toString(Qt::ISODateWithMs);
            QTreeWidgetItem *match = nullptr;
            for (const auto &value : data["entries"].toArray()) {
                const auto entry = value.toObject();
                const auto cut = entry["cut"].toObject();
                if (!scope.matches(cut)) continue;
                const auto from = provenance(entry);
                auto *row = new QTreeWidgetItem(rows, {when(entry), scope.frame(cut),
                    QString::number(cut["savedRows"].toInt()), cut["task"].toString(), entry["id"].toString(), from});
                row->setData(0, Qt::UserRole, entry);
                row->setData(0, Qt::AccessibleDescriptionRole,
                    "Snapshot: " + row->text(4) + " · Saved " + row->text(0) +
                    "\ntask:" + row->text(3) + " · Run: " + cut["target"].toObject()["run"].toString() +
                    "\nFrame " + row->text(1) + " · " + row->text(2) + " history rows" +
                    QString(" · %1 older rows omitted").arg(cut["omittedRows"].toInt()) +
                    (cut["historyGap"].toBool() ? " · Earlier history lost" : "") +
                    "\n" + (from.isEmpty() ? "Saved directly · No restore recorded for this snapshot." : from));
                if (entry == previous) match = row;
            }
            rows->sortItems(0, Qt::DescendingOrder);
            rows->setCurrentItem(initial ? rows->topLevelItem(0) : match);
            status->setText(!complete ? "Some records are unavailable. Preserve the files. Intact snapshots can be read, not changed." :
                !previous.isEmpty() && !match && rows->topLevelItemCount() ? "Selected snapshot no longer listed. Select another snapshot to read it." :
                rows->topLevelItemCount() ? "Open only in private. Snapshots may contain secrets or drafts." :
                scope.task.isEmpty() ? "No saved terminal text on this device." : "No saved text found for this exact run.");
        });
    }
    const SavedScope scope;
    bool complete = false;
    quint64 generation = 0;
    QString checkedAt;
    QPushButton *show;
    QLabel *status = note("outputStatus"), *details = note("outputDetails");
    QTreeWidget *rows = new QTreeWidget;
    QPushButton *refresh = new QPushButton("Refresh"), *view = new QPushButton("Read snapshot…");
    QPushButton *copy = new QPushButton("Copy snapshot ID");
    ListActivation activation{this, rows, show ? show : view};
    VisibleChoice choice{rows, activation};
    QLabel *hint = choiceHint(rows);
};
} // namespace

void reviewOutputSave(QWidget *parent, const QString &task, const QJsonObject &target)
{
    new Snapshot(parent, {{"cut", QJsonObject{{"task", task}, {"target", target}}}}, Snapshot::Save);
}

void manageSavedOutput(QWidget *parent)
{
    new Collection(parent);
}

void checkSavedCopy(QWidget *parent, const QString &task, const QJsonObject &target, const OutputAnchor &anchor,
                    SavedTextReport report)
{
    new CheckCopy(parent, {task, target, anchor}, std::move(report));
}

void inspectSavedOutput(QWidget *parent, const QString &task, const QJsonObject &target, const OutputAnchor &anchor,
                        SavedTextReport report)
{
    new Collection(parent, {task, target, anchor}, std::move(report));
}
