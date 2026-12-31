#pragma once

#include "fetch.h"
#include "visible_message.h"

#include <QDialog>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QMimeData>
#include <QMessageBox>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QRegularExpression>
#include <QSysInfo>
#include <QTextDocument>
#include <QVBoxLayout>
#include <utility>

// The desk owns this draft, not the tree that supplied the folder key.
// Losing that tree can revoke a review, never redirect or cancel a write.
class FileCreate final : public QDialog {
public:
    FileCreate(QWidget *parent, const QStringList &guard, const QString &id, const QString &root,
               const QString &directory, const QJsonObject &folder)
        : QDialog(parent), guard(guard), id(id), root(root), folder(folder),
          instance{{"boot", guard.value(1)}, {"keeper", guard.value(2)}}
    {
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("fileCreate");
        setWindowTitle("Files · New file");
        resize(680, 490);
        auto *box = new QVBoxLayout(this);
        auto *destination = new QPlainTextEdit;
        destination->setObjectName("newFileDestination");
        destination->setAccessibleName("Destination on the local host");
        destination->setReadOnly(true);
        destination->setTabChangesFocus(true);
        destination->setFixedHeight(4 * destination->fontMetrics().lineSpacing() + 12);
        destination->setPlainText("Local · " + QSysInfo::machineHostName() + "\nProject: " + visibleMessage(root) +
                                  "\nFolder: " + (directory.isEmpty() ? "Project root" : directory));
        box->addWidget(destination);
        auto *label = new QLabel("File &name");
        label->setBuddy(name);
        box->addWidget(label);
        name->setObjectName("newFileName");
        name->setAccessibleName("New file name, not a path");
        name->setPlaceholderText("One name · up to 255 UTF-8 bytes");
        name->setInputMethodHints(Qt::ImhSensitiveData | Qt::ImhNoPredictiveText);
        box->addWidget(name);
        auto *initial = new QLabel("&Initial text · UTF-8 with LF line endings · up to 65,536 bytes");
        initial->setBuddy(text);
        initial->setWordWrap(true);
        box->addWidget(initial);
        text->setObjectName("newFileText");
        text->setAccessibleName("Private initial text for the new file");
        text->setPlaceholderText("Leave blank for an empty file. Escape keeps an unfinished draft in this window only.");
        text->setInputMethodHints(Qt::ImhSensitiveData | Qt::ImhNoPredictiveText);
        text->setTabChangesFocus(true);
        box->addWidget(text, 1);
        state->setObjectName("newFileState");
        state->setTextFormat(Qt::PlainText);
        state->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        state->setWordWrap(true);
        state->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
        box->addWidget(state);
        auto *actions = new QHBoxLayout;
        review->setObjectName("newFileReview");
        create->setObjectName("newFileCreate");
        discard->setObjectName("discardFileDraft");
        cancel->setObjectName("keepFileDraft");
        for (auto *button : {review, discard, cancel, create}) {
            button->setAutoDefault(false);
            button->installEventFilter(this);
        }
        actions->addWidget(review);
        actions->addWidget(discard);
        actions->addStretch();
        actions->addWidget(cancel);
        actions->addWidget(create);
        box->addLayout(actions);
        connect(cancel, &QPushButton::clicked, this, &FileCreate::reject);
        connect(discard, &QPushButton::clicked, this, &FileCreate::confirmDiscard);
        connect(name, &QLineEdit::textChanged, this, &FileCreate::edited);
        connect(text, &QPlainTextEdit::textChanged, this, &FileCreate::edited);
        connect(review, &QPushButton::clicked, this, &FileCreate::inspect);
        connect(create, &QPushButton::clicked, this, &FileCreate::submit);
        name->setFocus();

        // Display names may be escaped, including non-UTF-8 folder names.
        // Derive the expected reply only from the exact key and typed name.
        if (folder.isEmpty() != directory.isEmpty()) return;
        if (!folder.isEmpty()) {
            const auto path = folder["path"].toString();
            prefix = QByteArray::fromBase64(path.toLatin1(), QByteArray::AbortOnBase64DecodingErrors);
            if (prefix.isEmpty() || QString::fromLatin1(prefix.toBase64()) != path || !validKey(folder)) {
                return;
            }
            prefix += '/';
        }
        validFolder = true;
    }

