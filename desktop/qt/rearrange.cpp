#include "colors.h"
#include "layout_preview.h"
#include "rearrange.h"

#include <QComboBox>
#include <QCoreApplication>
#include <QDialog>
#include <QDir>
#include <QGridLayout>
#include <QHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QLabel>
#include <QProcess>
#include <QPushButton>
#include <QRegularExpression>
#include <QSet>
#include <QTimer>
#include <QVBoxLayout>
#include <utility>

namespace {

QLabel *note(const QString &text)
{
    auto *label = new QLabel(text);
    label->setTextFormat(Qt::PlainText);
    label->setWordWrap(true);
    return label;
}

class ArrangementDialog final : public QDialog {
public:
    ArrangementDialog(QWidget *parent, const QJsonObject &tab, const QString &pane, const QString &initial,
                      const std::function<QIcon(const QJsonObject &, const QString &)> &diagram,
                      std::function<void(QStringList)> apply)
        : QDialog(parent), tab(tab), pane(pane), diagram(diagram)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("arrangeDialog");
        setWindowTitle("Rearrange panes");
        connect(this, &QDialog::finished, parent, [parent] { parent->setFocus(); });
        deskStyle(this, R"(
            QComboBox { background: palette(base); border: 1px solid palette(mid); padding: 5px;
                selection-background-color: palette(highlight); selection-color: palette(highlighted-text); }
            QComboBox:focus { border-color: palette(bright-text); }
            QPushButton#arrangeApply:enabled { background: palette(highlight); color: palette(highlighted-text); font-weight: 600; }
            QPushButton:focus { border: 2px solid white; }
        )");
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(18, 16, 18, 16);
        box->setSpacing(10);
        box->addWidget(note(QString("Tab %1 · Revision %2").arg(tab["id"].toString(), tab["revision"].toString())));
        box->addWidget(note("Highlighted pane · " + pane));

        auto *fields = new QGridLayout;
        box->addLayout(fields);
        const auto field = [fields](int row, const QString &name, const QString &title, QComboBox *control) {
            auto *label = new QLabel(title);
            label->setBuddy(control);
            control->setObjectName(name);
            control->setAccessibleName(QString(title).remove('&'));
            fields->addWidget(label, row, 0);
            fields->addWidget(control, row, 1);
        };
        field(0, "arrangeChoice", "&Action", choice);
        choice->addItem("Rotate tab clockwise", "rotate");
        choice->addItem("Swap with target pane", "swap");
        choice->addItem("Place next to target pane", "place");
        choice->addItem("Undo shared arrangement", "undo");
        choice->addItem("Redo shared arrangement", "redo");
        choice->setCurrentIndex(choice->findData(initial));
        field(1, "arrangeSide", "&Side", side);
        side->addItem("Left of target", "left");
        side->addItem("Right of target", "right");
        side->addItem("Above target", "above");
        side->addItem("Below target", "below");
        field(2, "arrangeTarget", "&Target pane", target);
        fields->setColumnStretch(1, 1);
        targetMap->setFixedSize(54, 32);
        targetMap->setAccessibleName("Target pane location before the change");
        fields->addWidget(targetMap, 2, 2);
        const auto add = [this](const QJsonObject &member) {
            const auto id = member["pane"].toString();
            members.insert(id, member);
            if (id != this->pane)
                target->addItem(id, id);
        };
        add(tab["root"].toObject());
        for (const auto &value : tab["splits"].toArray())
            add(value.toObject()["target"].toObject());

