#include "colors.h"
#include "park.h"
#include "gentrix.h"

#include <QCheckBox>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QKeyEvent>
#include <QLabel>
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
    EndDialog(QWidget *parent, const QJsonObject &tab, const QString &space)
        : QDialog(parent), tab(tab)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle("End parked tab now?");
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
        auto *warning = new QLabel("This cannot be undone. Unfinished input and unsaved work can be lost. "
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
        const auto bytes = QJsonDocument(tab).toJson(QJsonDocument::Compact);
        fd = gx_review_end(reinterpret_cast<const uint8_t *>(bytes.constData()), bytes.size());
        if (fd < 0) {
            lost();
            return;
        }
        watch = new QSocketNotifier(fd, QSocketNotifier::Read, this);
        connect(watch, &QSocketNotifier::activated, this, [this] { receive(); });
        deadline.start(60000);
    }

    ~EndDialog() override { disconnectReview(); }

private:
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
        finish(sent ? "End result unknown. Use gentrix inspect with this operation before taking further action."
                    : "Review expired or unavailable. No End sent. Recover and inspect the work first.");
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
                finish((sent ? "End refused: " : "Review blocked: ") + data["refused"].toString()
                       + ". Refresh and inspect the original work.");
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
        if (operation.size() != 32 || rows.size() != 1 + tab["splits"].toArray().size()) {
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
        const QString state = changed["hold"].isObject() ? "Partial result. Tab remains parked. Inspect each pane."
                                                          : "Tab ended.";
        finish(state + " A requested signal does not prove exit. Use gentrix wait for each pane.");
    }

    const QJsonObject tab;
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
