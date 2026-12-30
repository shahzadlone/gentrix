#pragma once

#include "fetch.h"
#include "patch_hunks.h"
#include "projects.h"
#include "visible_message.h"

#include <QCheckBox>
#include <QComboBox>
#include <QGridLayout>
#include <QScrollBar>
#include <QShortcut>
#include <QStackedWidget>
#include <QDialog>
#include <QFontDatabase>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTextBlock>
#include <QVBoxLayout>
#include <optional>
#include <utility>

class ProjectDiff final : public QDialog {
public:
    // The guide uses the same read-only hunk view without constructing a
    // dialog that could fetch a checkout, change folds or acquire focus.
    static QWidget *practice(const QString &path, const QString &patch)
    {
        auto *panel = new QWidget;
        auto *box = new QVBoxLayout(panel);
        box->setContentsMargins(0, 0, 0, 0);
        auto *view = editor("practicePatch", "Sample working diff, index to working file");
        view->setFocusPolicy(Qt::NoFocus);
        view->setAttribute(Qt::WA_TransparentForMouseEvents);
        view->setMinimumHeight(view->fontMetrics().lineSpacing() * 6 + 12);
        view->setPlainText(patch);
        PatchHunks hunks;
        if (hunks.index(view->document())) {
            auto *title = new QLabel(path + " · " + totalsText(hunks));
            title->setTextFormat(Qt::PlainText);
            title->setWordWrap(true);
            box->addWidget(title);
            highlight(view, hunks.hunks.first().unified);
        } else {
            view->clear();
            box->addWidget(new QLabel("Sample comparison unavailable."));
        }
        box->addWidget(view);
        return panel;
    }

