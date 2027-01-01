#include "power.h"
#include "announce.h"
#include "colors.h"
#include "fetch.h"
#include "list_activation.h"
#include "profile_import.h"
#include "search.h"
#include "scene.h"

#include <QButtonGroup>
#include <QComboBox>
#include <QDialog>
#include <QRadioButton>
#include <QScreen>
#include <QScrollArea>
#include <QScrollBar>
#include <QSysInfo>
#include <QVBoxLayout>
#include <utility>

namespace {
using namespace ProfileUi;

bool counter(const QString &text)
{
    bool ok;
    const auto value = text.toULongLong(&ok);
    return ok && QString::number(value) == text;
}

QString reasonText(const QJsonValue &reason)
{
    if (reason == "default") return "Default";
    if (reason == "selected") return "Selected";
    if (reason == "task_unavailable") return "Task leader exited or became unavailable";
    if (reason == "inhibitor_lost") return "Sleep inhibitor lost";
    return {};
}

QString refusal(const QJsonValue &reason)
{
    if (reason == "unsupported") return "Sleep prevention is unsupported here.";
    if (reason == "denied") return "Permission denied.";
    if (reason == "conflict") return "Power changed since review.";
    if (reason == "stale") return "The original keeper, run or revision changed.";
    if (reason == "busy") return "The keeper is busy.";
    if (reason == "exited") return "The original task leader exited.";
    if (reason == "offline") return "The host or sleep service did not respond.";
    return reason.isString() ? "Request refused: " + reason.toString() + "." : "No verified reply.";
}

class Power final : public QDialog {
public:
    Power(QWidget *parent, const QJsonObject &owner, const Ticket &candidate, bool readOnly)
        : QDialog(parent), instance(owner), ticket(candidate)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("powerDialog");
        const auto machine = QSysInfo::machineHostName();
        setWindowTitle("Power · Local · " + machine);
        resize(QSize(660, readOnly ? 495 : 640).boundedTo(screen()->availableGeometry().size()));
        deskStyle(this, "QLabel#powerState { font-weight: 600; }"
                        "QPushButton#powerApply:enabled { background: palette(alternate-base); color: palette(link); }");
        auto *box = new QVBoxLayout(this);
        auto *body = new QWidget;
        auto *content = new QVBoxLayout(body);
        content->setContentsMargins(4, 4, 4, 4);
        auto *identity = label("powerOwner");
        identity->setText("Local · " + machine + (readOnly ? " · Read-only" : "") +
                          "\nKeeper: " + instance["keeper"].toString() + "\nBoot: " + instance["boot"].toString());
        content->addWidget(identity);
        content->addWidget(state);
        auto *scope = label("powerScope");
        scope->setText("Sleep prevention covers all local workspaces on this keeper. It survives closing windows and restarting the node, "
                       "but resets to Never when the keeper stops. It is not saved in the profile.");
        content->addWidget(scope);
        if (!readOnly) addChoices(content);
        auto *root = parent;
        while (root->parentWidget()) root = root->parentWidget();
        if (auto *scene = root->findChild<DeskScene *>("deskScene", Qt::FindDirectChildrenOnly))
            addRendering(content, scene);
        content->addStretch();
        scroll->setAccessibleName("Keeper sleep prevention and window rendering");
        scroll->setFrameShape(QFrame::NoFrame);
        scroll->setWidgetResizable(true);
        scroll->setWidget(body);
        box->addWidget(scroll, 1);
        auto *impact = label("powerImpact");
        impact->setText("Preventing system sleep can drain the battery. Display blanking, screen lock and system settings stay unchanged. "
                        "To release, choose Never and Apply sleep in a writable window.");
        box->addWidget(impact);
        box->addWidget(status);
        auto *bar = new QHBoxLayout;
        bar->addWidget(refresh);
        bar->addStretch();
        bar->addWidget(closeButton);
        if (apply) {
            bar->addWidget(apply);
            activation.bind(apply, [this] { change(); });
        }
        box->addLayout(bar);
        activation.bind(refresh, [this] { read(); });
        activation.bind(closeButton, [this] { reject(); });
        open();
        closeButton->setFocus();
        read();
    }

private:
    void addRendering(QVBoxLayout *box, DeskScene *scene)
    {
        using Mode = DeskScene::Rendering;
        auto *row = new QHBoxLayout;
        auto *title = new QLabel("Rendering · This window only");
        auto *mode = new QComboBox;
        mode->setObjectName("powerRendering");
        mode->setAccessibleName(title->text());
        title->setBuddy(mode);
        for (const auto value : {Mode::Battery, Mode::Balanced, Mode::Performance})
            mode->addItem(DeskScene::renderingName(value), int(value));
        row->addWidget(title);
        row->addWidget(mode, 1);
        box->addSpacing(8);
        box->addLayout(row);
        auto *detail = label("powerRenderingEffect");
        box->addWidget(detail);
        auto explain = [this, scene, mode, detail] {
            activation.cancel();
            mode->setCurrentIndex(mode->findData(int(scene->rendering())));
            const QString effect = scene->memoryPressure() ? "Memory pressure overrides rendering. Effects paused." :
                                   scene->rendering() == Mode::Battery ? "Decorative motion paused." :
                                   scene->rendering() == Mode::Performance ? "Faster previews can use more CPU." : "Default rate.";
            const auto rate = scene->hiddenInterval() == 1000 ? QString("once per second")
                : QString("%1 updates/s").arg(1000 / scene->hiddenInterval());
            detail->setText(effect + " Busy hidden panes: up to " + rate + ". Applies immediately until this window closes. "
                            "No change to running tasks, output collection or sleep.");
            mode->setAccessibleDescription(detail->text());
        };
        explain();
        connect(scene, &DeskScene::renderingChanged, this, [explain, detail] {
            explain();
            announce(detail, detail->text());
        });
        connect(mode, &QComboBox::activated, scene, [scene, mode](int index) {
            scene->setRendering(Mode(mode->itemData(index).toInt()));
        });
    }