    QJsonObject created;

    bool matches(const QStringList &desk, const QString &project, const QString &verifiedRoot) const
    {
        return validFolder && guard == desk && id == project && root == verifiedRoot;
    }

    bool keep() const
    {
        return created.isEmpty() && !discarded && (uncertain || !name->text().isEmpty() || !text->document()->isEmpty());
    }

    QString description() const
    {
        auto label = visibleMessage(name->text().simplified().left(80));
        if (label.isEmpty()) label = "Unnamed file";
        return label + " · " + id.left(8) + (confirmed ? " · Creation recorded" : uncertain ? " · Result unknown" : "");
    }

    void resume(bool sameProject)
    {
        if (!uncertain) {
            revoked = !sameProject;
            name->setReadOnly(revoked);
            text->setReadOnly(revoked);
            if (revoked) state->setText(scopeChanged);
            else edited();
        }
        cancel->setText(keep() ? "Keep draft" : "Cancel");
        discard->setEnabled(keep());
        open();
    }

    void invalidate()
    {
        if (revoked) return;
        revoked = true;
        if (sending) return;
        name->setReadOnly(true);
        text->setReadOnly(true);
        clearReview();
        state->setText(scopeChanged);
    }

    void reject() override
    {
        if (sending) return;
        if (!uncertain) clearReview();
        else if (check) {
            delete std::exchange(check, nullptr);
            showUnknown();
        }
        QDialog::reject();
    }

private:
    static constexpr int maxBytes = 65536;
    static inline const QString scopeChanged = QStringLiteral("Original destination unavailable. Keep this draft, return to the original project in Files, then reopen it from Drafts and review again.");

    void confirmDiscard()
    {
        if (sending || !keep()) return;
        auto *prompt = new QMessageBox(QMessageBox::Warning, "Discard this draft?",
            uncertain && !confirmed ? "The create result is unknown. Discarding this draft also forgets the operation ID here. It cannot cancel a write or delete a file."
                      : "The name and initial text will be lost. No file on disk will change.",
            QMessageBox::Cancel, this);
        prompt->setAttribute(Qt::WA_DeleteOnClose);
        prompt->setObjectName("discardFileReview");
        auto *remove = prompt->addButton("Discard draft", QMessageBox::DestructiveRole);
        remove->setObjectName("discardFileConfirm");
        prompt->setDefaultButton(QMessageBox::Cancel);
        connect(prompt, &QDialog::finished, this, [this, prompt, remove] {
            if (prompt->clickedButton() != remove) return;
            discarded = true;
            reject();
        });
        prompt->open();
    }

    class InitialText final : public QPlainTextEdit {
    public:
        explicit InitialText(FileCreate *owner) : owner(owner) {}

    private:
        void insertFromMimeData(const QMimeData *data) override
        {
            const auto value = data->text();
            if (value.size() > maxBytes || value.toUtf8().size() > maxBytes) {
                if (!owner->revoked && !owner->sending) {
                    owner->edited();
                    owner->state->setText("Paste exceeds 65,536 UTF-8 bytes. Draft unchanged.");
                }
                return;
            }
            insertPlainText(value);
        }
        FileCreate *const owner;
    };

    bool eventFilter(QObject *watched, QEvent *event) override
    {
        if (event->type() == QEvent::KeyPress || event->type() == QEvent::KeyRelease) {
            const auto *key = static_cast<QKeyEvent *>(event);
            if (key->isAutoRepeat() || key->key() == Qt::Key_Return || key->key() == Qt::Key_Enter) return true;
        }
        return QDialog::eventFilter(watched, event);
    }

    static bool validKey(const QJsonObject &key)
    {
        static const QRegularExpression version("\\Asha256:[0-9a-f]{64}\\z");
        return key.size() == 2 && version.match(key["version"].toString()).hasMatch();
    }

