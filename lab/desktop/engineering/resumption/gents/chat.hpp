// Compiled into a scratch copy of the native workbench. No Gents UI or embedded terminal.
#pragma once

class Chat final : public QFrame {
    QLocalSocket *link = nullptr;
    QTimer deadline;
    QString pending, ticket, session, revision;
    int turns = 0;
    bool forked = false;
    QLabel *source = label("No session selected", "muted");
    QLabel *state = label("Connect to the private node", "message");
    QTextEdit *history = new QTextEdit;
    QLineEdit *draft = new QLineEdit;
    QFrame *card = frame("panel");
    QPushButton *join, *review, *deny, *allow, *send;

    void controls() {
        bool ready = link && pending.isEmpty() && ticket.isEmpty();
        join->setEnabled(!link);
        draft->setReadOnly(!ready || turns >= 6);
        send->setEnabled(ready && turns < 6 && !draft->text().trimmed().isEmpty());
        review->setEnabled(ready && turns >= 2 && !forked);
        card->setVisible(!ticket.isEmpty());
    }
    void drop(QString why) {
        if (!link) return;
        deadline.stop();
        disconnect(link, nullptr, this, nullptr);
        link->abort();
        link->deleteLater();
        link = nullptr;
        ticket.clear();
        pending.clear();
        deny->setDown(false);
        allow->setDown(false);
        history->clear();
        source->setText("Disconnected");
        state->setText(why);
        flag(state, "error", true);
        controls();
        trace("chat lost " + why);
    }
    void issue(QString op) {
        if (!link || !pending.isEmpty() || !isVisible() || !isActiveWindow()) return;
        Object msg{{"op",op}, {"session",session}, {"revision",revision}};
        if (op == "send") {
            if (!send->isEnabled()) return;
            msg["prompt"] = draft->text();
        }
        if (op == "allow" || op == "deny") {
            if (ticket.isEmpty()) return;
            msg["ticket"] = ticket;
            ticket.clear();
        }
        pending = op;
        controls();
        state->setText(op == "send" ? "Waiting for local inference…" : "Checking session…");
        deadline.start(60000);
        link->write(QJsonDocument(msg).toJson(QJsonDocument::Compact) + '\n');
        trace("chat request " + op);
    }
    void render(const Array &rows) {
        history->clear();
        QTextCursor text(history->document());
        auto paragraph = [&](QString title, QString body, const char *color) {
            QTextCharFormat heading, normal;
            heading.setForeground(QColor(color));
            heading.setFontWeight(QFont::DemiBold);
            normal.setForeground(QColor("#e9f2ee"));
            text.insertText(title + "\n", heading);
            text.insertText(body + "\n\n", normal);
        };
        for (const auto &row : rows) {
            auto item = row.toObject();
            paragraph("You", item["prompt"].toString(), "#aec1b8");
            paragraph("Gents   ·   " + item["request"].toString().left(8), item["answer"].toString(), "#5ceca1");
        }
        history->setTextCursor(text);
    }
    void receive() {
        if (pending.isEmpty() || link->bytesAvailable() > 65536) return drop("Unexpected reply");
        if (!link->canReadLine()) return;
        auto reply = QJsonDocument::fromJson(link->readLine()).object();
        if (reply.contains("error")) return drop(reply["error"].toString());
        if (reply["op"] != pending || !reply["turns"].isArray() || !reply["revision"].isString() ||
            (pending != "open" && !session.isEmpty() && reply["session"] != session)) return drop("Reply mismatch");
        deadline.stop();
        flag(state, "error", false);
        auto op = pending;
        pending.clear();
        session = reply["session"].toString();
        revision = reply["revision"].toString();
        auto child = reply["child"].toString();
        forked = !child.isEmpty();
        auto rows = reply["turns"].toArray();
        turns = rows.size();
        source->setText(session.isEmpty() ? "New conversation" : "Source   " + session);
        render(rows);
        if (op == "send") draft->clear();
        if (op == "review") {
            ticket = reply["ticket"].toString();
            state->setText("Review expires in 30 seconds");
            deadline.start(30000);
            history->moveCursor(QTextCursor::Start);
        } else if (op == "deny") state->setText("Denied   ·   No session created");
        else if (forked) state->setText("Fork   " + child + "\nStill composing in the original session");
        else state->setText(turns ? QString("%1 completed   ·   Original session").arg(turns) : "Ready   ·   No messages sent");
        controls();
        if (ticket.isEmpty()) draft->setFocus();
        else deny->setFocus();
        trace("chat received " + op + " " + QString::number(turns) + " " + session + " " + child);
    }
public:
    bool focused() const { return isAncestorOf(qApp->focusWidget()); }
    bool hasDraft() const { return !draft->text().isEmpty(); }
    void withdraw() { drop("Disconnected   ·   Reopen to check the session"); }
    void compose() {
        if (link) {
            if (ticket.isEmpty()) draft->setFocus();
            return;
        }
        draft->setFocus();
        link = new QLocalSocket(this);
        link->setReadBufferSize(65537);
        connect(link, &QLocalSocket::connected, this, [this] { issue("open"); });
        connect(link, &QLocalSocket::readyRead, this, [this] { receive(); });
        connect(link, &QLocalSocket::errorOccurred, this, [this] { drop("Adapter offline   ·   Check session before resending"); });
        connect(link, &QLocalSocket::disconnected, this, [this] { drop("Disconnected   ·   Check session before resending"); });
        link->connectToServer(qEnvironmentVariable("TRIAL_CHAT"));
    }
    void prepare() { if (review->isEnabled()) issue("review"); }
    Chat() {
        setObjectName("panel");
        setMinimumWidth(412);
        auto *layout = box(this, true, 14, 10);
        auto *title = box(nullptr);
        layout->addLayout(title);
        title->addWidget(label("Gents", "title"));
        title->addWidget(label("Qwen 2.5   ·   0.5B   ·   Local", "chip"));
        title->addStretch();
        title->addWidget(join = button("Open   Alt+G", "Open conversation", [this] { compose(); }));
        layout->addWidget(source);
        history->setAccessibleName("Gents conversation");
        history->setReadOnly(true);
        history->setStyleSheet("QTextEdit { background: #101513; border: none; padding: 10px; font-size: 15px; }");
        layout->addWidget(history, 1);
        auto *composeRow = box(nullptr);
        layout->addLayout(composeRow);
        draft->setAccessibleName("Message for Gents");
        draft->setMaxLength(160);
        draft->setPlaceholderText("Message Gents   ·   Enter to send");
        composeRow->addWidget(draft, 1);
        composeRow->addWidget(send = button("Send", "Send message", [this] { issue("send"); }, "primary"));
        connect(draft, &QLineEdit::returnPressed, this, [this] { issue("send"); });
        connect(draft, &QLineEdit::textChanged, this, [this] { controls(); });
        layout->addWidget(review = button("Review fork after first reply   Alt+B", "Review session fork", [this] { prepare(); }));
        auto *decision = box(card, true, 12, 9);
        decision->addWidget(label("GENTRIX   /   ONE-TIME APPROVAL", "section"));
        auto *action = label("Create a local Gents session with just the first question and answer above? Same agent. No later turns or new inference.");
        action->setWordWrap(true);
        decision->addWidget(action);
        auto *buttons = box(nullptr);
        decision->addLayout(buttons);
        buttons->addWidget(deny = button("Deny", "Deny this fork", [this] { issue("deny"); }));
        buttons->addWidget(allow = button("Allow once", "Allow this fork once", [this] { issue("allow"); }, "primary"));
        layout->addWidget(card);
        layout->addWidget(state);
        deadline.setSingleShot(true);
        connect(&deadline, &QTimer::timeout, this, [this] { drop(ticket.isEmpty() ? "Timed out   ·   Check session before resending" : "Review expired"); });
        controls();
    }
};
