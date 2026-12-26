#include <QApplication>
#include <QFrame>
#include <QLabel>
#include <QPushButton>
#include <QShortcut>
#include <QStyle>

static QFrame *box(QWidget *parent, int x, int y, int w, int h, const char *name) {
    auto *frame = new QFrame(parent);
    frame->setObjectName(name);
    frame->setGeometry(x, y, w, h);
    return frame;
}

static QLabel *line(QWidget *parent, int x, int cy, const char *text, int size,
                    const char *name = "ink", bool bold = false, bool mono = false) {
    auto *label = new QLabel(text, parent);
    label->setObjectName(name);
    QFont font(mono ? "Noto Sans Mono" : "Noto Sans");
    font.setPixelSize(size);
    font.setBold(bold);
    label->setFont(font);
    label->setGeometry(x, cy - 16, label->sizeHint().width() + 2, 32);
    return label;
}

static QPushButton *button(QWidget *parent, int x, int y, const char *text,
                           int width = 128, int height = 40) {
    auto *control = new QPushButton(text, parent);
    control->setGeometry(x, y, width, height);
    return control;
}

int main(int argc, char **argv) {
    QApplication app(argc, argv);
    QWidget desk(nullptr, Qt::FramelessWindowHint);
    desk.setObjectName("desk");
    desk.setWindowTitle("Gentrix Lab");
    desk.setFixedSize(1000, 640);
    desk.move(0, 0);

    auto *rail = box(&desk, 0, 0, 219, 640, "panel");
    box(&desk, 219, 0, 1, 640, "edge");
    box(rail, 22, 28, 8, 16, "logo");
    box(rail, 34, 21, 8, 23, "logo");
    line(rail, 54, 34, "Gentrix", 23, "ink", true);
    line(rail, 22, 83, "SPACES", 12, "muted", true);
    line(rail, 22, 115, "Laptop", 14, "muted");
    box(rail, 14, 134, 191, 36, "space");
    line(rail, 42, 152, "Gentrix", 15, "dark", true);
    line(rail, 22, 201, "Studio", 14, "muted");
    line(rail, 42, 236, "DefraDB", 15, "ink", true);
    box(rail, 18, 275, 183, 1, "edge");
    line(rail, 22, 320, "AGENTS", 12, "muted", true);
    auto *inbox = button(rail, 125, 302, "Inbox", 80, 36);
    inbox->setObjectName("accent");
    auto *tree = box(rail, 0, 350, 219, 146, "panel");
    line(tree, 22, 23, "Gents", 16, "ink", true);
    box(tree, 29, 43, 1, 62, "gray");
    box(tree, 30, 64, 12, 1, "gray");
    box(tree, 30, 104, 12, 1, "gray");
    line(tree, 54, 64, "Codex", 15);
    line(tree, 54, 104, "OMP", 15);
    box(tree, 179, 60, 8, 8, "dot");
    auto *alerts = box(rail, 0, 350, 219, 146, "panel");
    box(alerts, 14, 5, 191, 73, "selected");
    line(alerts, 26, 27, "Codex needs you", 15, "accent", true);
    line(alerts, 26, 55, "Gents  /  Laptop", 14);
    line(alerts, 26, 107, "OMP is ready", 14, "muted");
    alerts->hide();
    QObject::connect(inbox, &QPushButton::clicked, [&] {
        const bool showAlerts = alerts->isHidden();
        alerts->setVisible(showAlerts);
        tree->setVisible(!showAlerts);
        inbox->setText(showAlerts ? "Tree" : "Inbox");
    });
    box(rail, 22, 589, 8, 8, "dot");
    line(rail, 41, 593, "Local session", 14, "muted");

    auto *mapLeft = box(&desk, 246, 25, 18, 21, "mapLeft");
    auto *mapRight = box(&desk, 268, 25, 18, 21, "mapRight");
    line(&desk, 303, 36, "Design", 16, "accent", true);
    line(&desk, 414, 36, "Review", 16, "muted");
    box(&desk, 220, 71, 780, 1, "edge");
    box(&desk, 246, 69, 119, 3, "fill");
    auto *theme = button(&desk, 837, 16, "Source");
    theme->setObjectName("accent");

    auto *shelf = box(&desk, 248, 182, 724, 202, "shelf");
    line(shelf, 32, 41, "PARKED TABS", 12, "accent", true);
    line(shelf, 32, 88, "Design", 25, "ink", true);
    line(shelf, 32, 136, "Terminal and Gents are parked together.", 16, "muted");
    shelf->hide();
    auto *canvas = box(&desk, 220, 72, 780, 473, "paper");
    auto *terminal = box(canvas, 0, 0, 390, 473, "paper");
    line(terminal, 24, 30, "01", 14, "accent", false, true);
    line(terminal, 58, 30, "Terminal", 17, "ink", true);
    line(terminal, 24, 108, "$ cargo test", 17, "ink", false, true);
    line(terminal, 24, 150, "running 32 tests", 15, "muted", false, true);
    line(terminal, 24, 181, "32 passed", 16, "accent", false, true);
    line(terminal, 24, 228, "$ _", 17, "ink", false, true);
    auto *caret = box(terminal, 56, 219, 9, 20, "fill");
    auto *gents = box(canvas, 390, 0, 390, 473, "panel");
    box(gents, 0, 0, 1, 473, "edge");
    line(gents, 23, 30, "02", 14, "accent", false, true);
    line(gents, 57, 30, "Gents", 17, "ink", true);
    line(gents, 23, 106, "CODEX", 12, "accent", true);
    line(gents, 23, 141, "Review the change", 18, "ink", true);
    line(gents, 23, 170, "Two checks are ready.", 14, "muted");
    QLabel *rows[2];
    for (int i = 0; i < 2; ++i) {
        rows[i] = line(gents, 19, 230 + i*54, i ? "Test results" : "File changes", 14, "row", true);
        rows[i]->setGeometry(19, 208 + i*54, 352, 44);
        rows[i]->setProperty("selected", i == 0);
    }
    auto *stripe = box(gents, 19, 215, 3, 30, "fill");
    box(canvas, 0, 59, 780, 1, "edge");
    box(&desk, 220, 545, 780, 1, "edge");
    auto *resize = button(&desk, 246, 573, "Resize");
    auto *ratio = line(&desk, 392, 593, "50:50", 14, "muted", false, true);
    auto *park = button(&desk, 456, 573, "Park tab");
    auto *playhead = box(&desk, 615, 582, 10, 20, "fill");
    auto *marker = box(&desk, 874, 576, 82, 32, "fill");
    bool wide = false;
    QObject::connect(resize, &QPushButton::clicked, [&] {
        wide = !wide;
        const int split = wide ? 530 : 390;
        terminal->resize(split, 473);
        gents->setGeometry(split, 0, 780 - split, 473);
        for (auto *row : rows) row->resize(gents->width() - 38, 44);
        mapLeft->resize(wide ? 25 : 18, 21);
        mapRight->setGeometry(wide ? 275 : 268, 25, wide ? 11 : 18, 21);
        ratio->setText(wide ? "68:32" : "50:50");
    });
    QObject::connect(park, &QPushButton::clicked, [&] {
        const bool parked = shelf->isHidden();
        shelf->setVisible(parked);
        canvas->setVisible(!parked);
        park->setText(parked ? "Recover" : "Park tab");
    });
    bool iris = false;
    auto applyTheme = [&] {
        theme->setText(iris ? "Iris" : "Source");
        desk.setStyleSheet(QString(R"(
            #desk, #paper { background: #0d1110; }
            #panel, #shelf { background: #161c1a; }
            #shelf { border-radius: 10px; }
            #edge { background: #303b36; }
            #gray, #mapRight, #fill[off=true] { background: #52615b; }
            #fill, #dot, #space, #logo, #mapLeft { background: %1; }
            #dot { border-radius: 4px; }
            #logo { border-radius: 2px; }
            #mapLeft, #mapRight { border-radius: 3px; }
            #space { border-radius: 6px; }
            #row { color: #a0b1a9; background: #0d1110; padding-left: 17px; border-radius: 5px; }
            #selected, #row[selected=true] { background: %2; color: %1; border-radius: 5px; }
            #ink, QPushButton { color: #f3f7f5; }
            #dark { color: #0d1110; }
            #muted { color: #a0b1a9; }
            #accent { color: %1; }
            QPushButton { background: #303b36; border: none; border-radius: 6px; font: bold 14px "Noto Sans"; }
            QPushButton:hover { background: #405049; }
            QPushButton:pressed { background: #52615b; }
            QPushButton:focus { border: 1px solid %1; }
        )").arg(iris ? "#bc92ff" : "#45e594", iris ? "#322741" : "#18372a"));
    };
    applyTheme();
    QObject::connect(theme, &QPushButton::clicked, [&] { iris = !iris; applyTheme(); });
    bool second = false;
    QShortcut next(Qt::Key_J, &desk, [&] {
        second = !second;
        caret->move(second ? 66 : 56, 219);
        stripe->move(19, second ? 269 : 215);
        auto restyle = [](QFrame *widget, const char *name, bool value) {
            widget->setProperty(name, value);
            widget->style()->unpolish(widget);
            widget->style()->polish(widget);
            widget->update();
        };
        restyle(marker, "off", second);
        restyle(rows[0], "selected", !second);
        restyle(rows[1], "selected", second);
    });
    int step = 0;
    QShortcut advance(Qt::Key_K, &desk, [&] {
        step = (step + 1) % 16;
        playhead->move(615 + 14*step, 582);
    });
    desk.show();
    return app.exec();
}
