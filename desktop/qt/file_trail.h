#pragma once

#include <QApplication>
#include <QClipboard>
#include <QComboBox>
#include <QHBoxLayout>
#include <QJsonObject>
#include <QMenu>
#include <QPushButton>
#include <QRegularExpression>
#include <QStringDecoder>
#include <QTreeWidget>

// Navigate the actual tree, never a path parsed from a label. In particular,
// repeated directory names and paging controls must not retarget an action.
class FileTrail final : public QWidget {
public:
    explicit FileTrail(QTreeWidget *tree) : tree(tree)
    {
        auto *bar = new QHBoxLayout(this);
        bar->setContentsMargins(0, 0, 0, 0);
        up->setObjectName("filesUp");
        up->setToolTip("Select parent folder · Alt+Up");
        up->setAutoDefault(false);
        connect(up, &QPushButton::clicked, this, [this] { ascend(1); });
        bar->addWidget(up);
        trail->setObjectName("filesTrail");
        trail->setAccessibleName("Selected path · choose an ancestor");
        trail->setToolTip("Select a folder on this path");
        trail->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        trail->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Fixed);
        connect(trail, &QComboBox::activated, this, [this](int index) {
            ascend(trail->count() - 1 - index);
        });
        bar->addWidget(trail, 1);
        copy->setObjectName("filesCopy");
        copy->setAutoDefault(false);
        auto *menu = new QMenu(copy);
        copy->setMenu(menu);
        host = menu->addAction("Local host path");
        relative = menu->addAction("Project-relative path");
        connect(menu, &QMenu::aboutToShow, this, [this] { offered = revision; });
        connect(menu, &QMenu::triggered, this, [this](QAction *action) {
            if (!copy->isEnabled() || !action->isEnabled() || revision != offered) return;
            QApplication::clipboard()->setText(action == host ? absolute : local);
            copy->setText("Copied");
        });
        bar->addWidget(copy);
        setEnabled(false);
    }

    void parentFolder() { up->click(); }

    void select(const QString &root, QTreeWidgetItem *item, const QJsonObject &row)
    {
        const auto key = row["key"].toObject();
        const auto next = key["version"].toString();
        if (!revision.isEmpty() && revision == next) return;
        auto *here = row["name"].isObject() ? item : item ? item->parent() : nullptr;
        setEnabled(here != nullptr);
        trail->hidePopup();
        trail->clear();
        trail->addItem("Project root");
        for (auto *part = here; part; part = part->parent()) trail->insertItem(1, part->text(0));
        trail->setCurrentIndex(trail->count() - 1);
        copy->menu()->hide();
        copy->setText("Copy path");
        revision = next;
        local.clear();
        absolute.clear();
        if (!revision.isEmpty()) {
            using Flag = QStringConverter::Flag;
            QStringDecoder decode(QStringDecoder::Utf8, Flag::Stateless | Flag::ConvertInitialBom);
            const QString path = decode(QByteArray::fromBase64(key["path"].toString().toLatin1()));
            // An escaped display label is not the original clipboard text.
            static const QRegularExpression unsafe("[\\p{Cc}\\p{Cf}\\p{Zl}\\p{Zp}]");
            if (!decode.hasError() && !path.contains(unsafe)) {
                local = path;
                if (!root.isEmpty() && !root.contains(unsafe))
                    absolute = root == "/" ? root + path : root + '/' + path;
            }
        }
        host->setEnabled(!absolute.isEmpty());
        relative->setEnabled(!local.isEmpty());
        copy->setEnabled(!local.isEmpty());
        copy->setToolTip(revision.isEmpty() ? "Select a regular file or folder" : local.isEmpty()
            ? "Cannot copy this path as plain text: invalid UTF-8, control or formatting character"
            : absolute.isEmpty() ? "Only the relative path can be copied safely"
            : "Copy a path as plain text · not shell-quoted, no input sent");
        copy->setAccessibleDescription(copy->toolTip());
    }

private:
    void ascend(int levels)
    {
        auto *item = tree->currentItem();
        if (!item || !item->isSelected()) return;
        if (!item->data(0, Qt::UserRole).toJsonObject().value("name").isObject()) item = item->parent();
        while (item && levels-- > 0) item = item->parent();
        tree->setCurrentItem(item);
        if (item) tree->scrollToItem(item);
        else tree->scrollToTop();
        tree->setFocus();
    }

    QTreeWidget *tree;
    QPushButton *up = new QPushButton("Up");
    QComboBox *trail = new QComboBox;
    QPushButton *copy = new QPushButton("Copy path");
    QAction *host, *relative;
    QString revision, offered, absolute, local;
};
