#include "health.h"
#include "fetch.h"
#include "recovery.h"
#include "resource_overview.h"
#include "saved_output.h"

#include <QApplication>
#include <QClipboard>
#include <QDialog>
#include <QFileDialog>
#include <QFontDatabase>
#include <QLabel>
#include <QLineEdit>
#include <QLocale>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTabWidget>
#include <QVBoxLayout>

namespace {
QString counts(const QJsonObject &layout)
{
    return QString("Spaces: %1 · Tabs: %2 · Parked: %3 · Ended: %4 · Removed panes: %5")
        .arg(layout["spaces"].toInt()).arg(layout["tabs"].toInt()).arg(layout["parked"].toInt())
        .arg(layout["ended"].toInt()).arg(layout["removed"].toInt());
}

QString comparison(const QString &state)
{
    if (state == "interrupted")
        return "Interrupted · Saved by a previous keeper. No jobs were restored.";
    if (state == "absent")
        return "No saved layout. This does not mean there are no running jobs.";
    if (state == "matches")
        return "Saved layout matches the keeper observation.";
    if (state == "behind")
        return "The keeper layout is newer than the checkpoint read. Refresh to compare again.";
    if (state == "different")
        return "Different layout · Do not assume the checkpoint covers current changes.";
    return "Checkpoint unavailable · Saved state is unknown, not empty.";
}

class SupportExport final : public QDialog {
public:
    SupportExport(QWidget *parent, const QString &report) : QDialog(parent), bytes(report.toUtf8())
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setWindowTitle("Save redacted diagnostics · Local");
        setObjectName("diagnosticExport");
        resize(660, 510);
        auto *layout = new QVBoxLayout(this);
        auto *note = new QLabel("Review the destination separately. Choose a folder you own that others cannot write to. "
                                "Gentrix creates one private file, never replaces a file or submits an issue. "
                                "Avoid shared, network or synced folders.");
        note->setWordWrap(true);
        layout->addWidget(note);
        auto *preview = new QPlainTextEdit(report);
        preview->setObjectName("exportReport");
        preview->setAccessibleName("Exact JSON to save");
        preview->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
        preview->setReadOnly(true);
        preview->setTabChangesFocus(true);
        layout->addWidget(preview, 1);
        auto *row = new QHBoxLayout;
        folder->setObjectName("exportFolder");
        folder->setAccessibleName("Existing local destination folder");
        folder->setText(QDir::homePath());
        row->addWidget(folder, 1);
        row->addWidget(browse);
        layout->addLayout(row);
        status->setObjectName("exportStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        status->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        layout->addWidget(status);
        auto *footer = new QHBoxLayout;
        layout->addLayout(footer);
        review->setObjectName("exportReview");
        save->setObjectName("exportSave");
        close->setObjectName("exportCancel");
        for (auto *action : {review, close, save}) {
            action->setAutoDefault(false);
            footer->addWidget(action);
        }
        footer->insertStretch(1);
        browse->setAutoDefault(false);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(folder, &QLineEdit::textChanged, this, &SupportExport::invalidate);
        connect(folder, &QLineEdit::returnPressed, review, &QPushButton::click);
        connect(browse, &QPushButton::clicked, this, [this] {
            auto *picker = new QFileDialog(this, "Choose a local folder", QDir::homePath());
            picker->setAttribute(Qt::WA_DeleteOnClose);
            picker->setFileMode(QFileDialog::Directory);
            picker->setOption(QFileDialog::ReadOnly);
            picker->setOption(QFileDialog::DontResolveSymlinks);
            picker->setSupportedSchemes({"file"});
            connect(picker, &QFileDialog::fileSelected, folder, &QLineEdit::setText);
            picker->open();
        });
        connect(review, &QPushButton::clicked, this, [this] { request(false); });
        connect(save, &QPushButton::clicked, this, [this] { request(true); });
        invalidate();
        open();
        folder->setFocus();
        folder->selectAll();
    }

private:
    void invalidate()
    {
        approval.clear();
        save->setEnabled(false);
        review->setEnabled(QDir::isAbsolutePath(folder->text()));
        status->setText("Enter an absolute folder path and review the resolved file name. Nothing saved yet.");
    }

