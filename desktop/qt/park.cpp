#include "colors.h"
#include "park.h"

#include <QComboBox>
#include <QCoreApplication>
#include <QDialog>
#include <QDir>
#include <QHeaderView>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QProcess>
#include <QPushButton>
#include <QSet>
#include <QSpinBox>
#include <QTimer>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <climits>
#include <utility>

namespace {

QLabel *note(const QString &text)
{
    auto *label = new QLabel(text);
    label->setTextFormat(Qt::PlainText);
    label->setWordWrap(true);
    return label;
}

bool validProcess(const QJsonObject &process)
{
    const auto name = process["program"];
    return process["pid"].toInt() > 0 && (name.isNull() || !name.toString().isEmpty());
}

class ParkDialog final : public QDialog {
public:
    ParkDialog(QWidget *parent, ParkScope selection, ParkConfirmed confirm)
        : QDialog(parent), scope(std::move(selection))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("parkDialog");
        const bool group = scope.tabs.size() > 1;
        if (group)
            park->setText(QString("Park %1 tabs").arg(scope.tabs.size()));
        setWindowTitle(park->text());
        resize(780, group ? 540 : 440);
        deskStyle(this, R"(
            QTreeWidget, QSpinBox, QComboBox { background: palette(base); border: 1px solid palette(mid);
                padding: 5px; selection-background-color: palette(highlight); selection-color: palette(highlighted-text); }
            QTreeWidget:focus, QSpinBox:focus, QComboBox:focus { border-color: palette(bright-text); }
            QHeaderView::section { background: palette(button); padding: 6px; border: none; }
            QPushButton#parkConfirm:enabled { background: palette(alternate-base); color: palette(link); }
            QLabel#parkWarning { color: palette(link-visited); }
        )");
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(16, 14, 16, 14);
        if (group) {
            box->addWidget(note(QString("Park %1 whole tabs together or none. Jobs keep running. "
                                        "Recover each tab separately from Parked. A deadline never kills a job.").arg(scope.tabs.size())));
            box->addWidget(note("Local space " + scope.source + " · Layout " + scope.layout +
                                (scope.empties ? " · This will leave the space empty." : " · Other tabs stay visible.")));
        } else {
            box->addWidget(note("Parking hides the entire tab and keeps its jobs running. Recover the same layout "
                                "from Parked. A deadline calls for explicit review; it never kills a job."));
            const auto &tab = scope.tabs.first();
            box->addWidget(note(QString("Tab %1 · Revision %2").arg(tab.id, tab.revision)));
        }
        members->setObjectName("parkMembers");
        members->setAccessibleName("Terminals and observed live descendants");
        members->setHeaderLabels({"Program", "PID", "Activity at review", "Pane"});
        members->setUniformRowHeights(true);
        members->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        members->header()->setStretchLastSection(false);
        members->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        box->addWidget(members, 1);
        box->addWidget(note("Unfinished input stays with the guest. Confirming releases this window’s writers "
                            "for the listed terminals. Another writer can block parking even after release."));
        warning->setObjectName("parkWarning");
        warning->hide();
        box->addWidget(warning);
        box->addWidget(status);

