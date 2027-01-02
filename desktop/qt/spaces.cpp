#include "colors.h"
#include "fetch.h"
#include "local_field.h"
#include "health.h"
#include "host_shell.h"
#include "layout_preview.h"
#include "launch_progress.h"
#include "announce.h"
#include "quoted_literal.h"
#include "space_drafts.h"
#include "spaces.h"

#include <QApplication>
#include <QComboBox>
#include <QCoreApplication>
#include <QDialog>
#include <QDir>
#include <QHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QScrollBar>
#include <QPlainTextEdit>
#include <QProcess>
#include <QPushButton>
#include <QRegularExpression>
#include <QSysInfo>
#include <QTimer>
#include <QUuid>
#include <QVBoxLayout>
#include <algorithm>
#include <utility>

namespace {

QLabel *note(const QString &text)
{
    auto *label = new QLabel(text);
    label->setTextFormat(Qt::PlainText);
    label->setWordWrap(true);
    return label;
}

bool validSpaceName(const QString &text)
{
    static const QRegularExpression controls("\\p{Cc}");
    return !text.isEmpty() && text.size() <= 96 && text.isValidUtf16() && text == text.trimmed()
        && text.toUtf8().size() <= 96 && !text.contains(controls);
}

struct Reply {
    bool success;
    QByteArray output;
    QString error;
};

class SpaceDialog : public QDialog {
public:
    SpaceDialog(QWidget *parent, const QString &prefix, const QString &title,
                const QJsonObject &instance, std::function<void(QString)> callback)
        : QDialog(parent), instance(instance), callback(std::move(callback))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle(title);
        setObjectName(prefix + "Dialog");
        deskStyle(this, R"(
            QLineEdit, QComboBox, QPlainTextEdit { background: palette(base); border: 1px solid palette(mid);
                padding: 5px; selection-background-color: palette(highlight); selection-color: palette(highlighted-text); }
            QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus { border-color: palette(bright-text); }
            QPushButton[confirm="true"]:enabled { background: palette(alternate-base); color: palette(link); }
        )");
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(16, 14, 16, 14);
        auto *host = note("Machine: Local · " + QSysInfo::machineHostName());
        host->setObjectName(prefix + "Machine");
        box->addWidget(host);
        box->addLayout(fields, 1);
        status->setObjectName(prefix + "Status");
        box->addWidget(status);
        limits->setObjectName(prefix + "Limits");
        limits->setAutoDefault(false);
        limits->hide();
        row->addWidget(limits);
        approval.bind(limits, [this] { inspectKeeperLimits(this, this->instance); });
        row->addStretch();
        cancel->setObjectName(prefix + "Cancel");
        cancel->setDefault(true);
        row->addWidget(cancel);
        confirm->setText(title);
        confirm->setObjectName(prefix + "Confirm");
        confirm->setProperty("confirm", true);
        confirm->setAutoDefault(false);
        confirm->setEnabled(false);
        row->addWidget(confirm);
        box->addLayout(row);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
    }

protected:
    void run(QStringList args, std::function<void(Reply)> receive, const QByteArray &input = {})
    {
        // Group moves and renames carry the owner positionally. Observations
        // pin it in their JSON scope. Other commands require a trailing pair.
        if (args.first() != "move-tabs" && args.first() != "space-rename" && args.first() != "observe")
            args << "--instance" << instance["boot"].toString() << instance["keeper"].toString();
        // Superseded reviews cannot enable a move, even after selecting the same space again.
        if (active)
            active->kill();
        auto *proc = new QProcess(QCoreApplication::instance());
        active = proc;
        proc->setWorkingDirectory(QDir::homePath());
        if (input.isEmpty()) proc->setStandardInputFile(QProcess::nullDevice());
        connect(this, &QObject::destroyed, proc, &QProcess::kill);
        const auto collect = [this, proc, creating = args.first() == "space-new"] {
            if (active != proc)
                return;
            const auto out = proc->readAllStandardOutput();
            const auto err = proc->readAllStandardError();
            if (output.size() + out.size() > 512 * 1024 || errors.size() + err.size() > 4096) {
                oversized = true;
                proc->kill();
                return;
            }
            output += out;
            errors += err;
            if (creating && progress.read(errors, "space", instance))
                status->setText(progress.description());
        };
        output.clear();
        errors.clear();
        oversized = false;
        connect(proc, &QProcess::readyReadStandardOutput, this, collect);
        connect(proc, &QProcess::readyReadStandardError, this, collect);
        const auto finish = [this, proc, collect, receive = std::move(receive)](bool normal, int code) {
            if (active != proc)
                return;
            collect();
            active = nullptr;
            const bool complete = normal && !oversized;
            receive({complete && !code, complete ? output : QByteArray{},
                     complete ? QString::fromUtf8(errors).trimmed() : QString()});
        };
        connect(proc, &QProcess::finished, proc, &QObject::deleteLater);
        connect(proc, &QProcess::finished, this, [finish](int code, QProcess::ExitStatus result) {
            finish(result == QProcess::NormalExit, code);
        });
        connect(proc, &QProcess::errorOccurred, proc, [proc](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart)
                proc->deleteLater();
        });
        connect(proc, &QProcess::errorOccurred, this, [finish](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart)
                finish(false, -1);
        });
        QTimer::singleShot(10000, proc, &QProcess::kill);
        proc->start(QCoreApplication::applicationDirPath() + "/gentrix", args);
        if (!input.isEmpty()) {
            proc->write(input);
            proc->closeWriteChannel();
        }
    }

    void complete(const QString &id)
    {
        // Closing a pending lookup is not permission for a late receipt
        // to navigate over a newer dialog.
        if (!isVisible()) return;
        if (QApplication::activeModalWidget() != this) {
            status->setText("Confirmed · Refresh the desk to see space " + id);
            cancel->setText("Close");
            return;
        }
        auto done = std::move(callback);
        if (acceptLayer(this)) done(id);
    }

    void mutate(const QStringList &args, QWidget *input, std::function<QString(const QByteArray &)> receipt,
                const QString &operation = {}, std::function<void(const QJsonObject &)> replan = {},
                const QByteArray &payload = {})
    {
        input->setEnabled(false);
        confirm->setEnabled(false);
        cancel->setEnabled(false);
        pending = true;
        status->setText("Waiting for the local keeper…");
        limits->hide();
        run(args, [this, input, receipt = std::move(receipt), operation, replan = std::move(replan),
                   rename = args.first() == "space-rename"](const Reply &reply) {
            pending = false;
            cancel->setEnabled(true);
            const auto id = reply.success ? receipt(reply.output) : QString();
            if (!id.isEmpty()) return complete(id);
            if (!progress.operation.isEmpty()) {
                // Creation is already recorded. Inspect only the separate
                // shell ID, never repeat creation or enter on a late lookup.
                const auto created = "Space created · " + progress.space + "\n";
                status->setText(created + "Checking shell operation " + progress.operation + "…");
                cancel->setText("Close");
                if (QApplication::activeModalWidget() == this) cancel->setFocus();
                run({"inspect", progress.operation}, [this, created](const Reply &lookup) {
                    const auto result = QJsonDocument::fromJson(lookup.output).object();
                    const auto opened = result["opened"].toObject();
                    const bool confirmed = lookup.success && result.size() == 1 && launchTarget(opened, instance);
                    status->setText(created + (confirmed ? "Shell recorded · Pane " + opened["pane"].toString() +
                                    "\nInput not requested." : QString("Shell not confirmed.")) +
                                    " No retry sent.\nCheck Operations for " + progress.operation);
                    if (isActiveWindow())
                        announce(status, confirmed ? "Space created. Shell recorded. Input not requested. Check Operations." :
                                                     "Space created. Shell not confirmed. Check Operations.");
                });
                return;
            }
            const auto reason = reply.error.section('\n', -1);
            const auto refusal = QJsonDocument::fromJson(reply.output).object();
            if (!reply.success && replan && refusal["refused"] == "startup_changed") {
                replan(refusal["plan"].toObject());
                return;
            }
            if (!reply.success && refusal["refused"] == "stale" && (!rename || reason == "gentrix: Stale: local keeper changed")) {
                status->setText("The local keeper changed. Nothing submitted. Open a new window to review this desk.");
            } else if (!reply.success && (reply.output.isEmpty() || (rename && refusal["refused"].isString())) &&
                (reason == "gentrix: Conflict" || reason == "gentrix: Invalid" || reason == "gentrix: Stale"
                 || reason == "gentrix: Exited" || reason == "gentrix: Exhausted" || reason == "gentrix: StorageBlocked"
                 || (rename && (reason == "gentrix: Missing" || reason == "gentrix: Unsupported")))) {
                if (reason == "gentrix: Exhausted") {
                    status->setText("Limit reached. Check keeper slots and journal reserves. No retry sent.");
                    cancel->setText("Close");
                    limits->show();
                    if (auto *name = qobject_cast<QLineEdit *>(input)) {
                        name->setReadOnly(true);
                        name->setEnabled(true);
                    }
                    if (QApplication::activeModalWidget() == this) limits->setFocus();
                    return;
                }
                if (rename) {
                    status->setText("Rename refused · " + reason + "\nRefresh the desk to see the current layout. No retry sent.");
                } else if (auto *name = qobject_cast<QLineEdit *>(input)) {
                    status->setText(reason.endsWith("Conflict") ? "Name already in use. Choose another name."
                        : reason.endsWith("Invalid") ? "Invalid space name. Choose another name."
                        : "Cannot create this space · " + reason);
                    name->setEnabled(true);
                    if (QApplication::activeModalWidget() == this) name->setFocus();
                    return;
                } else {
                    status->setText("Move refused. Refresh the layout and review again.\n" + reason);
                }
            } else if (!operation.isEmpty()) {
                // An empty reply may be a committed edit. Reuse the exact same
                // validator on one read of its reservation, never another edit.
                status->setText((rename ? "Checking rename operation " : "Checking move operation ") + operation + "…");
                cancel->setText("Close");
                run({"inspect", operation}, [this, receipt, operation, rename](const Reply &lookup) {
                    const auto recorded = lookup.success ? receipt(lookup.output) : QString();
                    if (!recorded.isEmpty()) return complete(recorded);
                    status->setText((rename ? "Rename not confirmed. Check Operations for " : "Move not confirmed. Check Operations for ")
                                    + operation + ". No retry sent.");
                    if (QApplication::activeModalWidget() == this) cancel->setFocus();
                });
                return;
            } else {
                if (reason.startsWith("gentrix: Space ") && reason.contains("Shell not started"))
                    status->setText(reason);
                else if (reason.startsWith("gentrix: Space ") && reason.contains("Shell not confirmed"))
                    status->setText(reason + "\nCheck Operations before requesting another shell.");
                else
                    status->setText("Result unknown. Check local spaces and Operations before trying again.\n" + reply.error);
            }
            cancel->setText("Close");
            if (QApplication::activeModalWidget() == this) cancel->setFocus();
        }, payload);
    }

    void reject() override
    {
        if (!pending)
            QDialog::reject();
    }

    ButtonActivation approval{this};
    LaunchProgress progress;
    const QJsonObject instance;
    QVBoxLayout *fields = new QVBoxLayout;
    QHBoxLayout *row = new QHBoxLayout;
    QLabel *status = note({});
    QPushButton *cancel = new QPushButton("Cancel");
    QPushButton *confirm = new QPushButton;
    QPushButton *limits = new QPushButton("Keeper limits…");