    ProjectDiff(QWidget *parent, const QStringList &guard, const QString &id, const QString &pin,
                const QString &source, const QJsonObject &selection, const QJsonObject &pair, ReviewFolds &memory,
                const std::optional<QString> &kept = {})
        : QDialog(parent), memory(memory)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        const bool file = kept.has_value();
        setWindowTitle(file ? "Files · Kept snapshot and disk" : "Projects · Private diff");
        const bool working = selection.contains("version");
        setObjectName(file ? "fileDiff" : working ? "workingDiff" : "stagedDiff");
        resize(910, 620);
        auto *box = new QVBoxLayout(this);
        const auto describe = [](const QJsonValue &side) {
            if (side.isString()) return side.toString();
            const auto obj = side.toObject();
            return obj.isEmpty() ? QString("Absent") : obj["mode"].toString() + " · " + obj["oid"].toString();
        };
        auto *origin = new QLabel(source + "\n− " + pair["left"].toString() + ": " + describe(pair["before"]) +
                                   "\n+ " + pair["right"].toString() + ": " + describe(pair["after"]));
        state->setObjectName(file ? "fileDiffState" : working ? "workingDiffState" : "stagedDiffState");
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
        patch = editor(file ? "filePatch" : working ? "workingPatch" : "stagedPatch", "Unified diff, read only. Minus is the first version, plus the second.");
        pages->addWidget(patch);
        box->addWidget(pages, 1);
        auto *notice = new QLabel(file ? "Kept bytes compared with the reviewed disk version. Control and direction marks are shown as code points." : working
            ? "Index to working bytes, without Git conversion filters. Control and direction marks are shown as code points."
            : "Stored Git objects only. Control and direction marks are shown as code points. No working files or links opened.");
        notice->setWordWrap(true);
        box->addWidget(notice);
        auto *bar = new QHBoxLayout;
        previous->setObjectName("previousHunk");
        next->setObjectName("nextHunk");
        fold->setObjectName("foldHunk");
        fold->setToolTip("Fold or expand the selected hunk · Ctrl+.");
        fold->setAccessibleDescription(fold->toolTip());
        // Button shortcuts animate clicks on timers. Route these in key
        // order so rapid F3 and Ctrl+. cannot fold the previous range.
        const auto bind = [this](QPushButton *button, QKeySequence sequence) {
            auto *key = new QShortcut(sequence, this, button, &QPushButton::click);
            key->setAutoRepeat(false);
        };
        bind(previous, QKeySequence(Qt::SHIFT | Qt::Key_F3));
        bind(next, QKeySequence(Qt::Key_F3));
        bind(fold, QKeySequence(Qt::CTRL | Qt::Key_Period));
        expand->setObjectName("expandHunks");
        connect(fold, &QPushButton::clicked, this, [this] {
            const auto &range = model.hunks.at(current).range;
            if (!folded.remove(range)) folded.insert(range);
            applyFolds();
        });
        connect(expand, &QPushButton::clicked, this, [this] {
            folded.clear();
            applyFolds();
        });
        for (auto *button : {previous, next, fold, expand}) {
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
                data["project"] != id || (!file && data["pin"] != pin) || data["selection"] != selection ||
                data["before"] != pair["before"] || data["after"] != pair["after"]) {
                const auto why = data["refused"].toString();
                state->setText(file && (why == "stale" || why == "missing") ? "File or root changed. Review the current path again from the kept snapshot."
                    : why == "stale" && working ? "Working file, checkout or index changed. Reopen Working files."
                    : why == "stale" ? "The checkout or index changed. Reopen the comparison."
                    : why == "unsupported" && (working || file) ? "Comparison unavailable. Check local GNU diff support."
                    : why == "exhausted" ? "Diff exceeds the read limit. No partial diff shown."
                    : file ? "Cannot verify both versions. Check permissions and review the current path again."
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
                    : kind == "same_text" && file ? "Identical text. File identity and metadata can still differ."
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
            original = std::move(text);
            identity = QJsonObject{{"pin", pin}, {"selection", selection}, {"spacing", data["spacing"]}};
            const auto *saved = this->memory.object(identity);
            for (const auto &hunk : std::as_const(model.hunks)) {
                ranges->addItem(hunk.range);
                if (saved && saved->contains(hunk.range)) folded.insert(hunk.range);
            }
            if (!folded.isEmpty()) patch->setPlainText(model.project(original, folded));
            fold->setEnabled(true);
            totals->setText(totalsText(model));
            spacing->setEnabled(true);
            ranges->show();
            mode->show();
            tools->show();
            layout(mode->currentIndex());
        };
        const auto input = (file ? QJsonDocument(QJsonObject{{"selection", selection}, {"content", *kept}})
                                 : QJsonDocument(selection)).toJson(QJsonDocument::Compact);
        const auto request = [=, this](bool ignore) {
            // Changing the rule requests both full versions again. No old
            // patch, hunk position or total belongs to the new observation.
            tools->hide();
            spacing->setEnabled(false);
            previous->setEnabled(false);
            next->setEnabled(false);
            fold->setEnabled(false);
            expand->setEnabled(false);
            folded.clear();
            original.clear();
            ranges->clear();
            totals->clear();
            patch->clear();
            if (left) {
                delete pages->widget(1);
                left = right = nullptr;
            }
            model = {};
            current = 0;
            state->setText(file ? "Checking the kept snapshot and reviewed disk version…" : "Checking both versions and the index…");
            QStringList command = file ? QStringList{"files-diff", id} : QStringList{working ? "working-diff" : "staged-diff", id, pin};
            if (ignore) command.append("--ignore-space-change");
            fetch(this, command + guard, render, input);
        };
        connect(spacing, &QCheckBox::toggled, this, request);
        open();
        request(false);
    }

private:
    static QString totalsText(const PatchHunks &model)
    {
        return QString("+%1 added · −%2 removed").arg(model.additions).arg(model.deletions);
    }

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

    void applyFolds()
    {
        if (folded.isEmpty()) memory.remove(identity);
        else memory.insert(identity, new QSet<QString>(folded));
        const auto replace = [](QPlainTextEdit *view, const QString &text) {
            const auto x = view->horizontalScrollBar()->value();
            view->setPlainText(text);
            view->horizontalScrollBar()->setValue(x);
        };
        replace(patch, model.project(original, folded));
        if (left) {
            QString before, after;
            model.align(patch->document(), before, after);
            replace(left, before);
            replace(right, after);
        }
        jump(current);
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
        fold->setText(folded.contains(hunk.range) ? "Expand hunk" : "Fold hunk");
        expand->setEnabled(!folded.isEmpty());
        auto summary = QString("Hunk %1 of %2").arg(current + 1).arg(model.hunks.size());
        if (!folded.isEmpty()) summary += QString(" · %1 folded").arg(folded.size());
        state->setText(summary);
    }

    QStackedWidget *pages = new QStackedWidget;
    QComboBox *ranges = new QComboBox;
    QPlainTextEdit *patch, *left = nullptr, *right = nullptr;
    QLabel *state = new QLabel("Checking both versions and the index…");
    QPushButton *previous = new QPushButton("Previous hunk · Shift+F3");
    QPushButton *next = new QPushButton("Next hunk · F3");
    QPushButton *fold = new QPushButton("Fold hunk"), *expand = new QPushButton("Expand all");
    ReviewFolds &memory;
    QJsonValue identity;
    QString original;
    QSet<QString> folded;
    PatchHunks model;
    int current = 0;
};
