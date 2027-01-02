#include "announce.h"
#include "colors.h"
#include "fetch.h"
#include "leader_result.h"
#include "list_activation.h"
#include "pane_paths.h"
#include "quoted_literal.h"
#include "park.h"
#include "lifecycle.h"
#include "scene.h"
#include "terminal.h"
#include "gentrix.h"

#include <QCheckBox>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QKeyEvent>
#include <QLabel>
#include <QPainter>
#include <QPlainTextEdit>
#include <QPointer>
#include <QPushButton>
#include <QSocketNotifier>
#include <QSysInfo>
#include <QTimer>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <cerrno>
#include <limits>
#include <sys/socket.h>
#include <unistd.h>
#include <utility>

EndReport endReport(const QJsonObject &changed)
{
    const bool ended = changed["hold"].isNull();
    QString text = ended ? "Tab ended." : "Partial result. Tab remains parked.";
    int requested = 0, exited = 0, blocked = 0, unknown = 0;
    for (const auto &value : changed["stops"].toArray()) {
        const auto state = value.toObject()["state"].toString();
        if (state == "requested") ++requested;
        else if (state == "exited") ++exited;
        else if (state == "blocked") ++blocked;
        else ++unknown;
    }
    if (exited) text += QString(" Already exited: %1.").arg(exited);
    if (requested) text += QString(" Signals requested: %1. A requested signal does not prove exit.").arg(requested);
    if (blocked) text += QString(" Blocked: %1.").arg(blocked);
    if (unknown) text += QString(" Unknown: %1.").arg(unknown);
    if (!ended) text += " Inspect each pane before taking further action.";
    else if (requested) text += " Use gentrix wait for each pane.";
    return {text, ended};
}

namespace {

// A parked tab may have no live surface at all. Keep the cue on the exact
// layout reviewed in this dialog, never on the foreground workspace.
class ReviewDiagram final : public QWidget {
public:
    ReviewDiagram(ReviewMap map, const QString &pane) : map(std::move(map)), pane(pane)
    {
        setObjectName("endMap");
        DeskScene::decorate(this);
        setFixedSize(132, 66);
        clock.setObjectName("endTransition");
        connect(&clock, &QVariantAnimation::valueChanged, this, [this] { update(); });
        connect(this->map.scene, &DeskScene::motionChanged, this, &ReviewDiagram::settle);
    }

    void inspect(const QString &id)
    {
        inspected = id;
        update();
    }

