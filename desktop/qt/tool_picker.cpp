#include "tool_picker.h"
#include "filtered_tree.h"
#include "announce.h"
#include "colors.h"
#include "visible_choice.h"

#include <QLabel>
#include "local_field.h"
#include <QVBoxLayout>
#include <utility>

namespace {
class Choice final : public QTreeWidgetItem {
public:
    Choice(QTreeWidget *rows, const ToolGroup &group, const ToolChoice *tool)
        : QTreeWidgetItem(rows, {tool ? tool->name : group.name + "  ›"}), group(group), tool(tool),
          search(group.name + " " + (tool ? tool->name + " " + tool->detail : group.detail))
    {
        setData(0, Qt::AccessibleDescriptionRole, tool ? tool->detail : group.detail);
        setToolTip(0, tool ? tool->detail : group.detail);
    }

    const ToolGroup &group;
    const ToolChoice *tool;
    const QString search;
};

class ToolPicker final : public QDialog {
public:
    ToolPicker(QWidget *window, const QString &title, const QString &destination, QList<ToolGroup> tools,
               const QJsonObject &keys, QDialog *stage)
        : QDialog(stage ? stage : window), groups(std::move(tools)), compact(window->width() < 680), staged(stage != nullptr)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("toolPicker");
        setWindowTitle(title);
        resize(qBound(300, window->width() - 32, 540), qBound(300, window->height() - 32, 420));
        if (stage) connect(stage, &QDialog::finished, this, &QDialog::reject);
        auto *box = new QVBoxLayout(this);
        auto *context = new QLabel(title + " · " + destination);
        context->setTextFormat(Qt::PlainText);
        context->setWordWrap(true);
        box->addWidget(context);
        auto *header = new QHBoxLayout;
        back->setAutoDefault(false);
        back->setObjectName("allTools");
        header->addWidget(back);
        section->setTextFormat(Qt::PlainText);
        section->setWordWrap(true);
        header->addWidget(section, 1);
        box->addLayout(header);
        query->setObjectName("toolQuery");
        query->setClearButtonEnabled(true);
        box->addWidget(query);
        rows->setObjectName("toolRows");
        rows->setHeaderHidden(true);
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->setSelectionMode(QAbstractItemView::SingleSelection);
        deskStyle(rows, "QTreeWidget::item { padding: 6px; }");
        box->addWidget(rows, 1);
        for (const auto &group : groups) {
            new Choice(rows, group, nullptr);
            for (const auto &tool : group.choices)
                new Choice(rows, group, &tool);
        }
        detail->setObjectName("toolDetail");
        detail->setTextFormat(Qt::PlainText);
        detail->setWordWrap(true);
        detail->setMinimumHeight(2 * detail->fontMetrics().lineSpacing());
        box->addWidget(detail);
        auto *actions = new QHBoxLayout;
        actions->addStretch();
        auto *cancel = new QPushButton("Cancel");
        cancel->setAutoDefault(false);
        actions->addWidget(cancel);
        proceed->setObjectName("toolOpen");
        proceed->setAutoDefault(false);
        actions->addWidget(proceed);
        box->addLayout(actions);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(back, &QPushButton::clicked, this, [this] { enter(nullptr); });
        connect(query, &QLineEdit::textChanged, this, &ToolPicker::filter);
        connect(rows, &QTreeWidget::currentItemChanged, this, &ToolPicker::describe);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &ToolPicker::describe);
        activation.bind(proceed, [this, stage] {
            auto *row = current();
            if (!row) return;
            if (choice.reveal()) {
                section->setText("Selection shown · Check and repeat");
                announce(section, row->text(0) + " · " + section->text());
                return;
            }
            if (!row->tool) return enter(&row->group);
            const auto run = row->tool->choose;
            if (acceptLayer(this, stage)) run();
        });
        installListKeys(query, rows, keys);
        rows->installEventFilter(this);
        query->installEventFilter(this);
        enter(nullptr);
        open();
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (activation.filter(object, event)) return true;
        if (event->type() == QEvent::KeyPress && activation.composing() &&
            static_cast<QKeyEvent *>(event)->key() == Qt::Key_Escape) return true;
        return false;
    }

    void keyPressEvent(QKeyEvent *event) override
    {
        if (event->key() != Qt::Key_Escape || event->modifiers() != Qt::NoModifier)
            return QDialog::keyPressEvent(event);
        if (event->isAutoRepeat() || activation.composing()) return;
        if (!query->text().isEmpty()) query->clear();
        else if (inside) enter(nullptr);
        else reject();
    }

    void enter(const ToolGroup *group)
    {
        inside = group;
        back->setVisible(inside);
        rows->setAccessibleName(inside ? inside->name : "All tools");
        query->setPlaceholderText("Search " + rows->accessibleName().toLower());
        query->setAccessibleName(query->placeholderText());
        const bool empty = query->text().isEmpty();
        query->resetQuery();
        if (empty) filter();
        if (compact) rows->setFocus();
        else query->setFocus();
    }

    void filter()
    {
        const auto terms = query->text().simplified().split(' ', Qt::SkipEmptyParts);
        const QSignalBlocker blocked(rows);
        Choice *first = nullptr;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = static_cast<Choice *>(rows->topLevelItem(i));
            bool show = inside ? &row->group == inside && row->tool : !row->tool || !terms.isEmpty();
            for (const auto &term : terms)
                if (!row->search.contains(term, Qt::CaseInsensitive)) { show = false; break; }
            row->setHidden(!show);
            if (show && !first) first = row;
        }
        rows->publishOrder();
        rows->setCurrentItem(first, 0, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
        if (first) rows->scrollToItem(first);
        describe();
    }

    Choice *current() const
    {
        auto *row = static_cast<Choice *>(rows->currentItem());
        return row && row->isSelected() && !row->isHidden() ? row : nullptr;
    }

    void describe()
    {
        activation.cancel();
        section->setText(rows->accessibleName());
        const auto *row = current();
        proceed->setEnabled(row);
        proceed->setText(row && row->tool ? (staged ? QString("Use here") : row->tool->action) : "Choose…");
        detail->setText(!row ? (rows->currentItem() ? "Select a tool to continue." : "No matching tools. Try another search.") :
                        row->tool ? row->tool->detail : row->group.detail);
    }

    const QList<ToolGroup> groups;
    const bool compact, staged;
    const ToolGroup *inside = nullptr;
    QPushButton *back = new QPushButton("All tools");
    QLabel *section = new QLabel;
    LocalField *query = new LocalField;
    FilteredTree *rows = new FilteredTree;
    QLabel *detail = new QLabel;
    QPushButton *proceed = new QPushButton;
    ListActivation activation{this, rows, proceed};
    VisibleChoice choice{rows, activation};
};
} // namespace

ToolGroup terminalTools(const QString &project, bool hasPane, std::function<void()> plain,
                        std::function<void()> folder)
{
    ToolGroup group{"Terminal", "Start a new Host shell. No existing input or program is copied.", {}};
    if (project.isEmpty()) {
        group.choices.append({"Plain shell at Home", "Start a Host shell in your home directory.", "Open shell", std::move(plain)});
        group.choices.append({"Choose folder…", hasPane ? "Review the current pane’s directory or choose another folder. Optionally limit memory for the new Host shell."
                                                       : "Review a directory and optional memory limits for a new Host shell.", "Review folder…", std::move(folder)});
    } else {
        group.choices.append({"Plain shell in project", "Start a Host shell at the verified root of project " + project,
                              "Open shell", std::move(plain)});
        group.choices.append({"Capped project shell…", "Review memory limits for a new shell at the verified root of project " + project,
                              "Review limits…", std::move(folder)});
    }
    return group;
}

void chooseTool(QWidget *window, const QString &title, const QString &destination, QList<ToolGroup> groups,
                const QJsonObject &keys, QDialog *stage)
{
    new ToolPicker(window, title, destination, std::move(groups), keys, stage);
}