    void addChoices(QVBoxLayout *box)
    {
        auto *heading = new QLabel("Prevent system sleep");
        box->addWidget(heading);
        choices = new QButtonGroup(this);
        auto add = [&](const QString &name, const QString &title) {
            auto *radio = new QRadioButton(title);
            radio->setObjectName(name);
            choices->addButton(radio);
            box->addWidget(radio);
            return radio;
        };
        never = add("powerNever", "Never");
        never->setAccessibleDescription("Release this keeper’s sleep inhibitor.");
        active = add("powerActive", "During active work");
        task = label("powerTask");
        task->setIndent(20);
        box->addWidget(task);
        auto *lifetime = label("powerLifetime");
        lifetime->setIndent(20);
        lifetime->setText("Only while this run’s original leader is alive, even if moved or parked. An idle shell counts. "
                          "Never follows another task or a replacement run.");
        box->addWidget(lifetime);
        active->setAccessibleDescription(ticket.task.isEmpty() ? lifetime->text() :
            "Task: " + ticket.task + " · Run: " + ticket.target["run"].toString() + " · " + lifetime->text());
        continuous = add("powerContinuous", "Continuous");
        continuous->setAccessibleDescription("Prevent sleep even when no task is running.");
        apply = button("powerApply", "Apply sleep");
        connect(choices, &QButtonGroup::buttonToggled, this, [this](QAbstractButton *, bool checked) {
            activation.cancel();
            if (checked) preview();
        });
    }

    void reject() override
    {
        if (!saving) QDialog::reject();
    }

    bool compatible(const QJsonObject &target) const
    {
        return target["instance"] == instance && destinationId(target["pane"].toString()) &&
               destinationId(target["run"].toString()) && destinationId(target["attempt"].toString()) &&
               counter(target["occupant"].toString());
    }

    bool verified(const QJsonObject &reply) const
    {
        const auto power = reply["power"].toObject();
        const auto mode = power["mode"];
        return reply["instance"] == instance && counter(power["revision"].toString()) && !reasonText(power["reason"]).isEmpty() &&
               (mode == "never" || mode == "continuous" ||
                (mode.toObject().size() == 1 && compatible(mode.toObject()["active"].toObject())));
    }

    QStringList command(QStringList args) const
    {
        args << "--instance" << instance["boot"].toString() << instance["keeper"].toString();
        return args;
    }

    void begin(const QString &message)
    {
        activation.cancel();
        delete std::exchange(checking, nullptr);
        current = {};
        state->setText(message);
        status->clear();
        refresh->setEnabled(false);
        closeButton->setEnabled(!saving);
        if (!choices) return;
        if (auto *selected = choices->checkedButton()) {
            choices->setExclusive(false);
            selected->setChecked(false);
            choices->setExclusive(true);
        }
        for (auto *radio : choices->buttons()) radio->setEnabled(false);
        task->clear();
        apply->setEnabled(false);
    }

    void read(const QString &notice = {})
    {
        begin(notice + "Checking this keeper…");
        fetch(this, command({"power"}), [this, notice](const QJsonObject &reply) {
            if (verified(reply)) {
                present(reply["power"].toObject(), notice);
                return;
            }
            refresh->setEnabled(true);
            state->setText("Sleep prevention unknown · " + refusal(reply["refused"]));
            status->setText(notice + "Refresh to recheck. If the keeper changed, reopen Settings from the current desk.");
            announce(status, state->text() + " " + status->text());
        });
    }