    void removed()
    {
        committed = true;
        update();
        const auto &motion = map.scene->effectiveMotion();
        if (isVisible() && !window()->isMinimized() && motion != "Still")
            playRemoval(clock, motion == "Subtle");
    }

private:
    void settle()
    {
        clock.stop();
        update();
    }
    void hideEvent(QHideEvent *) override { settle(); }
    void paintEvent(QPaintEvent *) override
    {
        QPainter p(this);
        const auto phase = !committed ? 0. : clock.state() == QAbstractAnimation::Stopped ? 1. : clock.currentValue().toDouble();
        for (auto it = map.cells.cbegin(); it != map.cells.cend(); ++it) {
            const auto &cell = it.value();
            const auto tile = QRectF(cell.x() * width(), cell.y() * height(), cell.width() * width(),
                                     cell.height() * height()).adjusted(2, 2, -2, -2);
            if (tile.isEmpty()) continue;
            if (!pane.isEmpty() && pane != it.key()) {
                p.fillRect(tile, palette().shadow());
                continue;
            }
            p.setPen(QPen(palette().windowText(), 1., Qt::DashLine));
            p.drawRect(tile);
            paintRemoval(p, tile, palette().linkVisited().color(), phase, map.scene->effectiveMotion() == "Subtle");
            if (it.key() == inspected) {
                p.setPen(QPen(palette().windowText(), 2));
                p.drawRect(tile.adjusted(-1, -1, 1, 1));
            }
        }
    }
    ReviewMap map;
    const QString pane;
    QString inspected;
    QVariantAnimation clock{this};
    bool committed = false;
};

QString retainedReport(const QJsonObject &reply, const QJsonObject &tab, const QJsonObject &target)
{
    const QString unknown = "Unable to verify this scratch folder. Do not assume it is empty. Check the original task and folder separately.";
    if (reply["refused"] == "unsupported") return "This keeper cannot check scratch folders. Check the original folder separately.";
    if (reply["tab"] != tab["id"] || reply["revision"] != tab["revision"] || reply["target"] != target ||
        reply["task"].toString().size() != 32) return unknown;
    if (reply["folder"].isNull()) return "This task did not start with New scratch. No directory was read. Files elsewhere were not checked.";
    const auto folder = reply["folder"].toObject();
    if (!folder["starting"].toString().startsWith('/') || folder["operation"].toString().size() != 32 ||
        !folder["gitMarker"].isBool() || !folder["limited"].isBool() || !folder["entries"].isArray()) return unknown;
    const auto entries = folder["entries"].toArray();
    QString text = "Original starting folder: " + quotedLiteral(folder["starting"]) + "\ntask:" + reply["task"].toString() +
                   "\nScratch creation: " + folder["operation"].toString() + "\n\n";
    text += folder["gitMarker"].toBool()
        ? "Git marker present here or above. Tracking is unknown. The .git entry is omitted."
        : "No Git marker found here or above. Treat these files as unversioned. This is not a backup check.";
    text += folder["limited"].toBool() ? "\nPartial list · Only 128 top-level entries shown. More remain."
                                      : QString("\nTop-level entries at this check: %1").arg(entries.size());
    text += "\nNo file contents, subfolders or link destinations were read. Jobs can still change these files.\n";
    for (const auto &value : entries) {
        const auto item = value.toObject();
        const auto kind = item["kind"].toString();
        if (kind != "file" && kind != "directory" && kind != "link" && kind != "special") return unknown;
        if (item["name"].isString() == item["bytes"].isString()) return unknown;
        const auto label = item["name"].isString() ? quotedLiteral(item["name"]) : "Name bytes (base64) " + quotedLiteral(item["bytes"]);
        text += "\n" + kind + "  ·  " + label;
    }
    return text;
}

class EndDialog final : public QDialog {
public:
    EndDialog(QWidget *parent, const QJsonObject &tab, const QString &space, QWidget *leaf = nullptr,
              PaneReview effect = PaneReview::Stop, const QString &selected = {}, ReviewMap map = {},
              ReviewLog record = {}, std::function<bool()> current = {})
        : QDialog(parent), tab(tab), removing(effect == PaneReview::Remove), emergency(effect == PaneReview::Emergency),
          pane(emergency ? tab["target"].toObject()["pane"].toString() : selected), record(std::move(record)),
          current(std::move(current))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle(emergency ? "Emergency stop · No durable record" : removing ? "Remove finished pane?" :
                       !pane.isEmpty() ? "Stop one job?" : "End parked tab now?");
        setObjectName("endDialog");
        resize(800, 440);
        deskStyle(this, R"(
            QTreeWidget { background: palette(base); border: 1px solid palette(mid); }
            QHeaderView::section { background: palette(button); padding: 6px; border: none; }
            QPushButton#endConfirm:enabled { background: #742829; color: white; }
            QCheckBox:focus { outline: 1px solid palette(bright-text); }
            QCheckBox::indicator { width: 15px; height: 15px; background: palette(base); border: 1px solid palette(light); }
            QCheckBox::indicator:checked { background: palette(bright-text); border: 3px double palette(base); }
            QLabel#endWarning { color: palette(link-visited); }
        )");
        auto *box = new QVBoxLayout(this);
        auto *path = new QLabel("Local · " + QSysInfo::machineHostName() + " / " + space + "\nTab "
                                + tab["id"].toString() + " · Revision " + tab["revision"].toString());
        if (emergency) {
            const auto version = tab["tab"].toObject();
            const auto place = version.isEmpty() ? QString("Temporary shell") : "Tab " + version["tab"].toString() +
                               " · Revision " + version["revision"].toString();
            path->setText("Local · " + QSysInfo::machineHostName() + " / " + space + "\n" + place +
                          (tab["hold"].isString() ? "\nParked · Hold stays in place: " + tab["hold"].toString() : QString()));
        } else if (!pane.isEmpty())
            path->setText(path->text() + (removing ? "\nOnly this pane will be removed." :
                          "\nThis pane stays open. Other jobs are not included."));
        path->setTextFormat(Qt::PlainText);
        path->setWordWrap(true);
        auto *scope = new QHBoxLayout;
        scope->addWidget(path, 1);
        if (removing || pane.isEmpty()) {
            diagram = new ReviewDiagram(std::move(map), pane);
            scope->addWidget(diagram);
        }
        box->addLayout(scope);
        members->setObjectName("endMembers");
        members->setAccessibleName("Reviewed processes and results");
        members->setHeaderLabels({"Pane", "Program", "PID", "Frame", "At review", "Result"});
        members->setRootIsDecorated(false);
        members->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        members->header()->setStretchLastSection(false);
        members->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        box->addWidget(members, 1);
        detail->setObjectName("endIdentity");
        detail->setAccessibleName("Inspected pane and run");
        detail->setReadOnly(true);
        detail->setTabChangesFocus(true);
        detail->setFixedHeight((emergency ? 2 : 3) * detail->fontMetrics().lineSpacing() + 14);
        box->addWidget(detail);
        if (pane.isEmpty()) {
            detail->hide();
            connect(members, &QTreeWidget::currentItemChanged, this, [this](QTreeWidgetItem *row) {
                inspectMember(row ? row->text(0) : QString());
            });
        } else {
            // Identify the one exact run before offering to release input.
            inspectMember(pane);
        }
        auto *warning = new QLabel(emergency ?
            "Emergency stop requests SIGTERM for this process only. Unsaved work can be lost. "
            "No durable record. Only the latest emergency receipt for this job stays on this keeper. "
            "The layout does not change. This is not a forced kill." : removing ?
            "This permanently removes the finished pane from the shared tab in every window. "
            "Other panes stay open. No signal is sent and no files are deleted. Cancel and park the tab to keep this layout." : !pane.isEmpty() ?
            "Stopping this job may lose unfinished input and unsaved work. Gentrix requests SIGTERM only for "
            "the reviewed process. It does not force a kill." :
            "End now applies to the whole tab, not just the selected pane. This cannot be undone. Unfinished input and unsaved work can be lost. "
            "Gentrix requests SIGTERM only for the active leaders listed above. "
            "It does not force a kill or delete files.");
        warning->setObjectName("endWarning");
        warning->setWordWrap(true);
        box->addWidget(warning);
        saved->setObjectName("endSaved");
        saved->setEnabled(false);
        box->addWidget(saved);
        status->setObjectName("endStatus");
        status->setTextFormat(Qt::PlainText);
        status->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        status->setWordWrap(true);
        box->addWidget(status);
        auto *buttons = new QHBoxLayout;
        if (removing || pane.isEmpty()) {
            files = new QPushButton("Check scratch files…");
            files->setObjectName("endScratchFiles");
            files->setAutoDefault(false);
            files->setEnabled(false);
            files->setToolTip("Read private top-level names in the selected pane’s original scratch folder. Files stay on disk.");
            buttons->addWidget(files);
            activation.bind(files, [this] { inspectScratch(); });
        }
        buttons->addStretch();
        cancel->setObjectName("endCancel");
        cancel->setDefault(true);
        buttons->addWidget(cancel);
        if (removing) {
            confirm->setText("Remove pane");
            saved->setText("I saved any output I need. I understand this cannot be undone.");
            status->setText("Checking this job’s exit, output and control grants…");
        } else if (!pane.isEmpty()) {
            confirm->setText(emergency ? "Request emergency stop" : "Request SIGTERM");
            saved->setText(emergency ? "I checked this job and accept that there is no durable receipt." :
                                       "I checked this job and saved the work I need.");
            status->setText("Checking the exact job and control grants…");
        }
        if (leaf && !removing) {
            status->setText("Release input to this pane and check the job before confirming. No signal will be sent yet. "
                            "If you cancel after release, choose Resume input to type again.");
            auto *check = new QPushButton("Release input and inspect");
            check->setObjectName("stopInspect");
            check->setAutoDefault(false);
            buttons->addWidget(check);
            activation.bind(check, [this, check, leaf = QPointer<QWidget>(leaf)] {
                check->hide();
                cancel->setFocus();
                if (!checkSelection()) return;
                if (!leaf || !canDrainPane(leaf))
                    return finish("Cannot release control. Check size control and the live terminal. No signal sent.");
                status->setText("Checking input delivery and releasing this pane’s writer…");
                drainPane(leaf, [self = QPointer<EndDialog>(this)](bool released) {
                    if (!self || !self->isVisible())
                        return;
                    if (!released)
                        return self->finish("Release not confirmed. Inspect this job before resuming. No signal sent.");
                    self->status->setText("Checking the same pane and foreground job…");
                    self->begin();
                });
            });
        }
        confirm->setObjectName("endConfirm");
        confirm->setAutoDefault(false);
        confirm->setEnabled(false);
        buttons->addWidget(confirm);
        box->addLayout(buttons);
        connect(saved, &QCheckBox::toggled, this, [this](bool checked) {
            activation.cancel();
            confirm->setEnabled(checked);
        });
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        activation.bind(confirm, [this] { submit(); });
        deadline.setSingleShot(true);
        connect(&deadline, &QTimer::timeout, this, &EndDialog::lost);
        cancel->setFocus();
        open();
        if (!leaf || removing)
            begin();
    }

