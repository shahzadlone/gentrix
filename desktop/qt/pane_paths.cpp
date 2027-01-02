#include "pane_paths.h"
#include "list_activation.h"
#include "rearrange.h"

#include <QComboBox>
#include <QJsonArray>
#include <QLabel>
#include <QPlainTextEdit>
#include <QVBoxLayout>

QJsonObject tabTarget(const QJsonObject &tab, QLatin1StringView field, const QString &id)
{
    const auto root = tab["root"].toObject();
    if (root[field] == id) return root;
    for (const auto &branch : tab["splits"].toArray()) {
        const auto target = branch.toObject()["target"].toObject();
        if (target[field] == id) return target;
    }
    return {};
}

static QString dockEdge(const QString &side, bool incoming)
{
    const bool first = incoming == targetFirst(side);
    if (side == "left" || side == "right") return first ? "Left" : "Right";
    return first ? "Top" : "Bottom";
}

// A split replaces one leaf. Extend its route for both children, once
// per branch, before any query hides or reorders the resulting leaves.
void indexDockedRoutes(const QJsonObject &tab, QHash<QString, QString> &routes)
{
    for (const auto &value : tab["splits"].toArray()) {
        const auto branch = value.toObject();
        const auto side = branch["side"].toString();
        auto &anchor = routes[branch["anchor"].toString()];
        if (!anchor.isEmpty()) anchor += " › ";
        const auto incoming = anchor + dockEdge(side, true);
        anchor += dockEdge(side, false);
        routes.insert(branch["target"].toObject()["pane"].toString(), incoming);
    }
}

// Walk only this leaf's ancestors in reverse replay order. Coordinate
// rounding can erase an entire subtree on a deep or uneven miniature.
QString dockedPanePath(const QJsonObject &tab, QString pane)
{
    const auto branches = tab["splits"].toArray();
    QStringList path;
    for (int i = branches.size() - 1; i >= 0; --i) {
        const auto branch = branches.at(i).toObject();
        const auto anchor = branch["anchor"].toString();
        const bool incoming = pane == branch["target"].toObject()["pane"].toString();
        if (!incoming && pane != anchor) continue;
        const auto edge = dockEdge(branch["side"].toString(), incoming);
        path.prepend(QString("Divider %1 · %2").arg(forkId(branch, i), edge));
        pane = anchor;
    }
    return path.isEmpty() ? QString("Only pane") : path.join('\n');
}

static QString position(const QJsonObject &tab, const QString &pane)
{
    return QString("Tab %1 · Revision %2\n").arg(tab["id"].toString(), tab["revision"].toString()) + dockedPanePath(tab, pane);
}

PanePaths::PanePaths(QDialog *review, ButtonActivation &activation, const QString &selected)
    : QPushButton("Pane &paths…", review), selected(selected)
{
    setObjectName("panePaths");
    setToolTip("Compare every pane’s shared position before and after the proposed change");
    setAutoDefault(false);
    setEnabled(false);
    activation.bind(this, [this] { inspect(); });
    connect(review, &QDialog::finished, this, &PanePaths::reset);
}

void PanePaths::reset()
{
    setEnabled(false);
    if (reader) reader->reject();
    source = proposedSource = destination = proposedDestination = {};
}

void PanePaths::verified(const QJsonObject &from, const QJsonObject &afterFrom,
                         const QJsonObject &to, const QJsonObject &afterTo)
{
    source = from;
    proposedSource = afterFrom;
    destination = to;
    proposedDestination = afterTo;
    setEnabled(true);
}

void PanePaths::inspect()
{
    auto *dialog = new QDialog(window());
    reader = dialog;
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setWindowTitle("Compare pane paths");
    dialog->resize(570, 400);
    auto *box = new QVBoxLayout(dialog);
    auto *info = new QLabel("Shared docked layout, from the outermost divider inwards. Window sizes, floats and zoom are local.");
    info->setWordWrap(true);
    box->addWidget(info);
    auto *pick = new QComboBox;
    pick->setObjectName("pathPane");
    pick->setAccessibleName("Pane to compare");
    box->addWidget(pick);
    const auto add = [pick](const QJsonObject &tab) {
        pick->addItem(tab["root"].toObject()["pane"].toString());
        for (const auto &value : tab["splits"].toArray())
            pick->addItem(value.toObject()["target"].toObject()["pane"].toString());
    };
    add(source);
    const int sourceCount = pick->count();
    if (!destination.isEmpty()) add(destination);
    pick->setCurrentIndex(pick->findText(selected));
    auto *text = new QPlainTextEdit;
    text->setAccessibleName("Before and after pane positions");
    text->setReadOnly(true);
    text->setTabChangesFocus(true);
    box->addWidget(text, 1);
    const auto showPath = [this, pick, text, sourceCount] {
        const auto id = pick->currentText();
        const bool from = pick->currentIndex() < sourceCount;
        const bool moving = id == selected && !proposedDestination.isEmpty();
        const auto before = position(from ? source : destination, id);
        const auto after = position(from && !moving ? proposedSource : proposedDestination, id);
        const auto detail = "Before · " + before + "\n\nAfter · " + after;
        pick->setAccessibleDescription(detail);
        text->setPlainText("Pane " + id + "\n\n" + detail);
    };
    connect(pick, &QComboBox::currentIndexChanged, dialog, showPath);
    showPath();
    auto *back = new QPushButton("Back to preview");
    box->addWidget(back, 0, Qt::AlignRight);
    connect(back, &QPushButton::clicked, dialog, &QDialog::reject);
    connect(dialog, &QDialog::finished, this, [this] {
        reader.clear();
        if (isVisible() && isEnabled()) setFocus();
    });
    pick->setFocus();
    dialog->open();
}
