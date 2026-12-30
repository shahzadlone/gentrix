#pragma once

#include "fetch.h"
#include "patch_hunks.h"
#include "visible_message.h"

#include <QCheckBox>
#include <QComboBox>
#include <QGridLayout>
#include <QScrollBar>
#include <QStackedWidget>
#include <QDialog>
#include <QFontDatabase>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTextBlock>
#include <QVBoxLayout>
#include <utility>

class ProjectDiff final : public QDialog {
public:
    ProjectDiff(QWidget *parent, const QStringList &guard, const QString &id, const QString &pin,
                const QString &source, const QJsonObject &selection, const QJsonObject &pair) : QDialog(parent)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle("Projects · Private diff");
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
        auto *tools = new QWidget;
        auto *line = new QHBoxLayout(tools);
        line->setContentsMargins(0, 0, 0, 0);
        ranges->setObjectName("diffRange");
        ranges->setAccessibleName("Jump to hunk by old and new line ranges");
        ranges->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        ranges->setMinimumContentsLength(14);
        line->addWidget(ranges);
        auto *totals = new QLabel;
        totals->setObjectName("diffTotals");
        line->addWidget(totals);
        line->addStretch();
        auto *spacing = new QCheckBox("Ignore spacing changes");
        spacing->setObjectName("diffIgnoreSpacing");
        spacing->setToolTip("Recheck both versions. Ignore trailing whitespace and the width of whitespace runs, not every inserted space.");
        spacing->setVisible(!pair["before"].isNull() && !pair["after"].isNull());
        line->addWidget(spacing);
        auto *mode = new QComboBox;
        mode->setObjectName("diffLayout");
        mode->setAccessibleName("Private comparison layout");
        mode->addItems({"Unified", "Side by side"});
        line->addWidget(mode);
        tools->hide();
        box->addWidget(tools);
        connect(ranges, &QComboBox::activated, this, &ProjectDiff::jump);
        const auto layout = [this, pair](int which) {
            if (model.hunks.isEmpty()) return;
            if (which && !left) split(pair["left"].toString(), pair["right"].toString());
            pages->setCurrentIndex(which);
            jump(current);
        };
        connect(mode, &QComboBox::currentIndexChanged, this, layout);
        patch = editor(working ? "workingPatch" : "stagedPatch", "Unified diff, read only. Minus is the first version, plus the second.");
        pages->addWidget(patch);
        box->addWidget(pages, 1);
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
        const auto render = [=, this](const QJsonObject &data) {
            if (data["spacing"] != (spacing->isChecked() ? "ignore_changes" : "exact") ||
                data["project"] != id || data["pin"] != pin || data["selection"] != selection ||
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
            if (kind == "same_ignoring_spacing" && spacing->isChecked()) {
                state->setText("No differences under this spacing rule. The original bytes differ.");
                ranges->hide();
                mode->hide();
                spacing->setEnabled(true);
                tools->show();
                spacing->setFocus();
                return;
            }
            if (kind != "hunks" || !data["patch"].toString().startsWith("@@ -")) {
                state->setText(kind == "same_object" ? "Same object. Check the paths and modes above for changes."
                    : kind == "same_text" ? "Identical text. Check the file modes above for changes."
                    : kind == "empty_file" ? "Empty file. No text lines to compare."
                    : kind == "binary" ? "Binary or not UTF-8. No text diff."
                    : kind == "too_large" ? "A version exceeds 64 KiB. No partial diff shown."
                    : "No verified diff available.");
                return;
            }
            auto text = visibleMessage(data["patch"].toString());
            // QTextDocument reserves these noncharacters as frame boundaries.
            text.replace(QChar(0xfdd0), "⟨U+FDD0⟩").replace(QChar(0xfdd1), "⟨U+FDD1⟩");
            patch->setPlainText(text);
            if (!model.index(patch->document())) {
                patch->clear();
                state->setText("Could not verify the diff line ranges. No partial comparison shown.");
                return;
            }
            for (const auto &hunk : std::as_const(model.hunks)) ranges->addItem(hunk.range);
            totals->setText(QString("+%1 added · −%2 removed").arg(model.additions).arg(model.deletions));
            spacing->setEnabled(true);
            ranges->show();
            mode->show();
            tools->show();
            layout(mode->currentIndex());
        };
        const auto request = [=, this](bool ignore) {
            // Changing the rule requests both full versions again. No old
            // patch, hunk position or total belongs to the new observation.
            tools->hide();
            spacing->setEnabled(false);
            previous->setEnabled(false);
            next->setEnabled(false);
            ranges->clear();
            totals->clear();
            patch->clear();
            if (left) {
                delete pages->widget(1);
                left = right = nullptr;
            }
            model = {};
            current = 0;
            state->setText("Checking both versions and the index…");
            QStringList command{working ? "working-diff" : "staged-diff", id, pin};
            if (ignore) command.append("--ignore-space-change");
            fetch(this, command + guard, render, QJsonDocument(selection).toJson(QJsonDocument::Compact));
        };
        connect(spacing, &QCheckBox::toggled, this, request);
        open();
        request(false);
    }

private:
    static QPlainTextEdit *editor(const QString &name, const QString &description)
    {
        auto *view = new QPlainTextEdit;
        view->setObjectName(name);
        view->setAccessibleName(description);
        view->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
        view->setLineWrapMode(QPlainTextEdit::NoWrap);
        view->setReadOnly(true);
        view->setTabChangesFocus(true);
        return view;
    }

