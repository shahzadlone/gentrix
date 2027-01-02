#include "customize.h"
#include "announce.h"
#include "cursor_trace.h"
#include "colors.h"
#include "draft_request.h"
#include "guide.h"
#include "lifecycle.h"
#include "profile.h"
#include "scene.h"
#include "theme_gallery.h"
#include "typography.h"
#include "zoom_cue.h"

#include <QApplication>
#include <QButtonGroup>
#include <QCheckBox>
#include <QColorDialog>
#include <QComboBox>
#include <QDialog>
#include <QFontDatabase>
#include <QGridLayout>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QPainter>
#include <QPushButton>
#include <QRegularExpression>
#include <QScrollArea>
#include <QSet>
#include <QSlider>
#include <QSpinBox>
#include <QToolButton>
#include <QTreeWidget>
#include <utility>

namespace {
using Staged = std::function<void(const QByteArray &)>;
constexpr const char *channels[] = {"base", "panel", "accent", "secondary"};
constexpr const char *backgrounds[] = {"Matrix", "Aurora", "Constellation", "Ripples", "Contours", "Off"};

class MotionSample final : public QWidget {
public:
    enum Kind { Cursor, Space, Park, Recover, Remove, End, Detach, Zoom, Balance, Questions };

    MotionSample(QWidget *parent, DeskScene *scene) : QWidget(parent), scene(scene)
    {
        DeskScene::decorate(this);
        setFixedSize(266, 82);
        clock.setObjectName("sampleTransition");
        connect(scene, &DeskScene::tracePolicyChanged, this, &MotionSample::settle);
        connect(&clock, &QVariantAnimation::valueChanged, this, [this] { update(); });
        connect(&clock, &QVariantAnimation::finished, this, [this] { update(); });
    }

    void showExample(const QPixmap &example, const QPalette &colors, int first)
    {
        settle();
        image = example;
        ink = colors.link().color();
        setPalette(colors);
        start = first;
        update();
    }

    void choose(Kind next)
    {
        settle();
        kind = next;
        replay();
    }

    void replay()
    {
        if (kind == Cursor) return advance(3);
        settle();
        after = true;
        update();
        const auto &motion = scene->effectiveMotion();
        if (motion == "Still" || !isVisible()) return;
        const bool subtle = motion == "Subtle";
        if (kind == Space || kind == Questions) {
            playRowAccent(clock, subtle);
        } else if (kind == End || kind == Remove || kind == Detach) {
            playRemoval(clock, subtle || kind == Detach);
        } else if (kind == Zoom) {
            ZoomShape::play(clock, subtle);
        } else if (kind == Balance) {
            DividerShape::play(clock, subtle);
        } else {
            shape.regions = subtle ? QList<QRectF>{} : panes;
            shape.play(clock, subtle, kind == Recover, kind == Recover ? 1. : 0.);
        }
    }

    void advance(int delta)
    {
        if (kind != Cursor) {
            settle();
            after = delta > 0;
            update();
            return;
        }
        const auto old = position();
        step = (step + delta + 6) % 6;
        update();
        if (scene->caretEcho())
            echo.follow(old, position());
        if (scene->pointerShadow())
            shadow.follow(pointer(old), pointer(position()));
    }

    QString description() const
    {
        switch (kind) {
        case Cursor: return "Left and Right move the sample caret and pointer.";
        case Space: return after ? "After: Studio opens its launcher." : "Before: Home is selected.";
        case Park: return after ? "After: both panes parked together." : "Before: one split tab.";
        case Recover: return after ? "After: both panes restored together." : "Before: a parked tab.";
        case Remove: return after ? "After: finished pane B removed. A stays open." : "Before: A is running. B has finished.";
        case End: return after ? "After: the whole tab has ended. This does not prove job exit." : "Before: a parked tab with two panes.";
        case Detach: return after ? "After: the window is closed. Both jobs keep running." : "Before: a window showing two running jobs.";
        case Zoom: return after ? "After: B fills the view. A is still running. Input ownership is unchanged." : "Before: B is focused beside A.";
        case Balance: return after ? "After: both dividers centered. No terminals resize." : "Before: three uneven tiles.";
        case Questions: return after ? "After: two new questions, one summary. No Inbox check." : "Before: one active question.";
        }
        Q_UNREACHABLE();
    }

