#include "tab_display.h"
#include "colors.h"
#include "draft_request.h"
#include "profile.h"
#include "space_status.h"
#include "tab_button.h"

#include <QComboBox>
#include <QDialog>
#include <QFormLayout>
#include <QJsonArray>
#include <QLabel>
#include <QListWidget>
#include <QPainter>
#include <QPushButton>
#include <QScreen>
#include <QScrollArea>
#include <QSpinBox>
#include <QVBoxLayout>
#include <initializer_list>
#include <utility>

namespace {
using Staged = std::function<void(const QByteArray &)>;

bool verticalEdge(const QString &edge)
{
    return edge == "left" || edge == "right";
}

// A diagram, not workspace widgets: no live titles, focus changes or tab actions.
class TabSample final : public QWidget {
public:
    TabSample()
    {
        setObjectName("tabDisplaySample");
        setMinimumSize(224, 130);
        setAccessibleName("Example workspace with two tabs");
    }

    void display(const QJsonObject &settings)
    {
        shown = settings;
        const auto mode = shown["tab_labels"].toString();
        const bool detailed = shown["tabs"] == "detailed_maps";
        for (int i = 0; i < 2; ++i) {
            names[i] = mode == "position" ? QString::number(i + 1) :
                       programLabel(i ? u"user@host:~" : u"⠋ Build", mode == "smart");
            addresses[i] = mode == "full" || mode == "smart" ? (i ? " · 91eab5" : " · a123bc") : "";
            labels[i] = names[i] + addresses[i];
            if (detailed)
                labels[i] += i ? " · 1 pane" : " · 2 panes";
        }
        const auto edge = shown["tab_edge"].toString();
        const auto what = mode == "maps" ? QString("Maps only · two panes, one pane") : labels[0] + ", " + labels[1];
        setAccessibleDescription("Tabs at the " + edge + ": " + what);
        setToolTip(accessibleDescription());
        update();
    }

private:
    void paintEvent(QPaintEvent *) override
    {
        if (shown.isEmpty())
            return;
        QPainter p(this);
        const auto colors = palette();
        p.setRenderHint(QPainter::Antialiasing);
        p.fillRect(rect(), colors.base());
        const auto edge = shown["tab_edge"].toString();
        const bool vertical = verticalEdge(edge);
        const auto visibility = shown["tab_visibility"].toString();
        const auto title = visibility == "hidden" ? "Preview · After F6" : visibility == "hover" ?
                           "Preview · On hover" : "Preview · Two tabs";
        p.setPen(colors.windowText().color());
        const int header = fontMetrics().height() + 12;
        p.drawText(QRect(10, 0, width() - 20, header), Qt::AlignVCenter, title);

        auto label = font();
        label.setPixelSize(12 * shown["tab_text"].toInt() / 100);
        p.setFont(label);
        const auto metrics = p.fontMetrics();
        const bool detailed = shown["tabs"] == "detailed_maps";
        const bool mapsOnly = shown["tab_labels"] == "maps";
        const int map = detailed ? 24 : 16;
        const int row = (mapsOnly ? map : qMax(map, metrics.height())) + 8;
        const auto area = rect().adjusted(8, header, -8, -8);
        const int side = qMin(shown["tab_width"].toInt(), area.width() - 54);
        auto pane = area;
        if (edge == "left")
            pane.adjust(side + 6, 0, 0, 0);
        else if (edge == "right")
            pane.adjust(0, 0, -side - 6, 0);
        else if (edge == "top")
            pane.adjust(0, row + 6, 0, 0);
        else
            pane.adjust(0, 0, 0, -row - 6);
        p.fillRect(pane, colors.window());
        p.fillRect(pane.center().x(), pane.y(), 2, pane.height(), colors.mid());
        int x = edge == "right" ? area.right() - side + 1 : area.left();
        int y = edge == "bottom" ? area.bottom() - row + 1 : area.top();
        for (int i = 0; i < 2; ++i) {
            const auto &text = labels[i];
            const int half = (area.width() - 4) / 2;
            const int textWidth = mapsOnly ? 0 : metrics.horizontalAdvance(text);
            const int natural = textWidth + map + 24;
            const int span = vertical ? side : shown["tab_fill"] == "even" ? half : qMin(half, natural);
            const QRect tab(x, y, span, row);
            p.setBrush(i ? colors.button() : colors.alternateBase());
            p.setPen((i ? colors.mid() : colors.brightText()).color());
            p.drawRoundedRect(tab, 5, 5);
            const QRect icon(mapsOnly ? x + (span - map) / 2 : x + 6, y + (row - map) / 2 + 2, map, map - 4);
            p.fillRect(icon, i ? colors.mid() : colors.brightText());
            if (!i)
                p.fillRect(icon.center().x(), icon.y(), 2, icon.height(), colors.base());
            if (!mapsOnly) {
                p.setPen((i ? colors.buttonText() : colors.link()).color());
                const auto bounds = tab.adjusted(map + 12, 0, -4, 0);
                const auto label = !addresses[i].isEmpty() && textWidth > bounds.width() ?
                    shortTabLabel(metrics, names[i], addresses[i], bounds.width() - metrics.horizontalAdvance(addresses[i])) : text;
                p.drawText(bounds, Qt::AlignVCenter, metrics.elidedText(label, Qt::ElideRight, bounds.width()));
            }
            if (vertical)
                y += row + 4;
            else
                x += span + 4;
        }
    }

