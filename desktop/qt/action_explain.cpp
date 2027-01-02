#include "method_scope.h"
#include "list_activation.h"
#include "palette.h"

#include <QApplication>
#include <QClipboard>
#include <QDialog>
#include <QJsonArray>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QVBoxLayout>

namespace {
// Describe the route, not an invented receipt. Several commands open a
// chooser; a later choice can have a different operation and event.
struct Effect {
    QString target;
    QStringList methods;
    QString event, undo;
    QString example = {};
};

Effect effect(const QString &id, bool setting, const ActionScope &scope, const QJsonObject &cut)
{
    const auto &t = scope.ticket;
    const auto pane = t.task.isEmpty() ? QString("No active pane") : "Pane " + t.pane();
    const auto tab = t.tab.isEmpty() ? QString("No active tab") : "Tab " + t.tab;
    const auto space = "Space " + t.space;
    const QString none = "None. Opening this view creates no shared operation.";
    const QString close = "Close the view. Any later action has its own checks.";
    const QString launch = "No launch undo. Closing a window only detaches. Stopping a job requires a separate review.";
    if (setting || id == "settings.open")
        return {"Local profile", {}, "None. Opening Settings does not write the file.",
                "Discard the draft before applying. Restoring a saved value needs another reviewed change."};
    if (id == "keyboard.help")
        return {"This window’s active shortcuts", {}, "No action runs. Searching and checking keys do not send terminal input.", close};
    if (id == "keyboard.recover")
        return {"This window’s shortcuts", {}, "None. No profile write.", "Switch back in this window; profile shortcuts need a valid mapping."};
    if (id == "guide")
        return {"Local practice desk", {}, none, "Leave the guide. Practice never moves a live job."};
    if (id == "tab.rename")
        return {tab + " · This window", {}, "None. Neither a label nor an icon is an address.", "Rename again, clear the label to follow the pane alias or program title, or choose No icon."};
    if (id == "pane.alias")
        return {pane + " · This window", {}, "None. A private alias changes neither the shared purpose nor the address.",
                "Clear the alias to follow the program title. A fixed tab name still takes precedence."};
    if (id == "completed")
        return {"This keeper’s layout tasks, including parked and removed panes", {"tab.inspect", "program.timeline", "task.resolve"},
                "No shared change. Private OSC 7501 results, not proof of success. Preview leaves receipts alone. Open turn checks the exact result and records a read mark on this device only.",
                "Use Mark unread on the same result. No message, acknowledgment or approval goes to a program."};
    if (id == "activity")
        return {"All local tabs and programs", {"events.subscribe", "program.reports", "program.timeline", "program.reporter", "program.evidence", "program.screen_hint", "run.processes", "pane.retention", "task.references", "layout.find_task", "gents.link", "gents.link_check", "gents.continuation"},
                "Opening reads jobs and personal lists. Clear drained affects this window; Put away changes the device list after review. What stays checks retained rows and saved references, not contents. Program reports are private terminal claims. Turn timeline reads root changes, not verified outcomes. Reporter history can reveal messages and claimed session IDs. Check foreground reads process names. Explain status compares claims; Inspect live bottom checks for uncertain screen hints once. Linked history reads one Gents reference. Manual continuation checks the recorded request and current session without running a command. OMP history reads a chosen local file; reviewed references are encrypted on this device, not shared with the task.", close};
    if (id == "resources")
        return {"All local layout tasks · Temporary shells excluded", {"run.resources", "pane.retention"},
                "None. Reads process and terminal counters, not terminal text. Memory can include shared pages.", close};
    if (id == "operations")
        return {"Local reservations and reminders", {"operation.pending"}, none, close, "operation.pending"};
    if (id == "describe")
        return {"Negotiated methods · Local", {"describe"}, none, close, "describe"};
    if (id == "attention.next")
        return {"Oldest active question across local Gents sessions · Not just this pane",
                {"gents.inbox", "gents.origin", "gents.question"},
                "None. Checks question metadata and local snoozes once. Selects a route, not private text. The example lists all open questions before snoozes.",
                "Close the Inbox. No read marks, answers or dismissals.", "gents.inbox"};
    if (id == "gents.gather")
        return {"All Gents pins in this window", {"gents.read", "gents.session_links"},
                "Checks local session metadata. No message, terminal, control request or new session.",
                "Release returns to this desk. Links added to Focus stay in this window.", "gents.read"};
    if (id == "focus")
        return {"This window’s read-only Gents links", {}, "No shared edit or terminal attachment. Refresh checks local session metadata separately.",
                "Exit returns home and keeps links. Remove and Clear never end a session."};
    if (id == "gents.inbox")
        return {"All sessions visible to the configured local Gents client · Not just this pane",
                {"gents.inbox", "gents.origin", "gents.question", "gents.question_state"},
                "None. Opening checks open questions, not their text. Find linked tasks checks one question against saved references, including earlier keepers. It never picks a pane. Read private question is separate.",
                "Close the view. No answers, approvals or dismissals. Snoozes affect only this device.", "gents.inbox"};
    if (id == "programs.available")
        return {"Local client · Host commands", {"gents.adapter"},
                "Opening checks client PATH only. Checking the Gents adapter is separate. Saved programs can prompt for your login keyring; reviewed changes affect encrypted presets on this device. No sign-in, launch or session lookup.",
                "Close the view. Copying a path replaces the clipboard. Removing a preset does not uninstall or stop the program.", "gents.adapter"};
    if (id == "gents.read")
        return {"Configured local Gents client · No session chosen",
                {"gents.adapter", "gents.runtime", "gents.read", "gents.continuation", "gents.updates", "gents.queue", "gents.questions", "gents.inbox"},
                "None. Check adapter inspects local files without running Gents. Check runtime reads readiness without sessions. Read sessions lists metadata. Inspect exact session before opening its history, queue or questions. Manual continuation checks private paths and can copy a command, not run it. Question Inbox spans sessions.",
                "Close the view. Read marks are explicit and local. Opening does not send messages or change the queue.", "gents.adapter"};
    if (id == "files.open" || id == "review.open") {
        const auto target = !scope.inspectorPin.isEmpty() ? "Pinned project " + scope.inspectorPin :
            pane + (scope.project.isEmpty() ? QString(" · No saved project") : " · Project " + scope.project);
        if (id == "files.open")
            return {target, {}, "Lists one folder at a time. Reading file contents requires a separate action.", "Toggle Files again to close the panel."};
        return {target, {}, "Read-only Git snapshots. Text and diffs require a separate selection.", "Toggle Changes again to close the panel."};
    }
    if (id == "recovery.focus")
        return {pane + " · This device", {"task.resolve", "output.wait"},
                "Opening checks the private startup choice. Saving can include a PTY byte count and Review coordinates. No text or input grant is stored.",
                "Replace or forget the choice in Data health. A matching live pane opens without requesting input.", "task.resolve"};
    if (id == "recovery.folder")
        return {pane + " · Original task and run", {"layout.folder"},
                "Opening reads only the saved reference. Review checks the leader’s current directory. Save records a private operation, not a launch.",
                "Cancel before saving. The reference is permanent and does not follow later directory changes.", "layout.folder"};
    if (id == "recovery.text")
        return {pane + " · This device", {"pane.capture", "pane.history"},
                "Preview reads private text. Only confirmation saves a local encrypted snapshot. No upload or automatic expiry.",
                "Close before saving or discard the snapshot in Data health. Separate copies are not removed.", "pane.capture"};
    if (id == "projects")
        return {"Local catalog · Launch destination: " + space, {"project.inspect"}, none, close, "project.inspect"};
    if (id == "map")
        return {"Session Map on this device · No bookmark chosen", {"tab.inspect", "task.resolve", "gents.read", "gents.updates", "gents.request_check"},
                "No shared event. Opening reads the local library, not a provider. Import and bookmark changes use a reviewed library revision, not a keeper operation. Focus verifies an existing terminal without requesting control. Gents checks metadata; reading text is separate.",
                "Cancel before saving. Import adds entries without changing the source. Forget removes a private bookmark, not the entry. Back returns after a terminal jump."};
    if (id == "parked")
        return {"Held tabs across local spaces", {"tab.inspect"}, none, close};
    if (id == "refresh")
        return {"This desk and its profile", {"tab.inspect"}, "No shared layout edit. A refresh may reconnect views.",
                "No automatic rollback. Refresh does not replay requests."};
    if (id == "task.switch" || id == "project.switch")
        return {id == "project.switch" ? "Open tasks in project " + scope.project : QString("Open tasks across local spaces"),
                {"task.search", "tab.inspect"},
                "Preview the previous task if it matches. Space and project filters apply to this switch only. Jump rechecks the selected pane. No launch or input request.",
                "Escape cancels. Back returns to the original visit after a jump."};
    const bool byPane = id == "pane.last" || id == "pane.next" || id == "pane.previous";
    const bool byTab = id == "tab.next" || id == "tab.previous" || id == "tab.last" || id == "tab.recent" ||
                       (id.startsWith("tab.") && id.size() == 5 && id.back().isDigit());
    const bool byTask = id == "task.next" || id == "task.previous" || taskPosition(id);
    const bool returning = id == "task.last" || id.startsWith("navigation.");
    if ((byPane || byTab || byTask || returning) && cut["active"].toBool() && cut["ownerUnavailable"].toBool())
        return {space + " · " + tab + " · " + pane + "\nTerminal owner unavailable · No exit inferred.",
                {"tab.inspect", "task.resolve"},
                "Opens read-only recovery details for this run instead of switching panes. No input request, restart or shared edit.",
                returning ? "Close the details. Taking this route uses the return point; closing does not put it back." :
                            "Close the details. The current visit and navigation history stay in place."};
    if (byPane) {
        if (t.task.isEmpty()) return {id == "pane.last" ? "No previous pane available in this tab" :
                                                          "No other unminimized pane in this tab", {}, none, close};
        const auto undo = id == "pane.last" ? "Use Last pane again to return. A minimized or moved pane drops out of the pair." :
            "Next and Previous wrap in layout order, skipping minimized panes. Reverse the step to return in an unchanged layout.";
        return {tab + " · " + pane, {"tab.inspect", "task.resolve"},
                "Rechecks the original tab and pane. This window only. No layout edit, launch or input request.", undo, "task.resolve"};
    }
    if (id == "tab.recent") {
        if (t.task.isEmpty()) return {"No previous tab with the same selected pane in this space", {}, none, close};
        return {space + " · " + tab + " · " + pane, {"tab.inspect", "task.resolve"},
                "This window’s last different tab in this space. Rechecks its selected pane, not its strip position. No input request or recovery.",
                "Repeat to switch back, or use Back to return to the original pane.", "task.resolve"};
    }
    if (byTab) {
        if (t.task.isEmpty()) return {"No other open tab at this position in this space", {}, none, close};
        return {space + " · " + tab + " · " + pane, {"tab.inspect", "task.resolve"},
                "This window’s strip order, including local pins. Rechecks the selected pane and shared layout. No input request, launch or shared edit.",
                "Use Back to return to the original pane.", "task.resolve"};
    }
    if (byTask) {
        if (t.task.isEmpty()) return {taskPosition(id) ? "No other open task at this position from here" :
                                                       "No other open task from this location", {}, none, close};
        return {space + " · " + tab + " · " + pane, {"tab.inspect", "task.resolve"},
                "This window only. Rechecks shared layout order across local spaces. No input request, launch or shared edit.",
                "Use Back to return to the original pane.", "task.resolve"};
    }
    if (returning) {
        const auto inactive = cut["inactive"].toObject();
        if (!inactive.isEmpty()) {
            const auto state = inactive.begin().key();
            const auto operation = inactive.begin().value().toString();
            const auto placement = state == "removed" ? "Pane removed · Original placement" :
                                   state == "ended" ? "Tab ended" : "Tab parked";
            return {pane + " · " + placement + "\nOperation " + operation,
                    {"pane.capture", "pane.history"},
                    "No new event. Returning opens read-only retained output if available, not a live tab or a replacement job.",
                    state == "parked" ? "Close the reader. Recovering the tab requires its exact hold in Parked." :
                    "Close the reader. The original action is irreversible. No program restarts.", "pane.capture"};
        }
        return {t.space.isEmpty() ? "No saved destination" : t.task.isEmpty() ? "Empty " + space : "Destination: " + pane,
                {"tab.inspect"}, "No shared layout edit. The destination is checked again before jumping.",
                id == "navigation.back" ? "Use Forward if still available." : "Use Back if still available."};
    }
    if (id == "space.rename")
        return {space + " · All windows on this keeper", {"space.rename"},
                "space_renamed after confirmation. No names in the event. No task, placement or grant changes.",
                "Rename again against the current layout. The earlier name may no longer be available."};
    if (id == "space.new")
        return {"Local keeper · New name pending", {"space.create", "space.open", "operation.receipt"},
                "space_created after creation. An optional shell has a separate opened event and operation. Background creation records the submitted name on this device and does not enter the space.",
                "No automatic undo. Creating the space does not prove a shell started. Dismissing a submission never stops work."};
    if (id == "tab.all" || id == "tab.panes")
        return {id == "tab.panes" ? tab + " · Open panes in this space" : QString("Local keeper · All spaces"), {"task.search", "tab.inspect"},
                "No event for browsing. Jump checks the selected pane and tab again. No input or size control requested.",
                "Escape cancels. After a jump, use Back to return to the original location."};
    if (id == "tab.picker")
        return {space + " · Choose a tool", {"space.open", "program.tab", "program.script", "shell.directory", "shell.managed", "run.managed", "project.open"},
                "No event for browsing. Only starting a shell or confirming a reviewed program creates a tab and records opened. Program arguments may be visible to other processes.", launch};
    if (id == "tab.folder")
        return {space + " · Host folder pending", {"shell.directory", "space.open", "operation.finish", "shell.managed", "run.managed"},
                "opened after the reviewed launch. The current pane can supply a folder; it is not replaced. Optional memory limits apply only to the new workload.", launch};
    if (id == "tab.move")
        return {tab + " · Destination space pending", {"tab.move"}, "moved after review. All panes stay on this keeper.",
                "Moving back needs a new review against current revisions."};
    if (id == "tab.close")
        return {tab + " · All panes", {"tab.edit", "tab.inspect"}, "changed with a hold after parking. A review deadline never sends a signal.",
                "Recover this exact tab from Parked with its original hold and current revision. Recovery does not restart jobs.", "tab.inspect"};
    if (id == "run.stop")
        return {pane + " · One verified leader", {"run.stop"}, "signal records a stop result, not proof of exit or output drain.",
                "A delivered signal cannot be recalled. Never repeat an uncertain request."};
    if (id == "pane.close")
        return {pane + " · All windows", {"pane.close"}, "closed on removal. Requires exit and drained output; no signal.",
                "No undo. Retained output remains read-only for the life of the keeper."};
    if (id == "pane.rotate")
        return {tab + " · Shared layout", {"pane.arrange", "pane.arrange_group", "pane.arrange_history"}, "rearranged on commit. The event does not contain the previous layout.",
                "Review shared Undo or Redo on this tab if available. A later edit may replace that history.", "pane.arrange"};
    if (id == "pane.transfer")
        return {pane + " · Destination tab pending", {"pane.transfer"}, "transferred for each tab under one operation. The same job continues.",
                "Reposition with a new review. A retired tab ID cannot be reused.", "pane.transfer"};
    if (id.startsWith("split.")) {
        const bool window = id == "split.window";
        const auto edge = window ? QString("Float here · Check the shared dock side in Split") :
            scope.incomingSide.isEmpty() ? QString("No split available here.") : "Incoming side: " + scope.incomingSide +
                (id == "split.best" ? " · Best fit when Actions opened, using this window’s docked layout." : "");
        const auto anchor = "Anchor: " + pane + (scope.project.isEmpty() ? QString() : " · Project " + scope.project) + "\n" + edge;
        if (!scope.hostAllowed)
            return {anchor, {"pane.transfer"}, "transferred for both tabs after review. No new shell. Choose the source in Open here → Existing tab.",
                    "Moving back needs another review; retired tabs cannot be restored."};
        QStringList choices{"pane.transfer", "pane.split", "program.split", "program.tab", "program.script", "space.open", "shell.directory"};
        if (scope.project.isEmpty())
            choices << "shell.split_directory" << "shell.managed" << "run.managed";
        else
            choices << "project.open";
        return {anchor, choices,
                "opened for a shell or reviewed program, or transferred for both tabs when moving an existing pane. Program arguments may be visible to other processes.",
                launch + " Moving back needs another review; retired tabs cannot be restored.",
                window || scope.incomingSide.isEmpty() ? "" : "pane.split"};
    }
    if (id == "pane.share" || id == "pane.equalize" || id == "pane.emphasize")
        return {(id == "pane.emphasize" ? pane : tab) + " · This window" + (id == "pane.share" ? " · Divider pending" : ""),
                {"task.resolve", "terminal.resize"},
                "Confirmation rechecks the original tab. Show operation → Window lists the last local divider edit. No shared layout event. A terminal set to fit here may resize for everyone and produce a program event.",
                "Use Undo sizes before another divider, tiling or visibility change. Undo may resize again; it cannot undo a program’s response."};
    if (id == "pane.undoSizes")
        return {tab + " · This window", {"terminal.resize"},
                "Restores previous divider sizes. Only terminals listed in the original review with the same size grant and automatic fitting on may resize for everyone and produce a program event.",
                "No redo. Check Show operation → Window for the local result. Adjust dividers again in this window."};
    if (id.startsWith("pane.")) {
        const bool all = id == "pane.restoreAll" || id == "pane.minimizeAll";
        QString undo;
        if (id == "pane.restoreAll" || id == "pane.moveFloat")
            undo = "Adjust the view again. There is no shared layout history for this change.";
        else if (id.startsWith("pane.minimize"))
            undo = "Restore panes from this window’s tray.";
        else
            undo = "Toggle the view again in this window.";
        return {(all ? tab : pane) + " · This window", {},
                "No shared layout event. A separate size change can produce a program observation.", undo};
    }
    return {"Not described", {}, "Unknown", "Check the action before continuing."};
}

class Explanation final : public QDialog {
public:
    Explanation(QWidget *parent, const DeskCommand &command, bool setting, ActionScope scope)
        : QDialog(parent), scope(std::move(scope)), id(command.id), setting(setting)
    {
        setObjectName("actionExplanation");
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setWindowTitle("Explain · " + command.title);
        resize(730, 550);
        auto *layout = new QVBoxLayout(this);
        auto *heading = new QLabel;
        heading->setTextFormat(Qt::PlainText);
        heading->setWordWrap(true);
        heading->setObjectName("explainHeading");
        heading->setText(command.title + (command.shortcut.isEmpty() ? QString() : " · " + command.shortcut) +
                         (command.available ? "" : " · Unavailable here") + (this->scope.readOnly ? " · Read-only window" : "") +
                         "\n" + command.detail);
        layout->addWidget(heading);
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        details->setObjectName("explainDetails");
        details->setAccessibleName("Target, event, undo and operation limits");
        layout->addWidget(details, 1);
        status->setObjectName("explainStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        layout->addWidget(status);
        auto *footer = new QHBoxLayout;
        layout->addLayout(footer);
        footer->addStretch();
        refresh->setObjectName("explainRefresh");
        copy->setObjectName("explainCopy");
        auto *close = new QPushButton("Close");
        for (auto *button : {refresh, copy, close}) {
            button->setAutoDefault(false);
            footer->addWidget(button);
        }
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        activation.bind(refresh, [this] { load(); });
        activation.bind(copy, [this] {
            QApplication::clipboard()->setText(example);
            status->setText(id == "map" && !this->setting ? "Local library command copied, not run. Output can include private names and IDs." :
                            "Read or preview command copied, not run. It includes private identifiers.");
        });
        open();
        details->setFocus();
        if (!setting && id.startsWith("agent.")) {
            refresh->hide();
            copy->hide();
            details->setPlainText("Target: " + command.detail +
                "\n\nOrder: Visible pins in this window, including the Needs you filter. Next and Previous wrap."
                "\nEvent: None. No session lookup, read mark, terminal input or control request."
                "\nUndo: Escape returns to the desk. The pin stays in the list.");
            status->setText("Local preview only. A changed order cancels the choice.");
        } else load();
    }

private:
    void load()
    {
        example.clear();
        copy->setEnabled(false);
        refresh->setEnabled(false);
        details->clear();
        status->setText("Checking the original keeper and layout…");
        discoverMethods(this, scope.instance, scope.ticket, [this](const QJsonObject &data) {
            refresh->setEnabled(true);
            const auto cut = data["scope"].toObject();
            const auto &ticket = scope.ticket;
            const auto inactive = cut["inactive"].toObject();
            const bool retained = !setting && (id == "task.last" || id.startsWith("navigation.")) &&
                cut["active"] == false && inactive.size() == 1 &&
                (inactive["parked"].isString() || inactive["ended"].isString() || inactive["removed"].isString());
            const bool verified = ticket.task.isEmpty() ? cut["empty"].toBool() : cut["active"].toBool() || retained;
            if (data.isEmpty() || (!ticket.space.isEmpty() && (cut["layoutRevision"] != scope.layoutRevision || !verified))) {
                status->setText("Scope unavailable. The host, layout or destination may have changed. Close and reopen Actions to select a fresh target.");
                return;
            }
            const auto info = data["description"].toObject();
            const auto methods = info["methods"].toArray();
            const auto route = effect(id, setting, scope, cut);
            QString text = "Target: " + route.target + "\n\nEvent: " + route.event + "\nUndo: " + route.undo;
            if (id == "map" && !setting) {
                example = "gentrix map list";
                text += "\n\nRead only · Local entries and bookmark types. No private destinations or availability check.\n" + example;
                copy->setEnabled(true);
            } else if (!route.example.isEmpty()) {
                const auto sample = data["examples"].toObject()[route.example].toObject();
                auto boundary = sample["boundary"].toString();
                if (route.example == "pane.split") {
                    // Discovery's example is always right. Use the chosen
                    // physical edge, never a label or shell substitution.
                    const auto request = sample["request"].toObject();
                    const auto tab = request["scope"].toObject()["tab"].toObject();
                    const auto preview = request["preview"].toObject();
                    if (request["capability"] == "pane.split" && request["version"] == 1 && tab["instance"] == scope.instance &&
                        tab["id"] == ticket.tab && preview["revision"] == ticket.revision && preview["kind"] == "split" &&
                        preview["anchor"] == ticket.pane()) {
                        example = "gentrix split-review " + ticket.tab + " " + ticket.revision + " " + ticket.pane() + " " +
                            scope.incomingSide + " --instance " + scope.instance["boot"].toString() + " " + scope.instance["keeper"].toString();
                        boundary = "New leaf only. No folder, program, divider size or input selected.";
                    }
                } else example = sample["command"].toString();
                if (!example.isEmpty()) {
                    text += "\n\nRead or preview only · " + boundary + "\n" + example;
                    copy->setEnabled(true);
                }
            }
            if (!route.methods.isEmpty()) {
                text += "\n\nRelated operations · Checked separately for each choice";
                for (const auto &name : route.methods) {
                    QJsonObject entry;
                    for (const auto &v : methods) {
                        if (v.toObject()["capability"] == name) {
                            entry = v.toObject();
                            break;
                        }
                    }
                    text += "\n" + name + " · ";
                    if (entry.isEmpty()) {
                        text += "Not negotiated";
                        continue;
                    }
                    if (entry["blocked"].toBool())
                        text += "Blocked by storage · ";
                    text += entry["effect"].toString() + "\n    " + entry["usage"].toString();
                }
            }
            text += "\n\nObserved context · Local keeper " + scope.instance["keeper"].toString();
            if (!ticket.space.isEmpty())
                text += "\nSpace " + ticket.space + " · Layout revision " + scope.layoutRevision;
            if (!ticket.task.isEmpty())
                text += "\nTab " + ticket.tab + " · Revision " + ticket.revision + "\ntask:" + ticket.task +
                        "\nPane " + ticket.pane() + " · Occupant " + ticket.target["occupant"].toString() +
                        "\nRun " + ticket.target["run"].toString() + " · Attempt " + ticket.target["attempt"].toString();
            const auto limits = info["limits"].toObject();
            text += QString("\nControl %1 bytes · Input %2 bytes · %3 outstanding")
                    .arg(limits["control"].toInt()).arg(limits["input"].toInt()).arg(limits["outstanding"].toInt());
            details->setPlainText(text);
            status->setText("Nothing run. This check grants no control. For actual events and operation IDs, use Activity → Watch.");
        });
    }

    ButtonActivation activation{this};
    const ActionScope scope;
    const QString id;
    const bool setting;
    QString example;
    QLabel *status = new QLabel;
    QPlainTextEdit *details = new QPlainTextEdit;
    QPushButton *refresh = new QPushButton("Refresh"), *copy = new QPushButton("Copy preview command");
};
} // namespace

void explainCommand(QWidget *parent, const DeskCommand &command, bool setting, ActionScope scope)
{
    new Explanation(parent, command, setting, std::move(scope));
}
