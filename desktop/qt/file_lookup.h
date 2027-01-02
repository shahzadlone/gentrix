#pragma once

#include "fetch.h"
#include "list_activation.h"
#include "visible_message.h"

#include <QDialog>
#include <QJsonArray>
#include <QLabel>
#include "local_field.h"
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <utility>

// Bound to one Files tree or kept snapshot. A hit identifies a file
// version, never a path parsed from a label or the active pane.
class FileLookup final : public QDialog {
public:
    enum Use { Reveal, Browse };
    FileLookup(QWidget *parent, const QStringList &guard, const QString &id, const QString &root, bool hidden, Use use)
        : QDialog(parent)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("fileLookup");
        setWindowTitle(use == Reveal ? "Files · Find a file" : "Kept snapshot · Browse original project");
        resize(690, 490);
        auto *box = new QVBoxLayout(this);
        auto *scope = new QLabel("Local · " + visibleMessage(root) + (hidden ? "\nHidden names included · .git excluded" : "\nHidden names and .git excluded"));
        scope->setWordWrap(true);
        scope->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
        scope->setTextFormat(Qt::PlainText);
        box->addWidget(scope);
        auto *bar = new QHBoxLayout;
        query->setObjectName("fileQuery");
        query->setAccessibleName("Part of a project file path");
        query->setMaxLength(256);
        query->setPlaceholderText("Part of a path · case insensitive");
        query->setClearButtonEnabled(true);
        bar->addWidget(query, 1);
        find->setObjectName("findFile");
        find->setEnabled(false);
        bar->addWidget(find);
        box->addLayout(bar);
        auto *status = new QLabel("Press Enter to search names across the project. File contents stay closed.");
        status->setObjectName("fileLookupState");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        box->addWidget(status);
        rows->setObjectName("fileMatches");
        rows->setHeaderLabel("Project path");
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->setTextElideMode(Qt::ElideMiddle);
        box->addWidget(rows, 1);
        auto *path = new QPlainTextEdit;
        path->setReadOnly(true);
        path->setAccessibleName("Full relative path of selected file");
        path->setTabChangesFocus(true);
        path->setFixedHeight(3 * path->fontMetrics().lineSpacing() + 12);
        box->addWidget(path);
        auto *actions = new QHBoxLayout;
        auto *cancel = new QPushButton("Cancel");
        reveal->setObjectName("locateFile");
        if (use == Browse) reveal->setText("Open with…");
        reveal->setEnabled(false);
        actions->addStretch();
        actions->addWidget(cancel);
        actions->addWidget(reveal);
        box->addLayout(actions);
        for (auto *button : {find, cancel, reveal}) button->setAutoDefault(false);
        installListKeys(query, rows, {});
        query->installEventFilter(this);
        rows->installEventFilter(this);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(query, &QLineEdit::textChanged, this, [this, status](const QString &text) {
            activation.cancel();
            delete std::exchange(request, nullptr);
            rows->clearSelection();
            rows->clear();
            find->setEnabled(!text.trimmed().isEmpty());
            status->setText("Press Enter to search names across the project. File contents stay closed.");
        });
        activation.bind(find, [=, this] {
            if (find->hasFocus()) query->setFocus();
            rows->clearSelection();
            rows->clear();
            find->setEnabled(false);
            status->setText("Searching project file names…");
            request = new QObject(this);
            const QJsonObject input{{"query", query->text()}, {"hidden", hidden}};
            fetch(request, QStringList{"files-find", id} + guard, [=, this](const QJsonObject &data) {
                std::exchange(request, nullptr)->deleteLater();
                find->setEnabled(true);
                if (data["project"] != id || data["root"] != root || data["hidden"] != hidden ||
                    !data["matches"].isArray() || !data["limited"].isBool() || data["skipped"].toInt(-1) < 0) {
                    const auto why = data["refused"].toString();
                    status->setText(why == "denied" ? "Access denied. Check the project folder permissions."
                        : why == "missing" || why == "stale" ? "Project or folder changed. Refresh Files before trying again."
                        : "Could not verify these results. Check the project and try again.");
                    return;
                }
                const auto matches = data["matches"].toArray();
                for (const auto &value : matches) {
                    const auto match = value.toObject();
                    const auto key = match["key"].toObject();
                    auto *row = new QTreeWidgetItem(rows, {visibleMessage(match["display"].toString())});
                    row->setData(0, Qt::UserRole, key);
                    row->setData(0, Qt::UserRole + 1, match["size"].toString());
                }
                const int skipped = data["skipped"].toInt();
                QString summary = matches.size() == 1 ? "1 file found" : QString("%1 files found").arg(matches.size());
                if (data["limited"].toBool()) summary += " · Partial results: search limit reached. Narrow the name or browse folders.";
                if (skipped) summary += QString(" · Partial results: %1 unavailable or too deep.").arg(skipped);
                if (!skipped && !data["limited"].toBool() && matches.isEmpty()) summary = "No matching files in this scope.";
                if (!matches.isEmpty()) {
                    rows->setCurrentItem(rows->topLevelItem(0));
                    if (query->hasFocus() || find->hasFocus()) rows->setFocus();
                }
                status->setText(summary);
            }, QJsonDocument(input).toJson(QJsonDocument::Compact));
        });
        const auto select = [this, path, use] {
            activation.cancel();
            auto *item = rows->currentItem();
            const auto key = item && item->isSelected() ? item->data(0, Qt::UserRole).toJsonObject() : QJsonObject{};
            if (chosen == key) return;
            chosen = key;
            display = chosen.isEmpty() ? QString{} : item->text(0);
            path->setPlainText(display);
            bool sized = false;
            bytes = chosen.isEmpty() ? 0 : item->data(0, Qt::UserRole + 1).toString().toULongLong(&sized);
            reveal->setEnabled(!chosen.isEmpty() && (use == Reveal || sized));
            if (use == Browse && !sized && !chosen.isEmpty()) path->appendPlainText("File size unavailable. Check the local reader version.");
        };
        connect(rows, &QTreeWidget::itemSelectionChanged, this, select);
        connect(rows, &QTreeWidget::currentItemChanged, this, select);
        connect(rows, &QTreeWidget::itemActivated, this, [this](QTreeWidgetItem *item) {
            if (rows->currentItem() == item) reveal->click();
        });
        activation.bind(reveal, [this] { accept(); });
        query->setFocus();
    }

    QJsonObject chosen;
    QString display;
    quint64 bytes = 0;

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (activation.filter(object, event, object == query ? find : nullptr)) return true;
        if (event->type() != QEvent::KeyPress) return false;
        const auto key = static_cast<QKeyEvent *>(event)->key();
        if (activation.composing() && key == Qt::Key_Escape) return true;
        // Modified or composing Return must not bypass the release guard
        // through the tree's native itemActivated signal.
        return object == rows && (key == Qt::Key_Return || key == Qt::Key_Enter);
    }

    QLineEdit *query = new LocalField;
    QTreeWidget *rows = new QTreeWidget;
    QPushButton *find = new QPushButton("Find"), *reveal = new QPushButton("Reveal in Files");
    ListActivation activation{this, rows, reveal};
    QObject *request = nullptr;
};