    void request(bool publish)
    {
        QStringList args{"diagnostics", publish ? "save" : "review", folder->text()};
        if (publish)
            args << approval;
        approval.clear();
        folder->setEnabled(false);
        browse->setEnabled(false);
        save->setEnabled(false);
        review->setEnabled(false);
        if (publish)
            close->setText("Close");
        status->setText(publish ? "Saving… Closing now will not undo a completed save." : "Checking destination…");
        fetch(this, args, [this, publish](const QJsonObject &reply) {
            const auto path = reply["path"].toString();
            const bool matches = !path.isEmpty() && reply["bytes"].toInteger() == bytes.size();
            if (publish && matches && path == destination && reply["saved"].toBool()) {
                status->setText("Saved locally · No upload. Delete the file to discard it.\n" + path);
                close->setFocus();
                return;
            }
            const auto reason = reply["refused"].toString();
            if (publish && (reason.isEmpty() || reason == "unknown")) {
                status->setText("Save result uncertain. Check this path before trying again:\n" + destination);
                close->setFocus();
                return;
            }
            folder->setEnabled(true);
            browse->setEnabled(true);
            review->setEnabled(true);
            close->setText("Cancel");
            if (!publish && matches && !reply["review"].toString().isEmpty()) {
                destination = path;
                approval = reply["review"].toString();
                status->setText(QString("New owner-only file · %1 bytes · Not saved yet\n").arg(bytes.size()) + destination);
                save->setEnabled(true);
                close->setFocus();
            } else {
                status->setText(reason == "conflict" ? "File already exists. Nothing replaced. Choose another folder." :
                                reason == "stale" ? "Destination or report changed. Review again. Nothing saved." :
                                reason == "unsupported" ? "Private file creation unsupported here. Choose another folder." :
                                reason == "storage_blocked" ? "Could not write the private file. Check free space and permissions." :
                                "Cannot verify the report or folder. Check the path and permissions. Nothing saved.");
            }
        }, bytes);
    }

