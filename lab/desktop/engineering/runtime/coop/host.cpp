// Cooperative pane study. The host owns every widget and the only editable copy.
#include <QAccessible>
#include <QApplication>
#include <QDir>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QLineEdit>
#include <QLocalServer>
#include <QLocalSocket>
#include <QPainter>
#include <QShortcut>
#include <QSpinBox>
#include <QTime>
#include <QVBoxLayout>

static constexpr int distanceKm = 9, depart = 8 * 60, rest = 15;
static QString clockText(int minutes) {
    return QTime(0, 0).addSecs(minutes * 60).toString("HH:mm");
}

static QLabel *label(const QString &text, const char *style) {
    auto l = new QLabel(text);
    l->setTextFormat(Qt::PlainText);
    l->setObjectName(style);
    return l;
}

class Profile : public QWidget {
    void paintEvent(QPaintEvent *) override {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing);
        const int w = width() - 16, h = height() - 50;
        p.translate(8, 12);
        p.setPen(QPen(QColor("#d4e0da"), 1, Qt::DashLine));
        for (int y : {0, h / 2, h}) p.drawLine(0, y, w, y);
        QPolygonF trail;
        for (auto point : {QPointF(0, .90), {.09, .82}, {.15, .60}, {.23, .63},
                           {.31, .44}, {.4, .48}, {.49, .28}, {.56, .32}, {.65, .04},
                           {.72, .18}, {.8, .43}, {.87, .36}, {.94, .54}, {1, .54}})
            trail << QPointF(point.x() * w, point.y() * h);
        QLinearGradient fill(0, 0, 0, h);
        fill.setColorAt(0, QColor("#72d3ae"));
        fill.setColorAt(1, QColor("#e4f6ed"));
        p.setPen(Qt::NoPen);
        p.setBrush(fill);
        p.drawPolygon(QPolygonF(trail) << QPointF(w, h) << QPointF(0, h));
        p.setPen(QPen(QColor("#087a62"), 3, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
        p.drawPolyline(trail);
        p.setBrush(Qt::white);
        for (auto point : {trail.first(), trail.last()}) p.drawEllipse(point, 5, 5);
        p.setPen(QColor("#42645e"));
        p.drawText(0, h + 25, "Trailhead");
        p.drawText(QRect(0, h + 3, w, 28), Qt::AlignRight | Qt::AlignVCenter, "Lake shore");
    }
};

class Desk : public QWidget {
    QLocalServer server;
    QLocalSocket *peer = nullptr;
    int generation = 0, revision = 0, accepted = 0;
    int staleGeneration = 0, staleRevision = 0, invalid = 0;
    const bool observe = qEnvironmentVariableIsSet("GENTRIX_DESKTOP_OBSERVE");
    QFrame *pane = new QFrame;
    QSpinBox *pace = new QSpinBox;
    QLineEdit *draft = new QLineEdit;
    QLabel *status = label({}, "badge");
    QLabel *arrival = label({}, "time");
    QLabel *detail = label({}, "detail");
    QLabel *hint = label({}, "hint");
    QLabel *slotInfo = label({}, "foot");

    void report() {
        if (!observe) return;
        auto a = QAccessible::queryAccessibleInterface(draft);
        auto text = a ? a->textInterface() : nullptr;
        int start = -1, end = -1;
        if (text && text->selectionCount()) text->selection(0, &start, &end);
        QJsonObject state{
            {"generation", generation}, {"revision", revision}, {"accepted", accepted},
            {"connected", peer != nullptr}, {"wrong_generation", staleGeneration},
            {"wrong_revision", staleRevision}, {"invalid", invalid},
            {"width", pane->width()}, {"height", pane->height()}, {"pace", pace->value()},
            {"focus", draft->hasFocus() ? "note" : pace->hasFocus() ? "pace" : "other"},
            {"editor", text && a->role() == QAccessible::EditableText && a->state().editable},
            {"name", a ? a->text(QAccessible::Name) : QString()},
            {"draft", a ? a->text(QAccessible::Value) : QString()},
            {"focused", a && a->state().focused}, {"cursor", text ? text->cursorPosition() : -1},
            {"start", start}, {"end", end}, {"arrival", arrival->text()},
            {"detail", detail->text()}, {"hint", hint->text()}, {"qt", qVersion()}
        };
        setWindowTitle("Pane " + QString::fromUtf8(QJsonDocument(state).toJson(QJsonDocument::Compact)));
    }

