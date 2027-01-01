#pragma once

#include "projects.h"
#include "filtered_tree.h"
#include "announce.h"
#include "fetch.h"
#include "visible_choice.h"

#include <QHeaderView>
#include <QJsonArray>
#include <QInputMethodEvent>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QSignalBlocker>
#include <QSysInfo>
#include <QTreeWidget>
#include <QVBoxLayout>

// Each task occurs once. All projects and No project are filters, not
// catalog rows, so neither can become the destination of an Open shell.
class ProjectOriginals final : public QWidget {
public:
    ProjectOriginals(QDialog *layer, FilteredTree *catalog, QLabel *guide, ProjectVisit visit, const QJsonObject &instance,
                     std::function<void()> changed)
        : catalog(catalog), guide(guide), visit(std::move(visit)), instance(instance), changed(std::move(changed)), activation(layer, panes, go)
    {
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(0, 0, 0, 0);
        auto *filters = new QHBoxLayout;
        search->setObjectName("projectFilter");
        search->setAccessibleName("Find projects and their original panes");
        search->setPlaceholderText(filterHint);
        search->setToolTip("ID prefixes: task:  pane:  run:  tab:  space:  project:\nUse name: for names and paths that look like IDs.");
        search->setClearButtonEnabled(true);
        filters->addWidget(search, 1);
        branches->setObjectName("projectBranches");
        branches->setAutoDefault(false);
        branches->setEnabled(false);
        branches->setToolTip("Read local HEAD names in all saved projects, including hidden rows. No Git commands.");
        filters->addWidget(branches);
        activation.bind(branches, [this] { checkBranches(); });
        all->setObjectName("projectAll");
        unbound->setObjectName("projectUnbound");
        for (auto *button : {all, unbound}) {
            button->setCheckable(true);
            button->setAutoDefault(false);
            filters->addWidget(button);
        }
        box->addLayout(filters);
        catalog->setHeaderLabels({"Name", "Root", "Status", "Project ID", "Tabs", "Panes", "Branch at check"});
        catalog->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        catalog->header()->moveSection(4, 1);
        catalog->header()->moveSection(5, 2);
        catalog->header()->moveSection(6, 3);
        catalog->hideColumn(6);
        box->addWidget(catalog, 2);
        branchState->setObjectName("projectBranchState");
        branchState->setTextFormat(Qt::PlainText);
        branchState->setWordWrap(true);
        branchState->hide();
        box->addWidget(branchState);
        coverage->setObjectName("projectCoverage");
        coverage->setWordWrap(true);
        coverage->setTextFormat(Qt::PlainText);
        box->addWidget(coverage);
        panes->setObjectName("projectPanes");
        panes->setAccessibleName("Original terminal panes. Enter to visit the selected pane.");
        panes->setHeaderLabels({"Purpose / alias", "Project", "Space", "Tab", "Pane", "Layout"});
        panes->setRootIsDecorated(false);
        panes->setUniformRowHeights(true);
        panes->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        panes->header()->setStretchLastSection(false);
        panes->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        panes->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        box->addWidget(panes, 3);
        auto *bottom = new QHBoxLayout;
        diagram->setObjectName("projectMap");
        diagram->setFixedSize(144, 88);
        diagram->setAccessibleName("Position of this pane in its original tab");
        bottom->addWidget(diagram);
        detail->setReadOnly(true);
        detail->setObjectName("projectOriginal");
        detail->setAccessibleName("Original pane identity and location");
        detail->setTabChangesFocus(true);
        detail->setFixedHeight(106);
        bottom->addWidget(detail, 1);
        go->setObjectName("projectVisit");
        go->setAutoDefault(false);
        go->setEnabled(false);
        bottom->addWidget(go);
        box->addLayout(bottom);
        for (QWidget *control : QList<QWidget *>{search, catalog, panes, all, unbound, go, detail})
            control->installEventFilter(this);
        connect(all, &QPushButton::clicked, this, [this] { group({}); });
        connect(unbound, &QPushButton::clicked, this, [this] { group(None); });
        connect(search, &QLineEdit::textChanged, this, [this] {
            blurredRange.reset();
            this->visit.returning.reset();
            filter();
        });
        connect(catalog, &QTreeWidget::itemSelectionChanged, this, [this] {
            auto *row = this->catalog->currentItem();
            if (row && row->isSelected()) group(row->text(3));
            else if (loaded && !scope.isEmpty() && scope != None) group({});
        });
        connect(panes, &QTreeWidget::itemSelectionChanged, this, [this] {
            this->visit.returning.reset();
            preview();
        });
        connect(panes, &QTreeWidget::currentItemChanged, this, [this](QTreeWidgetItem *row) {
            this->visit.returning.reset();
            if (!row || !row->isSelected()) preview();
        });
        connect(panes, &QTreeWidget::itemDoubleClicked, this, [this](QTreeWidgetItem *row) {
            if (row == panes->currentItem() && row->isSelected()) go->click();
        });
        connect(panes->verticalScrollBar(), &QScrollBar::valueChanged, this, [this] { clearReveal(); });
        activation.bind(go, [this] {
            // Revealing the selection is not a new reading position. Keep
            // the previous one for this visit until the user scrolls again.
            auto top = revealedFrom ? *revealedFrom : TreePlace::capture(panes);
            if (!paneChoice.review(this->guide)) {
                revealedFrom = std::move(top);
                return;
            }
            const auto record = panes->currentItem()->data(0, Qt::UserRole).toJsonObject();
            const auto project = record["project"].toString(None);
            // A pane row contains mutable presentation fields. Keep only
            // the physical target, not the purpose or a stale inventory.
            if (top.key.isValid()) top.key = top.key.toJsonObject()["target"].toObject();
            this->visit.jump({current, search->text(), scope, project, record["root"].toString(),
                search->text().trimmed().isEmpty() || DestinationAddress::parse(search->text().trimmed()) ? QString() : names.value(project),
                blurredRange ? *blurredRange : SearchFilter::QueryRange::capture(search),
                TreePlace::capture(this->catalog), std::move(top)});
        });
    }

