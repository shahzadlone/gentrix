#include "recovery.h"
#include "announce.h"
#include "card_report.h"
#include "fetch.h"
#include "list_activation.h"
#include "visible_message.h"

#include <QDateTime>
#include <QDialog>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QShortcut>
#include <QVBoxLayout>

namespace {
QString observation(const QString &state)
{
    if (state == "available") return "Matches the saved location. Nothing started.";
    if (state == "missing") return "Folder missing. Check the mount, then check again. No directory created.";
    if (state == "filesystem_changed") return "Different filesystem at the saved path. Restore the original mount.";
    if (state == "machine_changed") return "Different host installation. The saved path was not opened.";
    if (state == "machine_unavailable") return "Cannot verify this host installation. The saved path was not opened.";
    if (state == "directory_changed") return "Different directory at the saved path. No substitute selected.";
    if (state == "checkout_changed") return "The Git checkout or its HEAD changed. No files were reset.";
    if (state == "checkout_unavailable") return "Cannot verify the Git checkout. No files were reset.";
    return "Cannot verify this location. Check the host and storage, then check again.";
}

class RecoveryFolder final : public QDialog {
public:
    RecoveryFolder(QWidget *parent, const QJsonObject &instance, const Ticket &origin, const ReviewLog &log,
                   std::function<void(const QString &)> report, std::function<void(const QJsonObject &)> file)
        : QDialog(parent), origin(origin), guard{"--instance", instance["boot"].toString(), instance["keeper"].toString()}, log(log)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle("Recovery folder · Local host");
        setObjectName("recoveryFolder");
        resize(750, 495);
        auto *box = new QVBoxLayout(this);
        auto *note = new QLabel("A saved folder records the terminal leader’s location at review, not later directory changes. "
                               "Checking compares this host, the Linux filesystem and directory, and Git identity at this exact root. "
                               "It does not check unsaved work, open a shell or resume an agent.");
        note->setWordWrap(true);
        box->addWidget(note);
        facts->setObjectName("folderEvidence");
        facts->setAccessibleName("Private recovery folder and original task");
        facts->setReadOnly(true);
        facts->setTabChangesFocus(true);
        facts->setPlainText("task:" + origin.task + "\nPane: " + origin.pane());
        box->addWidget(facts, 1);
        status->setObjectName("folderObservation");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        box->addWidget(status);
        auto *bar = new QHBoxLayout;
        check->setObjectName("checkFolderNow");
        check->setToolTip("Check this saved location again · F5");
        check->setAccessibleDescription(check->toolTip());
        auto *retry = new QShortcut(QKeySequence(Qt::Key_F5), this, [this] { check->click(); });
        retry->setAutoRepeat(false);
        retry->setContext(Qt::WidgetWithChildrenShortcut);
        review->setObjectName("reviewFolderNow");
        save->setObjectName("saveRecoveryFolder");
        for (auto *button : {review, save, check}) {
            button->setAutoDefault(false);
            button->hide();
            bar->addWidget(button);
        }
        QPushButton *inspect = nullptr;
        if (file) {
            inspect = new QPushButton("Check one file…");
            inspect->setObjectName("checkFolderFile");
            inspect->setToolTip("Choose one file under the saved folder. Its location will be checked again before reading.");
            inspect->setAutoDefault(false);
            inspect->hide();
            bar->addWidget(inspect);
            activation.bind(inspect, [this, file = std::move(file)] {
                auto *card = qobject_cast<QDialog *>(parentWidget());
                const auto link = record;
                if (card && acceptLayer(this, card)) file(link);
            });
        }
        CardReport *onCard = nullptr;
        if (report) {
            onCard = new CardReport(this, activation, "showFolderEvidence",
                "Show this folder’s path, saved identity and dated check on this card only.", std::move(report));
            bar->addWidget(onCard);
        }
        close->setDefault(true);
        bar->addStretch();
        bar->addWidget(close);
        box->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &RecoveryFolder::reject);
        activation.bind(check, [this, onCard, inspect] {
            check->setEnabled(false);
            if (inspect) inspect->hide();
            if (onCard) onCard->setObservation({});
            status->setText("Checking the original location…");
            fetch(this, command("check"), [this, onCard, inspect](const QJsonObject &data) {
                check->setEnabled(true);
                if (data["request"] != record || data["state"].toString().isEmpty()) {
                    showResult("The original reference is no longer available. No substitute selected.");
                    return;
                }
                if (inspect) inspect->setVisible(data["state"] == "available");
                showResult(observation(data["state"].toString()));
                if (onCard) onCard->setObservation("Past folder check · Not refreshed with launch evidence\n" + status->text() +
                                                 "\n" + facts->toPlainText());
            });
        });
        activation.bind(review, [this] { propose(); });
        activation.bind(save, [this] { commit(); });
        open();
        close->setFocus();
        status->setText("Looking for a saved reference. Not checking the path…");
        fetch(this, command("show"), [this, writable = bool(log)](const QJsonObject &data) {
            if (matches(data)) {
                display(data);
                status->setText("Saved reference · Location not checked yet.");
                check->show();
            } else if (data["refused"] == "missing") {
                status->setText(writable ? "No saved folder. Review the current leader’s directory and Git identity before saving." :
                                           "No folder was saved for this task. Nothing inferred from recent folders.");
                review->setVisible(writable);
            } else {
                status->setText("Cannot verify a folder reference for this task. Check host and storage availability.");
            }
        });
    }