    void offline() {
        status->setText("Offline");
        status->setStyleSheet("background:#573e28;color:#ffcf94");
        arrival->setText("— : —");
        detail->setText("Route reader disconnected. You can still edit the plan and your note.");
        hint->setText("Waiting for the reader");
        report();
    }

    void updateReader() {
        slotInfo->setText(QString("PANE   %1 × %2").arg(pane->width()).arg(pane->height()));
        if (!peer) return report();
        // No key events, draft contents, selection or shell handles cross this boundary.
        QJsonObject context{
            {"type", "route.v1"}, {"generation", generation}, {"revision", ++revision},
            {"width", pane->width()}, {"height", pane->height()}, {"focused", draft->hasFocus()},
            {"km", distanceKm}, {"depart", depart}, {"rest", rest}, {"pace", pace->value()}
        };
        if (peer->bytesToWrite() > 8192) return peer->abort();
        peer->write(QJsonDocument(context).toJson(QJsonDocument::Compact) + '\n');
        status->setText("Updating");
        status->setStyleSheet("background:#254c46;color:#9af1c8");
        arrival->setText("— : —");
        detail->clear();
        hint->clear();
        report();
    }

    void receive(QLocalSocket *socket) {
        while (socket == peer && socket->bytesAvailable()) {
            if (!socket->canReadLine()) {
                if (socket->bytesAvailable() == socket->readBufferSize()) {
                    ++invalid;
                    socket->abort();
                }
                return;
            }
            const auto card = QJsonDocument::fromJson(socket->readLine()).object();
            const int minutes = card["arrival"].toInt(-1);
            const auto body = card["detail"].toString();
            const auto tip = card["hint"].toString();
            if (card.size() != 6 || card["type"] != "brief.v1" || minutes < 0 || minutes >= 1440 ||
                body.isEmpty() || body.size() > 120 || tip.isEmpty() || tip.size() > 40 ||
                card["generation"].toInt() < 1 || card["revision"].toInt() < 1) {
                ++invalid;
                return socket->abort();
            }
            if (card["generation"].toInt() != generation) ++staleGeneration;
            else if (card["revision"].toInt() != revision || revision == accepted) ++staleRevision;
            else {
                accepted = revision;
                status->setText("Connected");
                arrival->setText(clockText(minutes));
                detail->setText(body);
                hint->setText(tip);
            }
            report();
        }
    }

    void attach() {
        auto socket = server.nextPendingConnection();
        if (peer) {
            socket->abort();
            socket->deleteLater();
            return;
        }
        peer = socket;
        ++generation;
        revision = accepted = 0;
        socket->setReadBufferSize(2048);
        connect(socket, &QLocalSocket::disconnected, this, [this, socket] {
            socket->deleteLater();
            peer = nullptr;
            offline();
        });
        connect(socket, &QLocalSocket::readyRead, this, [this, socket] { receive(socket); });
        updateReader();
    }