    const QByteArray bytes;
    QString approval, destination;
    QLabel *status = new QLabel;
    QLineEdit *folder = new QLineEdit;
    QPushButton *browse = new QPushButton("Browse…"), *review = new QPushButton("Review destination"),
                *save = new QPushButton("Save new file"), *close = new QPushButton("Cancel");
};

class Health final : public QDialog {
public:
    Health(QWidget *parent, const QJsonObject &instance) : QDialog(parent), instance(instance)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("healthDialog");
        setWindowTitle("Settings · Data health");
        resize(770, 580);
        auto *box = new QVBoxLayout(this);
        auto *tabs = new QTabWidget;
        tabs->setObjectName("healthPages");
        auto *summary = new QWidget;
        auto *facts = new QVBoxLayout(summary);
        auto section = [facts](const QString &title, QLabel *label, const QString &id) {
            auto *heading = new QLabel(title);
            auto font = heading->font();
            font.setBold(true);
            heading->setFont(font);
            facts->addWidget(heading);
            label->setObjectName(id);
            label->setTextFormat(Qt::PlainText);
            label->setWordWrap(true);
            label->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
            facts->addWidget(label);
            facts->addSpacing(8);
        };
        section("Live keeper", live, "healthLive");
        section("Saved layout", saved, "healthSaved");
        section("Private storage and operation journal", admission, "healthAdmission");
        section("Storage and privacy", new QLabel(
            "The checkpoint keeps layout and task references, not terminal contents, process memory or file backups. "
            "The private catalog retains project paths and operation records. Live history stays on this keeper. "
            "Save text separately from the tab menu. Opening Saved text may ask to unlock your keyring."), "healthPrivacy");
        auto *focus = new QPushButton("Review recovery focus…");
        focus->setObjectName("reviewRecoveryFocus");
        focus->setAutoDefault(false);
        auto *privateActions = new QHBoxLayout;
        privateActions->addWidget(focus);
        auto *output = new QPushButton("Saved text…");
        output->setObjectName("manageSavedOutput");
        output->setAutoDefault(false);
        privateActions->addWidget(output);
        privateActions->addStretch();
        facts->addLayout(privateActions);
        connect(output, &QPushButton::clicked, this, [this] { manageSavedOutput(this); });
        connect(focus, &QPushButton::clicked, this, [this] { reviewRecoveryFocus(this); });
        facts->addStretch();
        tabs->addTab(summary, "Data health");
        auto *report = new QWidget;
        auto *review = new QVBoxLayout(report);
        auto *notice = new QLabel("Review before copying or saving. Includes versions, aggregate counts, capacity and fault categories. "
                                  "No names, addresses, paths, timestamps, command lines or terminal text. "
                                  "Copying puts exactly this JSON on the system clipboard. Nothing is sent to support.");
        notice->setWordWrap(true);
        review->addWidget(notice);
        preview->setObjectName("healthReport");
        preview->setAccessibleName("Redacted diagnostics");
        preview->setReadOnly(true);
        preview->setTabChangesFocus(true);
        preview->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
        review->addWidget(preview, 1);
        copy->setObjectName("healthCopy");
        copy->setAutoDefault(false);
        save->setObjectName("healthSave");
        save->setAutoDefault(false);
        auto *exports = new QHBoxLayout;
        exports->addStretch();
        exports->addWidget(copy);
        exports->addWidget(save);
        review->addLayout(exports);
        connect(save, &QPushButton::clicked, this, [this] { new SupportExport(this, preview->toPlainText()); });
        tabs->addTab(report, "Redacted diagnostics");
        auto *disk = new QWidget;
        auto *usage = new QVBoxLayout(disk);
        auto *scope = new QLabel("Private files on this machine · Not included in redacted diagnostics. "
                                 "Measure reads file metadata, not contents. No files are changed or removed.");
        scope->setWordWrap(true);
        usage->addWidget(scope);
        measure->setObjectName("healthMeasure");
        measure->setAutoDefault(false);
        usage->addWidget(measure, 0, Qt::AlignLeft);
        sizes->setObjectName("healthDisk");
        sizes->setTextFormat(Qt::PlainText);
        sizes->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        sizes->setWordWrap(true);
        usage->addWidget(sizes);
        auto *limits = new QLabel("Allocated space is the estimate reported by the filesystem. It can differ from file lengths "
                                  "for sparse, compressed or shared data. Files can change during measurement.\n\n"
                                  "Excludes directory overhead, desktop preferences, reminders, saved text, project files and terminal memory. "
                                  "These totals do not establish available space, a quota, backup status or data integrity.");
        limits->setWordWrap(true);
        usage->addWidget(limits);
        usage->addStretch();
        tabs->addTab(disk, "Disk use");
        connect(measure, &QPushButton::clicked, this, &Health::measureDisk);
        auto *memory = new QWidget;
        auto *cacheLayout = new QVBoxLayout(memory);
        auto *about = new QLabel("Shared across this keeper’s open, parked and temporary terminals. "
                                 "Taking a sample does not read terminal text or extend cache lifetime.");
        about->setWordWrap(true);
        cacheLayout->addWidget(about);
        sample->setObjectName("healthSample");
        sample->setAutoDefault(false);
        auto *compare = new QPushButton("Compare task resources…");
        compare->setObjectName("healthResources");
        compare->setAutoDefault(false);
        connect(compare, &QPushButton::clicked, this, [this] { showResourceOverview(this, this->instance); });
        auto *tools = new QHBoxLayout;
        tools->addWidget(sample);
        tools->addWidget(compare);
        tools->addStretch();
        cacheLayout->addLayout(tools);
        cache->setObjectName("healthCache");
        cache->setTextFormat(Qt::PlainText);
        cache->setWordWrap(true);
        cache->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        cacheLayout->addWidget(cache);
        auto *boundary = new QLabel("A bypass means the keeper returned a frame without keeping it for the next update. "
                                    "The next update may need a full repaint. No history or input is discarded.\n\n"
                                    "Counts only row and image packets kept for reuse. Excludes the parser, scrollback, packets in transit, "
                                    "viewer memory and program memory. Compare tasks for a separate process sample. "
                                    "Temporary shells have no task entry.");
        boundary->setWordWrap(true);
        cacheLayout->addWidget(boundary);
        cacheLayout->addStretch();
        tabs->addTab(memory, "Viewport cache");
        connect(sample, &QPushButton::clicked, this, &Health::measureCache);
        box->addWidget(tabs, 1);
        auto *actions = new QHBoxLayout;
        status->setObjectName("healthStatus");
        status->setWordWrap(true);
        actions->addWidget(status, 1);
        refresh->setObjectName("healthRefresh");
        refresh->setAutoDefault(false);
        actions->addWidget(refresh);
        auto *close = new QPushButton("Close");
        actions->addWidget(close);
        box->addLayout(actions);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(refresh, &QPushButton::clicked, this, &Health::read);
        connect(copy, &QPushButton::clicked, this, [this] {
            QApplication::clipboard()->setText(preview->toPlainText());
            status->setText("Redacted report copied · No issue submitted.");
        });
        open();
        read();
    }

private:
    void measureCache()
    {
        sample->setEnabled(false);
        refresh->setEnabled(false);
        measure->setEnabled(false);
        cache->setText("Checking keeper cache…");
        fetch(this, {"cache", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
              [this](const QJsonObject &data) {
            refresh->setEnabled(true);
            measure->setEnabled(diskAvailable);
            const auto used = data["encodedBytes"].toInt(-1);
            const auto limit = data["budgetBytes"].toInt();
            const auto idle = data["coldAfterMs"].toInt();
            bool ok;
            const auto bypass = data["bypasses"].toString().toULongLong(&ok);
            if (used < 0 || limit <= 0 || used > limit || idle <= 0 || !ok) {
                cache->setText(data["refused"] == "stale" ? "Keeper changed. Reopen the desk before measuring." :
                               "Cache unknown · This keeper may not support cache measurements. Refresh to check again.");
                return;
            }
            cache->setText(QString("Encoded rows and images: %1 of %2 bytes\nIdle eviction after %3 ms without a viewport read\n"
                                   "Cache bypasses since keeper start: %4")
                .arg(locale().toString(used), locale().toString(limit), locale().toString(idle), locale().toString(bypass)));
            sample->setEnabled(true);
        });
    }

    void measureDisk()
    {
        measure->setEnabled(false);
        refresh->setEnabled(false);
        sample->setEnabled(false);
        sizes->setText("Measuring private storage…");
        fetch(this, {"footprint", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
              [this](const QJsonObject &data) {
            refresh->setEnabled(true);
            sample->setEnabled(data["refused"] != "stale");
            const auto footprint = data["footprint"].toObject();
            QStringList totals;
            for (const auto &name : {"catalog", "layouts"}) {
                const auto group = footprint[name].toObject();
                bool lengthOk, allocatedOk;
                const auto length = group["logicalBytes"].toString().toULongLong(&lengthOk);
                const auto allocated = group["allocatedBytes"].toString().toULongLong(&allocatedOk);
                if (!lengthOk || !allocatedOk || group["files"].toInt(-1) < 0) {
                    diskAvailable = false;
                    sizes->setText(data["refused"] == "stale" ? "Keeper changed. Reopen the desk before measuring." :
                                   "Disk use unknown · Measurement unavailable or incomplete. Refresh Data health before trying again.");
                    return;
                }
                totals << QString("%1 · Files: %2\n%3 bytes allocated · %4 bytes in file lengths")
                              .arg(QLatin1String(name) == "catalog" ? "Private catalog" : "Layout checkpoints")
                              .arg(group["files"].toInt()).arg(locale().toString(allocated), locale().toString(length));
            }
            sizes->setText(totals.join("\n\n"));
            measure->setEnabled(true);
        });
    }

    void read()
    {
        measure->setEnabled(false);
        diskAvailable = false;
        sample->setEnabled(false);
        cache->setText("Cache unknown · Check Data health first.");
        sizes->setText("Disk use unknown · Check Data health first.");
        live->clear();
        saved->clear();
        admission->clear();
        preview->clear();
        refresh->setEnabled(false);
        copy->setEnabled(false);
        save->setEnabled(false);
        status->setText("Comparing local keeper and saved layout…");
        fetch(this, {"health", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
              [this](const QJsonObject &data) {
            refresh->setEnabled(true);
            const auto d = data["diagnostics"].toObject();
            if (data["instance"] != instance || d["schema"].toInt() != 1 || !d["live"].isObject()) {
                status->setText(data["refused"] == "stale" ? "Keeper changed. Reopen the desk before comparing." :
                                "Could not verify this keeper and node. No saved or live state inferred.");
                return;
            }
            live->setText("Revision " + data["revision"].toString() + " · " + counts(d["live"].toObject()) +
                          QString("\nPrograms: %1 · Leader exits: %2 · Output drained: %3 · Temporary shells: %4")
                              .arg(d["programs"].toInt()).arg(d["exited"].toInt()).arg(d["drained"].toInt())
                              .arg(d["temporary"].isDouble() ? QString::number(d["temporary"].toInt()) : "Unknown"));
            auto checkpoint = comparison(d["checkpoint"].toString());
            if (d["saved"].isObject()) {
                checkpoint += "\n" + savedThrough({{"savedUnixMs", data["savedUnixMs"]}, {"fallback", d["fallback"]}})
                              + " · Generation " + data["serial"].toString() + "\nRevision " + data["savedRevision"].toString()
                              + " · " + counts(d["saved"].toObject());
            }
            saved->setText(checkpoint);
            const auto journal = d["journal"].toObject();
            QString storage;
            if (d["storageFault"].isString()) {
                storage = "Storage blocked: " + d["storageFault"].toString() + ". Preserve private state. Repair storage and "
                          "restart only gentrix-node, not the keeper. Journal capacity unknown.";
            } else if (journal.isEmpty()) {
                storage = "Journal unavailable · Capacity unknown. Refresh to check again.";
            } else {
                storage = journal["ordinaryRemaining"].toInt() ? "No storage fault reported." :
                          "No ordinary operation slots left. Existing jobs and receipt lookups remain available.";
                storage += QString("\nRemaining slots overlap · Ordinary: %1 · End: %2 · Recover: %3")
                               .arg(journal["ordinaryRemaining"].toInt()).arg(journal["endRemaining"].toInt())
                               .arg(journal["recoverRemaining"].toInt());
                storage += d["pending"].isDouble() ? QString("\nPending receipts: %1 · Inspect in Operations before retrying.").arg(d["pending"].toInt())
                                                   : "\nPending receipt count unknown.";
            }
            if (journal.isEmpty() || journal["ordinaryRemaining"].toInt() == 0)
                storage += d["emergencyStop"].toBool() ? "\nActivity → Emergency stop requires review and has no durable receipt."
                                                       : "\nThis keeper does not support emergency stop.";
            admission->setText(storage);
            cache->setText("Not measured · Take a sample to check the current cache budget.");
            sample->setEnabled(true);
            diskAvailable = d["storageFault"].isNull();
            if (diskAvailable) {
                sizes->setText("Not measured · Use Measure disk use to take a new sample.");
                measure->setEnabled(true);
            }
            preview->setPlainText(QString::fromUtf8(QJsonDocument(d).toJson(QJsonDocument::Indented)));
            copy->setEnabled(true);
            save->setEnabled(true);
            status->setText("Separate read-only observations · Refresh to check for changes.");
        });
    }

    const QJsonObject instance;
    QLabel *live = new QLabel, *saved = new QLabel, *admission = new QLabel, *status = new QLabel;
    QPlainTextEdit *preview = new QPlainTextEdit;
    QLabel *sizes = new QLabel, *cache = new QLabel;
    bool diskAvailable = false;
    QPushButton *sample = new QPushButton("Sample viewport cache");
    QPushButton *measure = new QPushButton("Measure disk use");
    QPushButton *save = new QPushButton("Save locally…");
    QPushButton *copy = new QPushButton("Copy reviewed JSON"), *refresh = new QPushButton("Refresh");
};
} // namespace

void inspectHealth(QWidget *parent, const QJsonObject &instance)
{
    new Health(parent, instance);
}
