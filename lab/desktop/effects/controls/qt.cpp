#include <QApplication>
#include <QLabel>
#include <QLineEdit>
#include <QPainter>
#include <QVariantAnimation>
#include <cstdio>

namespace {
class Source final : public QWidget {
    QLineEdit message{this};
    QVariantAnimation slide;
    const bool reduced = qgetenv("GENTRIX_REDUCE") == "1";
    bool filled = false;
    qreal x = 110;
    const QRect strip{90, 290, 660, 46};

    QLabel *label(const QString &text, QRect rect, int size, QColor color, bool bold) {
        auto *item = new QLabel(text, this);
        item->setGeometry(rect);
        item->setAlignment(Qt::AlignLeft | Qt::AlignVCenter);
        item->setTextInteractionFlags(Qt::NoTextInteraction);
        QFont font("DejaVu Sans");
        font.setPixelSize(size);
        font.setBold(bold);
        item->setFont(font);
        auto palette = item->palette();
        palette.setColor(QPalette::WindowText, color);
        item->setPalette(palette);
        return item;
    }

    void edit(const QString &text) {
        const auto utf8 = text.toUtf8();
        std::fputs("EDIT:", stdout);
        std::fwrite(utf8.constData(), 1, utf8.size(), stdout);
        std::putchar('\n');
        std::fflush(stdout);

        if (filled == !text.isEmpty()) return;
        filled = !text.isEmpty();
        const qreal goal = filled ? 730 : 110;
        if (reduced) {
            x = goal;
            update(strip);
        } else {
            slide.stop();
            slide.setStartValue(x);
            slide.setEndValue(goal);
            slide.start();
        }
    }

    void paintEvent(QPaintEvent *) override {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing);
        p.fillRect(rect(), QColor("#070d10"));
        const QRectF panel(48.5, 48.5, 743, 323);
        p.setPen(Qt::NoPen);
        p.setBrush(QColor(0, 0, 0, 8));
        for (int i = 24; i > 0; i -= 2)
            p.drawRoundedRect(panel.translated(0, 9).adjusted(-i, -i, i, i), 24 + i, 24 + i);
        QLinearGradient surface(panel.topLeft(), panel.bottomRight());
        surface.setColorAt(0, QColor("#142725"));
        surface.setColorAt(1, QColor("#0c151a"));
        p.setBrush(surface);
        p.setPen(QColor("#294940"));
        p.drawRoundedRect(panel, 24, 24);
        p.setBrush(QColor("#14352b"));
        p.drawRoundedRect(QRectF(650.5, 80.5, 99, 31), 15.5, 15.5);
        p.setPen(Qt::NoPen);
        p.setBrush(QColor("#41e58c"));
        p.drawEllipse(QPointF(670, 96), 4, 4);
        p.fillRect(90, 132, 660, 1, QColor("#243839"));

        p.setClipRect(strip);
        p.setBrush(QColor("#2a4143"));
        p.drawRoundedRect(QRectF(110, 310, 620, 4), 2, 2);
        QLinearGradient trail(x - 84, 0, x, 0);
        trail.setColorAt(0, QColor(65, 229, 140, 0));
        trail.setColorAt(1, QColor(65, 229, 140, 148));
        p.fillRect(QRectF(x - 84, 310, 84, 4), trail);
        const QPointF center(x, 312);
        QRadialGradient glow(center, 21);
        glow.setColorAt(0, QColor(65, 229, 140, 155));
        glow.setColorAt(1, QColor(65, 229, 140, 0));
        p.setBrush(glow);
        p.drawEllipse(center, 21, 21);
        p.setBrush(QColor("#41e58c"));
        p.drawEllipse(center, 9, 9);
    }

public:
    Source() {
        setWindowFlag(Qt::FramelessWindowHint);
        setWindowTitle("Gentrix / Qt 6 Widgets");
        setFixedSize(840, 420);
        move(0, 0);
        label("Gentrix", {90, 79, 113, 34}, 26, "#ecf8f3", true);
        label("/  Qt 6 Widgets", {214, 79, 360, 34}, 16, "#9ab4ae", false);
        label("Ready", {683, 80, 64, 32}, 14, "#91efbe", true);
        label("Message", {90, 153, 660, 24}, 16, "#d7e9e4", true)->setBuddy(&message);
        message.setAccessibleName("Message");
        message.setGeometry(90, 190, 660, 58);
        message.setStyleSheet(R"(
            QLineEdit { color: #ecf8f3; font: 21px "DejaVu Sans"; background: #081316;
                border: 2px solid #34534f; border-radius: 13px; padding: 0 15px;
                selection-color: #07130e; selection-background-color: #76e7ad; }
            QLineEdit:focus { border-color: #41e58c; }
        )");
        slide.setDuration(450);
        slide.setEasingCurve(QEasingCurve::OutCubic);
        connect(&slide, &QVariantAnimation::valueChanged, this, [this](const QVariant &value) {
            x = value.toReal();
            update(strip);
        });
        connect(&message, &QLineEdit::textChanged, this, &Source::edit);
    }
};
} // namespace

int main(int argc, char **argv) {
    QApplication app(argc, argv);
    Source window;
    window.show();
    return app.exec();
}