    void settle()
    {
        shadow.stop();
        echo.stop();
        if (clock.state() != QAbstractAnimation::Stopped) {
            clock.stop();
            update();
        }
    }

private:
    QPoint position() const { return {start + step * 18, 63}; }
    static QPoint pointer(QPoint point) { return point + QPoint(8, -27); }
    void hideEvent(QHideEvent *) override { settle(); }
    QRect sampleCell(const QRectF &r) const
    {
        return QRectF(shape.full.x() + shape.full.width() * r.x(), shape.full.y(),
                      r.width() * shape.full.width(), shape.full.height()).toRect().adjusted(1, 0, -1, 0);
    }
    void drawDesk(QPainter &p)
    {
        const auto colors = palette();
        const bool playing = clock.state() != QAbstractAnimation::Stopped;
        p.setRenderHint(QPainter::Antialiasing);
        p.fillRect(rect(), colors.window());
        paintPanelEdge(p, rect(), colors, scene->panelFinish(), false);
        const auto label = [&](const QRect &area, const QString &text, bool active) {
            p.setPen(Qt::NoPen);
            p.setBrush(active ? colors.alternateBase() : colors.base());
            p.drawRoundedRect(area, 5, 5);
            p.setPen(active ? ink : colors.text().color());
            p.drawText(area, Qt::AlignCenter, text);
        };
        if (kind == Questions) {
            const QRect badge(10, 9, 246, 32);
            label(badge, after ? "Questions · 3 · 2 new" : "Questions · 1", after);
            label({10, 45, 246, 28}, "Terminal · Draft kept", false);
            if (playing)
                paintQuestionPulse(p, badge, ink, clock.currentValue().toDouble(), scene->effectiveMotion() == "Subtle");
            return;
        }
        if (kind == Space) {
            const QRect row(10, 43, 98, 30);
            label({10, 9, 98, 30}, "Home", !after);
            label(row, "Studio", after);
            label({116, 9, 140, 64}, after ? "Choose a tool" : "Terminal", false);
            if (playing)
                paintSpaceEntry(p, row, ink, clock.currentValue().toDouble(), scene->effectiveMotion() == "Subtle", isRightToLeft());
            return;
        }
        const auto phase = !after ? 0. : playing ? clock.currentValue().toDouble() : 1.;
        if (kind == Detach) {
            // Dismissing a view is not destructive. Fade only the window,
            // leaving the two jobs visible even after it has gone.
            label({170, 9, 86, 30}, "A running", true);
            label({170, 43, 86, 30}, "B running", true);
            p.save();
            p.setOpacity(qAbs(1. - 2. * phase));
            label(shape.full.toRect(), phase < .5 ? "Window open" : "Detached", phase < .5);
            p.restore();
            return;
        }
        if (kind == Zoom) {
            const auto source = sampleCell(panes.last());
            const auto entire = shape.full.toRect();
            if (!after) label(sampleCell(panes.first()), "A", false);
            label(after ? entire : source, "B", true);
            label({170, 9, 86, 64}, after ? "Zoomed" : "2 panes", false);
            if (playing) {
                const ZoomShape zoom{source, entire, scene->effectiveMotion() == "Subtle"};
                p.setClipRegion(zoom.corners(phase));
                p.setOpacity(1. - double(clock.currentTime()) / clock.duration());
                p.fillRect(entire, ink);
            }
            return;
        }
        if (kind == Balance) {
            balance.paint(p, colors, phase, playing && scene->effectiveMotion() == "Subtle");
            label({170, 9, 86, 64}, !after ? "Before" : playing ? "Balance" : "After", false);
            return;
        }
        if (kind == End || kind == Remove) {
            const bool single = kind == Remove;
            label({170, 9, 86, 64}, single ? (after ? "A stays" : "B finished") : (after ? "Ended" : "Parked"), false);
            if (single && phase >= 1.) {
                label(shape.full.toRect(), "A running", true);
                return;
            }
            for (const auto &pane : panes) {
                const auto tile = sampleCell(pane);
                if (single && pane.x() == 0.) {
                    label(tile, "A running", true);
                    continue;
                }
                p.setPen(QPen(colors.windowText(), 1., Qt::DashLine));
                p.setBrush(Qt::NoBrush);
                p.drawRect(tile);
                paintRemoval(p, tile, colors.linkVisited().color(), phase, scene->effectiveMotion() == "Subtle");
                if (single && !after) {
                    p.setPen(colors.window().color());
                    p.drawText(tile, Qt::AlignCenter, "B");
                }
            }
            return;
        }
        const bool held = (kind == Park) == after;
        label(shape.target.toRect(), held ? "Parked · 1" : "Parked · 0", held);
        label({170, 9, 86, 30}, held ? "Held" : "2 panes", !held);
        if (held) {
            label(shape.full.toRect(), "Empty space", false);
        } else {
            for (const auto &r : panes)
                label(sampleCell(r), r.x() ? "B" : "A", false);
        }
        if (playing) {
            shape.folded = clock.currentValue().toDouble();
            shape.paint(p, ink, double(clock.currentTime()) / clock.duration());
        }
    }
    void paintEvent(QPaintEvent *) override
    {
        QPainter p(this);
        if (kind != Cursor) {
            p.save();
            drawDesk(p);
            p.restore();
        } else {
            p.drawPixmap(0, 0, image);
        }
        if (parentWidget()->hasFocus()) {
            p.setPen(ink);
            p.drawRoundedRect(rect().adjusted(1, 1, -1, -1), 8, 8);
        }
        if (kind != Cursor) return;
        shadow.paint(p, ink);
        echo.paint(p, ink);
        const auto tip = pointer(position());
        p.setPen(Qt::NoPen);
        p.setBrush(ink);
        p.drawPolygon(QPolygon{tip, tip + QPoint(3, 12), tip + QPoint(6, 7), tip + QPoint(11, 6)});
        p.fillRect(QRect(position() - QPoint(0, 14), QSize(2, 15)), ink);
    }
    DeskScene *scene;
    QPixmap image;
    QColor ink;
    int start = 0, step = 0;
    CursorTrace shadow{this, CursorTrace::Pointer}, echo{this, CursorTrace::Caret};
    Kind kind = Cursor;
    bool after = true;
    QVariantAnimation clock{this};
    const QList<QRectF> panes{{0, 0, .56, 1}, {.56, 0, .44, 1}};
    ShelfShape shape{{10, 9, 152, 64}, {170, 43, 86, 30}, {}};
    const DividerShape balance{{{{10, 9, 48, 64}, {10, 9, 76, 64}, false},
                                {{58, 9, 104, 44}, {86, 9, 76, 32}, true},
                                {{58, 53, 104, 20}, {86, 41, 76, 32}, false}}, {}, {}};
};

// Draw an isolated example, never a view of a user's shell. The scene and
// sample don't share a palette or clock with the live terminal.
class Sample final : public QWidget {
public:
    Sample()
    {
        setObjectName("appearanceSample");
        setMinimumHeight(108);
        setAccessibleName("Motion example · No input or commands");
        scene = new DeskScene(this);
        scene->setObjectName("sampleScene");
        panel = new MotionSample(this, scene);
        setFocusPolicy(Qt::StrongFocus);
        describe();
    }