    ~EndDialog() override { disconnectReview(); }

private:
    void begin()
    {
        if (!checkSelection()) return;
        const auto scope = emergency || pane.isEmpty() ? QJsonDocument(tab) : QJsonDocument(QJsonArray{tab, pane});
        const auto bytes = scope.toJson(QJsonDocument::Compact);
        const auto *data = reinterpret_cast<const uint8_t *>(bytes.constData());
        fd = emergency ? gx_review_emergency(data, bytes.size()) : pane.isEmpty() ? gx_review_end(data, bytes.size()) :
             gx_review_pane(data, bytes.size(), removing);
        if (fd < 0) {
            lost();
            return;
        }
        watch = new QSocketNotifier(fd, QSocketNotifier::Read, this);
        connect(watch, &QSocketNotifier::activated, this, [this] { receive(); });
        deadline.start(60000);
    }

    void disconnectReview()
    {
        deadline.stop();
        if (watch)
            watch->setEnabled(false);
        if (fd >= 0)
            ::close(std::exchange(fd, -1));
    }

    void reject() override
    {
        if (!sent || cancel->isEnabled()) {
            disconnectReview();
            QDialog::reject();
        }
    }

    void keyPressEvent(QKeyEvent *key) override
    {
        if (key->key() == Qt::Key_Return || key->key() == Qt::Key_Enter)
            reject();
        else
            QDialog::keyPressEvent(key);
    }

