#include <QAccessible>
#include <QApplication>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QPlainTextEdit>
#include <QProcess>
#include <QPushButton>
#include <QSaveFile>
#include <QShortcut>
#include <QTextEdit>
#include <QVBoxLayout>
#include <tuple>

static QJsonObject load(const QString &path) {
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly)) qFatal("Cannot open %s", qPrintable(path));
    auto obj = QJsonDocument::fromJson(file.readAll()).object();
    if (obj.isEmpty()) qFatal("Bad conversation state");
    return obj;
}

class Conversation : public QWidget {
    const QJsonObject scope = load("conversation.json");
    const QJsonObject workspace = scope["workspace"].toObject();
    const QString session = workspace["sessionId"].toString();
    const QString path = session + ".draft";
    QJsonArray ids{scope["seed"]};
    bool busy = false, online = false, pending = false, sending = false, restored = false;
    const bool observing = qEnvironmentVariableIsSet("GENTRIX_DESKTOP_OBSERVE");
    QProcess reader;
    QTextEdit *history = new QTextEdit;
    QPlainTextEdit *draft = new QPlainTextEdit;
    QLabel *status = new QLabel, *hint = new QLabel, *count = new QLabel;
    QPushButton *send = new QPushButton("Send   Ctrl+Enter"), *refresh = new QPushButton;

    std::tuple<int, int, int, bool, qsizetype> saved{-1, 0, 0, false, 0};
    // Persist a receipt cursor, not a second copy of the Gents transcript.
    void save() {
        auto c = draft->textCursor();
        // Qt may signal text, selection and cursor changes for a single edit.
        auto state = std::tuple{draft->document()->revision(), c.position(), c.anchor(), pending, ids.size()};
        if (saved == state) return;
        const auto bytes = QJsonDocument(QJsonObject{
            {"workspace", workspace}, {"ids", ids}, {"pending", pending},
            {"text", draft->toPlainText()}, {"cursor", c.position()}, {"anchor", c.anchor()}
        }).toJson(QJsonDocument::Compact);
        QSaveFile file(path);
        if (!file.open(QIODevice::WriteOnly) || file.write(bytes) != bytes.size() || !file.commit())
            qFatal("Could not save draft");
        saved = state;
    }

    void restore() {
        if (!QFile::exists(path)) return;
        auto record = load(path);
        if (record["workspace"].toObject() != workspace) qFatal("Different conversation");
        ids = record["ids"].toArray();
        pending = record["pending"].toBool();
        draft->setPlainText(record["text"].toString());
        auto c = draft->textCursor();
        c.setPosition(record["anchor"].toInt());
        c.setPosition(record["cursor"].toInt(), QTextCursor::KeepAnchor);
        draft->setTextCursor(c);
        restored = !draft->document()->isEmpty();
    }

    void observe() {
        if (!observing) return;
        auto editor = QAccessible::queryAccessibleInterface(draft);
        auto log = QAccessible::queryAccessibleInterface(history);
        auto button = QAccessible::queryAccessibleInterface(send);
        auto text = editor->textInterface();
        auto c = draft->textCursor();
        QJsonObject data{{"qt", qVersion()}, {"ids", ids}, {"busy", busy}, {"online", online},
            {"pending", pending}, {"restored", restored}, {"send", !button->state().disabled},
            {"editor", editor->text(QAccessible::Name)}, {"reader", log->text(QAccessible::Name)},
            {"editable", editor->role() == QAccessible::EditableText && !editor->state().readOnly},
            {"readonly", bool(log->state().readOnly)}, {"focused", bool(editor->state().focused)},
            {"reading", bool(log->state().focused)}, {"selection", history->textCursor().selectedText()},
            {"cursor", c.position()}, {"anchor", c.anchor()}, {"selected", c.selectedText()},
            {"draft", text->text(0, text->characterCount())}, {"history", history->toPlainText()}};
        setWindowTitle("Gentrix " + QString::fromUtf8(QJsonDocument(data).toJson(QJsonDocument::Compact)));
    }

