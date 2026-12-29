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
    ParkDialog(QWidget *parent, const QString &tab, const QString &revision, const QStringList &panes,
               std::function<void(QString)> confirm)
        : QDialog(parent)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("parkDialog");
        setWindowTitle("Park whole tab");
        resize(780, 440);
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
        box->addWidget(note("Parking hides the entire tab and keeps its jobs running. Recover the same layout "
                            "from Parked. A deadline calls for explicit review; it never kills a job."));
        box->addWidget(note(QString("Tab %1 · Revision %2").arg(tab, revision)));
        members->setObjectName("parkMembers");
        members->setAccessibleName("Terminals and observed live descendants");
        members->setHeaderLabels({"Program", "PID", "Activity at review", "Pane"});
        members->setUniformRowHeights(true);
        members->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        members->header()->setStretchLastSection(false);
        members->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        box->addWidget(members, 1);
        box->addWidget(note("Unfinished input stays with the guest. Gentrix cannot infer it from running programs. "
                            "An active writer must release control before the tab can be parked."));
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
            confirm(value);
        });
        cancel->setFocus();
        open();
        load(tab, revision, panes);
    }

private:
    void load(const QString &tab, const QString &revision, const QStringList &panes)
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
        connect(proc, &QProcess::finished, this, [this, collect, tab, revision, panes](int code, QProcess::ExitStatus result) {
            collect();
            if (oversized || result != QProcess::NormalExit || code) {
                const auto detail = QString::fromUtf8(errors).trimmed();
                status->setText(!oversized && result == QProcess::NormalExit && !detail.isEmpty()
                    ? detail : "Review unavailable. Refresh the tab and try again.");
                return;
            }
            const auto data = QJsonDocument::fromJson(output).object();
            const auto seconds = data["seconds"];
            if (data["tab"].toString() != tab || data["revision"].toString() != revision ||
                (!seconds.isNull() && seconds.toInt() < 1) || !present(data["members"].toArray(), panes)) {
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
        proc->start(QCoreApplication::applicationDirPath() + "/gentrix", {"park-review", tab, revision});
    }

    bool present(const QJsonArray &rows, const QStringList &panes)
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
            auto *item = new QTreeWidgetItem(members, {member["program"].toString("Unknown"),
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
            status->setText(index == 3 ? "No review deadline. This tab only." : "Review deadline · This tab only.");
    }

    QTreeWidget *members = new QTreeWidget;
    QLabel *warning = note({}), *status = note("Checking terminals and parking duration…");
    QSpinBox *duration = new QSpinBox;
    QComboBox *unit = new QComboBox;
    QPushButton *park = new QPushButton("Park whole tab");
    QByteArray output, errors;
    bool oversized = false;
};

} // namespace

void reviewPark(QWidget *parent, const QString &tab, const QString &revision, const QStringList &panes,
                std::function<void(QString)> confirm)
{
    new ParkDialog(parent, tab, revision, panes, std::move(confirm));
}
