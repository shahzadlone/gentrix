#include <QApplication>
#include <QKeyEvent>
#include <QLineEdit>
#include <QMouseEvent>
#include <QPainter>
#include <QPainterPath>
#include <QPaintEvent>
#include <QPlainTextEdit>
#include <QSocketNotifier>
#include <QTextDocument>
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <unistd.h>
#include <utility>

namespace {
constexpr int widthPx = 560, imageHeight = 448;
constexpr QRect workspace(212, 138, 2 * widthPx, 746), witness(1315, 20, 10, 10);
constexpr QPoint destination(1210, 88);
const QColor paper("#0b0b0b"), panel("#141414"), ink("#f3f5f4"), muted("#a2aca6"),
    mint("#3ce487"), edge("#303431"), wash("#10271a"), selected("#296842"), amber("#efbd72");

QFont type(int pixels, QFont::Weight weight = QFont::Normal, bool mono = false) {
    QFont font(mono ? "Noto Sans Mono" : "Noto Sans");
    font.setPixelSize(pixels);
    font.setWeight(weight);
    return font;
}

void label(QPainter &p, QRect bounds, const QString &text, QColor color, int pixels = 14,
           QFont::Weight weight = QFont::Medium, Qt::Alignment side = Qt::AlignLeft) {
    p.setFont(type(pixels, weight));
    p.setPen(color);
    p.drawText(bounds, side | Qt::AlignVCenter, text);
}

void card(QPainter &p, QRect r, QColor fill, QColor border, int radius = 8) {
    p.setPen(border);
    p.setBrush(fill);
    p.drawRoundedRect(QRectF(r).adjusted(.5, .5, -.5, -.5), radius, radius);
}

void dot(QPainter &p, int x, int y, int radius, QColor color) {
    p.setBrush(color);
    p.setPen(Qt::NoPen);
    p.drawEllipse(QPoint(x, y), radius, radius);
}

// The three strokes of design/marks/weave.svg in its original 96-unit coordinate system.
void weave(QPainter &p, int x, int y, int size) {
    QPainterPath path;
    path.moveTo(83, 21); path.lineTo(58.5, 7); path.quadTo(51.5, 3, 44.5, 7);
    path.lineTo(27, 17); path.quadTo(13, 25, 13, 41); path.lineTo(13, 73);
    path.lineTo(44.5, 91); path.lineTo(69, 77); path.quadTo(83, 69, 83, 53);
    path.lineTo(83, 37); path.lineTo(55, 53);
    path.moveTo(27, 81); path.lineTo(27, 53); path.quadTo(27, 37, 41, 29); path.lineTo(69, 13);
    path.moveTo(83, 21); path.lineTo(48, 41); path.quadTo(41, 45, 41, 53);
    path.lineTo(41, 73); path.lineTo(62, 61); path.quadTo(69, 57, 69, 49); path.lineTo(69, 45);
    p.save();
    p.translate(x, y);
    p.scale(size / 96., size / 96.);
    p.strokePath(path, QPen(mint, 5.5, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    p.restore();
}

void folder(QPainter &p, int x, int y, QColor color) {
    p.save();
    p.translate(x, y);
    p.setPen(QPen(color, 1.4, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    p.setBrush(Qt::NoBrush);
    p.drawPolygon(QPolygon{{0, 1}, {6, 1}, {9, 4}, {16, 4}, {16, 14}, {0, 14}});
    p.drawLine(0, 7, 16, 7);
    p.restore();
}

void sidebar(QPainter &p, int phase) {
    p.fillRect(0, 0, 199, 900, QColor("#101211"));
    p.fillRect(199, 0, 1, 900, edge);
    p.setFont(type(11, QFont::Normal, true));
    constexpr char glyphs[] = "01{}:78+=/<>93";
    for (int i = 0; i < 14; ++i) {
        const int head = (phase * (2 + i % 3) + 173 * i) % 1090;
        for (int j = 0; j < 14; ++j) {
            const int y = head - 14 * j;
            if (y < 12 || y > 900) continue;
            p.setPen(QColor(60, 228, 135, (y < 540 ? 2 : 4) * (14 - j)));
            p.drawText(5 + 14 * i, y, QChar(glyphs[(i * 9 + j * 3 + phase / 6) % 14]));
        }
    }
    weave(p, 15, 14, 32);
    label(p, {56, 0, 130, 60}, "Gentrix", ink, 21, QFont::DemiBold);
    label(p, {18, 75, 140, 22}, "S P A C E S", muted, 11, QFont::Bold);
    auto machine = [&](int y, const char *name, int bottom) {
        p.setPen(QPen(muted, 1.5, Qt::SolidLine, Qt::RoundCap));
        p.setBrush(Qt::NoBrush);
        p.drawRoundedRect(20, y - 7, 15, 11, 2, 2);
        p.drawLine(18, y + 7, 37, y + 7);
        p.drawPolyline(QPolygon{{164, y - 2}, {169, y + 3}, {174, y - 2}});
        label(p, {47, y - 16, 110, 32}, name, ink, 14, QFont::DemiBold);
        p.fillRect(27, y + 15, 1, bottom - y - 15, edge);
        for (int row = y + 37; row <= bottom; row += 37)
            p.fillRect(27, row, 13, 1, edge);
    };
    machine(119, "Laptop", 193);
    card(p, {39, 139, 150, 34}, wash, selected, 7);
    folder(p, 50, 148, mint);
    label(p, {77, 139, 110, 34}, "Ridgeline", mint, 14, QFont::DemiBold);
    folder(p, 50, 185, muted);
    label(p, {77, 176, 110, 34}, "Notes", muted);
    machine(235, "Studio", 272);
    folder(p, 50, 264, muted);
    label(p, {77, 255, 110, 34}, "Gentrix", muted);
    p.fillRect(16, 309, 167, 1, edge);
    label(p, {18, 327, 140, 22}, "A G E N T S", muted, 11, QFont::Bold);
    weave(p, 16, 362, 22);
    label(p, {47, 357, 120, 30}, "Gents", ink, 14, QFont::DemiBold);
    p.fillRect(27, 389, 1, 87, edge);
    auto agent = [&](int y, const char *name, const char *state, QColor color) {
        p.fillRect(27, y, 22, 1, edge);
        dot(p, 52, y, 4, color);
        label(p, {66, y - 13, 110, 24}, name, ink);
        label(p, {66, y + 9, 130, 22}, state, color, 12);
    };
    agent(416, "Codex", "Working", mint);
    agent(475, "Pi", "Needs attention", amber);
    card(p, {16, 851, 34, 25}, panel, edge, 5);
    label(p, {16, 851, 34, 25}, "F8", ink, 12, QFont::DemiBold, Qt::AlignCenter);
    label(p, {61, 851, 130, 25}, "Park / restore", muted, 13);
}

struct Frame {
    int n = 1;
    QPoint cursor;
    int dock = 0, parking = 0;
    bool motion = false;
    QRect trail() const { return motion ? QRect(cursor - QPoint(68, 7), QSize(76, 15)) : QRect(); }
};

void tabs(QPainter &p, const Frame &f) {
    const bool parked = f.parking == 1000;
    if (!parked) {
        card(p, {212, 59, 218, 58}, wash, selected, 10);
        for (int side : {0, 1}) {
            const bool hot = f.dock == (side ? 1 : -1);
            const QColor tile = hot ? mint : f.dock ? panel : QColor("#266445");
            for (int row : {0, 1}) {
                const int x = 225 + side * 31, y = 71 + row * 18;
                card(p, {x, y, 28, 15}, tile, hot ? ink : selected, 3);
                p.fillRect(x + 4, y + 4, row ? 19 : 11, 2, hot ? paper : muted);
                p.fillRect(x + 4, y + 9, row ? 10 : 17, 1, hot ? paper : muted);
            }
        }
        label(p, {298, 64, 114, 26}, "Design", mint, 15, QFont::DemiBold);
        label(p, {298, 88, 114, 20}, "4 panes", muted, 12);
    }
    const int review = parked ? 212 : 439;
    card(p, {review, 59, 158, 58}, panel, edge, 10);
    card(p, {review + 14, 73, 19, 30}, edge, muted, 3);
    card(p, {review + 36, 73, 19, 30}, edge, muted, 3);
    label(p, {review + 68, 59, 86, 58}, "Review", muted);
    card(p, {1143, 68, 134, 40}, f.parking ? wash : panel, f.parking ? selected : edge);
    p.setPen(QPen(mint, 1.6, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    p.setBrush(Qt::NoBrush);
    p.drawPolyline(QPolygon{{1158, 90}, {1158, 95}, {1174, 95}, {1174, 90}});
    p.drawLine(1166, 80, 1166, 90);
    p.drawPolyline(QPolygon{{1162, 86}, {1166, 90}, {1170, 86}});
    label(p, {1184, 68, 65, 40}, "Parked", mint);
    label(p, {1244, 68, 23, 40}, parked ? "1" : "0", ink, 14, QFont::DemiBold, Qt::AlignCenter);
}

// Only this transparent sibling covers the native text widgets and guest surfaces.
class Effects final : public QWidget {
    const Frame &frame;
    void paintEvent(QPaintEvent *) override {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing);
        if (!frame.parking) {
            QRegion clip(rect());
            for (int side : {0, 1})
                clip -= QRect(620 + side * widthPx, 148, 16, 16);
            p.setClipRegion(clip);
            if (frame.dock) {
                const int x = frame.dock < 0 ? 212 : 772;
                p.setPen(QPen(mint, 2));
                p.setBrush(QColor(60, 228, 135, 39));
                p.drawRoundedRect(x + 1, 139, widthPx - 2, workspace.height() - 2, 9, 9);
                const QRect badge(x + 211, 482, 138, 44);
                card(p, badge, mint, ink, 10);
                label(p, badge, frame.dock < 0 ? "Dock left" : "Dock right", paper, 16, QFont::Bold, Qt::AlignCenter);
            }
        }
        if (frame.motion) {
            for (int i = 0; i < 7; ++i)
                dot(p, frame.cursor.x() - i * 11, frame.cursor.y(), 5 - i * 2 / 3,
                    QColor(60, 228, 135, 225 - i * 31));
        }
        p.fillRect(witness, QColor(60 + 12 * (frame.n % 16), 220, 100));
    }
public:
    Effects(QWidget *parent, const Frame &f) : QWidget(parent), frame(f) {
        setAttribute(Qt::WA_TransparentForMouseEvents);
    }
};

void report(const char *event, int side, const QString &text) {
    auto bytes = text.toUtf8();
    bytes.replace('\n', ' ').replace('\r', ' ');
    std::printf("%s %d %s\n", event, side, bytes.constData());
}

class Guest final : public QWidget {
    const int side;
    QImage frame;
    void paintEvent(QPaintEvent *) override {
        QPainter p(this);
        if (frame.isNull()) p.fillRect(rect(), panel);
        else p.drawImage(0, 0, frame);
    }
    void mousePressEvent(QMouseEvent *event) override {
        if (event->button() == Qt::LeftButton)
            std::printf("guest %d %d %d\n", side, event->pos().x(), event->pos().y());
    }
    void keyPressEvent(QKeyEvent *event) override {
        const auto text = event->text();
        if (event->modifiers() == Qt::NoModifier && text.size() == 1 && text[0] >= 'a' && text[0] <= 'z')
            std::printf("guestkey %d %c\n", side, text[0].toLatin1());
        else
            QWidget::keyPressEvent(event);
    }
public:
    Guest(QWidget *parent, int index) : QWidget(parent), side(index) {
        setGeometry(0, 298, widthPx, imageHeight);
        setAccessibleName(index ? "Gents" : "Browser");
        setFocusPolicy(Qt::ClickFocus);
        setAttribute(Qt::WA_OpaquePaintEvent);
        connect(qApp, &QApplication::focusChanged, this, [this](QWidget *old, QWidget *now) {
            if (old == this || now == this) parentWidget()->update(0, 264, widthPx, 34);
        });
    }
    void present(QImage &back) {
        frame.swap(back);
        update();
    }
};

class Pane final : public QWidget {
    const int side;
    QPlainTextEdit output{this};
    QString transcript, status;
    QColor marker = mint;
    void paintEvent(QPaintEvent *) override {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing);
        p.fillRect(rect(), paper);
        card(p, {2, 0, 556, 262}, panel, edge);
        p.fillRect(4, 34, 552, 1, edge);
        for (int x : {17, 21})
            for (int y : {13, 17, 21}) dot(p, x, y, 1, muted);
        p.setPen(QPen(mint, 1.7, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
        p.setBrush(Qt::NoBrush);
        p.drawPolyline(QPolygon{{35, 12}, {40, 17}, {35, 22}});
        p.drawLine(43, 22, 49, 22);
        label(p, {60, 0, 140, 34}, side ? "Build" : "Shell", ink, 14, QFont::DemiBold);
        p.fillRect(408, 10, 16, 16, marker);
        label(p, {433, 1, 115, 34}, status, mint, 12);
        const QColor tint = guest.hasFocus() ? mint : muted;
        if (side) {
            weave(p, 13, 271, 20);
        } else {
            p.setPen(QPen(tint, 1.4));
            p.setBrush(Qt::NoBrush);
            p.drawEllipse(QPoint(23, 281), 8, 8);
            p.drawEllipse(QPoint(23, 281), 4, 8);
            p.drawLine(15, 281, 31, 281);
        }
        label(p, {42, 264, 300, 34}, guest.accessibleName(), guest.hasFocus() ? mint : ink, 14, QFont::DemiBold);
    }
public:
    QLineEdit entry{this};
    Guest guest;
    Pane(QWidget *parent, int index) : QWidget(parent), side(index), guest(this, index) {
        setGeometry(index * widthPx, 0, widthPx, workspace.height());
        setAttribute(Qt::WA_OpaquePaintEvent);
        const QString name = side ? "Build" : "Shell";
        output.setGeometry(16, 37, 528, 177);
        output.setAccessibleName(name + " output");
        output.setReadOnly(true);
        output.setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
        output.setFocusPolicy(Qt::ClickFocus);
        output.setFrameStyle(QFrame::NoFrame);
        output.setLineWrapMode(QPlainTextEdit::NoWrap);
        output.setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        output.setVerticalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        output.document()->setDocumentMargin(0);
        output.setFont(type(12, QFont::Normal, true));
        auto palette = output.palette();
        palette.setColor(QPalette::Base, panel);
        palette.setColor(QPalette::Text, ink);
        palette.setColor(QPalette::Highlight, mint);
        palette.setColor(QPalette::HighlightedText, paper);
        output.setPalette(palette);
        entry.setGeometry(12, 219, 536, 36);
        entry.setAccessibleName(name + " input");
        entry.setPlaceholderText("Enter a command");
        entry.setTextMargins(10, 0, 10, 0);
        entry.setFont(type(14, QFont::Normal, true));
        entry.setStyleSheet(R"(
            QLineEdit { background: #0b0b0b; color: #f3f5f4; border: 1px solid #363a38;
                        border-radius: 6px; selection-background-color: #3ce487;
                        selection-color: #0b0b0b; placeholder-text-color: #909592; }
            QLineEdit:focus { border-color: #3ce487; }
        )");
        connect(&entry, &QLineEdit::textEdited, this, [this](const QString &value) {
            report("edit", side, value);
        });
        connect(&entry, &QLineEdit::returnPressed, this, [this] {
            report("send", side, entry.text());
            entry.clear();
        });
    }
    void view(QColor color, const QString &state, const QString &text) {
        marker = color;
        status = state;
        update(408, 1, 140, 34);
        if (transcript != text) {
            transcript = text;
            output.setPlainText(text);
        }
    }
};

class Handle final : public QWidget {
    bool held = false;
    void reportPoint(const char *kind, QMouseEvent *event) {
        const auto point = mapTo(window(), event->pos());
        std::printf("%s %d %d\n", kind, point.x(), point.y());
    }
    void mousePressEvent(QMouseEvent *event) override {
        if (event->button() == Qt::LeftButton) {
            held = true;
            reportPoint("grab", event);
        }
    }
    void mouseMoveEvent(QMouseEvent *event) override {
        if (held && event->buttons().testFlag(Qt::LeftButton)) reportPoint("drag", event);
    }
    void mouseReleaseEvent(QMouseEvent *event) override {
        if (event->button() == Qt::LeftButton && held) {
            held = false;
            reportPoint("drop", event);
        }
    }
public:
    void cancel() { held = false; }
    explicit Handle(QWidget *parent) : QWidget(parent) {
        setGeometry(0, 0, widthPx, 36);
        setCursor(Qt::OpenHandCursor);
        setFocusPolicy(Qt::ClickFocus);
        setAccessibleName("Move Shell");
    }
};

class Desk final : public QWidget {
    Frame frame;
    int phase = 0;
    QWidget body{this};
    Pane panes[2]{{&body, 0}, {&body, 1}};
    Handle handle{&panes[0]};
    Effects effects{this, frame};
    QPixmap snapshot;
    QLineEdit *resume = nullptr;
    QSocketNotifier source{STDIN_FILENO, QSocketNotifier::Read};
    QByteArray pending;
    int side = 0, lines = 0;
    qsizetype scan = 0, remaining = 0;
    QColor color;
    QString state;
    QImage back;

    // Dispatch before a focused native control can consume Escape, even with the body hidden.
    bool eventFilter(QObject *target, QEvent *event) override {
        if (event->type() == QEvent::KeyPress) {
            const auto *key = static_cast<QKeyEvent *>(event);
            if (key->key() == Qt::Key_F8 || key->key() == Qt::Key_Escape) {
                if (!key->isAutoRepeat()) {
                    handle.cancel();
                    std::puts(key->key() == Qt::Key_F8 ? "park" : "cancel");
                }
                return true;
            }
        }
        return QWidget::eventFilter(target, event);
    }

    void animate(Frame next) {
        if (!frame.parking && next.parking) {
            // Capture once, not per sample. The original controls retain their drafts and selection.
            snapshot = body.grab();
            for (auto &pane : panes)
                if (pane.entry.hasFocus()) resume = &pane.entry;
            setFocus();
            body.hide();
        } else if (frame.parking && !next.parking) {
            body.show();
            if (resume) resume->setFocus();
            resume = nullptr;
            snapshot = {};
        }
        if (next.motion && next.n != phase) {
            phase = next.n;
            update(0, 0, 200, 900);
        }
        QRegion dirty = QRegion(witness) + frame.trail() + next.trail();
        if (frame.parking != next.parking)
            dirty += QRect(200, 52, 1144, 832);
        else if (frame.dock != next.dock) {
            // Invalidate the overlay itself: opaque children clip repaints of the desk.
            dirty += workspace;
            dirty += QRect(212, 59, 218, 58);
        }
        effects.update(dirty);
        frame = next;
    }

    void paintEvent(QPaintEvent *event) override {
        QPainter p(this);
        p.fillRect(rect(), paper);
        p.setRenderHint(QPainter::Antialiasing);
        if (event->rect().left() < 200) sidebar(p, phase);
        if (event->rect().right() < 200) return;
        if (event->rect().top() < 52) {
            label(p, {220, 0, 70, 52}, "Laptop", muted, 16);
            label(p, {290, 0, 16, 52}, "/", muted, 15);
            label(p, {310, 0, 250, 52}, "Ridgeline", ink, 17, QFont::DemiBold);
            folder(p, 1112, 18, muted);
            label(p, {1137, 0, 64, 52}, "Files", ink);
            p.setBrush(Qt::NoBrush);
            p.setPen(QPen(muted, 1.6));
            p.drawEllipse(QPoint(1203, 31), 2, 2);
            p.drawEllipse(QPoint(1214, 20), 2, 2);
            p.drawLine(1203, 18, 1203, 29);
            p.drawPolyline(QPolygon{{1203, 28}, {1210, 26}, {1213, 22}});
            label(p, {1224, 0, 82, 52}, "Changes", ink);
        }
        if (event->rect().intersects(QRect(200, 52, 1144, 74))) tabs(p, frame);
        if (frame.parking == 1000) {
            weave(p, 750, 434, 44);
            label(p, {212, 489, 1120, 35}, "Tab parked", ink, 21, QFont::DemiBold, Qt::AlignCenter);
            label(p, {212, 529, 1120, 24}, "Press F8 to restore Design", muted, 14, QFont::Medium, Qt::AlignCenter);
        } else if (frame.parking) {
            const double t = frame.parking / 1000.;
            const double u = t * t;
            const double scale = 1. - .96 * u;
            const QPointF center = workspace.toRectF().center() * (1. - u) + destination.toPointF() * u;
            p.translate(center);
            p.scale(scale, scale);
            p.setRenderHint(QPainter::SmoothPixmapTransform);
            p.setOpacity(1. - u * u);
            p.drawPixmap(-workspace.width() / 2, -workspace.height() / 2, snapshot);
        }
    }

    // As in surface/qt: text messages may be split or coalesced, and an image header
    // may share a read with its binary prefix. Read the rest directly into the back buffer.
    static QByteArrayView word(QByteArrayView &line) {
        const auto space = line.indexOf(' ');
        if (space < 0) return std::exchange(line, {});
        auto field = line.first(space);
        line.slice(space + 1);
        return field;
    }
    void parse() {
        while (true) {
            const auto end = pending.indexOf('\n', scan);
            if (end < 0) {
                scan = pending.size();
                return;
            }
            auto line = QByteArrayView(pending).first(end);
            if (lines) {
                if (--lines) {
                    scan = end + 1;
                    continue;
                }
                panes[side].view(color, state, QString::fromUtf8(line));
            } else {
                const auto command = word(line);
                if (command == "frame") {
                    const int n = word(line).toInt(), x = word(line).toInt(), y = word(line).toInt();
                    animate({n, {x, y}, word(line).toInt(), word(line).toInt(), word(line).toInt() != 0});
                } else {
                    side = word(line).toInt();
                    if (side < 0 || side > 1) return QCoreApplication::exit(1);
                    if (command == "view") {
                        const int r = word(line).toInt(), g = word(line).toInt(), b = word(line).toInt();
                        color = QColor(r, g, b);
                        state = QString::fromUtf8(line);
                        lines = 10;
                    } else if (command == "image") {
                        if (back.isNull()) back = QImage(widthPx, imageHeight, QImage::Format_RGBX8888);
                        const auto prefix = pending.size() - end - 1;
                        std::memcpy(back.bits(), pending.constData() + end + 1, prefix);
                        remaining = back.sizeInBytes() - prefix;
                        pending.clear();
                        scan = 0;
                        return;
                    } else return QCoreApplication::exit(1);
                }
            }
            pending.remove(0, end + 1);
            scan = 0;
        }
    }
    void receive() {
        char buf[4096];
        const auto n = remaining ? ::read(STDIN_FILENO, back.bits() + back.sizeInBytes() - remaining, remaining)
                                 : ::read(STDIN_FILENO, buf, sizeof(buf));
        if (n < 0 && (errno == EINTR || errno == EAGAIN)) return;
        if (n <= 0) return QCoreApplication::exit(n < 0);
        if (remaining) {
            remaining -= n;
            if (!remaining) panes[side].guest.present(back);
        } else {
            pending.append(buf, n);
            parse();
        }
    }
public:
    Desk() : QWidget(nullptr, Qt::FramelessWindowHint) {
        setWindowTitle("Gentrix · Qt 6 Widgets");
        setFixedSize(1344, 900);
        move(0, 0);
        setFocusPolicy(Qt::ClickFocus);
        body.setGeometry(workspace);
        effects.setGeometry(rect());
        panes[0].entry.setFocus();
        qApp->installEventFilter(this);
        connect(&source, &QSocketNotifier::activated, this, &Desk::receive);
    }
};
} // namespace

int main(int argc, char **argv) {
    std::setvbuf(stdout, nullptr, _IOLBF, 0);
    QApplication app(argc, argv);
    QApplication::setCursorFlashTime(0);
    Desk desk;
    desk.show();
    return app.exec();
}
