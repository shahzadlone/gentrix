#include <QApplication>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QMouseEvent>
#include <QPainter>
#include <QPlainTextEdit>
#include <QSocketNotifier>
#include <QTextDocument>
#include <cerrno>
#include <cstdio>
#include <cstring>
#ifdef Q_OS_WIN
#include <QTimer>
#include <qt_windows.h>
#else
#include <unistd.h>
#endif
#include <utility>

namespace {
constexpr int paneWidth = 560, imageHeight = 448;
const QColor paper("#0b0b0b"), panel("#141414"), ink("#f2f4f3"), muted("#a4aba8"), mint("#3ce487");

QFont type(int pixels, QFont::Weight weight = QFont::Normal, bool mono = false) {
    QFont font(mono ? "Noto Sans Mono" : "Noto Sans");
    font.setPixelSize(pixels);
    font.setWeight(weight);
    return font;
}

QLabel *label(QWidget *parent, QRect area, const QString &text, QFont font, QColor color,
              Qt::Alignment alignment = Qt::AlignLeft) {
    auto *line = new QLabel(parent);
    line->setTextFormat(Qt::PlainText);
    line->setText(text);
    line->setGeometry(area);
    line->setAlignment(alignment | Qt::AlignVCenter);
    line->setFont(font);
    auto palette = line->palette();
    palette.setColor(QPalette::WindowText, color);
    line->setPalette(palette);
    return line;
}

void report(const char *event, int side, const QString &text) {
    auto bytes = text.toUtf8();
    bytes.replace('\n', ' ').replace('\r', ' ');
    std::printf("%s %d %s\n", event, side, bytes.constData());
}

class Entry final : public QLineEdit {
    const int side;
    QLabel *prompt;
    bool finding = false;
    QString draft;
    int caret = 0, anchor = 0;

    void mode(bool find) {
        finding = find;
        prompt->setText(find ? "Find" : "›");
        setTextMargins(find ? 56 : 30, 0, 10, 0);
        setPlaceholderText(find ? "Search history" : "Enter a command");
        setAccessibleName(QString(side ? "Build" : "Shell") + (find ? " find" : " input"));
    }