    void focusSearch() { search->setFocus(); }

    void restoreQuery()
    {
        if (!visit.returning) return;
        const QSignalBlocker block(search);
        search->setEnabled(true);
        search->setText(visit.returning->query);
        search->setFocus();
        visit.returning->range.restore(search);
    }

    bool clearQuery()
    {
        if (search->text().isEmpty()) return false;
        search->clear();
        search->setFocus();
        return true;
    }

    void reset()
    {
        activation.cancel();
        clearReveal();
        ++generation;
        if (initialized) visit.returning.reset();
        loaded = stale = false;
        forgetBranches();
        current = {};
        panes->clear();
        tabs.clear();
        go->setEnabled(false);
        detail->clear();
        diagram->clear();
        coverage->setText("Reading original panes…");
        for (auto *button : {all, unbound}) button->setEnabled(false);
        search->setEnabled(false);
    }

    void load(const QString &selected)
    {
        if (!selected.isEmpty()) {
            visit.returning.reset();
            scope = selected;
            search->clear();
        }
        read([this](const QJsonObject &data) {
            if (data.isEmpty()) {
                coverage->setText("Original pane inventory unavailable. Refresh to check the same desk again.");
                return;
            }
            populate(data, false);
        });
    }

    bool freeze()
    {
        if (!loaded) return false;
        activation.cancel();
        clearReveal();
        visit.returning.reset();
        stale = true;
        cancelCheck();
        branches->setEnabled(false);
        go->setEnabled(false);
        return true;
    }

