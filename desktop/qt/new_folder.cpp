#include "start_folder.h"
#include "list_activation.h"
#include "arrange.h"
#include "fetch.h"
#include "search.h"
#include "managed_budget.h"
#include "visible_message.h"

#include <QCheckBox>

#include <QFileDialog>
#include <QGridLayout>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QRadioButton>
#include <QScreen>
#include <QScrollArea>
#include <limits>

namespace {
class NewFolder final : public QDialog {
public:
    NewFolder(QWidget *parent, const QJsonObject &layout, const QString &space, const Ticket &origin,
              std::function<void(QStringList)> start, const SplitPlan &plan = {})
        : QDialog(parent), owner(layout["instance"].toObject()), revision(layout["revision"].toString()),
          space(space), origin(origin), start(std::move(start))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("newFolder");
        const bool split = !plan.anchor.isEmpty();
        setWindowTitle(split ? "Split pane in folder" : "New tab in folder");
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
        auto *label = new QLabel("Host · " + QSysInfo::machineHostName() + " · New plain shell");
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
        inherit->setObjectName("folderCurrent");
        inherit->setEnabled(!origin.task.isEmpty());
        auto *chosen = new QRadioButton("&Choose a directory");
        chosen->setObjectName("folderChoose");
        box->addWidget(inherit);
        box->addWidget(chosen);
        auto *pathLine = new QHBoxLayout;
        path->setObjectName("newFolderPath");
        path->setAccessibleName(split ? "Directory for new pane" : "Directory for new tab");
        path->setPlaceholderText("Relative paths start at " + QDir::homePath());
        auto *browse = new QPushButton("Browse…");
        browse->setAutoDefault(false);
        pathLine->addWidget(path, 1);
        pathLine->addWidget(browse);
        box->addLayout(pathLine);
        managed->setObjectName("folderManaged");
        box->addWidget(managed);
        auto *limits = new QWidget;
        auto *grid = new QGridLayout(limits);
        grid->setContentsMargins(0, 0, 0, 0);
        int column = 0;
        const auto field = [&](QLineEdit *entry, const QString &name, const QString &label) {
            entry->setObjectName(name);
            entry->setAccessibleName(label);
            auto *title = new QLabel(label);
            title->setBuddy(entry);
            grid->addWidget(title, 0, column);
            grid->addWidget(entry, 1, column++);
            connect(entry, &QLineEdit::textChanged, this, &NewFolder::invalidate);
            connect(entry, &QLineEdit::returnPressed, review, &QPushButton::click);
        };
        field(high, "folderHigh", "Reclaim at (MiB)");
        field(maximum, "folderMax", "Memory limit (MiB)");
        field(swap, "folderSwap", "Swap limit (MiB)");
        auto *warning = new QLabel("The shell and its children share the limits. Hitting the cap can end work. "
                                   "Zero disables swap. Requires user systemd and cgroup v2. No uncapped fallback.");
        warning->setObjectName("folderBudgetWarning");
        warning->setWordWrap(true);
        grid->addWidget(warning, 2, 0, 1, 3);
        limits->hide();
        box->addWidget(limits);
        connect(managed, &QCheckBox::toggled, this, [this, limits, split](bool enabled) {
            limits->setVisible(enabled);
            create->setText(split ? (enabled ? "&Open capped pane" : "&Open new pane")
                                  : (enabled ? "&Open capped tab" : "&Open new tab"));
            invalidate();
        });
        details->setObjectName("newFolderDetails");
        details->setAccessibleName("Reviewed shell and directory");
        details->setTabChangesFocus(true);
        details->setReadOnly(true);
        details->setMinimumHeight(7 * details->fontMetrics().lineSpacing() + 32);
        box->addWidget(details, 1);
        auto *note = new QLabel("Only the folder is reused. The new shell has no project binding and uses the host shell’s normal startup files. "
                               "No terminal input, program or project setup is copied.");
        note->setWordWrap(true);
        box->addWidget(note);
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
        connect(inherit, &QRadioButton::toggled, this, [this, browse](bool current) {
            browse->setEnabled(!current);
            path->setEnabled(!current);
            invalidate();
        });
        connect(path, &QLineEdit::textChanged, this, &NewFolder::invalidate);
        connect(path, &QLineEdit::returnPressed, review, &QPushButton::click);
        connect(browse, &QPushButton::clicked, this, [this] {
            auto *dialog = new QFileDialog(this, "Choose an existing folder", QDir::homePath());
            dialog->setAttribute(Qt::WA_DeleteOnClose);
            dialog->setFileMode(QFileDialog::Directory);
            dialog->setOption(QFileDialog::ReadOnly);
            dialog->setOption(QFileDialog::DontResolveSymlinks);
            dialog->setSupportedSchemes({"file"});
            connect(dialog, &QFileDialog::fileSelected, path, &QLineEdit::setText);
            dialog->open();
        });
        connect(review, &QPushButton::clicked, this, &NewFolder::inspect);
        connect(review, &QPushButton::clicked, this, [this, scroll] { scroll->ensureWidgetVisible(details); });
        activation.bind(create, [this] {
            if (proposal.isEmpty())
                return;
            auto args = std::move(proposal);
            auto launch = std::move(this->start);
            if (acceptLayer(this)) launch(std::move(args));
        });
        if (inherit->isEnabled()) inherit->setChecked(true);
        else chosen->setChecked(true);
        invalidate();
        open();
        if (inherit->isChecked()) review->setFocus();
        else path->setFocus();
    }

private:
    QJsonObject requestedBudget() const
    {
        if (!managed->isChecked()) return {};
        const auto mib = [](QLineEdit *entry) -> qint64 {
            bool ok = false;
            const auto value = entry->text().toLongLong(&ok);
            if (!ok || value < 0 || value > (std::numeric_limits<qint64>::max() >> 20) ||
                QString::number(value) != entry->text()) return -1;
            return value << 20;
        };
        const auto start = mib(high), cap = mib(maximum), swapCap = mib(swap);
        if (start <= 0 || start >= cap || swapCap < 0) return {};
        return {{"high", QString::number(start)}, {"max", QString::number(cap)}, {"swap", QString::number(swapCap)}};
    }

