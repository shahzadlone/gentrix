#include "colors.h"
#include "local_field.h"
#include "temporary.h"
#include "health.h"
#include "park.h"
#include "fetch.h"
#include "list_activation.h"

#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QPushButton>
#include <QRegularExpression>
#include <QSysInfo>
#include <QTreeWidget>
#include <QUuid>
#include <QVBoxLayout>
#include <algorithm>

namespace {
constexpr int limit = 4;

bool validId(const QString &id)
{
    static const QRegularExpression pattern("\\A(?!0{32})[0-9a-f]{32}\\z");
    return pattern.match(id).hasMatch();
}

bool validName(const QString &text)
{
    return !text.isEmpty() && text.size() <= 256 && !text.front().isSpace() && !text.back().isSpace()
        && text.isValidUtf16() && text.toUtf8().size() <= 256
        && std::none_of(text.begin(), text.end(), [](QChar c) { return c.category() == QChar::Other_Control; });
}

bool knownFault(const QString &fault)
{
    return fault == "access" || fault == "damaged" || fault == "full" || fault == "locked" || fault == "unavailable";
}

QLabel *note(const QString &text)
{
    auto *label = new QLabel;
    label->setTextFormat(Qt::PlainText);
    label->setWordWrap(true);
    label->setText(text);
    return label;
}

QPushButton *button(const QString &name, const QString &text)
{
    auto *action = new QPushButton(text);
    action->setObjectName(name);
    action->setAutoDefault(false);
    return action;
}

class TemporaryReview final : public QDialog {
public:
    TemporaryReview(QWidget *parent, const QJsonObject &instance, const QString &fault, bool readOnly)
        : QDialog(parent), instance(instance), fault(fault), readOnly(readOnly), eligible(!readOnly && knownFault(fault))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("temporaryReview");
        setWindowTitle(readOnly ? "Temporary shells · Read only" : "Temporary shells");
        resize(800, 490);
        deskStyle(this, R"(
            QTreeWidget, QLineEdit { background: palette(base); border: 1px solid palette(mid); padding: 5px;
                selection-background-color: palette(highlight); selection-color: palette(highlighted-text); }
            QTreeWidget:focus, QLineEdit:focus { border-color: palette(bright-text); }
            QHeaderView::section { background: palette(button); padding: 6px; border: none; }
            QLabel#temporaryWarning { color: palette(link-visited); }
            QPushButton#temporaryStart:enabled { background: palette(alternate-base); color: palette(link); }
        )");
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(16, 14, 16, 14);
        box->addWidget(note("Local · " + QSysInfo::machineHostName() + " · /bin/sh in the keeper’s Home directory"
                            + "\nBoot: " + instance["boot"].toString() + " · Keeper: " + instance["keeper"].toString()));
        auto *warning = note("Not a sandbox. Programs run with your permissions and can read or change real files. "
                             "Gentrix does not save or restore these sessions or record durable receipts. "
                             "Closing a view does not end the job. Sessions are lost with the keeper.");
        warning->setObjectName("temporaryWarning");
        box->addWidget(warning);

        rows->setObjectName("temporaryRows");
        rows->setAccessibleName("Temporary shells on this keeper");
        rows->setHeaderLabels({"Name", "Operation", "Pane", "Run", "Attempt", "Occupant"});
        rows->setRootIsDecorated(false);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        rows->header()->setSectionResizeMode(0, QHeaderView::Interactive);
        rows->setColumnWidth(0, 200);
        box->addWidget(rows, 1);
        auto *actions = new QHBoxLayout;
        actions->addWidget(refresh);
        actions->addWidget(limits);
        activation.bind(limits, [this] { inspectKeeperLimits(this, this->instance); });
        emergency->setVisible(!readOnly);
        actions->addWidget(emergency);
        actions->addStretch();
        join->setText(readOnly ? "View selected · Read only" : "Open selected shell");
        actions->addWidget(join);
        box->addLayout(actions);

        status->setObjectName("temporaryStatus");
        status->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        box->addWidget(status);
        auto *form = new QHBoxLayout;
        auto *label = new QLabel("New shell name");
        label->setBuddy(name);
        name->setObjectName("temporaryName");
        name->setAccessibleName("New temporary shell name");
        name->setPlaceholderText("1–256 UTF-8 bytes · No controls or outer spaces");
        form->addWidget(label);
        form->addWidget(name, 1);
        form->addWidget(start);
        box->addLayout(form);
        box->addWidget(closeButton, 0, Qt::AlignRight);

