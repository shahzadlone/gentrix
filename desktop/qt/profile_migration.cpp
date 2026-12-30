#include "profile_import.h"
#include "draft_request.h"
#include "profile.h"
#include "shortcuts.h"

#include <QApplication>
#include <QCheckBox>
#include <QClipboard>
#include <QComboBox>
#include <QDialog>
#include <QFontDatabase>
#include <QLabel>
#include <QPushButton>
#include <QTextDocument>
#include <QVBoxLayout>
#include <utility>

namespace {
using namespace ProfileUi;
using Staged = std::function<void(const QByteArray &)>;

class Migration final : public QDialog {
public:
    Migration(QWidget *parent, const QByteArray &draft, Staged staged)
        : QDialog(parent), base(draft), working(draft), staged(std::move(staged))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setWindowTitle("Migrate with an agent · Manual handoff");
        setObjectName("migrationDialog");
        resize(960, 630);
        auto *body = new QVBoxLayout(this);
        auto *scope = new QLabel("Gentrix does not contact an agent, sign in or send files. Check access, cost and privacy "
                                 "in the other app. Share only sanitized lines separately. Never include credentials or sign-in codes.");
        scope->setWordWrap(true);
        body->addWidget(scope);
        auto *choices = new QHBoxLayout;
        choices->addWidget(new QLabel("External app"));
        agent->setObjectName("migrationAgent");
        agent->setAccessibleName("External app for manual migration");
        agent->addItems({"ChatGPT / Codex", "Claude / Claude Code", "Another signed-in agent"});
        choices->addWidget(agent);
        choices->addSpacing(16);
        choices->addWidget(new QLabel("Source"));
        format->setObjectName("migrationSource");
        format->setAccessibleName("Original configuration format");
        format->addItem("tmux", "tmux");
        format->addItem("Rex", "rex");
        format->addItem("T3 Code", "t3");
        format->addItem("Orca v1", "orca");
        format->addItem("Herdr · TUI / Desktop", "herdr");
        format->addItem("Gentrix", "gentrix");
        format->addItem("Other", "other");
        choices->addWidget(format);
        choices->addStretch();
        choices->addWidget(generate);
        body->addLayout(choices);
        auto *sections = new QHBoxLayout;
        for (const auto &[id, text] : std::initializer_list<std::pair<const char *, const char *>>{
                 {"bindings", "Shortcuts"}, {"appearance", "Appearance"}, {"workspace", "Startup && environment"},
                 {"bay", "New Bay defaults"}, {"navigation", "Navigation"}}) {
            auto *part = new QCheckBox(text);
            part->setObjectName("migration_" + QString(id));
            part->setChecked(parts.isEmpty());
            parts << part;
            sections->addWidget(part);
            connect(part, &QCheckBox::toggled, this, &Migration::scopeChanged);
        }
        sections->addStretch();
        body->addLayout(sections);
        auto *panels = new QHBoxLayout;
        auto *left = new QVBoxLayout, *right = new QVBoxLayout;
        panels->addLayout(left, 1);
        panels->addLayout(right, 1);
        body->addLayout(panels, 1);
        left->addWidget(new QLabel("1 · Request only · No source text"));
        right->addWidget(new QLabel("2 · Untrusted reply · Plain TOML, 256 KiB max"));
        prompt->setObjectName("migrationRequest");
        prompt->setAccessibleName("Request to share manually");
        prompt->setReadOnly(true);
        prompt->setTabChangesFocus(true);
        prompt->setPlaceholderText("Choose sections and generate the request locally.");
        left->addWidget(prompt, 1);
        left->addWidget(copy);
        reply->setObjectName("migrationReply");
        reply->setAccessibleName("Untrusted reply from external agent");
        reply->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
        reply->setTabChangesFocus(true);
        reply->setPlaceholderText("Paste the reply starting with schema = 1");
        right->addWidget(reply, 1);
        right->addWidget(check);
        body->addWidget(status);
        auto *actions = new QHBoxLayout;
        actions->addWidget(settings);
        actions->addWidget(keys);
        actions->addStretch();
        auto *cancel = button("migrationCancel", "Cancel");
        actions->addWidget(cancel);
        actions->addWidget(review);
        body->addLayout(actions);
        connect(format, &QComboBox::currentIndexChanged, this, &Migration::scopeChanged);
        connect(agent, &QComboBox::currentIndexChanged, this, &Migration::scopeChanged);
        connect(generate, &QPushButton::clicked, this, [this] { request(false); });
        connect(copy, &QPushButton::clicked, this, [this] {
            QApplication::clipboard()->setText(prompt->toPlainText());
            status->setText("Request copied. Paste it in " + agent->currentText() + ". No profile or reply was copied.");
        });
        connect(reply->document(), &QTextDocument::contentsChanged, this, [this] {
            invalidate("Check the reply against the selected sections before reviewing changes.");
        });
        connect(reply, &ProfileDraft::failed, this, &Migration::invalidate);
        connect(check, &QPushButton::clicked, this, [this] { request(true); });
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(settings, &QPushButton::clicked, this, [this] { edit(false); });
        connect(keys, &QPushButton::clicked, this, [this] { edit(true); });
        connect(review, &QPushButton::clicked, this, [this] {
            accept();
            this->staged(working);
        });
        scopeChanged();
    }

private:
    QStringList sections() const
    {
        QStringList ids;
        for (auto *box : parts)
            if (box->isChecked())
                ids << box->objectName().section('_', 1);
        return ids;
    }

