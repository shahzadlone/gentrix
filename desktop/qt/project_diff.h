#pragma once

#include "fetch.h"
#include "visible_message.h"

#include <QDialog>
#include <QFontDatabase>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTextBlock>
#include <QVBoxLayout>

class ProjectDiff final : public QDialog {
public:
    ProjectDiff(QWidget *parent, const QStringList &guard, const QString &id, const QString &pin,
                const QString &source, const QJsonObject &selection, const QJsonObject &pair) : QDialog(parent)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle("Projects · Private unified diff");
        const bool working = selection.contains("version");
        setObjectName(working ? "workingDiff" : "stagedDiff");
        resize(910, 620);
        auto *box = new QVBoxLayout(this);
        const auto describe = [](const QJsonValue &side) {
            if (side.isString()) return side.toString();
            const auto obj = side.toObject();
            return obj.isEmpty() ? QString("Absent") : obj["mode"].toString() + " · " + obj["oid"].toString();
        };
        auto *origin = new QLabel(source + "\n− " + pair["left"].toString() + ": " + describe(pair["before"]) +
                                   "\n+ " + pair["right"].toString() + ": " + describe(pair["after"]));
        state->setObjectName(working ? "workingDiffState" : "stagedDiffState");
        for (auto *label : {origin, state}) {
            label->setTextFormat(Qt::PlainText);
            label->setWordWrap(true);
            label->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
            box->addWidget(label);
        }
        patch->setObjectName(working ? "workingPatch" : "stagedPatch");
        patch->setAccessibleName("Unified diff, read only. Minus is the first version, plus the second.");
        patch->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
        patch->setLineWrapMode(QPlainTextEdit::NoWrap);
        patch->setReadOnly(true);
        patch->setTabChangesFocus(true);
        box->addWidget(patch, 1);
        auto *notice = new QLabel(working
            ? "Index to working bytes, without Git conversion filters. Control and direction marks are shown as code points."
            : "Stored Git objects only. Control and direction marks are shown as code points. No working files or links opened.");
        notice->setWordWrap(true);
        box->addWidget(notice);
        auto *bar = new QHBoxLayout;
        previous->setObjectName("previousHunk");
        next->setObjectName("nextHunk");
        previous->setShortcut(QKeySequence(Qt::SHIFT | Qt::Key_F3));
        next->setShortcut(QKeySequence(Qt::Key_F3));
        for (auto *button : {previous, next}) {
            button->setAutoDefault(false);
            button->setEnabled(false);
            bar->addWidget(button);
        }
        bar->addStretch();
        auto *close = new QPushButton("Close");
        bar->addWidget(close);
        box->addLayout(bar);
        connect(previous, &QPushButton::clicked, this, [this] { jump(current - 1); });
        connect(next, &QPushButton::clicked, this, [this] { jump(current + 1); });
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        open();
        fetch(this, QStringList{working ? "working-diff" : "staged-diff", id, pin} + guard, [this, id, pin, selection, pair, working](const QJsonObject &data) {
            if (data["project"] != id || data["pin"] != pin || data["selection"] != selection ||
                data["before"] != pair["before"] || data["after"] != pair["after"]) {
                const auto why = data["refused"].toString();
                state->setText(why == "stale" && working ? "Working file, checkout or index changed. Reopen Working files."
                    : why == "stale" ? "The checkout or index changed. Reopen the comparison."
                    : why == "unsupported" && working ? "Working comparison unavailable. Check local GNU diff support."
                    : why == "exhausted" ? "Diff exceeds the read limit. No partial diff shown."
                    : "Could not verify these versions. Check the index and reopen the comparison.");
                return;
            }
            const auto kind = data["kind"].toString();
            if (kind != "hunks" || !data["patch"].toString().startsWith("@@ -")) {
                state->setText(kind == "same_object" ? "Same object. Check the paths and modes above for changes."
                    : kind == "same_text" ? "Identical text. Check the file modes above for changes."
                    : kind == "empty_file" ? "Empty file. No text lines to compare."
                    : kind == "binary" ? "Binary or not UTF-8. No text diff."
                    : kind == "too_large" ? "A version exceeds 64 KiB. No partial diff shown."
                    : "No verified diff available.");
                return;
            }
            patch->setPlainText(visibleMessage(data["patch"].toString()));
            for (auto block = patch->document()->begin(); block.isValid(); block = block.next()) {
                if (patch->document()->characterAt(block.position()) == '@' && block.text().startsWith("@@ -"))
                    hunks.append(block.position());
            }
            jump(0);
        }, QJsonDocument(selection).toJson(QJsonDocument::Compact));
    }

private:
    void jump(int destination)
    {
        if (destination < 0 || destination >= hunks.size()) return;
        current = destination;
        auto cursor = patch->textCursor();
        cursor.setPosition(hunks[current]);
        patch->setTextCursor(cursor);
        patch->centerCursor();
        QTextCharFormat format;
        format.setBackground(patch->palette().highlight());
        format.setForeground(patch->palette().highlightedText());
        cursor.movePosition(QTextCursor::EndOfBlock, QTextCursor::KeepAnchor);
        patch->setExtraSelections({{cursor, format}});
        previous->setEnabled(current > 0);
        next->setEnabled(current + 1 < hunks.size());
        state->setText(QString("Hunk %1 of %2").arg(current + 1).arg(hunks.size()));
        patch->setFocus();
    }

    QPlainTextEdit *patch = new QPlainTextEdit;
    QLabel *state = new QLabel("Checking both versions and the index…");
    QPushButton *previous = new QPushButton("Previous hunk · Shift+F3");
    QPushButton *next = new QPushButton("Next hunk · F3");
    QList<int> hunks;
    int current = 0;
};
