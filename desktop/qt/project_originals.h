#pragma once

#include "projects.h"
#include "project_groups.h"
#include "checkout_groups.h"
#include "recovery.h"
#include "palette.h"
#include "filtered_tree.h"
#include "announce.h"
#include "fetch.h"
#include "visible_choice.h"
#include "visible_message.h"

#include <QCheckBox>
#include <QComboBox>
#include <QHeaderView>
#include <QJsonArray>
#include <QInputMethodEvent>
#include <QKeyEvent>
#include <QLabel>
#include "local_field.h"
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
        visibility->setObjectName("projectVisibility");
        visibility->setAccessibleName("Project visibility");
        visibility->addItem("Usual", "usual");
        visibility->addItem("Any visibility", "any");
        visibility->addItem("Hidden", "hidden");
        visibility->addItem("Archived", "archived");
        visibility->setToolTip("Usual keeps the current project. Searching, choosing groups or using Needs you also includes hidden and archived projects. Other views apply strictly.");
        visibility->hide();
        filters->addWidget(visibility);
        connect(visibility, &QComboBox::currentIndexChanged, this, [this] {
            this->visit.returning.reset();
            subset.clear();
            scope.clear();
            filter(true);
        });
        branches->setObjectName("projectBranches");
        branches->setAutoDefault(false);
        branches->setEnabled(false);
        branches->setToolTip("Read local HEAD names in all saved projects, including hidden rows. No Git commands.");
        filters->addWidget(branches);
        activation.bind(branches, [this] { checkBranches(); });
        checkouts->setObjectName("projectCheckouts");
        checkouts->setAutoDefault(false);
        checkouts->setEnabled(false);
        checkouts->setToolTip("Group all saved roots, including hidden projects. Check for Git metadata here and in parent folders. No Git commands.");
        filters->addWidget(checkouts);
        activation.bind(checkouts, [this, catalog] {
            QHash<QString, QString> roots;
            for (int i = 0; i < catalog->topLevelItemCount(); ++i) {
                const auto *item = catalog->topLevelItem(i);
                roots.insert(item->text(3), item->text(1));
            }
            new CheckoutGroups(qobject_cast<QDialog *>(window()), this->instance, roots, bool(savedCheckouts),
                [this](QSet<QString> ids) { filterRoots(std::move(ids)); }, savedCheckouts);
        });
        all->setObjectName("projectAll");
        unbound->setObjectName("projectUnbound");
        for (auto *button : {all, unbound}) {
            button->setCheckable(true);
            button->setAutoDefault(false);
            filters->addWidget(button);
        }
        box->addLayout(filters);
        auto *attention = new QHBoxLayout;
        questions->setObjectName("projectQuestions");
        questions->setAutoDefault(false);
        questions->setEnabled(false);
        questions->setToolTip("Ask local Gents about open questions across all projects. Check saved task links and local snoozes. No messages or read marks.");
        activation.bind(questions, [this] { checkQuestions(); });
        attention->addWidget(questions);
        needs->setObjectName("projectNeedsYou");
        needs->setEnabled(false);
        attention->addWidget(needs);
        connect(needs, &QCheckBox::clicked, this, [this] {
            this->visit.returning.reset();
            needs->setEnabled(sampled || needs->isChecked());
            filter(true);
        });
        questionState->setObjectName("projectQuestionState");
        questionState->setWordWrap(true);
        questionState->setTextFormat(Qt::PlainText);
        attention->addWidget(questionState, 1);
        tools->setObjectName("projectTools");
        tools->setAutoDefault(false);
        tools->setEnabled(false);
        tools->setToolTip("Check local foreground executables across all original panes, including parked and hidden work. No arguments, environment or terminal text.");
        activation.bind(tools, [this] { checkTools(); });
        attention->addWidget(tools);
        choose->setObjectName("projectChooseGroups");
        choose->setAutoDefault(false);
        choose->setToolTip("Filter originals by several project IDs, including No project. This does not select a shell destination.");
        activation.bind(choose, [this] { chooseGroups(); });
        attention->addWidget(choose);
        box->addLayout(attention);
        catalog->setHeaderLabels({"Name", "Root", "Status", "Project ID", "Tabs", "Panes", "Branch at check", "Needs you", "Tags / goal", "Group", "Delivery"});
        catalog->header()->setSectionResizeMode(9, QHeaderView::Interactive);
        catalog->setColumnWidth(9, 155);
        catalog->hideColumn(9);
        catalog->header()->setSectionResizeMode(8, QHeaderView::Interactive);
        catalog->setColumnWidth(8, 200);
        catalog->hideColumn(8);
        catalog->hideColumn(7);
        catalog->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        catalog->header()->moveSection(4, 1);
        catalog->header()->moveSection(5, 2);
        catalog->header()->moveSection(6, 3);
        catalog->header()->moveSection(8, 4);
        catalog->header()->moveSection(9, 1);
        catalog->header()->moveSection(10, 2);
        catalog->setColumnHidden(10, true);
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
        auto *summary = new QHBoxLayout;
        summary->addWidget(coverage, 1);
        links->setObjectName("projectSessionLinks");
        links->setToolTip("Find saved Gents session links for original panes across this desk. Local journal only, no Gents read.");
        links->setAutoDefault(false);
        links->setEnabled(false);
        summary->addWidget(links);
        activation.bind(links, [this] { checkLinks(); });
        gather->setObjectName("projectGather");
        gather->setAutoDefault(false);
        gather->setToolTip("Compare the linked sessions in these results against the local Gents session list. No messages, terminal output or input.");
        gather->hide();
        summary->addWidget(gather);
        activation.bind(gather, [this, layer] { gatherResults(layer); });
        reviewMatches->setObjectName("projectMatchingQuestions");
        reviewMatches->setAutoDefault(false);
        reviewMatches->setToolTip("Recheck the distinct questions counted across these results, not just the selected pane. No question text opens.");
        reviewMatches->hide();
        summary->addWidget(reviewMatches);
        box->addLayout(summary);
        activation.bind(reviewMatches, [this, layer] {
            showCountedQuestions(layer, this->instance, this->visit.linked, "the filtered Projects results", matchingQuestions);
        });
        panes->setObjectName("projectPanes");
        panes->setAccessibleName("Original terminal panes. Enter to visit the selected pane.");
        panes->setHeaderLabels({"Purpose / alias", "Project", "Space", "Tab", "Pane", "Layout", "Needs you", "Foreground at check"});
        panes->hideColumn(7);
        panes->hideColumn(6);
        panes->setRootIsDecorated(false);
        panes->setUniformRowHeights(true);
        panes->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        panes->header()->setStretchLastSection(false);
        panes->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        panes->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        panes->header()->setSectionResizeMode(7, QHeaderView::Interactive);
        panes->setColumnWidth(7, 160);
        panes->header()->moveSection(7, 1);
        box->addWidget(panes, 3);
        toolState->setObjectName("projectToolState");
        toolState->setTextFormat(Qt::PlainText);
        toolState->setWordWrap(true);
        toolState->hide();
        box->addWidget(toolState);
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
        auto *visitActions = new QVBoxLayout;
        visitActions->addWidget(go);
        recovery->setObjectName("projectRecovery");
        recovery->setAutoDefault(false);
        recovery->hide();
        visitActions->addWidget(recovery);
        paneChoice.bind(recovery, guide, [this, layer] { inspectOwnerLoss(layer, current); });
        reviewQuestions->setObjectName("projectLinkedQuestions");
        reviewQuestions->setAutoDefault(false);
        reviewQuestions->setToolTip("Check only the question revisions counted for this pane. No question text opens.");
        reviewQuestions->hide();
        visitActions->addWidget(reviewQuestions);
        paneChoice.bind(reviewQuestions, guide, [this, layer] {
            showCountedQuestions(layer, this->instance, this->visit.linked, "task:" + current.task, byTask.value(current.task));
        });
        bottom->addLayout(visitActions);
        box->addLayout(bottom);
        for (QWidget *control : QList<QWidget *>{search, catalog, panes, all, unbound, choose, go, recovery, detail, questions, needs, reviewMatches, reviewQuestions, links, gather})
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
            const auto query = search->text().trimmed();
            const bool filtered = !query.isEmpty() && !DestinationAddress::parse(query);
            this->visit.jump({current, search->text(), scope, project, record["root"].toString(),
                filtered ? names.value(project) : QString(),
                blurredRange ? *blurredRange : SearchFilter::QueryRange::capture(search),
                TreePlace::capture(this->catalog), std::move(top), needs->isChecked() ? byTask.value(current.task) : QSet<QString>{}, subset,
                visibility->currentData().toString(), filtered ? foreground.value(current.task) : QJsonObject{}});
        });
    }

    ProjectGroups::Save saveGroups;
    std::function<void()> savedCheckouts;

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
        forgetLinks();
        forgetTools();
        forgetBranches();
        forgetQuestions();
        current = {};
        panes->clear();
        tabs.clear();
        go->setEnabled(false);
        recovery->hide();
        detail->clear();
        diagram->clear();
        coverage->setText("Reading original panes…");
        for (auto *button : {all, unbound, choose, checkouts}) button->setEnabled(false);
        search->setEnabled(false);
    }

    void load(const QString &selected)
    {
        if (!selected.isEmpty()) {
            visit.returning.reset();
            subset.clear();
            scope = selected;
            const QSignalBlocker guard(visibility);
            visibility->setCurrentIndex(0);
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
        choose->setEnabled(false);
        checkouts->setEnabled(false);
        forgetLinks();
        cancelTools();
        tools->setEnabled(false);
        cancelCheck();
        reviewQuestions->setEnabled(false);
        reviewMatches->setEnabled(false);
        cancelQuestions();
        questions->setEnabled(false);
        needs->setEnabled(false);
        branches->setEnabled(false);
        go->setEnabled(false);
        recovery->setEnabled(false);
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
            forgetTools();
            forgetBranches();
            forgetQuestions();
            panes->clear();
            tabs.clear();
        }
        projectStates.clear();
        originProject.clear();
        int hidden = 0, archived = 0;
        projectTerms.clear();
        projectAliases.clear();
        QHash<QString, const QTreeWidgetItem *> marks;
        for (int i = 0; i < catalog->topLevelItemCount(); ++i) {
            const auto *item = catalog->topLevelItem(i);
            const auto id = item->text(3);
            const auto state = item->data(0, Qt::UserRole + 2).toString();
            if (state == "hidden" || state == "archived") {
                projectStates.insert(id, state);
                hidden += state == "hidden";
                archived += state == "archived";
            }
            auto terms = item->text(0) + " " + item->text(8) + " " + item->text(9) + " " + item->text(10);
            if (!item->icon(0).isNull()) {
                marks.insert(id, item);
                terms += " " + item->data(0, Qt::AccessibleDescriptionRole).toString();
            }
            projectTerms.insert(id, terms);
            const auto alias = item->data(0, Qt::UserRole + 1).toString();
            if (!alias.isEmpty()) projectAliases.insert(id, alias);
        }
        {
            const QSignalBlocker guard(visibility);
            if (visit.returning) visibility->setCurrentIndex(visibility->findData(visit.returning->visibility));
            visibility->setItemText(2, QString("Hidden · %1").arg(hidden));
            visibility->setItemText(3, QString("Archived · %1").arg(archived));
            visibility->setVisible(hidden || archived || visibility->currentIndex() > 0);
        }
        revision = data["layout"].toObject()["revision"].toString();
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
            if (r["task"] == visit.origin.task && r["target"] == visit.origin.target) originProject = project;
            QString state = r["ended"].toBool() ? "Ended" : r["parked"].toBool() ? "Parked" : "Open";
            if (r["ownerUnavailable"].toBool()) state += " · Owner unavailable";
            const auto name = projectAliases.value(project, project == None ? "No project" : root.isEmpty() ? "Root unavailable" : root == "/" ? root : root.section('/', -1));
            const auto *report = visit.names.report(r["target"].toObject());
            auto purpose = r["purpose"].toString("Terminal");
            if (report && !report->alias.isEmpty()) purpose += " · " + report->alias;
            auto *row = new QTreeWidgetItem(panes, {purpose, name, r["spaceName"].toString(),
                visit.names.tabs.value(tab, tab.left(10)), pane.left(10), state});
            row->setData(0, Qt::UserRole, r);
            if (const auto *mark = marks.value(project)) ProjectMark::copy(mark, row, 1);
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
        links->setEnabled(panes->topLevelItemCount() > 0);
        tools->setEnabled(panes->topLevelItemCount() > 0);
        questions->setEnabled(!revision.isEmpty());
        search->setEnabled(true);
        if (visit.returning) {
            if (!visit.returning->questions.isEmpty()) {
                needs->setChecked(true);
                needs->setEnabled(true);
                questionState->setText("Check questions to restore the previous Needs you match.");
            }
            return restoreOriginal(false);
        }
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
    static inline const QString filterHint = QStringLiteral("Folder, tag, goal, space, purpose, alias, tab name, state or ID");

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
        const bool waitBranch = selected && !checked && !point.branch.isEmpty() && names.isEmpty();
        const bool waitQuestions = selected && !point.questions.isEmpty() && !sampled;
        const bool waitTools = selected && !point.foreground.isEmpty() && panes->isColumnHidden(7);
        if ((!point.foreground.isEmpty() && point.foreground != foreground.value(point.selected.task)) ||
            (!point.branch.isEmpty() && point.branch != names.value(point.project)) ||
            (!point.questions.isEmpty() && !point.questions.intersects(byTask.value(point.selected.task)))) selected = nullptr;
        subset = point.groups;
        scope = selected ? point.scope : QString();
        panes->setCurrentItem(selected);
        filter(true);
        point.catalog.restore(catalog);
        if (top && !top->isHidden()) point.panes.restore(panes, panes->indexFromItem(top));
        if (current.task.isEmpty()) {
            const QString why = waitQuestions ? "Choose Check questions to verify the previous match. No Inbox read yet." :
                waitBranch ? "Choose Check branches to verify the previous match. No branch read yet." :
                waitTools ? "Choose Check tools to verify the previous foreground match. No process read yet." :
                "Previous pane or filter match changed. Select an original again.";
            detail->setPlainText(why);
            announce(coverage, why);
        }
        if (!waitBranch && !waitQuestions && !waitTools) visit.returning.reset();
    }

    void cancelTools()
    {
        if (!toolRead) return;
        delete std::exchange(toolRead, nullptr);
        tools->setEnabled(loaded && !stale);
        toolState->setText(lastTools);
        toolState->setVisible(!lastTools.isEmpty());
    }

    void forgetTools()
    {
        cancelTools();
        tools->setEnabled(false);
        foreground.clear();
        lastTools.clear();
        panes->hideColumn(7);
        toolState->hide();
    }

    void checkTools()
    {
        if (!loaded || stale || toolRead) return;
        activation.cancel();
        tools->setEnabled(false);
        toolState->setText(lastTools.isEmpty() ? "Checking local foreground tools…" : "Checking tools · Previous names still shown…");
        toolState->show();
        toolRead = new QObject(this);
        fetch(toolRead, {"processes", "--layout", revision, "--instance", instance["boot"].toString(), instance["keeper"].toString()},
              [this](const QJsonObject &data) {
            toolRead->deleteLater();
            toolRead = nullptr;
            tools->setEnabled(true);
            const auto top = TreePlace::capture(catalog), original = TreePlace::capture(panes);
            const bool valid = data["instance"] == instance && data["revision"] == revision && data["results"].isArray();
            QHash<QString, QJsonObject> groups;
            if (valid) {
                for (const auto &value : data["results"].toArray()) {
                    const auto group = value.toObject();
                    if (group["foreground"].isDouble()) groups.insert(group["task"].toString(), group);
                }
            }
            foreground.clear();
            for (int i = 0; i < panes->topLevelItemCount(); ++i) {
                auto *row = panes->topLevelItem(i);
                const auto r = row->data(0, Qt::UserRole).toJsonObject();
                const auto id = r["task"].toString();
                const auto group = groups.value(id);
                QStringList names;
                QJsonObject identity;
                if (group["target"] == r["target"] && !r["ownerUnavailable"].toBool()) {
                    for (const auto &value : group["processes"].toArray()) {
                        const auto p = value.toObject();
                        if (p["group"] != group["foreground"]) continue;
                        const auto name = p["executable"].toString();
                        if (!name.isEmpty()) names << name;
                        identity.insert(QString::number(p["pid"].toInt()), QJsonArray{p["startedTicks"], p["group"], p["executable"]});
                    }
                }
                if (!names.isEmpty()) foreground.insert(id, identity);
                row->setText(7, names.isEmpty() && valid ? "Not observed" : names.join(", "));
            }
            panes->setColumnHidden(7, !valid);
            lastTools = !valid ? QStringLiteral("No verified process list. Refresh Projects, then check tools again.") :
                QString("Foreground names in %1 of %2 panes%3 · Sample only, not agent identity or control.")
                    .arg(foreground.size()).arg(panes->topLevelItemCount())
                    .arg(data["limited"].toBool() ? " · Scan limit reached" : data["incomplete"].toBool() ? " · Incomplete observation" : "");
            toolState->setText(lastTools);
            announce(toolState, lastTools);
            if (valid && visit.returning) return restoreOriginal(false);
            filter(true);
            top.restore(catalog);
            original.restore(panes);
        });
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

    void forgetLinks()
    {
        delete std::exchange(linkRead, nullptr);
        links->setEnabled(false);
        links->setText("Check links");
        gather->hide();
        sessions.clear();
    }

    void checkLinks()
    {
        if (!loaded || stale || linkRead) return;
        forgetLinks();
        links->setText("Checking links…");
        linkRead = new QObject(this);
        fetch(linkRead, {"gents", "linked-sessions", "--layout", revision, "--instance",
                         instance["boot"].toString(), instance["keeper"].toString()}, [this](const QJsonObject &data) {
            std::exchange(linkRead, nullptr)->deleteLater();
            links->setEnabled(true);
            if (data["instance"] != instance || data["revision"] != revision || !data["sessions"].isArray()) {
                links->setText("Retry links");
                guide->setText("Saved sessions unknown. Refresh Projects and check links again.");
                announce(guide, guide->text());
                return;
            }
            for (const auto &entry : data["sessions"].toArray()) {
                const auto group = entry.toObject();
                const auto key = group["scope"].toObject();
                for (const auto &id : group["tasks"].toArray()) sessions.insert(id.toString(), key);
            }
            links->setText("Recheck links");
            offerGather();
            guide->setText(gather->isHidden() ? "No linked sessions in these results. No Gents read." :
                "Gather checks linked sessions against the local Gents list. A saved link does not identify a running agent.");
            announce(guide, guide->text());
        });
    }

    void offerGather()
    {
        if (sessions.isEmpty()) return;
        QSet<QJsonValue> matching;
        for (int i = 0; i < panes->topLevelItemCount(); ++i) {
            auto *row = panes->topLevelItem(i);
            if (row->isHidden()) continue;
            const auto key = sessions.constFind(row->data(0, Qt::UserRole).toJsonObject()["task"].toString());
            if (key != sessions.cend()) matching.insert(*key);
        }
        gather->setVisible(!matching.isEmpty());
        gather->setEnabled(!questionRead && !stale);
        gather->setText(QString("Gather · %1…").arg(matching.size()));
    }

    void gatherResults(QWidget *parent) const
    {
        QHash<QJsonValue, qsizetype> seen;
        QList<GatherSession> entries;
        for (int i = 0; i < panes->topLevelItemCount(); ++i) {
            auto *row = panes->topLevelItem(i);
            if (row->isHidden()) continue;
            const auto r = row->data(0, Qt::UserRole).toJsonObject();
            const auto task = r["task"].toString();
            const auto key = sessions.constFind(task);
            if (key == sessions.cend()) continue;
            const auto at = seen.value(*key, entries.size());
            if (at == entries.size()) {
                seen.insert(*key, at);
                entries.append(GatherSession{*key, {}, {}});
            }
            auto &entry = entries[at];
            const auto path = row->text(1) + " / " + row->text(2) + " / " + row->text(3) + " / " + row->text(0) + " · " + row->text(5);
            const auto root = r["project"].isString() ? "\nRoot: " + r["root"].toString("Root unavailable") +
                " · Project: " + r["project"].toString() : QString();
            entry.origins.append(GatherOrigin{path + root +
                "\nSpace: " + r["space"].toString() + " · Tab: " + r["tab"].toString() +
                "\nPane: " + r["target"].toObject()["pane"].toString() + " · task:" + task,
                {{"task", task}, {"target", r["target"]}}});
            entry.questions.unite(byTask.value(task));
        }
        showGather(parent, instance, std::move(entries), sampled, visit.linked);
    }

    void cancelQuestions()
    {
        if (!questionRead) return;
        delete std::exchange(questionRead, nullptr);
        questions->setEnabled(loaded && !stale);
        questionState->setText(lastCheck);
        reviewMatches->setEnabled(!stale && !matchingQuestions.isEmpty());
        gather->setEnabled(!stale);
        reviewQuestions->setEnabled(!stale && byTask.contains(current.task));
    }

    void forgetQuestions()
    {
        cancelQuestions();
        sampled = false;
        byTask.clear();
        matchingQuestions.clear();
        reviewMatches->hide();
        reviewQuestions->hide();
        needs->setChecked(false);
        needs->setEnabled(false);
        catalog->hideColumn(7);
        panes->hideColumn(6);
        questions->setEnabled(false);
        lastCheck = "Gents not checked · No automatic Inbox reads";
        questionState->setText(lastCheck);
    }

    void checkQuestions()
    {
        if (!loaded || stale || questionRead) return;
        questions->setEnabled(false);
        reviewMatches->setEnabled(false);
        reviewQuestions->setEnabled(false);
        gather->setEnabled(false);
        questionState->setText(sampled ? "Checking Gents · Previous counts still shown…" : "Checking Gents and saved task links…");
        questionRead = new QObject(this);
        checkTaskQuestions(questionRead, instance, revision, [this](QuestionCounts report) {
            questionRead->deleteLater();
            questionRead = nullptr;
            questions->setEnabled(true);
            const auto top = TreePlace::capture(catalog), original = TreePlace::capture(panes);
            byTask = std::move(report.byTask);
            sampled = report.verified;
            lastCheck = std::move(report.status);
            questionState->setText(lastCheck);
            needs->setEnabled(sampled || needs->isChecked());
            panes->setColumnHidden(6, !sampled);
            catalog->setColumnHidden(7, !sampled);
            for (int i = 0; i < panes->topLevelItemCount(); ++i) {
                auto *row = panes->topLevelItem(i);
                const auto task = row->data(0, Qt::UserRole).toJsonObject()["task"].toString();
                row->setText(6, sampled ? QString::number(byTask.value(task).size()) : QString());
            }
            announce(questionState, lastCheck);
            if (sampled && visit.returning) return restoreOriginal(false);
            filter(true);
            top.restore(catalog);
            original.restore(panes);
        });
    }

    void hideEvent(QHideEvent *event) override
    {
        cancelCheck();
        cancelTools();
        cancelQuestions();
        if (linkRead) {
            forgetLinks();
            links->setEnabled(loaded && !stale);
        }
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

    void chooseGroups()
    {
        auto *dialog = new QDialog(this);
        dialog->setWindowTitle("Projects · Choose groups");
        dialog->setAttribute(Qt::WA_DeleteOnClose);
        dialog->setObjectName("projectGroups");
        dialog->resize(800, 420);
        auto *layout = new QVBoxLayout(dialog);
        auto *note = new QLabel("Choose groups with Space or the checkboxes. The current search and Needs you still apply. "
                                "Choosing groups does not select a root for Open shell.");
        note->setWordWrap(true);
        layout->addWidget(note);
        auto *rows = new QTreeWidget;
        rows->setObjectName("projectGroupChoices");
        rows->setAccessibleName("Project groups to include, including groups hidden by the current search");
        rows->setRootIsDecorated(false);
        rows->setHeaderLabels({"Group", "Saved root", "Project ID"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        layout->addWidget(rows, 1);
        ProjectGroups::Tree tree(rows);
        QSet<QString> missing = subset;
        tree.add("No project", {}, None, {}, missing.remove(None) || scope == None);
        for (int i = 0; i < catalog->topLevelItemCount(); ++i) {
            const auto *row = catalog->topLevelItem(i);
            const auto id = row->text(3);
            auto *leaf = tree.add(row->text(0), row->text(1), id, row->text(9), missing.remove(id) || scope == id);
            ProjectMark::copy(row, leaf);
        }
        // A saved filter can outlast a catalog entry. Do not substitute a
        // matching path, or discard the constraint and expose all projects.
        for (const auto &id : missing) tree.add("Not in catalog", {}, id, {}, true);
        rows->expandAll();
        auto *bar = new QHBoxLayout;
        auto *edit = new QPushButton("Edit group…");
        edit->setObjectName("projectEditGroup");
        edit->setAutoDefault(false);
        edit->setVisible(saveGroups && !tree.groups.isEmpty());
        bar->addWidget(edit);
        auto *count = new QLabel;
        bar->addWidget(count, 1);
        auto *cancel = new QPushButton("Cancel");
        auto *apply = new QPushButton("Filter originals");
        apply->setObjectName("projectApplyGroups");
        for (auto *button : {cancel, apply}) {
            button->setAutoDefault(false);
            bar->addWidget(button);
        }
        layout->addLayout(bar);
        auto *gesture = new ButtonActivation(dialog);
        gesture->setParent(dialog);
        const auto update = [leaves = tree.leaves, count, apply, gesture] {
            gesture->cancel();
            int selected = 0;
            for (const auto *item : leaves) selected += item->checkState(0) == Qt::Checked;
            count->setText(QString("%1 of %2 selected").arg(selected).arg(leaves.size()));
            apply->setEnabled(selected > 0);
        };
        const auto selection = [rows, edit, gesture] {
            gesture->cancel();
            auto *item = rows->currentItem();
            edit->setEnabled(item && item->isSelected() && item->childCount());
        };
        selection();
        connect(rows, &QTreeWidget::itemSelectionChanged, dialog, selection);
        connect(rows, &QTreeWidget::currentItemChanged, dialog, selection);
        connect(rows, &QTreeWidget::itemChanged, dialog, update);
        connect(cancel, &QPushButton::clicked, dialog, &QDialog::reject);
        auto *choice = new VisibleChoice(rows, *gesture);
        choice->setParent(dialog);
        choice->bind(edit, count, [this, rows, dialog] {
            const auto path = rows->currentItem()->data(0, Qt::UserRole + 1).toString();
            if (!path.isEmpty() && saveGroups)
                ProjectGroups::review(qobject_cast<QDialog *>(window()), dialog, catalog, path, saveGroups);
        });
        gesture->bind(apply, [this, dialog, leaves = tree.leaves] {
            QSet<QString> ids;
            for (const auto *item : leaves)
                if (item->checkState(0) == Qt::Checked) ids.insert(item->data(0, Qt::UserRole).toString());
            if (!acceptLayer(dialog, qobject_cast<QDialog *>(window()))) return;
            filterRoots(std::move(ids));
        });
        update();
        dialog->open();
        rows->setFocus();
    }

    void filterRoots(QSet<QString> ids)
    {
        if (!loaded || stale || ids.isEmpty()) return;
        visit.returning.reset();
        scope.clear();
        subset = std::move(ids);
        filter(true);
        choose->setFocus();
        announce(coverage, coverage->text());
    }

    void group(const QString &id)
    {
        visit.returning.reset();
        subset.clear();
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
        const auto view = visibility->currentData().toString();
        const auto included = [&](const QString &id) {
            if (view == "any") return true;
            if (view != "usual") return projectStates.value(id) == view;
            return !projectStates.contains(id) || id == originProject || needs->isChecked() ||
                   !text.isEmpty() || subset.contains(id);
        };
        QHash<QString, QSet<QString>> layouts, projectQuestions;
        matchingQuestions.clear();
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
                                   r["root"].toString(), names.value(id), projectTerms.value(id)};
                if (foreground.contains(r["task"].toString())) fields << row->text(7);
                if (!namesOnly) {
                    const auto target = r["target"].toObject();
                    fields << r["task"].toString() << tab << r["space"].toString() << target["pane"].toString()
                           << target["run"].toString() << id;
                }
                keep = matches(host + fields.join(' '));
            }
            const auto linked = byTask.constFind(r["task"].toString());
            // Putting a root away filters panes, not its outstanding questions.
            if (keep && linked != byTask.cend()) projectQuestions[id].unite(*linked);
            if (!included(id) || (needs->isChecked() && linked == byTask.cend())) keep = false;
            row->setData(0, Qt::UserRole + 1, keep);
            if (!keep) continue;
            layouts[id].insert(r["tab"].toString());
            ++counts[id];
            ++total;
        }
        const QSignalBlocker guard(catalog);
        QTreeWidgetItem *chosen = nullptr;
        int groups = counts.value(None) > 0;
        int putAway = 0;
        for (int i = 0; i < catalog->topLevelItemCount(); ++i) {
            auto *row = catalog->topLevelItem(i);
            const auto id = row->text(3);
            row->setText(4, QString::number(layouts.value(id).size()));
            row->setText(5, QString::number(counts.value(id)));
            row->setText(7, sampled ? QString::number(projectQuestions.value(id).size()) : QString());
            const bool matchesRoot = !needs->isChecked() && (address ? address->matchesProject(id) :
                matches(host + row->text(1) + ' ' + row->text(2) + ' ' + (namesOnly ? QString{} : id) + ' ' + names.value(id) + ' ' + projectTerms.value(id)));
            const bool omitted = !included(id);
            putAway += omitted && view == "usual";
            row->setHidden(omitted || (!subset.isEmpty() && !subset.contains(id)) || (!counts.contains(id) && !matchesRoot));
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
        all->setVisible(groups > 1 || putAway || !subset.isEmpty());
        all->setEnabled(groups > 1 || putAway || !subset.isEmpty());
        all->setChecked(scope.isEmpty() && subset.isEmpty());
        choose->setEnabled(!stale && (catalog->topLevelItemCount() || !subset.isEmpty()));
        checkouts->setEnabled(!stale && catalog->topLevelItemCount());
        choose->setText(subset.isEmpty() ? QString("Choose groups…") : QString("Chosen groups · %1…").arg(subset.size()));
        const QSignalBlocker block(panes);
        QTreeWidgetItem *first = nullptr;
        QSet<QString> visibleTabs;
        int visible = 0, named = 0;
        for (int i = 0; i < panes->topLevelItemCount(); ++i) {
            auto *row = panes->topLevelItem(i);
            const auto r = row->data(0, Qt::UserRole).toJsonObject();
            const auto id = r["project"].toString(None);
            row->setHidden(!row->data(0, Qt::UserRole + 1).toBool() || (!scope.isEmpty() && id != scope) ||
                           (!subset.isEmpty() && !subset.contains(id)));
            if (row->isHidden()) continue;
            if ((!first && !preserve) || row == panes->currentItem()) first = row;
            const auto tab = r["tab"].toString();
            if (!preserve && !address && !text.isEmpty()) {
                const auto *report = visit.names.report(r["target"].toObject());
                if ((report && !report->alias.compare(text, Qt::CaseInsensitive)) ||
                    !visit.names.tabs.value(tab).compare(text, Qt::CaseInsensitive) ||
                    !projectAliases.value(id).compare(text, Qt::CaseInsensitive)) ++named;
            }
            ++visible;
            visibleTabs.insert(tab);
        }
        if (!preserve && ((address && visible > 1) || named > 1)) first = nullptr;
        panes->publishOrder();
        panes->setCurrentItem(first);
        auto summary = QString("Originals · %1 %2 · %3 %4 · ")
            .arg(visibleTabs.size()).arg(visibleTabs.size() == 1 ? "tab" : "tabs").arg(visible).arg(visible == 1 ? "pane" : "panes");
        if (sampled) {
            for (auto it = projectQuestions.cbegin(); it != projectQuestions.cend(); ++it) {
                if (!included(it.key()) || (!scope.isEmpty() && it.key() != scope) ||
                    (!subset.isEmpty() && !subset.contains(it.key()))) continue;
                matchingQuestions.unite(it.value());
            }
            summary += QString("%1 distinct active Gents question%2 at check").arg(matchingQuestions.size())
                       .arg(matchingQuestions.size() == 1 ? "" : "s");
        } else summary += needs->isChecked() ? "Needs you unknown · Check questions or clear this filter" :
                                            "Layout snapshot, not agent or request counts";
        if (putAway) summary += QString(" · %1 put away · Search to include").arg(putAway);
        if (view == "usual" && projectStates.contains(originProject)) summary += " · Current project included";
        coverage->setText(summary);
        reviewMatches->setVisible(sampled);
        reviewMatches->setEnabled(!stale && !questionRead && !matchingQuestions.isEmpty());
        reviewMatches->setAccessibleDescription(summary);
        offerGather();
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
        recovery->hide();
        reviewQuestions->setVisible(sampled);
        reviewQuestions->setEnabled(false);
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
        if (!row->icon(1).isNull()) text += "\nProject icon: " + row->data(1, Qt::AccessibleDescriptionRole).toString();
        if (const auto *report = visit.names.report(current.target); report && !report->alias.isEmpty())
            text += "\nPane alias in this window: " + report->alias;
        reviewQuestions->setEnabled(!stale && !questionRead && byTask.contains(current.task));
        if (sampled) text += QString("\nActive questions at check: %1 · Saved links, not proof of a running agent.")
                            .arg(byTask.value(current.task).size());
        const auto branch = names.value(r["project"].toString());
        if (!branch.isEmpty()) text += "\nBranch at check: " + branch;
        if (!panes->isColumnHidden(7)) text += "\nForeground at check: " + row->text(7);
        if (r["ownerUnavailable"].toBool()) {
            recovery->setEnabled(!stale);
            recovery->show();
            text.prepend("Terminal owner unavailable. Recovery details checks this run without leaving Projects.\n");
        } else if (r["parked"].toBool()) text.prepend("Recover this tab from Parked first.\n");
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
    QSet<QString> subset;
    QPushButton *choose = new QPushButton("Choose groups…");
    QPushButton *checkouts = new QPushButton("Checkouts…");
    QHash<QString, QJsonObject> tabs;
    QHash<QString, QString> names;
    QHash<QString, QString> projectTerms, projectAliases;
    QHash<QString, QString> projectStates;
    QString originProject;
    QComboBox *visibility = new QComboBox;
    QPushButton *tools = new QPushButton("Check tools");
    QLabel *toolState = new QLabel;
    QString lastTools;
    QObject *toolRead = nullptr;
    QHash<QString, QJsonObject> foreground;
    QPushButton *branches = new QPushButton("Check branches");
    QLabel *branchState = new QLabel;
    QObject *check = nullptr;
    QHash<QString, QSet<QString>> byTask;
    QSet<QString> matchingQuestions;
    QHash<QString, QJsonObject> sessions;
    QObject *linkRead = nullptr;
    QPushButton *links = new QPushButton("Check links"), *gather = new QPushButton;
    QPushButton *reviewMatches = new QPushButton("Matching questions…");
    QString revision, lastCheck;
    QPushButton *questions = new QPushButton("Check questions");
    QPushButton *reviewQuestions = new QPushButton("Linked questions…");
    QCheckBox *needs = new QCheckBox("Needs you");
    QLabel *questionState = new QLabel;
    QObject *questionRead = nullptr;
    bool sampled = false;
    Ticket current;
    std::optional<SearchFilter::QueryRange> blurredRange;
    quint64 generation = 0;
    bool loaded = false, initialized = false, composing = false, stale = false;
    QLineEdit *search = new LocalField;
    FilteredTree *panes = new FilteredTree;
    QPushButton *all = new QPushButton, *unbound = new QPushButton, *go = new QPushButton("Go to original");
    QPushButton *recovery = new QPushButton("Recovery details…");
    ListActivation activation;
    VisibleChoice paneChoice{panes, activation};
    std::optional<TreePlace> revealedFrom;
    QPlainTextEdit *detail = new QPlainTextEdit;
    QLabel *diagram = new QLabel, *coverage = new QLabel;
};
