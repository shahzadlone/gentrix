// Included after the workbench's palette and widget helpers. A disposable
// projection of one specific selection, never the owner of a job or a writer.
#pragma once
#ifdef GENTRIX_WEB
#include "review.hpp"
#endif
#include <cstdio>

static void trace(const QString &event) {
    // Optional experiment telemetry: action/state only, never command or row contents.
    if (qEnvironmentVariableIsSet("GENTRIX_TRACE"))
        std::fprintf(stderr, "workspace: %s\n", qUtf8Printable(event));
}

class RowTools final : public QFrame {
    QString root, install = qEnvironmentVariable("GENTRIX_LENSES");
    QString gents = qEnvironmentVariable("GENTRIX_GENTS");
    QBoxLayout *layout;
    QFrame *body = nullptr;
    std::function<bool()> canShare;
    QLocalSocket permission;
    Object offer;
    QProcess *job = nullptr;
    bool waiting = false;
    const QString reviewId = "gentrix.gents-review";

    QBoxLayout *page() {
        if (body) {
            body->hide();
            layout->removeWidget(body);
            body->deleteLater();
        }
        body = frame("content");
        layout->addWidget(body, 1);
        return box(body, true, 0, 10);
    }
    void text(QBoxLayout *panel, QString value, QString style = "muted") {
        auto *line = label(value, style);
        line->setWordWrap(true);
        line->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        panel->addWidget(line);
    }
    void choose(const Object &item) {
        if (!isVisible() || waiting || job)
            return;
        if (!canShare()) {
            fail("The workspace is changing. Reopen Row tools to check this selection.");
            return;
        }
        offer = item;
        waiting = true;
        text(page(), "Asking the host for this row…");
        // Scope this read to the lifetime of the pending job. On withdrawal,
        // closing the socket also revokes an approval not yet consumed.
        connect(&permission, &QLocalSocket::connected, this, [this] {
            auto request = offer;
            request["op"] = "borrow";
            permission.write(QJsonDocument(request).toJson(QJsonDocument::Compact) + '\n');
        });
        connect(&permission, &QLocalSocket::readyRead, this, [this] {
            if (!waiting || !permission.canReadLine())
                return;
            auto reply = QJsonDocument::fromJson(permission.readLine()).object();
            if (reply["approved"] == true)
                authorized();
            else
                fail(reply["error"].toString("The host declined this read."));
        });
        connect(&permission, &QLocalSocket::errorOccurred, this, [this] {
            if (waiting)
                fail("Connection lost. Nothing was retried.");
        });
        permission.connectToServer(root + "/workspace");
    }
    QBoxLayout *scrollPage() {
        auto *scroll = new QScrollArea;
        scroll->setFrameShape(QFrame::NoFrame);
        scroll->setWidgetResizable(true);
        auto *content = frame("content");
        auto *panel = box(content, true, 10, 10);
        scroll->setWidget(content);
        page()->addWidget(scroll);
        return panel;
    }
    void choices(Array offers, QString error = {}) {
        auto *panel = scrollPage();
        text(panel, "Share this row once", "title");
        text(
            panel,
            "Choose one destination. It receives the displayed row and column names, not the file or shell control.");
        int number = 0;
        auto add = [this, panel, &number](QString name, Object item, QString tip) {
            ++number;
            QString key = number <= 9 ? QString("Alt+%1").arg(number) : QString();
            auto *b = button(
                name + (key.isEmpty() ? "" : "     ·     " + key), tip, [this, item] { choose(item); }, "launch");
            b->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
            panel->addWidget(b);
            if (!key.isEmpty())
                b->setShortcut(QKeySequence(key));
        };
#ifdef GENTRIX_WEB
        if (!gents.isEmpty()) {
            add("Gents review", {{"pane", pane}, {"revision", rev}, {"pin", pin}, {"recipient", reviewId}},
                "Open a private review page. Validate a local configuration with Gents CLI, without a model call.");
        }
#endif
        for (auto value : offers) {
            auto item = value.toObject();
            if (item["pane"] != pane || item["pin"] != pin || item["revision"].toInteger() != rev) {
                fail("Selection changed. Choose the row again.");
                return;
            }
            auto target = item["recipient"].toString();
            auto name = target.section(':', 0, 0);
            add(name + "    /    " + target.section(':', 1).left(8), item, "Share with installed lens · " + target);
        }
        if (!error.isEmpty())
            text(panel, error);
        else if (number == 0)
            text(panel, "No matching tools installed. Set GENTRIX_LENSES to your private lens directory before "
                        "starting the window.");
        panel->addStretch();
        text(panel, "A different selection or layout closes this view. A copy already shared cannot be recalled.");
        trace("choices " + QString::number(number));
    }
    void card(Object result) {
        if (result["recipient"] != offer["recipient"] || result["pane"] != pane ||
            result["revision"].toInteger() != rev || !result["card"].isObject()) {
            fail("The result no longer matches this request.");
            return;
        }
        auto data = result["card"].toObject();
        auto *fields = scrollPage();
        auto tool = result["recipient"].toString().section(':', 0, 0);
        text(fields, tool.toUpper() + "    /    SNAPSHOT", "section");
        text(fields, data["title"].toString(), "large");
        fields->addSpacing(6);
        for (auto field : data["fields"].toArray()) {
            auto pair = field.toArray();
            text(fields, pair.at(0).toString(), "muted");
            text(fields, pair.at(1).toString(), "mint");
            fields->addSpacing(3);
        }
        fields->addStretch();
        text(fields, "One read used   ·   No ongoing access");
        trace("card " + tool);
    }
    bool eventFilter(QObject *obj, QEvent *event) override {
#ifdef GENTRIX_WEB
        if (event->type() == QEvent::DynamicPropertyChange &&
            static_cast<QDynamicPropertyChangeEvent *>(event)->propertyName() == "state") {
            auto *view = static_cast<QWidget *>(obj);
            auto p = view->mapTo(window(), QPoint());
            trace(QString("review %1 %2 %3 %4 %5 %6")
                      .arg(obj->property("state").toString())
                      .arg(obj->property("renderer").toLongLong())
                      .arg(p.x())
                      .arg(p.y())
                      .arg(view->width())
                      .arg(view->height()));
        }
#endif
        return QFrame::eventFilter(obj, event);
    }
    void run(QString operation, QString argument) {
        auto *process = new QProcess(this);
        job = process;
        auto done = [this, process, operation](bool ok) {
            if (job != process)
                return;
            job = nullptr;
            process->deleteLater();
            if (!isVisible())
                return;
            auto reply = QJsonDocument::fromJson(process->readAllStandardOutput());
            if (operation == "choices") {
                choices(reply.array(),
                        ok && reply.isArray()
                            ? ""
                            : "Lens discovery failed. Check the private directory and package manifests.");
                return;
            }
            permission.abort();
            if (!ok || !reply.isObject()) {
                fail("The tool or selected source changed, failed or timed out. Nothing was retried.");
                return;
            }
            if (operation == "render")
                card(reply.object());
#ifdef GENTRIX_WEB
            else {
                auto row = reply.object();
                if (row["pane"] != pane || row["revision"].toInteger() != rev || !row["row"].isArray()) {
                    fail("Review expired. Choose a current selection.");
                    return;
                }
                auto *panel = page();
                // Confine the first GPU-backed child to its own surface. Letting Qt
                // convert the desktop's backing store replaces the X11 window and
                // revokes the unrelated shell writer even before the first check.
                body->setAttribute(Qt::WA_DontCreateNativeAncestors);
                body->setAttribute(Qt::WA_NativeWindow);
                auto *view = new ReviewView(gents, row, body);
                view->installEventFilter(this);
                panel->addWidget(view, 1);
            }
#endif
        };
        connect(process, &QProcess::errorOccurred, this, [done](auto e) {
            if (e == QProcess::FailedToStart)
                done(false);
        });
        connect(process, &QProcess::finished, this,
                [done](int code, auto status) { done(!code && status == QProcess::NormalExit); });
        auto bin = QCoreApplication::applicationDirPath();
        if (operation == "inspect")
            process->start(bin + "/gentrix-workbench", {root, operation, argument});
        else
            process->start(bin + "/lens", {root, install, operation, argument});
    }