    void choose(int index)
    {
        panel->choose(static_cast<MotionSample::Kind>(index));
        describe();
    }

    void display(const QJsonObject &look, const QPalette &colors)
    {
        scene->setPalette(colors);
        const auto previous = scene->panelFinish();
        scene->configure(look);
        if (last == colors && previous == scene->panelFinish())
            return;
        last = colors;
        QPixmap example(266, 82);
        example.fill(colors.color(QPalette::Window));
        QPainter p(&example);
        p.setRenderHint(QPainter::Antialiasing);
        paintPanelEdge(p, example.rect(), colors, scene->panelFinish(), false);
        p.setPen(colors.windowText().color());
        p.drawText(14, 24, "Local  /  Home");
        p.setBrush(colors.alternateBase());
        p.setPen(colors.brightText().color());
        p.drawRoundedRect(167, 10, 84, 22, 5, 5);
        p.setPen(colors.link().color());
        p.drawText(QRect(167, 10, 84, 22), Qt::AlignCenter, "Terminal");
        p.fillRect(10, 42, 246, 29, colors.base());
        p.setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
        p.drawText(17, 61, "~");
        p.setPen(colors.text().color());
        p.drawText(34, 61, "$ git status");
        const int first = qMin(152, 36 + p.fontMetrics().horizontalAdvance("$ git status"));
        p.end();
        panel->showExample(example, colors, first);
    }
    void advance(int delta) { panel->advance(delta); describe(); }
    void replay() { panel->replay(); describe(); }
    DeskScene *scene;
private:
    void describe()
    {
        const auto text = panel->description();
        if (text == accessibleDescription()) return;
        setAccessibleDescription(text);
        if (isActiveWindow()) announce(this, text);
    }
    void focusInEvent(QFocusEvent *) override { panel->update(); }
    void focusOutEvent(QFocusEvent *) override { panel->update(); }
    void keyPressEvent(QKeyEvent *key) override
    {
        if (!key->modifiers() && (key->key() == Qt::Key_Left || key->key() == Qt::Key_Right))
            advance(key->key() == Qt::Key_Right ? 1 : -1);
        else
            QWidget::keyPressEvent(key);
    }
    void resizeEvent(QResizeEvent *event) override
    {
        QWidget::resizeEvent(event);
        panel->settle();
        panel->move(rect().center() - panel->rect().center());
    }
    QPalette last;
    MotionSample *panel;
};

// Tab traversal is not the only way into the sheet. Assistive focus and
// shrinking the window must also reveal the control, without moving focus.
class AppearanceScroll final : public QScrollArea {
public:
    AppearanceScroll()
    {
        connect(qApp, &QApplication::focusChanged, this, [this](QWidget *, QWidget *next) { reveal(next); });
    }
private:
    void resizeEvent(QResizeEvent *event) override
    {
        QScrollArea::resizeEvent(event);
        reveal(QApplication::focusWidget());
    }
    void reveal(QWidget *field)
    {
        if (field && field->window() == window() && widget() && widget()->isAncestorOf(field))
            ensureWidgetVisible(field, 8, 8);
    }
};

class Customize final : public QDialog {
public:
    Customize(QWidget *parent, const QByteArray &draft, Staged staged, GuideBar *guide)
        : QDialog(parent), draft(draft), staged(std::move(staged))
    {
        setWindowTitle("Customize appearance");
        setObjectName("appearanceEditor");
        setAttribute(Qt::WA_DeleteOnClose);
        resize(994, 690);
        deskStyle(this, R"(
            QToolButton { padding: 5px; border: 1px solid palette(mid); border-radius: 6px; }
            QToolButton:focus, QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border-color: palette(link); }
            QToolButton:checked, QPushButton#stageAppearance:enabled { background: palette(alternate-base); color: palette(link); border-color: palette(link); }
            QSpinBox, QComboBox, QLineEdit { background: palette(base); border: 1px solid palette(mid); padding: 5px; }
            QLabel#sampleHeading { font-size: 16px; font-weight: 600; }
            QLabel#contrastDetails { color: palette(light); }
        )");
        auto *layout = new QVBoxLayout(this);
        auto *scroll = new AppearanceScroll;
        scroll->setFrameShape(QFrame::NoFrame);
        scroll->setWidgetResizable(true);
        scroll->setWidget(body);
        layout->addWidget(scroll, 1);
        auto *content = new QHBoxLayout(body);
        content->setSpacing(18);
        auto *left = new QVBoxLayout;
        left->setSpacing(8);
        content->addLayout(left, 5);
        gallery = new ThemeGallery(body);
        left->addWidget(gallery, 1);
        connect(gallery, &ThemeGallery::preview, this, [this](const QString &name) {
            preview = name;
            display();
        });
        connect(gallery, &ThemeGallery::chosen, this, [this](const QString &name) {
            preview.clear();
            look.insert("theme", name);
            showSwatches();
            display();
        });
        left->addWidget(new QLabel("Edit a color to copy the selected palette into Custom"));
        auto *grid = new QGridLayout;
        left->addLayout(grid);
        int i = 0;
        for (const auto *name : channels) {
            const QString key(name);
            auto *edit = new QLineEdit;
            auto *picker = new QToolButton;
            edit->setObjectName("swatch_" + key);
            edit->setAccessibleName(key + " · six-digit hex color");
            edit->setMaxLength(32);
            picker->setAccessibleName("Pick " + key + " color");
            picker->setObjectName("pick_" + key);
            picker->setText(key);
            picker->setToolButtonStyle(Qt::ToolButtonTextBesideIcon);
            const int col = 2 * (i % 2);
            grid->addWidget(picker, i / 2, col);
            grid->addWidget(edit, i / 2, col + 1);
            edits.insert(key, edit);
            pickers.insert(key, picker);
            connect(edit, &QLineEdit::textEdited, this, [this, key] { changeColor(key); });
            connect(picker, &QToolButton::clicked, this, [this, key, edit] {
                auto *dialog = new QColorDialog(QColor(swatches()[key].toString()), this);
                dialog->setWindowTitle("Choose " + key);
                dialog->setAttribute(Qt::WA_DeleteOnClose);
                connect(dialog, &QColorDialog::colorSelected, this, [this, key, edit](QColor color) {
                    edit->setText(color.name());
                    changeColor(key);
                });
                dialog->open();
            });
            ++i;
        }
        auto *rows = new QGridLayout;
        left->addLayout(rows);
        rows->addWidget(new QLabel("Task rows"), 0, 0);
        density->setObjectName("densityChoice");
        density->setAccessibleName("Task row density");
        density->setAccessibleDescription("Spacing in Spaces, Search, Activity, Parked and Recovery. No change to terminal text.");
        density->addItems({"Roomy", "Compact"});
        rows->addWidget(density, 1, 0);
        rows->addWidget(new QLabel("Panel finish"), 0, 1);
        finish->setObjectName("finishChoice");
        finish->setAccessibleName("Terminal panel finish");
        finish->setAccessibleDescription("Outline has a flat border. Glass adds soft light. Flush joins panes without changing their sizes.");
        finish->setToolTip(finish->accessibleDescription());
        finish->addItems({"Outline", "Glass", "Flush"});
        rows->addWidget(finish, 1, 1);
        rowSample->setObjectName("densitySample");
        rowSample->setAccessibleName("Example task rows");
        rowSample->setProperty("deskStyle", "QTreeWidget { background: palette(base); color: palette(text); border: 1px solid palette(mid); } rows(tasks)");
        rowSample->setHeaderHidden(true);
        rowSample->setRootIsDecorated(false);
        rowSample->setFocusPolicy(Qt::NoFocus);
        rowSample->setSelectionMode(QAbstractItemView::NoSelection);
        rowSample->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        rowSample->setColumnCount(2);
        new QTreeWidgetItem(rowSample, {"Build", "Running"});
        new QTreeWidgetItem(rowSample, {"Docs", "Parked"});
        rows->addWidget(rowSample, 0, 2, 2, 1);
        rows->setColumnStretch(2, 1);
        const auto bindChoice = [this](QComboBox *box, const QString &key) {
            connect(box, &QComboBox::currentTextChanged, this, [this, key](const QString &value) {
                if (loading) return;
                look.insert(key, value);
                display();
            });
        };
        bindChoice(density, "density");
        bindChoice(finish, "finish");
        auto *right = new QVBoxLayout;
        right->setSpacing(8);
        content->addLayout(right, 6);
        heading->setObjectName("sampleHeading");
        right->addWidget(heading);
        right->addWidget(sample, 1);
        auto *actions = new QHBoxLayout;
        const auto action = [this, actions](const QString &name, const QString &text, const QString &label, auto run) {
            auto *button = new QPushButton(text);
            button->setObjectName(name);
            button->setAccessibleName(label);
            button->setAutoDefault(false);
            connect(button, &QPushButton::clicked, this, run);
            actions->addWidget(button);
        };
        auto *example = new QComboBox;
        example->setObjectName("motionExample");
        example->setAccessibleName("Motion example");
        example->addItems({"Cursor", "Enter space", "Park tab", "Recover tab", "Remove pane", "End tab", "Close window", "Zoom pane", "Balance splits", "Questions"});
        connect(example, &QComboBox::currentIndexChanged, sample, &Sample::choose);
        actions->addWidget(example);
        action("sampleLeft", "←", "Move left or show before", [this] { sample->advance(-1); });
        action("sampleRight", "→", "Move right or show after", [this] { sample->advance(1); });
        actions->addStretch();
        action("previewType", "Type…", "Preview terminal font, ligatures, padding, cell metrics and input methods", [this] {
            previewType(this, look, palette, [this](const QString &family, int size, int padding, const QString &ligatures) {
                look["font"] = family;
                look["size"] = size;
                if (padding == TerminalType::DefaultPadding && !original.contains("padding"))
                    look.remove("padding");
                else
                    look["padding"] = padding;
                if (ligatures == "font" && !original.contains("ligatures"))
                    look.remove("ligatures");
                else
                    look["ligatures"] = ligatures;
                display();
            });
        });
        action("sampleReplay", "Replay", "Replay motion example", [this] {
            frozen = false;
            display();
            sample->replay();
        });
        action("sampleStill", "Still", "Freeze sample only", [this] {
            frozen = true;
            display();
        });
        right->addLayout(actions);
        contrast->setObjectName("contrastDetails");
        contrast->setWordWrap(true);
        contrast->setMinimumHeight(contrast->fontMetrics().lineSpacing() * 2 + 4);
        right->addWidget(contrast);
        right->addWidget(new QLabel("Background"));
        auto *cards = new QGridLayout;
        right->addLayout(cards);
        auto *group = new QButtonGroup(this);
        i = 0;
        for (const auto *name : backgrounds) {
            auto *card = new QToolButton;
            card->setText(name);
            card->setObjectName(QString("scene_") + name);
            card->setCheckable(true);
            card->setToolButtonStyle(Qt::ToolButtonTextUnderIcon);
            card->setIconSize({106, 40});
            card->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Preferred);
            cards->addWidget(card, i / 3, i % 3);
            group->addButton(card);
            scenes.insert(name, card);
            connect(card, &QToolButton::clicked, this, [this, name] {
                look.insert("background", name);
                display();
            });
            ++i;
        }
        auto *controls = new QGridLayout;
        right->addLayout(controls);
        for (const auto &name : {QString("intensity"), QString("speed")}) {
            auto *slider = new QSlider(Qt::Horizontal);
            auto *entry = new QSpinBox;
            slider->setObjectName(name + "Slider");
            entry->setObjectName(name + "Percent");
            entry->setSuffix("%");
            slider->setAccessibleName(name);
            entry->setAccessibleName(name + " percentage");
            slider->setRange(10, 200);
            entry->setRange(10, 200);
            const int row = percentages.size();
            percentages.insert(name, entry);
            controls->addWidget(new QLabel(name == "speed" ? "Speed" : "Intensity"), row, 0);
            controls->addWidget(slider, row, 1);
            controls->addWidget(entry, row, 2);
            connect(slider, &QSlider::valueChanged, entry, &QSpinBox::setValue);
            connect(entry, &QSpinBox::valueChanged, slider, &QSlider::setValue);
            connect(entry, &QSpinBox::valueChanged, this, [this, name](int value) {
                if (!loading) {
                    look.insert(name, value);
                    display();
                }
            });
        }
        motion->setObjectName("motionChoice");
        motion->setAccessibleName("Motion preference");
        motion->addItems({"Expressive", "Subtle", "Still"});
        controls->addWidget(new QLabel("Motion"), 2, 0);
        controls->addWidget(motion, 2, 1, 1, 2);
        auto *choices = new QHBoxLayout;
        for (auto *box : {shadow, echo}) {
            const QString key = box == shadow ? "pointer_shadow" : "caret_echo";
            box->setObjectName(key);
            choices->addWidget(box);
            connect(box, &QCheckBox::toggled, this, [this, key](bool enabled) {
                if (!loading) {
                    look.insert(key, enabled);
                    display();
                }
            });
        }
        controls->addLayout(choices, 3, 1, 1, 2);
        connect(motion, &QComboBox::currentTextChanged, this, [this](const QString &value) {
            if (!loading) {
                look.insert("motion", value);
                frozen = false;
                display();
            }
        });
        status->setObjectName("appearanceStatus");
        status->setWordWrap(true);
        status->setTextFormat(Qt::PlainText);
        layout->addWidget(status);
        auto *footer = new QHBoxLayout;
        layout->addLayout(footer);
        practice->setObjectName("appearanceGuide");
        practice->setAutoDefault(false);
        practice->setToolTip("Resume or replay local practice using the active shortcuts. Your draft stays here.");
        if (guide)
            connect(practice, &QPushButton::clicked, this, [this, guide] { guide->openGuide(this); });
        else
            practice->hide();
        footer->addWidget(practice);
        footer->addStretch();
        auto *cancel = new QPushButton("Cancel");
        cancel->setObjectName("cancelAppearance");
        cancel->setAutoDefault(false);
        footer->addWidget(cancel);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        stage->setObjectName("stageAppearance");
        stage->setAutoDefault(false);
        footer->addWidget(stage);
        connect(stage, &QPushButton::clicked, this, [this] { request(true); });
        auto *root = parent;
        while (root->parentWidget()) root = root->parentWidget();
        if (auto *desk = root->findChild<DeskScene *>("deskScene", Qt::FindDirectChildrenOnly)) {
            sample->scene->setRendering(desk->rendering());
            sample->scene->setMemoryPressure(desk->memoryPressure());
            connect(desk, &DeskScene::renderingChanged, this, [this, desk] {
                sample->scene->setRendering(desk->rendering());
                sample->scene->setMemoryPressure(desk->memoryPressure());
                display();
            });
        }
        request(false);
    }