        for (auto *action : {start, join, emergency})
            action->installEventFilter(this);
        connect(refresh, &QPushButton::clicked, this, &TemporaryReview::load);
        connect(closeButton, &QPushButton::clicked, this, &TemporaryReview::reject);
        connect(name, &QLineEdit::textChanged, this, [this] {
            activation.cancel();
            start->setEnabled(name->isEnabled() && validName(name->text()));
        });
        activation.bind(start, [this] { submit(); });
        connect(rows, &QTreeWidget::itemSelectionChanged, this, [this] {
            activation.cancel();
            join->setEnabled(rows->isEnabled() && !selected().isEmpty());
            emergency->setEnabled(!this->readOnly && join->isEnabled());
        });
        activation.bind(emergency, [this] {
            const auto session = selected();
            if (this->readOnly || session.isEmpty() || !rows->isEnabled())
                return;
            const QJsonObject scope{{"target", session["target"]}, {"tab", QJsonValue::Null}, {"hold", QJsonValue::Null}};
            reviewEmergency(this, scope, session["name"].toString());
        });
        activation.bind(join, [this] {
            const auto session = selected();
            if (!session.isEmpty() && rows->isEnabled() && acceptLayer(this))
                showTemporary(session, this->readOnly);
        });
        closeButton->setFocus();
        open();
        load();
    }

private:
    bool eventFilter(QObject *watched, QEvent *event) override
    {
        if (event->type() == QEvent::KeyPress || event->type() == QEvent::KeyRelease) {
            const auto *key = static_cast<QKeyEvent *>(event);
            if (key->isAutoRepeat() || key->key() == Qt::Key_Return || key->key() == Qt::Key_Enter)
                return true;
        }
        return QDialog::eventFilter(watched, event);
    }

    bool event(QEvent *event) override
    {
        if (event->type() == QEvent::WindowBlocked || event->type() == QEvent::WindowDeactivate)
            deliver = false;
        return QDialog::event(event);
    }

    void reject() override
    {
        if (!sending) return QDialog::reject();
        // The request is already on its way. Keep its ID visible, not a
        // promise that Escape cancelled the shell or a future input grant.
        deliver = false;
        status->setText("Request sent. No view will open. Checking the result…\nOperation: " + operation);
    }

    QJsonObject selected() const
    {
        const auto *item = rows->currentItem();
        return item && item->isSelected() ? item->data(0, Qt::UserRole).toJsonObject() : QJsonObject();
    }

