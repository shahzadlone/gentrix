#include "private_copy.h"
#include "fetch.h"

#include <QDialog>
#include <QFileDialog>
#include <QFontDatabase>
#include <QLabel>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QVBoxLayout>

namespace {
class PrivateCopy final : public QDialog {
public:
    PrivateCopy(QWidget *parent, const QByteArray &content, const QString &description, bool profile)
        : QDialog(parent), bytes(content), profile(profile)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setWindowTitle(profile ? "Save profile copy · Local" : "Save redacted diagnostics · Local");
        setObjectName(profile ? "profileSaveCopy" : "diagnosticExport");
        resize(660, 510);
        auto *layout = new QVBoxLayout(this);
        auto *note = new QLabel(description + " Choose a folder you own that others cannot write to. "
                                "Gentrix creates one private file, never replaces a file or submits an issue. "
                                "Avoid shared, network or synced folders.");
        note->setTextFormat(Qt::PlainText);
        note->setWordWrap(true);
        note->setObjectName("exportScope");
        layout->addWidget(note);
        auto *preview = new QPlainTextEdit(QString::fromUtf8(bytes));
        preview->setObjectName("exportReport");
        preview->setAccessibleName(profile ? "Profile TOML to save" : "Exact JSON to save");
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
        connect(review, &QPushButton::clicked, this, [this] { request(false); });
        connect(save, &QPushButton::clicked, this, [this] { request(true); });
        invalidate();
        open();
        folder->setFocus();
        folder->selectAll();
    }

private:
    void invalidate()
    {
        approval.clear();
        save->setEnabled(false);
        review->setEnabled(QDir::isAbsolutePath(folder->text()));
        status->setText("Enter an absolute folder path and review the resolved file name. Nothing saved yet.");
    }

    void request(bool publish)
    {
        QStringList args = profile ? QStringList{"config", "export"} : QStringList{"diagnostics"};
        args << (publish ? "save" : "review") << folder->text();
        if (publish)
            args << approval;
        approval.clear();
        folder->setEnabled(false);
        browse->setEnabled(false);
        save->setEnabled(false);
        review->setEnabled(false);
        if (publish)
            close->setText("Close");
        status->setText(publish ? "Saving… Closing now will not undo a completed save." : "Checking destination…");
        fetch(this, args, [this, publish](const QJsonObject &reply) {
            const auto path = reply["path"].toString();
            const bool matches = !path.isEmpty() && reply["bytes"].toInteger() == bytes.size();
            if (publish && matches && path == destination && reply["saved"].toBool()) {
                status->setText("Saved locally · No upload. Delete the file to discard it.\n" + path);
                close->setFocus();
                return;
            }
            const auto reason = reply["refused"].toString();
            if (publish && (reason.isEmpty() || reason == "unknown")) {
                status->setText("Save result uncertain. Check this path before trying again:\n" + destination);
                close->setFocus();
                return;
            }
            folder->setEnabled(true);
            browse->setEnabled(true);
            review->setEnabled(true);
            close->setText("Cancel");
            if (!publish && matches && !reply["review"].toString().isEmpty()) {
                destination = path;
                approval = reply["review"].toString();
                status->setText(QString("New owner-only file · %1 bytes · Not saved yet\n").arg(bytes.size()) + destination);
                save->setEnabled(true);
                close->setFocus();
            } else {
                status->setText(reason == "conflict" ? "File already exists. Nothing replaced. Choose another folder." :
                                reason == "stale" ? "Destination or content changed. Review again. Nothing saved." :
                                reason == "unsupported" ? "Private file creation unsupported here. Choose another folder." :
                                reason == "storage_blocked" ? "Could not write the private file. Check free space and permissions." :
                                "Cannot verify the content or folder. Check the path and permissions. Nothing saved.");
            }
        }, bytes);
    }

    const QByteArray bytes;
    const bool profile;
    QString approval, destination;
    QLabel *status = new QLabel;
    QLineEdit *folder = new QLineEdit;
    QPushButton *browse = new QPushButton("Browse…"), *review = new QPushButton("Review destination"),
                *save = new QPushButton("Save new file"), *close = new QPushButton("Cancel");
};

} // namespace

void saveDiagnostics(QWidget *parent, const QString &report)
{
    new PrivateCopy(parent, report.toUtf8(), "Review the destination separately.", false);
}

QDialog *saveProfileCopy(QWidget *parent, const QByteArray &source, const QString &description)
{
    return new PrivateCopy(parent, source, description, true);
}
