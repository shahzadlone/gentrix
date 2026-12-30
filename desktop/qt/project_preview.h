#pragma once

#include "fetch.h"
#include "visible_message.h"

#include <QDialog>
#include <QJsonDocument>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QVBoxLayout>

class ProjectPreview final : public QDialog {
public:
    ProjectPreview(QWidget *parent, const QStringList &guard, const QString &id, const QString &pin,
                   const QString &source, const QJsonObject &selection, const QString &mode = {}) : QDialog(parent)
    {
        const bool working = selection.contains("version");
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName(working ? "workingPreview" : "stagedPreview");
        setWindowTitle(working ? "Projects · Private working file" : "Projects · Private Git object");
        resize(820, 535);
        auto *box = new QVBoxLayout(this);
        auto *origin = new QLabel(source + (working ? "\nVersion: " + selection["version"].toString() : "\nObject: " + selection["oid"].toString()));
        auto *state = new QLabel(working ? "Checking the selected working file and index…" : "Checking the selected object and index…");
        state->setObjectName(working ? "workingPreviewState" : "stagedPreviewState");
        for (auto *label : {origin, state}) {
            label->setTextFormat(Qt::PlainText);
            label->setWordWrap(true);
            label->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
            box->addWidget(label);
        }
        auto *body = new QPlainTextEdit;
        body->setAccessibleName(working ? "Private working file, plain text only" : "Private Git object, plain text only");
        body->setObjectName(working ? "workingText" : "stagedText");
        body->setReadOnly(true);
        body->setTabChangesFocus(true);
        box->addWidget(body, 1);
        auto *note = new QLabel(working
            ? "Read-only working file snapshot, not a stored Git version. Controls and direction marks are shown as code points. Links are not followed."
            : "Read-only Git snapshot, not the working file. Controls and direction marks are shown as code points. Links are not followed.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *close = new QPushButton("Close");
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        box->addWidget(close, 0, Qt::AlignRight);
        open();
        fetch(this, QStringList{working ? "working-read" : "staged-read", id, pin} + guard,
              [id, pin, selection, working, mode, state, body](const QJsonObject &data) {
            if (data["project"] != id || data["pin"] != pin || data["selection"] != selection ||
                (!working && data["mode"] != mode) || !data["size"].isString()) {
                const bool stale = data["refused"] == "stale";
                if (working)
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
                body->setPlainText(visibleMessage(data["content"].toString()));
                body->setFocus();
            } else {
                state->setText("Could not verify the selected text.");
            }
        }, QJsonDocument(selection).toJson(QJsonDocument::Compact));
    }
};
