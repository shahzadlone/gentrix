#include "boot_clock.h"
#include "filtered_tree.h"
#include "colors.h"
#include "fetch.h"
#include "leader_result.h"
#include "palette.h"
#include "visible_choice.h"
#include "layout_watch.h"
#include "shelf.h"

#include <QCheckBox>
#include <QComboBox>
#include <QCoreApplication>
#include <QDateTime>
#include <QDialog>
#include <QDir>
#include <QHash>
#include <QHeaderView>
#include <QJsonArray>
#include <QJsonDocument>
#include <QLabel>
#include "local_field.h"
#include <QPlainTextEdit>
#include <QProcess>
#include <QPushButton>
#include <QQueue>
#include <QScopedValueRollback>
#include <QSet>
#include <QSignalBlocker>
#include <QSysInfo>
#include <QTimer>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <algorithm>
#include <sys/timerfd.h>
#include <unistd.h>
#include <climits>
#include <ctime>
#include <utility>

namespace {

struct ProgramSample {
    QStringList panes, programs;
    QString observed;
    int exited = 0;
    bool verified = true;
};

struct Parked final : QTreeWidgetItem {
    using QTreeWidgetItem::QTreeWidgetItem;
    QJsonObject tab;
    QString path, terms, notice;
    QStringList panes, addresses, windowNames;
    QList<Ticket> members;
    ProgramSample sample, reading;
    QSet<QString> questions;
    quint64 deadline = 0;
    bool here = false, identified = true, due = false;
    int pending = 0;
};

struct Lookup {
    Parked *row;
    int index;
    QJsonObject target;
};

class Shelf final : public QDialog {
public:
    Shelf(QWidget *parent, const QJsonObject &layout, const QString &space, ShelfAccess access, const Ticket &target,
          const WindowNames &localNames, const LinkedPreview &linked, const PreviewMap &map,
          const std::optional<ShelfReading> &returning, RecoverHold recover, std::function<void(QJsonObject)> end)
        : QDialog(parent), map(map), names(localNames), owner(layout["instance"].toObject()),
          revision(layout["revision"].toString().toULongLong()), editable(access == ShelfAccess::Edit)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("shelfDialog");
        setWindowTitle("Parked tabs · Local · " + QSysInfo::machineHostName());
        resize(900, 620);
        deskStyle(this, R"(
            QLineEdit, QComboBox, QTreeWidget { background: palette(base); border: 1px solid palette(mid);
                padding: 6px; selection-background-color: palette(highlight); selection-color: palette(highlighted-text); }
            QLineEdit:focus, QComboBox:focus, QTreeWidget:focus { border-color: palette(bright-text); }
            rows(tasks)
            QHeaderView::section { background: palette(button); border: none; padding: 6px; }
            QPushButton#shelfRecover:enabled { background: palette(alternate-base); color: palette(link); }
            QPushButton#shelfEnd:enabled { color: palette(link-visited); }
        )");
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(16, 14, 16, 14);
        auto *search = new QHBoxLayout;
        query->setObjectName("shelfQuery");
        query->setAccessibleName("Search parked tabs");
        query->setPlaceholderText("Host, space, tab, pane, alias, task, program or hold:ID");
        query->setClearButtonEnabled(true);
        search->addWidget(query, 1);
        scope->setObjectName("shelfScope");
        scope->setAccessibleName("Parked tab scope");
        scope->setSizeAdjustPolicy(QComboBox::AdjustToContents);
        scope->addItems({"This space", "All parked", "Needs review · all spaces"});
        search->addWidget(scope);
        box->addLayout(search);
        auto *programs = new QHBoxLayout;
        refresh->setObjectName("shelfRefresh");
        refresh->setAutoDefault(false);
        refresh->setToolTip("Check programs and terminal status for the original parked tabs · F5");
        activation.bind(refresh, [this] { samplePrograms(true); });
        programs->addWidget(refresh);
        progress->setObjectName("shelfProgramState");
        progress->setTextFormat(Qt::PlainText);
        progress->setWordWrap(true);
        programs->addWidget(progress, 1);
        outputPane->setObjectName("shelfOutputPane");
        outputPane->setAccessibleName("Pane for retained output");
        outputPane->setPlaceholderText("Choose a pane");
        outputPane->hide();
        outputPane->setMinimumContentsLength(13);
        outputPane->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        outputPane->setToolTip("Choose one pane to read. This does not change focus after recovery.");
        programs->addWidget(outputPane, 1);
        output->setObjectName("shelfOutput");
        output->setAutoDefault(false);
        output->setToolTip("Read one pane’s screen and retained history without recovery or input control.");
        programs->addWidget(output);
        connect(outputPane, &QComboBox::currentIndexChanged, this, [this] {
            activation.cancel();
            updateOutput(selected());
        });
        box->addLayout(programs);
        rows->setObjectName("shelfResults");
        rows->setAccessibleName("Parked tabs on this machine");
        rows->setHeaderLabels({"Space / Tab", "Programs", "Terminals", "Duration", "Review", "Needs you"});
        rows->hideColumn(5);
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        rows->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        rows->header()->setSectionResizeMode(1, QHeaderView::Stretch);
        auto *attention = new QHBoxLayout;
        check->setObjectName("shelfCheckQuestions");
        check->setAutoDefault(false);
        check->setToolTip("Check local Gents Inbox links and snoozes across all spaces. No recovery or private question text.");
        activation.bind(check, [this] { checkQuestions(); });
        attention->addWidget(check);
        needs->setObjectName("shelfNeedsYou");
        needs->setEnabled(false);
        attention->addWidget(needs);
        connect(needs, &QCheckBox::clicked, this, [this] {
            needs->setEnabled(sampled || needs->isChecked());
            filterEvidence();
        });
        questionState->setObjectName("shelfQuestionState");
        questionState->setTextFormat(Qt::PlainText);
        questionState->setWordWrap(true);
        attention->addWidget(questionState, 1);
        inspect->setObjectName("shelfLinkedQuestions");
        inspect->setAutoDefault(false);
        inspect->hide();
        attention->addWidget(inspect);
        box->addLayout(attention);
        box->addWidget(rows, 1);
        auto *panel = new QHBoxLayout;
        diagram->setObjectName("shelfMap");
        diagram->setAccessibleName("Parked split layout");
        diagram->setMinimumWidth(144);
        panel->addWidget(diagram);
        preview->setObjectName("shelfPreview");
        preview->setAccessibleName("Selected tab and terminal observations");
        preview->setReadOnly(true);
        preview->setMaximumHeight(175);
        panel->addWidget(preview, 1);
        box->addLayout(panel, 1);
        auto *landing = new QHBoxLayout;
        focusLabel->setBuddy(focusPane);
        landing->addWidget(focusLabel);
        focusPane->setObjectName("shelfFocusPane");
        focusPane->setAccessibleName("Focus after recovery");
        focusPane->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        landing->addWidget(focusPane, 1);
        box->addLayout(landing);
        connect(focusPane, &QComboBox::currentIndexChanged, this, &Shelf::changed);
        auto *guide = choiceHint(rows);
        box->addWidget(guide);
        choice.bind(output, guide, [this] {
            const auto *row = selected();
            if (const auto *ticket = outputTicket(row))
                showEvidence(this, *ticket, "Parked review · Hold " + row->tab["hold"].toObject()["operation"].toString());
        });
        choice.bind(inspect, guide, [this, linked] {
            if (const auto *row = selected())
                showCountedQuestions(this, owner, linked, "parked tab:" + row->tab["id"].toString(), row->questions);
        });
        auto *actions = new QHBoxLayout;
        auto *hint = new QLabel(access == ShelfAccess::Observe ? "Read-only · No recovery or ending." :
            access == ShelfAccess::StorageBlocked ? "Storage blocked · Inspect only." :
            "Unsaved work unknown. Deadlines never end a job.");
        hint->setObjectName("shelfAccess");
        hint->setWordWrap(true);
        actions->addWidget(hint, 1);
        review->setObjectName("shelfEnd");
        review->setAccessibleName("Review End now for selected tab");
        review->setAccessibleDescription("Review ending the selected tab. A separate confirmation is required.");
        review->setAutoDefault(false);
        actions->addWidget(review);
        auto *cancel = new QPushButton(editable ? "Cancel" : "Close");
        cancel->setObjectName("shelfCancel");
        cancel->setAutoDefault(false);
        actions->addWidget(cancel);
        restore->setObjectName("shelfRecover");
        restore->setAccessibleName("Recover selected tab");
        restore->setAccessibleDescription("Recover the selected tab and its entire split layout");
        restore->setAutoDefault(false);
        restore->setVisible(editable);
        review->setVisible(editable);
        actions->addWidget(restore);
        box->addLayout(actions);

