#pragma once

#include "announce.h"
#include "fetch.h"
#include "list_activation.h"
#include "quoted_literal.h"
#include "search.h"

#include <QPlainTextEdit>
#include <QRegularExpression>
#include <QSet>
#include <QSysInfo>
#include <QVBoxLayout>
#include <limits>

// Saving records a root, not permission to change a tab. Only a new review
// of the saved project can supply the second action and its operation ID.
class ScratchPromotionDialog final : public QDialog {
public:
    ScratchPromotionDialog(QDialog *parent, const Ticket &ticket, const QString &origin, const QString &root,
                           ReviewLog record, std::function<void()> changed)
        : QDialog(parent), ticket(ticket), origin(origin), root(root), owner(ticket.target["instance"].toObject()),
          guard{"--instance", owner["boot"].toString(), owner["keeper"].toString()},
          record(std::move(record)),
          refresh([parent = QPointer<QDialog>(parent), changed = std::move(changed)] {
              if (parent && QApplication::activeModalWidget() == parent.data() && changed) changed();
          })
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("scratchPromotion");
        setWindowTitle("Promote scratch folder · Local");
        resize(760, 510);
        auto *box = new QVBoxLayout(this);
        details->setObjectName("scratchPromotionDetails");
        details->setAccessibleName("Original scratch folder, project, affected tasks and operations");
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        details->setPlainText(folderScope() + "\nSelected task: " + quotedLiteral(ticket.task));
        box->addWidget(details, 1);
        status->setObjectName("scratchPromotionStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        status->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        box->addWidget(status);
        auto *actions = new QHBoxLayout;
        auto *close = new QPushButton("Close");
        save->setObjectName("scratchSaveProject");
        bind->setObjectName("scratchBindTab");
        check->setObjectName("scratchCheckPromotion");
        for (auto *button : {check, close, save, bind}) button->setAutoDefault(false);
        actions->addWidget(check);
        actions->addStretch();
        actions->addWidget(close);
        actions->addWidget(save);
        actions->addWidget(bind);
        box->addLayout(actions);
        activation.bind(save, [this] { saveProject(); });
        activation.bind(bind, [this] { bindTab(); });
        activation.bind(check, [this] { inspect(); });
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(this, &QDialog::finished, this, [this] {
            details->clear();
            if (touched && !writing) refresh();
        });
        state("Checking the original scratch folder and every task in this tab…");
        open();
        preview();
    }

private:
    void state(const QString &message, QPushButton *next = nullptr)
    {
        activation.cancel();
        save->setEnabled(next == save);
        bind->setEnabled(next == bind);
        check->setEnabled(next == check);
        check->setVisible(next == check);
        status->setText(message);
        if (QApplication::activeModalWidget() == this) announce(status, message);
    }

    static bool id(const QString &text)
    {
        static const QRegularExpression pattern("\\A(?!0{32})[0-9a-f]{32}\\z");
        return pattern.match(text).hasMatch();
    }

    QString folderScope() const
    {
        return "Host: " + quotedLiteral(QSysInfo::machineHostName()) + "\nOriginal starting folder: " + quotedLiteral(root);
    }

    bool describeMembers(const QJsonArray &members, QString &text) const
    {
        QSet<QString> tasks, panes;
        text += "\n\nAll tasks in this tab · " + QString::number(members.size());
        for (const auto &value : members) {
            const auto member = value.toObject(), target = member["target"].toObject();
            const auto task = member["task"].toString(), pane = target["pane"].toString();
            if (!id(task) || tasks.contains(task) || !id(pane) || panes.contains(pane) || target["instance"] != owner ||
                !id(target["run"].toString()) || !id(target["attempt"].toString()) || target["occupant"].toString().isEmpty() ||
                (task == ticket.task && target != ticket.target)) return false;
            tasks.insert(task);
            panes.insert(pane);
            text += "\ntask:" + task + (task == ticket.task ? " · Selected" : "") + "\n  pane:" + pane + " · run:" + target["run"].toString();
        }
        return tasks.contains(ticket.task);
    }

