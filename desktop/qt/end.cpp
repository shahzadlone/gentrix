#include "colors.h"
#include "park.h"
#include "terminal.h"
#include "gentrix.h"

#include <QCheckBox>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QKeyEvent>
#include <QLabel>
#include <QPointer>
#include <QPushButton>
#include <QSocketNotifier>
#include <QSysInfo>
#include <QTimer>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <cerrno>
#include <sys/socket.h>
#include <unistd.h>
#include <utility>

namespace {

class EndDialog final : public QDialog {
public:
    EndDialog(QWidget *parent, const QJsonObject &tab, const QString &space, QWidget *leaf = nullptr,
              PaneReview effect = PaneReview::Stop)
        : QDialog(parent), tab(tab), pane(leaf ? leaf->objectName() : QString()), removing(effect == PaneReview::Remove)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle(removing ? "Remove finished pane?" : leaf ? "Stop one job?" : "End parked tab now?");
        setObjectName("endDialog");
        resize(800, 440);
        deskStyle(this, R"(
            QTreeWidget { background: palette(base); border: 1px solid palette(mid); }
            QHeaderView::section { background: palette(button); padding: 6px; border: none; }
            QPushButton#endConfirm:enabled { background: #742829; color: white; }
            QCheckBox:focus { outline: 1px solid palette(bright-text); }
            QCheckBox::indicator { width: 15px; height: 15px; background: palette(base); border: 1px solid palette(light); }
            QCheckBox::indicator:checked { background: palette(bright-text); border: 3px double palette(base); }
            QLabel#endWarning { color: palette(link-visited); }
        )");
        auto *box = new QVBoxLayout(this);
        auto *path = new QLabel("Local · " + QSysInfo::machineHostName() + " / " + space + "\nTab "
                                + tab["id"].toString() + " · Revision " + tab["revision"].toString());
        if (leaf)
            path->setText(path->text() + "\nPane " + pane + (removing ? " · Only this pane will be removed." :
                          " · This pane stays open. Other jobs are not included."));
        path->setTextFormat(Qt::PlainText);
        path->setWordWrap(true);
        box->addWidget(path);
        members->setObjectName("endMembers");
        members->setAccessibleName("Reviewed processes and results");
        members->setHeaderLabels({"Pane", "Program", "PID", "Frame", "State"});
        members->setRootIsDecorated(false);
        members->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        members->header()->setStretchLastSection(false);
        members->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        box->addWidget(members, 1);
        auto *warning = new QLabel(removing ?
            "This permanently removes the finished pane from the shared tab in every window. "
            "Other panes stay open. No signal is sent and no files are deleted. Cancel and park the tab to keep this layout." : leaf ?
            "Stopping this job may lose unfinished input and unsaved work. Gentrix requests SIGTERM only for "
            "the reviewed process. It does not force a kill." :
            "This cannot be undone. Unfinished input and unsaved work can be lost. "
            "Gentrix requests SIGTERM only for the active leaders listed above. "
            "It does not force a kill or delete files.");
        warning->setObjectName("endWarning");
        warning->setWordWrap(true);
        box->addWidget(warning);
        saved->setObjectName("endSaved");
        saved->setEnabled(false);
        box->addWidget(saved);
        status->setObjectName("endStatus");
        status->setTextFormat(Qt::PlainText);
        status->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        status->setWordWrap(true);
        box->addWidget(status);
        auto *buttons = new QHBoxLayout;
        buttons->addStretch();
        cancel->setObjectName("endCancel");
        cancel->setDefault(true);
        buttons->addWidget(cancel);
        if (removing) {
            confirm->setText("Remove pane");
            saved->setText("I saved any output I need. I understand this cannot be undone.");
            status->setText("Checking this job’s exit, output and control grants…");
        } else if (leaf) {
            confirm->setText("Request SIGTERM");
            saved->setText("I checked this job and saved the work I need.");
            status->setText("Release input to this pane and check the job before confirming. No signal will be sent yet. "
                            "If you cancel after release, choose Resume input to type again.");
            auto *check = new QPushButton("Release input and inspect");
            check->setObjectName("stopInspect");
            check->setAutoDefault(false);
            buttons->addWidget(check);
            connect(check, &QPushButton::clicked, this, [this, check, leaf = QPointer<QWidget>(leaf)] {
                check->hide();
                cancel->setFocus();
                if (!leaf || !canDrainPane(leaf))
                    return finish("Cannot release control. Check size control and the live terminal. No signal sent.");
                status->setText("Checking input delivery and releasing this pane’s writer…");
                drainPane(leaf, [self = QPointer<EndDialog>(this)](bool released) {
                    if (!self || !self->isVisible())
                        return;
                    if (!released)
                        return self->finish("Release not confirmed. Inspect this job before resuming. No signal sent.");
                    self->status->setText("Checking the same pane and foreground job…");
                    self->begin();
                });
            });
        }
        confirm->setObjectName("endConfirm");
        confirm->setAutoDefault(false);
        confirm->setEnabled(false);
        buttons->addWidget(confirm);
        box->addLayout(buttons);
        connect(saved, &QCheckBox::toggled, confirm, &QPushButton::setEnabled);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(confirm, &QPushButton::clicked, this, &EndDialog::submit);
        deadline.setSingleShot(true);
        connect(&deadline, &QTimer::timeout, this, &EndDialog::lost);
        cancel->setFocus();
        open();
        if (!leaf || removing)
            begin();
    }