    void invalidate()
    {
        activation.cancel();
        ++generation;
        proposal.clear();
        create->setEnabled(false);
        if (managed->isChecked() && requestedBudget().isEmpty()) {
            review->setEnabled(false);
            details->setPlainText("Use whole MiB without leading zeros. Reclaim must be positive and below the memory limit. Swap may be zero.");
            return;
        }
        review->setEnabled(inherit->isChecked() || (!path->text().isEmpty() && !path->text().contains(QChar::Null)));
        details->setPlainText(inherit->isChecked()
            ? "Review the current directory of the pane’s original process. A running child may be in a different folder."
            : "Review the resolved directory before starting a new shell.");
    }

    void inspect()
    {
        invalidate();
        review->setEnabled(false);
        details->setPlainText("Checking the original desk and directory…");
        const auto source = inherit->isChecked()
            ? QStringList{"--from", "task:" + origin.task, "--target", QString::fromUtf8(QJsonDocument(origin.target).toJson(QJsonDocument::Compact))}
            : QStringList{"--cwd", path->text()};
        QStringList request;
        if (managed->isChecked()) request << "--managed" << high->text() << maximum->text() << swap->text();
        request << placement << source;
        const auto args = QStringList{"directory-review", space} + request +
            QStringList{"--instance", owner["boot"].toString(), owner["keeper"].toString()};
        fetch(this, args, [this, request, issued = generation](const QJsonObject &data) {
            if (issued != generation || !isVisible()) return;
            review->setEnabled(true);
            const auto token = data["review"].toString();
            const auto leader = data["leader"].toObject();
            const bool current = inherit->isChecked();
            const auto budget = requestedBudget();
            if (managed->isChecked() ? data["budget"] != budget : data.contains("budget")) {
                details->setPlainText("Cannot verify the requested limits on this desk. Check managed shell support and the starting folder. Nothing started.");
                return;
            }
            if (token.size() != 64 || data["instance"] != owner || data["layout"] != revision || data["space"] != space ||
                (placement.isEmpty() ? data.contains("placement") : data["placement"] != expected) ||
                !data["cwd"].toString().startsWith('/') || data["program"].toString().isEmpty() ||
                (current ? leader["task"] != origin.task || leader["target"] != origin.target || leader["tab"] != origin.tab ||
                    leader["tabRevision"] != origin.revision : !data["leader"].isNull())) {
                details->setPlainText("Cannot verify this directory on the original desk. Check the pane and Host settings, choose an accessible folder or refresh the desk. Nothing started.");
                return;
            }
            const auto quote = [](const QJsonValue &value) {
                const auto encoded = QJsonDocument(QJsonArray{value}).toJson(QJsonDocument::Compact);
                return visibleMessage(QString::fromUtf8(encoded.mid(1, encoded.size() - 2)));
            };
            QString text;
            if (!budget.isEmpty()) text = managedBudgetText(budget) + '\n';
            text += "Folder: " + quote(data["cwd"]) + "\nShell: " + quote(data["program"]) +
                "\nSpace: " + quote(data["spaceName"]) + " · " + space;
            if (current)
                text += "\nOriginal process: PID " + QString::number(leader["pid"].toInteger()) + "\nPane: " + origin.pane() + "\nTask: " + origin.task;
            details->setPlainText(text);
            proposal = request + QStringList{"--review", token};
            create->setEnabled(true);
        });
    }

    const QJsonObject owner;
    const QString revision, space;
    const Ticket origin;
    std::function<void(QStringList)> start;
    QStringList placement, proposal;
    QJsonObject expected;
    quint64 generation = 0;
    QRadioButton *inherit = new QRadioButton("Use the current &pane’s directory");
    QLineEdit *path = new QLineEdit;
    QCheckBox *managed = new QCheckBox("Limit memory for this shell and its children");
    QLineEdit *high = new QLineEdit("512"), *maximum = new QLineEdit("768"), *swap = new QLineEdit("64");
    QPlainTextEdit *details = new QPlainTextEdit;
    QPushButton *review = new QPushButton("&Review folder");
    QPushButton *create = new QPushButton("&Open new tab");
    ButtonActivation activation{this};
};
} // namespace

QDialog *newPaneInFolder(QWidget *parent, const QJsonObject &layout, const Ticket &origin, const SplitPlan &plan,
                         std::function<void(QStringList)> start)
{
    auto *dialog = new NewFolder(parent->window(), layout, origin.space, origin, std::move(start), plan);
    QObject::connect(dialog, &QDialog::rejected, parent, [parent] { parent->setFocus(); });
    return dialog;
}

void newTabInFolder(QWidget *parent, const QJsonObject &layout, const QString &space, const Ticket &origin,
                    std::function<void(QStringList)> start)
{
    new NewFolder(parent, layout, space, origin, std::move(start));
}
