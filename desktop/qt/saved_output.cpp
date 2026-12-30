#include "saved_output.h"
#include "fetch.h"
#include "find.h"
#include "visible_message.h"

#include <QDateTime>
#include <QDialog>
#include <QFontDatabase>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTabWidget>
#include <QTreeWidget>
#include <QVBoxLayout>

namespace {
QString when(const QJsonObject &entry)
{
    bool ok;
    auto ms = entry["savedUnixMs"].toString().toLongLong(&ok);
    return ok ? QDateTime::fromMSecsSinceEpoch(ms).toUTC().toString(Qt::ISODateWithMs) : "Unknown time";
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
class Snapshot final : public QDialog {
public:
    Snapshot(QWidget *parent, const QJsonObject &selection, bool manage, const OutputAnchor &anchor = {})
        : QDialog(parent), entry(selection), id(entry["id"].toString()), saving(id.isEmpty())
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("outputSnapshot");
        setWindowTitle(saving ? "Review terminal text · Save locally" : "Saved terminal text · Not live");
        resize(820, 585);
        auto *box = new QVBoxLayout(this);
        const auto cut = entry["cut"].toObject();
        const auto target = cut["target"].toObject();
        scope->setText("task:" + cut["task"].toString() + "\nRun: " + target["run"].toString() +
                       (saving ? QString() : "\nSaved " + when(entry) + " · ID: " + id));
        box->addWidget(scope);
        auto *warning = note("snapshotWarning");
        warning->setText(saving ? "Check both tabs for secrets, commands and drafts. Save once, encrypted with a key in your login keyring. No automatic expiry or upload."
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
        box->addWidget(tabs, 1);
        box->addWidget(boundary);
        box->addWidget(status);
        auto *actions = new QHBoxLayout;
        actions->addStretch();
        apply->setObjectName("snapshotApply");
        apply->setAutoDefault(false);
        apply->setVisible(saving || manage);
        apply->setEnabled(false);
        apply->setText(saving ? "Save encrypted snapshot" : "Review discard…");
        actions->addWidget(apply);
        closeButton->setObjectName("snapshotClose");
        closeButton->setDefault(true);
        actions->addWidget(closeButton);
        box->addLayout(actions);
        connect(closeButton, &QPushButton::clicked, this, &QDialog::reject);
        connect(apply, &QPushButton::clicked, this, &Snapshot::act);
        open();
        closeButton->setFocus();
        status->setText(saving ? "Checking this task and current screen…" : "Checking the selected snapshot…");
        fetch(this, saving ? command("review") : QStringList{"archive", "read", id}, [this, cut, tabs, anchor](const QJsonObject &data) {
            const auto text = data["text"].toObject();
            const auto actual = text["cut"].toObject();
            const auto rows = text["history"].toArray();
            if (saving)
                review = data["review"].toString().toLatin1();
            const bool same = saving ? actual["target"] == cut["target"] && actual["task"] == cut["task"] && review.size() == 64
                                     : matches(data, actual);
            if (!same || !text["screen"].isString() || !text["history"].isArray() || actual["savedRows"].toInt(-1) != rows.size()) {
                status->setText(failure(data));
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
                        // Printed control marks can expand a single code unit.
                        point.setX(visibleMessage(lines[index].left(point.x()).toString()).size());
                    };
                    adjust(adjusted.start);
                    adjust(adjusted.end);
                }
                screen->setPlainText(FindBar::displayText(visibleMessage(prior)));
                position = restoreOutputAnchor(screen, adjusted, -rows.size());
            } else {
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
                saving ? "Text only. No images or styles. Changes require a new review."
                       : "Read only. Direction and control marks are shown as code points.");
            apply->setEnabled(true);
        });
    }

    void reject() override
    {
        if (!writing)
            QDialog::reject();
    }

private:
    QStringList command(const QString &verb) const
    {
        const auto cut = entry["cut"].toObject();
        return {"archive", verb, "task:" + cut["task"].toString(), "--target",
                QString::fromUtf8(QJsonDocument(cut["target"].toObject()).toJson(QJsonDocument::Compact))};
    }

    bool matches(const QJsonObject &data, const QJsonObject &cut) const
    {
        return data["id"] == id && data["savedUnixMs"] == entry["savedUnixMs"] && cut == entry["cut"];
    }