        auto *row = new QHBoxLayout;
        row->addWidget(new QLabel("Park for"));
        duration->setObjectName("parkDuration");
        duration->setAccessibleName("Parking duration");
        duration->setRange(1, INT_MAX);
        duration->setEnabled(false);
        row->addWidget(duration);
        unit->setObjectName("parkUnit");
        unit->setAccessibleName("Parking duration unit");
        unit->addItems({"Seconds", "Minutes", "Hours", "Unlimited"});
        unit->setEnabled(false);
        row->addWidget(unit);
        row->addStretch();
        auto *cancel = new QPushButton("Cancel");
        cancel->setObjectName("parkCancel");
        cancel->setDefault(true);
        row->addWidget(cancel);
        park->setObjectName("parkConfirm");
        park->setAutoDefault(false);
        park->setEnabled(false);
        row->addWidget(park);
        box->addLayout(row);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(park, &QPushButton::clicked, this, [this, confirm = std::move(confirm)] {
            const auto index = unit->currentIndex();
            const auto value = index == 3 ? QStringLiteral("unlimited") : QString::number(duration->value())
                + (index == 1 ? "m" : index == 2 ? "h" : "");
            accept();
            confirm(scope, value);
        });
        cancel->setFocus();
        open();
        load();
    }

private:
    void load()
    {
        // Cancelling a preview must not synchronously wait for the child.
        auto *proc = new QProcess(QCoreApplication::instance());
        proc->setWorkingDirectory(QDir::homePath());
        proc->setStandardInputFile(QProcess::nullDevice());
        connect(this, &QObject::destroyed, proc, &QProcess::kill);
        connect(proc, &QProcess::finished, proc, &QObject::deleteLater);
        connect(proc, &QProcess::errorOccurred, proc, [proc](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart)
                proc->deleteLater();
        });
        connect(proc, &QProcess::errorOccurred, this, [this](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart)
                status->setText("Could not start the adjacent gentrix client. Nothing parked.");
        });
        const auto collect = [this, proc] {
            const auto out = proc->readAllStandardOutput();
            const auto err = proc->readAllStandardError();
            if (output.size() + out.size() > 512 * 1024 || errors.size() + err.size() > 4096) {
                oversized = true;
                proc->kill();
                return;
            }
            output += out;
            errors += err;
        };
        connect(proc, &QProcess::readyReadStandardOutput, this, collect);
        connect(proc, &QProcess::readyReadStandardError, this, collect);
        connect(proc, &QProcess::finished, this, [this, collect](int code, QProcess::ExitStatus result) {
            collect();
            if (oversized || result != QProcess::NormalExit || code) {
                const auto detail = QString::fromUtf8(errors).trimmed();
                status->setText(!oversized && result == QProcess::NormalExit && !detail.isEmpty()
                    ? detail : "Review unavailable. Refresh the tab and try again.");
                return;
            }
            const auto data = QJsonDocument::fromJson(output).object();
            const auto seconds = data["seconds"];
            if ((!seconds.isNull() && seconds.toInt() < 1) || !present(data)) {
                members->clear();
                status->setText("Tab changed or review incomplete. Refresh the tab and review again.");
                return;
            }
            if (errors.contains("Profile rejected (") && errors.contains("last approved")) {
                warning->setText("Profile rejected. The starting duration is from the last approved profile.");
                warning->show();
            }
            if (seconds.isNull())
                unit->setCurrentIndex(3);
            else
                duration->setValue(seconds.toInt());
            unit->setEnabled(true);
            connect(unit, &QComboBox::currentIndexChanged, this, &ParkDialog::updateDuration);
            connect(duration, &QSpinBox::valueChanged, this, &ParkDialog::updateDuration);
            updateDuration();
        });
        QTimer::singleShot(10000, proc, &QProcess::kill);
        const auto command = scope.tabs.size() == 1 ? "park-review" : "park-tabs-review";
        proc->start(QCoreApplication::applicationDirPath() + "/gentrix", QStringList{command} + scope.pairs());
    }

    bool present(const QJsonObject &data)
    {
        const bool group = scope.tabs.size() > 1;
        if (group && (data["instance"] != scope.instance || data["source"] != scope.source ||
                      data["layout"] != scope.layout || data["emptiesSource"] != QJsonValue(scope.empties)))
            return false;
        const auto reviewed = group ? data["tabs"].toArray() : QJsonArray{data};
        if (reviewed.size() != scope.tabs.size())
            return false;
        for (int i = 0; i < reviewed.size(); ++i) {
            const auto &tab = scope.tabs.at(i);
            const auto entry = reviewed.at(i).toObject();
            if (entry["tab"] != tab.id || entry["revision"] != tab.revision)
                return false;
            auto *root = members->invisibleRootItem();
            if (group) {
                root = new QTreeWidgetItem(members, {QString("Tab %1 · Revision %2").arg(tab.id, tab.revision)});
                root->setFirstColumnSpanned(true);
                root->setExpanded(true);
            }
            if (!presentMembers(root, entry["members"].toArray(), tab.panes))
                return false;
        }
        return true;
    }

    bool presentMembers(QTreeWidgetItem *root, const QJsonArray &rows, const QStringList &panes)
    {
        QSet<QString> remaining(panes.cbegin(), panes.cend());
        if (rows.isEmpty() || rows.size() != panes.size() || remaining.size() != panes.size())
            return false;
        for (const auto &value : rows) {
            const auto member = value.toObject();
            const auto pane = member["pane"].toString();
            const auto exit = member["exit"];
            const auto children = member["children"].toArray();
            const auto count = member["descendants"].toInt(-1);
            if (!remaining.remove(pane) || !validProcess(member) || !member["writer"].isBool() ||
                !member["incomplete"].isBool() || (!exit.isNull() && exit.toInteger(LLONG_MIN) != exit.toInt()) ||
                !member["children"].isArray() || count < children.size() || children.size() > 4)
                return false;
            QStringList activity;
            if (!exit.isNull())
                activity << QString("Leader exited (%1)").arg(exit.toInt());
            else if (!count)
                activity << "No live children observed";
            else
                activity << QString("%1 live descendant%2").arg(count).arg(count == 1 ? "" : "s");
            if (count > children.size())
                activity << QString("showing %1").arg(children.size());
            if (member["incomplete"].toBool())
                activity << "incomplete observation";
            if (member["writer"].toBool())
                activity << "active writer";
            auto *item = new QTreeWidgetItem(root, {member["program"].toString("Unknown"),
                QString::number(member["pid"].toInt()), activity.join(" · "), pane});
            for (const auto &child : children) {
                const auto process = child.toObject();
                if (!validProcess(process))
                    return false;
                new QTreeWidgetItem(item, {process["program"].toString("Unknown"),
                    QString::number(process["pid"].toInt()), "Live descendant"});
            }
            item->setExpanded(true);
        }
        return true;
    }

    void updateDuration()
    {
        const auto index = unit->currentIndex();
        duration->setEnabled(index != 3);
        const int maximum = INT_MAX / (index == 2 ? 3600 : index == 1 ? 60 : 1);
        park->setEnabled(duration->value() <= maximum);
        if (!park->isEnabled())
            status->setText(QString("Enter a whole number from 1 to %1 for this unit.").arg(maximum));
        else
            status->setText(QString(index == 3 ? "No review deadline. " : "Review deadline · ") +
                            (scope.tabs.size() == 1 ? "This tab only." : "Selected tabs only."));
    }

    const ParkScope scope;
    QTreeWidget *members = new QTreeWidget;
    QLabel *warning = note({}), *status = note("Checking terminals and parking duration…");
    QSpinBox *duration = new QSpinBox;
    QComboBox *unit = new QComboBox;
    QPushButton *park = new QPushButton("Park whole tab");
    QByteArray output, errors;
    bool oversized = false;
};

} // namespace

QStringList ParkScope::pairs() const
{
    QStringList result;
    result.reserve(2 * tabs.size());
    for (const auto &tab : tabs)
        result << tab.id << tab.revision;
    return result;
}

QStringList ParkScope::command(const QString &duration) const
{
    if (tabs.size() == 1)
        return {"park", tabs.first().id, tabs.first().revision, duration};
    return QStringList{"park-tabs", instance["boot"].toString(), instance["keeper"].toString(),
                       source, layout, duration} + pairs();
}

void reviewPark(QWidget *parent, ParkScope scope, ParkConfirmed confirm)
{
    new ParkDialog(parent, std::move(scope), std::move(confirm));
}
