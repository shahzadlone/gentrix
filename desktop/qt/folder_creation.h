#pragma once

#include "announce.h"
#include "fetch.h"
#include "folder_browse.h"
#include "list_activation.h"
#include "quoted_literal.h"

#include <QLabel>
#include <QPlainTextEdit>
#include <QRegularExpression>
#include <QSysInfo>
#include <QVBoxLayout>

// Folder creation never adopts a project or launches a shell. Both consumers
// recheck the receipt and directory identity before their own review.
class FolderCreation final : public QDialog {
public:
    enum Purpose { Scratch, Project };
    FolderCreation(QWidget *parent, const QJsonObject &instance, Purpose purpose, std::function<void(QString, QString)> use)
        : QDialog(parent), instance(instance), guard{"--instance", instance["boot"].toString(), instance["keeper"].toString()},
          command(purpose == Project ? "project-folder" : "scratch")
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        const bool named = purpose == Project;
        const QString prefix = named ? "projectFolder" : "scratch";
        setObjectName(named ? "projectFolderCreation" : "scratchFolder");
        setWindowTitle(named ? "New project folder · Local" : "Create scratch folder · Local");
        resize(660, named ? 435 : 365);
        auto *box = new QVBoxLayout(this);
        auto *host = new QLabel("Host · " + QSysInfo::machineHostName());
        host->setTextFormat(Qt::PlainText);
        host->setWordWrap(true);
        box->addWidget(host);
        auto *name = new QLabel("Existing &parent folder");
        name->setBuddy(base);
        box->addWidget(name);
        auto *path = new QHBoxLayout;
        base->setObjectName(prefix + "Parent");
        base->setText(QDir::homePath());
        path->addWidget(base, 1);
        path->addWidget(browse);
        box->addLayout(path);
        if (named) {
            auto *label = new QLabel("New folder &name");
            leafName = new QLineEdit;
            leafName->setObjectName("projectFolderName");
            label->setBuddy(leafName);
            box->addWidget(label);
            box->addWidget(leafName);
            leafName->installEventFilter(this);
            connect(leafName, &QLineEdit::textChanged, this, &FolderCreation::invalidate);
            choose->setText("Review as project…");
        }
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        details->setAccessibleName(named ? "Project folder and creation operation" : "Scratch folder and creation operation");
        details->setObjectName(prefix + "Details");
        box->addWidget(details, 1);
        status->setWordWrap(true);
        status->setTextFormat(Qt::PlainText);
        status->setObjectName(prefix + "Status");
        box->addWidget(status);
        auto *actions = new QHBoxLayout;
        auto *close = new QPushButton("Close");
        review->setObjectName(prefix + "Review");
        create->setObjectName(prefix + "Create");
        check->setObjectName(prefix + "Inspect");
        choose->setObjectName(prefix + "Use");
        for (auto *button : {close, review, create, browse, check, choose}) button->setAutoDefault(false);
        actions->addWidget(review);
        actions->addWidget(check);
        actions->addStretch();
        actions->addWidget(close);
        actions->addWidget(create);
        actions->addWidget(choose);
        box->addLayout(actions);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(base, &QLineEdit::textChanged, this, &FolderCreation::invalidate);
        connect(browse, &QPushButton::clicked, this, [this] { browseStartingFolder(this, base); });
        base->installEventFilter(this);
        activation.bind(review, [this] { preview(); });
        activation.bind(create, [this] { submit(true); });
        activation.bind(check, [this] { submit(false); });
        activation.bind(choose, [this, parent, use = std::move(use)] {
            const auto path = root, id = operation;
            if (acceptLayer(this, qobject_cast<QDialog *>(parent))) use(path, id);
        });
        invalidate();
        (named ? leafName : base)->setFocus();
        open();
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        return (object == base || object == leafName) && activation.filter(object, event);
    }

    void invalidate()
    {
        activation.cancel();
        delete std::exchange(probe, nullptr);
        token.clear();
        input.clear();
        const auto name = leafName ? leafName->text() : QString();
        const bool valid = !leafName || (!name.trimmed().isEmpty() && name != "." && name != ".." &&
            name.compare(".git", Qt::CaseInsensitive) != 0 && !name.contains('/') && !name.contains(QChar::Null) && name.toUtf8().size() <= 255);
        review->setEnabled(valid && base->text().startsWith('/') && !base->text().contains(QChar::Null));
        create->setEnabled(false);
        check->hide();
        choose->hide();
        details->setPlainText("Choose a parent you own outside saved projects, Git worktrees and Gentrix state. "
                              "Use its actual path, not a link. Review checks for .git markers but does not run Git.");
        status->setText(!valid ? "Enter one folder name (up to 255 UTF-8 bytes), not a path, dot, double dot or .git." :
                        leafName ? "Creating the folder does not save a project, initialize Git or start a shell." :
                                   "No shell, project or repository will be created. Files stay on disk after closing the tab.");
    }

    void preview()
    {
        invalidate();
        review->setEnabled(false);
        status->setText("Checking the parent folder and saved project roots…");
        const auto path = base->text();
        probe = new QObject(this);
        QStringList requestArgs{command, "review", path};
        if (leafName) requestArgs << leafName->text();
        fetch(probe, requestArgs + guard, [this, path](const QJsonObject &reply) {
            std::exchange(probe, nullptr)->deleteLater();
            if (QApplication::activeModalWidget() != this) return invalidate();
            review->setEnabled(true);
            const auto request = reply["request"].toObject();
            const auto folder = request["root"].toString(), id = request["operation"].toString();
            static const QRegularExpression leaf("\\AScratch-[0-9]{4}-[0-9]{2}-[0-9]{2}-([0-9a-f]{32})\\z");
            static const QRegularExpression digest("\\Asha256:[0-9a-f]{64}\\z");
            const auto tail = folder.section('/', -1);
            static const QRegularExpression operationId("\\A(?!0{32})[0-9a-f]{32}\\z");
            if (request["instance"] != instance || !operationId.match(id).hasMatch() ||
                (leafName ? tail != leafName->text() : leaf.match(tail).captured(1) != id) ||
                QDir(path).filePath(tail) != folder || !digest.match(reply["review"].toString()).hasMatch()) {
                status->setText(reply["refused"] == "conflict" ? "A Git marker, saved root or existing entry conflicts. Choose another parent." :
                                "Parent unavailable. Check ownership, permissions, local storage and the original desk. Nothing created.");
            } else {
                token = reply["review"].toString();
                input = QJsonDocument(request).toJson(QJsonDocument::Compact);
                operation = id;
                root = folder;
                const QString label = leafName ? "New private project folder\n" : "New private folder · UTC date\n";
                details->setPlainText(label + quotedLiteral(root) + "\n\nOperation: " + operation +
                    "\n\nNo Git setup, project binding or shell launch. Closing this window or a later tab keeps the folder and its files.");
                status->setText("Review the exact path. Create folder will not replace an existing entry.");
                create->setEnabled(true);
            }
            announce(status, status->text());
        });
    }

    void submit(bool publish)
    {
        activation.cancel();
        base->setReadOnly(true);
        if (leafName) leafName->setReadOnly(true);
        browse->setEnabled(false);
        review->hide();
        create->hide();
        choose->hide();
        check->show();
        check->setEnabled(false);
        status->setText(publish ? "Creating folder… Closing this window does not cancel creation." :
                                  "Checking the original receipt without creating anything…");
        fetch(qApp, QStringList{command, publish ? "apply" : "inspect", token} + guard,
              [self = QPointer<FolderCreation>(this), publish](const QJsonObject &reply) {
            if (self && self->isVisible()) self->outcome(reply, publish);
        }, input);
    }

    void outcome(const QJsonObject &reply, bool published)
    {
        const auto state = reply["root"] == root && reply["operation"] == operation ? reply["state"].toString() : QString();
        const auto reason = reply["refused"].toString();
        if (state == "published") {
            status->setText(leafName ? "Created. Review as project checks the same folder again. It is not saved yet." :
                                      "Created. Use folder returns to shell review. Nothing started.");
            choose->show();
        } else if (state == "changed" || state == "failed" || (published && (reason == "conflict" || reason == "stale" || reason == "denied"))) {
            status->setText("Cannot use the reviewed folder. Check the parent and destination. No shell started.");
        } else if (published) {
            return submit(false);
        } else {
            status->setText("Creation not confirmed. Check the operation again or use gentrix " + command + " receipts. Do not repeat creation.");
        }
        check->setEnabled(true);
        if (QApplication::activeModalWidget() == this) announce(status, status->text());
    }

    const QJsonObject instance;
    const QStringList guard;
    const QString command;
    QLineEdit *leafName = nullptr;
    QLineEdit *base = new QLineEdit;
    QPlainTextEdit *details = new QPlainTextEdit;
    QLabel *status = new QLabel;
    QPushButton *browse = new QPushButton("Browse…"), *review = new QPushButton("Review folder");
    QPushButton *create = new QPushButton("Create folder"), *choose = new QPushButton("Use folder");
    QPushButton *check = new QPushButton("Check outcome");
    FormActivation activation{this, review};
    QObject *probe = nullptr;
    QString root, operation, token;
    QByteArray input;
};