    void finish(const QString &message)
    {
        disconnectReview();
        saved->setEnabled(false);
        if (files) files->setEnabled(false);
        confirm->setEnabled(false);
        status->setText(message + (sent ? lookup() : QString()));
        cancel->setText("Close");
        cancel->setEnabled(true);
        cancel->setFocus();
        announce(status, message);
    }

    QString lookup() const
    {
        if (!emergency)
            return "\nOperation " + operation;
        const auto keeper = tab["target"].toObject()["instance"].toObject()["keeper"].toString();
        return "\nVolatile · gentrix emergency-inspect " + keeper + " " + pane + " " + operation;
    }

    void lost()
    {
        if (emergency)
            finish(sent ? "Emergency result unknown. Do not repeat. Inspect this keeper and check exit separately."
                        : "Emergency review expired or unavailable. No signal sent.");
        else if (sent) {
            // Stop listening before inspection. A late direct reply must not
            // compete with the lookup or trigger a second request.
            if (fd < 0) return;
            disconnectReview();
            const auto owner = tab["root"].toObject()["instance"].toObject();
            status->setText("Reply lost. Checking this operation once on the original keeper…" + lookup());
            fetch(this, {"inspect", operation, "--instance", owner["boot"].toString(), owner["keeper"].toString()},
                  [this](const QJsonObject &receipt) {
                if (receipt.size() == 1 && verified(receipt["changed"].toObject()))
                    return showResult(receipt["changed"].toObject(), "Receipt found after lost reply. ");
                const QString action = removing ? "Removal" : pane.isEmpty() ? "End" : "Stop";
                finish(action + " result unknown. No retry sent. Check Operations → Inspect receipt before taking further action.");
            });
        } else if (removing)
            finish("Review expired or unavailable. No removal requested.");
        else if (pane.isEmpty())
            finish("Review expired or unavailable. No End sent. Recover and inspect the work first.");
        else
            finish("Review expired or unavailable. No signal sent. Inspect this job before resuming.");
    }