    bool eventFilter(QObject *object, QEvent *event) override {
        if (object == pane && event->type() == QEvent::Resize) updateReader();
        return QWidget::eventFilter(object, event);
    }

public:
    Desk() {
        setWindowTitle("Field desk");
        resize(1160, 630);
        setMinimumSize(910, 570);
        setStyleSheet(R"(
            QWidget { color:#163531; font:16px 'Fira Sans'; }
            QFrame#paper { background:#ffffff; border-radius:18px; }
            QFrame#reader { background:#103731; border-radius:18px; }
            QLabel#brand { font:bold 24px 'Fira Sans'; }
            QLabel#title { font:600 35px 'Fira Sans'; }
            QLabel#eyebrow, QLabel#foot, QLabel#light, QLabel#hint {
                color:#327062; font:bold 14px 'Hack'; }
            QLabel#foot { color:#45635e; }
            QLabel#light, QLabel#hint { color:#93e6c4; }
            QLabel#name { font:500 19px 'Fira Sans'; }
            QLabel#detail { color:#effff8; font:19px 'Fira Sans'; }
            QLabel#badge { font:500 15px 'Fira Sans'; padding:6px 12px; border-radius:12px; }
            QLabel#time { color:#f4fff8; font:600 64px 'Fira Sans'; }
            QLineEdit, QSpinBox { background:#f4f7f4; border:2px solid #ccdbd4;
                border-radius:9px; padding:10px; font:500 19px 'Fira Sans'; }
            QLineEdit:focus, QSpinBox:focus { border-color:#05896e; background:white; }
        )");
        auto palette = this->palette();
        palette.setColor(QPalette::Window, QColor("#edf2ee"));
        palette.setColor(QPalette::Highlight, QColor("#13785f"));
        setPalette(palette);
        auto main = new QVBoxLayout(this);
        main->setContentsMargins(32, 20, 32, 20);
        main->setSpacing(18);
        auto header = new QHBoxLayout;
        header->addWidget(label("Field desk", "brand"));
        header->addStretch();
        header->addWidget(label("GENTRIX   /   PANE STUDY", "foot"));
        main->addLayout(header);
        auto columns = new QHBoxLayout;
        columns->setSpacing(18);
        main->addLayout(columns, 1);
        auto paper = new QFrame;
        paper->setObjectName("paper");
        columns->addWidget(paper, 9);
        auto plan = new QVBoxLayout(paper);
        plan->setContentsMargins(28, 26, 28, 26);
        plan->setSpacing(12);
        plan->addWidget(label("01   /   DAY WALK", "eyebrow"));
        plan->addWidget(label("Juniper Lake", "title"));
        auto profile = new Profile;
        profile->setAccessibleName("Trail profile from trailhead to lake shore");
        plan->addWidget(profile, 1);
        plan->addWidget(label(QString("%1 km    /    Leave at %2    /    %3 min break")
                                  .arg(distanceKm).arg(clockText(depart)).arg(rest), "foot"));
        plan->addSpacing(12);
        plan->addWidget(label("Walking pace", "name"));
        pace->setAccessibleName("Walking pace");
        pace->setRange(8, 40);
        pace->setValue(20);
        pace->setSuffix("  min / km");
        pace->setButtonSymbols(QAbstractSpinBox::NoButtons);
        plan->addWidget(pace);
        pane->setObjectName("reader");
        columns->addWidget(pane, 10);
        auto reader = new QVBoxLayout(pane);
        reader->setContentsMargins(28, 24, 28, 26);
        reader->setSpacing(10);
        auto top = new QHBoxLayout;
        top->addWidget(label("02   /   ROUTE READER", "light"));
        top->addStretch();
        top->addWidget(status);
        reader->addLayout(top);
        reader->addStretch();
        reader->addWidget(label("Arrival at the lake", "detail"));
        reader->addWidget(arrival);
        detail->setWordWrap(true);
        detail->setMinimumHeight(54);
        reader->addWidget(detail);
        reader->addStretch();
        reader->addWidget(hint);
        reader->addSpacing(10);
        reader->addWidget(label("Meeting note   /   Local draft", "detail"));
        draft->setAccessibleName("Meeting note");
        draft->setPlaceholderText("Where should we meet?");
        reader->addWidget(draft);
        auto footer = new QHBoxLayout;
        footer->addWidget(label("Ctrl+1   Pace     ↑ ↓   Adjust     Ctrl+2   Note", "foot"));
        footer->addStretch();
        footer->addWidget(slotInfo);
        main->addLayout(footer);
        new QShortcut(QKeySequence("Ctrl+1"), this, [this] { pace->setFocus(); });
        new QShortcut(QKeySequence("Ctrl+2"), this, [this] { draft->setFocus(); });
        connect(qApp, &QApplication::focusChanged, this, [this] { updateReader(); });
        connect(pace, &QSpinBox::valueChanged, this, &Desk::updateReader);
        connect(draft, &QLineEdit::cursorPositionChanged, this, &Desk::report);
        connect(draft, &QLineEdit::selectionChanged, this, &Desk::report);
        connect(draft, &QLineEdit::textChanged, this, &Desk::report);
        pane->installEventFilter(this);
        offline();
        server.setSocketOptions(QLocalServer::UserAccessOption);
        connect(&server, &QLocalServer::newConnection, this, &Desk::attach);
        if (!server.listen(QDir::current().absoluteFilePath("reader.sock")))
            qFatal("Could not open pane socket: %s", qPrintable(server.errorString()));
    }
};

int main(int argc, char **argv) {
    QApplication app(argc, argv);
    Desk desk;
    desk.show();
    return app.exec();
}