    void controls() {
        send->setEnabled(online && !busy && !pending && !draft->toPlainText().trimmed().isEmpty());
        refresh->setEnabled(!busy);
        refresh->setText(online ? "Refresh   F5" : "Reconnect   F5");
        status->setText(busy ? (sending ? "Waiting for Qwen" : "Reading session")
                             : online ? "Connected" : "Offline");
        status->setStyleSheet(online ? "color:#98e3bf" : "color:#ffce91");
        hint->setText(pending ? (sending ? "Waiting for a confirmed reply" : "Send unconfirmed · check Gents before sending again")
            : !online && !busy ? "Saved here · showing last read · nothing queued"
            : restored ? "Draft restored on this device · not sent"
            : draft->document()->isEmpty() ? "Enter for a new line" : "Saved on this device · not sent");
        observe();
    }

    void render(const QJsonArray &rows) {
        history->clear();
        QTextCursor c(history->document());
        auto line = [&](const QString &body, const char *color, int size, bool label, int space) {
            QTextBlockFormat block;
            block.setTopMargin(space);
            if (c.position()) c.insertBlock(block); else c.setBlockFormat(block);
            QTextCharFormat style;
            style.setForeground(QColor(color));
            style.setFontPointSize(size);
            style.setFontWeight(label ? QFont::DemiBold : QFont::Normal);
            c.insertText(body, style); // Plain text, including untrusted model output.
        };
        ids = {};
        for (const auto &value : rows) {
            auto row = value.toObject();
            ids.append(row["id"]);
            line(QString("YOU     /     %1").arg(ids.size(), 2, 10, QChar('0')), "#6b6253", 10, true, ids.size() == 1 ? 0 : 20);
            line(row["question"].toString(), "#24332f", 13, false, 3);
            line("QWEN     /     LOCAL", "#08705c", 10, true, 11);
            line(row["answer"].toString(), "#074d44", 14, false, 3);
        }
        history->setTextCursor(c);
        count->setText(QString("%1 completed %2").arg(ids.size()).arg(ids.size() == 1 ? "turn" : "turns"));
    }

    void request(bool dispatch) {
        if (busy || (dispatch && !send->isEnabled())) return;
        busy = true;
        sending = dispatch;
        QJsonObject request{{"workspace", workspace}, {"ids", ids}};
        if (dispatch) {
            pending = true;
            save(); // Never replay a potentially dispatched send on restart.
            request["send"] = draft->toPlainText();
            draft->setReadOnly(true);
        }
        controls();
        reader.start();
        reader.write(QJsonDocument(request).toJson(QJsonDocument::Compact));
        reader.closeWriteChannel();
    }