    bool checkSelection()
    {
        if (!current || current()) return true;
        finish("The original memory warning or affected run is no longer verified. No signal sent. Use Resume input if needed.");
        return false;
    }

    void submit()
    {
        if (sent || fd < 0 || !saved->isChecked() || operation.isEmpty() || !checkSelection())
            return;
        sent = true;
        if (!emergency) record(operation, removing ? "Remove pane" : pane.isEmpty() ? "End" : "Stop job");
        cancel->setEnabled(false);
        saved->setEnabled(false);
        if (files) files->setEnabled(false);
        confirm->setEnabled(false);
        status->setText("Waiting for the keeper" + lookup());
        const auto ack = operation.toLatin1() + '\n';
        if (::send(fd, ack.constData(), ack.size(), MSG_NOSIGNAL) != ack.size() || ::shutdown(fd, SHUT_WR)) {
            lost();
            return;
        }
        deadline.start(15000);
    }

    void receive()
    {
        char buffer[16384];
        while (fd >= 0) {
            const auto n = ::read(fd, buffer, sizeof buffer);
            if (n < 0 && errno == EINTR)
                continue;
            if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK))
                return;
            if (n <= 0 || line.size() + n > 1024 * 1024) {
                lost();
                return;
            }
            line.append(buffer, n);
            if (!line.endsWith('\n'))
                continue;
            const auto data = QJsonDocument::fromJson(line).object();
            line.clear();
            if (data["refused"].isString()) {
                const auto reason = data["refused"].toString();
                if (emergency) {
                    finish((sent ? "Emergency stop refused: " : "Emergency review blocked: ") + reason +
                           ". Check the job, its children and input or size control in other windows.");
                    return;
                }
                if (removing) {
                    finish((sent ? "Removal refused: " : "Review blocked: ") + reason +
                           ". Only a finished split with drained output and no control grants can be removed. "
                           "Refresh and check the job or park the whole tab instead.");
                    return;
                }
                const auto prefix = !sent ? "Review blocked: " : pane.isEmpty() ? "End refused: " : "Stop refused: ";
                finish(prefix + reason + (pane.isEmpty() ? ". Refresh and inspect the original work." :
                       ". Inspect the original job, its children and control grants. Use Resume input if needed."));
            } else if (!sent && operation.isEmpty()) {
                showScope(data);
            } else if (sent && data["operation"].toString() == operation) {
                if (emergency) {
                    const auto receipt = data["emergency"].toObject();
                    if (receipt["scope"] != tab || receipt["review"] != operation || receipt["durable"].toBool(true))
                        return lost();
                    const auto state = receipt["state"].toString();
                    members->topLevelItem(0)->setText(5, state);
                    finish("Emergency signal: " + state + ". No durable record. This does not prove exit. Check the original job.");
                } else {
                    const auto changed = data["changed"].toObject();
                    if (!verified(changed)) return lost();
                    showResult(changed, {});
                }
            } else {
                lost();
            }
            return;
        }
    }

    // The selected row identifies a member, never a subset to submit. Use
    // the proposal's immutable target even after the live layout has moved.
    void inspectMember(const QString &id)
    {
        activation.cancel();
        if (diagram) diagram->inspect(id);
        if (id.isEmpty()) {
            detail->clear();
            detail->hide();
            return;
        }
        const auto target = emergency ? tab["target"].toObject() : tabTarget(tab, QLatin1StringView("pane"), id);
        auto text = "Pane " + id + " · Run " + target["run"].toString();
        if (!emergency) text += "\n" + dockedPanePath(tab, id);
        detail->setPlainText(text);
        detail->show();
    }

    void inspectScratch()
    {
        const auto *row = members->currentItem();
        if (!row || sent || !saved->isEnabled()) return;
        const auto target = tabTarget(tab, QLatin1StringView("pane"), row->text(0));
        if (target.isEmpty()) return;
        saved->setChecked(false);
        auto *layer = new QDialog(this);
        layer->setAttribute(Qt::WA_DeleteOnClose);
        layer->setAttribute(Qt::WA_WindowPropagation);
        layer->setObjectName("scratchRetention");
        layer->setWindowTitle("Files kept on disk · Local");
        layer->resize(740, 430);
        auto *box = new QVBoxLayout(layer);
        auto *scope = new QLabel("Pane " + row->text(0) + " · Run " + target["run"].toString() +
            (removing ? "\nRemove pane leaves files in place." : "\nThis check covers one pane. End now still covers the whole tab and leaves files in place."));
        scope->setTextFormat(Qt::PlainText);
        scope->setWordWrap(true);
        box->addWidget(scope);
        auto *report = new QPlainTextEdit;
        report->setReadOnly(true);
        report->setTabChangesFocus(true);
        report->setObjectName("scratchRetainedEntries");
        report->setAccessibleName("Files kept in this pane’s original scratch folder");
        report->setPlainText("Checking this exact pane and original folder…");
        box->addWidget(report, 1);
        auto *back = new QPushButton("Back to review");
        box->addWidget(back, 0, Qt::AlignRight);
        connect(back, &QPushButton::clicked, layer, &QDialog::reject);
        connect(layer, &QDialog::finished, this, [this, report] {
            report->clear();
            cancel->setFocus();
        });
        layer->open();
        back->setFocus();
        const auto owner = target["instance"].toObject();
        fetch(layer, {"scratch", "retained", tab["id"].toString(), tab["revision"].toString(), "--target",
                      QString::fromUtf8(QJsonDocument(target).toJson(QJsonDocument::Compact)), "--instance",
                      owner["boot"].toString(), owner["keeper"].toString()}, [this, layer, report, target](const QJsonObject &reply) {
            if (!layer->isVisible() || QApplication::activeModalWidget() != layer) return;
            report->setPlainText(retainedReport(reply, tab, target));
            announce(report, "Scratch check finished. Review the result before returning.");
        });
    }

    void showScope(const QJsonObject &data)
    {
        const auto rows = data["members"].toArray();
        operation = data["operation"].toString();
        if (operation.size() != 32 || (pane.isEmpty() ? rows.size() != 1 + tab["splits"].toArray().size() :
                                       rows.size() != 1 || rows.first().toObject()["pane"] != pane)) {
            lost();
            return;
        }
        int active = 0;
        for (const auto &value : rows) {
            const auto row = value.toObject();
            const auto exit = row["exit"];
            if (exit.isNull()) ++active;
            const auto state = exit.isNull() ? QString("Active") : shortLeaderResult(exit);
            new QTreeWidgetItem(members, {row["pane"].toString(), row["program"].toString("—"),
                                 QString::number(row["pid"].toInt()), row["frame"].toString(), state});
        }
        members->setCurrentItem(members->topLevelItem(0));
        status->setText(QString("At review: %1 active · %2 exited. Unsaved work unknown.\n"
                                "Review valid for at most 60 seconds. Changed work blocks confirmation. Enter cancels.")
                        .arg(active).arg(rows.size() - active) + (emergency ? lookup() : QString()));
        saved->setEnabled(true);
        if (files) files->setEnabled(true);
    }

    bool verified(const QJsonObject &changed) const
    {
        const auto revision = tab["revision"].toString().toULongLong();
        if (!revision || revision == std::numeric_limits<quint64>::max() || changed.size() != 5 ||
            changed["instance"] != tab["root"].toObject()["instance"] || changed["tab"] != tab["id"] ||
            changed["revision"] != QString::number(revision + 1)) return false;
        if (removing) return changed["closed"] == pane && changed["hold"].isNull();
        const auto stops = changed["stops"].toArray();
        if (stops.size() != members->topLevelItemCount()) return false;
        bool partial = false;
        for (int i = 0; i < stops.size(); ++i) {
            const auto stop = stops[i].toObject();
            if (stop.size() != 2 || stop["pane"] != members->topLevelItem(i)->text(0)) return false;
            const auto state = stop["state"].toString();
            if (state == "unknown" || state == "blocked") partial = true;
            else if (state != "requested" && state != "exited") return false;
        }
        return partial ? changed["hold"] == tab["hold"] : changed["hold"].isNull();
    }

    void showResult(const QJsonObject &changed, const QString &prefix)
    {
        if (removing) {
            members->topLevelItem(0)->setText(5, "Removed");
            diagram->removed();
            finish(prefix + "Pane removed. The other panes stay open. No signal sent.");
            return;
        }
        const auto stops = changed["stops"].toArray();
        for (int i = 0; i < stops.size(); ++i)
            members->topLevelItem(i)->setText(5, stops[i].toObject()["state"].toString());
        if (!pane.isEmpty()) {
            const auto state = members->topLevelItem(0)->text(5);
            finish(prefix + "Signal: " + state + ". The pane stays open. This does not prove exit. Check gentrix wait "
                   + pane + " 0 --exit. Use Resume input if the job is still running.");
            return;
        }
        const auto report = endReport(changed);
        if (report.ended) diagram->removed();
        finish(prefix + report.text);
    }

    const QJsonObject tab;
    const bool removing, emergency;
    const QString pane;
    const ReviewLog record;
    const std::function<bool()> current;
    int fd = -1;
    QSocketNotifier *watch = nullptr;
    QTimer deadline;
    QByteArray line;
    QString operation;
    bool sent = false;
    ReviewDiagram *diagram = nullptr;
    QTreeWidget *members = new QTreeWidget;
    QPlainTextEdit *detail = new QPlainTextEdit;
    ButtonActivation activation{this};
    QCheckBox *saved = new QCheckBox("I checked every pane and saved the work I need.");
    QLabel *status = new QLabel("Checking processes and the original hold…");
    QPushButton *files = nullptr;
    QPushButton *cancel = new QPushButton("Cancel"), *confirm = new QPushButton("End now");
};

} // namespace

void reviewEnd(QWidget *parent, const QJsonObject &tab, const QString &space, ReviewMap map, ReviewLog record)
{
    new EndDialog(parent, tab, space, nullptr, PaneReview::Stop, {}, std::move(map), std::move(record));
}

void reviewEmergency(QWidget *parent, const QJsonObject &scope, const QString &space, QWidget *leaf)
{
    new EndDialog(parent, scope, space, leaf, PaneReview::Emergency);
}

void reviewPane(QWidget *parent, QWidget *leaf, const QJsonObject &tab, const QString &space, PaneReview effect,
                const QString &pane, ReviewMap map, ReviewLog record, std::function<bool()> current)
{
    if (pane.isEmpty() || (leaf && leaf->objectName() != pane)) return;
    new EndDialog(parent, tab, space, leaf, effect, pane, std::move(map), std::move(record), std::move(current));
}