    void read(std::function<void(const QJsonObject &)> done)
    {
        fetch(this, {"search", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
              [this, issued = generation, done = std::move(done)](const QJsonObject &data) {
            if (issued != generation) return;
            if (data["layout"].toObject()["instance"] != instance || !data["results"].isArray()) return done({});
            done(data);
        });
    }

    void populate(const QJsonObject &data, bool preserve)
    {
        // Capture at publication, not at dispatch: reading and filtering the
        // old snapshot while both lookups are in flight is intentional.
        const auto place = preserve ? TreePlace::capture(panes) : TreePlace{};
        const auto chosen = preserve ? current : visit.origin;
        const QSignalBlocker block(panes);
        if (preserve) {
            forgetBranches();
            panes->clear();
            tabs.clear();
        }
        for (const auto &value : data["layout"].toObject()["tabs"].toArray()) {
            const auto tab = value.toObject();
            tabs.insert(tab["id"].toString(), tab);
        }
        QTreeWidgetItem *selected = nullptr;
        for (const auto &v : data["results"].toArray()) {
            const auto r = v.toObject();
            const auto project = r["project"].toString(None);
            const auto root = r["root"].toString();
            const auto tab = r["tab"].toString();
            const auto pane = r["target"].toObject()["pane"].toString();
            const auto state = r["ended"].toBool() ? "Ended" : r["parked"].toBool() ? "Parked" : "Open";
            const auto name = project == None ? "No project" : root.isEmpty() ? "Root unavailable" : root == "/" ? root : root.section('/', -1);
            const auto *report = visit.names.report(r["target"].toObject());
            auto purpose = r["purpose"].toString("Terminal");
            if (report && !report->alias.isEmpty()) purpose += " · " + report->alias;
            auto *row = new QTreeWidgetItem(panes, {purpose, name, r["spaceName"].toString(),
                visit.names.tabs.value(tab, tab.left(10)), pane.left(10), state});
            row->setData(0, Qt::UserRole, r);
            if (r["task"] == chosen.task && r["target"] == chosen.target &&
                (!preserve || (r["space"] == chosen.space && tab == chosen.tab && tabs.value(tab).value("revision") == chosen.revision))) {
                if (!initialized && scope.isEmpty()) scope = project;
                selected = row;
            }
        }
        panes->setCurrentItem(selected);
        initialized = loaded = true;
        stale = false;
        branches->setEnabled(catalog->topLevelItemCount() > 0);
        search->setEnabled(true);
        if (visit.returning) return restoreOriginal(false);
        filter(preserve);
        place.restore(panes);
        if (preserve && !chosen.task.isEmpty() && current.task.isEmpty()) {
            const QString lost = "Previous pane changed, moved or disappeared. Select an original again.";
            detail->setPlainText(lost);
            announce(coverage, lost);
        }
    }

private:
    static inline const QString None = QStringLiteral("unbound");
    static inline const QString filterHint = QStringLiteral("Filter by folder, space, purpose, alias, tab name, state or ID");

    void restoreOriginal(bool checked)
    {
        const auto &point = *visit.returning;
        const QSignalBlocker block(panes);
        QTreeWidgetItem *selected = nullptr, *top = nullptr;
        for (int i = 0; i < panes->topLevelItemCount(); ++i) {
            auto *row = panes->topLevelItem(i);
            const auto r = row->data(0, Qt::UserRole).toJsonObject();
            if (r["target"] == point.panes.key.toJsonObject()) top = row;
            const auto &t = point.selected;
            if (r["target"] == t.target && r["task"] == t.task && r["space"] == t.space && r["tab"] == t.tab &&
                tabs.value(t.tab).value("revision") == t.revision && r["project"].toString(None) == point.project &&
                r["root"].toString() == point.root) selected = row;
        }
        const bool wait = selected && !checked && !point.branch.isEmpty();
        if (!point.branch.isEmpty() && point.branch != names.value(point.project)) selected = nullptr;
        scope = selected ? point.scope : QString();
        panes->setCurrentItem(selected);
        filter(true);
        point.catalog.restore(catalog);
        if (top && !top->isHidden()) point.panes.restore(panes, panes->indexFromItem(top));
        if (current.task.isEmpty()) {
            const QString why = wait ? "Choose Check branches to verify the previous match. No branch read yet." :
                "Previous pane or filter match changed. Select an original again.";
            detail->setPlainText(why);
            announce(coverage, why);
        }
        if (!wait) visit.returning.reset();
    }

    void cancelCheck()
    {
        delete std::exchange(check, nullptr);
    }

    void forgetBranches()
    {
        cancelCheck();
        names.clear();
        catalog->hideColumn(6);
        branchState->hide();
        branches->setEnabled(false);
        search->setPlaceholderText(filterHint);
    }

    void hideEvent(QHideEvent *event) override
    {
        cancelCheck();
        QWidget::hideEvent(event);
    }

    void checkBranches()
    {
        if (!loaded || stale || check) return;
        branches->setEnabled(false);
        branchState->setText(names.isEmpty() ? "Checking all saved roots…" : "Checking all saved roots · previous names still shown…");
        branchState->show();
        check = new QObject(this);
        fetch(check, {"projects", "--branches", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
              [this](const QJsonObject &data) {
            check->deleteLater();
            check = nullptr;
            branches->setEnabled(true);
            const auto top = TreePlace::capture(catalog), original = TreePlace::capture(panes);
            QHash<QString, QJsonObject> byId;
            for (const auto &v : data["projects"].toArray()) {
                const auto r = v.toObject();
                byId.insert(r["project"].toString(), r);
            }
            const int count = catalog->topLevelItemCount();
            bool valid = data["instance"] == instance && byId.size() == count && data["projects"].toArray().size() == count;
            for (int i = 0; valid && i < count; ++i) {
                const auto *row = catalog->topLevelItem(i);
                const auto r = byId.value(row->text(3));
                const auto state = r["state"].toString();
                valid = r["root"] == row->text(1) && (state == "named" ? !r["branch"].toString().isEmpty() :
                    state == "detached" || state == "plain" || state == "unavailable" || state == "unchecked");
            }
            names.clear();
            if (!valid) {
                catalog->hideColumn(6);
                for (int i = 0; i < count; ++i) catalog->topLevelItem(i)->setText(6, {});
                branchState->setText("Branch check unavailable or project list changed. Refresh Projects, then check again.");
            } else {
                int unchecked = 0, unavailable = 0;
                for (int i = 0; i < count; ++i) {
                    auto *row = catalog->topLevelItem(i);
                    const auto id = row->text(3);
                    const auto r = byId.value(id);
                    const auto state = r["state"].toString();
                    if (state == "named") {
                        names.insert(id, r["branch"].toString());
                        row->setText(6, names.value(id));
                    } else {
                        row->setText(6, "(" + state + ")");
                        unchecked += state == "unchecked";
                        unavailable += state == "unavailable";
                    }
                }
                catalog->showColumn(6);
                branchState->setText(QString("HEAD at check · %1 named · %2 unavailable · %3 unchecked · Refresh clears branch names")
                                     .arg(names.size()).arg(unavailable).arg(unchecked));
            }
            search->setPlaceholderText(names.isEmpty() ? filterHint : "Filter by branch, folder, space, purpose, alias, tab name, state or ID");
            // Never promote a newly visible match to the user's selection.
            if (valid && visit.returning) return restoreOriginal(true);
            filter(true);
            top.restore(catalog);
            original.restore(panes);
            announce(branchState, branchState->text());
        });
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object == panes && activation.filter(object, event)) return true;
        if (object == search && event->type() == QEvent::FocusOut)
            blurredRange = SearchFilter::QueryRange::capture(search);
        if (object == search && event->type() == QEvent::FocusIn) blurredRange.reset();
        if (object == search && event->type() == QEvent::InputMethod) {
            activation.cancel();
            composing = !static_cast<QInputMethodEvent *>(event)->preeditString().isEmpty();
        }
        if (object == search && event->type() == QEvent::FocusOut) composing = false;
        if (event->type() != QEvent::KeyPress) return false;
        const auto *key = static_cast<QKeyEvent *>(event);
        if (key->modifiers() != Qt::NoModifier) return false;
        if (key->key() == Qt::Key_Slash && object != search && search->isEnabled()) {
            search->setFocus();
            return true;
        }
        if (object == search && (key->key() == Qt::Key_Down || key->key() == Qt::Key_Return || key->key() == Qt::Key_Enter)) {
            if (!composing && !key->isAutoRepeat()) {
                if (!panes->currentItem()) {
                    for (int i = 0; i < panes->topLevelItemCount(); ++i) {
                        auto *row = panes->topLevelItem(i);
                        if (row->isHidden()) continue;
                        panes->setCurrentItem(row);
                        break;
                    }
                }
                if (panes->currentItem()) panes->setFocus();
            }
            return true;
        }
        return false;
    }

    void group(const QString &id)
    {
        visit.returning.reset();
        scope = id;
        if (loaded) filter();
    }

    void filter(bool preserve = false)
    {
        if (!loaded) return;
        auto text = search->text().trimmed();
        const auto address = DestinationAddress::parse(text);
        const bool namesOnly = text.startsWith("name:", Qt::CaseInsensitive);
        if (namesOnly) text = text.mid(5).trimmed();
        const auto words = address ? QStringList{} : text.simplified().split(' ', Qt::SkipEmptyParts);
        const auto matches = [&words](const QString &text) {
            for (const auto &term : words)
                if (!text.contains(term, Qt::CaseInsensitive)) return false;
            return true;
        };
        const QString host = "Local " + QSysInfo::machineHostName() + " ";
        QHash<QString, QSet<QString>> layouts;
        QHash<QString, int> counts;
        int total = 0;
        for (int i = 0; i < panes->topLevelItemCount(); ++i) {
            auto *row = panes->topLevelItem(i);
            const auto r = row->data(0, Qt::UserRole).toJsonObject();
            const auto id = r["project"].toString(None);
            bool keep = address ? address->matches(r) : words.isEmpty();
            if (!address && !keep) {
                const auto tab = r["tab"].toString();
                QStringList fields{row->text(0), row->text(1), row->text(2), visit.names.tabs.value(tab), row->text(5),
                                   r["root"].toString(), names.value(id)};
                if (!namesOnly) {
                    const auto target = r["target"].toObject();
                    fields << r["task"].toString() << tab << r["space"].toString() << target["pane"].toString()
                           << target["run"].toString() << id;
                }
                keep = matches(host + fields.join(' '));
            }
            row->setData(0, Qt::UserRole + 1, keep);
            if (!keep) continue;
            layouts[id].insert(r["tab"].toString());
            ++counts[id];
            ++total;
        }
        const QSignalBlocker guard(catalog);
        QTreeWidgetItem *chosen = nullptr;
        int groups = counts.value(None) > 0;
        for (int i = 0; i < catalog->topLevelItemCount(); ++i) {
            auto *row = catalog->topLevelItem(i);
            const auto id = row->text(3);
            row->setText(4, QString::number(layouts.value(id).size()));
            row->setText(5, QString::number(counts.value(id)));
            row->setHidden(!counts.contains(id) && !(address ? address->matchesProject(id) :
                matches(host + row->text(1) + ' ' + row->text(2) + ' ' + (namesOnly ? QString{} : id) + ' ' + names.value(id))));
            if (row->isHidden()) continue;
            ++groups;
            if (id == scope) chosen = row;
        }
        if (!chosen && (scope != None || !counts.contains(None))) scope.clear();
        catalog->publishOrder();
        catalog->setCurrentItem(chosen);
        unbound->setText(QString("No project · %1").arg(counts.value(None)));
        unbound->setEnabled(counts.contains(None));
        unbound->setChecked(scope == None);
        all->setText(QString("All projects · %1").arg(total));
        all->setVisible(groups > 1);
        all->setEnabled(groups > 1);
        all->setChecked(scope.isEmpty());
        const QSignalBlocker block(panes);
        QTreeWidgetItem *first = nullptr;
        QSet<QString> visibleTabs;
        int visible = 0, named = 0;
        for (int i = 0; i < panes->topLevelItemCount(); ++i) {
            auto *row = panes->topLevelItem(i);
            const auto r = row->data(0, Qt::UserRole).toJsonObject();
            row->setHidden(!row->data(0, Qt::UserRole + 1).toBool() || (!scope.isEmpty() && r["project"].toString(None) != scope));
            if (row->isHidden()) continue;
            if ((!first && !preserve) || row == panes->currentItem()) first = row;
            const auto tab = r["tab"].toString();
            if (!preserve && !address && !text.isEmpty()) {
                const auto *report = visit.names.report(r["target"].toObject());
                if ((report && !report->alias.compare(text, Qt::CaseInsensitive)) ||
                    !visit.names.tabs.value(tab).compare(text, Qt::CaseInsensitive)) ++named;
            }
            ++visible;
            visibleTabs.insert(tab);
        }
        if (!preserve && ((address && visible > 1) || named > 1)) first = nullptr;
        panes->publishOrder();
        panes->setCurrentItem(first);
        coverage->setText(QString("Originals · %1 %2 · %3 %4 · Layout snapshot, not agent or request counts")
            .arg(visibleTabs.size()).arg(visibleTabs.size() == 1 ? "tab" : "tabs").arg(visible).arg(visible == 1 ? "pane" : "panes"));
        preview();
        changed();
    }

    void clearReveal()
    {
        revealedFrom.reset();
        guide->clear();
    }

    void preview()
    {
        activation.cancel();
        clearReveal();
        go->setEnabled(false);
        diagram->clear();
        const auto *row = panes->currentItem();
        if (!row || !row->isSelected() || row->isHidden()) {
            current = {};
            detail->setPlainText("No original selected. Select a pane or change the filter.");
            return;
        }
        const auto r = row->data(0, Qt::UserRole).toJsonObject();
        const auto tab = tabs.value(r["tab"].toString());
        current = {r["space"].toString(), r["tab"].toString(), r["task"].toString(), r["target"].toObject(), tab["revision"].toString()};
        if (current.pane().isEmpty() || current.task.isEmpty() || current.target["instance"] != instance || current.revision.isEmpty()) {
            detail->setPlainText("Original placement unavailable. Refresh Projects.");
            return;
        }
        diagram->setPixmap(visit.map(tab, current.pane()).pixmap(144, 88));
        const auto project = r["project"].isString() ? r["root"].toString("Root unavailable") + " · " + r["project"].toString() : QString("No project");
        QString text = project + "\nTab: " + current.tab + "\nPane: " + current.pane() + "\ntask:" + current.task;
        if (const auto *report = visit.names.report(current.target); report && !report->alias.isEmpty())
            text += "\nPane alias in this window: " + report->alias;
        const auto branch = names.value(r["project"].toString());
        if (!branch.isEmpty()) text += "\nBranch at check: " + branch;
        if (r["parked"].toBool()) text.prepend("Recover this tab from Parked first.\n");
        else if (r["ended"].toBool()) text.prepend("Ended tab. No program will be restarted.\n");
        else go->setEnabled(!stale);
        detail->setPlainText(text);
    }

    FilteredTree *catalog;
    QLabel *guide;
    ProjectVisit visit;
    const QJsonObject instance;
    std::function<void()> changed;
    QString scope;
    QHash<QString, QJsonObject> tabs;
    QHash<QString, QString> names;
    QPushButton *branches = new QPushButton("Check branches");
    QLabel *branchState = new QLabel;
    QObject *check = nullptr;
    Ticket current;
    std::optional<SearchFilter::QueryRange> blurredRange;
    quint64 generation = 0;
    bool loaded = false, initialized = false, composing = false, stale = false;
    QLineEdit *search = new QLineEdit;
    FilteredTree *panes = new FilteredTree;
    QPushButton *all = new QPushButton, *unbound = new QPushButton, *go = new QPushButton("Go to original");
    ListActivation activation;
    VisibleChoice paneChoice{panes, activation};
    std::optional<TreePlace> revealedFrom;
    QPlainTextEdit *detail = new QPlainTextEdit;
    QLabel *diagram = new QLabel, *coverage = new QLabel;
};
