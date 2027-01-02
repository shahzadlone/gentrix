#pragma once

#include "search.h"
#include "visible_message.h"
#include <QComboBox>
#include <QHash>
#include <QJsonArray>
#include <QJsonObject>
#include <QSignalBlocker>
#include <utility>

// A private read is scoped by tab ID, never by the row, purpose or text
// query. A refresh can invalidate a pin but cannot silently widen it.
class ScanTabs final : public QComboBox {
public:
    ScanTabs()
    {
        setAccessibleName("Tab to scan, including all its panes");
        setSizeAdjustPolicy(AdjustToMinimumContentsLengthWithIcon);
        setToolTip("Choose one tab by ID and first pane purpose. Select All tabs in scope to change space or state.");
    }

    void reset()
    {
        const QSignalBlocker block(this);
        clear();
        choices.clear();
    }

    void list(const QString &space, const QString &state, bool liveOnly = false)
    {
        const QSignalBlocker block(this);
        clear();
        addItem("All tabs in scope");
        int selected = pin.id.isEmpty() ? 0 : -1;
        for (const auto &tab : std::as_const(choices)) {
            if ((!space.isEmpty() && tab.scope.space != space) || (!state.isEmpty() && tab.state != state) ||
                (liveOnly && tab.state == "Ended")) continue;
            if (tab.scope.id == pin.id && tab.scope.space == pin.space && tab.scope.revision == pin.revision)
                selected = count();
            addItem(tab.label, tab.scope.id);
            setItemData(count() - 1, tab.scope.space, Qt::UserRole + 1);
            setItemData(count() - 1, tab.scope.revision, Qt::UserRole + 2);
        }
        setPlaceholderText(selected < 0 ? "Tab changed or unavailable · " + pin.id : QString());
        setCurrentIndex(selected);
    }

    void choose()
    {
        pin = {currentData().toString(), currentData(Qt::UserRole + 1).toString(), currentData(Qt::UserRole + 2).toString()};
    }

    SearchFilter::TabScope pin;

    void load(const QJsonObject &snapshot)
    {
        reset();
        QHash<QString, QString> names;
        for (const auto &v : snapshot["results"].toArray()) {
            const auto entry = v.toObject();
            const auto id = entry["tab"].toString();
            if (!names.contains(id)) names.insert(id, visibleMessage(entry["purpose"].toString("Terminal")));
        }
        const auto layout = snapshot["layout"].toObject();
        const auto home = layout["space"].toString();
        for (const auto &v : layout["tabs"].toArray()) {
            const auto tab = v.toObject();
            const auto id = tab["id"].toString();
            const int n = 1 + tab["splits"].toArray().size();
            const QString mode = tab.contains("end") ? "Ended" : tab["hold"].isObject() ? "Parked" : "Open";
            choices.append({{id, tab["space"].toString(home), tab["revision"].toString()}, mode,
                            "Tab " + id + " · " + mode + " · " + QString::number(n) + (n == 1 ? " pane · " : " panes · ") + names.value(id)});
        }
    }

private:
    struct Choice { SearchFilter::TabScope scope; QString state, label; };
    QList<Choice> choices;
};
