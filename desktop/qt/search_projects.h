#pragma once

#include "filtered_tree.h"
#include "list_activation.h"
#include "local_field.h"
#include "visible_message.h"
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include <QMap>
#include <QPlainTextEdit>
#include <QVBoxLayout>

// Edit a draft against one Search inventory. A root or a display name is
// evidence for the person, never the key that authorizes a private scan.
class SearchProjects final : public QDialog {
public:
    SearchProjects(QDialog *parent, const QJsonArray &results, const QStringList &selected,
                   const QJsonObject &keys, std::function<void(QStringList)> use) : QDialog(parent)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("searchProjectScope");
        setWindowTitle("Filter projects · Local");
        resize(790, 470);
        auto *box = new QVBoxLayout(this);
        auto *intro = new QLabel("Include tasks from any checked project across the desk. Space, tab and state narrow this further. "
                                 "No project includes unbound tasks only. Empty spaces aren’t tasks.");
        intro->setWordWrap(true);
        box->addWidget(intro);
        filter->setObjectName("scopeFilter");
        filter->setAccessibleName("Filter projects by root or full ID");
        filter->setPlaceholderText("Filter by project, path or ID");
        box->addWidget(filter);
        rows->setObjectName("scopeProjects");
        rows->setAccessibleName("Project choices · Space checks or unchecks");
        rows->setHeaderLabels({"Project", "Tasks", "Root", "Project ID"});
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->header()->setSectionResizeMode(QHeaderView::Stretch);
        rows->header()->setSectionResizeMode(1, QHeaderView::ResizeToContents);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        box->addWidget(rows, 1);
        struct Summary { QString root; int tasks = 0; };
        QMap<QString, Summary> items;
        items.insert("unbound", {});
        for (const auto &id : selected) items.insert(id, {});
        for (const auto &value : results) {
            const auto record = value.toObject();
            const auto key = record["project"];
            if (!key.isString() && !key.isNull()) continue;
            auto &item = items[key.toString("unbound")];
            if (!item.tasks++) item.root = visibleMessage(record["root"].toString("Root unavailable"));
        }
        for (auto it = items.cbegin(); it != items.cend(); ++it) {
            const auto &id = it.key();
            const auto &item = it.value();
            const bool unbound = id == "unbound";
            const auto root = unbound ? QString() : !item.tasks ? QString("Not in this inventory") : item.root;
            const auto name = unbound ? QString("No project") : root == "/" ? root : root.section('/', -1);
            auto *row = new QTreeWidgetItem(rows, {name, QString::number(item.tasks), root, id});
            row->setData(0, Qt::UserRole, id);
            row->setData(0, Qt::AccessibleDescriptionRole, root + " · " + id);
            row->setCheckState(0, selected.contains(id) ? Qt::Checked : Qt::Unchecked);
        }
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        details->setMaximumHeight(82);
        details->setAccessibleName("Full project root and identity");
        details->setObjectName("scopeDetails");
        box->addWidget(details);
        auto *bar = new QHBoxLayout;
        status->setWordWrap(true);
        status->setObjectName("scopeStatus");
        bar->addWidget(status, 1);
        auto *all = new QPushButton("All projects");
        all->setObjectName("scopeAll");
        auto *cancel = new QPushButton("Cancel");
        apply->setObjectName("scopeApply");
        for (auto *button : {all, cancel, apply}) {
            button->setAutoDefault(false);
            bar->addWidget(button);
        }
        box->addLayout(bar);
        installListKeys(filter, rows, keys, ListEntry::FirstIfEmpty);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(filter, &QLineEdit::textChanged, this, &SearchProjects::narrow);
        connect(rows, &QTreeWidget::itemChanged, this, &SearchProjects::count);
        connect(rows, &QTreeWidget::currentItemChanged, this, &SearchProjects::detailsChanged);
        actions.bind(all, [this, parent, use] { if (acceptLayer(this, parent)) use({}); });
        actions.bind(apply, [this, parent, use] {
            const auto ids = checked;
            if (acceptLayer(this, parent) && ids == checked) use(ids);
        });
        narrow();
        open();
        filter->setFocus();
    }

private:
    void detailsChanged()
    {
        auto *row = rows->currentItem();
        details->setPlainText(row ? row->text(2) + "\n" + row->text(3) : "Down to browse · Space to check a project · Escape keeps the previous scope");
    }

    void narrow()
    {
        const auto text = filter->text().trimmed();
        const QSignalBlocker frozen(rows);
        rows->setCurrentItem(nullptr, 0, QItemSelectionModel::Clear);
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = rows->topLevelItem(i);
            row->setHidden(!row->text(0).contains(text, Qt::CaseInsensitive) && !row->text(2).contains(text, Qt::CaseInsensitive) &&
                           !row->text(3).contains(text, Qt::CaseInsensitive));
        }
        rows->publishOrder();
        detailsChanged();
        count();
    }

    void count()
    {
        actions.cancel();
        checked.clear();
        int hidden = 0, tasks = 0;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            const auto *row = rows->topLevelItem(i);
            if (row->checkState(0) != Qt::Checked) continue;
            checked.append(row->data(0, Qt::UserRole).toString());
            hidden += row->isHidden();
            tasks += row->text(1).toInt();
        }
        apply->setEnabled(!checked.isEmpty() && checked.size() <= 256);
        status->setText(checked.isEmpty() ? "Check one or more projects, or choose All projects." :
                        checked.size() > 256 ? "Choose up to 256 entries." :
                        QString("%1 checked · %2 tasks · %3 checked outside this filter").arg(checked.size()).arg(tasks).arg(hidden));
    }

    LocalField *filter = new LocalField;
    FilteredTree *rows = new FilteredTree;
    QPlainTextEdit *details = new QPlainTextEdit;
    QLabel *status = new QLabel;
    QPushButton *apply = new QPushButton("Apply scope");
    ButtonActivation actions{this};
    QStringList checked;
};
