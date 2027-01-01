#include "cold_layout.h"
#include "colors.h"
#include "list_activation.h"

#include <QComboBox>
#include <QJsonArray>
#include <QLabel>
#include <QVBoxLayout>

namespace {
QJsonObject exact(const QHash<QString, QJsonObject> &index, const QJsonObject &target)
{
    const auto fact = index.value(target["pane"].toString());
    return fact["target"] == target ? fact : QJsonObject{};
}
}

SavedObservations::SavedObservations(const QJsonObject &checkpoint)
    : dividers(checkpoint["recoveryFocus"].toObject()["dividers"].toObject())
{
    auto index = [](const QJsonArray &records, auto &rows) {
        for (const auto &value : records) {
            const auto row = value.toObject();
            rows.insert(row["target"].toObject()["pane"].toString(), row);
        }
    };
    index(checkpoint["later"].toArray(), decisions);
    index(checkpoint["observedExits"].toArray(), exits);
    index(checkpoint["observedLosses"].toArray(), losses);
}

QJsonObject SavedObservations::tabView(QJsonObject tab) const
{
    if (!dividers.isEmpty() && dividers["tab"] == tab["id"] && dividers["revision"] == tab["revision"])
        tab["savedDividers"] = dividers["pairs"];
    return tab;
}

QJsonObject SavedObservations::decision(const QJsonObject &target) const { return exact(decisions, target); }
QJsonObject SavedObservations::exit(const QJsonObject &target) const { return exact(exits, target); }
QJsonObject SavedObservations::loss(const QJsonObject &target) const { return exact(losses, target); }

bool SavedObservations::settled(const QJsonObject &tab, const QJsonObject &target) const
{
    if (tab.contains("end")) return true;
    const auto effect = decision(target).value("effect");
    if (effect == "ended" || effect.toObject().contains("removed")) return true;
    // A known signal result can coexist with independent exit evidence.
    // A missing receipt or unknown dispatch still needs review.
    if (!effect.isUndefined()) {
        const auto signal = effect.toObject()["signal"].toString();
        if (signal != "requested" && signal != "exited" && signal != "blocked") return false;
    }
    const auto observed = exit(target);
    return observed["code"].toInt(-1) >= 0 && observed["drained"].toBool();
}

bool SavedObservations::interrupted(const QJsonObject &layout) const
{
    for (const auto &value : layout["tabs"].toArray()) {
        const auto tab = value.toObject();
        if (!settled(tab, tab["root"].toObject())) return true;
        for (const auto &branch : tab["splits"].toArray())
            if (!settled(tab, branch.toObject()["target"].toObject())) return true;
    }
    return false;
}

namespace {
QString state(const SavedObservations &facts, const QJsonObject &tab, const QJsonObject &target)
{
    const auto effect = facts.decision(target).value("effect");
    if (tab.contains("end") || effect == "ended") return "End recorded";
    if (effect.toObject().contains("removed")) return "Removed";
    const bool stop = effect.toObject().contains("signal");
    if (stop && !facts.settled(tab, target)) return "Stop · Check receipt";
    if (!stop && !effect.isUndefined()) return "Request unresolved";
    const auto observed = facts.exit(target);
    if (!observed.isEmpty()) {
        const auto code = observed["code"].toInteger();
        return (stop ? QString("Stop · ") : QString()) +
            (code < 0 ? QString("Signal %1").arg(-code) : QString("Leader exit %1").arg(code)) +
            (observed["drained"].toBool() ? " · Drained" : " · Output unknown");
    }
    return facts.loss(target).isEmpty() ? "Process unknown" : "Owner unavailable";
}

// The current saved tab alone has widgets. A very deep split or a narrow
// window uses a scrollable list rather than overlapping or dropping panes.
class Cards final : public QWidget {
public:
    Cards(QWidget *parent, const QJsonObject &checkpoint, SavedCells cells, std::function<void(QJsonObject)> inspect)
        : QWidget(parent), facts(checkpoint), cells(cells), inspect(std::move(inspect)), activation(window())
    {
        setObjectName("coldCards");
        setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Fixed);
        deskStyle(this, R"(
            QPushButton { border: 1px solid palette(mid); background: palette(base); padding: 7px; }
            QPushButton[savedFocus="true"] { color: palette(link); border-color: palette(link); }
            QPushButton:focus, QPushButton:hover { border: 2px solid palette(bright-text); }
        )");
    }

