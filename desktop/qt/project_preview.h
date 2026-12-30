#pragma once

#include "fetch.h"
#include "kept_files.h"
#include "private_markdown.h"
#include "preview_find.h"
#include "visible_message.h"

#include <QComboBox>
#include <QHBoxLayout>
#include <QStackedWidget>
#include <QDialog>
#include <QJsonArray>
#include <QJsonDocument>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QVBoxLayout>

class ProjectPreview final : public QDialog {
public:
    enum Source { Stored, Working, File };
    ProjectPreview(QWidget *parent, const QStringList &guard, const QString &id, const QString &pin,
                   const QString &source, const QJsonObject &selection, Source type, const QString &mode = {},
                   KeptFiles *kept = nullptr) : QDialog(parent)
    {
        const bool working = type != Stored;
        const bool file = type == File;
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName(file ? "filePreview" : working ? "workingPreview" : "stagedPreview");
        setWindowTitle(file ? "Files · Private text" : working ? "Projects · Private working file" : "Projects · Private Git object");
        resize(820, 535);
        auto *box = new QVBoxLayout(this);
        auto *origin = new QLabel(source + (working ? "\nVersion: " + selection["version"].toString() : "\nObject: " + selection["oid"].toString()));
        auto *state = new QLabel(file ? "Checking the saved root and file version…" : working ? "Checking the selected working file and index…" : "Checking the selected object and index…");
        state->setObjectName(file ? "filePreviewState" : working ? "workingPreviewState" : "stagedPreviewState");
        for (auto *label : {origin, state}) {
            label->setTextFormat(Qt::PlainText);
            label->setWordWrap(true);
            label->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
            box->addWidget(label);
        }
        auto *body = new QPlainTextEdit;
        body->setAccessibleName(working ? "Private working file, plain text only" : "Private Git object, plain text only");
        body->setObjectName(file ? "fileText" : working ? "workingText" : "stagedText");
        body->setReadOnly(true);
        body->setTabChangesFocus(true);
        auto *pages = new QStackedWidget;
        pages->addWidget(body);
        auto *find = new QPushButton("Find…");
        find->setObjectName("previewFind");
        find->setToolTip("Find in displayed text · Ctrl+F");
        find->setAutoDefault(false);
        auto *search = new PreviewFind(pages, body, find);
        box->addWidget(search);
        box->addWidget(pages, 1);
        auto *note = new QLabel(working
            ? "Read-only working file snapshot, not a stored Git version. Controls and direction marks are shown as code points. Links are not followed."
            : "Read-only Git snapshot, not the working file. Controls and direction marks are shown as code points. Links are not followed.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *bar = new QHBoxLayout;
        auto *format = new QComboBox;
        format->setObjectName("previewFormat");
        format->setAccessibleName("Private snapshot display");
        format->addItems({"Raw text", "Markdown"});
        format->hide();
        bar->addWidget(format);
        bar->addWidget(find);
        QPushButton *keep = nullptr;
        if (kept) {
            keep = new QPushButton;
            keep->setAutoDefault(false);
            keep->setObjectName("keepFile");
            keep->hide();
            keep->installEventFilter(search);
            bar->addWidget(keep);
        }
        bar->addStretch();
        auto *close = new QPushButton("Close");
        for (QWidget *control : QList<QWidget *>{this, origin, state, format, find, close})
            control->installEventFilter(search);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        bar->addWidget(close);
        box->addLayout(bar);
        open();
        const auto command = file ? QStringList{"files-read", id} : QStringList{working ? "working-read" : "staged-read", id, pin};
        fetch(this, command + guard,
              [=, this](const QJsonObject &data) {
            if (data["project"] != id || (!file && data["pin"] != pin) || data["selection"] != selection ||
                (!working && data["mode"] != mode) || !data["size"].isString()) {
                const bool stale = data["refused"] == "stale";
                if (file)
                    state->setText(stale ? "File or root changed. Refresh Files and select the intended version."
                        : "Cannot read this file. Check permissions and refresh Files.");
                else if (working)
                    state->setText(stale ? "The working file, checkout or index changed. Reopen Working files and select the intended version."
                        : "Cannot verify this working file. Check file permissions and reopen Working files.");
                else
                    state->setText(stale ? "The checkout or index changed. Reopen the comparison and select the intended version."
                        : "Cannot verify the selected object. Check the index and reopen the comparison.");
                return;
            }
            const auto size = data["size"].toString() + " bytes · ";
            if (data["kind"] == "binary")
                state->setText(size + "Binary or not UTF-8. No preview.");
            else if (data["kind"] == "too_large")
                state->setText(size + "Over the 64 KiB limit. No partial preview.");
            else if (data["kind"] == "text" && data["content"].isString()) {
                state->setText(size + (working ? "Working file · UTF-8 text" : mode == "120000" ? "Symbolic link target text only" : "Stored UTF-8 text"));
                const auto text = visibleMessage(data["content"].toString());
                body->setPlainText(text);
                if (kept) {
                    const QJsonObject key{{"instance", QJsonArray::fromStringList(guard)}, {"project", id}, {"selection", selection}};
                    kept->offer(this, keep, state, key, source);
                }
                find->setEnabled(!text.isEmpty());
                if (mode != "120000" && !text.isEmpty()) {
                    format->show();
                    connect(format, &QComboBox::currentIndexChanged, pages, [pages, note, text, raw = note->text()](int page) {
                        if (page && pages->count() == 1) pages->addWidget(new PrivateMarkdown(text));
                        pages->setCurrentIndex(page);
                        note->setText(page ? "Read-only Markdown · images omitted, links inactive, HTML not rendered. Use Raw text to inspect the source." : raw);
                        pages->currentWidget()->setFocus();
                    });
                }
                body->setFocus();
            } else {
                state->setText("Could not verify the selected text.");
            }
        }, QJsonDocument(selection).toJson(QJsonDocument::Compact));
    }
};