private:
    std::function<void(QString)> callback;
    QProcess *active = nullptr;
    QByteArray output, errors;
    bool oversized = false;
    bool pending = false;
};

class NewSpaceDialog final : public SpaceDialog {
public:
    NewSpaceDialog(QWidget *parent, const QJsonObject &instance, SpaceStarts *starts, SpaceCreated submit)
        : SpaceDialog(parent, "newSpace", "Create space", instance,
                      [this, submit = std::move(submit)](const QString &id) { submit(id, allocation); })
    {
        resize(570, 460);
        auto *name = new LocalField;
        name->setObjectName("spaceName");
        name->setAccessibleName("Space name");
        fields->addWidget(note("Space name"));
        auto *naming = new QHBoxLayout;
        auto *suggest = new QPushButton("Suggest name");
        suggest->setObjectName("spaceSuggest");
        suggest->setAutoDefault(false);
        suggest->setAccessibleDescription("Check for an unused name on this machine. No reservation or launch.");
        naming->addWidget(name, 1);
        naming->addWidget(suggest);
        fields->addLayout(naming);
        name->installEventFilter(this);
        auto *startup = new QHBoxLayout;
        startup->addWidget(note("Startup for this space"));
        preset->setObjectName("spacePreset");
        preset->setAccessibleName("Startup for this space only");
        preset->addItem("Profile default", QString());
        const auto recent = starts->recent(instance);
        preset->addItem(recent == "empty" ? "Empty launcher · Last used here" : "Empty launcher", "empty");
        preset->addItem(recent == "shell" ? "Plain shell on Host · Last used here" : "Plain shell on Host", "shell");
        startup->addWidget(preset, 1);
        fields->addLayout(startup);
        auto *policy = new QPlainTextEdit("Checking new-space settings…");
        policy->setObjectName("spaceStartup");
        policy->setAccessibleName("Startup plan");
        policy->setReadOnly(true);
        policy->setTabChangesFocus(true);
        policy->setMinimumHeight(4 * policy->fontMetrics().lineSpacing() + 24);
        fields->addWidget(policy, 1);
        auto *submissions = new QPushButton("Submissions…");
        submissions->setObjectName("spaceDrafts");
        submissions->setAutoDefault(false);
        row->insertWidget(0, submissions);
        auto *background = new QPushButton("Create in background");
        background->setObjectName("spaceBackground");
        background->setAutoDefault(false);
        row->insertWidget(row->count() - 1, background);
        auto *guide = note("Background keeps this form open. Submitted names are saved on this device. No input requested.");
        fields->addWidget(guide);
        auto *latest = note({});
        latest->setObjectName("spaceBackgroundStatus");
        fields->addWidget(latest);
        const auto offerSuggestion = [this, name, starts, suggest] {
            suggest->setEnabled(name->isEnabled() && name->text().isEmpty() && !starts->busy() && !looking && !review.isEmpty());
        };
        const auto validate = [this, name, starts, background, offerSuggestion] {
            const auto text = name->text();
            const bool valid = validSpaceName(text);
            approval.cancel();
            confirm->setEnabled(valid && !review.isEmpty() && !starts->busy());
            offerSuggestion();
            background->setEnabled(valid && !review.isEmpty() && !starts->full());
            status->setText(valid || text.isEmpty() ? QString()
                : "Enter a name of up to 96 UTF-8 bytes without controls or surrounding spaces.");
        };
        connect(name, &QLineEdit::textChanged, this, [this, validate] {
            ++edit;
            validate();
        });
        approval.bind(suggest, [this, instance, name, suggest, validate, offerSuggestion] {
            looking = true;
            validate();
            status->setText("Checking names on this machine…");
            name->setFocus();
            fetch(this, {"space-suggest", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
                  [this, instance, name, suggest, offerSuggestion, requested = edit](const QJsonObject &data) {
                looking = false;
                offerSuggestion();
                if (edit != requested || !suggest->isEnabled() || !name->hasFocus() ||
                    QApplication::activeModalWidget() != this) {
                    if (edit == requested && name->isEnabled()) status->clear();
                    return;
                }
                const auto proposed = data["name"].toString();
                if (data["instance"] == instance && validSpaceName(proposed)) {
                    name->setText(proposed);
                    name->selectAll();
                    status->setText("Available when checked · Edit or confirm this name. It is not reserved.");
                } else if (data["refused"] == "exhausted") {
                    status->setText("Spaces full · No name reserved.");
                } else {
                    status->setText("Could not check names on this machine. Nothing created.");
                }
                announce(status, status->text());
            });
        });
        auto update = [this, starts, latest, validate] {
            latest->setText(starts->status());
            latest->setVisible(!latest->text().isEmpty());
            cancel->setText(starts->busy() ? "Close" : "Cancel");
            validate();
        };
        update();
        connect(starts, &SpaceStarts::changed, this, [this, update, latest] {
            update();
            if (QApplication::activeModalWidget() == this) announce(latest, latest->text());
        });
        approval.bind(background, [this, name, instance, starts] {
            if (name->isReadOnly() || !name->isEnabled() || starts->full()) return;
            // Hand off exactly this revision. No callback may consume a later
            // edit, even if it happens to spell the same name.
            starts->submit(instance, name->text(), review);
            name->resetQuery();
            name->setFocus();
        });
        approval.bind(submissions, [this, instance, name] {
            showSpaceDrafts(this, instance, name->text().isEmpty(), [this, name](const QString &text) {
                if (!name->text().isEmpty() || name->isReadOnly() || !name->isEnabled()) return;
                name->setText(text);
                name->setFocus();
            });
        });
        const auto showPlan = [this, instance, policy, validate](const QJsonObject &data) {
            review.clear();
            mode = data["mode"].toString();
            QString description;
            if (mode == "shell" && !hostShellMode(data).isEmpty() && data["cwd"].toString().startsWith('/'))
                description = "Opens one Plain shell on Host.\nProgram: " + quotedLiteral(data["program"])
                            + "\n" + hostShellMode(data) + "\nDirectory: " + quotedLiteral(data["cwd"]);
            else if (mode == "unavailable" && data["shell"].isObject())
                description = "Creates an empty space without a substitute.\n" + hostShellIssue(data);
            else if (mode == "empty")
                description = "Creates an empty space on this machine.";
            else if (mode == "unavailable")
                description = data["tool"].toString() + " · " + data["environment"].toString()
                            + " unavailable. Creates an empty space without a substitute.";
            else if (mode == "rejected")
                description = "Profile rejected. Creates an empty space without launching a tool.";
            const auto choice = preset->currentData().toString();
            const bool verified = !instance.isEmpty() && data["instance"] == instance &&
                                  data["preset"].toString() == choice && !description.isEmpty();
            const bool blocked = verified && choice == "shell" && (mode == "unavailable" || mode == "rejected");
            if (verified && (choice.isEmpty() || mode == choice)) review = data["review"].toString();
            if (blocked) {
                const auto reason = mode == "rejected" ? QString("Profile rejected.")
                    : data["shell"].isObject() ? hostShellIssue(data) : "Terminal default: " + data["environment"].toString() + ".";
                description = "Plain shell on Host unavailable. " + reason + " No space will be created. Choose another startup or repair Settings.";
            } else if (review.isEmpty()) {
                description = "Cannot verify startup on this machine. Refresh the desk and try again.";
            }
            policy->setPlainText(description);
            validate();
        };
        approval.bind(confirm, [this, name, instance, showPlan, background, starts] {
            background->setEnabled(false);
            mutate({"space-new", "--announce", "--review", review, "--remember", name->text()}, name, [this, instance, starts](const QByteArray &out) {
                const auto data = QJsonDocument::fromJson(out).object();
                const auto space = data["space"].toString();
                if (data["mode"].toString() != mode || !canonicalId(space))
                    return QString();
                if (mode == "shell") {
                    allocation = data["allocation"].toObject();
                    const auto target = allocation["target"].toObject();
                    if (!progress.matches(allocation, space, instance) || target["pane"] != data["pane"] ||
                        allocation["operation"] != data["startupOperation"])
                        return QString();
                } else if (!progress.operation.isEmpty() || data.contains("pane") || data.contains("allocation") || data.contains("startupOperation")) {
                    return QString();
                }
                starts->remember(instance, mode);
                return space;
            }, {}, [this, name, showPlan](const QJsonObject &replacement) {
                showPlan(replacement);
                name->setEnabled(true);
                status->setText("Startup settings changed. Nothing was created. Check the new plan before confirming.");
                if (QApplication::activeModalWidget() == this) name->setFocus();
            });
        });
        const auto loadPlan = [this, showPlan] {
            QStringList request{"space-plan"};
            const auto choice = preset->currentData().toString();
            if (!choice.isEmpty()) request << "--startup" << choice;
            run(request, [showPlan](const Reply &reply) {
                showPlan(reply.success ? QJsonDocument::fromJson(reply.output).object() : QJsonObject{});
            });
        };
        connect(preset, &QComboBox::currentIndexChanged, this, [this, policy, loadPlan, validate] {
            review.clear();
            validate();
            policy->setPlainText("Checking startup for this space…");
            loadPlan();
        });
        connect(starts, &SpaceStarts::settingsChanged, this, [this, instance, validate, loadPlan, policy]
                (const QJsonObject &owner, const QString &rejected) {
            if (instance != owner || review != rejected) return;
            review.clear();
            validate();
            policy->setPlainText("Startup changed · Checking the new plan…");
            loadPlan();
        });
        name->setFocus();
        open();
        loadPlan();
    }

private:
    bool eventFilter(QObject *watched, QEvent *event) override
    {
        if (event->type() == QEvent::EnabledChange || event->type() == QEvent::ReadOnlyChange) {
            if (auto *field = qobject_cast<QLineEdit *>(watched))
                preset->setEnabled(field->isEnabled() && !field->isReadOnly());
        }
        if (event->type() == QEvent::InputMethod) {
            ++edit;
            approval.cancel();
            if (looking) status->clear();
        }
        return SpaceDialog::eventFilter(watched, event);
    }

    QComboBox *preset = new QComboBox;
    quint64 edit = 0;
    bool looking = false;
    QString mode, review;
    QJsonObject allocation;
};

class RenameSpaceDialog final : public SpaceDialog {
public:
    RenameSpaceDialog(QWidget *parent, const QJsonObject &layout, const QString &space,
                      std::function<void(QString)> submitted, std::function<void()> renamed)
        : SpaceDialog(parent, "renameSpace", "Rename space", layout["instance"].toObject(),
                      [renamed = std::move(renamed)](const QString &) { renamed(); })
    {
        resize(520, 360);
        const auto revision = layout["revision"].toString();
        const auto next = revision.toULongLong() + 1;
        QString current;
        QStringList reserved{"home"};
        for (const auto &value : layout["spaces"].toArray()) {
            const auto entry = value.toObject();
            if (entry["id"] == space)
                current = entry["name"].toString();
            else
                reserved.append(entry["name"].toString().toLower());
        }
        if (space == layout["space"].toString() || !canonicalId(space) || current.isEmpty()
            || !canonicalId(instance["boot"].toString()) || !canonicalId(instance["keeper"].toString())
            || !next || revision != QString::number(next - 1)) {
            status->setText(space == layout["space"].toString() ? "Home cannot be renamed."
                : "Cannot verify this space. Refresh the desk to see the current layout.");
            cancel->setText("Close");
            open();
            return;
        }

        auto *review = new QPlainTextEdit;
        review->setObjectName("renameSpaceReview");
        review->setAccessibleName("Space to rename");
        review->setReadOnly(true);
        review->setTabChangesFocus(true);
        review->setPlainText("Current name: " + quotedLiteral(current) + "\nSpace ID: " + space
                             + "\nLayout revision: " + revision);
        fields->addWidget(review, 1);
        fields->addWidget(note("Only the name changes in all windows. The space ID, open and parked tabs, "
                               "tasks and input grants stay the same. Processes keep running."));
        fields->addWidget(note("New space name"));
        auto *name = new LocalField;
        name->setObjectName("renameSpaceName");
        name->setAccessibleName("New space name");
        fields->addWidget(name);
        cancel->setAutoDefault(false);
        cancel->setDefault(false);
        connect(name, &QLineEdit::textChanged, this, [this, current, reserved = std::move(reserved)](const QString &text) {
            approval.cancel();
            QString issue;
            if (text == current)
                issue = "Enter a different name.";
            else if (!validSpaceName(text))
                issue = "Enter a name of up to 96 UTF-8 bytes without controls or surrounding spaces.";
            else if (reserved.contains(text.toLower()))
                issue = "Name already in use. Choose another name.";
            confirm->setEnabled(issue.isEmpty());
            status->setText(issue);
        });
        approval.bind(confirm, [this, name, space, revision, next, submitted = std::move(submitted)] {
            const auto operation = QUuid::createUuid().toString(QUuid::Id128);
            const auto payload = name->text().toUtf8();
            submitted(operation);
            mutate({"space-rename", instance["boot"].toString(), instance["keeper"].toString(), space, revision,
                    "--operation", operation}, name, [this, operation, space, next](const QByteArray &out) {
                const auto outcome = QJsonDocument::fromJson(out).object();
                const auto changed = outcome["renamed_space"].toObject();
                if (outcome.size() != 1 || changed.size() != 4 || changed["operation"] != operation ||
                    changed["instance"] != instance || changed["space"] != space || changed["revision"] != QString::number(next))
                    return QString();
                return space;
            }, operation, {}, payload);
        });
        name->setText(current);
        name->selectAll();
        name->setFocus();
        open();
    }
};

class MoveDialog final : public SpaceDialog {
public:
    MoveDialog(QWidget *parent, const QJsonObject &layout, const QStringList &tabs,
               const QString &initial, std::function<void(QString)> submitted, std::function<void(QString)> moved)
        : SpaceDialog(parent, "move", tabs.size() == 1 ? QString("Move tab") :
                      QString("Move %1 tabs").arg(tabs.size()), layout["instance"].toObject(), std::move(moved)),
          layoutRevision(layout["revision"].toString())
    {
        resize(640, tabs.size() == 1 ? 470 : 590);
        row->insertWidget(0, copy);
        const auto home = layout["space"].toString();
        QHash<QString, QJsonObject> live;
        for (const auto &value : layout["tabs"].toArray()) {
            const auto entry = value.toObject();
            if (!entry.contains("end") && !entry["hold"].isObject())
                live.insert(entry["id"].toString(), entry);
        }
        QHash<QString, QString> projects;
        for (const auto &value : layout["tasks"].toArray()) {
            const auto binding = value.toObject();
            if (binding.contains("project"))
                projects.insert(binding["run"].toString(), binding["project"].toString());
        }
        source = live.value(tabs.first())["space"].toString(home);
        for (const auto &id : tabs) {
            const auto entry = live.take(id);
            if (entry.isEmpty() || entry["space"].toString(home) != source) {
                status->setText("Selection changed. Refresh and select the original tabs again.");
                open();
                return;
            }
            const auto root = entry["root"].toObject();
            Member member{id, entry["revision"].toString(), projects.value(root["run"].toString()), {root["pane"]}};
            for (const auto &branch : entry["splits"].toArray())
                member.panes.append(branch.toObject()["target"].toObject()["pane"]);
            pairs << id << member.revision;
            members.append(std::move(member));
        }
        empties = std::none_of(live.cbegin(), live.cend(), [&](const auto &entry) {
            return entry["space"].toString(home) == source;
        });
        const auto addSpace = [this](const QString &id, const QString &name) {
            if (id == source)
                sourceName = name;
            else
                destination->addItem(name, id);
        };
        addSpace(home, "Home");
        for (const auto &value : layout["spaces"].toArray()) {
            const auto space = value.toObject();
            addSpace(space["id"].toString(), space["name"].toString());
        }
        if (!initial.isEmpty())
            destination->setCurrentIndex(destination->findData(initial));
        fields->addWidget(note("Destination space"));
        destination->setObjectName("moveDestination");
        destination->setAccessibleName("Destination space");
        destination->setEnabled(destination->count() > 0);
        fields->addWidget(destination);
        preview->setObjectName("moveReview");
        preview->setAccessibleName("Whole tab move review");
        preview->setReadOnly(true);
        fields->addWidget(preview, 1);
        fields->addWidget(note("All panes move together. Processes keep running, drafts stay with their terminals "
                               "and working directories do not change. No machine migration."));
        connect(destination, &QComboBox::currentIndexChanged, this, &MoveDialog::review);
        approval.bind(confirm, [this, submitted = std::move(submitted)] {
            copy->reset();
            const auto target = destination->currentData().toString();
            const bool group = members.size() > 1;
            const auto operation = QUuid::createUuid().toString(QUuid::Id128);
            submitted(operation);
            const auto args = group ? QStringList{"move-tabs", instance["boot"].toString(),
                    instance["keeper"].toString(), source, target, layoutRevision, "--operation", operation} + pairs :
                QStringList{"move", pairs[0], pairs[1], source, target, layoutRevision, "--operation", operation};
            mutate(args, destination, [this, target, group](const QByteArray &out) {
                const auto outcome = QJsonDocument::fromJson(out).object();
                const auto changed = outcome[group ? "moved_tabs" : "changed"].toObject();
                if (outcome.size() != 1 || changed["instance"] != instance || changed["destination"] != target)
                    return QString();
                if (!group && (!changed["hold"].isNull() || changed.contains("closed") || changed.contains("stops")))
                    return QString();
                if (group && (changed["source"] != source ||
                    changed["layout"] != QString::number(layoutRevision.toULongLong() + members.size())))
                    return QString();
                const auto results = group ? changed["tabs"].toArray() : QJsonArray{changed};
                if (results.size() != members.size())
                    return QString();
                for (int i = 0; i < members.size(); ++i) {
                    const auto result = results.at(i).toObject();
                    if (result["tab"] != members[i].id ||
                        result["revision"] != QString::number(members[i].revision.toULongLong() + 1))
                        return QString();
                }
                return target;
            }, operation);
        });
        cancel->setFocus();
        open();
        review();
    }

private:
    void review()
    {
        approval.cancel();
        copy->reset();
        confirm->setEnabled(false);
        preview->clear();
        const auto target = destination->currentData().toString();
        const auto name = destination->currentText();
        if (target.isEmpty()) {
            status->setText("Create another space before moving this tab.");
            return;
        }
        status->setText("Checking tabs and destination…");
        const bool group = members.size() > 1;
        const auto read = LayoutPreview::wholeTabs(instance, source, layoutRevision, pairs, target);
        run({"observe"}, [this, target, name, group, read](const Reply &reply) {
            if (destination->currentData().toString() != target) return;
            const auto data = QJsonDocument::fromJson(reply.output).object();
            const auto reviewed = group ? data["tabs"].toArray() : QJsonArray{data};
            status->setText(group && reply.error.contains("Unsupported")
                ? "This keeper cannot move tabs together. Nothing moved."
                : "Review unavailable or layout changed. Refresh the layout and review again.");
            if (!reply.success || instance.isEmpty() || data["instance"] != instance
                || layoutRevision.isEmpty() || data["layout"] != layoutRevision || reviewed.size() != members.size()
                || sourceName.isEmpty() || data["sourceName"] != sourceName || data["source"] != source
                || data["destinationName"] != name || data["destination"] != target
                || data["emptiesSource"] != QJsonValue(empties))
                return;
            QString text = "From: " + sourceName + "\nSpace ID: " + source + "\nTo: " + name + "\nSpace ID: " + target
                + "\nLayout revision: " + layoutRevision;
            for (int i = 0; i < members.size(); ++i) {
                const auto &member = members.at(i);
                const auto item = reviewed.at(i).toObject();
                const auto project = item["project"].toObject();
                if (item["tab"] != member.id || member.revision.isEmpty() || item["revision"] != member.revision
                    || project["id"].toString() != member.project || item["panes"] != member.panes
                    || (!member.project.isEmpty() && project["root"].toString().isEmpty()))
                    return;
                text += "\n\nTab: " + member.id + "\nTab revision: " + member.revision + "\nPanes:";
                for (const auto &pane : member.panes)
                    text += '\n' + pane.toString();
                if (!member.project.isEmpty())
                    text += "\nProject stays attached: " + project["root"].toString() + "\nProject ID: " + member.project;
            }
            preview->setPlainText(text);
            status->setText(empties ? "No open tabs will remain in the source space. Parked tabs stay there." :
                                      "Other tabs stay in the source space.");
            copy->verified(read);
            confirm->setEnabled(true);
        }, read);
    }