private:
    void reject() override { if (!writing) QDialog::reject(); }

    void showResult(const QString &message)
    {
        status->setText(message + "\nChecked: " + QDateTime::currentDateTimeUtc().toString(Qt::ISODateWithMs));
        // Keep the path, task and machine identifiers out of unsolicited speech.
        if (QApplication::activeModalWidget() == this && QApplication::activeWindow() == this)
            announce(status, message);
    }

    QStringList command(const QString &verb) const
    {
        return QStringList{"recovery-folder", verb, "task:" + origin.task, "--target",
            QString::fromUtf8(QJsonDocument(origin.target).toJson(QJsonDocument::Compact))} + guard;
    }

    bool matches(const QJsonObject &data) const
    {
        const auto entry = data["entry"].toObject();
        return data["task"] == origin.task && data["target"] == origin.target && data["operation"].toString().size() == 32 &&
               entry["path"].toString().startsWith('/') && entry["identity"].isObject() && entry["machine"].isString() && entry["filesystem"].isString();
    }

    void display(const QJsonObject &data)
    {
        record = data;
        const auto entry = data["entry"].toObject(), identity = entry["identity"].toObject();
        facts->setPlainText(visibleMessage("Folder: " + entry["path"].toString() + "\n\ntask:" + origin.task + "\nPane: " + origin.pane() +
            "\nRun: " + origin.target["run"].toString() + "\nAttempt: " + origin.target["attempt"].toString() +
            "\nSpace at review: " + data["space"].toString() + "\nTab: " + data["tab"].toString() + " · Revision " + data["tabRevision"].toString() +
            "\n\nHost: " + entry["machine"].toString() + "\nFilesystem: " + entry["filesystem"].toString() +
            "\nDirectory: device " + identity["device"].toString() + " · inode " + identity["inode"].toString() +
            "\nGit: " + entry["checkout"].toString("No checkout at this root") + "\nOperation: " + data["operation"].toString()));
    }

    void propose()
    {
        review->hide();
        status->setText("Reading the current leader’s folder and checking for a Git checkout at its root…");
        fetch(this, command("review"), [this](const QJsonObject &data) {
            const auto request = data["request"].toObject();
            token = data["review"].toString();
            if (!matches(request) || request["space"] != origin.space || request["tab"] != origin.tab ||
                request["tabRevision"] != origin.revision || token.size() != 64) {
                status->setText("Cannot verify this exact task and directory. Reopen the current task to review. Nothing saved.");
                return;
            }
            display(request);
            status->setText("Save this private path and identity permanently for this task? It will be checked before a new shell proposal. No files are copied.");
            save->show();
            close->setText("Cancel");
            close->setFocus();
        });
    }

    void commit()
    {
        writing = true;
        close->setEnabled(false);
        save->hide();
        saveTaskReference(this, TaskReference::Folder, log, record, token, status, [this](bool saved) {
            writing = false;
            close->setText("Close");
            close->setEnabled(true);
            if (QApplication::activeModalWidget() == this) close->setFocus();
            check->setVisible(saved);
        });
    }

    const Ticket origin;
    const QStringList guard;
    const ReviewLog log;
    ButtonActivation activation{this};
    QJsonObject record;
    QString token;
    bool writing = false;
    QPlainTextEdit *facts = new QPlainTextEdit;
    QLabel *status = new QLabel;
    QPushButton *check = new QPushButton("Check now"), *review = new QPushButton("Review current folder…"),
                *save = new QPushButton("Save folder"), *close = new QPushButton("Close");
};
} // namespace

void inspectRecoveryFolder(QWidget *parent, const QJsonObject &instance, const Ticket &origin, const ReviewLog &record,
                           std::function<void(const QString &)> report, std::function<void(const QJsonObject &)> file)
{
    new RecoveryFolder(parent, instance, origin, record, std::move(report), std::move(file));
}
