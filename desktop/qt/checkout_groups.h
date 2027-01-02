#pragma once

#include "fetch.h"
#include "quoted_literal.h"
#include "visible_choice.h"
#include "visible_message.h"

#include <QComboBox>
#include <QHeaderView>
#include <QPlainTextEdit>
#include <QRegularExpression>
#include <QSet>
#include <QSignalBlocker>
#include <QSysInfo>
#include <QVBoxLayout>

// This view groups a complete, pinned catalog. Only the CLI identifies
// repositories. Filtering returns original project IDs, never a start path.
class CheckoutGroups final : public QDialog {
public:
    CheckoutGroups(QDialog *parent, const QJsonObject &instance, const QHash<QString, QString> &roots, bool writable,
                   std::function<void(QSet<QString>)> filter, std::function<void()> saved)
        : QDialog(parent), instance(instance), roots(roots), writable(writable),
          guard{"--instance", instance["boot"].toString(), instance["keeper"].toString()}
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("checkoutGroups");
        setWindowTitle("Projects · Checkouts");
        resize(950, 660);
        auto *box = new QVBoxLayout(this);
        auto *hint = new QLabel;
        hint->setTextFormat(Qt::PlainText);
        hint->setWordWrap(true);
        hint->setText(machine + (writable ? " · All saved projects, including hidden and archived." : " · Read-only · Preview and filter only.") +
                      "\nMatch shared Git metadata, not remote names. Other folders stay separate. Nothing moves or starts.");
        box->addWidget(hint);
        auto *rules = new QHBoxLayout;
        mode->setObjectName("checkoutMode");
        exception->setObjectName("checkoutException");
        exception->setPlaceholderText("Select a project");
        exception->addItem("Inherit default", "");
        for (auto *combo : {mode, exception}) {
            const bool global = combo == mode;
            auto *label = new QLabel(global ? "&Default" : "Selected &root");
            label->setBuddy(combo);
            combo->setAccessibleName(global ? "Default checkout grouping" : "Grouping exception for the selected project");
            combo->addItem("Keep separate", "separate");
            combo->addItem("Repository", "repository");
            combo->addItem("Repository + relative folder", "relative");
            combo->setCurrentIndex(-1);
            rules->addWidget(label);
            rules->addWidget(combo, 1);
        }
        preview->setObjectName("checkoutPreview");
        rules->addWidget(preview);
        box->addLayout(rules);
        status->setObjectName("checkoutStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        box->addWidget(status);
        rows->setObjectName("checkoutRows");
        rows->setAccessibleName("Checkout groups and saved projects");
        rows->setAccessibleDescription("Expand a group to select a project and set its own rule. Filter originals includes the entire selected group.");
        rows->setHeaderLabels({"Group / saved project", "Relative folder", "State", "Grouping rule"});
        rows->setUniformRowHeights(true);
        rows->setTextElideMode(Qt::ElideMiddle);
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        rows->setColumnWidth(1, 145);
        rows->header()->setSectionResizeMode(2, QHeaderView::ResizeToContents);
        rows->header()->setSectionResizeMode(3, QHeaderView::ResizeToContents);
        box->addWidget(rows, 3);
        details->setObjectName("checkoutDetails");
        details->setAccessibleName("Selected checkout details and suggested start only");
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        box->addWidget(details, 2);
        auto *actions = new QHBoxLayout;
        apply->setObjectName("checkoutFilter");
        apply->setToolTip("Temporarily show this group in Projects without saving settings or selecting a shell destination.");
        actions->addWidget(apply);
        auto *guide = choiceHint(rows);
        guide->setWordWrap(true);
        actions->addWidget(guide, 1);
        cancel->setObjectName("checkoutCancel");
        actions->addWidget(cancel);
        save->setObjectName("checkoutSave");
        save->setVisible(writable);
        actions->addWidget(save);
        for (auto *button : {preview, apply, cancel, save}) button->setAutoDefault(false);
        box->addLayout(actions);

        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(rows, &QTreeWidget::currentItemChanged, this, [this] { selection(); });
        connect(rows, &QTreeWidget::itemSelectionChanged, this, [this] { selection(); });
        connect(rows, &QTreeWidget::itemCollapsed, this, [this] { selection(); });
        connect(rows, &QTreeWidget::itemExpanded, this, [this] { selection(); });
        connect(mode, &QComboBox::currentIndexChanged, this, [this] { edited(); });
        connect(exception, &QComboBox::currentIndexChanged, this, [this] {
            auto *item = selected();
            if (!item || !item->parent()) return;
            const auto id = record(item)["project"].toString();
            const auto rule = exception->currentData().toString();
            if (rule.isEmpty()) exceptions.remove(id);
            else exceptions.insert(id, rule);
            item->setText(3, ruleLabel(id));
            edited();
        });
        activation.bind(preview, [this] {
            setStage(Checking, "Checking the same saved roots and Git metadata…");
            probe = new QObject(this);
            fetch(probe, QStringList{"project-checkouts", "preview", pin} + guard, [this](const QJsonObject &reply) {
                std::exchange(probe, nullptr)->deleteLater();
                present(reply);
            }, QJsonDocument(settings()).toJson(QJsonDocument::Compact));
        });
        choice.bind(apply, guide, [this, parent, filter = std::move(filter)] {
            auto *group = selected();
            if (!group || stage != Current) return;
            if (group->parent()) group = group->parent();
            QSet<QString> ids;
            for (int i = 0; i < group->childCount(); ++i) ids.insert(record(group->child(i))["project"].toString());
            if (acceptLayer(this, parent)) filter(std::move(ids));
        });
        activation.bind(save, [this, parent, saved = std::move(saved)] {
            setStage(Saving, "Saving grouping on this device…");
            const auto request = settings();
            fetch(this, QStringList{"project-checkouts", "save", review} + guard, [this, parent, saved, request](const QJsonObject &reply) {
                if (reply["instance"] != this->instance || reply["settings"] != request || !reply["changed"].toBool() ||
                    !revisionId(reply["revision"]) || reply["revision"] == revision) {
                    setStage(Stale, "Save not confirmed. Close and refresh Projects to check the settings before trying again.");
                    return;
                }
                setStage(Stale, "Grouping saved. Refresh Projects before reviewing again.");
                if (acceptLayer(this, parent)) saved();
            }, QJsonDocument(request).toJson(QJsonDocument::Compact));
        });
        setStage(Loading, "Checking local Git metadata for all saved projects…");
        rows->setFocus();
        open();
        fetch(this, QStringList{"projects", "--checkouts"} + guard, [this](const QJsonObject &reply) { present(reply); });
    }

private:
    enum Stage { Loading, Current, Draft, Checking, Saving, Stale };