    bool validRequest(const QJsonObject &proposal, const QString &project, const QString &operation) const
    {
        const auto pin = proposal["pin"].toArray();
        if (pin.size() != 32) return false;
        for (const auto &byte : pin)
            if (byte.toInt(-1) < 0 || byte.toInt() > 255) return false;
        return proposal.size() == 9 && proposal["operation"] == operation && proposal["origin"] == origin &&
               proposal["task"] == ticket.task && proposal["target"] == ticket.target && proposal["space"] == ticket.space &&
               proposal["tab"] == ticket.tab && proposal["expected"] == ticket.revision && proposal["project"] == project;
    }

    bool present(const QJsonObject &data)
    {
        const auto op = data["operation"].toString();
        const auto project = data["projectReview"].toObject(), proposal = data["request"].toObject();
        const auto existing = project["existing"].toString(), digest = project["review"].toString();
        const auto revision = ticket.revision.toULongLong();
        static const QRegularExpression hash("\\A[0-9a-f]{64}\\z"), proof("\\Asha256:[0-9a-f]{64}\\z");
        if (data["task"] != ticket.task || data["target"] != ticket.target || data["space"] != ticket.space ||
            data["tab"] != ticket.tab || data["expected"] != ticket.revision || data["origin"] != origin || data["root"] != root ||
            QString::number(revision) != ticket.revision || revision == std::numeric_limits<quint64>::max() ||
            !id(origin) || !id(ticket.space) || !id(ticket.tab) || !id(op) || op == origin || op == operation ||
            !root.startsWith('/') || root.contains(QChar::Null) ||
            project["source"] != root || project["root"] != root || project["name"] != root.section('/', -1) || !hash.match(digest).hasMatch() ||
            (!saved.isEmpty() && (existing != saved || digest != token))) return false;

        const bool adopting = project["existing"].isNull();
        if (adopting ? !data["request"].isNull() || !data["review"].isNull()
                     : !id(existing) || !validRequest(proposal, existing, op) || !proof.match(data["review"].toString()).hasMatch())
            return false;

        QString text = folderScope() +
            "\nProject name: " + quotedLiteral(project["name"]) + "\nScratch creation: " + origin +
            "\nspace:" + ticket.space + "\ntab:" + ticket.tab + " · Revision " + ticket.revision;
        if (adopting) {
            text += "\nSave operation: " + op + "\n\nSave project adds this folder to local Projects. It leaves every task and the tab unchanged. "
                    "You can close after saving or review a separate tab binding.";
        } else {
            text += "\nProject ID: " + existing;
            if (!saved.isEmpty()) text += "\nSave operation: " + operation + " · Confirmed";
            text += "\nBind operation: " + op + "\n\nBind tab assigns the entire existing tab to this project. Future splits use this project. "
                    "Older Gents and folder links keep their original project evidence and may show a mismatch. They are not redirected.";
        }
        text += "\nNo shell starts. No files or jobs move, no task address changes and no control is granted.";
        if (!describeMembers(data["members"].toArray(), text)) return false;
        operation = op;
        request = proposal;
        token = adopting ? digest : data["review"].toString();
        details->setPlainText(text);
        state(adopting ? "Review the folder. Save project will not bind this tab."
                       : "Project saved. Review every task before choosing Bind tab. Close to leave the tab unchanged.",
              adopting ? save : bind);
        return true;
    }

    void preview()
    {
        const auto target = QString::fromUtf8(QJsonDocument(ticket.target).toJson(QJsonDocument::Compact));
        fetch(this, QStringList{"scratch", "promote-review", "task:" + ticket.task, "--target", target} + guard,
              [this](const QJsonObject &data) {
            if (!isVisible()) return;
            if (QApplication::activeModalWidget() == this && present(data)) return;
            const auto reason = data["refused"].toString();
            QString message = saved.isEmpty() ? "Cannot verify this scratch tab. " : "Project saved. Tab not bound. ";
            message += reason == "unsupported" ? "This desk does not support promotion."
                : reason == "denied" ? "Check access to the original directory and this desk."
                : "Refresh Search. The tab must be open and unbound, with every task started in the same original folder.";
            state(message);
        });
    }

