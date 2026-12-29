#include "colors.h"
#include "shelf.h"

#include <QComboBox>
#include <QCoreApplication>
#include <QDialog>
#include <QDir>
#include <QHash>
#include <QHeaderView>
#include <QJsonArray>
#include <QJsonDocument>
#include <QLabel>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QProcess>
#include <QPushButton>
#include <QQueue>
#include <QShortcut>
#include <QSignalBlocker>
#include <QSysInfo>
#include <QTimer>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <climits>
#include <ctime>
#include <utility>

namespace {

struct Parked final : QTreeWidgetItem {
    using QTreeWidgetItem::QTreeWidgetItem;
    QJsonObject tab;
    QString path, terms;
    QStringList panes, programs;
    quint64 deadline = 0;
    bool here = false, verified = true;
    int pending = 0, exited = 0;
};

struct Lookup {
    Parked *row;
    int index;
    QJsonObject target;
};

class Shelf final : public QDialog {
public:
    Shelf(QWidget *parent, const QJsonObject &layout, const QString &space,
          const std::function<QIcon(const QJsonObject &)> &map,
          std::function<void(QJsonObject)> recover, std::function<void(QJsonObject)> end)
        : QDialog(parent), map(map)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("shelfDialog");
        setWindowTitle("Parked tabs · Local · " + QSysInfo::machineHostName());
        resize(880, 520);
        deskStyle(this, R"(
            QLineEdit, QComboBox, QTreeWidget { background: palette(base); border: 1px solid palette(mid);
                padding: 6px; selection-background-color: palette(highlight); selection-color: palette(highlighted-text); }
            QLineEdit:focus, QComboBox:focus, QTreeWidget:focus { border-color: palette(bright-text); }
            QTreeWidget::item { padding: 5px; }
            QTreeWidget::item:selected { background: palette(highlight); color: palette(highlighted-text); }
            QHeaderView::section { background: palette(button); border: none; padding: 6px; }
            QPushButton#shelfRecover:enabled { background: palette(alternate-base); color: palette(link); }
            QPushButton#shelfEnd:enabled { color: palette(link-visited); }
        )");
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(16, 14, 16, 14);
        auto *search = new QHBoxLayout;
        query->setObjectName("shelfQuery");
        query->setAccessibleName("Search parked tabs");
        query->setPlaceholderText("Host, space, tab, pane, task or program");
        query->setClearButtonEnabled(true);
        search->addWidget(query, 1);
        scope->setObjectName("shelfScope");
        scope->setAccessibleName("Parked tab scope");
        scope->addItems({"This space", "All parked"});
        search->addWidget(scope);
        box->addLayout(search);
        rows->setObjectName("shelfResults");
        rows->setAccessibleName("Parked tabs on this machine");
        rows->setHeaderLabels({"Space / Tab", "Programs", "Terminals", "Duration", "Review"});
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        rows->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        rows->header()->setSectionResizeMode(1, QHeaderView::Stretch);
        box->addWidget(rows, 1);
        auto *panel = new QHBoxLayout;
        diagram->setObjectName("shelfMap");
        diagram->setAccessibleName("Parked split layout");
        panel->addWidget(diagram);
        preview->setObjectName("shelfPreview");
        preview->setAccessibleName("Selected tab and terminal observations");
        preview->setReadOnly(true);
        preview->setMaximumHeight(175);
        panel->addWidget(preview, 1);
        box->addLayout(panel);
        auto *actions = new QHBoxLayout;
        actions->addWidget(new QLabel("Deadlines call for review. They never end a job."));
        actions->addStretch();
        review->setObjectName("shelfEnd");
        review->setAccessibleName("Review End now for selected tab");
        review->setAccessibleDescription("Review ending the selected tab. A separate confirmation is required.");
        review->setAutoDefault(false);
        actions->addWidget(review);
        auto *cancel = new QPushButton("Cancel");
        cancel->setObjectName("shelfCancel");
        cancel->setAutoDefault(false);
        actions->addWidget(cancel);
        restore->setObjectName("shelfRecover");
        restore->setAccessibleName("Recover selected tab");
        restore->setAccessibleDescription("Recover the selected tab and its entire split layout");
        restore->setDefault(true);
        actions->addWidget(restore);
        box->addLayout(actions);

