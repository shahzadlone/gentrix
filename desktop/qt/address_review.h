#pragma once

#include "fetch.h"
#include "filtered_tree.h"
#include "visible_choice.h"

#include <QClipboard>
#include <QHeaderView>
#include <QJsonArray>
#include "local_field.h"
#include <QPlainTextEdit>
#include <QVBoxLayout>

// This is an explanation of one Search inventory, not a second navigator.
// Only an explicitly chosen task address can go back to the parent.
class AddressReview final : public QDialog {
public:
    AddressReview(QDialog *parent, const QJsonObject &owner, const QString &revision, const QByteArray &selector,
                  const QJsonObject &keys, std::function<void(QString)> use) : QDialog(parent)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("addressReview");
        setWindowTitle("Explain address · Local");
        resize(790, 510);
        auto *box = new QVBoxLayout(this);
        status->setObjectName("addressStatus");
        status->setWordWrap(true);
        box->addWidget(status);
        filter->setObjectName("addressFilter");
        filter->setAccessibleName("Filter address matches by ID or state");
        filter->setPlaceholderText("Narrow by ID or state");
        box->addWidget(filter);
        rows->setObjectName("addressCandidates");
        rows->setAccessibleName("Matching tasks across all spaces, including removed panes");
        rows->setHeaderLabels({"State", "Task", "Space", "Tab", "Pane", "Run"});
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->header()->setSectionResizeMode(QHeaderView::Stretch);
        box->addWidget(rows, 1);
        details->setObjectName("addressDetails");
        details->setAccessibleName("Original task placement");
        details->setReadOnly(true);
        details->setMaximumHeight(144);
        details->setPlaceholderText("Choose a task to check its full IDs. Removed panes show their placement at removal.");
        box->addWidget(details);
        auto *bar = new QHBoxLayout;
        hint->setWordWrap(true);
        bar->addWidget(hint, 1);
        auto *close = new QPushButton("Cancel");
        copy->setObjectName("addressCopy");
        choose->setObjectName("addressUse");
        for (auto *button : {copy, close, choose}) {
            button->setAutoDefault(false);
            bar->addWidget(button);
        }
        box->addLayout(bar);
        installListKeys(filter, rows, keys, ListEntry::FirstIfEmpty);
        filter->installEventFilter(this);
        rows->installEventFilter(this);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(filter, &QLineEdit::textChanged, this, &AddressReview::narrow);
        connect(rows, &QTreeWidget::currentItemChanged, this, &AddressReview::describe);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &AddressReview::describe);
        visible.bind(copy, hint, [this] { QApplication::clipboard()->setText(address()); });
        visible.bind(choose, hint, [this, parent, use = std::move(use)] {
            const auto task = address();
            if (acceptLayer(this, parent)) use(task);
        });
        describe();
        open();
        filter->setFocus();
        fetch(this, {"address", "--explain", "--stdin", "--instance", owner["boot"].toString(), owner["keeper"].toString()},
              [this, owner, revision](const QJsonObject &data) {
            if (!isVisible()) return;
            if (data["instance"] != owner || data["revision"] != revision || !data["candidates"].isArray()) {
                status->setText(data["instance"] == owner && data["revision"] != revision ?
                    "Layout changed. Close this explanation and refresh Search. No task selected." :
                    "Could not verify this address on the original desk. No task selected.");
                filter->setAccessibleDescription(status->text());
                announce(status, status->text());
                return;
            }
            for (const auto &value : data["candidates"].toArray()) {
                const auto entry = value.toObject();
                const auto target = entry["target"].toObject();
                const auto task = entry["task"].toString(), space = entry["space"].toString(), tab = entry["tab"].toString();
                const auto pane = target["pane"].toString(), run = target["run"].toString(), state = entry["state"].toString();
                auto *item = new QTreeWidgetItem(rows, {state, task.left(10), space.left(10), tab.left(10), pane.left(10), run.left(10)});
                const auto description = state + " · task:" + task + "\nspace:" + space + "\ntab:" + tab +
                    " · Revision " + entry["tabRevision"].toString() + "\npane:" + pane + "\nrun:" + run;
                item->setData(0, Qt::UserRole, "task:" + task);
                item->setData(0, Qt::AccessibleDescriptionRole, description);
            }
            ready = true;
            narrow();
            announce(status, status->text());
        }, selector);
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (activation.filter(object, event)) return true;
        if (object == rows && event->type() == QEvent::KeyPress) {
            const auto &key = *static_cast<QKeyEvent *>(event);
            if (key.matches(QKeySequence::Copy) && !layoutCommit(key) && !activation.composing()) {
                if (!key.isAutoRepeat()) copy->click();
                return true;
            }
        }
        return false;
    }

    QString address() const { return rows->currentItem()->data(0, Qt::UserRole).toString(); }

    void narrow()
    {
        if (!ready) return;
        const QSignalBlocker block(rows);
        rows->setCurrentItem(nullptr);
        const auto text = filter->text().trimmed();
        int count = 0;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *item = rows->topLevelItem(i);
            item->setHidden(!item->data(0, Qt::AccessibleDescriptionRole).toString().contains(text, Qt::CaseInsensitive));
            if (!item->isHidden()) ++count;
        }
        rows->publishOrder();
        status->setText(QString("%1 of %2 tasks · All spaces and states, including removed panes. No output read.")
                        .arg(count).arg(rows->topLevelItemCount()));
        filter->setAccessibleDescription(status->text() + (count ? " Down to choose." : ""));
        describe();
    }

    void describe()
    {
        activation.cancel();
        const auto *row = rows->currentItem();
        const bool selected = row && row->isSelected() && !row->isHidden();
        copy->setEnabled(selected);
        choose->setEnabled(selected);
        details->setPlainText(selected ? row->data(0, Qt::AccessibleDescriptionRole).toString() : QString());
        hint->setText(selected ? "Use in Search clears the filters. No jump or recovery." : "Down to choose · Escape keeps your search");
    }

    QLabel *status = new QLabel("Checking the address on this desk…"), *hint = new QLabel;
    QLineEdit *filter = new LocalField;
    FilteredTree *rows = new FilteredTree;
    QPlainTextEdit *details = new QPlainTextEdit;
    QPushButton *copy = new QPushButton("Copy task address"), *choose = new QPushButton("Use in Search");
    ListActivation activation{this, rows, choose};
    VisibleChoice visible{rows, activation};
    bool ready = false;
};
