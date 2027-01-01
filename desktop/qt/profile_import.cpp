#include "profile_import.h"
#include "colors.h"
#include "draft_request.h"
#include "list_activation.h"
#include "profile.h"

#include <QDialog>
#include <QFontDatabase>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QPushButton>
#include <QSignalBlocker>
#include <QTextDocument>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <utility>

namespace {
using namespace ProfileUi;
using Staged = std::function<void(const QByteArray &)>;

class SettingsImport final : public QDialog {
public:
    SettingsImport(QWidget *parent, const QByteArray &draft, Staged staged, const QByteArray &reply = {})
        : QDialog(parent), base(draft)
    {
        setAttribute(Qt::WA_WindowPropagation);
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("settingsImport");
        setWindowTitle("Import settings");
        resize(960, 620);
        auto *body = new QVBoxLayout(this);
        auto *scope = new QLabel("Appearance replaces the whole look. Missing fields use daily-1 defaults "
                                 "(Source theme, Matrix background). Other groups use only the settings provided. "
                                 "Shortcuts are never imported here.");
        scope->setWordWrap(true);
        body->addWidget(scope);
        auto *panels = new QHBoxLayout;
        body->addLayout(panels, 1);
        auto *left = new QVBoxLayout;
        panels->addLayout(left, 2);
        left->addWidget(new QLabel("Incoming TOML · schema 1 · 256 KiB max"));
        incoming->setObjectName("importSource");
        incoming->setAccessibleName("Incoming profile TOML");
        incoming->setPlaceholderText("Paste a profile or open a file…");
        incoming->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
        incoming->setLineWrapMode(QPlainTextEdit::NoWrap);
        incoming->setTabChangesFocus(true);
        left->addWidget(incoming, 1);
        auto *actions = new QHBoxLayout;
        actions->addWidget(file);
        actions->addWidget(preview);
        left->addLayout(actions);
        auto *right = new QVBoxLayout;
        panels->addLayout(right, 3);
        right->addWidget(new QLabel("Review each group · Space to toggle"));
        groups->setRootIsDecorated(true);
        groups->setIndentation(16);
        groups->setItemsExpandable(true);
        right->addWidget(groups, 2);
        right->addWidget(ignored);
        right->addWidget(new QLabel("On this device · Draft with checked groups"));
        readiness->setObjectName("importReadiness");
        readiness->setAccessibleName("Local readiness of the draft with checked groups");
        readiness->setReadOnly(true);
        readiness->setTabChangesFocus(true);
        readiness->setPlaceholderText("Check a group to see what would work here.");
        right->addWidget(readiness, 1);
        auto *footer = new QHBoxLayout;
        footer->addWidget(status, 1);
        auto *cancel = button("cancelImport", "Cancel");
        footer->addWidget(cancel);
        footer->addWidget(stage);
        body->addLayout(footer);
        deskStyle(stage, "QPushButton:enabled { background: palette(alternate-base); color: palette(link); }");

        activation.bind(file, [this] {
            incoming->chooseFile("Open a profile to import settings", "TOML profiles (*.toml);;All files (*)");
        });
        connect(incoming, &ProfileDraft::textChanged, this, [this] {
            invalidate("Preview the incoming profile to choose settings.");
        });
        connect(incoming, &ProfileDraft::failed, this, &SettingsImport::invalidate);
        activation.bind(preview, [this] { run({}); });
        connect(groups, &QTreeWidget::itemChanged, this, &SettingsImport::selectionChanged);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        activation.bind(stage, [this, owner = QPointer<QWidget>(parent), staged = std::move(staged)] {
            const auto bytes = reviewed;
            if (!bytes.isEmpty() && acceptLayer(this, owner->isModal() ? qobject_cast<QDialog *>(owner.data()) : nullptr)
                && owner && owner->isVisible())
                staged(bytes);
        });
        invalidate("Preview compares settings with your draft. Nothing is saved here.");
        if (!reply.isEmpty()) {
            setWindowTitle("Review settings from agent reply");
            incoming->setReadOnly(true);
            file->hide();
            incoming->load(QString::fromUtf8(reply), reply);
            run({});
        }
        incoming->setFocus();
    }

private:
    QStringList selected() const
    {
        QStringList ids;
        for (int i = 0; i < groups->topLevelItemCount(); ++i) {
            const auto *row = groups->topLevelItem(i);
            if (row->checkState(0) == Qt::Checked)
                ids << row->data(0, Qt::UserRole).toString();
        }
        return ids;
    }

    void revoke()
    {
        ++revision;
        activation.cancel();
        reviewed.clear();
        readiness->clear();
        stage->setEnabled(false);
    }

    void selectionChanged()
    {
        revoke();
        const auto ids = selected();
        if (ids.isEmpty())
            status->setText("Choose settings to check against your draft.");
        else {
            status->setText("Checking the selected groups locally…");
            if (!busy) run(ids);
        }
    }

    void invalidate(const QString &message)
    {
        // Even a rejected paste or unreadable file invalidates a pending request.
        revoke();
        groups->clear();
        ignored->clear();
        preview->setEnabled(file->isEnabled() && !incoming->document()->isEmpty());
        status->setText(message);
    }

