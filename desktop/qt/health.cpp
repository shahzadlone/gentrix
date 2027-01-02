#include "health.h"
#include "announce.h"
#include "confirm_choice.h"
#include "fetch.h"
#include "filtered_tree.h"
#include "tree_place.h"
#include "gentrix.h"
#include "list_activation.h"
#include "omp_history.h"
#include "private_copy.h"
#include "recovery.h"
#include "resource_overview.h"
#include "restart_impact.h"
#include "saved_output.h"

#include <QApplication>
#include <QClipboard>
#include <QComboBox>
#include <QJsonArray>
#include <QDialog>
#include <QFileDialog>
#include "local_field.h"
#include <QFontDatabase>
#include <QHeaderView>
#include <QTreeWidget>
#include <QLabel>
#include <QLocale>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QShortcut>
#include <QTabWidget>
#include <QVBoxLayout>
#include <utility>

namespace {
QString counts(const QJsonObject &layout)
{
    return QString("Spaces: %1 · Tabs: %2 · Parked: %3 · Ended: %4 · Removed panes: %5")
        .arg(layout["spaces"].toInt()).arg(layout["tabs"].toInt()).arg(layout["parked"].toInt())
        .arg(layout["ended"].toInt()).arg(layout["removed"].toInt());
}

QString lossCounts(const QJsonObject &losses)
{
    if (losses.isEmpty()) return "\nTerminal owner losses: unknown";
    const int total = losses["total"].toInt();
    QString text = QString("\nRecorded terminal owner losses: %1").arg(total);
    if (total)
        text += QString(" · Exit unknown: %1 · Drain unknown: %2")
                    .arg(losses["withoutExit"].toInt()).arg(losses["withoutDrain"].toInt());
    return text;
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

void investigateFile(QWidget *parent);

QString capacityText(const QJsonObject &fs, const QString &name, const QLocale &locale)
{
    const auto count = [&](const char *key) {
        bool ok;
        const auto n = fs[key].toString().toULongLong(&ok);
        return ok ? locale.toString(n) : QString("unknown");
    };
    return QString("%1 · %2\nAvailable bytes: %3 · Free inodes: %4")
        .arg(name, fs["readOnly"].toBool() ? "Read-only mount" : "Not mounted read-only",
             count("availableBytes"), count("availableInodes"));
}

QString textStorage(const QJsonObject &data)
{
    const auto state = data["state"].toString();
    if (state == "absent") return "Directory not found. No saved text storage created.";
    if (state == "empty") return "Directory empty. No key created.";
    if (state == "busy") return "Collection busy. Check again after the other operation finishes.";
    if (state == "missing_header") return "Header missing from a nonempty collection. Preserve the directory; no slots checked.";
    if (state == "unreadable_header") return "Header unreadable or unsupported. Preserve the directory; no slots checked.";
    if (state == "unverified_header") return "Header could not be verified with this key. Preserve the directory and original keyring. No slots checked.";
    if (state == "keyring_unavailable") return "Keyring service unavailable. Check your login session and Secret Service. No slots checked.";
    if (state == "key_unavailable") return "Original key unavailable. Check the login keyring and permissions. No slots checked.";
    const QString unknown = "Storage unavailable or changed. Keep the files and check again.";
    if (state != "checked" && state != "partial") return unknown;
    const auto records = data["slots"].toObject();
    if (records.isEmpty()) return unknown;
    int saved = 0, empty = 0;
    QStringList missing, unreadable, unverified;
    for (auto it = records.begin(); it != records.end(); ++it) {
        if (it.value() == "saved") ++saved;
        else if (it.value() == "empty") ++empty;
        else if (it.value() == "missing") missing.append(it.key());
        else if (it.value() == "unreadable") unreadable.append(it.key());
        else if (it.value() == "unverified") unverified.append(it.key());
        else return unknown;
    }
    QStringList lines{QString("%1 saved · %2 verified empty").arg(saved).arg(empty)};
    if (!missing.isEmpty()) lines << "Missing: " + missing.join(", ");
    if (!unreadable.isEmpty()) lines << "Unreadable or unsupported: " + unreadable.join(", ");
    if (!unverified.isEmpty()) lines << "Could not verify: " + unverified.join(", ");
    lines << (state == "partial" ? "Preserve the collection. Open Saved text to read or export intact snapshots. Changes are blocked." :
                                   "All slots readable now. This does not verify a backup or guarantee a write.");
    return lines.join('\n');
}

class DeviceData final : public QDialog {
public:
    explicit DeviceData(QWidget *parent) : QDialog(parent)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setWindowTitle("Device data · Local only");
        setObjectName("deviceRecords");
        resize(780, 620);
        auto *box = new QVBoxLayout(this);
        auto *about = new QLabel("Published device records only. Checking sizes does not read their contents, unlock the keyring or start a desk. Not included in redacted diagnostics.");
        about->setWordWrap(true);
        box->addWidget(about);
        rows->setObjectName("deviceRows");
        rows->setAccessibleName("Private record sizes and per-file limits in bytes");
        rows->setRootIsDecorated(false);
        rows->setHeaderLabels({"Record", "Last size check", "File bytes", "Allocated bytes", "Limit in bytes"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        rows->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        box->addWidget(rows, 1);
        auto *limits = new QLabel("Limits apply to file length, including encryption or checksums, not allocated space. Size does not establish readability. Preserve unavailable or oversized files.");
        limits->setWordWrap(true);
        box->addWidget(limits);
        auto *textActions = new QHBoxLayout;
        auto *privacy = new QLabel("Saved text and OMP references may prompt for keyring access. Check text storage shows slot status only.");
        privacy->setWordWrap(true);
        textActions->addWidget(privacy, 1);
        verify->setObjectName("deviceTextCheck");
        verify->setAutoDefault(false);
        activation.bind(verify, [this] { check(true); });
        textActions->addWidget(verify);
        saved->setObjectName("manageSavedOutput");
        saved->setAutoDefault(false);
        activation.bind(saved, [this] {
            room->hide();
            room->clear();
            manageSavedOutput(this);
        });
        textActions->addWidget(saved);
        auto *omp = new QPushButton("OMP references…");
        omp->setObjectName("deviceOmp");
        omp->setAutoDefault(false);
        omp->setToolTip("Read private task IDs, session paths and branch details. No history file is opened by listing references.");
        omp->setAccessibleDescription(omp->toolTip());
        activation.bind(omp, [this] { manageOmpReferences(this); });
        textActions->addWidget(omp);
        box->addLayout(textActions);
        room->setTextFormat(Qt::PlainText);
        room->setObjectName("deviceRoom");
        room->setWordWrap(true);
        room->hide();
        box->addWidget(room);
        auto *bar = new QHBoxLayout;
        refresh->setObjectName("refreshDevice");
        refresh->setAutoDefault(false);
        refresh->setToolTip("Check device files again · F5");
        connect(refresh, &QPushButton::clicked, this, [this] { read(); });
        auto *reload = new QShortcut(QKeySequence(Qt::Key_F5), this, refresh, &QPushButton::click);
        reload->setAutoRepeat(false);
        bar->addWidget(refresh);
        capacity->setObjectName("deviceCapacity");
        capacity->setAutoDefault(false);
        activation.bind(capacity, [this] { check(false); });
        bar->addWidget(capacity);
        auto *report = new QPushButton("Check saved diagnostics…");
        report->setObjectName("savedDiagnostics");
        report->setAutoDefault(false);
        activation.bind(report, [this] { investigateFile(this); });
        bar->addWidget(report);
        bar->addStretch();
        auto *close = new QPushButton("Close");
        close->setDefault(true);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        bar->addWidget(close);
        box->addLayout(bar);
        open();
        rows->setFocus();
        read();
    }
private:
    void checking(bool busy)
    {
        refresh->setEnabled(!busy);
        capacity->setEnabled(!busy);
        verify->setEnabled(!busy);
    }

    void check(bool text)
    {
        if (capacity->hasFocus() || verify->hasFocus()) rows->setFocus();
        checking(true);
        saved->setEnabled(!text);
        room->setText(text ? "Checking encrypted slots…" : "Checking device filesystems…");
        room->show();
        const auto command = text ? QStringList{"archive", "status"} : QStringList{"footprint", "--device", "--capacity"};
        fetch(this, command, [this, text](const QJsonObject &data) {
            checking(false);
            saved->setEnabled(true);
            if (text) {
                room->setText("Saved text · " + textStorage(data) + "\nFile sizes above are separate. Press F5 to refresh them.");
                if (isActiveWindow() && QApplication::activeModalWidget() == this) announce(room, room->text());
                return;
            }
            QStringList lines;
            for (const auto &key : {"desktop", "savedText"}) {
                const auto area = data[key].toObject();
                const auto name = QString(QLatin1String(key) == "desktop" ? "Desktop records" : "Encrypted text");
                if (area["state"] == "capacity" && area["readOnly"].isBool())
                    lines << capacityText(area, name, locale());
                else lines << name + (area["state"] == "absent" ? " · Directory not found" : " · Available space unknown");
            }
            lines << "The directories may share space. Do not add the readings. Free space is not a write guarantee.";
            room->setText(lines.join('\n'));
            if (isActiveWindow() && QApplication::activeModalWidget() == this) announce(room, room->text());
        });
    }

    void read()
    {
        activation.cancel();
        room->hide();
        room->clear();
        checking(true);
        const auto previous = rows->currentItem() ? rows->currentItem()->text(0) : QString();
        rows->clear();
        new QTreeWidgetItem(rows, {"Checking…"});
        fetch(this, {"footprint", "--device"}, [this, previous](const QJsonObject &data) {
            rows->clear();
            QTreeWidgetItem *selected = nullptr;
            const auto display = [](const QString &state) {
                if (state == "absent") return "Not found";
                if (state == "busy") return "Busy · Refresh";
                return "Unavailable";
            };
            for (const auto &key : {"desktop", "savedText"}) {
                const QString title = QLatin1String(key) == "desktop" ? "Desktop records" : "Encrypted text";
                const auto area = data[key].toObject();
                const auto records = area["records"].toArray();
                const auto state = area["state"].toString();
                auto *heading = new QTreeWidgetItem(rows, {title, state == "measured" && !records.isEmpty() ? "" : display(state)});
                auto font = heading->font(0);
                font.setBold(true);
                heading->setFont(0, font);
                if (title == previous) selected = heading;
                if (state != "measured") continue;
                for (const auto &value : records) {
                    const auto record = value.toObject();
                    const auto name = record["name"].toString();
                    const auto bytes = [this, &record](const char *key) {
                        bool ok;
                        const auto n = record[key].toString().toULongLong(&ok);
                        return ok ? locale().toString(n) : QString("—");
                    };
                    const auto observed = record["state"].toString();
                    auto *item = new QTreeWidgetItem(rows, {name,
                        observed != "measured" ? display(observed) : record["overLimit"].toBool() ? "Over limit" : "Measured",
                        bytes("logicalBytes"), bytes("allocatedBytes"), bytes("limitBytes")});
                    for (int i = 2; i < 5; ++i) item->setTextAlignment(i, Qt::AlignRight | Qt::AlignVCenter);
                    if (name == previous) selected = item;
                }
            }
            rows->setCurrentItem(selected ? selected : rows->topLevelItem(0));
            checking(false);
        });
    }
    QLabel *room = new QLabel;
    QPushButton *capacity = new QPushButton("Check available space");
    QPushButton *verify = new QPushButton("Check text storage");
    QPushButton *saved = new QPushButton("Saved text…");
    ButtonActivation activation{this};
    QTreeWidget *rows = new QTreeWidget;
    QPushButton *refresh = new QPushButton("Refresh");
};

class Investigation final : public QDialog {
public:
    Investigation(QWidget *parent, const QByteArray &report) : QDialog(parent)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("healthInvestigation");
        const bool saved = report.isEmpty();
        setWindowTitle(saved ? "Check saved diagnostics · Offline" : "Investigate locally · Redacted diagnostics");
        resize(650, saved ? 485 : 410);
        auto *box = new QVBoxLayout(this);
        auto *intro = new QLabel(saved ? "Choose a private redacted report you trust. Findings describe only the checked copy, not current conditions. No desk is started and nothing is sent." :
            "One frozen report. Nothing else is read or sent. Close and refresh Data health for a new observation.");
        intro->setWordWrap(true);
        box->addWidget(intro);
        if (saved) {
            auto *source = new QHBoxLayout;
            path = new QLineEdit;
            path->setObjectName("diagnosticFile");
            path->setAccessibleName("Saved redacted report");
            path->setPlaceholderText("Absolute path to gentrix-diagnostics.json");
            path->setInputMethodHints(Qt::ImhSensitiveData | Qt::ImhNoPredictiveText);
            source->addWidget(path, 1);
            auto *browse = new QPushButton("Browse…");
            browse->setAutoDefault(false);
            source->addWidget(browse);
            connect(browse, &QPushButton::clicked, this, [this] {
                auto *picker = new QFileDialog(this, "Choose saved diagnostics", QDir::homePath());
                picker->setAttribute(Qt::WA_DeleteOnClose);
                picker->setFileMode(QFileDialog::ExistingFile);
                picker->setSupportedSchemes({"file"});
                picker->setOption(QFileDialog::ReadOnly);
                picker->setOption(QFileDialog::DontResolveSymlinks);
                connect(picker, &QFileDialog::fileSelected, path, &QLineEdit::setText);
                picker->open();
            });
            check = new QPushButton("Check file");
            check->setObjectName("checkDiagnostics");
            check->setAutoDefault(false);
            source->addWidget(check);
            box->addLayout(source);
            connect(path, &QLineEdit::textChanged, this, &Investigation::invalidate);
            connect(path, &QLineEdit::returnPressed, check, &QPushButton::click);
            activation.bind(check, [this] { investigate({}); });
        }
        findings->setObjectName("healthFindings");
        findings->setAccessibleName("Finding from this report");
        findings->setEnabled(false);
        box->addWidget(findings);
        detail->setObjectName("healthFinding");
        detail->setAccessibleName("Evidence and local checks");
        detail->setTabChangesFocus(true);
        detail->setReadOnly(true);
        box->addWidget(detail, 1);
        result->setWordWrap(true);
        result->setObjectName("issueStatus");
        box->addWidget(result);
        auto *bar = new QHBoxLayout;
        auto *close = new QPushButton("Close");
        close->setAutoDefault(false);
        close->setDefault(!saved);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        preview->setAutoDefault(false);
        preview->setObjectName("healthIssue");
        preview->setEnabled(false);
        bar->addStretch();
        bar->addWidget(preview);
        bar->addWidget(close);
        box->addLayout(bar);
        connect(findings, &QComboBox::currentIndexChanged, this, [this] {
            activation.cancel();
            ++selection;
            if (findings->currentIndex() < 0) return;
            const auto finding = findings->currentData().toJsonObject();
            detail->setPlainText("Observed\n" + finding["evidence"].toString() + "\n\nWhat to check\n" + finding["check"].toString());
            preview->setEnabled(!finding["issue"].toString().isEmpty());
            result->setText("Preview includes only this finding’s category and versions. Copying uses the system clipboard, which may keep a history. No issue will be submitted.");
        });
        activation.bind(preview, [this] {
            const auto text = findings->currentData().toJsonObject()["issue"].toString();
            confirmChoice(this, "issueDraft", "Review issue text · Nothing will be sent", text, "Copy reviewed text",
                          [this, issued = selection, text] {
                if (issued != selection) return;
                QApplication::clipboard()->setText(text);
                result->setText("Reviewed text copied to the system clipboard. No issue submitted.");
            });
        });
        open();
        if (saved) {
            invalidate();
            path->setFocus();
        } else {
            close->setFocus();
            investigate(report);
        }
    }
private:
    void invalidate()
    {
        activation.cancel();
        delete std::exchange(request, nullptr);
        findings->clear();
        findings->setEnabled(false);
        preview->setEnabled(false);
        result->clear();
        detail->setPlainText("Use an owner-only file up to 16 KiB from the same client and protocol version. Choose Check file to read it.");
        check->setEnabled(QDir::isAbsolutePath(path->text()) && !path->text().contains(QChar::Null));
    }

    void investigate(const QByteArray &report)
    {
        QStringList args{"diagnostics", "investigate"};
        if (path) {
            invalidate();
            check->setEnabled(false);
            args << "--file" << path->text();
        }
        detail->setPlainText("Checking the redacted report…");
        request = new QObject(this);
        fetch(request, args, [this](const QJsonObject &data) {
            std::exchange(request, nullptr)->deleteLater();
            if (check) check->setEnabled(true);
            if (!data["findings"].isArray()) {
                const auto why = data["refused"].toString();
                detail->setPlainText(!path ? "Could not verify the redacted report. No findings inferred. Close and refresh Data health." :
                    why == "denied" ? "Cannot read this copy. Use an owner-only regular file you own, not a link." :
                    why == "exhausted" ? "File exceeds 16 KiB. Choose a redacted report." :
                    why == "stale" ? "File changed during the read. Check the original copy again." :
                    "Could not verify a redacted report from this version. No findings inferred.");
                return;
            }
            const auto list = data["findings"].toArray();
            if (list.isEmpty()) {
                detail->setPlainText("No findings in this report. This does not verify program success, available disk space or backups.");
                return;
            }
            for (const auto &item : list) {
                const auto finding = item.toObject();
                findings->addItem(finding["title"].toString(), finding);
            }
            findings->setEnabled(true);
        }, report);
    }
    QObject *request = nullptr;
    QLineEdit *path = nullptr;
    QPushButton *check = nullptr;
    ButtonActivation activation{this};
    quint64 selection = 0;
    QComboBox *findings = new QComboBox;
    QPlainTextEdit *detail = new QPlainTextEdit;
    QLabel *result = new QLabel;
    QPushButton *preview = new QPushButton("Preview issue…");
};

void investigateFile(QWidget *parent)
{
    new Investigation(parent, {});
}

QString serviceReport(const QJsonObject &data, const QJsonObject &report)
{
    const auto service = [&](const QString &key) {
        const auto version = report[key + "Version"].toString();
        const auto seconds = data[key + "UptimeSeconds"].toString();
        if (version.isEmpty() || seconds.isEmpty()) return QString("Not reported");
        return version + " · Uptime: " + seconds + " s";
    };
    const auto client = report["clientVersion"].toString();
    QStringList lines{
        "Command client: " + client,
        "Node: " + service("node"),
        "Keeper: " + service("keeper"),
        QString("Transport: %1 · Negotiated protocol: %2")
            .arg(data["transport"] == "local_unix" ? "Local Unix socket" : "Not reported")
            .arg(report["protocol"].toInt())
    };
    if (report["nodeVersion"].toString(client) != client || report["keeperVersion"].toString(client) != client ||
        QString::fromLatin1(gx_desktop_version()) != client)
        lines << "\nDifferent Gentrix versions reported. This alone does not mean a failure.";
    if (!report.contains("keeperVersion"))
        lines << "\nSome versions are unknown. Older services may not provide a report.";
    return lines.join('\n');
}

QString journalSlots(const QJsonObject &journal)
{
    const int ordinary = journal["ordinaryRemaining"].toInt(-1);
    const int end = journal["endRemaining"].toInt(-1);
    const int recover = journal["recoverRemaining"].toInt(-1);
    if (ordinary < 0 || end < ordinary || recover < end || recover > journal["capacity"].toInt(-1))
        return "Journal capacity unknown.";
    return QString("Remaining slots overlap · Ordinary: %1 · End: %2 · Recover: %3").arg(ordinary).arg(end).arg(recover);
}

class KeeperLimits final : public QDialog {
public:
    KeeperLimits(QWidget *parent, const QJsonObject &owner) : QDialog(parent), instance(owner)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setWindowTitle("Keeper limits · Local");
        setObjectName("keeperLimits");
        resize(710, 465);
        auto *box = new QVBoxLayout(this);
        status->setObjectName("limitsStatus");
        status->setWordWrap(true);
        status->setTextFormat(Qt::PlainText);
        box->addWidget(status);
        rows->setObjectName("limitsRows");
        rows->setAccessibleName("Keeper slots, including pending allocations");
        rows->setRootIsDecorated(false);
        rows->setHeaderLabels({"Pool", "Used", "Limit", "Remaining"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        rows->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        box->addWidget(rows, 1);
        counts->setObjectName("limitsCounts");
        counts->setWordWrap(true);
        box->addWidget(counts);
        auto *about = new QLabel(
            "Each new tab or split needs a pane slot. Temporary shells also use this pool. Finished tasks, removed panes and parked tabs keep their slots. Closing a window does not free them.\n\n"
            "Operation slots retain decisions, including refusals. These readings do not reserve slots or explain a past refusal. "
            "Reuse existing work and check Operations before retrying. Review Restart impact before replacing a keeper.");
        about->setWordWrap(true);
        box->addWidget(about);
        journal->setObjectName("limitsJournal");
        journal->setWordWrap(true);
        box->addWidget(journal);
        auto *buttons = new QHBoxLayout;
        refresh->setObjectName("limitsRefresh");
        refresh->setAutoDefault(false);
        refresh->setToolTip("Check this keeper again · F5");
        buttons->addWidget(refresh);
        check->setObjectName("limitsCheckJournal");
        check->setAutoDefault(false);
        check->setToolTip("Read the node’s separate journal reserves without reserving a slot");
        buttons->addWidget(check);
        connect(check, &QPushButton::clicked, this, [this] {
            check->setEnabled(false);
            refresh->setEnabled(false);
            journal->setText("Checking the durable operation journal…");
            fetch(this, {"journal", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
                  [this](const QJsonObject &data) {
                refresh->setEnabled(true);
                if (data["refused"] == "stale") {
                    changedKeeper();
                    return;
                }
                check->setEnabled(true);
                journal->setText("Separate journal check · " + journalSlots(data["journal"].toObject()));
                announce(journal, journal->text());
            });
        });
        buttons->addStretch();
        auto *close = new QPushButton("Close");
        close->setAutoDefault(false);
        buttons->addWidget(close);
        box->addLayout(buttons);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(refresh, &QPushButton::clicked, this, &KeeperLimits::read);
        auto *reload = new QShortcut(QKeySequence(Qt::Key_F5), this, refresh, &QPushButton::click);
        reload->setAutoRepeat(false);
        open();
        rows->setFocus();
        read();
    }

private:
    void changedKeeper()
    {
        rows->clear();
        counts->clear();
        check->setEnabled(false);
        journal->clear();
        status->setText("Keeper changed. Reopen the desk before checking limits.");
        announce(status, status->text());
    }

    void read()
    {
        refresh->setEnabled(false);
        check->setEnabled(false);
        journal->setText("Durable journal · Not checked");
        status->setText(rows->topLevelItemCount() ? "Refreshing · Showing the previous sample…" : "Checking keeper limits…");
        fetch(this, {"health", "--limits", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
              [this](const QJsonObject &data) {
            refresh->setEnabled(true);
            if (data["refused"] == "stale") return changedKeeper();
            check->setEnabled(true);
            if (!showSample(data)) {
                rows->clear();
                counts->clear();
                const auto refused = data["refused"].toString();
                status->setText(refused == "unsupported" ? "Keeper limits not reported by these services." :
                                "Keeper limits unavailable. Remaining slots unknown.");
            }
            announce(status, status->text());
        });
    }

    bool showSample(const QJsonObject &data)
    {
        if (data["instance"] != instance || data["revision"].toString().isEmpty()) return false;
        for (const auto *key : {"tabs", "tasks", "removed", "launching", "temporaryLaunching"})
            if (data[key].toInt(-1) < 0) return false;
        QStringList full;
        int index = 0;
        const bool initial = !rows->topLevelItemCount();
        struct Pool { const char *key; const char *title; };
        for (const auto &pool : {Pool{"panes", "Panes · shared"}, Pool{"spaces", "Spaces · including Home"},
                                 Pool{"temporary", "Temporary shells"}, Pool{"operations", "Layout operations"},
                                 Pool{"temporaryOperations", "Temporary operations"}}) {
            const auto slotsUsed = data[pool.key].toObject();
            const int used = slotsUsed["used"].toInt(-1), limit = slotsUsed["limit"].toInt(-1);
            if (used < 0 || limit <= 0 || used > limit) return false;
            auto *row = initial ? new QTreeWidgetItem(rows, {pool.title}) : rows->topLevelItem(index);
            row->setText(1, QString::number(used));
            row->setText(2, QString::number(limit));
            row->setText(3, used == limit ? "Full" : QString::number(limit - used));
            if (used == limit) full << pool.title;
            ++index;
        }
        if (initial) rows->setCurrentItem(rows->topLevelItem(0));
        counts->setText(QString("Tabs: %1 · Task records: %2 (including %3 removed)\nPending launches · Layout: %4 · Temporary: %5")
                        .arg(data["tabs"].toInt()).arg(data["tasks"].toInt()).arg(data["removed"].toInt())
                        .arg(data["launching"].toInt()).arg(data["temporaryLaunching"].toInt()));
        status->setText("Layout revision " + data["revision"].toString() + " · " +
                        (full.isEmpty() ? QString("No sampled pool is full") : "Full: " + full.join(", ")));
        return true;
    }

    const QJsonObject instance;
    QLabel *status = new QLabel, *counts = new QLabel;
    QLabel *journal = new QLabel;
    QPushButton *check = new QPushButton("Check journal");
    QTreeWidget *rows = new QTreeWidget;
    QPushButton *refresh = new QPushButton("Refresh");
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
        investigate->setObjectName("healthInvestigate");
        investigate->setAutoDefault(false);
        exports->addWidget(investigate);
        activation.bind(investigate, [this] { new Investigation(this, preview->toPlainText().toUtf8()); });
        exports->addStretch();
        exports->addWidget(copy);
        exports->addWidget(save);
        review->addLayout(exports);
        activation.bind(save, [this] { saveDiagnostics(this, preview->toPlainText()); });
        tabs->addTab(report, "Redacted diagnostics");
        auto *disk = new QWidget;
        auto *usage = new QVBoxLayout(disk);
        auto *scope = new QLabel("Private files on this machine · Not included in redacted diagnostics. "
                                 "Measure reads file metadata, not contents. No files are changed or removed.");
        scope->setWordWrap(true);
        usage->addWidget(scope);
        measure->setObjectName("healthMeasure");
        measure->setAutoDefault(false);
        capacity->setObjectName("healthCapacity");
        capacity->setAutoDefault(false);
        auto *probes = new QHBoxLayout;
        probes->addWidget(measure);
        probes->addWidget(capacity);
        auto *device = new QPushButton("Device data…");
        device->setObjectName("deviceData");
        device->setAutoDefault(false);
        probes->addWidget(device);
        activation.bind(device, [this] { inspectDeviceData(this); });
        probes->addStretch();
        usage->addLayout(probes);
        sizes->setObjectName("healthDisk");
        sizes->setTextFormat(Qt::PlainText);
        sizes->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        sizes->setWordWrap(true);
        usage->addWidget(sizes);
        room->setObjectName("healthRoom");
        room->setTextFormat(Qt::PlainText);
        room->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        room->setWordWrap(true);
        usage->addWidget(room);
        auto *limits = new QLabel("Available space is shared with other files. Both stores may use the same space. Don’t add the readings. "
                                  "Free inodes are slots for new files. A reading does not check your quota or guarantee a write.\n\n"
                                  "Allocated bytes can differ from file lengths for sparse, compressed or shared data. File totals exclude directories, "
                                  "desktop preferences, reminders, saved text and project files. Both checks are point-in-time estimates, not backup checks.");
        limits->setWordWrap(true);
        usage->addWidget(limits);
        usage->addStretch();
        tabs->addTab(disk, "Disk use");
        connect(measure, &QPushButton::clicked, this, &Health::measureDisk);
        connect(capacity, &QPushButton::clicked, this, &Health::checkCapacity);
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
        auto *runtime = new QWidget;
        auto *stack = new QVBoxLayout(runtime);
        auto *renderer = new QLabel(QString("Desktop library: %1 · Qt renderer: %2")
            .arg(QString::fromLatin1(gx_desktop_version()), QString::fromLatin1(qVersion())));
        renderer->setObjectName("healthRenderer");
        services->setObjectName("healthComponents");
        for (auto *label : {renderer, services}) {
            label->setWordWrap(true);
            label->setTextFormat(Qt::PlainText);
            label->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
            stack->addWidget(label);
        }
        auto *explain = new QLabel("Uptime is service time, not task age. Matching versions do not guarantee identical builds. "
                                   "Do not restart a keeper just to match versions: that can interrupt jobs.\n\n"
                                   "Negotiation is not permission or a storage check. See Show operation for available methods. "
                                   "Capability gaps, uptime, transport and desktop details stay out of redacted diagnostics.");
        explain->setWordWrap(true);
        stack->addWidget(explain);
        auto *impact = new QPushButton("Restart impact…");
        impact->setObjectName("healthImpact");
        impact->setAutoDefault(false);
        impact->setAccessibleDescription("Inspect unfinished work across all spaces and temporary shells. Does not restart any service.");
        activation.bind(impact, [this] { showRestartImpact(this, this->instance); });
        auto *keeperLimits = new QPushButton("Keeper limits…");
        keeperLimits->setObjectName("healthLimits");
        keeperLimits->setAutoDefault(false);
        keeperLimits->setAccessibleDescription("Inspect pane, space, temporary shell and operation slots without reserving one.");
        activation.bind(keeperLimits, [this] { inspectKeeperLimits(this, this->instance); });
        auto *checks = new QHBoxLayout;
        checks->addWidget(impact);
        checks->addWidget(keeperLimits);
        checks->addStretch();
        stack->addLayout(checks);
        coverage->setObjectName("healthCoverage");
        coverage->setWordWrap(true);
        stack->addWidget(coverage);
        filter->setObjectName("healthGapFilter");
        filter->setPlaceholderText("Filter missing capabilities or effects");
        filter->setAccessibleName(filter->placeholderText());
        filter->setClearButtonEnabled(true);
        stack->addWidget(filter);
        gaps->setObjectName("healthGaps");
        gaps->setAccessibleName("Capabilities this client offered but did not negotiate");
        gaps->setRootIsDecorated(false);
        gaps->setHeaderLabel("Not negotiated");
        gaps->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        gaps->setUniformRowHeights(true);
        effect->setObjectName("healthGapEffect");
        effect->setAccessibleName("Selected capability and effect described by this client");
        effect->setReadOnly(true);
        effect->setTabChangesFocus(true);
        auto *detail = new QHBoxLayout;
        detail->addWidget(gaps, 2);
        detail->addWidget(effect, 3);
        stack->addLayout(detail, 1);
        connect(gaps, &QTreeWidget::currentItemChanged, this, [this](QTreeWidgetItem *row) {
            effect->setPlainText(row && !row->isHidden() ? row->text(0) + "\n\n" + row->data(0, Qt::AccessibleDescriptionRole).toString() : QString());
        });
        installListKeys(filter, gaps, {}, ListEntry::FirstIfEmpty);
        connect(filter, &QLineEdit::textChanged, this, [this] { filterGaps({}); });
        tabs->addTab(runtime, "Runtime");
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
        refresh->setToolTip("Compare the live keeper and the saved layout again · F5");
        auto *reload = new QShortcut(QKeySequence(Qt::Key_F5), this, refresh, &QPushButton::click);
        reload->setAutoRepeat(false);
        activation.bind(copy, [this] {
            QApplication::clipboard()->setText(preview->toPlainText());
            status->setText("Redacted report copied · No issue submitted.");
        });
        open();
        read();
    }

private:
    void sampling(bool busy)
    {
        sample->setEnabled(!busy);
        refresh->setEnabled(!busy);
        measure->setEnabled(!busy && diskAvailable);
        capacity->setEnabled(!busy);
    }

    void checkCapacity()
    {
        sampling(true);
        room->setText("Checking the storage filesystems…");
        fetch(this, {"footprint", "--capacity", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
              [this](const QJsonObject &data) {
            sampling(false);
            const auto result = data["capacity"].toObject();
            QStringList lines;
            for (const auto &name : {"catalog", "layouts"}) {
                const auto fs = result[name].toObject();
                if (!fs["readOnly"].isBool()) {
                    room->setText(data["refused"] == "stale" ? "Keeper changed. Reopen the desk before checking space." :
                        "Available space unknown · The node must support this check and verify both original directories.");
                    return;
                }
                lines << capacityText(fs, QLatin1String(name) == "catalog" ? "Catalog filesystem" : "Checkpoint filesystem", locale());
            }
            room->setText(lines.join("\n\n"));
        });
    }

    void measureCache()
    {
        sampling(true);
        cache->setText("Checking keeper cache…");
        fetch(this, {"cache", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
              [this](const QJsonObject &data) {
            sampling(false);
            const auto used = data["encodedBytes"].toInt(-1);
            const auto limit = data["budgetBytes"].toInt();
            const auto idle = data["coldAfterMs"].toInt();
            bool ok;
            const auto bypass = data["bypasses"].toString().toULongLong(&ok);
            if (used < 0 || limit <= 0 || used > limit || idle <= 0 || !ok) {
                sample->setEnabled(false);
                cache->setText(data["refused"] == "stale" ? "Keeper changed. Reopen the desk before measuring." :
                               "Cache unknown · This keeper may not support cache measurements. Refresh to check again.");
                return;
            }
            cache->setText(QString("Encoded rows and images: %1 of %2 bytes\nIdle eviction after %3 ms without a viewport read\n"
                                   "Cache bypasses since keeper start: %4")
                .arg(locale().toString(used), locale().toString(limit), locale().toString(idle), locale().toString(bypass)));
        });
    }

    void measureDisk()
    {
        sampling(true);
        sizes->setText("Measuring private storage…");
        fetch(this, {"footprint", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
              [this](const QJsonObject &data) {
            sampling(false);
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
                    measure->setEnabled(false);
                    sizes->setText(data["refused"] == "stale" ? "Keeper changed. Reopen the desk before measuring." :
                                   "Disk use unknown · Measurement unavailable or incomplete. Refresh Data health before trying again.");
                    return;
                }
                totals << QString("%1 · Files: %2\n%3 bytes allocated · %4 bytes in file lengths")
                              .arg(QLatin1String(name) == "catalog" ? "Private catalog" : "Layout checkpoints")
                              .arg(group["files"].toInt()).arg(locale().toString(allocated), locale().toString(length));
            }
            sizes->setText(totals.join("\n\n"));
        });
    }

    void filterGaps(const QString &previous)
    {
        if (negotiated < 0) return;
        const auto text = filter->text().trimmed();
        QTreeWidgetItem *next = nullptr;
        int matches = 0;
        for (int i = 0; i < gaps->topLevelItemCount(); ++i) {
            auto *row = gaps->topLevelItem(i);
            row->setHidden(!row->text(0).contains(text, Qt::CaseInsensitive) &&
                           !row->data(0, Qt::AccessibleDescriptionRole).toString().contains(text, Qt::CaseInsensitive));
            if (row->isHidden()) continue;
            ++matches;
            if (!next && (previous.isEmpty() || row->text(0) == previous)) next = row;
        }
        gaps->publishOrder();
        gaps->setCurrentItem(next);
        if (next) gaps->scrollToItem(next);
        const auto count = gaps->topLevelItemCount();
        QString summary = QString("%1 negotiated · %2 not negotiated").arg(negotiated).arg(count);
        if (count && !text.isEmpty()) summary += matches ? QString(" · %1 matching").arg(matches) : " · No matches";
        coverage->setText(summary);
    }

    void read()
    {
        activation.cancel();
        const auto place = TreePlace::capture(gaps);
        const auto previous = gaps->currentItem() ? gaps->currentItem()->text(0) : QString();
        negotiated = -1;
        gaps->clear();
        effect->clear();
        coverage->clear();
        if (services->text().isEmpty()) {
            gaps->hide();
            effect->hide();
            filter->hide();
        }
        diskAvailable = false;
        sampling(true);
        room->setText("Available space unknown · Check Data health first.");
        cache->setText("Cache unknown · Check Data health first.");
        sizes->setText("Disk use unknown · Check Data health first.");
        services->clear();
        live->clear();
        saved->clear();
        admission->clear();
        preview->clear();
        investigate->setEnabled(false);
        copy->setEnabled(false);
        save->setEnabled(false);
        status->setText("Comparing local keeper and saved layout…");
        fetch(this, {"health", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
              [this, place, previous, term = filter->text()](const QJsonObject &data) {
            refresh->setEnabled(true);
            const auto d = data["diagnostics"].toObject();
            if (data["instance"] != instance || d["schema"].toInt() != 1 || !d["live"].isObject()) {
                status->setText(data["refused"] == "stale" ? "Keeper changed. Reopen the desk before comparing." :
                                "Could not verify this keeper and node. No saved or live state inferred.");
                return;
            }
            services->setText(serviceReport(data, d));
            const auto offered = data["negotiation"].toObject();
            negotiated = offered["negotiated"].toInt(-1);
            if (negotiated >= 0 && offered["missing"].isArray()) {
                for (const auto &entry : offered["missing"].toArray()) {
                    const auto gap = entry.toObject();
                    const auto name = gap["capability"].toString();
                    auto *row = new QTreeWidgetItem(gaps, {name});
                    row->setData(0, Qt::UserRole, name);
                    row->setData(0, Qt::AccessibleDescriptionRole, gap["effect"].toString());
                }
                filterGaps(term == filter->text() ? previous : QString());
            } else {
                negotiated = -1;
                coverage->setText("Capability coverage not reported.");
            }
            const bool missing = gaps->topLevelItemCount() > 0;
            gaps->setVisible(missing);
            effect->setVisible(missing);
            filter->setVisible(missing);
            live->setText("Revision " + data["revision"].toString() + " · " + counts(d["live"].toObject()) +
                          QString("\nPrograms: %1 · Leader exits: %2 · Output drained: %3 · Temporary shells: %4")
                              .arg(d["programs"].toInt()).arg(d["exited"].toInt()).arg(d["drained"].toInt())
                              .arg(d["temporary"].isDouble() ? QString::number(d["temporary"].toInt()) : "Unknown") +
                          lossCounts(d["ownerLosses"].toObject()));
            auto checkpoint = comparison(d["checkpoint"].toString());
            if (d["saved"].isObject()) {
                checkpoint += "\n" + savedThrough({{"savedUnixMs", data["savedUnixMs"]}, {"fallback", d["fallback"]}})
                              + " · Generation " + data["serial"].toString() + "\nRevision " + data["savedRevision"].toString()
                              + " · " + counts(d["saved"].toObject());
                if (d["checkpoint"] == "interrupted") checkpoint += lossCounts(d["interruptedOwnerLosses"].toObject());
            }
            saved->setText(checkpoint);
            const auto journal = d["journal"].toObject();
            QString storage;
            if (d["storageFault"].isString()) {
                storage = "Storage blocked: " + d["storageFault"].toString() + ". " + storageAdvice(d["storageStage"].toString()) +
                          " Preserve private state. After repair restart only gentrix-node, not the keeper. Journal capacity unknown.";
            } else if (journal.isEmpty()) {
                storage = "Journal unavailable · Capacity unknown. Refresh to check again.";
            } else {
                storage = journal["ordinaryRemaining"].toInt() ? "No storage fault reported." :
                          "No ordinary operation slots left. Existing jobs and receipt lookups remain available.";
                storage += "\n" + journalSlots(journal);
                storage += d["pending"].isDouble() ? QString("\nPending receipts: %1 · Inspect in Operations before retrying.").arg(d["pending"].toInt())
                                                   : "\nPending receipt count unknown.";
            }
            if (journal.isEmpty() || journal["ordinaryRemaining"].toInt() == 0)
                storage += d["emergencyStop"].toBool() ? "\nActivity → Emergency stop requires review and has no durable receipt."
                                                       : "\nThis keeper does not support emergency stop.";
            admission->setText(storage);
            cache->setText("Not measured · Take a sample to check the current cache budget.");
            diskAvailable = d["storageFault"].isNull();
            sampling(false);
            room->setText("Available space not checked · No files will be created.");
            if (diskAvailable) sizes->setText("Not measured · Use Measure disk use to take a new sample.");
            else sizes->setText("Disk use unknown · Storage blocked. You can still check space if the original directories can be verified.");
            preview->setPlainText(QString::fromUtf8(QJsonDocument(d).toJson(QJsonDocument::Indented)));
            investigate->setEnabled(true);
            copy->setEnabled(true);
            save->setEnabled(true);
            status->setText("Separate read-only observations · Refresh to check for changes.");
            if (missing && term == filter->text() && place.key.isValid()) {
                // Clearing the wrapped service report during a read grows the
                // viewport. Restore against the final extent, not that spare room.
                gaps->parentWidget()->layout()->activate();
                place.restore(gaps);
            }
        });
    }

    const QJsonObject instance;
    ButtonActivation activation{this};
    QLabel *live = new QLabel, *saved = new QLabel, *admission = new QLabel, *status = new QLabel;
    QLabel *services = new QLabel;
    QLabel *coverage = new QLabel;
    QLineEdit *filter = new LocalField;
    FilteredTree *gaps = new FilteredTree;
    QPlainTextEdit *effect = new QPlainTextEdit;
    int negotiated = -1;
    QPlainTextEdit *preview = new QPlainTextEdit;
    QLabel *sizes = new QLabel, *cache = new QLabel, *room = new QLabel;
    QPushButton *capacity = new QPushButton("Check available space");
    bool diskAvailable = false;
    QPushButton *sample = new QPushButton("Sample viewport cache");
    QPushButton *measure = new QPushButton("Measure disk use");
    QPushButton *investigate = new QPushButton("Investigate locally…");
    QPushButton *save = new QPushButton("Save locally…");
    QPushButton *copy = new QPushButton("Copy reviewed JSON"), *refresh = new QPushButton("Refresh");
};
} // namespace

QString storageAdvice(const QString &stage)
{
    if (stage == "runtime")
        return "Could not load the pinned DefraDB runtime. Repair the installation, not the saved files.";
    if (stage == "startup_deadline")
        return "Startup storage checks exceeded the deadline. Check disk and mount availability. Damage is not confirmed.";
    if (stage == "request_deadline")
        return "A storage reply missed its deadline. Check the original receipt after repair before retrying.";
    if (stage == "worker_stopped")
        return "The storage worker stopped. Check the original receipt after repair before retrying.";
    if (stage == "observation")
        return "Could not record a program update. Check live state; saved exit information may be incomplete.";
    if (stage == "open")
        return "Could not open or verify private storage. Check the original mount, permissions, lock and free space.";
    if (stage == "request")
        return "A storage request failed. Check permissions, free space and the original receipt before retrying.";
    return "Check the original storage and installation before retrying.";
}

void inspectDeviceData(QWidget *parent)
{
    new DeviceData(parent);
}

void inspectKeeperLimits(QWidget *parent, const QJsonObject &instance)
{
    new KeeperLimits(parent, instance);
}

void inspectHealth(QWidget *parent, const QJsonObject &instance)
{
    new Health(parent, instance);
}