    struct Member {
        QString id, revision, project;
        QJsonArray panes;
    };
    QList<Member> members;
    QStringList pairs;
    QString layoutRevision, source, sourceName;
    bool empties = false;
    LayoutPreview *copy = new LayoutPreview(approval);
    QComboBox *destination = new QComboBox;
    QPlainTextEdit *preview = new QPlainTextEdit;
};

} // namespace

SpaceDrop::SpaceDrop(QListWidget *list, std::function<void(QString, QString)> review)
    : DropMarker(list->viewport()), list(list), review(std::move(review))
{
    setObjectName("spaceDrop");
    setAttribute(Qt::WA_TransparentForMouseEvents);
    setTextFormat(Qt::PlainText);
    setAlignment(Qt::AlignCenter);
    hide();
    pause.setSingleShot(true);
    pause.setTimerType(Qt::PreciseTimer);
    pause.setInterval(400);
    connect(&pause, &QTimer::timeout, this, [this] { describe(true); });
    connect(list->verticalScrollBar(), &QScrollBar::valueChanged, this, &SpaceDrop::cancel);
}

void SpaceDrop::cancel()
{
    pause.stop();
    target.clear();
    hide();
}

void SpaceDrop::setSource(const QString &space)
{
    if (source != space) {
        cancel();
        source = space;
    }
}