    void act()
    {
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
    bool writing = false;
    QByteArray review;
    QLabel *scope = note("snapshotScope"), *boundary = note("snapshotRange"), *status = note("snapshotStatus");
    QPlainTextEdit *screen = new QPlainTextEdit, *history = new QPlainTextEdit;
    QPushButton *apply = new QPushButton, *closeButton = new QPushButton("Close");
};

class Collection final : public QDialog {
public:
    Collection(QWidget *parent, const QString &task = {}, const QJsonObject &target = {}, const OutputAnchor &anchor = {})
        : QDialog(parent), task(task), target(target), anchor(anchor)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("savedOutput");
        setWindowTitle("Saved text · This device");
        resize(790, 440);
        auto *box = new QVBoxLayout(this);
        auto *about = note("outputScope");
        about->setText(task.isEmpty() ? "Up to 8 encrypted snapshots. No automatic saving or eviction. Open a snapshot to read or review discard."
                                      : "Read only · Original run of task:" + task + "\nOnly separately saved text is shown. The layout does not contain output.");
        box->addWidget(about);
        rows->setObjectName("outputRows");
        rows->setAccessibleName("Saved text snapshots");
        rows->setStyleSheet("QTreeWidget::item { padding: 5px 8px; }");
        rows->setRootIsDecorated(false);
        if (!anchor.frame.isEmpty())
            about->setText(about->text() + "\nReturn point: frame " + anchor.frame + ". Only the same frame can restore a position.");
        rows->setHeaderLabels({"Saved (UTC)", "Frame", "History rows", "Task"});
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        box->addWidget(rows, 1);
        box->addWidget(status);
        auto *actions = new QHBoxLayout;
        refresh->setObjectName("refreshOutput");
        refresh->setAutoDefault(false);
        actions->addWidget(refresh);
        actions->addStretch();
        view->setObjectName("readOutput");
        view->setAutoDefault(false);
        actions->addWidget(view);
        auto *close = new QPushButton("Close");
        close->setDefault(true);
        actions->addWidget(close);
        box->addLayout(actions);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(refresh, &QPushButton::clicked, this, &Collection::load);
        connect(rows, &QTreeWidget::currentItemChanged, this, [this](QTreeWidgetItem *item) { view->setEnabled(item); });
        connect(view, &QPushButton::clicked, this, [this] {
            const auto entry = rows->currentItem()->data(0, Qt::UserRole).toJsonObject();
            auto *snapshot = new Snapshot(this, entry, this->task.isEmpty() && complete, this->anchor);
            connect(snapshot, &QDialog::accepted, this, &Collection::load);
        });
        open();
        rows->setFocus();
        load();
    }
private:
    void load()
    {
        refresh->setEnabled(false);
        rows->clear();
        view->setEnabled(false);
        status->setText("Checking this device’s saved text. The keyring may ask you to unlock it…");
        fetch(this, {"archive", "list"}, [this](const QJsonObject &data) {
            refresh->setEnabled(true);
            if (!data["entries"].isArray() || !data["unavailable"].isDouble()) {
                status->setText(failure(data));
                return;
            }
            complete = data["unavailable"].toInt() == 0;
            for (const auto &value : data["entries"].toArray()) {
                const auto entry = value.toObject();
                const auto cut = entry["cut"].toObject();
                if (!task.isEmpty() && (cut["target"] != target || cut["task"] != task))
                    continue;
                auto frame = cut["frame"].toString();
                if (!anchor.frame.isEmpty() && anchor.frame == frame)
                    frame += anchor.firstRow() < -cut["savedRows"].toInt() ? " · Row omitted" : " · Same frame";
                auto *row = new QTreeWidgetItem(rows, {when(entry), frame,
                    QString::number(cut["savedRows"].toInt()), cut["task"].toString()});
                row->setData(0, Qt::UserRole, entry);
            }
            rows->sortItems(0, Qt::DescendingOrder);
            rows->setCurrentItem(rows->topLevelItem(0));
            status->setText(!complete ? "Some records are unavailable. Preserve the files. Intact snapshots can be read, not changed." :
                rows->topLevelItemCount() ? "Open only in private. Snapshots may contain secrets or drafts." :
                task.isEmpty() ? "No saved terminal text on this device." : "No saved text found for this exact run.");
        });
    }
    const QString task;
    const QJsonObject target;
    const OutputAnchor anchor;
    bool complete = false;
    QLabel *status = note("outputStatus");
    QTreeWidget *rows = new QTreeWidget;
    QPushButton *refresh = new QPushButton("Refresh"), *view = new QPushButton("Read snapshot…");
};
} // namespace

void reviewOutputSave(QWidget *parent, const QString &task, const QJsonObject &target)
{
    new Snapshot(parent, {{"cut", QJsonObject{{"task", task}, {"target", target}}}}, false);
}

void manageSavedOutput(QWidget *parent)
{
    new Collection(parent);
}

void inspectSavedOutput(QWidget *parent, const QString &task, const QJsonObject &target, const OutputAnchor &anchor)
{
    new Collection(parent, task, target, anchor);
}
