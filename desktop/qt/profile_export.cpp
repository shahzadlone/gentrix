#include "profile.h"
#include "draft_request.h"
#include "private_copy.h"
#include "profile_import.h"

#include <QDialog>
#include <QFontDatabase>
#include <QGroupBox>
#include <QJsonDocument>
#include <QLabel>
#include <QPointer>
#include <QPushButton>
#include <QTextDocument>
#include <QVBoxLayout>

namespace {
using namespace ProfileUi;

class ProfileExport final : public QDialog {
public:
    ProfileExport(QWidget *parent, ProfileDraft *draft, const QByteArray &source) : QDialog(parent), base(source)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setWindowTitle("Export a profile copy");
        setObjectName("profileExportDialog");
        resize(720, 540);
        auto *layout = new QVBoxLayout(this);
        auto *scope = new QLabel("Use the current draft, including unsaved edits. Nothing is applied. "
                                 "Check for private names, routes and comments before sharing a copy.");
        scope->setWordWrap(true);
        layout->addWidget(scope);
        auto *full = new QGroupBox("New portable profile");
        auto *row = new QHBoxLayout(full);
        auto *details = new QLabel("Expand defaults. Omit comments, device settings and running sessions.");
        details->setWordWrap(true);
        row->addWidget(details, 1);
        row->addWidget(exact);
        layout->addWidget(full);
        auto *other = new QGroupBox("Update shortcuts in a copy of another profile");
        auto *box = new QVBoxLayout(other);
        auto *detail = new QLabel("Add or update only the draft’s explicit [bindings]. Keep other shortcuts, "
                                  "settings and comments. Resolve conflicting aliases or leaders manually.");
        detail->setWordWrap(true);
        box->addWidget(detail);
        incoming->setObjectName("exportIncoming");
        incoming->setAccessibleName("Other profile TOML to update in a copy");
        incoming->setPlaceholderText("Paste the other TOML profile or open a file · 256 KiB maximum");
        incoming->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
        incoming->setLineWrapMode(QPlainTextEdit::NoWrap);
        incoming->setTabChangesFocus(true);
        box->addWidget(incoming, 1);
        auto *actions = new QHBoxLayout;
        actions->addWidget(file);
        actions->addStretch();
        actions->addWidget(update);
        box->addLayout(actions);
        layout->addWidget(other, 1);
        auto *footer = new QHBoxLayout;
        footer->addWidget(status, 1);
        auto *close = button("exportBack", "Back to Settings");
        footer->addWidget(close);
        layout->addLayout(footer);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(draft->document(), &QTextDocument::contentsChanged, this, &QDialog::reject);
        connect(this, &QDialog::finished, this, [this] { invalidate({}); });
        connect(incoming->document(), &QTextDocument::contentsChanged, this, [this] { invalidate({}); });
        connect(incoming, &ProfileDraft::failed, this, &ProfileExport::invalidate);
        connect(file, &QPushButton::clicked, this, [this] {
            incoming->chooseFile("Open the other profile", "TOML profiles (*.toml);;All files (*)");
        });
        connect(exact, &QPushButton::clicked, this, [this] { preview(false); });
        connect(update, &QPushButton::clicked, this, [this] { preview(true); });
        invalidate({});
        exact->setFocus();
    }

private:
    void controls(bool ready)
    {
        exact->setEnabled(ready);
        file->setEnabled(ready);
        update->setEnabled(ready && !incoming->document()->isEmpty());
    }

    void invalidate(const QString &message)
    {
        ++revision;
        if (copy)
            copy->reject();
        controls(!busy);
        status->setText(message);
    }

    void preview(bool merge)
    {
        QByteArray input = base;
        if (merge) {
            const auto bytes = incoming->bytes();
            if (!bytes)
                return invalidate("Other profile exceeds 256 KiB.");
            input = QJsonDocument(QJsonObject{{"source", QString::fromUtf8(base)},
                                               {"incoming", QString::fromUtf8(*bytes)}}).toJson(QJsonDocument::Compact);
        }
        busy = true;
        controls(false);
        status->setText("Checking profile…");
        requestDraft(this, {"export", merge ? "bindings" : "draft"}, input,
                     [this, merge, version = revision](const QJsonObject &data, const QString &error) {
            busy = false;
            controls(true);
            if (version != revision)
                return;
            if (!error.isEmpty())
                return invalidate("Cannot export · " + error);
            const auto bytes = data["source"].toString().toUtf8();
            const int added = data["added"].toInt(-1), changed = data["changed"].toInt(-1);
            if (bytes.isEmpty() || bytes.size() > ProfileDraft::maxBytes || added < 0 || changed < 0)
                return invalidate("Incomplete export response. Nothing saved.");
            status->clear();
            const auto description = merge
                ? QString("Other profile · %1 shortcuts added, %2 changed. Original untouched.").arg(added).arg(changed)
                : QString("Expanded draft · No sessions or device settings.");
            copy = saveProfileCopy(this, bytes, description);
        });
    }

    const QByteArray base;
    quint64 revision = 0;
    bool busy = false;
    QPointer<QDialog> copy;
    ProfileDraft *incoming = new ProfileDraft;
    QLabel *status = label("profileExportStatus");
    QPushButton *exact = button("exportExact", "Preview expanded copy"), *file = button("exportOpen", "Open file…"),
                *update = button("exportBindings", "Preview updated copy");
};
} // namespace

void exportProfile(QWidget *parent, ProfileDraft *draft, const QByteArray &source)
{
    (new ProfileExport(parent, draft, source))->open();
}