    void present(const QJsonObject &power, const QString &notice)
    {
        current = power;
        const auto mode = power["mode"];
        const auto held = mode.toObject()["active"].toObject();
        const QString name = mode == "never" ? "Never · Not preventing sleep" :
                             mode == "continuous" ? "Continuous · Preventing sleep" : "During active work · Preventing sleep";
        state->setText("At last check: " + name + "\nReason: " + reasonText(power["reason"]) + " · Revision " + power["revision"].toString() +
                       (held.isEmpty() ? QString() : "\nRun: " + held["run"].toString()));
        scroll->verticalScrollBar()->setValue(0);
        checkedStatus = notice + "Refresh to check again.";
        status->setText(checkedStatus);
        refresh->setEnabled(true);
        closeButton->setEnabled(true);
        announce(state, state->text() + " " + status->text());
        if (!choices) return;
        never->setEnabled(true);
        continuous->setEnabled(true);
        if (mode == "never") never->setChecked(true);
        if (mode == "continuous") continuous->setChecked(true);
        if (!destinationId(ticket.task) || !compatible(ticket.target)) {
            task->setText("No compatible task. Focus a live pane and reopen Settings.");
        } else if (!held.isEmpty() && held != ticket.target) {
            task->setText("Another run is selected. Choose Never and Apply sleep before selecting a different run.");
        } else {
            const auto identity = "Task: " + ticket.task + "\nRun: " + ticket.target["run"].toString();
            if (!held.isEmpty()) {
                task->setText(identity);
                active->setEnabled(true);
                active->setChecked(true);
                return;
            }
            // Only sample the original leader. A slow task check must not block release.
            task->setText(identity + "\nChecking leader…");
            checking = new QObject(this);
            fetch(checking, {"jobs", "task:" + ticket.task, "--foreground", "--target", targetJson()},
                  [this, identity](const QJsonObject &sample) {
                std::exchange(checking, nullptr)->deleteLater();
                activation.cancel();
                const auto leader = sample["status"].toObject();
                const bool live = leader["target"] == ticket.target && leader["pid"].toInt() > 0 && leader["exit"].isNull();
                task->setText(identity + (live ? QString("\nLeader PID %1").arg(leader["pid"].toInt()) :
                                          QString("\nLeader exited or unavailable. Refresh to recheck.")));
                active->setEnabled(live);
                announce(task, task->text());
            });
        }
    }

    QString targetJson() const { return QString::fromUtf8(QJsonDocument(ticket.target).toJson(QJsonDocument::Compact)); }

    QJsonValue selection() const
    {
        if (active->isChecked()) return QJsonObject{{"active", ticket.target}};
        return continuous->isChecked() ? "continuous" : "never";
    }

    void preview()
    {
        const bool changed = selection() != current["mode"];
        apply->setEnabled(changed);
        const auto effect = never->isChecked() ? QString("Release sleep prevention") :
                            active->isChecked() ? "Prevent sleep for run " + ticket.target["run"].toString() :
                                                 QString("Prevent sleep even with no tasks");
        apply->setAccessibleDescription(effect + " · All workspaces on this keeper");
        status->setText(changed ? effect + " · Not applied" : checkedStatus);
        if (changed) announce(status, status->text());
    }

    void change()
    {
        const auto requested = selection();
        const auto revision = current["revision"].toString();
        QStringList args{"power", requested.toString("active"), revision};
        if (requested.isObject()) args << "--target" << targetJson();
        saving = true;
        begin("Applying the reviewed change…");
        fetch(this, command(std::move(args)), [this, requested, revision](const QJsonObject &reply) {
            saving = false;
            const auto power = reply["power"].toObject();
            if (verified(reply) && power["mode"] == requested && power["reason"] == "selected" &&
                power["revision"].toString().toULongLong() > revision.toULongLong()) {
                present(power, "Applied. ");
                return;
            }
            // Never repeat a write after losing its receipt. Discard the draft and
            // make one pinned read, even if the refusal was a revision conflict.
            const QString result = reply.contains("refused") ? "Not applied. " : "Change unconfirmed. ";
            read(result + refusal(reply["refused"]) + " ");
        });
    }

    const QJsonObject instance;
    const Ticket ticket;
    ButtonActivation activation{this};
    QScrollArea *scroll = new QScrollArea;
    QLabel *state = label("powerState"), *status = label("powerStatus"), *task = nullptr;
    QButtonGroup *choices = nullptr;
    QRadioButton *never = nullptr, *active = nullptr, *continuous = nullptr;
    QPushButton *refresh = button("powerRefresh", "Refresh"), *closeButton = button("powerClose", "Close"), *apply = nullptr;
    QJsonObject current;
    QString checkedStatus;
    QObject *checking = nullptr;
    bool saving = false;
};
} // namespace

void showPower(QWidget *parent, const QJsonObject &instance, const Ticket &candidate, bool readOnly)
{
    new Power(parent, instance, candidate, readOnly);
}