    void split(const QString &oldName, const QString &newName)
    {
        QString before, after;
        model.align(patch->document(), before, after);
        auto *page = new QWidget;
        auto *grid = new QGridLayout(page);
        grid->setContentsMargins(0, 0, 0, 0);
        const auto column = [grid](int index, const QString &name, const QString &label, const QString &text) {
            grid->setColumnStretch(index, 1);
            grid->addWidget(new QLabel(label), 0, index);
            auto *view = editor(name, label + " · aligned diff lines, blank rows are padding");
            view->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOn);
            view->setPlainText(text);
            grid->addWidget(view, 1, index);
            return view;
        };
        left = column(0, "diffBefore", "− " + oldName, before);
        right = column(1, "diffAfter", "+ " + newName, after);
        for (auto *from : {left, right}) {
            auto *to = from == left ? right : left;
            connect(from->verticalScrollBar(), &QScrollBar::valueChanged, to->verticalScrollBar(), &QScrollBar::setValue);
        }
        pages->addWidget(page);
    }

    static void highlight(QPlainTextEdit *view, int block)
    {
        const int horizontal = view->horizontalScrollBar()->value();
        QTextCursor cursor(view->document()->findBlockByNumber(block));
        view->setTextCursor(cursor);
        view->centerCursor();
        view->horizontalScrollBar()->setValue(horizontal);
        QTextCharFormat format;
        format.setBackground(view->palette().highlight());
        format.setForeground(view->palette().highlightedText());
        cursor.movePosition(QTextCursor::EndOfBlock, QTextCursor::KeepAnchor);
        view->setExtraSelections({{cursor, format}});
    }

    void jump(int destination)
    {
        if (destination < 0 || destination >= model.hunks.size()) return;
        current = destination;
        ranges->setCurrentIndex(current);
        const auto &hunk = model.hunks.at(current);
        if (pages->currentWidget() == patch) {
            patch->setFocus();
            highlight(patch, hunk.unified);
        } else {
            if (!right->hasFocus()) left->setFocus();
            highlight(left, hunk.split);
            highlight(right, hunk.split);
        }
        previous->setEnabled(current > 0);
        next->setEnabled(current + 1 < model.hunks.size());
        state->setText(QString("Hunk %1 of %2").arg(current + 1).arg(model.hunks.size()));
    }

    QStackedWidget *pages = new QStackedWidget;
    QComboBox *ranges = new QComboBox;
    QPlainTextEdit *patch, *left = nullptr, *right = nullptr;
    QLabel *state = new QLabel("Checking both versions and the index…");
    QPushButton *previous = new QPushButton("Previous hunk · Shift+F3");
    QPushButton *next = new QPushButton("Next hunk · F3");
    PatchHunks model;
    int current = 0;
};