        auto *maps = new QGridLayout;
        box->addLayout(maps);
        const auto drawing = [maps](int column, const QString &name, const QString &caption, QLabel *map) {
            map->setObjectName(name);
            map->setAccessibleName(caption + " rearrangement");
            map->setFixedSize(216, 128);
            maps->addWidget(new QLabel(caption), 0, column, Qt::AlignCenter);
            maps->addWidget(map, 1, column, Qt::AlignCenter);
        };
        auto *before = new QLabel;
        drawing(0, "arrangeBefore", "Before", before);
        drawing(1, "arrangePreview", "After", preview);
        before->setPixmap(diagram(tab, pane).pixmap(before->size()));
        status->setObjectName("arrangeStatus");
        box->addWidget(status);
        auto *buttons = new QHBoxLayout;
        box->addLayout(buttons);
        buttons->addWidget(copy);
        buttons->addStretch();
        auto *cancel = new QPushButton("Cancel");
        cancel->setObjectName("arrangeCancel");
        cancel->setDefault(true);
        buttons->addWidget(cancel);
        confirm->setObjectName("arrangeApply");
        confirm->setAutoDefault(false);
        confirm->setEnabled(false);
        buttons->addWidget(confirm);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        activation.bind(confirm, [this, apply = std::move(apply)] {
            auto args = std::move(reviewed);
            if (acceptLayer(this)) apply(std::move(args));
        });
        for (auto *control : {choice, side, target})
            connect(control, &QComboBox::currentIndexChanged, this, &ArrangementDialog::review);
        cancel->setFocus();
        open();
        review();
    }

private:
    // Only the adjacent client computes the transformation. Require a replayable
    // tree containing exactly the same occupants at the next tab revision.
    bool matches(const QJsonObject &after) const
    {
        const auto next = tab["revision"].toString().toULongLong() + 1;
        if (!next || after.size() != tab.size() || after["id"] != tab["id"] || after["space"] != tab["space"] ||
            after["hold"] != tab["hold"] || after["end"] != tab["end"] ||
            after["revision"].toString() != QString::number(next))
            return false;
        QSet<QString> seen;
        QSet<quint64> forks;
        const auto visit = [this, &seen](const QJsonObject &member) {
            const auto id = member["pane"].toString();
            if (id.isEmpty() || seen.contains(id) || members.value(id) != member)
                return false;
            seen.insert(id);
            return true;
        };
        if (!visit(after["root"].toObject()))
            return false;
        for (const auto &value : after["splits"].toArray()) {
            const auto branch = value.toObject();
            const auto fork = branch["fork"].toString().toULongLong();
            if (branch.size() != 4 || !seen.contains(branch["anchor"].toString()) ||
                side->findData(branch["side"].toString()) < 0 || fork < 2 || fork > next ||
                branch["fork"].toString() != QString::number(fork) || forks.contains(fork) ||
                !visit(branch["target"].toObject()))
                return false;
            forks.insert(fork);
        }
        return seen.size() == members.size();
    }