private:
    void keyPressEvent(QKeyEvent *event) override
    {
        if (event->key() == Qt::Key_Escape && gallery->dismissPreview()) {
            event->accept();
            return;
        }
        QDialog::keyPressEvent(event);
    }

    QJsonObject swatches() const
    {
        const auto theme = look["theme"].toString();
        return theme == "Custom" ? look["custom"].toObject() : deskSwatches(theme);
    }

    void showSwatches()
    {
        const auto colors = swatches();
        for (const auto *key : channels) {
            edits[key]->setText(colors[key].toString());
            updateChip(key, QColor(colors[key].toString()));
        }
        gallery->setChoice(look["theme"].toString(), look["custom"].toObject());
    }

    void updateChip(const QString &key, const QColor &color)
    {
        QPixmap chip(16, 16);
        chip.fill(color);
        pickers[key]->setIcon(QIcon(chip));
    }

    void changeColor(const QString &key)
    {
        preview.clear();
        auto colors = swatches();
        const auto text = edits[key]->text();
        static const QRegularExpression hex("\\A#?[a-fA-F0-9]{6}\\z");
        const bool valid = hex.match(text).hasMatch();
        edits[key]->setAccessibleDescription(valid ? QString() : "Enter six hexadecimal digits");
        if (!valid) {
            invalid.insert(key);
            pickers[key]->setText(key + " !");
        } else {
            invalid.remove(key);
            pickers[key]->setText(key);
            const auto color = QColor(text.startsWith('#') ? text : '#' + text);
            updateChip(key, color);
            if (colors[key].toString() != color.name()) {
                colors.insert(key, color.name());
                look.insert("theme", "Custom");
                look.insert("custom", colors);
                gallery->setChoice("Custom", colors);
            }
        }
        gallery->setEnabled(invalid.isEmpty());
        display();
    }

    void display()
    {
        if (loading)
            return;
        auto shown = look;
        if (!preview.isEmpty())
            shown.insert("theme", preview);
        const auto name = shown["theme"].toString();
        const bool recolor = lastTheme != name || (name == "Custom" && lastCustom != shown["custom"].toObject());
        if (recolor) {
            lastTheme = name;
            lastCustom = shown["custom"].toObject();
            palette = deskColors(shown);
            for (const auto *scene : backgrounds)
                scenes[scene]->setIcon(QPixmap::fromImage(DeskScene::sample(scene, palette)));
            const auto ratio = [](QColor a, QColor b) { return QString::number(deskContrast(a, b), 'f', 1) + ":1"; };
            auto info = QString("Heading %1 · Selected button %2")
                .arg(ratio(palette.windowText().color(), palette.window().color()),
                     ratio(palette.link().color(), palette.alternateBase().color()));
            if (deskContrastAdjusted(shown))
                info += "\nCustom colors adjusted for contrast in this preview. Saved swatches stay exact.";
            contrast->setText(info);
        }
        const bool compact = shown["density"] == "Compact";
        if (recolor || rowSample->property("compactRows").toBool() != compact) {
            rowSample->setProperty("compactRows", compact);
            refreshDeskStyle(rowSample, palette);
            rowSample->resizeColumnToContents(0);
            rowSample->setFixedHeight(2 * rowSample->sizeHintForRow(0) + 2 * rowSample->frameWidth());
        }
        const bool expressive = shown["motion"] == "Expressive";
        shadow->setEnabled(expressive);
        echo->setEnabled(expressive);
        if (frozen)
            shown.insert("motion", "Still");
        sample->display(shown, palette);
        auto title = (preview.isEmpty() ? "Sample · " : "Preview · ") + name;
        if (sample->scene->memoryPressure())
            title += " · Memory pressure · Effects paused";
        else if (sample->scene->rendering() == DeskScene::Rendering::Battery)
            title += " · Battery · Effects paused";
        else if (frozen)
            title += " · Still preview";
        else if (sample->scene->effectiveMotion() != shown["motion"].toString())
            title += " · Reduced motion";
        heading->setText(title);
        status->setText(invalid.isEmpty() ? "Preview only. Review changes updates your Settings draft, not the file."
                                          : "Incomplete color · Enter six hex digits, for example #06b250.");
        stage->setEnabled(invalid.isEmpty() && look != original);
    }

    QStringList changes() const
    {
        QStringList changes;
        for (auto key : {"theme", "background", "speed", "intensity", "motion", "density", "finish",
                         "pointer_shadow", "caret_echo", "font", "size", "padding", "ligatures"})
            if (look[key] != original[key])
                changes << QString(key) + '=' + look[key].toVariant().toString();
        const auto custom = look["custom"].toObject();
        for (auto key : channels)
            if (custom[key] != original["custom"].toObject()[key])
                changes << QString("custom.") + key + '=' + custom[key].toString();
        return changes;
    }

    void request(bool review)
    {
        loading = true;
        body->setEnabled(false);
        practice->setEnabled(!review);
        stage->setEnabled(false);
        status->setText("Checking the profile draft locally…");
        QStringList args{"appearance"};
        if (review)
            args.append(changes());
        requestDraft(this, args, draft, [this, review](const QJsonObject &data, const QString &error) {
            const auto source = data["source"].toString().toUtf8();
            const auto value = data["appearance"].toObject();
            if (!error.isEmpty() || source.isEmpty() || source.size() > ProfileDraft::maxBytes ||
                (review ? value != look : source != draft) || !value["custom"].isObject() ||
                !scenes.contains(value["background"].toString()) || !value["theme"].isString()) {
                loading = !review;
                body->setEnabled(review);
                practice->setEnabled(true);
                stage->setEnabled(review);
                status->setText(error.isEmpty() ? "No matching appearance response. Draft unchanged." : error);
                return;
            }
            if (review) {
                accept();
                staged(source);
                return;
            }
            original = look = value;
            showSwatches();
            scenes[look["background"].toString()]->setChecked(true);
            for (const auto &key : {"intensity", "speed"})
                percentages[key]->setValue(look[key].toInt());
            motion->setCurrentText(look["motion"].toString());
            density->setCurrentText(look["density"].toString());
            finish->setCurrentText(look["finish"].toString());
            shadow->setChecked(look["pointer_shadow"].toBool());
            echo->setChecked(look["caret_echo"].toBool());
            body->setEnabled(true);
            loading = false;
            display();
        });
    }

    QByteArray draft;
    Staged staged;
    bool loading = true;
    QJsonObject original, look, lastCustom;
    QString preview, lastTheme;
    QSet<QString> invalid;
    QPalette palette;
    QWidget *body = new QWidget;
    ThemeGallery *gallery;
    Sample *sample = new Sample;
    QLabel *heading = new QLabel, *contrast = new QLabel, *status = new QLabel;
    QComboBox *motion = new QComboBox;
    QComboBox *density = new QComboBox;
    QComboBox *finish = new QComboBox;
    QTreeWidget *rowSample = new QTreeWidget;
    QCheckBox *shadow = new QCheckBox("Pointer shadow"), *echo = new QCheckBox("Caret echo");
    bool frozen = false;
    QPushButton *practice = new QPushButton("Guided setup…");
    QPushButton *stage = new QPushButton("Review changes");
    QHash<QString, QToolButton *> scenes, pickers;
    QHash<QString, QLineEdit *> edits;
    QHash<QString, QSpinBox *> percentages;
};
} // namespace

void editAppearance(QWidget *parent, const QByteArray &draft, Staged staged, GuideBar *guide)
{
    (new Customize(parent, draft, std::move(staged), guide))->open();
}