    void reject() override
    {
        if (stage != Saving) QDialog::reject();
    }

    static bool revisionId(const QJsonValue &value)
    {
        static const QRegularExpression id("\\A[0-9a-f]{32}\\z");
        return id.match(value.toString()).hasMatch();
    }

    QJsonObject settings() const { return {{"mode", mode->currentData().toString()}, {"exceptions", exceptions}}; }

    bool matches(const QJsonObject &reply) const
    {
        static const QRegularExpression digest("\\Asha256:[0-9a-f]{64}\\z");
        const auto proposed = reply["settings"].toObject();
        const auto rules = proposed["exceptions"].toObject();
        if (reply["instance"] != instance || !digest.match(reply["pin"].toString()).hasMatch() ||
            (!reply["revision"].isNull() && !revisionId(reply["revision"])) || !reply["projects"].isArray() ||
            !proposed["exceptions"].isObject() || mode->findData(proposed["mode"].toString()) < 0) return false;
        if (stage == Checking && (reply["pin"] != pin || reply["revision"] != revision || proposed != settings() ||
                                  !digest.match(reply["review"].toString()).hasMatch())) return false;
        for (auto it = rules.begin(); it != rules.end(); ++it)
            if (!roots.contains(it.key()) || mode->findData(it.value().toString()) < 0) return false;
        const auto projects = reply["projects"].toArray();
        if (projects.size() != roots.size()) return false;
        QSet<QString> seen;
        for (const auto &value : projects) {
            const auto row = value.toObject();
            const auto id = row["project"].toString(), start = row["defaultProject"].toString();
            const auto state = row["state"].toString();
            if (!roots.contains(id) || seen.contains(id) || row["root"] != roots.value(id) ||
                !roots.contains(start) || row["start"] != roots.value(start) || !digest.match(row["group"].toString()).hasMatch() ||
                row["mode"] != (rules.contains(id) ? rules[id] : proposed["mode"])) return false;
            if (state == "checkout") {
                if (!row["checkout"].toString().startsWith('/') || !row["common"].toString().startsWith('/') ||
                    !row["relative"].isString() || !digest.match(row["repository"].toString()).hasMatch()) return false;
            } else if ((state != "plain" && state != "missing" && state != "changed" && state != "unavailable") ||
                       !row["checkout"].isNull() || !row["common"].isNull() || !row["relative"].isNull() || !row["repository"].isNull()) return false;
            seen.insert(id);
        }
        return true;
    }