    void keyPressEvent(QKeyEvent *event) override {
        if (event->matches(QKeySequence::Find)) {
            if (!finding) {
                draft = text();
                caret = cursorPosition();
                anchor = !hasSelectedText() ? caret :
                         selectionStart() == caret ? selectionEnd() : selectionStart();
                mode(true);
                clear();
            } else {
                selectAll();
            }
        } else if (finding && event->key() == Qt::Key_Escape) {
            mode(false);
            setText(draft);
            setSelection(anchor, caret - anchor);
            draft.clear();
        } else if (event->key() == Qt::Key_PageUp || event->key() == Qt::Key_PageDown) {
            std::printf("page %d %d\n", side, event->key() == Qt::Key_PageUp ? -1 : 1);
        } else {
            QLineEdit::keyPressEvent(event);
        }
    }

public:
    Entry(QWidget *parent, int index) : QLineEdit(parent), side(index) {
        setGeometry(12, 254, 532, 42);
        setFont(type(15, QFont::Normal, true));
        setStyleSheet(R"(
            QLineEdit { background: #0b0b0b; color: #f2f4f3; border: 1px solid #363a38;
                        border-radius: 6px; selection-background-color: #3ce487;
                        selection-color: #0b0b0b; placeholder-text-color: #909592; }
            QLineEdit:focus { border-color: #3ce487; }
        )");
        prompt = label(this, {14, 0, 40, 42}, {}, type(14, QFont::Bold), mint);
        prompt->setAttribute(Qt::WA_TransparentForMouseEvents);
        mode(false);
        connect(this, &QLineEdit::textEdited, this, [this](const QString &value) {
            if (!finding)
                report("edit", side, value);
        });
        connect(this, &QLineEdit::returnPressed, this, [this] {
            report(finding ? "find" : "send", side, text());
            if (!finding)
                clear();
        });
    }
};

class Guest final : public QWidget {
    const int side;
    QImage frame;

    void paintEvent(QPaintEvent *) override {
        QPainter p(this);
        if (frame.isNull())
            p.fillRect(rect(), panel);
        else
            p.drawImage(0, 0, frame);
    }
    void mousePressEvent(QMouseEvent *event) override {
        if (event->button() == Qt::LeftButton)
            std::printf("guest %d %d %d\n", side, event->pos().x(), event->pos().y());
    }
    void keyPressEvent(QKeyEvent *event) override {
        const auto text = event->text();
        if (event->modifiers() == Qt::NoModifier && text.size() == 1 &&
            text[0] >= 'a' && text[0] <= 'z')
            std::printf("guestkey %d %c\n", side, text[0].toLatin1());
        else
            QWidget::keyPressEvent(event);
    }

public:
    Guest(QWidget *parent, int index) : QWidget(parent), side(index) {
        setGeometry(0, 352, paneWidth, imageHeight);
        setFocusPolicy(Qt::ClickFocus);
        setAttribute(Qt::WA_OpaquePaintEvent);
    }
    void present(QImage &back) {
        frame.swap(back);
        update();
    }
};

class Pane final : public QWidget {
    QLabel *status, *title;
    QPlainTextEdit output{this};
    QString transcript;
    QColor marker = mint;

    void paintEvent(QPaintEvent *) override {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing);
        p.setPen(QColor("#292b2a"));
        p.setBrush(panel);
        p.drawRoundedRect(QRectF(2.5, 0.5, 554, 303), 8, 8);
        p.setRenderHint(QPainter::Antialiasing, false);
        p.fillRect(508, 10, 16, 16, marker);
        p.fillRect(16 + (marker.red() / 8) % 64 * 6, 29, 24, 5, marker);
    }

public:
    Entry entry;
    Guest guest;
    void setTitle(const QString &value) {
        title->setText(value);
        guest.setAccessibleName(value);
    }

    Pane(QWidget *parent, int side) : QWidget(parent), entry(this, side), guest(this, side) {
        setGeometry(112 + paneWidth * side, 56, paneWidth, 800);
        const QString name = side ? "Build" : "Shell";
        label(this, {16, 2, 96, 28}, name, type(15, QFont::DemiBold), ink);
        status = label(this, {112, 2, 382, 28}, {}, type(13, QFont::Medium), mint, Qt::AlignRight);
        title = label(this, {16, 304, 528, 48}, {}, type(15, QFont::DemiBold), ink);
        setTitle(side ? "Gents" : "Browser");
        connect(qApp, &QApplication::focusChanged, this, [this](QWidget *old, QWidget *now) {
            if (old == &guest || now == &guest) {
                auto colors = title->palette();
                colors.setColor(QPalette::WindowText, now == &guest ? mint : ink);
                title->setPalette(colors);
            }
        });
        output.setGeometry(16, 44, 528, 200);
        output.setAccessibleName(name + " output");
        output.setReadOnly(true);
        output.setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
        output.setFocusPolicy(Qt::ClickFocus);
        output.setFrameStyle(QFrame::NoFrame);
        output.setLineWrapMode(QPlainTextEdit::NoWrap);
        output.setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        output.setVerticalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        output.document()->setDocumentMargin(0);
        output.setFont(type(14, QFont::Normal, true));
        auto palette = output.palette();
        palette.setColor(QPalette::Base, panel);
        palette.setColor(QPalette::Text, ink);
        palette.setColor(QPalette::Highlight, mint);
        palette.setColor(QPalette::HighlightedText, paper);
        output.setPalette(palette);
    }

    void view(QColor color, const QString &state, const QString &text) {
        if (marker != color) {
            marker = color;
            update(16, 10, 508, 24);
        }
        status->setText(state);
        // A status/animation refresh must not discard a native selection.
        if (transcript != text) {
            transcript = text;
            output.setPlainText(text);
        }
    }
};

class Desk final : public QWidget {
    Pane panes[2]{{this, 0}, {this, 1}};
#ifdef Q_OS_WIN
    QTimer source;
#else
    QSocketNotifier source{STDIN_FILENO, QSocketNotifier::Read};
#endif
    QByteArray pending;
    int side = 0, lines = 0;
    qsizetype scan = 0, remaining = 0;
    QColor color;
    QString state;
    QImage back;