        populate(layout, space, target.tab, localNames);
        if (!target.tab.isEmpty()) {
            query->hide();
            scope->hide();
            rows->setAccessibleName("Whole parked tab containing the selected pane");
            selectedPane = target.pane();
        } else if (returning) {
            query->setText(returning->query);
            scope->setCurrentIndex(returning->scope);
            needs->setChecked(returning->needsQuestions);
            needs->setEnabled(returning->needsQuestions);
        }
        connect(scope, &QComboBox::currentIndexChanged, this, &Shelf::filter);
        connect(query, &QLineEdit::textChanged, this, [this] {
            blurredRange.reset();
            filter();
        });
        connect(rows->verticalScrollBar(), &QScrollBar::valueChanged, this, [this] {
            if (!restoring) returnTop = {};
            revealedFrom.reset();
        });
        connect(rows, &QTreeWidget::currentItemChanged, this, &Shelf::changed);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &Shelf::changed);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        cancel->installEventFilter(this);
        output->installEventFilter(this);
        query->installEventFilter(this);
        rows->installEventFilter(this);
        if (editable) {
            restore->installEventFilter(this);
            review->installEventFilter(this);
            activation.bind(restore, [this, guide, recover = std::move(recover)] {
                if (!available(selected())) return;
                auto top = revealedFrom ? *revealedFrom : TreePlace::capture(rows);
                if (!choice.review(guide)) {
                    revealedFrom = std::move(top);
                    return;
                }
                const auto pane = destination();
                ShelfReading reading{{}, query->text(), blurredRange ? *blurredRange : SearchFilter::QueryRange::capture(query),
                                     std::move(top), scope->currentIndex(), needs->isChecked()};
                if (auto tab = choose(); !tab.isEmpty()) recover(tab, pane, std::move(reading));
            });
            choice.bind(review, guide, [this, end = std::move(end)] {
                if (auto tab = choose(); !tab.isEmpty()) end(tab);
            });
            connect(query, &QLineEdit::textChanged, guide, &QLabel::clear);
            connect(scope, &QComboBox::currentIndexChanged, guide, &QLabel::clear);
        }
        applyFilter(!returning);
        if (selectedPane.isEmpty()) query->setFocus();
        else cancel->setFocus();
        open();
        if (returning) {
            returning->range.restore(query);
            guide->setText("Previous filter · Choose a parked tab to review it.");
            this->layout()->activate();
            returnTop = returning->top;
            restoreTop();
        }
        checkHolds();
        samplePrograms(false);
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object == query) {
            if (event->type() == QEvent::FocusOut) blurredRange = SearchFilter::QueryRange::capture(query);
            if (event->type() == QEvent::FocusIn) blurredRange.reset();
        }
        if (activation.filter(object, event, qobject_cast<QPushButton *>(object))) return true;
        if (!activation.composing() && event->type() == QEvent::KeyPress) {
            const auto *key = static_cast<QKeyEvent *>(event);
            if (key->modifiers() || layoutCommit(*key)) return false;
            if (key->key() == Qt::Key_F5) {
                if (!key->isAutoRepeat()) refresh->click();
                return true;
            }
            if (object == query && key->key() == Qt::Key_Down) {
                auto *item = selected();
                if (!item) item = firstVisible();
                if (item) {
                    rows->setFocus();
                    rows->setCurrentItem(item, 0, QItemSelectionModel::ClearAndSelect);
                }
                return true;
            }
        }
        return QDialog::eventFilter(object, event);
    }

    Parked *firstVisible() const
    {
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = static_cast<Parked *>(rows->topLevelItem(i));
            if (!row->isHidden()) return row;
        }
        return nullptr;
    }

    void changed()
    {
        returnTop = {};
        revealedFrom.reset();
        activation.cancel();
        describe();
    }

    void retireEvidence(Parked *row)
    {
        if (std::exchange(row->due, false)) --due;
        row->questions.clear();
        row->setText(5, {});
    }

    void disconnected()
    {
        offline = true;
        pending.clear();
        refresh->setEnabled(false);
        progress->setText("Desk unavailable · Previous program observations only.");
        holdNotice = "Could not verify holds. Refresh the desk and reopen Parked.";
        if (countdown) countdown->stop();
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = static_cast<Parked *>(rows->topLevelItem(i));
            retireEvidence(row);
            if (row->notice.isEmpty()) row->setText(4, "Not verified");
        }
        scope->setItemText(2, "Needs review · all spaces (unknown)");
        delete std::exchange(questionRead, nullptr);
        sampled = false;
        check->setEnabled(false);
        needs->setEnabled(needs->isChecked());
        inspect->hide();
        rows->hideColumn(5);
        questionState->setText("Desk unavailable · Review and question counts unknown.");
        filterEvidence();
        if (selected()) describe();
        announce(questionState, questionState->text());
    }

    // The desk defers reconciliation under a modal review. Observe the same
    // keeper independently, without replacing rows or importing a later hold.
    void checkHolds()
    {
        fetch(this, {"tabs", "--instance", owner["boot"].toString(), owner["keeper"].toString()}, [this](const QJsonObject &data) {
            if (!isVisible()) return;
            const auto layout = data["layout"].toObject();
            bool ok;
            const auto next = layout["revision"].toString().toULongLong(&ok);
            if (layout["instance"] != owner || !layout["tabs"].isArray() || !ok || next < revision)
                return disconnected();
            revision = next;
            QHash<QString, QJsonObject> current;
            for (const auto &value : layout["tabs"].toArray()) {
                const auto tab = value.toObject();
                if (tab["hold"].isObject()) current.insert(tab["id"].toString(), tab);
            }
            const auto unavailable = data["unavailable"].toArray();
            QSet<QString> lost;
            for (const auto &value : unavailable)
                lost.insert("run:" + value.toObject()["target"].toObject()["run"].toString());
            holdsChecked = true;
            const auto previous = holdNotice;
            holdNotice = editable && !data["storageFault"].toString().isEmpty() ? "Storage blocked. Inspect only." : QString();
            bool redraw = previous != holdNotice;
            bool watching = false, refilter = false;
            const int previousDue = due;
            for (int i = 0; i < rows->topLevelItemCount(); ++i) {
                auto *row = static_cast<Parked *>(rows->topLevelItem(i));
                if (!row->notice.isEmpty()) continue;
                if (current.value(row->tab["id"].toString()) != row->tab) {
                    row->notice = selectedPane.isEmpty() ? "This hold changed. Refresh the desk and reopen Parked." :
                        "This hold changed. Close the review and refresh the desk. No other hold was selected.";
                    row->setText(4, "Hold changed");
                } else if (!lost.isEmpty() && std::any_of(row->addresses.cbegin(), row->addresses.cend(),
                           [&lost](const QString &address) { return lost.contains(address); })) {
                    row->notice = "Terminal no longer available. Refresh the desk before deciding.";
                    row->setText(4, "Unavailable");
                } else {
                    watching = true;
                    continue;
                }
                redraw |= row == selected();
                refilter |= !row->isHidden() && (scope->currentIndex() == 2 || needs->isChecked());
                retireEvidence(row);
            }
            if (previousDue != due) showDueCount();
            if (refilter) filterEvidence();
            // Verifying the hold changes action eligibility, not the user's
            // choice or position while the program filter is still loading.
            if (redraw && (!refilter || selected())) {
                activation.cancel();
                describe();
            }
            if (!watching) refresh->setEnabled(false);
            if (watching)
                watcher.arm(owner["keeper"].toString(), revision, unavailable.size(), [this](bool changed) {
                    if (!isVisible()) return;
                    if (changed) checkHolds();
                    else disconnected();
                });
        });
    }

    void populate(const QJsonObject &layout, const QString &space, const QString &only, const WindowNames &localNames)
    {
        const auto home = layout["space"].toString();
        QHash<QString, QString> names{{home, "Home"}}, tasks;
        for (const auto &value : layout["spaces"].toArray()) {
            const auto entry = value.toObject();
            names.insert(entry["id"].toString(), entry["name"].toString());
        }
        for (const auto &value : layout["tasks"].toArray()) {
            const auto entry = value.toObject();
            tasks.insert(entry["run"].toString(), entry["task"].toString());
        }
        const auto local = "Local · " + QSysInfo::machineHostName();
        bool hasLocal = false;
        for (const auto &value : layout["tabs"].toArray()) {
            const auto tab = value.toObject();
            if (!tab["hold"].isObject() || tab.contains("end") || (!only.isEmpty() && tab["id"] != only))
                continue;
            const auto hold = tab["hold"].toObject();
            const auto id = tab["id"].toString();
            const auto owner = tab["space"].toString(home);
            const auto name = names.value(owner);
            auto *row = new Parked(rows);
            row->tab = tab;
            row->setData(0, Qt::UserRole, holdAddress(hold["operation"].toString(), id));
            row->here = owner == space;
            hasLocal |= row->here;
            row->path = local + " / " + name + " / " + id;
            row->terms = local + " / " + name;
            row->addresses << "space:" + owner << "tab:" + id;
            const auto fixed = localNames.tabs.value(id);
            if (!fixed.isEmpty()) {
                row->path += "\nTab name in this window: " + fixed;
                row->windowNames << fixed;
            }
            row->setText(0, name + " / " + (fixed.isEmpty() ? QString{} : fixed + " · ") + id.left(10));
            row->setText(2, "Checking…");
            if (hold["seconds"].isNull()) {
                row->setText(3, "Unlimited");
                row->setText(4, "No deadline");
            } else {
                row->setText(3, QString::number(hold["seconds"].toInt()) + " s");
                row->deadline = hold["deadlineMs"].toString().toULongLong();
                timed.append(row);
            }
            const auto add = [&](const QJsonObject &target) {
                const auto pane = target["pane"].toString();
                const auto run = target["run"].toString();
                const auto task = tasks.value(run);
                row->identified &= !task.isEmpty() && target["instance"] == layout["instance"];
                row->addresses << "pane:" + pane << "run:" + run << "task:" + task;
                if (!task.isEmpty()) byTask.insert(task, row);
                row->members.append({owner, id, task, target, tab["revision"].toString()});
                row->panes << "Pane: " + pane + " · " + (task.isEmpty() ? "Task unavailable" : "task:" + task);
                if (const auto *report = localNames.report(target); report && !report->alias.isEmpty()) {
                    row->panes.last() += "\n  Pane alias in this window: " + report->alias;
                    row->windowNames << report->alias;
                }
            };
            add(tab["root"].toObject());
            for (const auto &branch : tab["splits"].toArray())
                add(branch.toObject()["target"].toObject());
            row->setData(0, Qt::AccessibleDescriptionRole, row->path + " · Hold " + hold["operation"].toString());
        }
        if (!timed.isEmpty()) {
            countdown = new QTimer(this);
            connect(countdown, &QTimer::timeout, this, &Shelf::deadlines);
            countdown->start(1000);
            deadlines();
        }
        scope->setCurrentIndex(hasLocal && !due ? 0 : 1);
    }

    void deadlines()
    {
        const auto now = bootMillis();
        const int previous = due;
        bool ticking = false;
        for (auto *row : std::as_const(timed)) {
            if (row->due || !row->notice.isEmpty()) continue;
            if (!now) {
                row->setText(4, "Time unavailable");
                ticking = true;
            } else if (row->deadline <= *now) {
                row->setText(4, "Needs review");
                row->due = true;
                ++due;
            } else {
                ticking = true;
                const auto seconds = (row->deadline - *now + 999) / 1000;
                row->setText(4, QString("%1:%2 left").arg(seconds / 60).arg(seconds % 60, 2, 10, QChar('0')));
            }
        }
        if (!ticking)
            countdown->stop();
        if (previous != due) {
            showDueCount();
            if (scope->currentIndex() == 2)
                applyFilter(false);
        }
    }

    void showDueCount()
    {
        scope->setItemText(2, QString("Needs review · all spaces (%1)").arg(due));
    }

    void samplePrograms(bool manual)
    {
        if (checking || offline) return;
        refreshing = manual;
        revealedFrom.reset();
        activation.cancel();
        refresh->setEnabled(false);
        failures = 0;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = static_cast<Parked *>(rows->topLevelItem(i));
            if (!row->notice.isEmpty()) continue;
            ++checking;
            row->reading = {row->panes};
            row->reading.verified = row->identified;
            for (const auto &member : std::as_const(row->members))
                pending.enqueue({row, row->pending++, member.target});
            row->setText(2, "Checking…");
        }
        progress->setText(checking ? "Checking programs · Previous results remain visible until each tab is checked." :
                                     "No original holds left to check.");
        describe();
        // At most two readers, shared across every split in the shelf.
        next();
        next();
    }

    // Unlike `list`, `jobs` supplies keeper-observed executable basenames
    // alongside Status. Never read a terminal, argv or a bare PID from /proc.
    void next()
    {
        if (pending.isEmpty() || offline)
            return;
        const auto job = pending.dequeue();
        auto *proc = new QProcess(QCoreApplication::instance());
        proc->setWorkingDirectory(QDir::homePath());
        proc->setStandardInputFile(QProcess::nullDevice());
        proc->setStandardErrorFile(QProcess::nullDevice());
        connect(this, &QObject::destroyed, proc, &QProcess::kill);
        connect(proc, &QProcess::readyReadStandardOutput, proc, [proc] {
            if (proc->bytesAvailable() > 128 * 1024)
                proc->kill();
        });
        connect(proc, &QProcess::errorOccurred, proc, [proc](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart)
                proc->deleteLater();
        });
        connect(proc, &QProcess::errorOccurred, this, [this, job](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart)
                observed(job, {});
        });
        connect(proc, &QProcess::finished, proc, &QObject::deleteLater);
        connect(proc, &QProcess::finished, this, [this, proc, job](int code, QProcess::ExitStatus result) {
            observed(job, !code && result == QProcess::NormalExit
                ? QJsonDocument::fromJson(proc->readAllStandardOutput()).object() : QJsonObject());
        });
        QTimer::singleShot(8000, proc, &QProcess::kill);
        proc->start(QCoreApplication::applicationDirPath() + "/gentrix", {"jobs", job.target["pane"].toString(),
            "--target", QString::fromUtf8(QJsonDocument(job.target).toJson(QJsonDocument::Compact))});
    }

    void observed(const Lookup &job, const QJsonObject &data)
    {
        if (!isVisible() || offline) return;
        auto *row = job.row;
        auto &sample = row->reading;
        auto &detail = sample.panes[job.index];
        const auto status = data["status"].toObject();
        const auto grants = status["grants"].toObject();
        const auto exit = status["exit"];
        const auto pid = status["pid"].toInt();
        if (status["target"] != job.target || pid <= 0 || !status["eof"].isBool() ||
            (!exit.isNull() && exit.toInteger(LLONG_MIN) != exit.toInt())) {
            sample.verified = false;
            detail += "\n  Terminal evidence unavailable";
        } else {
            if (!exit.isNull()) {
                ++sample.exited;
                detail += "\n  " + leaderResult(exit)
                    + (status["eof"].toBool() ? " · Output drained" : " · Output still open")
                    + " · Recover does not restart this program.";
            } else {
                QStringList programs;
                for (const auto &value : data["processes"].toArray()) {
                    const auto process = value.toObject();
                    const auto state = process["state"].toString();
                    if (state == "Z" || state == "X" || state == "x")
                        continue;
                    const auto name = process["executable"].toString();
                    if (!name.isEmpty())
                        programs << name;
                }
                detail += QString("\n  PID %1 · No exit reported · ").arg(pid)
                    + (programs.isEmpty() ? "Program unavailable" : programs.join(", "));
                if (data["incomplete"].toBool())
                    detail += " · Incomplete observation";
                sample.programs.append(programs);
            }
            if (status["eof"].toBool() && exit.isNull())
                detail += " · Output closed";
            if (!grants["writer"].toObject()["owner"].isNull()
                || !grants["size"].toObject()["owner"].isNull()) {
                sample.verified = false;
                detail += " · Terminal state changed";
            }
        }
        if (--row->pending == 0) {
            --checking;
            sample.programs.removeDuplicates();
            sample.observed = QDateTime::currentDateTimeUtc().toString(Qt::ISODate);
            const bool refilter = sample.programs != row->sample.programs && !query->text().isEmpty();
            if (!sample.verified) ++failures;
            // Publish all members of a split together. Never leave the old
            // program name searchable after a failed or changed observation.
            row->sample = std::move(sample);
            const auto &cut = row->sample;
            row->setText(1, cut.programs.isEmpty() ? "—" : cut.programs.join(", "));
            row->setText(2, !cut.verified ? "Unavailable" : cut.exited ? QString("%1 exited").arg(cut.exited)
                : QString("%1 pane%2").arg(row->panes.size()).arg(row->panes.size() == 1 ? "" : "s"));
            if (refilter) {
                const auto place = TreePlace::capture(rows);
                applyFilter(false);
                if (!selected()) rows->setCurrentItem(nullptr, 0, QItemSelectionModel::Clear);
                const QScopedValueRollback guard(restoring, true);
                place.restore(rows);
            }
            if (row == selected() || (!checking && !selected())) describe();
            if (!checking) {
                restoreTop();
                const auto when = QDateTime::currentDateTimeUtc().toString("HH:mm:ss 'UTC'");
                progress->setText("Program check finished · " + when +
                    (failures ? QString(" · %1 tab(s) unavailable").arg(failures) : QString()));
                refresh->setEnabled(std::any_of(byTask.cbegin(), byTask.cend(), [](const Parked *hold) {
                    return hold->notice.isEmpty();
                }));
                if (refreshing) announce(progress, progress->text());
            }
        }
        next();
    }

    void checkQuestions()
    {
        check->setEnabled(false);
        inspect->setEnabled(false);
        questionState->setText(sampled ? "Checking Gents · Previous counts still shown…" : "Checking Gents and saved links…");
        questionRead = new QObject(this);
        checkTaskQuestions(questionRead, owner, QString::number(revision), [this](QuestionCounts report) {
            std::exchange(questionRead, nullptr)->deleteLater();
            check->setEnabled(true);
            sampled = report.verified;
            for (int i = 0; i < rows->topLevelItemCount(); ++i)
                static_cast<Parked *>(rows->topLevelItem(i))->questions.clear();
            for (auto it = report.byTask.cbegin(); it != report.byTask.cend(); ++it) {
                if (auto *row = byTask.value(it.key()); row && row->notice.isEmpty()) row->questions.unite(it.value());
            }
            for (int i = 0; i < rows->topLevelItemCount(); ++i) {
                auto *row = static_cast<Parked *>(rows->topLevelItem(i));
                row->setText(5, sampled && row->notice.isEmpty() ? QString::number(row->questions.size()) : QString());
            }
            rows->setColumnHidden(5, !sampled);
            questionState->setText(report.status);
            needs->setEnabled(sampled || needs->isChecked());
            inspect->setVisible(sampled);
            filterEvidence();
            announce(questionState, report.status);
        });
    }

    // A late result can hide the selected hold. Don't arm another Recover
    // destination or restore a hidden selection when the filter clears.
    void filterEvidence()
    {
        revealedFrom.reset();
        activation.cancel();
        applyFilter(false);
        if (!selected()) rows->setCurrentItem(nullptr, 0, QItemSelectionModel::Clear);
        updateQuestions(selected());
    }

    void updateQuestions(const Parked *row)
    {
        inspect->setEnabled(!questionRead && check->isEnabled() && row && row->notice.isEmpty() && !row->questions.isEmpty());
    }

    void filter()
    {
        returnTop = {};
        revealedFrom.reset();
        activation.cancel();
        applyFilter(true);
    }

    // Program matches can appear above the anchor or supply the anchor
    // itself. A newer scroll, selection or edit always takes precedence.
    void restoreTop()
    {
        if (!returnTop.key.isValid()) return;
        const QScopedValueRollback guard(restoring, true);
        returnTop.restore(rows);
    }

    void applyFilter(bool selectFirst)
    {
        const QScopedValueRollback guard(restoring, true);
        const QSignalBlocker block(rows);
        const auto text = query->text().trimmed();
        const bool exact = destinationId(text);
        const bool names = text.startsWith("name:", Qt::CaseInsensitive);
        const bool byHold = text.startsWith("hold:", Qt::CaseInsensitive);
        const bool typed = text.startsWith("task:", Qt::CaseInsensitive) || text.startsWith("pane:", Qt::CaseInsensitive) ||
                           text.startsWith("tab:", Qt::CaseInsensitive) || text.startsWith("space:", Qt::CaseInsensitive) ||
                           text.startsWith("run:", Qt::CaseInsensitive);
        const auto term = QStringView(text).sliced(names ? 5 : 0);
        const auto matches = [&](const Parked *row) {
            if (byHold) {
                const auto op = row->tab["hold"].toObject()["operation"].toString();
                return QStringView(text).sliced(5).compare(op, Qt::CaseInsensitive) == 0 ||
                    text.compare(holdAddress(op, row->tab["id"].toString()), Qt::CaseInsensitive) == 0;
            }
            if (!typed && !exact) {
                if (row->terms.contains(term, Qt::CaseInsensitive)) return true;
                for (const auto &name : row->sample.programs)
                    if (name.contains(term, Qt::CaseInsensitive)) return true;
                for (const auto &name : row->windowNames)
                    if (name.contains(term, Qt::CaseInsensitive)) return true;
            }
            if (names) return false;
            for (const auto &address : row->addresses) {
                if (typed ? address.startsWith(term, Qt::CaseInsensitive) : exact ? address.endsWith(term, Qt::CaseInsensitive) :
                    address.contains(term, Qt::CaseInsensitive)) return true;
            }
            return false;
        };
        int choices = 0;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = static_cast<Parked *>(rows->topLevelItem(i));
            row->setHidden((!scope->currentIndex() && !row->here) || (scope->currentIndex() == 2 && !row->due) ||
                           (needs->isChecked() && row->questions.isEmpty()) || !matches(row));
            if (selectFirst && !row->isHidden() && (typed || exact || row->windowNames.contains(term, Qt::CaseInsensitive)))
                ++choices;
        }
        rows->publishOrder();
        if (needs->isChecked() && sampled) restoreTop();
        // Program observations and deadlines only admit new matches. Do not
        // arm a late row or disturb the reader's existing preview.
        if (!selectFirst && selected()) return;
        // A Park address may cover a group or only its remaining members.
        // Pasting it is a lookup, not a choice of the first tab to recover.
        if (selectFirst && (byHold || choices > 1))
            rows->setCurrentItem(nullptr, 0, QItemSelectionModel::Clear);
        else if (selectFirst && !selected())
            rows->setCurrentItem(firstVisible(), 0, QItemSelectionModel::ClearAndSelect);
        describe();
    }

    Parked *selected() const
    {
        auto *row = static_cast<Parked *>(rows->currentItem());
        return row && row->isSelected() && !row->isHidden() ? row : nullptr;
    }

    bool available(const Parked *row) const
    {
        return editable && holdNotice.isEmpty() && row && row->notice.isEmpty() && !row->pending && row->sample.verified;
    }

    QString destination() const
    {
        return selectedPane.isEmpty() ? focusPane->currentData().toString() : selectedPane;
    }

    QString paneLabel(const Ticket &ticket, int position) const
    {
        auto label = QString("Pane %1 · ").arg(position);
        if (const auto *report = names.report(ticket.target); report && !report->alias.isEmpty())
            label += report->alias + " · ";
        return label + ticket.pane();
    }

    const Ticket *outputTicket(const Parked *row) const
    {
        if (!row || !holdsChecked || offline || !row->notice.isEmpty() || row->pending || !row->sample.verified)
            return nullptr;
        if (!selectedPane.isEmpty()) {
            for (const auto &member : row->members)
                if (member.pane() == selectedPane) return &member;
            return nullptr;
        }
        if (row->members.size() == 1) return &row->members.first();
        if (row != outputRow || outputPane->currentIndex() < 0) return nullptr;
        return &row->members.at(outputPane->currentIndex());
    }

    void updateOutput(const Parked *row)
    {
        // A fixed Search/Activity preview already names a pane. The direct
        // shelf has separate read and landing choices, including for observers.
        const auto *picker = row && selectedPane.isEmpty() && row->members.size() > 1 ? row : nullptr;
        if (picker != outputRow) {
            const QSignalBlocker block(outputPane);
            outputRow = picker;
            outputPane->hidePopup();
            outputPane->clear();
            if (picker) {
                for (const auto &member : picker->members)
                    outputPane->addItem(paneLabel(member, outputPane->count() + 1));
                outputPane->setCurrentIndex(-1);
            }
            outputPane->setVisible(picker);
        }
        outputPane->setEnabled(picker && !offline && picker->notice.isEmpty());
        const auto *ticket = outputTicket(row);
        output->setEnabled(ticket);
        output->setAccessibleDescription(ticket ? "Read only · Pane " + ticket->pane() + " · task:" + ticket->task :
            picker ? "Choose a pane to inspect without recovering this tab." : "No verified pane selected.");
    }

    void showFocusChoice(const Parked *row, bool ready)
    {
        // Search and Activity already have an exact destination. On the direct
        // shelf, never carry a split index from one hold to another.
        if (!editable || !selectedPane.isEmpty() || !row || row->panes.size() < 2) row = nullptr;
        if (row != focusRow) {
            activation.cancel();
            const QSignalBlocker block(focusPane);
            focusRow = row;
            focusPane->clear();
            if (row) {
                focusPane->addItem("Previous selection");
                for (const auto &member : row->members)
                    focusPane->addItem(paneLabel(member, focusPane->count()), member.pane());
            }
        }
        focusPane->setEnabled(ready);
        focusLabel->setVisible(row);
        focusPane->setVisible(row);
    }

    void describe()
    {
        auto *row = selected();
        const bool ready = available(row);
        showFocusChoice(row, ready);
        updateOutput(row);
        updateQuestions(row);
        restore->setEnabled(ready);
        review->setEnabled(ready);
        if (!row) {
            diagram->clear();
            preview->setPlainText(offline ? holdNotice :
                                  firstVisible() ? "Select a tab to review it. No job ended." :
                                  needs->isChecked() && !sampled ? "Questions unknown. Check again or clear Needs you." :
                                  checking ? "Checking parked programs…" : "No matching parked tabs.");
            return;
        }
        const auto pane = destination();
        diagram->setPixmap(map(row->tab, pane).pixmap(144, 88));
        auto text = row->path + '\n';
        if (!row->notice.isEmpty()) text += row->notice + '\n';
        else if (!holdNotice.isEmpty()) text += holdNotice + '\n';
        if (!pane.isEmpty()) {
            text += "Whole tab · Hold " + row->tab["hold"].toObject()["operation"].toString() +
                    "\nSelected pane: " + pane + '\n';
        } else {
            text += "Hold " + row->tab["hold"].toObject()["operation"].toString() + '\n';
        }
        if (!row->sample.observed.isEmpty()) {
            text += (row->pending ? "Previous check · " : "Program check · ") + row->sample.observed + '\n';
            text += row->sample.panes.join('\n');
        } else text += row->panes.join('\n');
        if (row->pending && !offline)
            text += "\nChecking terminal identities…";
        else if (!row->sample.verified)
            text += "\nCould not verify the entire tab. Refresh programs to check again.";
        preview->setPlainText(text);
    }

    QJsonObject choose()
    {
        const auto *row = selected();
        if (!available(row)) return {};
        const auto tab = row->tab;
        auto *source = qobject_cast<QDialog *>(parentWidget());
        if (!acceptLayer(this, source) || (source && !acceptLayer(source))) return {};
        return tab;
    }

    PreviewMap map;
    const WindowNames names;
    const Parked *focusRow = nullptr;
    const Parked *outputRow = nullptr;
    bool holdsChecked = false;
    QComboBox *outputPane = new QComboBox;
    QPushButton *output = new QPushButton("Retained output…");
    QLabel *focusLabel = new QLabel("Focus after recovery");
    QComboBox *focusPane = new QComboBox;
    const QJsonObject owner;
    quint64 revision;
    LayoutWatch watcher;
    QString selectedPane, holdNotice = "Checking the original hold…";
    QLineEdit *query = new LocalField;
    QComboBox *scope = new QComboBox;
    FilteredTree *rows = new FilteredTree;
    QLabel *diagram = new QLabel;
    QPlainTextEdit *preview = new QPlainTextEdit;
    QPushButton *review = new QPushButton("Review End now…"), *restore = new QPushButton("Recover");
    TreePlace returnTop;
    bool restoring = false;
    std::optional<TreePlace> revealedFrom;
    std::optional<SearchFilter::QueryRange> blurredRange;
    ListActivation activation{this, rows, restore};
    VisibleChoice choice{rows, activation};
    QQueue<Lookup> pending;
    QHash<QString, Parked *> byTask;
    QPushButton *check = new QPushButton("Check questions"), *inspect = new QPushButton("Linked questions…");
    QCheckBox *needs = new QCheckBox("Needs you");
    QLabel *questionState = new QLabel("Gents not checked · Separate from deadline review");
    QObject *questionRead = nullptr;
    bool sampled = false, offline = false;
    QPushButton *refresh = new QPushButton("Refresh programs");
    QLabel *progress = new QLabel;
    int checking = 0, failures = 0;
    bool refreshing = false;
    QList<Parked *> timed;
    const bool editable;
    QTimer *countdown = nullptr;
    int due = 0;
};

} // namespace

