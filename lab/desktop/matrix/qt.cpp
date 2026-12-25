#include <QApplication>
#include <QKeyEvent>
#include <QLabel>
#include <QMouseEvent>
#include <QPainter>
#ifdef Q_OS_WIN
#include <QTimer>
#include <qt_windows.h>
#else
#include <QSocketNotifier>
#include <unistd.h>
#endif
#include <QVBoxLayout>
#include <algorithm>
#include <array>
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <utility>

namespace {
constexpr int width = 1120, height = 448;
constexpr auto mint = "#67efae", body = "#dcebe3", muted = "#97b5a6";

void background(QWidget *widget, QColor color) {
    auto palette = widget->palette();
    palette.setColor(QPalette::Window, color);
    widget->setPalette(palette);
    widget->setAutoFillBackground(true);
}

QLabel *label(QWidget *parent, QString text, int size, QColor color = body,
              bool bold = false, bool mono = false) {
    auto *item = new QLabel(parent);
    item->setTextFormat(Qt::PlainText);
    item->setTextInteractionFlags(Qt::NoTextInteraction);
    item->setText(text);
    QFont font(mono ? "DejaVu Sans Mono" : "DejaVu Sans");
    font.setPixelSize(size);
    font.setBold(bold);
    item->setFont(font);
    auto palette = item->palette();
    palette.setColor(QPalette::WindowText, color);
    item->setPalette(palette);
    return item;
}

class Pane final : public QWidget {
    const QColor base;
    QImage pixels;
    QLabel *title;
    std::array<QLabel *, 10> rows;

    void paintEvent(QPaintEvent *) override {
        QPainter painter(this);
        if (!pixels.isNull()) {
            painter.drawImage(0, 0, pixels);
        } else {
            painter.fillRect(rect(), base);
            painter.fillRect(0, 0, this->width(), 3, QColor("#358d64"));
        }
    }

public:
    Pane(QWidget *parent, QColor color) : QWidget(parent), base(color) {
        setAttribute(Qt::WA_OpaquePaintEvent);
        auto *layout = new QVBoxLayout(this);
        layout->setSizeConstraint(QLayout::SetNoConstraint);
        layout->setContentsMargins(16, 12, 16, 16);
        layout->setSpacing(0);
        title = label(this, {}, 17, mint, true);
        title->setFixedHeight(40);
        layout->addWidget(title);
        for (int i = 0; i < 10; ++i) {
            const bool accent = i == 0 || i == 5;
            rows[i] = label(this, {}, 15, accent ? mint : body, accent);
            rows[i]->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Expanding);
            layout->addWidget(rows[i]);
        }
        title->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Fixed);
    }

    void present(const QStringList &frame, int start, QImage image) {
        setAccessibleName(frame[start]);
        const bool structured = image.isNull();
        if (structured != pixels.isNull()) {
            // Hidden QLabel descendants can still be enumerated over AT-SPI.
            if (!structured) title->clear();
            title->setVisible(structured);
            for (auto *row : rows) {
                if (!structured) row->clear();
                row->setVisible(structured);
            }
        }
        pixels = std::move(image);
        if (structured) {
            title->setText(frame[start]);
            for (int i = 0; i < 10; ++i) rows[i]->setText(frame[start + 1 + i]);
        }
        update();
    }
};

void send(const char *key) {
    std::puts(key);
    std::fflush(stdout);
}

class Workspace final : public QWidget {
    std::array<QLabel *, 4> agents;
    QLabel *title, *status, *terminal;
    std::array<QLabel *, 14> rows;
    QWidget pulse{this};
    Pane left{this, "#101916"}, right{this, "#0c1512"};
    QWidget divider{this};

