#include "workspace_settings.h"
#include "colors.h"
#include "draft_request.h"
#include "profile.h"
#include "profile_import.h"

#include <QComboBox>
#include <QDialog>
#include <QFormLayout>
#include <QLabel>
#include <QPushButton>
#include <QScrollArea>
#include <QStandardItemModel>
#include <QVBoxLayout>
#include <utility>

namespace {
using Staged = std::function<void(const QByteArray &)>;

// An imported choice is visible, but cannot be selected as a new preference.
void showUnavailable(QComboBox *box, const QString &value)
{
    const int index = box->count();
    box->addItem(value + " · unavailable", value);
    static_cast<QStandardItemModel *>(box->model())->item(index)->setEnabled(false);
    box->setCurrentIndex(index);
}

class WorkspaceSettings final : public QDialog {
public:
    WorkspaceSettings(QWidget *parent, const QByteArray &draft, Staged staged)
        : QDialog(parent), draft(draft), staged(std::move(staged))
    {
        setWindowTitle("Settings · Workspace");
        setObjectName("workspaceSettings");
        setAttribute(Qt::WA_WindowPropagation);
        setAttribute(Qt::WA_DeleteOnClose);
        resize(460, 410);
        deskStyle(this, R"(
            QComboBox { background: palette(base); border: 1px solid palette(mid); padding: 5px; }
            QComboBox:focus { border-color: palette(bright-text); }
            QLabel#workspaceWarning { color: palette(link-visited); }
            QLabel#workspaceOrigins { color: palette(light); }
            QPushButton#stageWorkspace:enabled { background: palette(alternate-base); color: palette(link); }
        )");
        auto *layout = new QVBoxLayout(this);
        auto *scroll = new QScrollArea;
        scroll->setFrameShape(QFrame::NoFrame);
        scroll->setWidgetResizable(true);
        scroll->setWidget(body);
        layout->addWidget(scroll, 1);
        auto *content = new QVBoxLayout(body);
        auto *form = new QFormLayout;
        form->setRowWrapPolicy(QFormLayout::WrapLongRows);
        form->setFieldGrowthPolicy(QFormLayout::AllNonFixedFieldsGrow);
        spaces->setObjectName("workspaceNewSpaces");
        spaces->setAccessibleName("New spaces");
        spaces->addItem("Show launcher", "launcher");
        spaces->addItem("Plain shell", "shell");
        form->addRow("&New spaces", spaces);
        environment->setObjectName("workspaceEnvironment");
        environment->setAccessibleName("Terminal default");
        environment->addItem("Host", "Host");
        form->addRow("&Terminal default", environment);
        content->addLayout(form);
        content->addWidget(preview);
        content->addWidget(warning);
        content->addSpacing(8);
        content->addWidget(new QLabel("Current draft"));
        content->addWidget(origins);
        content->addStretch();
        layout->addWidget(status);
        auto *buttons = new QHBoxLayout;
        auto *cancel = ProfileUi::button("cancelWorkspace", "Cancel");
        buttons->addStretch();
        buttons->addWidget(cancel);
        buttons->addWidget(stage);
        layout->addLayout(buttons);
        for (auto *box : {spaces, environment})
            connect(box, &QComboBox::currentIndexChanged, this, &WorkspaceSettings::changed);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(stage, &QPushButton::clicked, this, [this] { request(true); });
        request(false);
    }

private:
    void load(const QJsonObject &value, const QJsonObject &from)
    {
        original = value;
        const auto tool = value["startup"].toString();
        const auto target = value["environment"].toString();
        const bool automatic = value["auto_start"].toBool();
        if (automatic) {
            if (tool == "Plain shell")
                spaces->setCurrentIndex(spaces->findData("shell"));
            else
                showUnavailable(spaces, tool);
        }
        if (target != "Host")
            showUnavailable(environment, target);
        origins->setText(QString("Auto-start: %1 · %2\nStartup tool: %3 · %4\nTerminal default: %5 · %6")
            .arg(automatic ? "on" : "off", from["auto_start"].toString(), tool, from["startup"].toString(),
                 target, from["environment"].toString()));
        body->setEnabled(true);
        changed();
        spaces->setFocus();
    }