    void finish(int code, QProcess::ExitStatus exit) {
        const auto rows = QJsonDocument::fromJson(reader.readAllStandardOutput()).array();
        online = exit == QProcess::NormalExit && code == 0 && !rows.isEmpty();
        if (online) {
            render(rows);
            if (sending) {
                pending = false;
                draft->clear();
            }
            save();
        }
        draft->setReadOnly(false);
        sending = busy = false;
        controls();
    }

public:
    Conversation(const QString &python, const QString &adapter) {
        setWindowTitle("Gentrix  /  Conversation");
        resize(920, 710);
        setStyleSheet(R"(
            QWidget { background:#f9f8f3; color:#213b35; font: 15px 'Adwaita Sans'; }
            #bar, #bar QLabel { background:#103c36; color:#ffffff; }
            #brand { font-weight:800; letter-spacing:2px; }
            #title { font-size:26px; font-weight:700; }
            #muted { color:#53685f; font-size:14px; }
            #card, #card QLabel { background:#ffffff; }
            #card { border:1px solid #91b9ad; border-radius:12px; }
            #compose { background:#ffffff; font-size:18px; }
            #section { color:#166b59; font-weight:700; }
            QPlainTextEdit, QTextEdit { border:none; selection-background-color:#207768; selection-color:white; }
            QPushButton { border:1px solid #aac2b9; border-radius:7px; padding:8px 15px; font-weight:600; }
            #send { background:#106856; color:white; border-color:#106856; }
            QPushButton:disabled, #send:disabled { color:#62736c; background:#e4ebe7; border-color:#e4ebe7; }
            QPushButton:focus { border-color:#d58a42; }
        )");
        auto root = new QVBoxLayout(this);
        root->setContentsMargins(0, 0, 0, 0);
        root->setSpacing(0);
        auto bar = new QWidget;
        bar->setObjectName("bar");
        auto top = new QHBoxLayout(bar);
        top->setContentsMargins(32, 17, 32, 17);
        auto label = [](const QString &s, const char *name) {
            auto p = new QLabel(s);
            p->setObjectName(name);
            return p;
        };
        top->addWidget(label("GNTRX", "brand"));
        top->addSpacing(13);
        top->addWidget(new QLabel("/     Gents     /     reef"));
        top->addStretch();
        top->addWidget(status);
        root->addWidget(bar);
        auto body = new QVBoxLayout;
        body->setContentsMargins(32, 22, 32, 24);
        body->setSpacing(14);
        root->addLayout(body);
        auto heading = new QHBoxLayout;
        heading->addWidget(label("Conversation", "title"));
        heading->addWidget(label("  /  " + session.left(8), "muted"));
        heading->addStretch();
        count->setObjectName("muted");
        heading->addWidget(count);
        heading->addWidget(refresh);
        body->addLayout(heading);
        history->setReadOnly(true);
        history->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
        history->setAccessibleName("Conversation history");
        history->setTabChangesFocus(true);
        body->addWidget(history, 1);
        auto card = new QWidget;
        card->setObjectName("card");
        auto box = new QVBoxLayout(card);
        box->setContentsMargins(20, 15, 20, 15);
        auto tools = new QHBoxLayout;
        tools->addWidget(label("Message to Qwen", "section"));
        tools->addStretch();
        tools->addWidget(label("Ctrl+1  History      Ctrl+2  Draft", "muted"));
        box->addLayout(tools);
        draft->setObjectName("compose");
        draft->setAccessibleName("Message to Qwen");
        draft->setTabChangesFocus(true);
        draft->setPlaceholderText("Write a message…");
        draft->setFixedHeight(70);
        box->addWidget(draft);
        auto actions = new QHBoxLayout;
        hint->setObjectName("muted");
        actions->addWidget(hint);
        actions->addStretch();
        send->setObjectName("send");
        actions->addWidget(send);
        box->addLayout(actions);
        body->addWidget(card);
        restore();
        draft->setFocus();
        reader.setProgram(python);
        reader.setArguments({"-IBu", adapter});
        reader.setStandardErrorFile("reader.log", QIODevice::Append);
        auto env = QProcessEnvironment::systemEnvironment();
        env.remove("DISPLAY");
        env.remove("XAUTHORITY");
        reader.setProcessEnvironment(env);
        connect(&reader, &QProcess::finished, this, &Conversation::finish);
        connect(&reader, &QProcess::errorOccurred, this, [](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart) qFatal("Cannot launch conversation reader");
        });
        connect(draft, &QPlainTextEdit::textChanged, this, [this] { restored = false; save(); controls(); });
        connect(draft, &QPlainTextEdit::cursorPositionChanged, this, [this] { save(); observe(); });
        connect(draft, &QPlainTextEdit::selectionChanged, this, [this] { save(); observe(); });
        connect(history, &QTextEdit::selectionChanged, this, &Conversation::observe);
        connect(qApp, &QApplication::focusChanged, this, &Conversation::observe);
        connect(send, &QPushButton::clicked, this, [this] { request(true); });
        connect(refresh, &QPushButton::clicked, this, [this] { request(false); });
        new QShortcut(QKeySequence("Ctrl+1"), this, [this] { history->setFocus(); });
        new QShortcut(QKeySequence("Ctrl+2"), this, [this] { draft->setFocus(); });
        new QShortcut(QKeySequence("Ctrl+Return"), this, [this] { if (draft->hasFocus()) request(true); });
        new QShortcut(QKeySequence("F5"), this, [this] { request(false); });
        request(false);
    }
};

int main(int argc, char **argv) {
    QApplication app(argc, argv);
    if (argc != 3) return 2;
    Conversation host(argv[1], argv[2]);
    host.show();
    return app.exec();
}