    void review()
    {
        activation.cancel();
        copy->reset();
        confirm->setEnabled(false);
        reviewed.clear();
        preview->clear();
        if (auto *old = std::exchange(active, nullptr))
            old->kill();
        const auto action = choice->currentData().toString();
        const bool history = action == "undo" || action == "redo";
        const bool targeted = action == "swap" || action == "place";
        target->setEnabled(targeted);
        side->setEnabled(action == "place");
        targetMap->clear();
        if (!target->count() || !members.contains(pane)) {
            status->setText("Select a tab with at least two panes.");
            return;
        }
        QJsonObject fields{{"kind", action}};
        QStringList args{"arrange", tab["id"].toString(), tab["revision"].toString(), action};
        if (targeted) {
            const auto other = target->currentData().toString();
            targetMap->setPixmap(diagram(tab, other).pixmap(targetMap->size()));
            args << pane;
            if (action == "place") {
                fields["pane"] = pane;
                fields["anchor"] = other;
                fields["side"] = side->currentData().toString();
                args << fields["side"].toString();
            } else {
                fields["first"] = pane;
                fields["second"] = other;
            }
            args << other;
        }
        const auto read = LayoutPreview::observation(tab, history ? "pane.arrange_history" : "pane.arrange", fields);
        const auto instance = tab["root"].toObject()["instance"].toObject();
        args << "--instance" << instance["boot"].toString() << instance["keeper"].toString();
        status->setText(history ? "Checking shared arrangement history…" : "Checking layout…");
        // Application ownership lets cancellation reap the process asynchronously.
        // Only the current reader can publish a preview and its exact command.
        auto *proc = new QProcess(QCoreApplication::instance());
        active = proc;
        proc->setWorkingDirectory(QDir::homePath());
        diagnostic.clear();
        connect(proc, &QProcess::readyReadStandardError, this, [this, proc] {
            if (active == proc) {
                diagnostic += proc->readAllStandardError();
                if (diagnostic.size() > 4096)
                    proc->kill();
            }
        });
        connect(this, &QObject::destroyed, proc, &QProcess::kill);
        connect(proc, &QProcess::finished, proc, &QObject::deleteLater);
        connect(proc, &QProcess::errorOccurred, proc, [proc](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart)
                proc->deleteLater();
        });
        connect(proc, &QProcess::errorOccurred, this, [this, proc](QProcess::ProcessError) {
            if (active == proc) {
                active = nullptr;
                status->setText("Preview unavailable. Refresh the tab and try again.");
            }
        });
        constexpr int limit = 512 * 1024;
        connect(proc, &QProcess::readyReadStandardOutput, proc, [proc] {
            if (proc->bytesAvailable() > limit)
                proc->kill();
        });
        connect(proc, &QProcess::finished, this, [this, proc, args, history, read](int code, QProcess::ExitStatus result) mutable {
            if (active != proc)
                return;
            active = nullptr;
            const auto &action = args.at(3);
            if (code || result != QProcess::NormalExit || proc->bytesAvailable() > limit || diagnostic.size() > 4096) {
                const auto reason = diagnostic.trimmed();
                if (history && reason == "gentrix: Missing")
                    status->setText("No shared arrangement to " + action + " in this tab.");
                else if (history && reason == "gentrix: Unsupported")
                    status->setText("Shared arrangement history is unavailable with this keeper.");
                else if (reason == "gentrix: Stale")
                    status->setText("The tab changed. Refresh and review again.");
                else if (reason == "gentrix: Conflict")
                    status->setText("This tab is parked. Recover it before rearranging.");
                else if (reason == "gentrix: StorageBlocked")
                    status->setText("Storage is blocked. Arrangements are unavailable.");
                else
                    status->setText("Preview unavailable. Refresh the tab and try again.");
                return;
            }
            const auto data = QJsonDocument::fromJson(proc->readAllStandardOutput()).object();
            const auto after = data["after"].toObject();
            if (data["before"].toObject() != tab || !matches(after)) {
                status->setText("Tab changed or preview incomplete. Refresh the tab and review again.");
                return;
            }
            if (history) {
                static const QRegularExpression operation("\\A(?!0{32})[0-9a-f]{32}\\z");
                const auto source = data["source"].toString();
                const int undo = data["undoDepth"].toInt(-1), redo = data["redoDepth"].toInt(-1);
                if (data["direction"] != action || !operation.match(source).hasMatch() ||
                    undo < 0 || redo < 0 || undo > 16 || redo > 16 - undo || !(action == "undo" ? undo : redo)) {
                    status->setText("Cannot verify the shared arrangement. Refresh and review again.");
                    return;
                }
                status->setText(QString("Shared history now · Undo: %1 · Redo: %2\nOriginal operation: %3\n"
                                        "The layout changes in all windows. Divider proportions stay local.")
                                    .arg(undo).arg(redo).arg(source));
                args.insert(4, source);
            } else {
                status->setText("Apply changes only this tab’s layout. No programs will start or stop.");
            }
            preview->setPixmap(diagram(after, pane).pixmap(preview->size()));
            copy->verified(read);
            reviewed = std::move(args);
            confirm->setEnabled(true);
        });
        QTimer::singleShot(10000, proc, &QProcess::kill);
        proc->start(QCoreApplication::applicationDirPath() + "/gentrix", {"observe"});
        proc->write(read);
        proc->closeWriteChannel();
    }

    const QJsonObject tab;
    const QString pane;
    const std::function<QIcon(const QJsonObject &, const QString &)> diagram;
    QHash<QString, QJsonObject> members;
    QComboBox *choice = new QComboBox, *side = new QComboBox, *target = new QComboBox;
    QLabel *targetMap = new QLabel, *preview = new QLabel, *status = note({});
    QPushButton *confirm = new QPushButton("Apply");
    ButtonActivation activation{this};
    LayoutPreview *copy = new LayoutPreview(activation);
    QProcess *active = nullptr;
    QByteArray diagnostic;
    QStringList reviewed;
};

} // namespace

void reviewArrangement(QWidget *parent, const QJsonObject &tab, const QString &pane, const QString &initial,
                       const std::function<QIcon(const QJsonObject &, const QString &)> &diagram,
                       std::function<void(QStringList)> apply)
{
    new ArrangementDialog(parent, tab, pane, initial, diagram, std::move(apply));
}