    static QByteArrayView word(QByteArrayView &line) {
        const auto space = line.indexOf(' ');
        if (space < 0)
            return std::exchange(line, {});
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
                side = word(line).toInt();
                if (side < 0 || side > 1)
                    return QCoreApplication::exit(1);
                if (command == "view") {
                    const int r = word(line).toInt(), g = word(line).toInt(), b = word(line).toInt();
                    color = QColor(r, g, b);
                    state = QString::fromUtf8(line);
                    lines = 10;
                } else if (command == "image") {
                    if (back.isNull())
                        back = QImage(paneWidth, imageHeight, QImage::Format_RGBX8888);
                    // The header read may include a prefix of the binary payload.
                    const auto prefix = pending.size() - end - 1;
                    std::memcpy(back.bits(), pending.constData() + end + 1, prefix);
                    remaining = back.sizeInBytes() - prefix;
                    pending.clear();
                    scan = 0;
                    return;
                } else if (command == "title") {
                    panes[side].setTitle(QString::fromUtf8(line));
                } else {
                    return QCoreApplication::exit(1);
                }
            }
            pending.remove(0, end + 1);
            scan = 0;
        }
    }

    void receive() {
        // One pipe read per event. Bulk pixels go straight into a reusable back buffer.
        char buf[4096];
#ifdef Q_OS_WIN
        const auto pipe = GetStdHandle(STD_INPUT_HANDLE);
        DWORD available, n;
        if (!PeekNamedPipe(pipe, nullptr, 0, nullptr, &available, nullptr))
            return QCoreApplication::exit(GetLastError() == ERROR_BROKEN_PIPE && !remaining && pending.isEmpty() ? 0 : 1);
        if (!available)
            return source.start(8);
        void *data = remaining ? static_cast<void *>(back.bits() + back.sizeInBytes() - remaining) : buf;
        if (!ReadFile(pipe, data, qMin(available, DWORD(remaining ? remaining : sizeof(buf))), &n, nullptr) || !n)
            return QCoreApplication::exit(1);
        source.start(0);
#else
        const auto n = remaining ? ::read(STDIN_FILENO, back.bits() + back.sizeInBytes() - remaining, remaining)
                                 : ::read(STDIN_FILENO, buf, sizeof(buf));
        if (n < 0 && (errno == EINTR || errno == EAGAIN))
            return;
        if (n <= 0)
            return QCoreApplication::exit(n < 0);
#endif
        if (remaining) {
            remaining -= n;
            if (!remaining)
                panes[side].guest.present(back);
        } else {
            pending.append(buf, n);
            parse();
        }
    }

    void mousePressEvent(QMouseEvent *) override {
        // Clicking non-focusable chrome also ends guest key routing.
        for (auto &pane : panes)
            if (pane.guest.hasFocus())
                pane.guest.clearFocus();
    }

    void paintEvent(QPaintEvent *) override {
        QPainter p(this);
        p.fillRect(rect(), paper);
        p.fillRect(112, 21, 7, 15, mint);
        p.fillRect(123, 15, 7, 21, mint);
    }

public:
    Desk() : QWidget(nullptr, Qt::FramelessWindowHint) {
        setWindowTitle("Gentrix · Qt 6 Widgets");
        setFixedSize(1344, 900);
        move(0, 0);
        label(this, {142, 0, 300, 54}, "Gentrix   /   Ridgeline", type(19, QFont::DemiBold), ink);
        label(this, {812, 0, 420, 54}, "Workspace     /     Qt 6 Widgets", type(14, QFont::Medium), muted, Qt::AlignRight);
        label(this, {112, 856, 1120, 44}, "Enter   Send       Ctrl+F   Find       Esc   Restore draft       PgUp / PgDn   History       Ctrl+C   Copy selection",
              type(13), muted);
        panes[0].entry.setFocus();
#ifdef Q_OS_WIN
        connect(&source, &QTimer::timeout, this, &Desk::receive);
        source.start(0);
#else
        connect(&source, &QSocketNotifier::activated, this, &Desk::receive);
#endif
    }
};
} // namespace

int main(int argc, char **argv) {
#ifdef Q_OS_WIN
    std::setvbuf(stdout, nullptr, _IONBF, 0);
#else
    std::setvbuf(stdout, nullptr, _IOLBF, 0);
#endif
    QApplication app(argc, argv);
    Desk desk;
    desk.show();
    return app.exec();
}