    ~EndDialog() override { disconnectReview(); }

private:
    void begin()
    {
        const auto scope = pane.isEmpty() ? QJsonDocument(tab) : QJsonDocument(QJsonArray{tab, pane});
        const auto bytes = scope.toJson(QJsonDocument::Compact);
        const auto *data = reinterpret_cast<const uint8_t *>(bytes.constData());
        fd = pane.isEmpty() ? gx_review_end(data, bytes.size()) : gx_review_pane(data, bytes.size(), removing);
        if (fd < 0) {
            lost();
            return;
        }
        watch = new QSocketNotifier(fd, QSocketNotifier::Read, this);
        connect(watch, &QSocketNotifier::activated, this, [this] { receive(); });
        deadline.start(60000);
    }

    void disconnectReview()
    {
        deadline.stop();
        if (watch)
            watch->setEnabled(false);
        if (fd >= 0)
            ::close(std::exchange(fd, -1));
    }

    void reject() override
    {
        if (!sent || fd < 0) {
            disconnectReview();
            QDialog::reject();
        }
    }

    void keyPressEvent(QKeyEvent *key) override
    {
        if (key->key() == Qt::Key_Return || key->key() == Qt::Key_Enter)
            reject();
        else
            QDialog::keyPressEvent(key);
    }

    void finish(const QString &message)
    {
        disconnectReview();
        saved->setEnabled(false);
        confirm->setEnabled(false);
        status->setText(message + (sent ? "\nOperation " + operation : QString()));
        cancel->setText("Close");
        cancel->setEnabled(true);
        cancel->setFocus();
    }

    void lost()
    {
        if (removing)
            finish(sent ? "Removal result unknown. Use gentrix inspect with this operation before taking further action."
                        : "Review expired or unavailable. No removal requested.");
        else if (pane.isEmpty())
            finish(sent ? "End result unknown. Use gentrix inspect with this operation before taking further action."
                        : "Review expired or unavailable. No End sent. Recover and inspect the work first.");
        else
            finish(sent ? "Stop result unknown. Inspect this operation before taking further action."
                        : "Review expired or unavailable. No signal sent. Inspect this job before resuming.");
    }

    void submit()
    {
        if (sent || fd < 0 || !saved->isChecked() || operation.isEmpty())
            return;
        sent = true;
        cancel->setEnabled(false);
        saved->setEnabled(false);
        confirm->setEnabled(false);
        status->setText("Waiting for the keeper · Operation " + operation);
        const auto ack = operation.toLatin1() + '\n';
        if (::send(fd, ack.constData(), ack.size(), MSG_NOSIGNAL) != ack.size() || ::shutdown(fd, SHUT_WR)) {
            lost();
            return;
        }
        deadline.start(15000);
    }

