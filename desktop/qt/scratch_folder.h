#pragma once

#include "announce.h"
#include "fetch.h"
#include "folder_browse.h"
#include "list_activation.h"
#include "quoted_literal.h"

#include <QLabel>
#include <QPlainTextEdit>
#include <QRegularExpression>
#include <QVBoxLayout>

// Creating a directory and launching a shell have different receipts. Only
// return a verified choice; the original folder dialog still reviews launch.
class ScratchFolder final : public QDialog {
public:
    ScratchFolder(QDialog *parent, const QJsonObject &instance, std::function<void(QString, QString)> use)
        : QDialog(parent), instance(instance), guard{"--instance", instance["boot"].toString(), instance["keeper"].toString()}
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("scratchFolder");
        setWindowTitle("Create scratch folder · Local");
        resize(640, 365);
        auto *box = new QVBoxLayout(this);
        auto *name = new QLabel("Existing &parent folder");
        name->setBuddy(base);
        box->addWidget(name);
        auto *path = new QHBoxLayout;
        base->setObjectName("scratchParent");
        base->setText(QDir::homePath());
        path->addWidget(base, 1);
        path->addWidget(browse);
        box->addLayout(path);
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        details->setAccessibleName("Scratch folder and creation operation");
        details->setObjectName("scratchDetails");
        box->addWidget(details, 1);
        status->setWordWrap(true);
        status->setTextFormat(Qt::PlainText);
        status->setObjectName("scratchStatus");
        box->addWidget(status);
        auto *actions = new QHBoxLayout;
        auto *close = new QPushButton("Close");
        review->setObjectName("scratchReview");
        create->setObjectName("scratchCreate");
        check->setObjectName("scratchInspect");
        choose->setObjectName("scratchUse");
        for (auto *button : {close, review, create, browse, check, choose}) button->setAutoDefault(false);
        actions->addWidget(review);
        actions->addWidget(check);
        actions->addStretch();
        actions->addWidget(close);
        actions->addWidget(create);
        actions->addWidget(choose);
        box->addLayout(actions);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(base, &QLineEdit::textChanged, this, &ScratchFolder::invalidate);
        connect(browse, &QPushButton::clicked, this, [this] { browseStartingFolder(this, base); });
        base->installEventFilter(this);
        activation.bind(review, [this] { preview(); });
        activation.bind(create, [this] { submit(true); });
        activation.bind(check, [this] { submit(false); });
        activation.bind(choose, [this, parent, use = std::move(use)] {
            const auto path = root, id = operation;
            if (acceptLayer(this, parent)) use(path, id);
        });
        invalidate();
        base->setFocus();
        open();
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        return object == base && activation.filter(object, event);
    }

    void invalidate()
    {
        activation.cancel();
        delete std::exchange(probe, nullptr);
        token.clear();
        input.clear();
        review->setEnabled(base->text().startsWith('/') && !base->text().contains(QChar::Null));
        create->setEnabled(false);
        check->hide();
        choose->hide();
        details->setPlainText("Choose a parent you own outside saved projects, Git worktrees and Gentrix state. "
                              "Use its actual path, not a link. Review checks for .git markers but does not run Git.");
        status->setText("No shell, project or repository will be created. Files stay on disk after closing the tab.");
    }

    void preview()
    {
        invalidate();
        review->setEnabled(false);
        status->setText("Checking the parent folder and saved project roots…");
        const auto path = base->text();
        probe = new QObject(this);
        fetch(probe, QStringList{"scratch", "review", path} + guard, [this, path](const QJsonObject &reply) {
            std::exchange(probe, nullptr)->deleteLater();
            if (QApplication::activeModalWidget() != this) return invalidate();
            review->setEnabled(true);
            const auto request = reply["request"].toObject();
            const auto folder = request["root"].toString(), id = request["operation"].toString();
            static const QRegularExpression leaf("\\AScratch-[0-9]{4}-[0-9]{2}-[0-9]{2}-([0-9a-f]{32})\\z");
            static const QRegularExpression digest("\\Asha256:[0-9a-f]{64}\\z");
            const auto tail = folder.section('/', -1);
            if (request["instance"] != instance || id.isEmpty() || leaf.match(tail).captured(1) != id ||
                QDir(path).filePath(tail) != folder || !digest.match(reply["review"].toString()).hasMatch()) {
                status->setText(reply["refused"] == "conflict" ? "A Git marker, saved root or existing entry conflicts. Choose another parent." :
                                "Parent unavailable. Check ownership, permissions, local storage and the original desk. Nothing created.");
            } else {
                token = reply["review"].toString();
                input = QJsonDocument(request).toJson(QJsonDocument::Compact);
                operation = id;
                root = folder;
                details->setPlainText("New private folder · UTC date\n" + quotedLiteral(root) + "\n\nOperation: " + operation +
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
        browse->setEnabled(false);
        review->hide();
        create->hide();
        choose->hide();
        check->show();
        check->setEnabled(false);
        status->setText(publish ? "Creating folder… Closing this window does not cancel creation." :
                                  "Checking the original receipt without creating anything…");
        fetch(qApp, QStringList{"scratch", publish ? "apply" : "inspect", token} + guard,
              [self = QPointer<ScratchFolder>(this), publish](const QJsonObject &reply) {
            if (self && self->isVisible()) self->outcome(reply, publish);
        }, input);
    }

    void outcome(const QJsonObject &reply, bool published)
    {
        const auto state = reply["root"] == root && reply["operation"] == operation ? reply["state"].toString() : QString();
        const auto reason = reply["refused"].toString();
        if (state == "published") {
            status->setText("Created. Use folder returns to shell review. Nothing started.");
            choose->show();
        } else if (state == "changed" || state == "failed" || (published && (reason == "conflict" || reason == "stale" || reason == "denied"))) {
            status->setText("Cannot use the reviewed folder. Check the parent and destination. No shell started.");
        } else if (published) {
            return submit(false);
        } else {
            status->setText("Creation not confirmed. Check the operation again or use gentrix scratch receipts. Do not repeat creation.");
        }
        check->setEnabled(true);
        if (QApplication::activeModalWidget() == this) announce(status, status->text());
    }

    const QJsonObject instance;
    const QStringList guard;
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