        populate(layout, space);
        connect(scope, &QComboBox::currentIndexChanged, this, &Shelf::filter);
        connect(query, &QLineEdit::textChanged, this, &Shelf::filter);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &Shelf::describe);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(restore, &QPushButton::clicked, this, [this, recover = std::move(recover)] { choose(recover); });
        connect(review, &QPushButton::clicked, this, [this, end = std::move(end)] { choose(end); });
        // Views can consume Return before the dialog's default button sees it.
        for (const auto key : {Qt::Key_Return, Qt::Key_Enter}) {
            auto *shortcut = new QShortcut(QKeySequence(key), this);
            shortcut->setAutoRepeat(false);
            connect(shortcut, &QShortcut::activated, restore, &QPushButton::click);
        }
        filter();
        query->setFocus();
        open();
        // Limit concurrent process observations, even for a large split tree.
        next();
        next();
    }

private:
    void populate(const QJsonObject &layout, const QString &space)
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
            if (!tab["hold"].isObject() || tab.contains("end"))
                continue;
            const auto hold = tab["hold"].toObject();
            const auto id = tab["id"].toString();
            const auto owner = tab["space"].toString(home);
            const auto name = names.value(owner);
            auto *row = new Parked(rows);
            ++checking;
            row->tab = tab;
            row->here = owner == space;
            hasLocal |= row->here;
            row->path = local + " / " + name + " / " + id;
            row->terms = row->path + "\nspace:" + owner + "\ntab:" + id;
            row->setText(0, name + " / " + id.left(10));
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
                row->verified &= !task.isEmpty() && target["instance"] == layout["instance"];
                row->terms += "\npane:" + pane + "\nrun:" + run + "\ntask:" + task;
                pending.enqueue({row, row->pending++, target});
                row->panes << "Pane: " + pane + " · " + (task.isEmpty() ? "Task unavailable" : "task:" + task);
            };
            add(tab["root"].toObject());
            for (const auto &branch : tab["splits"].toArray())
                add(branch.toObject()["target"].toObject());
        }
        scope->setCurrentIndex(hasLocal ? 0 : 1);
        if (!timed.isEmpty()) {
            auto *timer = new QTimer(this);
            connect(timer, &QTimer::timeout, this, &Shelf::deadlines);
            deadlines();
            timer->start(1000);
        }
    }

    void deadlines()
    {
        timespec time{};
        const bool known = clock_gettime(CLOCK_BOOTTIME, &time) == 0;
        const quint64 now = quint64(time.tv_sec) * 1000 + time.tv_nsec / 1000000;
        for (auto *row : std::as_const(timed)) {
            if (!known)
                row->setText(4, "Time unavailable");
            else if (row->deadline <= now)
                row->setText(4, "Needs review");
            else {
                const auto seconds = (row->deadline - now + 999) / 1000;
                row->setText(4, QString("%1:%2 left").arg(seconds / 60).arg(seconds % 60, 2, 10, QChar('0')));
            }
        }
    }

    // Unlike `list`, `jobs` supplies keeper-observed executable basenames
    // alongside Status. Never read a terminal, argv or a bare PID from /proc.
    void next()
    {
        if (pending.isEmpty() || !isVisible())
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
        proc->start(QCoreApplication::applicationDirPath() + "/gentrix", {"jobs", job.target["pane"].toString()});
    }

    void observed(const Lookup &job, const QJsonObject &data)
    {
        if (!isVisible())
            return;
        auto *row = job.row;
        auto &detail = row->panes[job.index];
        const auto status = data["status"].toObject();
        const auto grants = status["grants"].toObject();
        const auto exit = status["exit"];
        const auto pid = status["pid"].toInt();
        if (status["target"] != job.target || pid <= 0 || !status["eof"].isBool() ||
            (!exit.isNull() && exit.toInteger(LLONG_MIN) != exit.toInt())) {
            row->verified = false;
            detail += "\n  Terminal evidence unavailable";
        } else {
            if (!exit.isNull()) {
                ++row->exited;
                detail += QString("\n  Leader exited (%1) · ").arg(exit.toInt())
                    + (status["eof"].toBool() ? "Output drained" : "Output still open")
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
                row->programs.append(programs);
                row->terms += "\n" + programs.join('\n');
            }
            if (status["eof"].toBool() && exit.isNull())
                detail += " · Output closed";
            if (!grants["writer"].toObject()["owner"].isNull()
                || !grants["size"].toObject()["owner"].isNull()) {
                row->verified = false;
                detail += " · Terminal state changed";
            }
        }
        if (--row->pending == 0) {
            --checking;
            row->programs.removeDuplicates();
            row->setText(1, row->programs.isEmpty() ? "—" : row->programs.join(", "));
            row->setText(2, !row->verified ? "Unavailable" : row->exited ? QString("%1 exited").arg(row->exited)
                : QString("%1 pane%2").arg(row->panes.size()).arg(row->panes.size() == 1 ? "" : "s"));
            if (row == selected())
                describe();
            else if (row->isHidden() && !query->text().isEmpty())
                filter();
            else if (!checking && !selected())
                describe();
        }
        next();
    }

    void filter()
    {
        const QSignalBlocker block(rows);
        const auto text = query->text().trimmed();
        Parked *first = nullptr;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = static_cast<Parked *>(rows->topLevelItem(i));
            row->setHidden((!scope->currentIndex() && !row->here) || !row->terms.contains(text, Qt::CaseInsensitive));
            if (!first && !row->isHidden())
                first = row;
        }
        if (!selected())
            rows->setCurrentItem(first, 0, QItemSelectionModel::ClearAndSelect);
        describe();
    }

    Parked *selected() const
    {
        auto *row = static_cast<Parked *>(rows->currentItem());
        return row && row->isSelected() && !row->isHidden() ? row : nullptr;
    }

    void describe()
    {
        auto *row = selected();
        const bool ready = row && !row->pending && row->verified;
        restore->setEnabled(ready);
        review->setEnabled(ready);
        if (!row) {
            diagram->clear();
            preview->setPlainText(checking ? "Checking parked programs…" : "No matching parked tabs.");
            return;
        }
        diagram->setPixmap(map(row->tab).pixmap(144, 88));
        auto text = row->path + "\n" + row->panes.join('\n');
        if (row->pending)
            text += "\nChecking terminal identities…";
        else if (!row->verified)
            text += "\nCould not verify the entire tab. Refresh the desk and reopen Parked.";
        preview->setPlainText(text);
    }

    void choose(const std::function<void(QJsonObject)> &action)
    {
        const auto *row = selected();
        if (!row || row->pending || !row->verified)
            return;
        const auto tab = row->tab;
        accept();
        action(tab);
    }

    std::function<QIcon(const QJsonObject &)> map;
    QLineEdit *query = new QLineEdit;
    QComboBox *scope = new QComboBox;
    QTreeWidget *rows = new QTreeWidget;
    QLabel *diagram = new QLabel;
    QPlainTextEdit *preview = new QPlainTextEdit;
    QPushButton *review = new QPushButton("Review End now…"), *restore = new QPushButton("Recover");
    QQueue<Lookup> pending;
    int checking = 0;
    QList<Parked *> timed;
};

} // namespace

void showShelf(QWidget *parent, const QJsonObject &layout, const QString &space,
               const std::function<QIcon(const QJsonObject &)> &map,
               std::function<void(QJsonObject)> recover, std::function<void(QJsonObject)> end)
{
    new Shelf(parent, layout, space, map, std::move(recover), std::move(end));
}