  public:
    const QString pane, pin;
    const qint64 rev, provider;
    RowTools(QString directory, Object data, qint64 revision, qint64 pid, std::function<bool()> allowed,
             std::function<void()> close)
        : root(directory), canShare(std::move(allowed)), pane(data["id"].toString()), pin(data["pin"].toString()),
          rev(revision), provider(pid) {
        setObjectName("panel");
        setMinimumWidth(310);
        layout = box(this, true, 12, 10);
        auto *header = box(nullptr);
        layout->addLayout(header);
        header->addWidget(label("Row tools", "title"));
        header->addWidget(label(
            QString("%1   /   Row %2").arg(pane).arg(data["offset"].toInteger() + data["selected"].toInteger() + 1),
            "chip"));
        header->addStretch();
        header->addWidget(button("×", "Close row tools", std::move(close), "flat"));
        if (install.isEmpty())
            choices({});
        else {
            text(page(), "Checking installed tools…");
            run("choices", pane);
        }
    }
    ~RowTools() override {
        disconnect(&permission, nullptr, this, nullptr);
        if (job) {
            disconnect(job, nullptr, this, nullptr);
            job->kill();
        }
    }
    void fail(QString why) {
        waiting = false;
        permission.abort();
        auto *panel = page();
        text(panel, "No result", "title");
        text(panel, why);
        panel->addStretch();
        trace("row-failed");
    }
    void authorized() {
        if (!waiting || !isVisible())
            return;
        waiting = false;
        bool review = offer["recipient"] == reviewId;
        if (review)
            offer["op"] = "read";
        text(page(), "Reading the approved row…");
        run(review ? "inspect" : "render", QString::fromUtf8(QJsonDocument(offer).toJson(QJsonDocument::Compact)));
    }
};