ShelfClock::~ShelfClock() { stop(); }

void ShelfClock::stop()
{
    if (alarm) {
        alarm->setEnabled(false);
        close(alarm->socket());
        alarm->deleteLater();
        alarm = nullptr;
    }
}

void ShelfClock::watch(QList<quint64> times, Report changed)
{
    deadlines = std::move(times);
    std::sort(deadlines.begin(), deadlines.end());
    report = std::move(changed);
    update();
}

void ShelfClock::update()
{
    const auto now = deadlines.isEmpty() ? std::optional<quint64>(0) : bootMillis();
    if (!now) {
        stop();
        report(std::nullopt);
        return;
    }
    const auto next = std::upper_bound(deadlines.cbegin(), deadlines.cend(), *now);
    if (next == deadlines.cend()) {
        stop();
    } else {
        if (!alarm) {
            const int fd = timerfd_create(CLOCK_BOOTTIME, TFD_NONBLOCK | TFD_CLOEXEC);
            if (fd < 0) {
                report(std::nullopt);
                return;
            }
            alarm = new QSocketNotifier(fd, QSocketNotifier::Read, this);
            connect(alarm, &QSocketNotifier::activated, this, &ShelfClock::update);
        }
        // Rearming an absolute timer also clears any previous expiration.
        itimerspec spec{};
        spec.it_value.tv_sec = *next / 1000;
        spec.it_value.tv_nsec = (*next % 1000) * 1000000;
        if (timerfd_settime(alarm->socket(), TFD_TIMER_ABSTIME, &spec, nullptr) != 0) {
            stop();
            report(std::nullopt);
            return;
        }
    }
    report(Reading{int(next - deadlines.cbegin()), *now});
}

void showShelf(QWidget *parent, const QJsonObject &layout, const QString &space, ShelfAccess access, const Ticket &target,
               const WindowNames &localNames, const LinkedPreview &linked, const PreviewMap &map,
               const std::optional<ShelfReading> &returning, RecoverHold recover, std::function<void(QJsonObject)> end)
{
    new Shelf(parent, layout, space, access, target, localNames, linked, map, returning, std::move(recover), std::move(end));
}