    static QJsonObject record(const QTreeWidgetItem *item) { return item->data(0, Qt::UserRole).toJsonObject(); }

    QTreeWidgetItem *selected() const
    {
        auto *item = rows->currentItem();
        return item && item->isSelected() && (!item->parent() || item->parent()->isExpanded()) ? item : nullptr;
    }

    QString ruleLabel(const QString &id) const
    {
        if (!exceptions.contains(id)) return "Default";
        return "Exception · " + mode->itemText(mode->findData(exceptions[id].toString()));
    }

    void present(const QJsonObject &reply)
    {
        if (QApplication::activeModalWidget() != this || !matches(reply)) {
            setStage(Stale, "Checkout information changed or is unavailable. Close and refresh Projects before reviewing again.");
            return;
        }
        const bool initial = stage == Loading;
        if (initial) {
            pin = reply["pin"].toString();
            revision = reply["revision"];
            original = reply["settings"].toObject();
            exceptions = original["exceptions"].toObject();
            const QSignalBlocker block(mode);
            mode->setCurrentIndex(mode->findData(original["mode"].toString()));
        } else review = reply["review"].toString();

        const QSignalBlocker block(rows);
        const auto id = selected() ? record(selected())["project"].toString() : QString();
        rows->clear();
        QHash<QString, QTreeWidgetItem *> groups;
        QTreeWidgetItem *current = nullptr;
        const auto projects = reply["projects"].toArray();
        for (const auto &value : projects) {
            const auto row = value.toObject();
            const auto project = row["project"].toString(), root = visibleMessage(row["root"].toString());
            const auto state = row["state"].toString(), key = row["group"].toString();
            const auto relative = state != "checkout" ? QString() : row["relative"] == "" ? QString("(root)") : visibleMessage(row["relative"].toString());
            auto *&group = groups[key];
            if (!group) {
                const bool separate = state != "checkout" || row["mode"] == "separate";
                const auto title = separate ? "Separate · " + (root == "/" ? root : root.section('/', -1)) :
                                              "Repository · " + visibleMessage(row["common"].toString());
                group = new QTreeWidgetItem(rows, {title, !separate && row["mode"] == "relative" ? relative : QString()});
                auto font = group->font(0);
                font.setBold(true);
                group->setFont(0, font);
                group->setData(0, Qt::UserRole, key);
            }
            auto *item = new QTreeWidgetItem(group, {root, relative, state, ruleLabel(project)});
            item->setData(0, Qt::UserRole, row);
            item->setData(0, Qt::AccessibleDescriptionRole, machine + " · " + project + " · " + root + " · " + state);
            if (project == id || (initial && !current)) current = item;
        }
        for (auto *group : std::as_const(groups)) {
            const auto count = QString::number(group->childCount()) + (group->childCount() == 1 ? " project" : " projects");
            group->setText(2, count);
            group->setData(0, Qt::AccessibleDescriptionRole, group->text(0) + " · " + group->text(1) + " · " + count);
        }
        rows->expandAll();
        rows->setCurrentItem(current);
        if (current) rows->scrollToItem(current);
        const bool changed = settings() != original;
        setStage(Current, QString("%1 groups · %2 saved projects · %3 exceptions · ").arg(groups.size()).arg(roots.size()).arg(exceptions.size()) +
                          (changed ? "Temporary preview. Filtering does not save changes." : "Current device settings. Filtering is temporary."));
    }

