// Slice viewer. Only the local service owns the shell, decision and journal.
#include <QtWidgets>
#include <QLocalSocket>

static const char style[] = R"(
QWidget { color: #edf4f1; selection-color: white; selection-background-color: #225940; }
QWidget#workspace { background: #0a100f; }
QFrame#header { background: #111a18; border-bottom: 1px solid #27332f; }
QFrame#panel { background: #141d1b; border: 1px solid #2b3934; border-radius: 14px; }
QFrame#preview { background: #0c1512; border: 1px solid #30443b; border-radius: 9px; }
QFrame#rule { background: #31413b; }
QLabel#brand { font-size: 25px; font-weight: 600; }
QLabel#title { font-size: 21px; font-weight: 600; }
QLabel#headline { font-size: 28px; font-weight: 600; }
QLabel#description { color: #c0d0ca; font-size: 16px; }
QLabel#muted { color: #adbfba; font-size: 14px; }
QLabel#caption { color: #a2b9b0; font-size: 12px; font-weight: 600; letter-spacing: 1.3px; }
QLabel#mint { color: #46e69d; font-weight: 600; }
QLabel#badge { color: #a6f7cd; background: #1e3930; border-radius: 6px; padding: 5px 10px; font-size: 14px; font-weight: 600; }
QLabel#warning { color: #ffd095; }
QLabel#mono, QLabel#identity, QLabel#path, QLabel#content { font-family: monospace; }
QLabel#identity { font-size: 14px; color: #c6d6d0; }
QLabel#path { font-size: 17px; }
QLabel#content { font-size: 21px; color: #79efb6; }
QPlainTextEdit { background: #0a100f; color: #e2f4eb; font-family: monospace; font-size: 16px;
                 border: 1px solid #293832; border-radius: 9px; padding: 10px 4px; }
QPlainTextEdit:focus { border-color: #568f78; }
QPushButton { background: #202d29; border: 1px solid #3b4c45; border-radius: 7px; padding: 9px 15px; font-weight: 500; }
QPushButton:hover { background: #2d4038; border-color: #648173; }
QPushButton:pressed { background: #132b21; }
QPushButton#primary { background: #46e69d; color: #071a10; border-color: #46e69d; font-weight: 600; }
QPushButton#primary:hover { background: #80f5bd; }
QPushButton#allow { background: #163629; color: #85f1bd; border-color: #45946c; }
QPushButton#allow:hover { background: #205238; }
QPushButton:focus, QPushButton#primary:focus { border: 2px solid #c8ffe5; padding: 8px 14px; }
QPushButton:disabled, QPushButton#primary:disabled, QPushButton#allow:disabled { background: #19221f; color: #83978e; border-color: #2a3a32; }
QScrollBar { background: #0a100f; width: 10px; height: 10px; }
QScrollBar::handle { background: #41584d; border-radius: 4px; min-width: 24px; min-height: 24px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
)";

// The same Weave geometry as the native workbench, drawn without an asset loader.
static QPixmap weave() {
    QPixmap mark(96, 96);
    mark.fill(Qt::transparent);
    QPainter p(&mark);
    p.setRenderHint(QPainter::Antialiasing);
    p.setPen(QPen(QColor("#46e69d"), 6, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    QPainterPath path(QPointF(83, 21));
    path.lineTo(58.5, 7); path.quadTo(51.5, 3, 44.5, 7); path.lineTo(27, 17);
    path.quadTo(13, 25, 13, 41); path.lineTo(13, 73); path.lineTo(44.5, 91);
    path.lineTo(69, 77); path.quadTo(83, 69, 83, 53); path.lineTo(83, 37); path.lineTo(55, 53);
    path.moveTo(27, 81); path.lineTo(27, 53); path.quadTo(27, 37, 41, 29); path.lineTo(69, 13);
    path.moveTo(83, 21); path.lineTo(48, 41); path.quadTo(41, 45, 41, 53);
    path.lineTo(41, 73); path.lineTo(62, 61); path.quadTo(69, 57, 69, 49); path.lineTo(69, 45);
    p.drawPath(path);
    return mark;
}

static QFrame *frame(const char *name) {
    auto *f = new QFrame;
    f->setObjectName(name);
    return f;
}

static QLabel *label(QString text, const char *name = "") {
    auto *l = new QLabel;
    l->setObjectName(name);
    l->setTextFormat(Qt::PlainText);
    l->setText(text);
    return l;
}

static QVBoxLayout *column(QWidget *parent, int inset, int spacing) {
    auto *v = new QVBoxLayout(parent);
    v->setContentsMargins(inset, inset, inset, inset);
    v->setSpacing(spacing);
    return v;
}

static QHBoxLayout *row(QVBoxLayout *parent, int spacing = 12) {
    auto *h = new QHBoxLayout;
    h->setSpacing(spacing);
    parent->addLayout(h);
    return h;
}

static QPlainTextEdit *terminal(QString name) {
    auto *view = new QPlainTextEdit;
    view->setAccessibleName(name);
    view->setReadOnly(true);
    view->setLineWrapMode(QPlainTextEdit::NoWrap);
    view->setTabChangesFocus(true);
    return view;
}

static void showText(QPlainTextEdit *view, const QString &text) {
    view->setPlainText(text);
    view->verticalScrollBar()->setValue(view->verticalScrollBar()->maximum());
}

static QLabel *identifier(QVBoxLayout *parent, QString title) {
    auto *box = new QVBoxLayout;
    box->setSpacing(5);
    box->addWidget(label(title, "caption"));
    auto *value = label({}, "mono");
    value->setAccessibleName(title);
    value->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
    box->addWidget(value);
    parent->addLayout(box);
    return value;
}

class Workspace : public QWidget {
    const QString socketPath;
    QLocalSocket *active = nullptr;
    QJsonObject state, command;
    bool online = false;
    int commands = 0;
    QStackedWidget *stage = new QStackedWidget;
    QLabel *target = label({}, "path"), *watch = label("Connecting", "mint"), *journal = label({}, "muted");
    QLabel *session = label({}, "identity"), *epoch = label({}, "identity"), *notice = label({}, "warning");
    QLabel *shell = label({}, "muted"), *liveTitle = label({}, "mint");
    QPlainTextEdit *live = terminal("Live shell output"), *history = terminal("Frozen copy before resize");
    QLabel *copyTitle = label("Frozen copy   /   Before resize", "warning");
    QLabel *badge = label({}, "badge"), *headline = label({}, "headline"), *description = label({}, "description");
    QLabel *content = label({}, "content"), *question, *fingerprint, *sha;
    QFrame *identity = new QFrame, *proof = new QFrame;
    QPushButton *park, *review, *deny, *allow, *freeze, *restore, *verify;

    QPushButton *button(QString text, QString key, std::function<void()> click, const char *name = "") {
        auto *b = new QPushButton;
        b->setObjectName(name);
        b->setAutoDefault(false);
        b->setCursor(Qt::PointingHandCursor);
        b->setText(text);
        connect(b, &QPushButton::clicked, b, std::move(click));
        if (!key.isEmpty()) {
            auto *shortcut = new QShortcut(QKeySequence(key), this);
            shortcut->setAutoRepeat(false);
            connect(shortcut, &QShortcut::activated, b, [b] { if (b->isVisible()) b->click(); });
        }
        return b;
    }

    QFrame *terminalPanel() {
        auto *panel = frame("panel");
        auto *v = column(panel, 18, 14);
        auto *top = row(v);
        top->addWidget(label(">_", "content"));
        top->addWidget(label("Terminal", "title"));
        top->addWidget(shell);
        top->addStretch();
        freeze = button("Freeze history    Ctrl+H", "Ctrl+H", [this] { submit("history"); });
        restore = button("Return to live    Ctrl+L", "Ctrl+L", [this] { submit("live"); });
        top->addWidget(freeze);
        top->addWidget(restore);
        v->addWidget(copyTitle);
        v->addWidget(history, 1);
        auto *line = row(v);
        line->addWidget(liveTitle);
        line->addStretch();
        line->addWidget(label("Read only", "muted"));
        v->addWidget(live, 1);
        auto *check = row(v);
        check->addWidget(label("sha256sum leaf.txt   ·   cat leaf.txt", "identity"));
        check->addStretch();
        verify = button("Check in shell    Ctrl+V", "Ctrl+V", [this] { submit("verify"); });
        check->addWidget(verify);
        return panel;
    }

    QFrame *reviewPanel() {
        auto *panel = frame("panel");
        panel->setFixedWidth(510);
        auto *v = column(panel, 24, 16);
        auto *top = row(v);
        top->addWidget(label("Gents", "title"));
        top->addWidget(label("Tool review", "muted"));
        top->addStretch();
        top->addWidget(badge);
        v->addSpacing(6);
        v->addWidget(headline);
        description->setWordWrap(true);
        v->addWidget(description);
        auto *preview = frame("preview");
        auto *file = column(preview, 16, 12);
        auto *path = row(file);
        path->addWidget(label("/work/leaf.txt", "path"));
        path->addStretch();
        path->addWidget(label("NEW FILE", "caption"));
        file->addWidget(content);
        content->setAccessibleName("Exact file contents");
        v->addWidget(preview);
        auto *scope = row(v);
        scope->addWidget(label("One call   ·   No overwrite"));
        scope->addStretch();
        scope->addWidget(label("Default: deny", "muted"));
        auto *ids = column(identity, 0, 16);
        question = identifier(ids, "QUESTION");
        fingerprint = identifier(ids, "REQUEST FINGERPRINT");
        v->addWidget(identity);
        sha = identifier(column(proof, 0, 0), "FILE SHA-256");
        v->addWidget(proof);
        v->addStretch();
        review = button("Start review    Ctrl+R", "Ctrl+R", [this] { submit("review"); }, "primary");
        v->addWidget(review);
        auto *decision = row(v);
        deny = button("Deny    Ctrl+D", "Ctrl+D", [this] { submit("decide", "deny"); });
        allow = button("Allow once", {}, [this] { submit("decide", "once"); }, "allow");
        allow->setFocusPolicy(Qt::NoFocus); // No Enter, Space or shortcut can grant permission.
        decision->addWidget(deny, 1);
        decision->addWidget(allow, 1);
        return panel;
    }

    void controls() {
        const auto phase = state["phase"].toString();
        const bool parked = state["parked"].toBool(), narrow = state["narrow"].toBool();
        const bool idle = online && command.isEmpty();
        const bool normal = idle && !parked && !narrow;
        const bool settled = phase == "ready" || phase == "denied" || phase == "verified";
        watch->setText(!online ? "Disconnected" : idle ? "●  Watching" : "Working…");
        park->setEnabled(idle && !narrow && (parked || settled));
        freeze->setEnabled(normal && settled);
        restore->setEnabled(idle && !parked && narrow);
        verify->setEnabled(normal && phase == "verified");
        review->setEnabled(normal && (phase == "ready" || phase == "denied"));
        deny->setEnabled(normal && phase == "pending");
        allow->setEnabled(deny->isEnabled());
    }

    void render(const QJsonObject &reply) {
        if (state["question"] != reply["question"] || state["fingerprint"] != reply["fingerprint"]) {
            // A release over a replacement question must not decide it.
            allow->setDown(false);
            deny->setDown(false);
        }
        if (state["terminal"] != reply["terminal"]) showText(live, reply["terminal"].toString());
        if (state["history"] != reply["history"]) showText(history, reply["history"].toString());
        state = reply;
        const auto phase = state["phase"].toString();
        const bool parked = state["parked"].toBool(), narrow = state["narrow"].toBool();
        stage->setCurrentIndex(parked ? 1 : 0);
        stage->show();
        target->setText(state["target"].toString());
        session->setText(state["session"].toString());
        epoch->setText(state["epoch"].toString());
        const int records = state["records"].toInt();
        journal->setText(QString("Journal   %1 %2").arg(records).arg(records == 1 ? "event" : "events"));
        park->setText(parked ? "Recover    Ctrl+P" : "Park    Ctrl+P");
        shell->setText(QString("PID %1").arg(state["shell"].toInt()));
        freeze->setVisible(!narrow);
        restore->setVisible(narrow);
        copyTitle->setVisible(narrow);
        history->setVisible(narrow);
        liveTitle->setText(narrow ? "Live shell   /   Narrow" : "Live shell");
        badge->setText(phase.left(1).toUpper() + phase.mid(1));
        if (phase == "ready") {
            headline->setText("Ready for review");
            description->setText("Start a Gents turn to see the proposed contents before deciding whether to create this file.");
        } else if (phase == "pending") {
            headline->setText("Allow file creation?");
            description->setText("Gents wants to write the exact text below. Only the first decision is saved.");
        } else if (phase == "accepted") {
            headline->setText("Allow once saved");
            description->setText("The decision is recorded. The file has not yet been verified.");
        } else if (phase == "verified") {
            headline->setText("File verified");
            description->setText("Allow once was saved and the file was verified. Check it independently in the shared shell.");
        } else if (phase == "denied") {
            headline->setText("Request denied");
            description->setText("The denial is saved. A new review starts a fresh Gents turn with its own question.");
        } else {
            headline->setText("Outcome uncertain");
            description->setText("The file operation needs inspection. Do not resubmit this request.");
        }
        content->setText(state["word"].toString());
        content->setVisible(!content->text().isEmpty());
        question->setText(state["question"].toString());
        identity->setVisible(!question->text().isEmpty());
        auto digest = [](QString hex) { return hex.left(32) + "\n" + hex.mid(32); };
        fingerprint->setText(digest(state["fingerprint"].toString()));
        sha->setText(digest(state["sha"].toString()));
        proof->setVisible(phase == "verified");
        deny->setVisible(phase == "pending");
        allow->setVisible(phase == "pending");
        review->setVisible(phase == "ready" || phase == "denied");
        controls();
        // Only the isolated driver opts in to metadata containing the actual display text.
        if (qEnvironmentVariableIsSet("GENTRIX_SLICE_OBSERVE")) {
            repaint();
            const QJsonObject report{{"state", state}, {"commands", commands}};
            setWindowTitle("Gentrix " + QString::fromUtf8(QJsonDocument(report).toJson(QJsonDocument::Compact)));
        } else {
            setWindowTitle("Gentrix — " + target->text());
        }
    }

    void submit(QString op, QString choice = {}) {
        if (!online || !command.isEmpty()) return;
        command = {{"op", op}};
        if (op == "decide") {
            command["question"] = state["question"];
            command["fingerprint"] = state["fingerprint"];
            command["choice"] = choice;
        }
        notice->clear();
        controls();
        poll();
    }

    void poll() {
        if (active) return;
        const bool action = !command.isEmpty();
        const QJsonObject request = action ? command : QJsonObject{{"op", "state"}};
        auto *socket = active = new QLocalSocket(this);
        connect(socket, &QLocalSocket::connected, this, [socket, request] {
            socket->write(QJsonDocument(request).toJson(QJsonDocument::Compact) + '\n');
        });
        auto finish = [this, socket, action] {
            if (active != socket) return;
            active = nullptr;
            socket->deleteLater();
            // A click during a poll queues one immutable request, never a second flight.
            if (!action && !command.isEmpty()) { poll(); return; }
            command = {};
            const auto reply = socket->canReadLine() ? QJsonDocument::fromJson(socket->readLine()).object() : QJsonObject{};
            if (!reply.contains("phase")) {
                online = false;
                if (action) notice->setText("No reply. Check the journal before acting again.");
                controls();
                setWindowTitle("Gentrix — Disconnected");
                return;
            }
            if (!action && online && state == reply) return;
            online = true;
            if (action) {
                ++commands;
                const auto result = reply["result"].toString();
                if (result == "stale") notice->setText("Question changed. Decision not applied.");
                if (result == "blocked") notice->setText("Action unavailable in this state.");
                if (result == "unknown" || result == "error") notice->setText("Action not confirmed. Check the journal.");
            }
            render(reply);
        };
        connect(socket, &QLocalSocket::readyRead, this, [socket, finish] { if (socket->canReadLine()) finish(); });
        connect(socket, &QLocalSocket::errorOccurred, this, finish);
        connect(socket, &QLocalSocket::disconnected, this, finish);
        QTimer::singleShot(action ? 90000 : 6000, socket, finish);
        socket->connectToServer(socketPath);
    }

public:
    explicit Workspace(QString path) : socketPath(std::move(path)) {
        setObjectName("workspace");
        resize(1400, 900);
        auto *root = column(this, 0, 0);
        auto *header = frame("header");
        auto *h = new QHBoxLayout(header);
        h->setContentsMargins(24, 17, 24, 17);
        h->setSpacing(18);
        auto *logo = label({});
        logo->setPixmap(weave().scaledToHeight(38, Qt::SmoothTransformation));
        h->addWidget(logo);
        h->addWidget(label("Gentrix", "brand"));
        auto *rule = frame("rule");
        rule->setFixedSize(1, 28);
        h->addWidget(rule);
        h->addWidget(target);
        h->addStretch();
        h->addWidget(watch);
        h->addWidget(journal);
        park = button("Park    Ctrl+P", "Ctrl+P", [this] { submit(state["parked"].toBool() ? "resume" : "park"); });
        h->addWidget(park);
        root->addWidget(header);
        auto *panes = new QWidget;
        auto *body = new QHBoxLayout(panes);
        body->setContentsMargins(22, 22, 22, 0);
        body->setSpacing(18);
        body->addWidget(terminalPanel(), 1);
        body->addWidget(reviewPanel());
        stage->addWidget(panes);
        auto *parked = new QWidget;
        auto *message = column(parked, 0, 14);
        message->addStretch();
        message->addWidget(label("Tab parked", "headline"), 0, Qt::AlignCenter);
        message->addWidget(label("Recover with Ctrl+P to return to the same shell and review.", "description"), 0, Qt::AlignCenter);
        message->addStretch();
        stage->addWidget(parked);
        root->addWidget(stage, 1);
        auto *footer = row(root);
        footer->setContentsMargins(26, 16, 26, 17);
        footer->addWidget(label("SESSION", "caption"));
        footer->addWidget(session);
        footer->addSpacing(12);
        footer->addWidget(label("EPOCH", "caption"));
        footer->addWidget(epoch);
        footer->addStretch();
        footer->addWidget(notice);
        controls();
        watch->setText("Connecting");
        stage->hide();
        auto *timer = new QTimer(this);
        connect(timer, &QTimer::timeout, this, &Workspace::poll);
        timer->start(350);
        QTimer::singleShot(0, this, &Workspace::poll);
    }
};

int main(int argc, char **argv) {
    if (argc != 2) { qCritical("usage: window SOCKET"); return 2; }
    QApplication app(argc, argv);
    app.setApplicationName("Gentrix");
    app.setStyle("Fusion");
    QFont font = app.font();
    font.setPixelSize(15);
    app.setFont(font);
    app.setStyleSheet(QString::fromUtf8(style));
    Workspace workspace(QString::fromLocal8Bit(argv[1]));
    workspace.show();
    return app.exec();
}