QListWidgetItem *SpaceDrop::hit(QPoint global) const
{
    const auto point = list->viewport()->mapFromGlobal(global);
    if (source.isEmpty() || !list->isVisible() || !list->viewport()->rect().contains(point))
        return nullptr;
    auto *item = list->itemAt(point);
    return item && item->data(Qt::UserRole).toString() != source ? item : nullptr;
}

void SpaceDrop::describe(bool ready)
{
    invalidate();
    const QString hint = ready ? "Release to review" : "Hold here";
    setText(fontMetrics().elidedText(hint + " · " + name, Qt::ElideRight, width() - 10));
    deskStyle(this, ready ? "background: palette(alternate-base); border: 2px solid palette(link); border-radius: 6px;"
                        : "background: palette(button); border: 1px dashed palette(window-text); border-radius: 6px;");
}

void SpaceDrop::hover(QPoint global)
{
    auto *item = hit(global);
    if (!item) {
        cancel();
        return;
    }
    const auto id = item->data(Qt::UserRole).toString();
    const auto rect = list->visualItemRect(item);
    if (target == id && geometry() == rect)
        return;
    target = id;
    name = item->data(Qt::UserRole + 1).toString();
    setGeometry(rect);
    describe(false);
    show();
    pause.start();
}

void SpaceDrop::release(const QString &tab, QPoint global)
{
    auto *item = hit(global);
    if (!displayed() || pause.isActive() || !item || item->data(Qt::UserRole).toString() != target ||
        list->visualItemRect(item) != geometry())
        return;
    const QString id = target;
    cancel();
    review(tab, id);
}

void newSpace(QWidget *parent, const QJsonObject &instance, SpaceStarts *starts, SpaceCreated submit)
{
    new NewSpaceDialog(parent, instance, starts, std::move(submit));
}

void renameSpace(QWidget *parent, const QJsonObject &layout, const QString &space,
                 std::function<void(QString)> submitted, std::function<void()> renamed)
{
    new RenameSpaceDialog(parent, layout, space, std::move(submitted), std::move(renamed));
}

void moveTabs(QWidget *parent, const QJsonObject &layout, const QStringList &tabs,
              const QString &initial, std::function<void(QString)> submitted, std::function<void(QString)> moved)
{
    new MoveDialog(parent, layout, tabs, initial, std::move(submitted), std::move(moved));
}