    // Handle Tab before QWidget can use it for focus traversal.
    bool event(QEvent *event) override {
        if (event->type() != QEvent::KeyPress) return QWidget::event(event);
        const int key = static_cast<QKeyEvent *>(event)->key();
        if ((key >= Qt::Key_A && key <= Qt::Key_Z) || (key >= Qt::Key_1 && key <= Qt::Key_4)) {
            const char token[] = {char(key >= Qt::Key_A ? 'a' + key - Qt::Key_A : key), 0};
            send(token);
            return true;
        }
        switch (key) {
        case Qt::Key_Tab: case Qt::Key_Backtab: send("tab"); break;
        case Qt::Key_Left: send("left"); break;
        case Qt::Key_Right: send("right"); break;
        case Qt::Key_Up: send("up"); break;
        case Qt::Key_Down: send("down"); break;
        case Qt::Key_F8: send("f8"); break;
        case Qt::Key_F9: send("f9"); break;
        case Qt::Key_Backspace: send("backspace"); break;
        case Qt::Key_Return: case Qt::Key_Enter: send("enter"); break;
        case Qt::Key_Space: send("space"); break;
        default: return QWidget::event(event);
        }
        return true;
    }

    void mousePressEvent(QMouseEvent *event) override {
        auto pos = event->position().toPoint();
        std::printf("click %d %d\n", pos.x(), pos.y());
        std::fflush(stdout);
    }

public:
    Workspace() {
        setWindowFlags(Qt::Window | Qt::FramelessWindowHint);
        setWindowTitle("Gentrix · Workspace");
        setFixedSize(1344, 900);
        move(0, 0);
        setFocusPolicy(Qt::StrongFocus);
        background(this, "#080e0c");

        auto *rail = new QWidget(this);
        rail->setAccessibleName("Spaces and agents");
        rail->setGeometry(0, 0, 224, 900);
        background(rail, "#0c1512");
        label(rail, "Gentrix", 22, mint, true)->setGeometry(20, 0, 184, 60);
        label(rail, "SPACES", 12, muted, true)->setGeometry(20, 80, 184, 28);
        label(rail, "Laptop", 15)->setGeometry(20, 108, 184, 36);
        auto *space = label(rail, "Ridgeline", 15, mint, true);
        space->setGeometry(12, 144, 200, 36);
        space->setIndent(24);
        space->setAccessibleDescription("Current space");
        background(space, "#173627");
        label(rail, "AGENTS", 12, muted, true)->setGeometry(20, 212, 184, 28);
        for (int i = 0; i < 4; ++i) {
            agents[i] = label(rail, {}, 14);
            agents[i]->setGeometry(20, 240 + i * 40, 196, 40);
        }
        label(rail, "Enter   View", 13, muted)->setGeometry(20, 852, 184, 48);

        auto *header = new QWidget(this);
        header->setAccessibleName("Workspace");
        header->setGeometry(224, 0, 1120, 60);
        background(header, "#101b17");
        title = label(header, {}, 17, body, true);
        title->setGeometry(16, 0, 540, 60);
        status = label(header, {}, 14, mint);
        status->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
        status->setGeometry(564, 0, 496, 60);
        pulse.setGeometry(1304, 16, 24, 24);
        pulse.raise();
        background(&divider, "#315243");

        terminal = label(this, {}, 16, mint, true);
        terminal->setGeometry(240, 508, 1088, 44);
        for (int i = 0; i < 14; ++i) {
            rows[i] = label(this, {}, 14, body, false, true);
            rows[i]->setGeometry(240, 552 + i * 21, 1088, 21);
        }
        auto *hint = label(this, "1/2  Session    3/4  Vim / Codex    Enter  View    ← →  Resize    F8  Park", 13, muted);
        hint->setGeometry(240, 852, 1088, 48);
    }

    void present(const QStringList &frame, int split, std::array<QImage, 2> &images) {
        for (int i = 0; i < 4; ++i) agents[i]->setText(frame[4 + i]);
        title->setText(frame[2]);
        status->setText(frame[3]);
        left.setGeometry(224, 60, split, 448);
        right.setGeometry(224 + split, 60, 1120 - split, 448);
        divider.setGeometry(224 + split, 60, 1, 448);
        left.present(frame, 8, std::move(images[0]));
        right.present(frame, 19, std::move(images[1]));
        terminal->setText(frame[30]);
        for (int i = 0; i < 14; ++i) rows[i]->setText(frame[31 + i]);
        background(&pulse, frame[0] == "1" ? "#41e58c" : "#76b7ff");
    }
};

