#include "private_copy.h"
#include "fetch.h"
#include "list_activation.h"
#include "visible_message.h"

#include <QDialog>
#include <QFileDialog>
#include <QFontDatabase>
#include <QLabel>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QVBoxLayout>

namespace {
enum class Document { Diagnostics, Profile, Backup, Snapshot };

class PrivateCopy final : public QDialog {
public:
    PrivateCopy(QWidget *parent, const QByteArray &content, const QString &description, Document type,
                const QJsonObject &entry = {}, const QString &scope = {})
        : QDialog(parent), bytes(content), type(type), entry(entry)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        const bool profile = type == Document::Profile, snapshot = type == Document::Snapshot, backup = type == Document::Backup;
        setWindowTitle(backup ? "Back up profile on disk · Local" : snapshot ? "Save encrypted copy · Local" :
                       profile ? "Save profile copy · Local" : "Save redacted diagnostics · Local");
        setObjectName(backup ? "profileBackupCopy" : snapshot ? "snapshotExport" : profile ? "profileSaveCopy" : "diagnosticExport");
        resize(660, 510);
        auto *layout = new QVBoxLayout(this);
        auto *note = new QLabel(description + " Choose a folder you own that others cannot write to. "
                                "Gentrix creates one private file without replacing or uploading anything. "
                                "Avoid shared, network or synced folders.");
        note->setTextFormat(Qt::PlainText);
        note->setWordWrap(true);
        note->setObjectName("exportScope");
        layout->addWidget(note);
        if (!backup) preview->setPlainText(snapshot ? scope : QString::fromUtf8(bytes));
        preview->setObjectName("exportReport");
        preview->setAccessibleName(backup ? "Resolved profile path and byte count, not file contents" :
                                   snapshot ? "Snapshot identity and coverage, not terminal text" :
                                   profile ? "Profile TOML to save" : "Exact JSON to save");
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
        connect(folder, &QLineEdit::textChanged, this, &PrivateCopy::invalidate);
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
        activation.bind(review, [this] { request(false); });
        activation.bind(save, [this] { request(true); });
        invalidate();
        open();
        folder->setFocus();
        folder->selectAll();
    }

private:
    void invalidate()
    {
        activation.cancel();
        approval.clear();
        if (type == Document::Backup) {
            profilePath.clear();
            preview->setPlainText("Review to check the actual profile file and its resolved location.\n"
                                  "The file may be invalid or contain secrets. Contents are not displayed.\n"
                                  "The copy will not be loaded as settings.");
        }
        save->setEnabled(false);
        review->setEnabled(QDir::isAbsolutePath(folder->text()) && !folder->text().contains(QChar::Null));
        status->setText("Enter an absolute folder path and review the resolved file name. Nothing saved yet.");
    }