    void present(const QJsonArray &rows, const QJsonArray &skipped)
    {
        const QSignalBlocker blocker(groups);
        groups->clear();
        for (const auto &item : rows) {
            const auto group = item.toObject();
            const auto changes = group["changes"].toArray();
            auto *row = new QTreeWidgetItem(groups, {group["label"].toString()});
            row->setData(0, Qt::UserRole, group["id"].toString());
            row->setCheckState(0, Qt::Unchecked);
            if (changes.isEmpty())
                row->setText(2, "No changes");
            for (const auto &value : changes) {
                const auto change = value.toObject();
                new QTreeWidgetItem(row, {change["key"].toString(), displayValue(change["before"]),
                                          displayValue(change["after"])});
            }
            row->setExpanded(true);
        }
        QStringList names;
        for (const auto &value : skipped)
            names << value.toString();
        ignored->setText(names.isEmpty() ? QString() : "Ignored: " + names.join(", "));
        if (rows.isEmpty()) {
            status->setText("No importable settings in this profile. Draft unchanged.");
            return;
        }
        groups->setCurrentItem(groups->topLevelItem(0));
        groups->setFocus();
        selectionChanged();
    }

    void run(const QStringList &ids)
    {
        const auto bytes = incoming->bytes();
        if (!bytes)
            return invalidate("Incoming profile exceeds 256 KiB. Draft unchanged.");
        if (ids.isEmpty())
            invalidate("Checking both profiles…");
        busy = true;
        file->setEnabled(false);
        preview->setEnabled(false);
        const auto input = QJsonDocument(QJsonObject{{"source", QString::fromUtf8(base)},
                                                     {"incoming", QString::fromUtf8(*bytes)}});
        requestDraft(this, QStringList{"import", "stage"} + ids, input.toJson(QJsonDocument::Compact),
                     [this, ids, version = revision](const QJsonObject &data, const QString &error) {
            busy = false;
            file->setEnabled(true);
            preview->setEnabled(!incoming->document()->isEmpty());
            if (version != revision) {
                // Only one merge at a time. Source edits cleared the groups;
                // quick checkbox changes need just the newest combination.
                const auto latest = selected();
                if (!latest.isEmpty()) run(latest);
                return;
            }
            if (!error.isEmpty()) {
                if (ids.isEmpty()) return invalidate("Cannot import · " + error);
                status->setText("Cannot combine these settings · " + error);
                return;
            }
            const auto source = data["source"].toString().toUtf8();
            const auto rows = data["groups"].toArray();
            const auto incomplete = "Incomplete import response. Draft unchanged.";
            const auto appearance = data["appearance"].toObject();
            const auto notes = data["readiness"].toArray();
            if (source.isEmpty() || source.size() > ProfileDraft::maxBytes || (ids.isEmpty() && source != base) ||
                !data["groups"].isArray() || !data["ignored"].isArray() || notes.isEmpty() ||
                appearance["font"].toString().isEmpty() || appearance["size"].toInt() < 1)
                return invalidate(incomplete);
            for (const auto &note : notes)
                if (note.toString().isEmpty())
                    return invalidate(incomplete);
            if (ids != selected())
                return invalidate(incomplete);
            QStringList confirmed;
            for (const auto &value : rows) {
                const auto group = value.toObject();
                const auto id = group["id"].toString();
                if (id.isEmpty() || group["label"].toString().isEmpty() || !group["changes"].isArray() ||
                    !group["selected"].isBool())
                    return invalidate(incomplete);
                if (group["selected"].toBool())
                    confirmed << id;
            }
            if (confirmed != ids)
                return invalidate(incomplete);
            if (ids.isEmpty())
                return present(rows, data["ignored"].toArray());
            readiness->setPlainText(localReadiness(appearance, notes));
            reviewed = source;
            stage->setEnabled(true);
            status->setText(QString("%1 of %2 selected · Check local readiness. Staging won’t save or start anything.")
                                .arg(ids.size()).arg(groups->topLevelItemCount()));
        });
    }

    const QByteArray base;
    QByteArray reviewed;
    ButtonActivation activation{this};
    quint64 revision = 0;
    bool busy = false;
    QPlainTextEdit *readiness = new QPlainTextEdit;
    ProfileDraft *incoming = new ProfileDraft;
    QPushButton *file = button("importOpen", "Open file…"), *preview = button("importPreview", "Preview settings");
    QTreeWidget *groups = table("importGroups", "Choose settings to import", {"Group / key", "Draft", "If selected"});
    QLabel *ignored = label("importIgnored"), *status = label("importStatus");
    QPushButton *stage = button("stageImport", "Stage selected");
};
} // namespace

void importSettings(QWidget *parent, const QByteArray &source, Staged staged)
{
    (new SettingsImport(parent, source, std::move(staged)))->open();
}

void reviewMigratedSettings(QWidget *parent, const QByteArray &source, const QByteArray &reply, Staged staged)
{
    (new SettingsImport(parent, source, std::move(staged), reply))->open();
}
