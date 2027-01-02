#include "tool_picker.h"
#include "filtered_tree.h"
#include "search.h"
#include "announce.h"
#include "colors.h"
#include "visible_choice.h"

#include <QHeaderView>
#include <QLabel>
#include "local_field.h"
#include <QTimer>
#include <QVBoxLayout>
#include <array>
#include <utility>

namespace {
class Choice final : public QTreeWidgetItem {
public:
    Choice(QTreeWidget *rows, const ToolGroup &group, const ToolChoice *tool)
        : QTreeWidgetItem(rows, {tool ? tool->name : group.open ? group.name : group.name + "  ›"}), group(group), tool(tool),
          search(group.name + " " + (tool ? tool->name + " " + tool->detail : group.detail))
    {
        setToolTip(0, tool ? tool->detail : group.detail);
    }

    void number(int slot)
    {
        const auto key = slot ? QString::number(slot) : QString();
        setText(1, key);
        setData(0, Qt::AccessibleDescriptionRole, (slot ? "Preview with " + key + " · " : QString()) + toolTip(0));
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
        rows->setHeaderLabels({"Choice", "Preview key"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        rows->header()->setSectionResizeMode(1, QHeaderView::ResizeToContents);
        rows->setHeaderHidden(true);
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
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
        connect(query, &QLineEdit::textChanged, this, [this] {
            blurredRange.reset();
            filter();
        });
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
            if (!row->tool && !row->group.open) return enter(&row->group);
            const auto run = row->tool ? row->tool->choose : row->group.open;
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
        if (object == query && event->type() == QEvent::FocusOut)
            blurredRange = SearchFilter::QueryRange::capture(query);
        if (object == query && event->type() == QEvent::FocusIn) blurredRange.reset();
        if (activation.filter(object, event)) return true;
        if (object == rows && !activation.composing() &&
            previewDigit(event, rows, activation, section, [this](int slot) { return numbered[slot]; })) return true;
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

    // This picker owns a fixed set of rows. Only visibility changes, so
    // retain the exact items, not a filtered position or a display label.
    struct Origin {
        QString text;
        SearchFilter::QueryRange range;
        Choice *selected;
        QTreeWidgetItem *top;
        TreePlace place;
        QWidget *focus;
    };

    void enter(const ToolGroup *group)
    {
        activation.cancel();
        if (group) {
            origin = Origin{query->text(), blurredRange ? *blurredRange : SearchFilter::QueryRange::capture(query),
                            current(), rows->itemAt(1, 0), TreePlace::capture(rows), focusWidget()};
        }
        inside = group;
        back->setVisible(inside);
        rows->setAccessibleName(inside ? inside->name : "All tools");
        query->setPlaceholderText("Search " + rows->accessibleName().toLower());
        query->setAccessibleName(query->placeholderText());
        const bool returning = !inside && origin.has_value();
        blurredRange.reset();
        {
            const QSignalBlocker block(query);
            query->resetQuery();
            if (returning) query->setText(origin->text);
        }
        filter(returning ? origin->selected : nullptr);
        if (returning) {
            if (origin->focus == rows) rows->setFocus();
            else if (origin->focus == proceed) proceed->setFocus();
            else query->setFocus();
            origin->range.restore(query);
            if (origin->top) origin->place.restore(rows, rows->indexFromItem(origin->top));
            origin.reset();
        } else if (compact) rows->setFocus();
        else query->setFocus();
        // Qt retires the old accessible cells as it lays out the new
        // group. Announce the final cell without scheduling a focus move.
        if (rows->hasFocus() && QAccessible::isActive())
            QTimer::singleShot(0, this, [this, visit = revision] {
                if (visit == revision) announceListSelection(rows);
            });
    }

    void filter(Choice *restore = nullptr)
    {
        const auto text = query->text().simplified();
        const auto terms = text.split(' ', Qt::SkipEmptyParts);
        const QSignalBlocker blocked(rows);
        Choice *exact = nullptr;
        numbered.fill(nullptr);
        size_t count = 0;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = static_cast<Choice *>(rows->topLevelItem(i));
            bool show = inside ? &row->group == inside && row->tool : !row->tool || !terms.isEmpty();
            for (const auto &term : terms)
                if (!row->search.contains(term, Qt::CaseInsensitive)) { show = false; break; }
            row->setHidden(!show);
            if (show) {
                // A description can mention a different tool. Prefer its
                // actual name without moving any numbered targets.
                if (!exact && !text.isEmpty()) {
                    QStringView name(row->tool ? row->tool->name : row->group.name);
                    if (name.endsWith(u'…') && !text.endsWith(u'…')) name.chop(1);
                    if (!name.compare(text, Qt::CaseInsensitive)) exact = row;
                }
                const bool numberedRow = count < numbered.size();
                if (numberedRow) numbered[count++] = row;
                row->number(numberedRow ? int(count) : 0);
            }
        }
        rows->publishOrder();
        auto *selected = restore ? restore : exact ? exact : numbered.front();
        rows->setCurrentItem(selected, 0, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
        if (selected) rows->scrollToItem(selected);
        describe();
    }

    Choice *current() const
    {
        auto *row = static_cast<Choice *>(rows->currentItem());
        return row && row->isSelected() && !row->isHidden() ? row : nullptr;
    }

    void describe()
    {
        ++revision;
        activation.cancel();
        section->setText(rows->accessibleName() + " · 1–9 preview in list");
        const auto *row = current();
        proceed->setEnabled(row);
        proceed->setText(row && row->tool ? (staged ? QString("Use here") : row->tool->action) : "Choose…");
        detail->setText(!row ? (rows->currentItem() ? "Select a tool to continue." : "No matching tools. Try another search.") :
                        row->tool ? row->tool->detail : row->group.detail);
    }

    const QList<ToolGroup> groups;
    const bool compact, staged;
    const ToolGroup *inside = nullptr;
    std::array<Choice *, 9> numbered{};
    quint64 revision = 0;
    std::optional<Origin> origin;
    std::optional<SearchFilter::QueryRange> blurredRange;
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
    ToolGroup group{"Terminal", "Start a new Host shell or review a program and its arguments. No existing input is copied.", {}};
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

ToolChoice programTool(const QString &project, std::function<void()> choose)
{
    const auto where = project.isEmpty() ? QString("the folder") : "the root of project " + project;
    return {"Run program…", "Choose a Host executable. Review " + where + " and literal arguments before opening a terminal.",
            "Choose program…", std::move(choose)};
}

ToolGroup agentTool(std::function<void()> choose)
{
    return {"Start agent…", "Check local agent commands. Review the program and arguments before opening a terminal. No automatic sign-in or session resume.",
            {}, std::move(choose)};
}

void chooseTool(QWidget *window, const QString &title, const QString &destination, QList<ToolGroup> groups,
                const QJsonObject &keys, QDialog *stage)
{
    new ToolPicker(window, title, destination, std::move(groups), keys, stage);
}