// A notification may contain a header fragment, pixels, or several frames.
// Keep partially received images separate from the ones currently on screen.
class Reader {
    QByteArray header;
    QStringList frame;
    std::array<QImage, 2> images;
    int split = 0, pane = 2;
    qsizetype copied = 0;

public:
    void receive(Workspace &window) {
        // After a partial image, read directly into its remaining storage.
        char chunk[65536];
        auto *target = chunk;
        size_t capacity = sizeof chunk;
        if (pane < 2) {
            target = reinterpret_cast<char *>(images[pane].bits()) + copied;
            capacity = images[pane].sizeInBytes() - copied;
        }
#ifdef Q_OS_WIN
        // Bypass CRT text translation; pixels may contain CR/LF or Ctrl-Z.
        DWORD size;
        if (!ReadFile(GetStdHandle(STD_INPUT_HANDLE), target, DWORD(capacity), &size, nullptr))
            return QApplication::exit(GetLastError() == ERROR_BROKEN_PIPE ? 0 : 1);
        if (!size) return QApplication::exit(0);
#else
        const auto size = ::read(STDIN_FILENO, target, capacity);
        if (size < 0 && (errno == EINTR || errno == EAGAIN)) return;
        if (size <= 0) return QApplication::exit(size < 0 ? 1 : 0);
#endif
        QByteArrayView data(target, size);
        while (!data.empty()) {
            if (pane == 2) {
                auto newline = data.indexOf('\n');
                if (newline < 0) {
                    header.append(data);
                    return;
                }
                header.append(data.first(newline));
                data = data.sliced(newline + 1);
                frame = QString::fromUtf8(header).split('\t');
                header.resize(0);
                if (frame.size() != 46) return QApplication::exit(1);
                split = frame[1].toInt();
                bool ok;
                const int flags = frame[45].toInt(&ok);
                if (split < 432 || split > 688 || !ok || (flags & ~3)) return QApplication::exit(1);
                if (flags & 1) images[0] = QImage(split, height, QImage::Format_RGBA8888);
                if (flags & 2) images[1] = QImage(width - split, height, QImage::Format_RGBA8888);
                pane = 0;
            }
            for (; pane < 2; ++pane) {
                auto &image = images[pane];
                if (image.isNull()) continue;
                const auto count = std::min(data.size(), image.sizeInBytes() - copied);
                if (target == chunk) std::memcpy(image.bits() + copied, data.data(), count);
                copied += count;
                data = data.sliced(count);
                if (copied < image.sizeInBytes()) return;
                copied = 0;
            }
            window.present(frame, split, images);
        }
    }
};
} // namespace

int main(int argc, char **argv) {
    QApplication app(argc, argv);
    Workspace window;
    Reader reader;
#ifdef Q_OS_WIN
    // An inherited pipe isn't a Winsock socket. Only this thread reads it;
    // drain one available chunk per turn, yielding between chunks to paint.
    QTimer input;
    input.setSingleShot(true);
    QObject::connect(&input, &QTimer::timeout, [&] {
        DWORD available;
        if (!PeekNamedPipe(GetStdHandle(STD_INPUT_HANDLE), nullptr, 0, nullptr, &available, nullptr))
            return QApplication::exit(GetLastError() == ERROR_BROKEN_PIPE ? 0 : 1);
        if (available) reader.receive(window);
        input.start(available ? 0 : 8);
    });
    input.start(0);
#else
    QSocketNotifier input(STDIN_FILENO, QSocketNotifier::Read);
    QObject::connect(&input, &QSocketNotifier::activated, [&] { reader.receive(window); });
#endif
    window.show();
    return app.exec();
}