    void showTab(const QJsonObject &tab, const QJsonObject &focus)
    {
        activation.cancel();
        for (auto *button : std::as_const(buttons)) {
            button->hide();
            button->deleteLater();
        }
        buttons.clear();
        setVisible(!tab.isEmpty());
        if (tab.isEmpty()) return;
        const auto regions = cells(facts.tabView(tab));
        const auto add = [&](const QJsonObject &target, const QString &position) {
            const auto id = target["pane"].toString();
            const auto label = (target == focus ? "Saved focus · " : QString()) + position + " · " + id.left(8);
            const auto status = state(facts, tab, target);
            auto *button = new QPushButton(label + "\n" + status, this);
            button->setObjectName("coldPane");
            button->setProperty("pane", id);
            button->setProperty("savedFocus", target == focus);
            button->setAccessibleName(label + " · " + status);
            button->setAccessibleDescription("Inspect saved pane " + id + " · Read only");
            button->setToolTip(button->accessibleDescription());
            button->setAutoDefault(false);
            activation.bind(button, [this, target] { inspect(target); });
            buttons.append(button);
            bounds.append(regions.value(id));
            button->show();
        };
        bounds.clear();
        add(tab["root"].toObject(), "Root");
        for (const auto &value : tab["splits"].toArray()) {
            const auto branch = value.toObject();
            add(branch["target"].toObject(), branch["side"].toString());
        }
        arrange();
    }

private:
    void resizeEvent(QResizeEvent *) override { arrange(); }
    void hideEvent(QHideEvent *) override { activation.cancel(); }

    void arrange()
    {
        if (buttons.isEmpty()) return;
        activation.cancel();
        const int row = buttons.first()->sizeHint().height() + 6;
        const int height = buttons.size() == 1 ? row : 3 * row;
        // Keep narrow targets readable even if this particular ID and
        // status happen to be short. All cards must fit the same projection.
        const int minimum = 13 * fontMetrics().height();
        bool stack = false;
        for (int i = 0; i < buttons.size(); ++i) {
            const auto r = bounds[i];
            if (r.width() * width() < qMax(minimum, buttons[i]->sizeHint().width() + 6) || r.height() * height < row) {
                stack = true;
                break;
            }
        }
        setFixedHeight(stack ? buttons.size() * row : height);
        for (int i = 0; i < buttons.size(); ++i) {
            const auto r = bounds[i];
            const auto cell = stack ? QRect(0, i * row, width(), row) :
                QRectF(r.x() * width(), r.y() * height, r.width() * width(), r.height() * height).toRect();
            buttons[i]->setGeometry(cell.adjusted(3, 3, -3, -3));
        }
    }

    const SavedObservations facts;
    SavedCells cells;
    std::function<void(QJsonObject)> inspect;
    ButtonActivation activation;
    QList<QPushButton *> buttons;
    QList<QRectF> bounds;
};
}

QWidget *coldLayout(QWidget *parent, const QJsonObject &checkpoint, SavedCells cells,
                    std::function<void(QJsonObject)> inspect)
{
    auto *panel = new QWidget(parent);
    panel->setObjectName("coldLayout");
    auto *box = new QVBoxLayout(panel);
    box->setContentsMargins(0, 0, 0, 12);
    auto *hint = new QLabel;
    hint->setWordWrap(true);
    hint->setObjectName("coldHint");
    hint->setAlignment(Qt::AlignCenter);
    box->addWidget(hint);
    auto *tabs = new QComboBox;
    tabs->setObjectName("coldTabs");
    tabs->setAccessibleName("Saved spaces and tabs · Read only");
    tabs->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Fixed);
    box->addWidget(tabs);
    auto *cards = new Cards(panel, checkpoint, cells, std::move(inspect));
    box->addWidget(cards);
    const auto layout = checkpoint["layout"].toObject();
    const auto focus = checkpoint["recoveryFocus"].toObject();
    const auto target = focus["target"].toObject();
    const auto home = layout["space"].toString();
    QHash<QString, QList<QJsonObject>> groups;
    for (const auto &value : layout["tabs"].toArray()) {
        const auto tab = value.toObject();
        groups[tab["space"].toString(home)].append(tab);
    }
    int first = -1, marked = -1;
    const auto add = [&](const QString &space, const QString &name) {
        const auto entries = groups.constFind(space);
        if (entries == groups.cend()) {
            tabs->addItem(name + " · Empty at save time");
            return;
        }
        for (const auto &tab : *entries) {
            if (first < 0) first = tabs->count();
            if (!target.isEmpty()) {
                if (tab["root"] == target) marked = tabs->count();
                for (const auto &branch : tab["splits"].toArray())
                    if (branch.toObject()["target"] == target) marked = tabs->count();
            }
            const QString state = tab.contains("end") ? "Ended" : tab["hold"].isObject() ? "Parked" : "Open";
            tabs->addItem(name + " · Tab " + tab["id"].toString().left(8) + " · " + state + " at save time", tab);
        }
    };
    add(home, "Home");
    for (const auto &value : layout["spaces"].toArray()) {
        const auto space = value.toObject();
        add(space["id"].toString(), space["name"].toString());
    }
    tabs->setPlaceholderText("Choose a saved space or tab");
    tabs->setCurrentIndex(focus.isEmpty() ? qMax(0, first) : marked);
    auto render = [tabs, cards, hint, target] {
        const auto tab = tabs->currentData().toJsonObject();
        hint->setText(tabs->currentIndex() < 0 ? "Saved focus is outside this layout. No substitute selected." :
                      tab.isEmpty() ? "Saved layout · No panes in this space at save time" :
                      "Saved layout · Select a pane to inspect it without starting work");
        cards->showTab(tab, target);
    };
    QObject::connect(tabs, &QComboBox::currentIndexChanged, panel, render);
    render();
    return panel;
}