    // A write survives closing this layer. Refresh Search once, after both
    // the close and the reply, never through a deleted or covered parent.
    template<class... Args, class Done> auto afterWrite(Done done)
    {
        writing = true;
        return [self = QPointer<ScratchPromotionDialog>(this), refresh = refresh, done](const Args &...args) {
            if (!self || !self->isVisible()) return refresh();
            self->writing = false;
            done(args...);
        };
    }

    void saveProject()
    {
        record(operation, "Save scratch project");
        state("Saving the project… Closing does not cancel the save.");
        fetchOutput(qApp, QStringList{"project-add", root, token, "--operation", operation} + guard,
                    afterWrite<int, QByteArray>([this](int code, const QByteArray &output) {
            auto project = QString::fromLatin1(output);
            if (project.endsWith('\n')) project.chop(1);
            if (!code && id(project)) return savedProject(project);
            if (refused(QJsonDocument::fromJson(output).object())) return;
            inspect();
        }), {}, 4096);
    }

    void savedProject(const QString &project)
    {
        touched = true;
        saved = project;
        if (QApplication::activeModalWidget() != this) return state("Project saved. Reopen from Search to review binding the tab.");
        state("Project saved. Checking the tab again before binding…");
        preview();
    }

    void bindTab()
    {
        record(operation, "Bind scratch tab");
        state("Binding the tab… Closing does not cancel the request.");
        fetch(qApp, QStringList{"scratch", "promote", token} + guard, afterWrite<QJsonObject>([this](const QJsonObject &data) {
            if (!confirmed(data) && !refused(data)) inspect();
        }), QJsonDocument(request).toJson(QJsonDocument::Compact));
    }

    bool refused(const QJsonObject &data)
    {
        static const QRegularExpression known("\\A(invalid|unsupported|denied|missing|stale|conflict|storage_blocked|exhausted|cancelled)\\z");
        if (data.size() != 1 || !known.match(data["refused"].toString()).hasMatch()) return false;
        state(request.isEmpty() ? "Save refused. Check Projects and the original folder. The tab was not bound."
                                : "Binding refused. The project remains saved. Refresh Search and check the original tab and folder.");
        return true;
    }

    bool confirmed(const QJsonObject &data)
    {
        const auto result = data["promoted_scratch"].toObject();
        if (data.size() != 1 || result.size() != 2 || result["request"] != request ||
            result["revision"] != QString::number(ticket.revision.toULongLong() + 1)) return false;
        touched = true;
        state("Tab bound to the project · Revision " + result["revision"].toString() + ". No shell started. Task addresses unchanged.");
        return true;
    }

    void inspect()
    {
        touched = true;
        const bool saving = request.isEmpty();
        state("Checking the original operation without repeating it…");
        fetch(this, QStringList{saving ? "receipt" : "inspect", operation} + guard, [this, saving](const QJsonObject &data) {
            if (!isVisible()) return;
            if (saving) {
                const auto result = data["outcome"].toObject(), adopted = result["adopted"].toObject();
                const auto project = adopted["id"].toString();
                if (data["instance"] == owner && data["operation"] == operation && data["state"] == "published" &&
                    result.size() == 1 && adopted["root"] == root && id(project)) return savedProject(project);
            } else if (confirmed(data)) return;
            state((saving ? QString("Save not confirmed.") : QString("Binding not confirmed.")) +
                  " Do not repeat the request. Check again or look up this operation in Operations:\n" + operation, check);
        });
    }

    const Ticket ticket;
    const QString origin, root;
    const QJsonObject owner;
    const QStringList guard;
    const ReviewLog record;
    const std::function<void()> refresh;
    QPlainTextEdit *details = new QPlainTextEdit;
    QLabel *status = new QLabel;
    QPushButton *save = new QPushButton("Save project"), *bind = new QPushButton("Bind tab");
    QPushButton *check = new QPushButton("Check again");
    ButtonActivation activation{this};
    QString token, operation, saved;
    QJsonObject request;
    bool writing = false, touched = false;
};