    bool sameDesk(const QJsonObject &data) const
    {
        return data["project"] == id && data["instance"] == instance;
    }

    QString contents() const
    {
        // toPlainText also replaces nonbreaking spaces with ASCII spaces.
        auto value = text->document()->toRawText();
        value.replace(QChar::ParagraphSeparator, '\n');
        return value;
    }

    void clearReview()
    {
        delete std::exchange(check, nullptr);
        review->setEnabled(false);
        create->setEnabled(false);
        operation.clear();
        token.clear();
        input.clear();
    }

    void edited()
    {
        if (revoked || sending) return;
        clearReview();
        discard->setEnabled(keep());
        cancel->setText(keep() ? "Keep draft" : "Cancel");
        const auto file = name->text();
        if (file.isEmpty()) return state->setText("Enter a file name. Existing files and folders will not be replaced.");
        static const QRegularExpression unsafe("[/\\p{Cc}\\x{061c}\\x{200e}\\x{200f}\\x{2028}-\\x{202e}\\x{2066}-\\x{2069}]");
        if (!file.isValidUtf16() || file.contains(unsafe) || file == "." || file == ".." || file.compare(".git", Qt::CaseInsensitive) == 0)
            return state->setText("Use one file name without /, controls or direction marks. The names . and .. and .git are reserved.");
        const auto length = file.toUtf8().size();
        if (length > 255) return state->setText("File name exceeds 255 UTF-8 bytes.");
        if (prefix.size() + length >= 4096) return state->setText("Project path too long. Use a shorter name or a folder closer to the root.");
        if (text->document()->characterCount() - 1 > maxBytes) return state->setText("Initial text exceeds 65,536 UTF-8 bytes.");
        const auto value = contents();
        if (!value.isValidUtf16() || value.contains(QChar::Null)) return state->setText("Use valid UTF-8 text without NUL characters.");
        bytes = value.toUtf8().size();
        if (bytes > maxBytes) return state->setText("Initial text exceeds 65,536 UTF-8 bytes.");
        review->setEnabled(true);
        state->setText(QString::number(bytes) + " bytes · Review the destination and draft before creating the file.");
    }

    QByteArray draft() const
    {
        const QJsonObject data{{"folder", folder.isEmpty() ? QJsonValue(QJsonValue::Null) : QJsonValue(folder)},
                               {"name", name->text()}, {"text", contents()}};
        return QJsonDocument(data).toJson(QJsonDocument::Compact);
    }

    void inspect()
    {
        if (!review->isEnabled()) return;
        review->setEnabled(false);
        if (uncertain) return checkReceipt();
        input = draft();
        path = QString::fromLatin1((prefix + name->text().toUtf8()).toBase64());
        state->setText("Checking the saved folder and file name…");
        check = new QObject(this);
        fetch(check, QStringList{"files-create-review", id} + guard, [this](const QJsonObject &data) {
            std::exchange(check, nullptr)->deleteLater();
            static const QRegularExpression identity("\\A(?!0{32})[0-9a-f]{32}\\z"), digest("\\A[0-9a-f]{64}\\z");
            if (data.contains("root") && data["root"] != root) {
                refused({{"refused", "stale"}});
                return;
            }
            if (data.size() != 7 || data["root"] != root || !sameDesk(data) || data["path"] != path || data["bytes"] != QString::number(bytes) ||
                !identity.match(data["operation"].toString()).hasMatch() || !digest.match(data["review"].toString()).hasMatch()) {
                refused(data);
                return;
            }
            operation = data["operation"].toString();
            token = data["review"].toString();
            state->setText("Create “" + visibleMessage(name->text()) + "” · " + QString::number(bytes) +
                           " UTF-8 bytes in the folder above? Nothing will be replaced. Editing requires another review.");
            create->setEnabled(true);
        }, input);
    }

    QJsonObject receipt(const QJsonObject &data) const
    {
        const auto key = data["selection"].toObject();
        if (data.size() != 4 || !sameDesk(data) || data["operation"] != operation || key["path"] != path || !validKey(key)) return {};
        return key;
    }