    void receive()
    {
        char buffer[16384];
        while (fd >= 0) {
            const auto n = ::read(fd, buffer, sizeof buffer);
            if (n < 0 && errno == EINTR)
                continue;
            if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK))
                return;
            if (n <= 0 || line.size() + n > 1024 * 1024) {
                lost();
                return;
            }
            line.append(buffer, n);
            if (!line.endsWith('\n'))
                continue;
            const auto data = QJsonDocument::fromJson(line).object();
            line.clear();
            if (data["refused"].isString()) {
                const auto reason = data["refused"].toString();
                if (removing) {
                    finish((sent ? "Removal refused: " : "Review blocked: ") + reason +
                           ". Only a finished split with drained output and no control grants can be removed. "
                           "Refresh and check the job or park the whole tab instead.");
                    return;
                }
                const auto prefix = !sent ? "Review blocked: " : pane.isEmpty() ? "End refused: " : "Stop refused: ";
                finish(prefix + reason + (pane.isEmpty() ? ". Refresh and inspect the original work." :
                       ". Inspect the original job, its children and control grants. Use Resume input if needed."));
            } else if (!sent && operation.isEmpty()) {
                showScope(data);
            } else if (sent && data["operation"].toString() == operation) {
                showResult(data["changed"].toObject());
            } else {
                lost();
            }
            return;
        }
    }

    void showScope(const QJsonObject &data)
    {
        const auto rows = data["members"].toArray();
        operation = data["operation"].toString();
        if (operation.size() != 32 || (pane.isEmpty() ? rows.size() != 1 + tab["splits"].toArray().size() :
                                       rows.size() != 1 || rows.first().toObject()["pane"] != pane)) {
            lost();
            return;
        }
        for (const auto &value : rows) {
            const auto row = value.toObject();
            const auto exit = row["exit"];
            const auto state = exit.isNull() ? QString("Active") : QString("Exited · %1").arg(exit.toInt());
            new QTreeWidgetItem(members, {row["pane"].toString(), row["program"].toString("—"),
                                 QString::number(row["pid"].toInt()), row["frame"].toString(), state});
        }
        status->setText("Review valid for at most 60 seconds. Changed work blocks confirmation. Enter cancels.");
        saved->setEnabled(true);
    }

    void showResult(const QJsonObject &changed)
    {
        if (removing) {
            if (changed["tab"] != tab["id"] || changed["closed"] != pane || changed.contains("stops"))
                return lost();
            members->topLevelItem(0)->setText(4, "Removed");
            finish("Pane removed. The other panes stay open. No signal sent.");
            return;
        }
        const auto stops = changed["stops"].toArray();
        if (changed["tab"] != tab["id"] || stops.size() != members->topLevelItemCount()) {
            lost();
            return;
        }
        for (int i = 0; i < stops.size(); ++i) {
            const auto stop = stops[i].toObject();
            auto *item = members->topLevelItem(i);
            if (item->text(0) != stop["pane"].toString()) {
                lost();
                return;
            }
            item->setText(4, stop["state"].toString());
        }
        if (!pane.isEmpty()) {
            const auto state = members->topLevelItem(0)->text(4);
            finish("Signal: " + state + ". The pane stays open. This does not prove exit. Check gentrix wait "
                   + pane + " 0 --exit. Use Resume input if the job is still running.");
            return;
        }
        const QString state = changed["hold"].isObject() ? "Partial result. Tab remains parked. Inspect each pane."
                                                          : "Tab ended.";
        finish(state + " A requested signal does not prove exit. Use gentrix wait for each pane.");
    }

    const QJsonObject tab;
    const QString pane;
    const bool removing;
    int fd = -1;
    QSocketNotifier *watch = nullptr;
    QTimer deadline;
    QByteArray line;
    QString operation;
    bool sent = false;
    QTreeWidget *members = new QTreeWidget;
    QCheckBox *saved = new QCheckBox("I checked every pane and saved the work I need.");
    QLabel *status = new QLabel("Checking processes and the original hold…");
    QPushButton *cancel = new QPushButton("Cancel"), *confirm = new QPushButton("End now");
};

} // namespace

void reviewEnd(QWidget *parent, const QJsonObject &tab, const QString &space)
{
    new EndDialog(parent, tab, space);
}

void reviewPane(QWidget *leaf, const QJsonObject &tab, const QString &space, PaneReview effect)
{
    new EndDialog(leaf->window(), tab, space, leaf, effect);
}