    QJsonObject shown;
    QString names[2], addresses[2], labels[2];
};

QComboBox *choice(const QString &name, std::initializer_list<std::pair<QString, QString>> choices)
{
    auto *box = new QComboBox;
    box->setObjectName(name);
    for (const auto &[label, value] : choices)
        box->addItem(label, value);
    return box;
}

QSpinBox *number(const QString &name, int low, int high, int value, const QString &unit)
{
    auto *box = new QSpinBox;
    box->setObjectName(name);
    box->setRange(low, high);
    box->setButtonSymbols(QAbstractSpinBox::PlusMinus);
    box->setValue(value);
    box->setSuffix(unit);
    return box;
}

class TabDisplay final : public QDialog {
public:
    TabDisplay(QWidget *parent, const QByteArray &draft, Staged staged)
        : QDialog(parent), draft(draft), staged(std::move(staged))
    {
        setWindowTitle("Workspace tabs, Spaces and Agents");
        setObjectName("tabDisplayEditor");
        setAttribute(Qt::WA_WindowPropagation);
        setAttribute(Qt::WA_DeleteOnClose);
        resize(490, qMin(760, screen()->availableGeometry().height() - 80));
        deskStyle(this, R"(
            QSpinBox, QComboBox { background: palette(base); border: 1px solid palette(mid); padding: 5px; }
            QSpinBox:focus, QComboBox:focus { border-color: palette(bright-text); }
            QSpinBox:disabled, QComboBox:disabled { color: palette(shadow); }
            QPushButton#stageTabDisplay:enabled { background: palette(alternate-base); color: palette(link); }
        )");
        auto *layout = new QVBoxLayout(this);
        auto *scroll = new QScrollArea;
        scroll->setFrameShape(QFrame::NoFrame);
        scroll->setWidgetResizable(true);
        scroll->setWidget(body);
        layout->addWidget(scroll, 1);
        auto *content = new QVBoxLayout(body);
        content->addWidget(sample);
        auto *help = new QLabel("F6 reveals the tabs. Smart removes common spinners and shows Terminal for "
                                "shell or path titles. Maps only hides strip text. More tabs keeps the original text.");
        help->setWordWrap(true);
        content->addWidget(help);
        auto *form = new QFormLayout;
        form->setRowWrapPolicy(QFormLayout::WrapLongRows);
        form->setFieldGrowthPolicy(QFormLayout::AllNonFixedFieldsGrow);
        form->addRow("&Position", edge);
        form->addRow("&Visibility", visibility);
        form->addRow("Tab &labels", labels);
        form->addRow("Horizontal &fill", fill);
        form->addRow("&Side strip width", width);
        form->addRow("Tab &text size", text);
        form->addRow("Pane &maps", maps);
        form->addRow("Spaces &rail", spaces);
        form->addRow("&Agents view", agents);
        form->addRow("Tab strip &wheel", wheel);
        content->addLayout(form);

        auto *priority = new QLabel("&Optional status · Counts are for this space. Park reviews shows due holds out of those with deadlines. "
                                    "View and pane position follow the active tab. Press Space to toggle. "
                                    "Lower items move to overflow first. The machine, warnings and pending "
                                    "actions stay visible even when tabs are hidden.");
        priority->setWordWrap(true);
        priority->setBuddy(order);
        content->addWidget(priority);
        auto *indicators = new QHBoxLayout;
        order->setObjectName("statusOrder");
        order->setAccessibleName("Optional status, highest priority first");
        indicators->addWidget(order, 1);
        auto *controls = new QVBoxLayout;
        auto *moves = new QHBoxLayout;
        up->setObjectName("statusUp");
        down->setObjectName("statusDown");
        for (auto *button : {up, down}) {
            button->setAutoDefault(false);
            moves->addWidget(button);
        }
        controls->addLayout(moves);
        controls->addWidget(new QLabel("Narrow preview"));
        preview->setObjectName("tabStatusPreview");
        preview->setFixedWidth(160);
        preview->setCounts(SpaceStatus::Counts{2, 3, 1, 1, 1});
        preview->setView({"Zoomed", 2, 2});
        controls->addWidget(preview);
        off->setObjectName("tabStatusOff");
        controls->addWidget(off);
        controls->addStretch();
        indicators->addLayout(controls);
        content->addLayout(indicators);

        auto *restore = new QPushButton("Restore defaults");
        restore->setObjectName("restoreTabDisplay");
        restore->setAutoDefault(false);
        content->addWidget(restore, 0, Qt::AlignLeft);
        content->addStretch();
        status->setObjectName("tabDisplayStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        layout->addWidget(status);
        auto *footer = new QHBoxLayout;
        footer->addStretch();
        auto *cancel = new QPushButton("Cancel");
        cancel->setObjectName("cancelTabDisplay");
        cancel->setAutoDefault(false);
        footer->addWidget(cancel);
        stage->setObjectName("stageTabDisplay");
        stage->setAutoDefault(false);
        footer->addWidget(stage);
        layout->addLayout(footer);
        for (auto *box : {edge, visibility, labels, fill, maps, wheel, agents, spaces})
            connect(box, &QComboBox::currentIndexChanged, this, &TabDisplay::changed);
        for (auto *box : {width, text})
            connect(box, &QSpinBox::valueChanged, this, &TabDisplay::changed);
        connect(order, &QListWidget::itemChanged, this, &TabDisplay::changed);
        connect(order, &QListWidget::currentRowChanged, this, [this](int row) {
            up->setEnabled(row > 0);
            down->setEnabled(row >= 0 && row + 1 < order->count());
        });
        connect(up, &QPushButton::clicked, this, [this] { moveIndicator(-1); });
        connect(down, &QPushButton::clicked, this, [this] { moveIndicator(1); });
        connect(restore, &QPushButton::clicked, this, [this] { load(defaults); });
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(stage, &QPushButton::clicked, this, [this] { request(true); });
        request(false);
    }

private:
    void moveIndicator(int step)
    {
        const int row = order->currentRow();
        order->insertItem(row + step, order->takeItem(row));
        order->setCurrentRow(row + step);
        changed();
    }

    void loadOrder(const QJsonArray &selected)
    {
        order->clear();
        auto add = [this](const QString &key, const QString &label) {
            auto *item = new QListWidgetItem(label, order);
            item->setData(Qt::UserRole, key);
            item->setCheckState(Qt::Unchecked);
        };
        add("tabs", "Open tabs");
        add("panes", "Open panes");
        add("parked", "Parked tabs");
        add("reviews", "Park reviews");
        add("view", "View mode");
        add("position", "Pane position");
        add("clock", "Local clock");
        int next = 0;
        for (const auto &key : selected) {
            for (int row = next; row < order->count(); ++row) {
                if (order->item(row)->data(Qt::UserRole).toString() != key.toString())
                    continue;
                auto *item = order->takeItem(row);
                item->setCheckState(Qt::Checked);
                order->insertItem(next++, item);
                break;
            }
        }
        order->setFixedHeight(order->sizeHintForRow(0) * order->count() + 2 * order->frameWidth());
        order->setCurrentRow(0);
    }

    QJsonObject settings() const
    {
        QJsonArray selected;
        for (int row = 0; row < order->count(); ++row) {
            const auto *item = order->item(row);
            if (item->checkState() == Qt::Checked)
                selected.append(item->data(Qt::UserRole).toString());
        }
        return {{"tab_edge", edge->currentData().toString()}, {"tab_visibility", visibility->currentData().toString()},
                {"tab_labels", labels->currentData().toString()}, {"status_order", selected},
                {"tab_fill", fill->currentData().toString()}, {"tab_width", width->value()}, {"tab_text", text->value()},
                {"tabs", maps->currentData().toString()}, {"tab_wheel", wheel->currentData().toString()},
                {"agents", agents->currentData().toString()}, {"sort", spaces->currentData().toString()}};
    }

    void load(const QJsonObject &value)
    {
        loading = true;
        edge->setCurrentIndex(edge->findData(value["tab_edge"].toString()));
        visibility->setCurrentIndex(visibility->findData(value["tab_visibility"].toString()));
        labels->setCurrentIndex(labels->findData(value["tab_labels"].toString()));
        loadOrder(value["status_order"].toArray());
        fill->setCurrentIndex(fill->findData(value["tab_fill"].toString()));
        width->setValue(value["tab_width"].toInt());
        text->setValue(value["tab_text"].toInt());
        maps->setCurrentIndex(maps->findData(value["tabs"].toString()));
        agents->setCurrentIndex(agents->findData(value["agents"].toString()));
        spaces->setCurrentIndex(spaces->findData(value["sort"].toString()));
        wheel->setCurrentIndex(wheel->findData(value["tab_wheel"].toString()));
        loading = false;
        changed();
    }

    void changed()
    {
        if (loading || !body->isEnabled())
            return;
        const auto value = settings();
        sample->display(value);
        const auto selected = value["status_order"].toArray();
        preview->setOrder(selected);
        off->setVisible(selected.isEmpty());
        const bool vertical = verticalEdge(value["tab_edge"].toString());
        width->setEnabled(vertical);
        fill->setEnabled(!vertical);
        stage->setEnabled(value != original);
        status->setText("Preview only. Review changes in the draft, then apply in Settings to update the workspace.");
    }

    void request(bool review)
    {
        body->setEnabled(false);
        stage->setEnabled(false);
        status->setText("Checking the profile draft locally…");
        QStringList args{"tab-display"};
        if (review) {
            const auto value = settings();
            for (auto it = value.begin(); it != value.end(); ++it) {
                if (it.value() == original.value(it.key()))
                    continue;
                const auto field = it.value().toVariant();
                args << it.key() + '=' + (it.key() == "status_order" ? field.toStringList().join(',') : field.toString());
            }
        }
        requestDraft(this, args, draft, [this, review](const QJsonObject &data, const QString &error) {
            auto value = data["navigation"].toObject();
            // Compare effective choices, but never write an absent default just because it was displayed.
            for (auto key : {"tab_edge", "tab_visibility", "tab_labels", "tab_fill", "tab_width", "tab_text",
                             "tab_wheel", "status_order"})
                if (!value.contains(key) || value.value(key).isNull())
                    value.insert(key, defaults.value(key));
            const auto source = data["source"].toString().toUtf8();
            if (!review && error.isEmpty())
                load(value);
            if (!error.isEmpty() || !data["source"].isString() || source.size() > ProfileDraft::maxBytes ||
                (review ? source.isEmpty() || source == draft : source != draft) || value != settings()) {
                body->setEnabled(review);
                stage->setEnabled(review);
                status->setText(error.isEmpty() ? "No matching tab settings response. Draft unchanged." : error);
                return;
            }
            if (review) {
                accept();
                staged(source);
                return;
            }
            original = value;
            body->setEnabled(true);
            changed();
            edge->setFocus();
        });
    }

    QByteArray draft;
    Staged staged;
    QWidget *body = new QWidget;
    TabSample *sample = new TabSample;
    QComboBox *edge = choice("tabEdge", {{"Top", "top"}, {"Bottom", "bottom"}, {"Left", "left"}, {"Right", "right"}});
    QComboBox *visibility = choice("tabVisibility", {{"Always", "always"}, {"Two or more tabs", "multiple"},
                                                    {"On hover", "hover"}, {"Hidden until F6", "hidden"}});
    QComboBox *labels = choice("tabLabels", {{"Name and ID", "full"}, {"Name without ID", "name"},
                                             {"Position only", "position"}, {"Smart name and ID", "smart"}, {"Maps only", "maps"}});
    QComboBox *fill = choice("tabFill", {{"Fit to labels", "natural"}, {"Fill evenly", "even"}});
    QSpinBox *width = number("tabWidth", 140, 400, 210, " px");
    QSpinBox *text = number("tabText", 75, 150, 100, "%");
    QComboBox *maps = choice("tabMaps", {{"Mini maps", "mini_maps"}, {"Detailed maps", "detailed_maps"}});
    QComboBox *spaces = choice("spaceOrder", {{"Layout order", "manual"}, {"By name", "name"},
                                               {"Recently visited in this window", "recent"}});
    QComboBox *agents = choice("agentView", {{"Nested sub-agents", "nested_sub_agents"}, {"Inbox", "inbox"}});
    QComboBox *wheel = choice("tabWheel", {{"Standard", "standard"}, {"Deliberate", "deliberate"},
                                          {"Fast", "fast"}, {"Off", "off"}});
    QListWidget *order = new QListWidget;
    QPushButton *up = new QPushButton("Move &up");
    QPushButton *down = new QPushButton("Move &down");
    SpaceStatus *preview = new SpaceStatus;
    QLabel *off = new QLabel("Optional status off");
    const QJsonObject defaults = settings();
    QJsonObject original;
    bool loading = false;
    QLabel *status = new QLabel;
    QPushButton *stage = new QPushButton("Review changes");
};
} // namespace

void editTabDisplay(QWidget *parent, const QByteArray &draft, Staged staged)
{
    (new TabDisplay(parent, draft, std::move(staged)))->open();
}