    // A name is only a label. Both inventory and launch must return a complete,
    // distinct identity on the reviewed keeper before a view can be opened.
    bool validSession(const QJsonObject &session) const
    {
        const auto target = session["target"].toObject();
        const auto occupant = target["occupant"].toString();
        const auto revision = occupant.toULongLong();
        if (session.size() != 3 || !validId(session["operation"].toString()) || !validName(session["name"].toString())
            || target.size() != 5 || target["instance"] != instance || !revision || QString::number(revision) != occupant
            || !validId(target["pane"].toString()) || !validId(target["run"].toString()) || !validId(target["attempt"].toString()))
            return false;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            const auto prior = rows->topLevelItem(i)->data(0, Qt::UserRole).toJsonObject();
            const auto other = prior["target"].toObject();
            if (prior["operation"] == session["operation"] || other["pane"] == target["pane"]
                || other["run"] == target["run"] || other["attempt"] == target["attempt"])
                return false;
        }
        return true;
    }

    bool populate(const QJsonObject &data)
    {
        if (data.size() != 4 || data["instance"] != instance || data["limit"].toInt() != limit
            || (!data["fault"].isNull() && !knownFault(data["fault"].toString())) || !data["sessions"].isArray())
            return false;
        const auto sessions = data["sessions"].toArray();
        if (sessions.size() > limit)
            return false;
        for (const auto &value : sessions) {
            const auto session = value.toObject();
            if (!validSession(session))
                return false;
            const auto target = session["target"].toObject();
            auto *item = new QTreeWidgetItem(rows, {session["name"].toString(), session["operation"].toString(),
                target["pane"].toString(), target["run"].toString(), target["attempt"].toString(), target["occupant"].toString()});
            item->setData(0, Qt::UserRole, session);
            item->setToolTip(0, "<qt>" + session["name"].toString().toHtmlEscaped() + "</qt>");
        }
        return true;
    }

    void busy(bool value)
    {
        refresh->setEnabled(!value);
        limits->setEnabled(!value);
        rows->setEnabled(!value);
        join->setEnabled(!value && !selected().isEmpty());
        emergency->setEnabled(!readOnly && join->isEnabled());
        name->setEnabled(!value && eligible);
        start->setEnabled(name->isEnabled() && validName(name->text()));
        closeButton->setEnabled(!sending);
    }

    void load()
    {
        activation.cancel();
        rows->clear();
        busy(true);
        if (instance.size() != 2 || !validId(instance["boot"].toString()) || !validId(instance["keeper"].toString())) {
            status->setText("No verified keeper. Close and review the current desk.");
            return;
        }
        status->setText(result + "Checking temporary shells…");
        fetch(this, {"temporary", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
              [this](const QJsonObject &data) {
            if (!populate(data)) {
                rows->clear();
                eligible = false;
                busy(false);
                status->setText(result + "Inventory not verified for this keeper. Refresh to inspect only.");
                return;
            }
            const auto current = data["fault"].toString();
            const int count = rows->topLevelItemCount();
            if (!submitted.isEmpty()) {
                for (int i = 0; i < count; ++i) {
                    const auto session = rows->topLevelItem(i)->data(0, Qt::UserRole).toJsonObject();
                    if (session["operation"] == operation && session["name"] == submitted) {
                        result = "Temporary shell found on this keeper. No input requested. Select its row to open it.\nOperation: " + operation + "\n";
                        submitted.clear();
                        break;
                    }
                }
            }
            QString summary = QString("%1 of %2 temporary shells · ").arg(count).arg(limit)
                + (current.isEmpty() ? QString("No storage fault") : "Storage fault: " + current);
            // Refresh can inspect after a stale review or an uncertain request,
            // never re-arm it, even if the original fault later returns.
            eligible = eligible && current == fault && count < limit;
            if (readOnly)
                summary += " · Read only";
            else if (count == limit)
                summary += " · Limit reached · Select an existing shell or check Keeper limits.";
            else if (eligible) {
                if (operation.isEmpty())
                    operation = QUuid::createUuid().toString(QUuid::Id128);
                summary += "\nName the shell and confirm Start once. No automatic retry.\nOperation: " + operation;
            } else if (current != fault)
                summary += " · Storage changed. Review the current desk.";
            else if (!current.isEmpty())
                summary += " · New review required to start";
            status->setText(result + summary);
            busy(false);
        });
    }

    void submit()
    {
        const auto label = name->text();
        if (!eligible || !start->isEnabled() || !validName(label))
            return;
        eligible = false;
        sending = deliver = true;
        busy(true);
        status->setText("Starting temporary /bin/sh once… Esc keeps the view closed, not the shell.\nOperation: " + operation);
        fetch(this, {"temporary-open", instance["boot"].toString(), instance["keeper"].toString(), fault, operation, label},
              [this, label](const QJsonObject &session) {
            sending = false;
            const bool launched = session["operation"] == operation && session["name"] == label && validSession(session);
            if (launched && deliver && QApplication::activeModalWidget() == this) {
                if (acceptLayer(this)) showTemporary(session, false);
                return;
            }
            const auto refusal = session["refused"].toString();
            static const QRegularExpression known("\\A(invalid|unsupported|denied|missing|ambiguous|stale|busy|conflict|gap|offline|storage_blocked|exhausted|cancelled|launch_failed|exited)\\z");
            if (session.size() != 1 || !known.match(refusal).hasMatch()) {
                // Inventory is keeper-local evidence, not a launch reply.
                // Even an exact hit leaves selection and grants untouched.
                submitted = label;
                result = launched ? "Temporary shell started. No view opened." : "Launch unconfirmed. It may have started. Do not repeat it.";
                result += "\nOperation: " + operation + "\n";
                return load();
            }
            if (refusal == "denied")
                result = "Launch denied. Temporary shells require the Host · Plain shell profile.";
            else if (refusal == "exhausted")
                result = "Launch refused. Check Keeper limits for shared panes and temporary slots. No retry sent.";
            else
                result = "Launch refused: " + refusal + ". No retry sent.";
            result += "\nOperation: " + operation + "\n";
            status->setText(result + "Refresh to inspect this keeper’s temporary shells.");
            busy(false);
        });
    }

    const QJsonObject instance;
    const QString fault;
    const bool readOnly;
    ButtonActivation activation{this};
    bool eligible, sending = false, deliver = false;
    QString operation, result, submitted;
    QTreeWidget *rows = new QTreeWidget;
    QLabel *status = note({});
    QLineEdit *name = new LocalField;
    QPushButton *refresh = button("temporaryRefresh", "Refresh");
    QPushButton *limits = button("temporaryLimits", "Keeper limits…");
    QPushButton *join = button("temporaryJoin", {});
    QPushButton *emergency = button("emergencyStop", "Emergency stop…");
    QPushButton *start = button("temporaryStart", "Start temporary /bin/sh");
    QPushButton *closeButton = button("temporaryClose", "Close");
};
} // namespace

void reviewTemporary(QWidget *parent, const QJsonObject &instance, const QString &fault, bool readOnly)
{
    new TemporaryReview(parent, instance, fault, readOnly);
}