    void showUnknown(const QString &reason = "Creation result unknown.")
    {
        review->setText("Check receipt");
        review->setEnabled(true);
        state->setText(reason + " Do not submit again. Check the original operation without creating a file:\ngentrix inspect " +
                       operation + " " + guard.join(' '));
    }

    void checkReceipt()
    {
        state->setText("Checking the original receipt only…\nOperation: " + operation);
        check = new QObject(this);
        fetch(check, QStringList{"files-create-inspect", id, operation, token} + guard, [this](const QJsonObject &data) {
            std::exchange(check, nullptr)->deleteLater();
            const auto key = receipt(data);
            if (key.isEmpty()) {
                const auto reason = data["refused"].toString();
                showUnknown(reason == "missing" ? "No reservation found here. This does not prove the write never happened."
                    : reason == "stale" ? "Original desk or request no longer current."
                    : reason == "conflict" ? "No matching success receipt for this draft."
                    : "Creation not confirmed.");
                return;
            }
            // Do not imply it is still on disk or discard the only copy of
            // the draft. An inspection is historical evidence, not a save.
            confirmed = true;
            state->setText("Creation recorded for this exact draft. The current file may have changed or been removed."
                           "\nOperation: " + operation + "\nCreated version: " + key["version"].toString());
        }, draft());
    }

    void refused(const QJsonObject &data)
    {
        const auto reason = data["refused"].toString();
        static const QRegularExpression known("\\A(invalid|unsupported|denied|missing|stale|busy|conflict|offline|storage_blocked|exhausted|cancelled)\\z");
        if (sending && (data.size() != 1 || !known.match(reason).hasMatch())) {
            sending = false;
            revoked = uncertain = true;
            cancel->setEnabled(true);
            discard->setEnabled(true);
            showUnknown();
            return;
        }
        sending = false;
        cancel->setEnabled(true);
        discard->setEnabled(true);
        clearReview();
        if (reason == "stale" || reason == "missing") revoked = true;
        name->setReadOnly(revoked);
        text->setReadOnly(revoked);
        if (!revoked) review->setEnabled(true);
        QString message = reason == "conflict" ? "That name already exists. Nothing replaced. Choose another name."
            : reason == "denied" ? "Access denied. Check the folder permissions."
            : reason == "storage_blocked" ? "Private storage blocked. Check Data health."
            : reason == "unsupported" ? "This service or filesystem cannot create a file without replacing an existing name."
            : reason == "exhausted" ? "Check free space and the operation journal before reviewing again."
            : reason == "stale" || reason == "missing" ? "File not created."
            : "Could not verify the request. Check the folder and review again.";
        if (revoked) message += "\n" + scopeChanged;
        state->setText(message);
    }

    void submit()
    {
        if (!create->isEnabled()) return;
        if (input != draft()) return edited();
        sending = true;
        create->setEnabled(false);
        cancel->setEnabled(false);
        discard->setEnabled(false);
        name->setReadOnly(true);
        text->setReadOnly(true);
        state->setText("Creating file once…\nOperation: " + operation);
        fetch(this, QStringList{"files-create", id, operation, token} + guard, [this](const QJsonObject &data) {
            created = receipt(data);
            if (created.isEmpty()) return refused(data);
            sending = false;
            accept();
        }, input);
        input.clear();
    }

    const QStringList guard;
    const QString id, root;
    const QJsonObject folder, instance;
    QByteArray prefix, input;
    QString path, operation, token;
    qsizetype bytes = 0;
    bool revoked = false, sending = false, validFolder = false, uncertain = false, confirmed = false, discarded = false;
    QObject *check = nullptr;
    QLineEdit *name = new QLineEdit;
    InitialText *text = new InitialText(this);
    QLabel *state = new QLabel;
    QPushButton *discard = new QPushButton("Discard…");
    QPushButton *review = new QPushButton("&Review"), *cancel = new QPushButton("Cancel"), *create = new QPushButton("Create file");
};