    void request(bool publish)
    {
        const bool snapshot = type == Document::Snapshot, backup = type == Document::Backup;
        QStringList args = backup ? QStringList{"config", "backup"} : snapshot ? QStringList{"archive", "export"} :
                           type == Document::Profile ? QStringList{"config", "export"} : QStringList{"diagnostics"};
        args << (publish ? "save" : "review");
        if (snapshot) args << entry["id"].toString();
        args << folder->text();
        if (publish && !snapshot) args << approval;
        const auto input = snapshot ? approval.toLatin1() : bytes;
        approval.clear();
        folder->setEnabled(false);
        browse->setEnabled(false);
        save->setEnabled(false);
        review->setEnabled(false);
        if (publish)
            close->setText("Close");
        status->setText(publish ? "Saving… Closing now will not undo a completed save." : "Checking destination…");
        if (backup && !publish) preview->clear();
        fetch(this, args, [this, publish, snapshot, backup, source = folder->text()](const QJsonObject &reply) {
            const auto path = reply["path"].toString();
            const auto count = reply["bytes"].toInteger(-1);
            const auto disk = reply["sourcePath"].toString();
            const bool matches = !path.isEmpty() && (backup ? QDir::isAbsolutePath(disk) && count >= 0 &&
                (!publish || (disk == profilePath && count == profileBytes)) :
                snapshot ? count > 0 && reply["id"] == entry["id"] &&
                reply["cut"] == entry["cut"] && reply["savedUnixMs"] == entry["savedUnixMs"] : count == bytes.size());
            if (publish && matches && path == destination && reply["saved"].toBool()) {
                status->setText((snapshot ? "Saved locally. Use Check encrypted copy to verify readback.\n" :
                                 "Saved locally · No upload. Delete the file to discard it.\n") + visibleMessage(path));
                close->setFocus();
                return;
            }
            const auto reason = reply["refused"].toString();
            if (publish && (reason.isEmpty() || reason == "unknown")) {
                status->setText("Save result uncertain. Check this path before trying again:\n" + visibleMessage(destination));
                close->setFocus();
                return;
            }
            folder->setEnabled(true);
            browse->setEnabled(true);
            review->setEnabled(true);
            close->setText("Cancel");
            if (folder->text() != source) return invalidate();
            if (!publish && matches && !reply["review"].toString().isEmpty()) {
                destination = path;
                approval = reply["review"].toString();
                if (backup) {
                    profilePath = disk;
                    profileBytes = count;
                    preview->setPlainText("File on disk · Resolved source\n" + visibleMessage(disk) +
                        QString("\n\n%1 bytes · Exact copy, no validation or repair.\nNot the draft or last approved revision.").arg(count));
                }
                status->setText(QString("New owner-only file · %1 bytes · Not saved yet\n").arg(count) + visibleMessage(destination));
                save->setEnabled(true);
                close->setFocus();
            } else {
                if (backup) preview->clear();
                status->setText(reason == "conflict" ? "File already exists. Nothing replaced. Choose another folder." :
                                backup && reason == "missing" ? "No profile file found. Nothing created. Check the configured path and any links." :
                                backup && reason == "exhausted" ? "Profile exceeds 256 KiB. No partial backup saved." :
                                backup && reason == "denied" ? "Check file and folder ownership, links and write permissions. Nothing saved." :
                                snapshot && reason == "missing" ? "Snapshot no longer available. Close and refresh Saved text." :
                                snapshot && (reason == "offline" || reason == "denied") ? "Check the original keyring and destination permissions. No plaintext fallback." :
                                reason == "stale" ? "Destination or content changed. Review again. Nothing saved." :
                                reason == "unsupported" ? "Private file creation unsupported here. Choose another folder." :
                                reason == "storage_blocked" ? "Could not write the private file. Check free space and permissions." :
                                "Cannot verify the content or folder. Check the path and permissions. Nothing saved.");
            }
        }, input);
    }

    ButtonActivation activation{this};
    const QByteArray bytes;
    const Document type;
    const QJsonObject entry;
    QString approval, destination;
    QString profilePath;
    qint64 profileBytes = 0;
    QPlainTextEdit *preview = new QPlainTextEdit;
    QLabel *status = new QLabel;
    QLineEdit *folder = new QLineEdit;
    QPushButton *browse = new QPushButton("Browse…"), *review = new QPushButton("Review destination"),
                *save = new QPushButton("Save new file"), *close = new QPushButton("Cancel");
};

} // namespace

void backupProfile(QWidget *parent)
{
    new PrivateCopy(parent, {}, "Exact profile on disk, including comments and private settings. Not encrypted. "
        "No draft, rollback, repair or shell launch.", Document::Backup);
}

void saveDiagnostics(QWidget *parent, const QString &report)
{
    new PrivateCopy(parent, report.toUtf8(), "Review the destination separately.", Document::Diagnostics);
}

void saveSnapshotCopy(QWidget *parent, const QJsonObject &entry, const QString &scope)
{
    new PrivateCopy(parent, {}, "One encrypted snapshot. Keep the original login keyring. Discarding the local snapshot will not erase the copy.",
                    Document::Snapshot, entry, scope);
}

QDialog *saveProfileCopy(QWidget *parent, const QByteArray &source, const QString &description)
{
    return new PrivateCopy(parent, source, description, Document::Profile);
}