    void controls()
    {
        const bool editable = working == base;
        for (auto *part : parts)
            part->setEnabled(editable);
        format->setEnabled(editable);
        agent->setEnabled(editable);
        reply->setReadOnly(!editable);
        const bool ready = !busy && editable && !sections().isEmpty();
        generate->setEnabled(ready);
        copy->setEnabled(!prompt->document()->isEmpty());
        check->setEnabled(ready && !reply->document()->isEmpty());
        review->setEnabled(!editable);
    }

    void invalidate(const QString &message)
    {
        ++revision;
        confirmed.clear();
        keys->setEnabled(false);
        settings->setEnabled(false);
        controls();
        status->setText(message);
    }

    void scopeChanged()
    {
        prompt->clear();
        invalidate("Choose sections for " + agent->currentText() + ". Sign in separately; a browser login does not sign in a CLI.");
    }

    void request(bool validate)
    {
        QByteArray input;
        QStringList args{"migrate"};
        if (validate) {
            const auto bytes = reply->bytes();
            if (!bytes)
                return invalidate("Reply exceeds 256 KiB.");
            input = *bytes;
            args << "check";
        } else {
            args << "request" << format->currentData().toString();
        }
        busy = true;
        invalidate(validate ? "Checking reply locally…" : "Preparing request locally…");
        requestDraft(this, args + sections(), input,
                     [this, version = revision, validate, input](const QJsonObject &data, const QString &error) {
            busy = false;
            controls();
            if (revision != version)
                return;
            if (!error.isEmpty())
                return invalidate(error);
            if (!validate) {
                const auto text = data["request"].toString();
                if (text.isEmpty())
                    return invalidate("No request returned. Nothing copied.");
                prompt->setPlainText(text);
                controls();
                status->setText("Review before copying. Send only the request and your separately sanitized excerpt.");
                return;
            }
            if (!data["settings"].isBool() || !data["shortcuts"].isBool() ||
                (!data["settings"].toBool() && !data["shortcuts"].toBool()))
                return invalidate("No confirmed reply. Nothing staged.");
            confirmed = input;
            settings->setEnabled(data["settings"].toBool());
            keys->setEnabled(data["shortcuts"].toBool());
            status->setText("Review settings and shortcuts separately. Nothing starts selected. Cancel discards the migration.");
        });
    }

    void edit(bool shortcuts)
    {
        const auto editor = shortcuts ? reviewMigratedShortcuts : reviewMigratedSettings;
        editor(this, working, confirmed, [this, shortcuts, version = revision](const QByteArray &updated) {
            if (version != revision)
                return;
            working = updated;
            controls();
            if (working == base) {
                status->setText("No change to your draft. Choose other settings or mappings.");
                return;
            }
            auto *done = shortcuts ? keys : settings;
            done->setText(shortcuts ? "Shortcuts staged" : "Settings staged");
            done->setEnabled(false);
            status->setText("Staged here only. Review any remaining section or return to Settings to check the changes. Cancel discards them.");
        });
    }

    const QByteArray base;
    QByteArray working, confirmed;
    Staged staged;
    quint64 revision = 0;
    bool busy = false;
    QComboBox *agent = new QComboBox, *format = new QComboBox;
    QList<QCheckBox *> parts;
    QPlainTextEdit *prompt = new QPlainTextEdit;
    ProfileDraft *reply = new ProfileDraft;
    QLabel *status = label("migrationStatus");
    QPushButton *generate = button("migrationGenerate", "Generate request"), *copy = button("migrationCopy", "Copy request"),
                *check = button("migrationCheck", "Check reply"), *settings = button("migrationSettings", "Review settings…"),
                *keys = button("migrationKeys", "Review shortcuts…"), *review = button("migrationReview", "Review in Settings");
};
} // namespace

void migrateProfile(QWidget *parent, const QByteArray &source, Staged staged)
{
    (new Migration(parent, source, std::move(staged)))->open();
}
