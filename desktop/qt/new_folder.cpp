#include "start_folder.h"
#include "list_activation.h"
#include "arrange.h"
#include "fetch.h"
#include "search.h"
#include "managed_budget.h"
#include "quoted_literal.h"

#include "folder_browse.h"
#include "folder_creation.h"
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QRadioButton>
#include <QScreen>
#include <QScrollArea>

namespace {
struct FolderPlan {
    SplitPlan split;
    QString project, root;
    TabDelivery delivery = TabDelivery::Enter;
    ScratchFolder scratch;
};

class NewFolder final : public QDialog {
public:
    NewFolder(QWidget *parent, const QJsonObject &layout, const QString &space, const Ticket &origin,
              StartTab start, const FolderPlan &source)
        : QDialog(parent), owner(layout["instance"].toObject()), revision(layout["revision"].toString()),
          space(space), project(source.project), root(source.root), origin(origin), start(std::move(start))
    {
        const auto &plan = source.split;
        const auto &scratch = source.scratch;
        const auto delivery = source.delivery;
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("newFolder");
        const bool split = !plan.anchor.isEmpty();
        const bool published = !scratch.operation.isEmpty();
        setWindowTitle(published ? "New scratch tab" : !project.isEmpty() ? "Capped project shell" :
                       split ? "Split pane in folder" : "New tab in folder");
        resize(680, qMin(screen()->availableGeometry().height() - 64, split ? 700 : 620));
        auto *outer = new QVBoxLayout(this);
        outer->setContentsMargins(18, 16, 18, 16);
        auto *scroll = new QScrollArea;
        scroll->setFrameShape(QFrame::NoFrame);
        scroll->setWidgetResizable(true);
        auto *form = new QWidget;
        auto *box = new QVBoxLayout(form);
        scroll->setWidget(form);
        outer->addWidget(scroll, 1);
        box->setContentsMargins(0, 0, 0, 0);
        box->setSpacing(10);
        auto *label = new QLabel("Host · " + QSysInfo::machineHostName() +
                                 (project.isEmpty() ? " · New plain shell" : " · Capped project shell"));
        label->setTextFormat(Qt::PlainText);
        label->setStyleSheet("font-size: 17px; font-weight: 600");
        box->addWidget(label);
        if (split) {
            placement = {plan.anchor, plan.side, origin.revision};
            expected = {{"tab", origin.tab}, {"anchor", origin.target}, {"side", plan.side}, {"expected", origin.revision}};
            auto *destination = new QLabel((plan.floating ? QString("Float here · Dock ") : QString("Split ")) +
                plan.side + " · Local dock share " + QString::number(plan.percent) + "%\nTab " + origin.tab + "\nPane " + plan.anchor);
            destination->setTextFormat(Qt::PlainText);
            destination->setObjectName("folderDestination");
            box->addWidget(destination);
            create->setText("&Open new pane");
        }
        auto *sources = new QWidget;
        auto *choices = new QVBoxLayout(sources);
        choices->setContentsMargins(0, 0, 0, 0);
        box->addWidget(sources);
        inherit->setObjectName("folderCurrent");
        inherit->setEnabled(!origin.task.isEmpty());
        foreground->setObjectName("folderForeground");
        foreground->setEnabled(inherit->isEnabled());
        auto *chosen = new QRadioButton("&Choose a directory");
        chosen->setObjectName("folderChoose");
        choices->addWidget(inherit);
        choices->addWidget(foreground);
        preferred->setObjectName("folderPreferred");
        preferred->hide();
        choices->addWidget(preferred);
        choices->addWidget(chosen);
        auto *pathLine = new QHBoxLayout;
        path->setObjectName("newFolderPath");
        path->setAccessibleName(split ? "Directory for new pane" : "Directory for new tab");
        path->setPlaceholderText("Relative paths start at " + QDir::homePath());
        auto *browse = new QPushButton("Browse…");
        browse->setAutoDefault(false);
        pathLine->addWidget(path, 1);
        pathLine->addWidget(browse);
        choices->addLayout(pathLine);
        if (project.isEmpty() && !split && !published) {
            auto *scratch = new QPushButton("New scratch…");
            scratch->setObjectName("newScratch");
            scratch->setAutoDefault(false);
            pathLine->addWidget(scratch);
            activation.bind(scratch, [this, chosen, scratch] {
                invalidate();
                auto *layer = new FolderCreation(this, owner, FolderCreation::Scratch, [this, chosen](const QString &folder, const QString &operation) {
                    chosen->setChecked(true);
                    path->setText(folder);
                    scratchOperation = operation;
                    invalidate();
                    review->setFocus();
                });
                connect(layer, &QDialog::rejected, this, [this, scratch] {
                    if (QApplication::activeModalWidget() == this) scratch->setFocus();
                });
            });
        }
        if (!project.isEmpty()) {
            sources->hide();
            sources->setEnabled(false);
            review->setText("&Review limits");
            auto *binding = new QLabel("Project " + project);
            binding->setTextFormat(Qt::PlainText);
            box->addWidget(binding);
        }
        limits = new ManagedBudgetEditor(review, [this, split] {
            const bool enabled = limits->limited();
            create->setText(split ? (enabled ? "&Open capped pane" : "&Open new pane")
                                  : (enabled ? "&Open capped tab" : "&Open new tab"));
            invalidate();
        });
        box->addWidget(limits);
        details->setObjectName("newFolderDetails");
        details->setAccessibleName("Reviewed shell and directory");
        details->setTabChangesFocus(true);
        details->setReadOnly(true);
        details->setMinimumHeight(7 * details->fontMetrics().lineSpacing() + 32);
        box->addWidget(details, 1);
        auto *note = new QLabel(project.isEmpty()
            ? "Only the folder is reused. The new shell has no project binding and uses the host shell’s normal startup files. "
              "No terminal input, program or project setup is copied."
            : "The new shell stays bound to this project, at its saved root. The host shell’s startup files still apply. "
              "No terminal input or project setup is copied.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *background = !split && !origin.tab.isEmpty() ? new BackgroundTab(activation) : nullptr;
        if (background) outer->addWidget(background);
        if (delivery == TabDelivery::Background)
            outer->addWidget(new QLabel("Background tab · No input requested. Reminder stays in Operations."));
        auto *buttons = new QHBoxLayout;
        auto *cancel = new QPushButton("Cancel");
        cancel->setAutoDefault(false);
        review->setObjectName("newFolderReview");
        create->setObjectName("newFolderCreate");
        review->setAutoDefault(false);
        create->setAutoDefault(false);
        buttons->addWidget(review);
        buttons->addStretch();
        buttons->addWidget(cancel);
        buttons->addWidget(create);
        outer->addLayout(buttons);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        for (auto *choice : {inherit, foreground, preferred, chosen})
            connect(choice, &QRadioButton::toggled, this, [this, browse, chosen](bool checked) {
                if (!checked) return;
                browse->setEnabled(chosen->isChecked());
                path->setEnabled(chosen->isChecked());
                invalidate();
            });
        connect(path, &QLineEdit::textChanged, this, [this] {
            scratchOperation.clear();
            invalidate();
        });
        connect(path, &QLineEdit::returnPressed, review, &QPushButton::click);
        connect(browse, &QPushButton::clicked, this, [this] { browseStartingFolder(this, path); });
        connect(review, &QPushButton::clicked, this, &NewFolder::inspect);
        connect(review, &QPushButton::clicked, this, [this, scroll] { scroll->ensureWidgetVisible(details); });
        activation.bind(create, [this, background, delivery] {
            if (proposal.isEmpty())
                return;
            const auto choice = background ? background->delivery() : delivery;
            auto args = std::move(proposal);
            auto launch = std::move(this->start);
            auto *catalog = !this->project.isEmpty() && placement.isEmpty() ? qobject_cast<QDialog *>(parentWidget()) : nullptr;
            if (acceptLayer(this, catalog)) launch(std::move(args), choice);
        });
        // Direct scratch entry is a receipt handoff, not an editable path.
        // Never let a late starting-folder preference replace this source.
        if (published) {
            sources->hide();
            path->setText(scratch.path);
            scratchOperation = scratch.operation;
            invalidate();
            review->setFocus();
            open();
            return;
        }
        if (!project.isEmpty()) {
            limits->requireLimits();
            invalidate();
            open();
            return;
        }
        sources->setEnabled(false);
        limits->setEnabled(false);
        review->setEnabled(false);
        create->setEnabled(false);
        details->setPlainText("Checking this device’s starting folder…");
        open();
        fetch(this, {"starting-folder"}, [this, sources, chosen](const QJsonObject &data) {
            sources->setEnabled(true);
            limits->setEnabled(true);
            const auto mode = data["mode"].toString();
            if ((mode == "home" || (mode == "fixed" && data["cwd"].toString().startsWith('/'))) &&
                !data["revision"].toString().isEmpty()) {
                preference = data["revision"].toString();
                preferred->setText(mode == "home" ? "&Home directory · This device" : "&Fixed folder · This device");
                saved = mode == "home" ? QDir::homePath() : data["cwd"].toString();
                preferred->show();
                preferred->setChecked(true);
            } else if (mode == "pane" && inherit->isEnabled()) {
                inherit->setChecked(true);
            } else {
                chosen->setChecked(true);
                if (mode != "pane")
                    details->setPlainText("Saved preference unavailable. Select a source or enter an existing directory. Nothing started.");
            }
            if (path->isEnabled()) path->setFocus();
            else review->setFocus();
        });
    }

private:
    void invalidate()
    {
        activation.cancel();
        ++generation;
        proposal.clear();
        create->setEnabled(false);
        if (!limits->valid()) {
            review->setEnabled(false);
            details->setPlainText(ManagedBudgetEditor::guidance());
            return;
        }
        if (!project.isEmpty()) {
            review->setEnabled(limits->limited());
            details->setPlainText((root.isEmpty() ? QString() : "Selected root: " + quotedLiteral(root) + '\n') +
                                  "Review the project root and limits before starting a shell.");
            return;
        }
        if (preferred->isChecked()) {
            review->setEnabled(true);
            details->setPlainText("Starting folder: " + quotedLiteral(saved) + "\nReview to check this folder on the local machine.");
            return;
        }
        review->setEnabled(inherit->isChecked() || foreground->isChecked() ||
                           (!path->text().isEmpty() && !path->text().contains(QChar::Null)));
        details->setPlainText(foreground->isChecked()
            ? "Review the separate foreground group leader’s local folder. Other pipeline members may use different folders."
            : inherit->isChecked() ? "Review the original process’s folder. If a separate foreground tool is visible, compare both folders."
            : !scratchOperation.isEmpty() ? "Scratch folder created: " + quotedLiteral(path->text()) +
              "\nReview its identity and shell before opening. Cancelling keeps the folder."
            : "Review the resolved directory before starting a new shell.");
    }

    void inspect()
    {
        invalidate();
        review->setEnabled(false);
        details->setPlainText("Checking the original desk and directory…");
        const auto source = !project.isEmpty() ? QStringList{"--project", project} :
            preferred->isChecked() ? QStringList{"--preferred", preference} : (inherit->isChecked() || foreground->isChecked())
            ? QStringList{foreground->isChecked() ? "--foreground" : "--from", "task:" + origin.task,
                          "--target", QString::fromUtf8(QJsonDocument(origin.target).toJson(QJsonDocument::Compact))}
            : !scratchOperation.isEmpty() ? QStringList{"--scratch", scratchOperation, path->text()}
            : QStringList{"--cwd", path->text()};
        const auto request = limits->options() + placement + source;
        const auto args = QStringList{"directory-review", space} + request +
            QStringList{"--instance", owner["boot"].toString(), owner["keeper"].toString()};
        fetch(this, args, [this, request, issued = generation](const QJsonObject &data) {
            if (issued != generation || !isVisible()) return;
            review->setEnabled(true);
            const auto token = data["review"].toString();
            const auto mode = hostShellMode(data);
            if (data["shell"].isObject() && mode.isEmpty()) {
                details->setPlainText(hostShellIssue(data) + "\nCheck SHELL and review again. Nothing started.");
                return;
            }
            if (preferred->isChecked() ? data["preference"] != preference : data.contains("preference")) {
                details->setPlainText("Cannot verify the saved folder or preference. Choose another source or reopen Starting folder in Workspace settings. Nothing started.");
                return;
            }
            const auto leader = data["leader"].toObject();
            const bool tool = foreground->isChecked();
            const bool current = inherit->isChecked() || tool;
            const auto job = leader["foreground"].toObject();
            const bool scratch = !current && !preferred->isChecked() && !scratchOperation.isEmpty();
            if (scratch ? data["cwd"] != path->text() || data["scratch"] != scratchOperation : data.contains("scratch")) {
                details->setPlainText("Cannot verify the original scratch folder. Check the receipt and path. Nothing started.");
                return;
            }
            if (tool && (job["pid"].toInteger() <= 0 || job["pid"] == leader["pid"] || job["startedTicks"].toString().isEmpty())) {
                details->setPlainText("Cannot verify a separate foreground tool’s local folder on this pane. Review again or choose another source. Nothing started.");
                return;
            }
            if (!project.isEmpty() && (!limits->limited() || data["project"] != project || (!root.isEmpty() && data["cwd"] != root))) {
                details->setPlainText("Cannot verify the selected project or its limits. Refresh Projects and check the saved root and managed shell support. Nothing started.");
                return;
            }
            if (!limits->matches(data)) {
                details->setPlainText("Cannot verify the requested limits on this desk. Check managed shell support and the starting folder. Nothing started.");
                return;
            }
            if ((project.isEmpty() && data.contains("project")) || token.size() != 64 || data["instance"] != owner ||
                data["layout"] != revision || data["space"] != space ||
                (placement.isEmpty() ? data.contains("placement") : data["placement"] != expected) ||
                !data["cwd"].toString().startsWith('/') || mode.isEmpty() ||
                (current ? (!tool && leader.contains("foreground")) || leader["pid"].toInteger() <= 0 ||
                    leader["task"] != origin.task || leader["target"] != origin.target || leader["tab"] != origin.tab ||
                    leader["tabRevision"] != origin.revision : !data["leader"].isNull())) {
                details->setPlainText("Cannot verify this directory on the original desk. Check the pane and Host settings, choose an accessible folder or refresh the desk. Nothing started.");
                return;
            }
            QString text;
            if (limits->limited()) text = managedBudgetText(data["budget"].toObject()) + '\n';
            text += "Folder: " + quotedLiteral(data["cwd"]) + "\nShell: " + quotedLiteral(data["program"]) + " · " + mode +
                "\nSpace: " + quotedLiteral(data["spaceName"]) + " · " + space;
            if (scratch) text += "\nScratch · " + scratchOperation + " · Files stay on disk after closing";
            if (current) {
                text += (tool ? "\nUsing foreground group leader · PID " : "\nUsing original process · PID ") +
                        QString::number((tool ? job : leader)["pid"].toInteger());
                const auto other = data["otherProcess"].toObject();
                if (other["pid"].toInteger() > 0 && other["cwd"].toString().startsWith('/'))
                    text += (tool ? "\nOriginal process · PID " : "\nForeground group leader · PID ") +
                            QString::number(other["pid"].toInteger()) + ": " + quotedLiteral(other["cwd"]);
                else if (tool)
                    text += "\nOriginal process folder unavailable";
                text += "\nPane: " + origin.pane() + "\nTask: " + origin.task;
            }
            details->setPlainText(text);
            proposal = request + QStringList{"--review", token};
            create->setEnabled(true);
        });
    }

    const QJsonObject owner;
    const QString revision, space, project, root;
    const Ticket origin;
    StartTab start;
    QStringList placement, proposal;
    QJsonObject expected;
    quint64 generation = 0;
    QRadioButton *inherit = new QRadioButton("Original &process in this pane");
    QRadioButton *foreground = new QRadioButton("&Foreground tool (separate group leader)");
    QRadioButton *preferred = new QRadioButton;
    QString preference, saved, scratchOperation;
    QLineEdit *path = new QLineEdit;
    ManagedBudgetEditor *limits;
    QPlainTextEdit *details = new QPlainTextEdit;
    QPushButton *review = new QPushButton("&Review folder");
    QPushButton *create = new QPushButton("&Open new tab");
    ButtonActivation activation{this};
};
} // namespace

QDialog *newPaneInFolder(QWidget *parent, const QJsonObject &layout, const Ticket &origin, const SplitPlan &plan,
                         const QString &project, StartTab start)
{
    auto *dialog = new NewFolder(parent->window(), layout, origin.space, origin, std::move(start), {.split = plan, .project = project});
    QObject::connect(dialog, &QDialog::rejected, parent, [parent] { parent->setFocus(); });
    return dialog;
}

void newProjectTab(QDialog *catalog, const QJsonObject &layout, const QString &space, const QString &project,
                   const QString &root, TabDelivery delivery, StartTab start)
{
    new NewFolder(catalog, layout, space, {}, std::move(start), {.project = project, .root = root, .delivery = delivery});
}

void newTabInFolder(QWidget *parent, const QJsonObject &layout, const QString &space, const Ticket &origin,
                    const ScratchFolder &scratch, StartTab start)
{
    new NewFolder(parent, layout, space, origin, std::move(start), {.scratch = scratch});
}