    void selection()
    {
        activation.cancel();
        auto *item = selected();
        const bool leaf = item && item->parent();
        const auto row = leaf ? record(item) : QJsonObject{};
        const auto id = row["project"].toString();
        apply->setEnabled(item && stage == Current);
        exception->setEnabled(leaf && mode->isEnabled());
        const QSignalBlocker block(exception);
        exception->setCurrentIndex(leaf ? exception->findData(exceptions.value(id).toString()) : -1);
        exception->setAccessibleDescription(leaf ? item->text(0) + " · " + id : QString());
        if (!item) return details->clear();
        if (!leaf) {
            QString text = machine + " · " + item->text(0) + " · " + item->text(2) + "\nSelect a saved project for details or a grouping exception.";
            for (int i = 0; i < item->childCount(); ++i) {
                const auto member = record(item->child(i));
                text += '\n' + quotedLiteral(member["root"]) + " · " + member["project"].toString();
            }
            return details->setPlainText(text);
        }
        QString text = machine + " · Project " + id + " · State: " + row["state"].toString() + "\nSaved root: " + quotedLiteral(row["root"]);
        if (row["state"] == "checkout")
            text += "\nCheckout: " + quotedLiteral(row["checkout"]) + "\nRelative folder: " + (row["relative"] == "" ? "(root)" : quotedLiteral(row["relative"])) +
                    "\nCommon Git directory: " + quotedLiteral(row["common"]);
        else text += "\nNo verified checkout. This saved project stays separate.";
        details->setPlainText(text + "\nSuggested start only: " + quotedLiteral(row["start"]) + " · Project " + row["defaultProject"].toString());
    }

    void edited()
    {
        // A round trip to identical settings is still a new proposal.
        delete std::exchange(probe, nullptr);
        review.clear();
        setStage(Draft, "Showing previous groups. Preview the new rules before filtering or saving.");
    }

    void setStage(Stage next, const QString &message)
    {
        stage = next;
        mode->setEnabled(stage == Current || stage == Draft || stage == Checking);
        preview->setEnabled(stage == Draft);
        save->setEnabled(writable && stage == Current && !review.isEmpty() && settings() != original);
        cancel->setEnabled(stage != Saving);
        status->setText(message);
        selection();
        announce(status, message);
    }

    const QJsonObject instance;
    const QHash<QString, QString> roots;
    const bool writable;
    const QStringList guard;
    const QString machine = "Local · " + visibleMessage(QSysInfo::machineHostName());
    QComboBox *mode = new QComboBox, *exception = new QComboBox;
    QPushButton *preview = new QPushButton("&Preview"), *apply = new QPushButton("&Filter originals"),
                *cancel = new QPushButton("Cancel"), *save = new QPushButton("&Save on device");
    QLabel *status = new QLabel;
    QTreeWidget *rows = new QTreeWidget;
    QPlainTextEdit *details = new QPlainTextEdit;
    ButtonActivation activation{this};
    VisibleChoice choice{rows, activation};
    Stage stage = Loading;
    QObject *probe = nullptr;
    QJsonObject original, exceptions;
    QJsonValue revision;
    QString pin, review;
};