    QJsonObject settings() const
    {
        auto value = original;
        const auto choice = spaces->currentData().toString();
        if (choice == "launcher")
            value["auto_start"] = false; // Keep the preferred tool, including an imported one.
        else if (choice == "shell") {
            value["auto_start"] = true;
            value["startup"] = "Plain shell";
        }
        value["environment"] = environment->currentData().toString();
        return value;
    }

    void changed()
    {
        if (!body->isEnabled())
            return;
        const auto value = settings();
        const auto tool = value["startup"].toString();
        const bool host = value["environment"] == "Host";
        const bool shell = value["auto_start"].toBool() && tool == "Plain shell";
        QStringList notices;
        if (!value["auto_start"].toBool())
            preview->setText("New spaces show the launcher with no tabs. " + tool + " stays in the profile but does not start.");
        else if (shell && host)
            preview->setText("Creating a space opens one terminal tab with a plain shell on Host.");
        else
            preview->setText("New spaces stay empty. No other tool or environment will be used instead.");
        if (tool != "Plain shell")
            notices << tool + " is unavailable here.";
        if (!host)
            notices << "Bay is unavailable here. Choose Host to start a plain shell.";
        warning->setText(notices.join(' '));
        warning->setVisible(!notices.isEmpty());
        stage->setEnabled(value != original && (!shell || host));
        status->setText("Review updates the draft only. Apply in Settings to save. Returning to a space never starts a tool. Running terminals are unchanged.");
    }

    void request(bool review)
    {
        body->setEnabled(false);
        stage->setEnabled(false);
        status->setText("Checking the profile draft locally…");
        QStringList args{"workspace"};
        if (review) {
            const auto value = settings();
            if (value["auto_start"] != original.value("auto_start") || value["startup"] != original.value("startup"))
                args << "new_spaces=" + spaces->currentData().toString();
            if (value["environment"] != original.value("environment"))
                args << "environment=Host";
        }
        requestDraft(this, args, draft, [this, review](const QJsonObject &data, const QString &error) {
            const auto value = data["workspace"].toObject();
            const auto from = data["origins"].toObject();
            const auto source = data["source"].toString().toUtf8();
            if (!error.isEmpty() || !data["source"].isString() || source.size() > ProfileDraft::maxBytes ||
                !value["auto_start"].isBool() || value["startup"].toString().isEmpty() || value["environment"].toString().isEmpty() ||
                !from["auto_start"].isString() || !from["startup"].isString() || !from["environment"].isString() ||
                (review ? source.isEmpty() || source == draft || value != settings() : source != draft)) {
                body->setEnabled(review);
                if (review)
                    changed();
                status->setText(error.isEmpty() ? "No matching workspace settings. Draft unchanged." : error);
                return;
            }
            if (review) {
                accept();
                staged(source);
            } else {
                load(value, from);
            }
        });
    }

    QByteArray draft;
    Staged staged;
    QJsonObject original;
    QWidget *body = new QWidget;
    QComboBox *spaces = new QComboBox, *environment = new QComboBox;
    QLabel *preview = ProfileUi::label("workspacePreview"), *warning = ProfileUi::label("workspaceWarning");
    QLabel *origins = ProfileUi::label("workspaceOrigins"), *status = ProfileUi::label("workspaceStatus");
    QPushButton *stage = ProfileUi::button("stageWorkspace", "Review changes");
};
} // namespace

void editWorkspace(QWidget *parent, const QByteArray &draft, Staged staged)
{
    (new WorkspaceSettings(parent, draft, std::move(staged)))->open();
}
