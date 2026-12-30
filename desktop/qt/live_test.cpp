#include "desk.h"
#include "colors.h"
#include "scene.h"
#include "lifecycle.h"
#include "park.h"
#include "memory_strip.h"
#include "pressure.h"
#include "palette.h"
#include "private_json.h"
#include "recovery.h"
#include "resource_overview.h"
#include "search.h"
#include "tab_button.h"
#include "terminal.h"
#include "temporary.h"

#include <QAccessible>
#include <QAbstractItemModelTester>
#include <QCheckBox>
#include <QClipboard>
#include <QComboBox>
#include <QContextMenuEvent>
#include <QMenu>
#include <QMimeData>
#include <QDialog>
#include <QDialogButtonBox>
#include <QFile>
#include <QFileDialog>
#include <QDir>
#include <QSaveFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QLayout>
#include <QLineEdit>
#include <QListWidget>
#include <QTreeWidget>
#include <QPainter>
#include <cmath>
#include <QPlainTextEdit>
#include <QProcess>
#include <QRadioButton>
#include <QScrollArea>
#include <QScrollBar>
#include <QSlider>
#include <QSpinBox>
#include <QStackedWidget>
#include <QPushButton>
#include <QAction>
#include <QSplitter>
#include <QTabWidget>
#include <QTextBlock>
#include <QTextEdit>
#include <fcntl.h>
#include <sys/file.h>
#include <sys/inotify.h>
#include <unistd.h>
#include <QToolButton>
#include <QVBoxLayout>
#include <QtTest>

static QTextCharFormat paintAt(QPlainTextEdit *view, int row, int offset)
{
    auto block = view->document()->findBlockByNumber(row);
    if (block.isValid())
        for (const auto &part : block.layout()->formats())
            if (part.start <= offset && offset < part.start + part.length)
                return part.format;
    return {};
}

static void compareClipboard(const QString &plain)
{
    const auto *data = QApplication::clipboard()->mimeData();
    QVERIFY(data->hasText() && data->hasHtml());
    QCOMPARE(data->text(), plain);
    QTextDocument imported;
    imported.setHtml(data->html());
    QCOMPARE(imported.toPlainText(), plain);
}

static void plainRetained(QPlainTextEdit *screen, bool dense)
{
    screen->setFocus();
    QTest::keyClick(screen, Qt::Key_S, Qt::ControlModifier | Qt::ShiftModifier);
    QTest::keyClick(screen, Qt::Key_P, Qt::AltModifier);
    QTRY_VERIFY(QApplication::activeModalWidget());
    auto *dialog = QApplication::activeModalWidget();
    auto *styled = dialog->findChild<QCheckBox *>("copyStyled");
    auto *scope = dialog->findChild<QComboBox *>("copyScope");
    scope->setCurrentText("Screen grid");
    QVERIFY(styled->isEnabled() && !styled->isChecked());
    QTest::keyClick(styled, Qt::Key_Space);
    scope->setCurrentText("Retained history + screen");
    auto *confirm = dialog->findChild<QPushButton *>("copyConfirm");
    QTRY_VERIFY_WITH_TIMEOUT(confirm->isEnabled(), 20000);
    QVERIFY(!styled->isEnabled() && !styled->isChecked());
    confirm->click();
    const auto *data = QApplication::clipboard()->mimeData();
    QVERIFY(!data->hasHtml());
    QVERIFY(data->text().startsWith("older-history\n"));
    if (dense)
        QCOMPARE(data->text(), "older-history\n" + (QString("xy").repeated(80) + "\n").repeated(2050) + "budget-ready");
    else
        QVERIFY(data->text().contains("echo preserved"));
    screen->window()->activateWindow();
    QVERIFY(QTest::qWaitForWindowActive(screen->window()));
    QTest::keyClick(screen, Qt::Key_Escape);
}

static QString tabId(const QWidget *button)
{
    return static_cast<const TabButton *>(button)->id;
}

// Two fresh, echoing /bin/cat PTYs on disposable private services. A newline
// makes cat itself return the composed line, not just the line discipline.
class LiveTest final : public QObject {
    Q_OBJECT
public:
    QStringList panes;
    QString sibling;
    QString probe;
    QString shell;

private slots:
    void nativePath()
    {
        auto desk = makeDesk(panes, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *a = qobject_cast<QPlainTextEdit *>(QApplication::focusWidget());
        QVERIFY(a);
        QTRY_VERIFY(a->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(a, "old");
        QTest::keyClick(a, Qt::Key_U, Qt::ControlModifier);
        QTest::keyClicks(a, "xx");
        QInputMethodEvent compose("にほん", {});
        QApplication::sendEvent(a, &compose);
        QInputMethodEvent commit;
        commit.setCommitString("日本");
        QApplication::sendEvent(a, &commit);
        QTRY_COMPARE(a->document()->firstBlock().text(), QString("xx日本"));
        auto *accessible = QAccessible::queryAccessibleInterface(a);
        QVERIFY(accessible && accessible->textInterface());
        auto *text = accessible->textInterface();
        QCOMPARE(text->cursorPosition(), 4);
        QCOMPARE(text->text(0, 4), QString("xx日本"));

        const auto chord = Qt::ControlModifier | Qt::ShiftModifier;
        QTest::keyClick(a, Qt::Key_S, chord);
        QVERIFY(!a->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(a, "held");
        QTest::keyClick(a, Qt::Key_Left, Qt::ShiftModifier);
        QTest::keyClick(a, Qt::Key_Left, Qt::ShiftModifier);
        QCOMPARE(text->selectionCount(), 1);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture, "PNG"));
        QTest::keyClick(a, Qt::Key_C, chord);
        QCOMPARE(QApplication::clipboard()->text().toUtf8(), QByteArray("日本"));
        QTest::keyClick(a, Qt::Key_Escape);
        QTest::keyClick(a, Qt::Key_Return);
        QTRY_COMPARE(a->document()->findBlockByNumber(1).text(), QString("xx日本"));
        QCOMPARE(a->document()->firstBlock().text(), QString("xx日本"));

        QApplication::sendEvent(a, &compose);
        QTest::keyClick(a, Qt::Key_F6);
        auto *first = qobject_cast<QPushButton *>(QApplication::focusWidget());
        QVERIFY(first && first->isChecked());
        QCOMPARE(tabId(first), panes[0]);
        QTest::keyClick(first, Qt::Key_End);
        auto *other = qobject_cast<QPushButton *>(QApplication::focusWidget());
        QVERIFY(other && !other->isChecked());
        QCOMPARE(tabId(other), panes[1]);
        QTest::keyClick(other, Qt::Key_Left, Qt::ControlModifier);
        QVERIFY(other->x() < first->x());
        const auto drop = other->mapFromGlobal(first->mapToGlobal(first->rect().center()));
        QTest::mousePress(other, Qt::LeftButton);
        QTest::mouseMove(other, drop);
        QTest::mouseRelease(other, Qt::LeftButton, Qt::NoModifier, drop);
        QVERIFY(first->x() < other->x());
        QVERIFY(a->isVisible() && first->isChecked());
        QTest::keyClick(other, Qt::Key_Return);
        auto *b = qobject_cast<QPlainTextEdit *>(QApplication::focusWidget());
        QVERIFY(b && b != a && !a->isVisible());
        QTRY_VERIFY(b->testAttribute(Qt::WA_InputMethodEnabled));
        QApplication::sendEvent(a, &commit);
        QApplication::sendEvent(b, &commit);
        QKeyEvent repeat(QEvent::KeyPress, Qt::Key_X, Qt::NoModifier, "x", true);
        QApplication::sendEvent(b, &repeat);
        QTest::keyClicks(b, "b");
        QApplication::sendEvent(b, &commit);
        QTest::keyClicks(b, "b");
        QTRY_COMPARE(b->document()->firstBlock().text(), QString("bb"));

        auto reader = makeDesk({panes[1]}, true);
        reader->show();
        QVERIFY(QTest::qWaitForWindowActive(reader.get()));
        auto *r = qobject_cast<QPlainTextEdit *>(QApplication::focusWidget());
        QVERIFY(r && r != b);
        QTRY_COMPARE(r->document()->firstBlock().text(), QString("bb"));
        QVERIFY(!r->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(r, "forbidden");
        QApplication::clipboard()->setText("clipboard");
        QTest::keyClick(r, Qt::Key_V, chord);
        QVERIFY(!QApplication::activeModalWidget());
        QApplication::sendEvent(r, &commit);
        reader->close();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTest::keyClicks(b, "z");
        QTRY_COMPARE(b->document()->firstBlock().text(), QString("bbz"));
        QTest::keyClick(b, Qt::Key_F6);
        QTest::keyClick(other, Qt::Key_Left);
        QTest::keyClick(first, Qt::Key_Return);
        QVERIFY(a->hasFocus());
        QTest::keyClicks(a, "a");
        QTRY_COMPARE(a->document()->findBlockByNumber(2).text(), QString("a"));
        QTest::keyClick(a, Qt::Key_W, chord);
        QVERIFY(!desk->isVisible());
    }

    void externalTransfer()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1460, 800);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[2]));
        auto *moved = desk->findChild<QWidget *>(panes[0])->findChild<QPlainTextEdit *>();
        auto *survivor = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        auto *target = desk->findChild<QWidget *>(panes[2]);
        auto *strip = desk->findChild<QWidget *>("tabs");
        auto *source = strip->findChildren<QPushButton *>().first();
        auto *dest = strip->findChildren<QPushButton *>().last();
        auto *page = desk->findChild<QWidget *>(tabId(dest));
        auto *rail = desk->findChild<QListWidget *>("spaceList");
        QTRY_VERIFY(moved->testAttribute(Qt::WA_InputMethodEnabled));
        moved->setFocus();
        QTest::keyClicks(moved, "moving");
        QTRY_COMPARE(moved->document()->firstBlock().text(), "moving");
        puts("moving-root");
        fflush(stdout);
        QTRY_VERIFY(page->isAncestorOf(moved));
        QVERIFY(source->isChecked() && survivor->isVisible() && !moved->isVisible());
        QVERIFY(!survivor->hasFocus() && !moved->hasFocus());
        QTest::keyClicks(QApplication::focusWidget(), "stale");
        QTest::keyClicks(moved, "late");
        QTest::keyClicks(survivor, "wrong");
        QVERIFY(!QApplication::activeModalWidget());
        dest->click();
        moved->setFocus();
        QTest::keyClicks(moved, "-there");
        QTRY_COMPARE(moved->document()->firstBlock().text(), "moving-there");
        QCOMPARE(QApplication::focusWidget(), moved);
        QTest::keyClick(moved, Qt::Key_S, Qt::ControlModifier | Qt::ShiftModifier);
        QCOMPARE(QApplication::focusWidget(), moved);
        QVERIFY(!moved->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClick(moved, Qt::Key_Left, Qt::ShiftModifier);
        QCOMPARE(moved->textCursor().selectedText(), "e");
        QTest::mouseClick(rail->viewport(), Qt::LeftButton, {}, rail->visualItemRect(rail->item(1)).center());
        QTRY_VERIFY(strip->findChildren<QPushButton *>().isEmpty());
        puts("hidden-transfer");
        fflush(stdout);
        QTRY_VERIFY_WITH_TIMEOUT(QFile::exists("transfer-done"), 8000);
        QTRY_VERIFY(!page->isAncestorOf(moved));
        QTest::mouseClick(rail->viewport(), Qt::LeftButton, {}, rail->visualItemRect(rail->item(0)).center());
        QTRY_COMPARE(strip->findChildren<QPushButton *>().size(), 3);
        QVERIFY(page->isAncestorOf(target));
        auto *fresh = strip->findChildren<QPushButton *>().last();
        fresh->click();
        QTRY_VERIFY(moved->hasFocus());
        QCOMPARE(moved->textCursor().selectedText(), "e");
        QCOMPARE(desk->findChildren<QWidget *>(panes[0]).size(), 1);
        QTest::keyClick(moved, Qt::Key_Escape);
        QTest::keyClicks(moved, "-again");
        QTRY_COMPARE(moved->document()->firstBlock().text(), "moving-there-again");
        QVERIFY(survivor->document()->firstBlock().text().isEmpty());
    }

    void splitExisting()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        const QSize wide(1580, 940);
        desk->resize(wide);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        const auto leaf = [&](int i) { return desk->findChild<QWidget *>(panes[i]); };
        QTRY_VERIFY(leaf(4));
        auto *tabs = desk->findChild<QWidget *>("tabs");
        const auto all = tabs->findChildren<QPushButton *>();
        QCOMPARE(all.size(), 4);
        auto *home = all.at(0), *source = all.at(1);
        auto *first = leaf(0), *anchor = leaf(1), *peer = leaf(2), *moving = leaf(3);
        auto *to = desk->findChild<QWidget *>(tabId(home));
        auto *from = desk->findChild<QWidget *>(tabId(source));
        QVERIFY(to->isAncestorOf(anchor) && from->isAncestorOf(moving));
        auto *terminal = anchor->findChild<QPlainTextEdit *>();
        auto *remote = moving->findChild<QPlainTextEdit *>();
        auto *place = desk->findChild<QPushButton *>("splitPane");
        auto *pin = all.at(2)->findChild<QAction *>("pinTab");
        pin->trigger();
        source->click();
        QTRY_VERIFY(remote->testAttribute(Qt::WA_InputMethodEnabled));
        remote->setFocus();
        QTest::keyClicks(remote, "peer");
        QTRY_COMPARE(remote->document()->firstBlock().text(), "peer");
        QTest::keyClick(remote, Qt::Key_S, Qt::ControlModifier | Qt::ShiftModifier);
        QTest::keyClick(remote, Qt::Key_Left, Qt::ShiftModifier);
        moving->findChild<QAction *>("floatFromPane")->trigger();
        home->click();
        terminal->setFocus();
        QTest::keyClicks(terminal, "local");
        QTRY_COMPARE(terminal->document()->firstBlock().text(), "local");
        QTest::keyClick(terminal, Qt::Key_F6);
        QTest::keyClick(home, Qt::Key_Z);
        QTRY_VERIFY(terminal->hasFocus() && !first->isVisible());
        const auto activate = [&] {
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        };
        const auto stage = [&] {
            QTest::keyClick(terminal, Qt::Key_Left, Qt::AltModifier | Qt::ShiftModifier);
            auto *dialog = QApplication::activeModalWidget();
            QVERIFY(dialog && dialog->objectName() == "splitPlacement");
            auto *content = dialog->findChild<QComboBox *>("splitContent");
            QVERIFY(content && content->isEnabled());
            QCOMPARE(content->count(), 3); // no already placed, pinned last, held or foreign panes
            QCOMPARE(content->itemData(1).toString(), panes[2]);
            QCOMPARE(content->itemData(2).toString(), panes[3]);
            content->setFocus();
            QTest::keyClick(content, Qt::Key_End);
            dialog->findChild<QSpinBox *>("splitShare")->setValue(39);
            auto *open = dialog->findChild<QPushButton *>("splitOpen");
            QVERIFY(open->text().contains("Review move"));
            if (!capture.isEmpty())
                QVERIFY(dialog->grab().save(capture + ".existing.png", "PNG"));
            open->setFocus();
            QTest::keyClick(open, Qt::Key_Space);
        };
        stage();
        auto *review = QApplication::activeModalWidget();
        QVERIFY(review && review->objectName() == "transferDialog");
        auto *target = review->findChild<QComboBox *>("moveAnchor");
        auto *side = review->findChild<QComboBox *>("moveSide");
        QVERIFY(!target->isEnabled() && !side->isEnabled() && !review->findChild<QComboBox *>("moveDestination")->isEnabled());
        QCOMPARE(target->currentData().toString(), panes[1]);
        QCOMPARE(side->currentData().toString(), "left");
        QTRY_VERIFY(review->findChild<QPushButton *>("moveApply")->isEnabled());
        QVERIFY(review->findChild<QLabel *>("moveStatus")->text().contains("39%"));
        if (!capture.isEmpty())
            QVERIFY(review->grab().save(capture + ".existing-review.png", "PNG"));
        QTest::keyClick(review, Qt::Key_Escape);
        auto *dialog = QApplication::activeModalWidget();
        QVERIFY(dialog && dialog->objectName() == "splitPlacement");
        QCOMPARE(dialog->findChild<QComboBox *>("splitContent")->currentData().toString(), panes[3]);
        QCOMPARE(dialog->findChild<QSpinBox *>("splitShare")->value(), 39);
        dialog->findChild<QPushButton *>("splitOpen")->click();
        desk->resize(590, 420);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->resize(wide);
        activate();
        QTRY_VERIFY(terminal->hasFocus() && !first->isVisible());
        QVERIFY(from->isAncestorOf(moving) && moving->parentWidget()->objectName() == "paneFloat");
        stage();
        review = QApplication::activeModalWidget();
        auto *apply = review->findChild<QPushButton *>("moveApply");
        QTRY_VERIFY(apply->isEnabled());
        QProcess cli;
        cli.start(QCoreApplication::applicationDirPath() + "/gentrix", {"arrange", tabId(source), "2", "rotate"});
        QVERIFY(cli.waitForFinished(3000) && !cli.exitCode());
        apply->click();
        activate();
        auto *notice = desk->findChild<QLabel *>("workspaceNotice");
        QTRY_VERIFY(notice->text().contains("Move not confirmed") && place->isEnabled());
        QTRY_COMPARE(qobject_cast<QSplitter *>(peer->parentWidget())->orientation(), Qt::Vertical);
        QVERIFY(from->isAncestorOf(moving));
        terminal->setFocus();
        stage();
        review = QApplication::activeModalWidget();
        apply = review->findChild<QPushButton *>("moveApply");
        QTRY_VERIFY(apply->isEnabled());
        apply->click();
        activate();
        QTRY_VERIFY(to->isAncestorOf(moving) && remote->hasFocus() && first->isVisible() && terminal->isVisible());
        QCOMPARE(remote->textCursor().selectedText(), "r");
        auto *pair = qobject_cast<QSplitter *>(moving->parentWidget());
        QVERIFY(pair && pair->widget(0) == moving && pair->widget(1) == anchor);
        const auto shares = pair->sizes();
        QCOMPARE(qRound(100.0 * shares[0] / (shares[0] + shares[1])), 39);
        QTest::keyClick(remote, Qt::Key_Escape);
        QTest::keyClicks(remote, "-moved");
        QTRY_COMPARE(remote->document()->firstBlock().text(), "peer-moved");
        first->setFocus();
        place->click();
        dialog = QApplication::activeModalWidget();
        auto *content = dialog->findChild<QComboBox *>("splitContent");
        QVERIFY(!content->isEnabled());
        dialog->findChild<QToolButton *>("window")->click();
        QCOMPARE(content->count(), 2);
        content->setCurrentIndex(content->findData(panes[2]));
        dialog->findChild<QPushButton *>("splitOpen")->click();
        review = QApplication::activeModalWidget();
        apply = review->findChild<QPushButton *>("moveApply");
        QTRY_VERIFY(apply->isEnabled());
        QVERIFY(review->findChild<QLabel *>("moveStatus")->text().contains("last pane"));
        QVERIFY(review->findChild<QLabel *>("moveStatus")->text().contains("Float here · Shared tile right"));
        if (!capture.isEmpty())
            QVERIFY(review->grab().save(capture + ".existing-window.png", "PNG"));
        apply->click();
        activate();
        QTRY_VERIFY(to->isAncestorOf(peer) && peer->parentWidget()->objectName() == "paneFloat");
        QTRY_VERIFY(peer->focusProxy()->hasFocus());
        peer->parentWidget()->findChild<QToolButton *>("floatDock")->click();
        QTRY_VERIFY(peer->parentWidget() == first->parentWidget());
        QCOMPARE(tabs->findChildren<QPushButton *>().size(), 3);
        QCOMPARE(pair->sizes(), shares);
        QCOMPARE(terminal->document()->firstBlock().text(), "local");
        QTRY_VERIFY(place->isEnabled());
        place->click();
        dialog = QApplication::activeModalWidget();
        QVERIFY(!dialog->findChild<QComboBox *>("splitContent"));
        QTest::keyClick(dialog, Qt::Key_Escape);
    }

    void transferPane()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        desk->resize(1500, 860);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[2]));
        auto *strip = desk->findChild<QWidget *>("tabs");
        auto *source = strip->findChildren<QPushButton *>().first();
        auto *dest = strip->findChildren<QPushButton *>().last();
        auto *first = desk->findChild<QWidget *>(panes[0]);
        auto *leaf = desk->findChild<QWidget *>(panes[1]);
        auto *other = desk->findChild<QWidget *>(panes[2]);
        auto *grip = leaf->findChild<QToolButton *>("paneGrip");
        auto *input = leaf->findChild<QPlainTextEdit *>();
        auto *untouched = first->findChild<QPlainTextEdit *>();
        auto *from = desk->findChild<QWidget *>(tabId(source));
        auto *to = desk->findChild<QWidget *>(tabId(dest));
        auto *notice = desk->findChild<QLabel *>("workspaceNotice");
        QVERIFY(from && to && from != to && grip);
        QTRY_VERIFY(input->testAttribute(Qt::WA_InputMethodEnabled) && untouched->testAttribute(Qt::WA_InputMethodEnabled));
        untouched->setFocus();
        QTest::keyClicks(untouched, "original");
        QTRY_COMPARE(untouched->document()->firstBlock().text(), "original");
        input->setFocus();
        QTest::keyClicks(input, "moved");
        QTRY_COMPARE(input->document()->firstBlock().text(), "moved");
        QTest::keyClick(input, Qt::Key_S, Qt::ControlModifier | Qt::ShiftModifier);
        QTest::keyClick(input, Qt::Key_Left, Qt::ShiftModifier);
        QCOMPARE(input->textCursor().selectedText(), "d");
        auto observer = makeDesk({}, true);
        observer->resize(1380, 740);
        observer->show();
        QVERIFY(QTest::qWaitForWindowActive(observer.get()));
        QTRY_VERIFY(observer->findChild<QWidget *>(panes[1]));
        auto *privateLeaf = observer->findChild<QWidget *>(panes[1]);
        privateLeaf->setFocus();
        privateLeaf->findChild<QAction *>("minimizePane")->trigger();
        QVERIFY(!privateLeaf->isVisible() && !privateLeaf->findChild<QAction *>("moveFromPane"));
        auto *privateDest = observer->findChild<QWidget *>(tabId(dest));
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        const auto drag = [&](bool cancel) {
            const auto p = grip->mapFromGlobal(dest->mapToGlobal(dest->rect().center()));
            QTest::mousePress(grip, Qt::LeftButton);
            QTest::mouseMove(grip, p);
            auto *label = desk->findChild<QLabel *>("dropCell");
            QVERIFY(label && label->isVisible() && label->text().contains("Review move"));
            if (cancel)
                QTest::keyClick(grip, Qt::Key_Escape);
            QTest::mouseRelease(grip, Qt::LeftButton, {}, p);
        };
        drag(true);
        QVERIFY(!QApplication::activeModalWidget() && input->hasFocus() && from->isAncestorOf(input));
        drag(false);
        auto *review = QApplication::activeModalWidget();
        QVERIFY(review && review->objectName() == "transferDialog");
        auto *tabs = review->findChild<QComboBox *>("moveDestination");
        auto *side = review->findChild<QComboBox *>("moveSide");
        auto *apply = review->findChild<QPushButton *>("moveApply");
        QCOMPARE(tabs->currentData().toString(), tabId(dest));
        QTRY_VERIFY(apply->isEnabled());
        side->setCurrentIndex(side->findData("below"));
        QVERIFY(!apply->isEnabled());
        QTRY_VERIFY(apply->isEnabled());
        if (!capture.isEmpty())
            QVERIFY(review->grab().save(capture + ".transfer.png", "PNG"));
        QProcess cli;
        cli.start(QCoreApplication::applicationDirPath() + "/gentrix", {"arrange", tabId(source), "2", "rotate"});
        QVERIFY(cli.waitForFinished(3000) && !cli.exitCode());
        apply->click();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(qobject_cast<QSplitter *>(leaf->parentWidget())->orientation() == Qt::Vertical && grip->isEnabled());
        QVERIFY(from->isAncestorOf(input) && !to->isAncestorOf(input));
        QCOMPARE(input->textCursor().selectedText(), "d");
        leaf->findChild<QAction *>("floatFromPane")->trigger();
        QTRY_COMPARE(leaf->parentWidget()->objectName(), "paneFloat");
        const auto bounds = leaf->parentWidget()->geometry();
        drag(false);
        review = QApplication::activeModalWidget();
        QVERIFY(review);
        apply = review->findChild<QPushButton *>("moveApply");
        QTRY_VERIFY(apply->isEnabled());
        apply->click();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(to->isAncestorOf(input) && input->hasFocus() && dest->isChecked());
        QTRY_VERIFY(privateDest->isAncestorOf(privateLeaf));
        QVERIFY(privateDest->findChild<QWidget *>("minimizedPanes") && !privateLeaf->isVisibleTo(privateDest));
        QCOMPARE(leaf->parentWidget()->objectName(), "paneFloat");
        QCOMPARE(leaf->parentWidget()->geometry(), bounds);
        QCOMPARE(input->textCursor().selectedText(), "d");
        QVERIFY(first->parentWidget() != other->parentWidget());
        QTest::keyClick(input, Qt::Key_Escape);
        QTest::keyClicks(input, "-first");
        QTRY_COMPARE(input->document()->firstBlock().text(), "moved-first");
        auto *move = leaf->findChild<QAction *>("moveFromPane");
        move->trigger();
        review = QApplication::activeModalWidget();
        QVERIFY(review && review->findChild<QComboBox *>("moveDestination")->currentData().toString().isEmpty());
        apply = review->findChild<QPushButton *>("moveApply");
        QTRY_VERIFY(apply->isEnabled());
        apply->click();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_COMPARE(strip->findChildren<QPushButton *>().size(), 3);
        QTRY_VERIFY(leaf->isVisible() && input->hasFocus() && !to->isAncestorOf(input));
        QCOMPARE(leaf->parentWidget()->objectName(), "paneFloat");
        QCOMPARE(leaf->parentWidget()->geometry(), bounds);
        QTest::keyClicks(input, "-new");
        QTRY_COMPARE(input->document()->firstBlock().text(), "moved-first-new");
        QTest::keyClick(input, Qt::Key_F6);
        auto *fresh = qobject_cast<QPushButton *>(QApplication::focusWidget());
        QVERIFY(fresh && fresh != dest && fresh != source && fresh->isChecked());
        auto *pin = fresh->findChild<QAction *>("pinTab");
        pin->trigger();
        QVERIFY(!move->isEnabled());
        pin->trigger();
        fresh->setFocus();
        QTest::keyClick(fresh, Qt::Key_T);
        review = QApplication::activeModalWidget();
        QVERIFY(review);
        tabs = review->findChild<QComboBox *>("moveDestination");
        tabs->setCurrentIndex(tabs->findData(tabId(source)));
        apply = review->findChild<QPushButton *>("moveApply");
        QTRY_VERIFY(apply->isEnabled());
        QVERIFY(review->findChild<QLabel *>("moveStatus")->text().contains("last pane"));
        if (!capture.isEmpty())
            QVERIFY(review->grab().save(capture + ".merge.png", "PNG"));
        QTest::keyClick(review, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QCOMPARE(strip->findChildren<QPushButton *>().size(), 3);
        move->trigger();
        review = QApplication::activeModalWidget();
        QVERIFY(review);
        tabs = review->findChild<QComboBox *>("moveDestination");
        tabs->setCurrentIndex(tabs->findData(tabId(source)));
        apply = review->findChild<QPushButton *>("moveApply");
        QTRY_VERIFY(apply->isEnabled());
        apply->click();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(input->hasFocus() && from->isAncestorOf(input));
        QCOMPARE(strip->findChildren<QPushButton *>().size(), 2);
        QTest::keyClicks(input, "-home");
        QTRY_COMPARE(input->document()->firstBlock().text(), "moved-first-new-home");
        QCOMPARE(untouched->document()->firstBlock().text(), "original");
        QTRY_VERIFY(notice->text().contains("Pane moved"));
        const auto operation = notice->text().right(32);
        desk->findChild<QPushButton *>("operations")->click();
        auto *ops = QApplication::activeModalWidget();
        auto *inspect = ops->findChild<QPushButton *>("inspectOperation");
        auto *id = ops->findChild<QLineEdit *>("operationId");
        QTRY_VERIFY(id->isEnabled());
        id->setText(operation);
        QTRY_VERIFY(inspect->isEnabled());
        inspect->click();
        auto *details = ops->findChild<QPlainTextEdit *>("operationDetails");
        QTRY_VERIFY(details->toPlainText().contains("Empty tab removed") && details->toPlainText().contains(panes[1]));
        QTest::keyClick(ops, Qt::Key_Escape);
        QTRY_VERIFY(observer->findChild<QWidget *>(tabId(source))->isAncestorOf(privateLeaf));
        QCOMPARE(observer->findChildren<QWidget *>(panes[1]).size(), 1);
    }

    void soleFloat()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        desk->resize(1320, 780);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes.last()));
        auto *leaf = desk->findChild<QWidget *>(panes.last());
        auto *screen = leaf->findChild<QPlainTextEdit *>();
        auto *canvas = leaf->parentWidget();
        QTRY_VERIFY(screen->hasFocus() && screen->testAttribute(Qt::WA_InputMethodEnabled));
        const auto leader = [screen](Qt::Key key) {
            QTest::keyClick(screen, Qt::Key_Space, Qt::ControlModifier);
            QTest::keyClick(screen, key);
        };
        QTest::keyClicks(screen, "root");
        QTRY_COMPARE(screen->document()->firstBlock().text(), "root");
        leader(Qt::Key_T);
        QVERIFY(!QApplication::activeModalWidget());
        QTest::keyClick(screen, Qt::Key_G, Qt::ControlModifier);
        auto *frame = leaf->parentWidget();
        QCOMPARE(frame->objectName(), "paneFloat");
        QVERIFY(screen->hasFocus() && frame->isVisible() && frame->width() < canvas->width());
        const auto initial = frame->geometry();
        leader(Qt::Key_F);
        auto *move = frame->findChild<QToolButton *>("floatMove");
        QTRY_VERIFY(move->hasFocus());
        QTest::keyClick(move, Qt::Key_Right);
        QTest::keyClick(move, Qt::Key_Return);
        const auto saved = frame->geometry();
        QCOMPARE(saved, initial.translated(12, 0));
        leader(Qt::Key_Z);
        QTRY_COMPARE(frame->geometry(), canvas->rect());
        QTest::keyClick(screen, Qt::Key_Escape);
        QCOMPARE(frame->geometry(), saved);
        leader(Qt::Key_N);
        QTRY_VERIFY(!screen->isVisible() && desk->findChild<QLabel *>("allMinimized")->isVisible());
        auto *search = desk->findChild<QPushButton *>("searchTasks");
        search->click();
        auto *dialog = QApplication::activeModalWidget();
        QVERIFY(dialog);
        dialog->findChild<QPushButton *>("searchActions")->click();
        auto *palette = QApplication::activeModalWidget();
        QVERIFY(palette && palette->objectName() == "commandPalette");
        auto *field = palette->findChild<QLineEdit *>("paletteQuery");
        auto *rows = palette->findChild<QTreeWidget *>("paletteRows");
        auto *run = palette->findChild<QPushButton *>("paletteOpen");
        QTRY_VERIFY(rows->topLevelItemCount() > 0);
        field->setText("pane.float");
        QVERIFY(rows->currentItem() && rows->currentItem()->text(2) == "Ctrl+G" && !run->isEnabled());
        field->setText("pane.restoreAll");
        QVERIFY(rows->currentItem() && rows->currentItem()->text(0) == "Restore minimized panes" && run->isEnabled());
        if (!capture.isEmpty())
            QVERIFY(palette->grab().save(capture + ".restore-layer.png", "PNG"));
        QTest::keyClick(field, Qt::Key_Return);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(frame->isVisible() && screen->hasFocus());
        QCOMPARE(frame->geometry(), saved);
        QTest::keyClick(screen, Qt::Key_G, Qt::ControlModifier);
        QTRY_VERIFY(leaf->parentWidget() == canvas && leaf->geometry() == canvas->rect() && screen->hasFocus());
        QTest::keyClicks(screen, "-return");
        QTRY_COMPARE(screen->document()->firstBlock().text(), "root-return");
    }

    void floatingPanes()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        desk->resize(1450, 860);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[2]));
        const auto screen = [&](int i) { return desk->findChild<QWidget *>(panes[i])->findChild<QPlainTextEdit *>(); };
        auto *left = screen(0), *top = screen(1), *bottom = screen(2);
        auto *tab = desk->findChild<QWidget *>("tabs")->findChild<QPushButton *>();
        auto *toggle = tab->findChild<QAction *>("toggleFloat");
        auto *root = qobject_cast<QSplitter *>(left->parentWidget()->parentWidget());
        auto *branch = qobject_cast<QSplitter *>(top->parentWidget()->parentWidget());
        const auto key = [tab](Qt::Key which, Qt::KeyboardModifiers mods = {}) {
            QTest::keyClick(QApplication::focusWidget(), Qt::Key_F6);
            QTRY_VERIFY(tab->hasFocus());
            QTest::keyClick(tab, which, mods);
        };
        const auto chord = Qt::ControlModifier | Qt::ShiftModifier;
        QTRY_VERIFY(left->testAttribute(Qt::WA_InputMethodEnabled) && top->testAttribute(Qt::WA_InputMethodEnabled)
                    && bottom->testAttribute(Qt::WA_InputMethodEnabled));
        root->setSizes({530, 470});
        branch->setSizes({450, 550});
        const auto columns = root->sizes(), rows = branch->sizes();
        const auto leader = [](Qt::Key key) {
            auto *focused = QApplication::focusWidget();
            QTest::keyClick(focused, Qt::Key_Space, Qt::ControlModifier);
            QTest::keyClick(focused, key);
        };
        left->setFocus();
        leader(Qt::Key_E);
        auto *review = QApplication::activeModalWidget();
        QVERIFY(review && review->objectName() == "dividerReview");
        review->findChild<QPushButton *>("dividerApply")->click();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(left->hasFocus() && root->sizes()[0] > columns[0]);
        leader(Qt::Key_U);
        QTRY_COMPARE(root->sizes(), columns);
        leader(Qt::Key_T);
        review = QApplication::activeModalWidget();
        QVERIFY(review && review->findChild<QPushButton *>("moveApply"));
        QTest::keyClick(review, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(left->hasFocus());
        leader(Qt::Key_M);
        QTRY_VERIFY(top->hasFocus() && !left->isVisible());
        leader(Qt::Key_R);
        QTRY_VERIFY(left->isVisible() && top->hasFocus());
        left->setFocus();
        QTest::keyClicks(left, "untouched");
        QTRY_COMPARE(left->document()->firstBlock().text(), "untouched");
        QTest::keyClick(left, Qt::Key_S, chord);
        QTest::keyClick(left, Qt::Key_Left, Qt::ShiftModifier);
        QCOMPARE(left->textCursor().selectedText(), "d");
        bottom->setFocus();
        QTest::keyClicks(bottom, "draft");
        QTRY_COMPARE(bottom->document()->firstBlock().text(), "draft");
        key(Qt::Key_F);
        auto *floating = bottom->parentWidget()->parentWidget();
        QTRY_COMPARE(floating->objectName(), "paneFloat");
        auto *handle = floating->findChild<QToolButton *>("floatMove");
        auto *corner = floating->findChild<QToolButton *>("floatResize");
        QVERIFY(floating->isVisible() && bottom->hasFocus() && !branch->handle(1)->isVisible());
        QVERIFY(handle && corner && toggle->text().startsWith("Dock"));
        auto observer = makeDesk({}, true);
        observer->resize(1450, 860);
        observer->show();
        QVERIFY(QTest::qWaitForWindowActive(observer.get()));
        QTRY_VERIFY(observer->findChild<QWidget *>(panes[2]));
        auto *observed = observer->findChild<QWidget *>(panes[2]);
        QVERIFY(qobject_cast<QSplitter *>(observed->parentWidget()));
        observed->findChild<QAction *>("floatFromPane")->trigger();
        QTRY_COMPARE(observed->parentWidget()->objectName(), "paneFloat");
        QVERIFY(!observed->focusProxy()->testAttribute(Qt::WA_InputMethodEnabled));
        observer->close();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        bottom->setFocus();
        auto *canvas = floating->parentWidget();
        const auto start = floating->geometry();
        key(Qt::Key_F, Qt::ShiftModifier);
        QTRY_VERIFY(handle->hasFocus());
        QTest::keyClick(handle, Qt::Key_Left);
        QTest::keyClick(handle, Qt::Key_Down);
        QTest::keyClick(handle, Qt::Key_Right, Qt::ShiftModifier);
        QCOMPARE(floating->geometry(), start.adjusted(-12, 12, 0, 12));
        QTest::keyClick(handle, Qt::Key_Return);
        QVERIFY(bottom->hasFocus());
        QApplication::clipboard()->setText("-paste");
        QTest::keyClick(bottom, Qt::Key_V, chord);
        QTRY_COMPARE(bottom->document()->firstBlock().text(), "draft-paste");
        QTest::keyClick(bottom, Qt::Key_F, chord);
        auto *query = bottom->parentWidget()->findChild<QLineEdit *>("findQuery");
        QVERIFY(query && query->hasFocus());
        query->setText("paste");
        QTRY_COMPARE(bottom->textCursor().selectedText(), "paste");
        QTest::keyClick(query, Qt::Key_Escape);
        QTest::keyClick(bottom, Qt::Key_Escape);
        const auto prior = floating->geometry();
        const auto drag = [](QWidget *grip, QPoint point, QPoint delta, bool cancel) {
            const auto destination = grip->mapToGlobal(point) + delta;
            QTest::mousePress(grip, Qt::LeftButton, {}, point);
            QTest::mouseMove(grip, grip->mapFromGlobal(destination));
            if (cancel)
                QTest::keyClick(grip, Qt::Key_Escape);
            QTest::mouseRelease(grip, Qt::LeftButton, {}, grip->mapFromGlobal(destination));
        };
        drag(handle, handle->rect().center(), {50, 70}, true);
        QCOMPARE(floating->geometry(), prior);
        drag(handle, handle->rect().center(), {50, 70}, false);
        QCOMPARE(floating->geometry(), prior.translated(50, 70));
        drag(corner, corner->rect().center(), {70, 30}, false);
        QCOMPARE(floating->size(), prior.size() + QSize(70, 30));
        const auto expanded = floating->geometry();
        drag(floating, {2, floating->height() / 2}, {-23, 0}, false);
        QCOMPARE(floating->geometry(), expanded.adjusted(-23, 0, 0, 0));
        drag(handle, handle->rect().center(), {1000, 1000}, false);
        QCOMPARE(floating->geometry().bottomRight(), canvas->rect().bottomRight());
        drag(handle, handle->rect().center(), {-140, -80}, false);
        const auto saved = floating->geometry();
        bottom->setFocus();
        key(Qt::Key_Z);
        QCOMPARE(floating->geometry(), canvas->rect());
        QVERIFY(!left->isVisible() && !top->isVisible());
        QTest::keyClick(bottom, Qt::Key_Escape);
        QCOMPARE(floating->geometry(), saved);
        QVERIFY(left->isVisible() && top->isVisible());
        top->setFocus();
        QTest::keyClicks(top, "neighbor");
        QTRY_COMPARE(top->document()->firstBlock().text(), "neighbor");
        key(Qt::Key_F);
        auto *second = top->parentWidget()->parentWidget();
        QVERIFY(second != floating && second->objectName() == "paneFloat");
        left->setFocus();
        QVERIFY(toggle->isEnabled());
        key(Qt::Key_F);
        auto *third = left->parentWidget()->parentWidget();
        QCOMPARE(third->objectName(), "paneFloat");
        QVERIFY(!root->isVisible() && third->isVisible() && left->hasFocus());
        QCOMPARE(left->textCursor().selectedText(), "d");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".all-floats.png", "PNG"));
        top->setFocus();
        const auto overlap = second->geometry().intersected(floating->geometry()).center();
        QVERIFY(second->isAncestorOf(canvas->childAt(overlap)));
        bottom->setFocus();
        QVERIFY(floating->isAncestorOf(canvas->childAt(overlap)));
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".floats.png", "PNG"));
        key(Qt::Key_N);
        QVERIFY(!floating->isVisible() && second->isVisible());
        key(Qt::Key_U);
        QTRY_VERIFY(floating->isVisible());
        QCOMPARE(floating->geometry(), saved);
        bottom->setFocus();
        desk->resize(590, 630);
        QTRY_VERIFY(bottom->isVisible() && !left->isVisible() && !top->isVisible());
        QCOMPARE(floating->geometry(), canvas->rect());
        auto *next = desk->findChild<QToolButton *>("pane.next");
        next->click();
        QTRY_VERIFY(left->isVisible() && !bottom->isVisible());
        next->click();
        QTRY_VERIFY(top->isVisible() && !left->isVisible());
        desk->resize(1450, 860);
        QTRY_VERIFY(bottom->isVisible() && top->isVisible() && left->isVisible());
        QCOMPARE(floating->geometry(), saved);
        key(Qt::Key_N, Qt::ShiftModifier);
        auto *list = desk->findChild<QToolButton *>("minimizedList");
        QTRY_VERIFY(list && list->hasFocus());
        for (auto *action : list->menu()->actions()) {
            if (action->text().startsWith(panes[2].left(6))) {
                action->trigger();
                break;
            }
        }
        QTRY_VERIFY(bottom->hasFocus() && !top->isVisible() && !left->isVisible());
        key(Qt::Key_Z);
        QCOMPARE(floating->geometry(), canvas->rect());
        key(Qt::Key_U);
        QTRY_VERIFY(top->isVisible() && left->isVisible() && bottom->isVisible());
        QCOMPARE(floating->geometry(), saved);
        third->findChild<QToolButton *>("floatDock")->click();
        QVERIFY(left->hasFocus() && left->parentWidget()->parentWidget() == root);
        second->findChild<QToolButton *>("floatDock")->click();
        QVERIFY(top->hasFocus() && top->parentWidget()->parentWidget() == branch);
        bottom->setFocus();
        key(Qt::Key_F);
        QTRY_COMPARE(root->sizes(), columns);
        QCOMPARE(branch->sizes(), rows);
        QCOMPARE(left->textCursor().selectedText(), "d");
        key(Qt::Key_F);
        auto *lifted = bottom->parentWidget()->parentWidget();
        desk->findChild<QPushButton *>("splitPane")->click();
        auto *dialog = QApplication::activeModalWidget();
        QVERIFY(dialog && dialog->findChild<QLabel *>("splitTarget")->text().contains(panes[2]));
        dialog->findChild<QToolButton *>("left")->click();
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QVERIFY(bottom->hasFocus() && lifted->isVisible());
        QProcess cli;
        const auto program = QCoreApplication::applicationDirPath() + "/gentrix";
        cli.start(program, {"arrange", tabId(tab), "3", "rotate"});
        QVERIFY(cli.waitForFinished(3000) && !cli.exitCode());
        QTRY_COMPARE(qobject_cast<QSplitter *>(left->parentWidget()->parentWidget())->orientation(), Qt::Vertical);
        QVERIFY(lifted->isVisible() && bottom->parentWidget()->parentWidget() == lifted);
        cli.start(program, {"split", panes[2], "right", "4", "--", "/bin/cat"});
        QVERIFY(cli.waitForFinished(3000) && !cli.exitCode());
        QTRY_VERIFY(qobject_cast<QSplitter *>(bottom->parentWidget()->parentWidget()));
        QTRY_VERIFY(bottom->hasFocus());
        QTest::keyClicks(bottom, "-after");
        QTRY_COMPARE(bottom->document()->firstBlock().text(), "draft-paste-after");
        QCOMPARE(left->textCursor().selectedText(), "d");
    }

    void minimizedPanes()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        desk->resize(1420, 800);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes.last()));
        const auto screen = [&](int i) { return desk->findChild<QWidget *>(panes[i])->findChild<QPlainTextEdit *>(); };
        auto *first = screen(0);
        auto *tab = desk->findChild<QWidget *>("tabs")->findChild<QPushButton *>();
        auto *split = desk->findChild<QPushButton *>("splitPane");
        auto *park = desk->findChild<QPushButton *>("parkTab");
        QTRY_VERIFY(first->testAttribute(Qt::WA_InputMethodEnabled));
        first->setFocus();
        QTest::keyClicks(first, "draft");
        QTRY_COMPARE(first->document()->firstBlock().text(), "draft");
        const auto key = [&desk](Qt::Key which, Qt::KeyboardModifiers mods = {}) {
            auto *current = desk->findChild<QWidget *>("tabs")->findChild<QPushButton *>();
            QTest::keyClick(QApplication::focusWidget(), Qt::Key_F6);
            QTRY_VERIFY(current->hasFocus());
            QTest::keyClick(current, which, mods);
        };
        if (panes.size() == 1) {
            key(Qt::Key_N);
            auto *list = desk->findChild<QToolButton *>("minimizedList");
            QTRY_VERIFY(list && list->hasFocus() && !first->isVisible());
            QVERIFY(!split->isEnabled() && park->isEnabled());
            QTest::keyClicks(list, "ignored");
            park->click();
            QTRY_VERIFY(QApplication::activeModalWidget());
            auto *approve = QApplication::activeModalWidget()->findChild<QPushButton *>("parkConfirm");
            QTRY_VERIFY(approve->isEnabled());
            approve->click();
            auto *shelf = desk->findChild<QPushButton *>("parkedShelf");
            QTRY_VERIFY(shelf->isVisible() && shelf->isEnabled() && !list->isVisible());
            shelf->click();
            QTRY_VERIFY(QApplication::activeModalWidget());
            auto *recover = QApplication::activeModalWidget()->findChild<QPushButton *>("shelfRecover");
            QTRY_VERIFY(recover->isEnabled());
            recover->click();
            QTRY_VERIFY(list->isVisible() && !first->isVisible() && !split->isEnabled());
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            key(Qt::Key_U);
            QTRY_VERIFY(first->hasFocus() && first->testAttribute(Qt::WA_InputMethodEnabled));
            QVERIFY(split->isEnabled());
            QTest::keyClicks(first, "restored");
            QTRY_COMPARE(first->document()->firstBlock().text(), "draftrestored");
            return;
        }
        auto *top = screen(1), *bottom = screen(2);
        auto *root = qobject_cast<QSplitter *>(first->parentWidget()->parentWidget());
        auto *branch = qobject_cast<QSplitter *>(top->parentWidget()->parentWidget());
        root->setSizes({520, 480});
        branch->setSizes({410, 590});
        const auto columns = root->sizes(), rows = branch->sizes();
        QTRY_VERIFY(top->toPlainText().contains("ready"));
        QTest::keyClick(first, Qt::Key_S, Qt::ControlModifier | Qt::ShiftModifier);
        QTest::keyClick(first, Qt::Key_Left, Qt::ShiftModifier);
        QCOMPARE(first->textCursor().selectedText(), "t");
        bottom->setFocus();
        QTest::keyClicks(bottom, "low");
        QTRY_COMPARE(bottom->document()->firstBlock().text(), "low");
        key(Qt::Key_Z);
        QVERIFY(tab->text().contains("Zoomed"));
        key(Qt::Key_N);
        auto *tray = desk->findChild<QWidget *>("minimizedPanes");
        auto *list = tray->findChild<QToolButton *>("minimizedList");
        auto *move = tray->findChild<QToolButton *>("movePaneTray");
        auto *all = tray->findChild<QToolButton *>("restorePanes");
        QVERIFY(tray && list && move && all);
        QTRY_VERIFY(first->hasFocus() && top->isVisible() && !bottom->isVisible());
        QVERIFY(!tab->text().contains("Zoomed") && !branch->handle(1)->isVisible());
        QCOMPARE(first->textCursor().selectedText(), "t");
        QCOMPARE(list->menu()->actions().size(), 1);
        QVERIFY(list->menu()->actions().first()->text().startsWith(panes[2].left(6)));
        move->setFocus();
        QTest::keyClick(move, Qt::Key_Left);
        QTest::keyClick(move, Qt::Key_Up);
        QCOMPARE(tray->pos(), QPoint(0, 0));
        QVERIFY(root->mapTo(tray->parentWidget(), QPoint()).y() >= tray->height());
        const auto drop = move->mapFrom(tray->parentWidget(), tray->parentWidget()->rect().bottomRight() - QPoint(30, 30));
        QTest::mousePress(move, Qt::LeftButton);
        QTest::mouseMove(move, drop);
        QTest::mouseRelease(move, Qt::LeftButton, {}, drop);
        QCOMPARE(tray->geometry().bottomRight(), tray->parentWidget()->rect().bottomRight());
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".minimize.png", "PNG"));
        auto other = makeDesk({}, true);
        other->resize(1420, 800);
        other->show();
        QVERIFY(QTest::qWaitForWindowActive(other.get()));
        QTRY_VERIFY(other->findChild<QWidget *>(panes[2]));
        for (const auto &pane : panes)
            QVERIFY(other->findChild<QWidget *>(pane)->isVisible());
        other->close();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        top->setFocus();
        key(Qt::Key_N, Qt::ShiftModifier);
        QTRY_VERIFY(list->hasFocus() && !first->isVisible() && !top->isVisible() && !bottom->isVisible());
        QCOMPARE(list->menu()->actions().size(), 3);
        QVERIFY(!split->isEnabled() && park->isEnabled());
        QSignalSpy titles(top, &QWidget::windowTitleChanged);
        QElapsedTimer burst;
        burst.start();
        QFile signal("finish");
        QVERIFY(signal.open(QIODevice::WriteOnly));
        QCOMPARE(signal.write("x"), 1);
        signal.close();
        QTRY_VERIFY(list->text().contains("to check"));
        const auto finished = [&] {
            for (auto *action : list->menu()->actions())
                if (action->text().startsWith(panes[1].left(6)))
                    return action->text().contains("Finished");
            return false;
        };
        QTRY_VERIFY(finished());
        QCOMPARE(top->windowTitle(), "done");
        QVERIFY(titles.count() <= 1 + burst.elapsed() / 250);
        QVERIFY(top->toPlainText().contains("ready") && !top->toPlainText().contains("complete"));
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".minimize-all.png", "PNG"));
        desk->resize(590, 620);
        QTRY_VERIFY(tray->width() <= tray->parentWidget()->width());
        QCOMPARE(list->menu()->actions().size(), 3);
        desk->findChild<QPushButton *>("searchTasks")->click();
        auto *dialog = QApplication::activeModalWidget();
        QVERIFY(dialog);
        dialog->findChild<QLineEdit *>("searchQuery")->setText(panes[2]);
        auto *jump = dialog->findChild<QPushButton *>("searchJump");
        QTRY_VERIFY(jump->isEnabled() && dialog->findChild<QPlainTextEdit *>("searchPreview")->toPlainText().contains(panes[2]));
        jump->click();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(bottom->hasFocus() && !first->isVisible() && !top->isVisible());
        QCOMPARE(list->menu()->actions().size(), 2);
        QTest::keyClicks(bottom, "back");
        QTRY_COMPARE(bottom->document()->firstBlock().text(), "lowback");
        QTest::mouseClick(all, Qt::LeftButton);
        QTRY_VERIFY(!tray->isVisible() && bottom->hasFocus());
        desk->resize(1420, 800);
        QTRY_VERIFY(first->isVisible() && top->isVisible() && bottom->isVisible());
        QCOMPARE(root->sizes(), columns);
        QCOMPARE(branch->sizes(), rows);
        QCOMPARE(first->textCursor().selectedText(), "t");
        QTRY_VERIFY(top->toPlainText().contains("complete"));
        QVERIFY(top->toPlainText().contains("line-191") && !top->toPlainText().contains("ready"));
        key(Qt::Key_N);
        QProcess cli;
        cli.start(QCoreApplication::applicationDirPath() + "/gentrix", {"split", panes[2], "below", "3", "--", "/bin/cat"});
        QVERIFY(cli.waitForFinished(3000) && !cli.exitCode());
        const auto added = QString::fromUtf8(cli.readAllStandardOutput().trimmed());
        QTRY_VERIFY(desk->findChild<QWidget *>(added));
        QVERIFY(!bottom->isVisible());
        QCOMPARE(list->menu()->actions().size(), 1);
        list->menu()->actions().first()->trigger();
        QTRY_VERIFY(bottom->isVisible() && bottom->hasFocus());
        QTest::keyClicks(bottom, "again");
        QTRY_COMPARE(bottom->document()->firstBlock().text(), "lowbackagain");
        QCOMPARE(first->textCursor().selectedText(), "t");
    }

    void stackedPanes()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1420, 860);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[2]));
        auto screen = [&](int i) { return desk->findChild<QWidget *>(panes[i])->findChild<QPlainTextEdit *>(); };
        auto *left = screen(0), *top = screen(1), *bottom = screen(2);
        auto *root = qobject_cast<QSplitter *>(left->parentWidget()->parentWidget());
        auto *branch = qobject_cast<QSplitter *>(top->parentWidget()->parentWidget());
        auto *tab = desk->findChild<QWidget *>("tabs")->findChild<QPushButton *>();
        auto *balance = tab->findChild<QAction *>("balanceSplits");
        QTRY_VERIFY(left->isVisible() && top->isVisible() && bottom->isVisible());
        QTRY_VERIFY(bottom->testAttribute(Qt::WA_InputMethodEnabled));
        root->setSizes({580, 420});
        branch->setSizes({350, 650});
        const auto columns = root->sizes(), rows = branch->sizes();
        left->setFocus();
        QTest::keyClicks(left, "left");
        QTRY_COMPARE(left->document()->firstBlock().text(), "left");
        const auto chord = Qt::ControlModifier | Qt::ShiftModifier;
        QTest::keyClick(left, Qt::Key_S, chord);
        QTest::keyClick(left, Qt::Key_Left, Qt::ShiftModifier);
        QCOMPARE(left->textCursor().selectedText(), "t");
        bottom->setFocus();
        QTest::keyClicks(bottom, "low");
        QTRY_COMPARE(bottom->document()->firstBlock().text(), "low");
        const auto icon = [tab] { return tab->icon().pixmap(36, 24).toImage(); };
        const auto original = icon();
        QTest::mouseClick(desk->findChild<QPushButton *>("splitPane"), Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        QTest::mouseClick(dialog->findChild<QToolButton *>("right"), Qt::LeftButton);
        desk->resize(590, 630);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *pager = desk->findChild<QWidget *>("panePager");
        QVERIFY(pager && pager->isVisible());
        auto *label = pager->findChild<QLabel *>();
        auto *next = pager->findChild<QToolButton *>("pane.next");
        auto *previous = pager->findChild<QToolButton *>("pane.previous");
        QCOMPARE(desk->width(), 590);
        QTRY_VERIFY(bottom->hasFocus() && bottom->isVisible() && !top->isVisible() && !left->isVisible());
        QCOMPARE(label->text(), "Pane 3 of 3");
        QVERIFY(!root->handle(1)->isVisible() && !branch->handle(1)->isVisible());
        QCOMPARE(original, icon());
        QVERIFY(!balance->isEnabled());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".stacked.png", "PNG"));
        QTest::mouseClick(next, Qt::LeftButton);
        QVERIFY(left->hasFocus() && !bottom->isVisible() && !top->isVisible());
        QVERIFY(!root->handle(1)->isVisible());
        QCOMPARE(left->textCursor().selectedText(), "t");
        QVERIFY(icon() != original);
        QTest::mouseClick(previous, Qt::LeftButton);
        QVERIFY(bottom->hasFocus() && !left->isVisible());
        auto leader = [](QWidget *target, Qt::Key key) {
            QTest::keyClick(target, Qt::Key_Space, Qt::ControlModifier);
            QTest::keyClick(target, key);
        };
        leader(bottom, Qt::Key_BracketLeft);
        QVERIFY(top->hasFocus() && !left->isVisible() && !bottom->isVisible());
        QTest::keyClicks(top, "high");
        leader(top, Qt::Key_BracketRight);
        QVERIFY(bottom->hasFocus() && !top->isVisible());
        desk->resize(1420, 860);
        QTRY_VERIFY(!pager->isVisible() && top->isVisible() && left->isVisible());
        QVERIFY(bottom->hasFocus() && balance->isEnabled());
        QCOMPARE(root->sizes(), columns);
        QCOMPARE(branch->sizes(), rows);
        QCOMPARE(icon(), original);
        leader(bottom, Qt::Key_Z);
        QVERIFY(tab->text().contains("Zoomed"));
        desk->resize(590, 630);
        QTRY_VERIFY(pager->isVisible());
        QTest::mouseClick(previous, Qt::LeftButton);
        desk->resize(1420, 860);
        QTRY_VERIFY(!pager->isVisible() && top->hasFocus() && !left->isVisible() && !bottom->isVisible());
        QVERIFY(tab->text().contains("Zoomed"));
        QTest::keyClick(top, Qt::Key_Escape);
        QTRY_VERIFY(left->isVisible() && bottom->isVisible());
        desk->resize(590, 630);
        QTRY_VERIFY(pager->isVisible());
        QProcess client;
        client.start(QCoreApplication::applicationDirPath() + "/gentrix",
                     {"split", panes[0], "below", "3", "--", "/bin/cat"});
        QVERIFY(client.waitForFinished(3000) && !client.exitCode());
        const auto added = QString::fromUtf8(client.readAllStandardOutput()).trimmed();
        QTRY_VERIFY(desk->findChild<QWidget *>(added));
        QCOMPARE(label->text(), "Pane 3 of 4");
        QVERIFY(top->hasFocus() && !bottom->isVisible() && !left->isVisible());
        auto *reader = desk->findChild<QWidget *>(added)->findChild<QPlainTextEdit *>();
        QVERIFY(!reader->isVisible());
        QTest::mouseClick(previous, Qt::LeftButton);
        QTRY_VERIFY(reader->isVisible() && reader->hasFocus() && !reader->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::mouseClick(next, Qt::LeftButton);
        QTRY_VERIFY(top->hasFocus());
        desk->resize(1420, 860);
        QTRY_VERIFY(top->isVisible() && left->isVisible() && bottom->isVisible() && reader->isVisible());
        QCOMPARE(left->textCursor().selectedText(), "t");
        QCOMPARE(root->sizes(), columns);
        QCOMPARE(branch->sizes(), rows);
        QTest::keyClicks(top, "safe");
        QTRY_COMPARE(top->document()->firstBlock().text(), "highsafe");
    }

    static void checkPanelGestures(QWidget *desk, QSlider *navigation, QWidget *inspector, QWidget *origin)
    {
        auto *changes = desk->findChild<QPushButton *>("changes");
        auto *files = desk->findChild<QPushButton *>("files");
        auto *width = inspector->findChild<QSlider *>("changesWidth");
        QVERIFY(width && changes && files);
        const auto before = desk->size();
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        desk->resize(1480, 720);
        const int changesDefault = width->value();
        for (auto layout : {Qt::RightToLeft, Qt::LeftToRight}) {
            desk->setLayoutDirection(layout);
            QCOMPARE(desk->findChild<QToolButton *>("toggleRail")->text(), layout == Qt::RightToLeft ? "›" : "‹");
            for (auto *handle : {navigation, width}) {
                auto *panel = handle->parentWidget();
                const bool growsRight = (layout == Qt::LeftToRight) == (handle == navigation);
                QTRY_COMPARE(handle->x() > panel->width() / 2, growsRight);
                const QPoint move(growsRight ? 28 : -28, 0);
                const auto initial = handle->value();
                auto *accessible = QAccessible::queryAccessibleInterface(handle);
                QVERIFY(accessible && accessible->text(QAccessible::Name).contains(handle == width ? "Changes" : "navigation"));
                auto *value = accessible->valueInterface();
                QVERIFY(value && value->minimumValue().toInt() == handle->minimum() && value->maximumValue().toInt() == handle->maximum());
                handle->setFocus();
                QTest::keyClick(handle, growsRight ? Qt::Key_Right : Qt::Key_Left);
                QCOMPARE(panel->width(), initial + handle->singleStep());
                QCOMPARE(value->currentValue().toInt(), panel->width());
                QTest::keyClick(handle, growsRight ? Qt::Key_Left : Qt::Key_Right);
                QCOMPARE(panel->width(), initial);
                origin->setFocus();
                for (auto end : {QEvent::KeyPress, QEvent::UngrabMouse, QEvent::TouchCancel, QEvent::WindowDeactivate}) {
                    QTest::mousePress(handle, Qt::LeftButton);
                    QTest::mouseMove(handle, handle->rect().center() + move);
                    QTRY_COMPARE(panel->width(), initial + 28);
                    if (end == QEvent::KeyPress) QTest::keyClick(handle, Qt::Key_Escape);
                    else {
                        QEvent event(end);
                        QApplication::sendEvent(handle, &event);
                    }
                    QTest::mouseRelease(handle, Qt::LeftButton, {}, handle->rect().center() + move);
                    QVERIFY(inspector->isVisible() && origin->hasFocus());
                    QCOMPARE(panel->width(), initial);
                }
                QTest::mousePress(handle, Qt::LeftButton);
                QTest::mouseRelease(handle, Qt::LeftButton, {}, handle->rect().center() + move);
                QCOMPARE(panel->width(), initial + 28);
                QTest::mouseDClick(handle, Qt::LeftButton);
                QCOMPARE(panel->width(), initial);
            }
            width->setFocus();
            QTest::keyClick(width, Qt::Key_End);
            const int preferred = width->maximum();
            QTRY_COMPARE(inspector->width(), preferred);
            desk->resize(610, 640);
            QTRY_VERIFY(!navigation->isVisible() && inspector->width() < preferred);
            QCOMPARE(width->value(), preferred);
            desk->resize(1480, 720);
            QTRY_VERIFY(navigation->isVisible() && inspector->width() == preferred);
            files->click();
            const auto filesDefault = width->value();
            QVERIFY(width->accessibleName().contains("Files") && filesDefault != changesDefault);
            QTest::keyClick(width, layout == Qt::LeftToRight ? Qt::Key_Left : Qt::Key_Right);
            QCOMPARE(width->value(), filesDefault + width->singleStep());
            QTest::mousePress(width, Qt::LeftButton);
            QTest::mouseMove(width, width->rect().center() + QPoint(layout == Qt::LeftToRight ? -45 : 45, 0));
            QTRY_COMPARE(width->value(), filesDefault + width->singleStep() + 45);
            changes->click();
            QTest::mouseRelease(width, Qt::LeftButton);
            QCOMPARE(width->value(), preferred);
            files->click();
            QCOMPARE(width->value(), filesDefault + width->singleStep());
            QTest::mouseDClick(width, Qt::LeftButton);
            QCOMPARE(width->value(), filesDefault);
            if (layout == Qt::RightToLeft && !capture.isEmpty())
                QVERIFY(desk->grab().save(capture + ".rtl-panels.png", "PNG"));
            changes->click();
            QCOMPARE(width->value(), preferred);
            QTest::mouseDClick(width, Qt::LeftButton);
            QCOMPARE(width->value(), changesDefault);
        }
        desk->unsetLayoutDirection();
        desk->resize(before);
    }

    void spaceVisits()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1260, 720);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *rail = desk->findChild<QListWidget *>("spaceList");
        auto *back = desk->findChild<QPushButton *>("navigateBack");
        auto *forward = desk->findChild<QPushButton *>("navigateForward");
        auto *notice = desk->findChild<QLabel *>("workspaceNotice");
        QTRY_VERIFY(rail->count() == 3 && rail->isEnabled());
        auto *left = desk->findChild<QWidget *>(panes[1]);
        auto *right = desk->findChild<QWidget *>(panes[2])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(left->isVisible() && right->testAttribute(Qt::WA_InputMethodEnabled));
        right->setFocus();
        QTest::keyClicks(right, "echo $$ rail-");
        QTRY_VERIFY(right->toPlainText().contains("rail-"));
        QTest::keyClick(right, Qt::Key_Space, Qt::ControlModifier);
        QTest::keyClick(right, Qt::Key_Z);
        QVERIFY(!left->isVisible() && right->hasFocus());
        QTest::keyClick(right, Qt::Key_S, Qt::ControlModifier | Qt::ShiftModifier);
        QTest::keyClick(right, Qt::Key_Left, Qt::ShiftModifier);
        QCOMPARE(right->textCursor().selectedText(), "-");
        const auto click = [rail](int i) {
            QTest::mouseClick(rail->viewport(), Qt::LeftButton, {}, rail->visualItemRect(rail->item(i)).center());
        };
        rail->setFocus();
        QTest::keyClick(rail, Qt::Key_Down);
        QVERIFY(!back->isEnabled() && !forward->isEnabled());
        QTest::keyClick(rail, Qt::Key_Return);
        auto *launcher = desk->findChild<QWidget *>("spaceLauncher");
        QVERIFY(launcher && launcher->isVisible() && back->isEnabled() && !forward->isEnabled());
        click(1);
        back->click();
        QTRY_VERIFY(right->hasFocus() && forward->isEnabled());
        QVERIFY(!left->isVisible() && !back->isEnabled());
        QCOMPARE(right->textCursor().selectedText(), "-");
        click(0);
        QVERIFY(forward->isEnabled() && !back->isEnabled());
        forward->click();
        QTRY_VERIFY(launcher->isVisible() && rail->item(1)->isSelected() && back->isEnabled());
        click(2);
        QVERIFY(rail->item(2)->isSelected() && !forward->isEnabled());
        back->click();
        QTRY_VERIFY(rail->item(1)->isSelected() && forward->isEnabled());
        click(0);
        QVERIFY(right->hasFocus() && !forward->isEnabled());
        // The origin was the launcher, not whatever process appears next.
        QProcess client;
        client.start(QCoreApplication::applicationDirPath() + "/gentrix",
                     {"open", "--space", rail->item(1)->data(Qt::UserRole).toString(), "--", "/bin/cat"});
        QVERIFY(client.waitForFinished(3000) && !client.exitCode());
        QTRY_VERIFY(!rail->item(1)->text().contains("Empty") && back->isEnabled());
        QVERIFY(!forward->isEnabled());
        back->click();
        QTRY_VERIFY(notice->isVisible() && notice->text().contains("no longer empty"));
        QVERIFY(rail->item(0)->isSelected() && right->hasFocus() && !left->isVisible());
        QCOMPARE(right->textCursor().selectedText(), "-");
        if (const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE"); !capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".rail-return.png", "PNG"));
        QTest::keyClick(right, Qt::Key_Escape);
        QTest::keyClicks(right, "return > proof");
        QTest::keyClick(right, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("proof"));
    }

    void privateRail()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes.last()));
        auto *screen = desk->findChild<QWidget *>(panes.last())->findChild<QPlainTextEdit *>();
        auto *rail = desk->findChild<QWidget *>("workspaceRail");
        auto *size = desk->findChild<QSlider *>("railWidth");
        auto *toggle = desk->findChild<QToolButton *>("toggleRail");
        auto *place = desk->findChild<QLabel *>("compactPlace");
        auto *more = desk->findChild<QToolButton *>("workspaceActions");
        auto *list = desk->findChild<QListWidget *>("spaceList");
        QTRY_VERIFY(screen && screen->testAttribute(Qt::WA_InputMethodEnabled));
        QVERIFY(rail && size && toggle && place && more && list);
        QVERIFY(rail->isVisible() && !place->isVisible());
        auto *changes = desk->findChild<QPushButton *>("changes");
        QVERIFY(changes && changes->isEnabled());
        changes->click();
        auto *inspector = desk->findChild<QWidget *>("changesPanel");
        QVERIFY(inspector && inspector->isVisible());
        QVERIFY(inspector->findChild<QLabel *>("changesSource")->text().contains("No saved project"));
        QVERIFY(!inspector->findChild<QCheckBox *>("inspectorPin")->isEnabled());
        QVERIFY(!inspector->findChild<QTreeWidget *>("workingRows"));
        checkPanelGestures(desk.get(), size, inspector, screen);
        if (QTest::currentTestFailed()) return;
        inspector->findChild<QPushButton *>("changesClose")->click();
        QTRY_VERIFY(!inspector->isVisible());
        const auto initial = rail->width();
        size->setFocus();
        QTest::keyClick(size, Qt::Key_Right);
        QCOMPARE(rail->width(), initial + 12);
        screen->setFocus();
        QTest::keyClicks(screen, "draft");
        QTRY_COMPARE(screen->document()->firstBlock().text(), "draft");
        QTest::mousePress(size, Qt::LeftButton);
        QTest::mouseMove(size, size->rect().center() + QPoint(36, 0));
        QTRY_COMPARE(rail->width(), initial + 48);
        QTest::keyClick(size, Qt::Key_Escape);
        QTest::mouseRelease(size, Qt::LeftButton);
        QCOMPARE(rail->width(), initial + 12);
        QVERIFY(screen->hasFocus());
        QTest::mousePress(size, Qt::LeftButton);
        QTest::mouseRelease(size, Qt::LeftButton, {}, size->rect().center() + QPoint(30, 0));
        const int customized = initial + 42;
        QCOMPARE(rail->width(), customized);
        QVERIFY(screen->hasFocus());
        auto fold = [screen] {
            QTest::keyClick(screen, Qt::Key_Space, Qt::ControlModifier);
            QTest::keyClick(screen, Qt::Key_S);
        };
        fold();
        QVERIFY(!rail->isVisible() && place->isVisible() && screen->hasFocus());
        QVERIFY(place->text().startsWith("Local · ") && place->text().endsWith("Home"));
        QProcess cli;
        cli.start(QCoreApplication::applicationDirPath() + "/gentrix", {"space-new", "While hidden"});
        QVERIFY(cli.waitForFinished(3000) && !cli.exitCode());
        QTRY_COMPARE(list->count(), 2);
        QVERIFY(!rail->isVisible() && screen->hasFocus());
        changes->click();
        QVERIFY(changes->isChecked() && inspector->isVisible());
        auto other = makeDesk({}, true);
        other->show();
        QVERIFY(QTest::qWaitForWindowActive(other.get()));
        QTRY_VERIFY(other->findChild<QWidget *>(panes.last()));
        auto *second = other->findChild<QWidget *>("workspaceRail");
        QVERIFY(second->isVisible() && second->width() == initial);
        QVERIFY(!other->findChild<QPushButton *>("changes")->isChecked() && !other->findChild<QWidget *>("changesPanel"));
        other->close();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        changes->click();
        QVERIFY(!inspector->isVisible());
        screen->setFocus();
        QTest::mouseClick(toggle, Qt::LeftButton);
        QVERIFY(rail->isVisible() && screen->hasFocus());
        QCOMPARE(rail->width(), customized);
        QVERIFY(list->item(1)->text().startsWith("While hidden"));
        list->setFocus();
        QTest::keyClick(list, Qt::Key_Down);
        QCOMPARE(list->currentRow(), 1);
        QVERIFY(list->item(0)->isSelected() && !list->item(1)->isSelected() && screen->isVisible());
        auto *table = QAccessible::queryAccessibleInterface(list)->tableInterface();
        QVERIFY(table && table->cellAt(1, 0)->state().focused && table->cellAt(0, 0)->state().selected);
        QTest::keyPress(list, Qt::Key_Return);
        QTest::keyClick(list, Qt::Key_Home);
        QTest::keyClick(list, Qt::Key_End);
        QTest::keyRelease(list, Qt::Key_Return);
        QVERIFY(list->hasFocus() && screen->isVisible() && list->currentRow() == 1);
        QTest::keyPress(list, Qt::Key_Return);
        cli.start(QCoreApplication::applicationDirPath() + "/gentrix", {"space-new", "While exploring"});
        QVERIFY(cli.waitForFinished(3000) && !cli.exitCode());
        QTRY_COMPARE(list->count(), 3);
        QVERIFY(list->hasFocus() && list->currentRow() == 1 && list->item(0)->isSelected());
        const auto detail = table->cellAt(1, 0)->text(QAccessible::Description);
        QVERIFY(detail.startsWith("Space 2 of 3") && detail.endsWith(list->item(1)->data(Qt::UserRole).toString()));
        QVERIFY(table->cellAt(0, 0)->text(QAccessible::Description).startsWith("Active · Space 1 of 3"));
        if (const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE"); !capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".spaces-focus.png", "PNG"));
        QTest::keyRelease(list, Qt::Key_Return);
        QTRY_VERIFY(!screen->isVisible() && list->item(1)->isSelected() && list->hasFocus());
        QTest::keyClick(list, Qt::Key_Home);
        QCOMPARE(list->currentRow(), 0);
        QVERIFY(list->item(1)->isSelected() && !screen->isVisible());
        QTest::keyClick(list, Qt::Key_Enter, Qt::KeypadModifier);
        QTRY_VERIFY(screen->hasFocus() && list->currentRow() == 0);
        list->setFocus();
        const auto point = [list](int i) { return list->visualItemRect(list->item(i)).center(); };
        QTest::mousePress(list->viewport(), Qt::LeftButton, {}, point(1));
        QTest::mouseRelease(list->viewport(), Qt::LeftButton, {}, point(2));
        QVERIFY(list->item(0)->isSelected() && screen->isVisible());
        QTest::keyClick(list, Qt::Key_End);
        QCOMPARE(list->currentRow(), 2);
        QTest::keyClick(list, Qt::Key_Escape);
        QTRY_VERIFY(screen->hasFocus() && list->currentRow() == 0);
        QCOMPARE(screen->document()->firstBlock().text(), "draft");
        const auto enterSpace = [list](int i) {
            QTest::mouseClick(list->viewport(), Qt::LeftButton, {}, list->visualItemRect(list->item(i)).center());
        };
        auto *files = desk->findChild<QPushButton *>("files");
        changes->click();
        QVERIFY(changes->isChecked() && size->value() == customized);
        enterSpace(1);
        QTRY_VERIFY(!inspector->isVisible() && !changes->isChecked() && !files->isChecked());
        QVERIFY(!screen->isVisible() && desk->findChild<QWidget *>("spaceLauncher")->isVisible());
        files->click();
        QVERIFY(files->isChecked() && inspector->isVisible() && !changes->isChecked());
        enterSpace(0);
        QTRY_VERIFY(screen->hasFocus() && changes->isChecked() && !files->isChecked());
        QCOMPARE(screen->document()->firstBlock().text(), "draft");
        auto *only = desk->findChild<QWidget *>("tabs")->findChild<QPushButton *>();
        QVERIFY(only && only->isChecked());
        only->click();
        QVERIFY(only->isChecked() && screen->hasFocus());
        enterSpace(1);
        QTRY_VERIFY(files->isChecked() && !changes->isChecked() && !screen->isVisible());
        QVERIFY(list->hasFocus() && !inspector->isAncestorOf(QApplication::focusWidget()));
        const auto spaceCapture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!spaceCapture.isEmpty())
            QVERIFY(desk->grab().save(spaceCapture + ".space-inspector.png", "PNG"));
        files->click();
        QVERIFY(list->hasFocus() && !inspector->isVisible());
        enterSpace(0);
        QTRY_VERIFY(screen->hasFocus() && changes->isChecked() && inspector->isVisible());
        enterSpace(1);
        QTRY_VERIFY(!inspector->isVisible() && !files->isChecked() && !changes->isChecked());
        enterSpace(0);
        QTRY_VERIFY(changes->isChecked() && screen->hasFocus());
        changes->click();
        QTRY_VERIFY(screen->hasFocus() && !inspector->isVisible());
        QTRY_COMPARE(rail->width(), customized);
        const auto chord = Qt::ControlModifier | Qt::ShiftModifier;
        QTest::keyClick(screen, Qt::Key_S, chord);
        QTest::keyClick(screen, Qt::Key_Home);
        QTest::keyClick(screen, Qt::Key_Right, Qt::ShiftModifier);
        const auto held = screen->textCursor().selectedText();
        QCOMPARE(held, "d");
        desk->resize(610, 640);
        QTRY_VERIFY(!rail->isVisible() && more->isVisible() && place->isVisible());
        QCOMPARE(desk->width(), 610);
        QCOMPARE(screen->textCursor().selectedText(), held);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".narrow.png", "PNG"));
        bool hasSplit = false, hasSettings = false;
        QTimer::singleShot(0, more, [&] {
            auto *menu = more->menu();
            for (auto *action : menu->actions()) {
                hasSplit |= action->text() == "Split" && action->isEnabled();
                hasSettings |= action->text() == "Settings" && action->isEnabled();
            }
            menu->close();
        });
        more->showMenu();
        QVERIFY(hasSplit && hasSettings);
        desk->resize(1200, 680);
        QTRY_VERIFY(rail->isVisible() && changes->isVisible() && desk->findChild<QPushButton *>("files")->isVisible());
        const auto *buttons = more->parentWidget();
        desk->resize(desk->width() + qMax(0, buttons->sizeHint().width() - buttons->width()), 680);
        QTRY_VERIFY(!more->isVisible());
        QCOMPARE(rail->width(), customized);
        QCOMPARE(screen->textCursor().selectedText(), held);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        screen->setFocus();
        QTRY_VERIFY(screen->hasFocus() && !QApplication::activePopupWidget());
        QTest::keyClick(screen, Qt::Key_Escape);
        QVERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled));
        fold();
        QVERIFY(!rail->isVisible());
        desk->resize(610, 640);
        desk->resize(1200, 680);
        QVERIFY(!rail->isVisible());
        QTest::keyClick(screen, Qt::Key_P, chord);
        QTRY_VERIFY(QApplication::activeModalWidget());
        QTest::keyClick(QApplication::activeModalWidget(), Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        screen->setFocus();
        QTest::keyClick(screen, Qt::Key_F6);
        auto *tab = qobject_cast<QPushButton *>(QApplication::focusWidget());
        QVERIFY(tab && tab->isChecked());
        QTest::keyClick(tab, Qt::Key_S);
        QVERIFY(rail->isVisible());
        QTest::keyClick(tab, Qt::Key_Escape);
        QVERIFY(screen->hasFocus());
        QTest::keyClicks(screen, "safe");
        QTRY_COMPARE(screen->document()->firstBlock().text(), "draftsafe");
    }

    void tabTitles()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1250, 650);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *strip = desk->findChild<QWidget *>("tabs")->layout();
        QTRY_COMPARE(strip->count(), 2);
        auto *first = qobject_cast<QPushButton *>(strip->itemAt(0)->widget());
        auto *second = qobject_cast<QPushButton *>(strip->itemAt(1)->widget());
        const auto id = tabId(first);
        auto *a = desk->findChild<QWidget *>(panes[0])->findChild<QPlainTextEdit *>();
        auto *b = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        auto *c = desk->findChild<QWidget *>(panes[2])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(a->hasFocus() && first->text().contains("run &&X"));
        QCOMPARE(first->accessibleName(), "App · run &X · " + id.left(6));
        QVERIFY(first->accessibleDescription().contains("Reported title"));
        QVERIFY(first->shortcut().isEmpty());
        QVERIFY(desk->windowTitle().contains(id) && !desk->windowTitle().contains("run"));
        b->setFocus();
        QTRY_VERIFY(first->text().contains("App · other"));
        a->setFocus();
        QTRY_VERIFY(first->text().contains("run &&X"));
        auto rename = [&](QWidget *origin, const QString &expected, const QString &replacement, bool cancel) {
            if (origin == a) {
                QTest::keyClick(origin, Qt::Key_Space, Qt::ControlModifier);
                QTest::keyClick(origin, Qt::Key_R);
            } else {
                origin->setFocus();
                QTest::keyClick(origin, Qt::Key_F2);
            }
            QTRY_VERIFY(QApplication::activeModalWidget());
            auto *dialog = QApplication::activeModalWidget();
            auto *field = dialog->findChild<QLineEdit *>("tabName");
            QVERIFY(field);
            QCOMPARE(field->selectedText(), expected);
            auto *save = dialog->findChild<QDialogButtonBox *>()->button(QDialogButtonBox::Save);
            field->setText(QString(51, 'x'));
            QVERIFY(!save->isEnabled());
            field->setText(QString(50, 'x'));
            QVERIFY(save->isEnabled());
            field->setText("a\u202eb");
            QVERIFY(!save->isEnabled());
            field->setText(replacement);
            QVERIFY(save->isEnabled());
            if (cancel)
                QTest::keyClick(dialog, Qt::Key_Escape);
            else
                QTest::mouseClick(save, Qt::LeftButton);
            QTRY_VERIFY(!QApplication::activeModalWidget());
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        };
        rename(a, "run &X", "  Trail &X  ", false);
        QVERIFY(first->text().startsWith("Trail &&X") && first->shortcut().isEmpty());
        a->setFocus();
        QTest::keyClicks(a, "a");
        QTRY_COMPARE(a->windowTitle(), "new name");
        auto reader = makeDesk({}, true);
        reader->show();
        QVERIFY(QTest::qWaitForWindowExposed(reader.get()));
        auto *remote = reader->findChild<QWidget *>("tabs")->layout();
        QTRY_COMPARE(remote->count(), 2);
        auto *observed = qobject_cast<QPushButton *>(remote->itemAt(0)->widget());
        QTRY_VERIFY(observed->text().contains("App · new name"));
        QCOMPARE(tabId(observed), id);
        QVERIFY(first->text().startsWith("Trail &&X"));
        auto search = [](QWidget *window, const QString &term) {
            window->findChild<QPushButton *>("searchTasks")->click();
            auto *dialog = QApplication::activeModalWidget();
            if (dialog)
                dialog->findChild<QLineEdit *>("searchQuery")->setText(term);
            return dialog;
        };
        reader->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(reader.get()));
        auto *dialog = search(reader.get(), "Trail &X");
        QVERIFY(dialog);
        auto *preview = dialog->findChild<QPlainTextEdit *>("searchPreview");
        QTRY_VERIFY(preview->toPlainText().contains("No matching"));
        dialog->findChild<QLineEdit *>("searchQuery")->setText("NEW name");
        QVERIFY(preview->toPlainText().contains(panes[0]) && !preview->toPlainText().contains("Trail &X"));
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        rename(second, "", "Trail &X", false);
        QVERIFY(first->isChecked() && second->text().startsWith("Trail &&X"));
        QCOMPARE(first->accessibleName(), "Trail &X · " + id.left(6));
        QCOMPARE(second->accessibleName(), "Trail &X · " + tabId(second).left(6));
        QVERIFY(second->accessibleDescription().contains("Fixed name") && second->accessibleDescription().contains(tabId(second)));
        QVERIFY(tabId(second) != id);
        QTest::keyClick(second, Qt::Key_M);
        auto *list = desk->findChild<QListWidget *>("moreTabsList");
        QVERIFY(list && list->hasFocus());
        QCOMPARE(list->item(1)->data(Qt::UserRole).toString(), tabId(second));
        QVERIFY(list->item(1)->text().startsWith("Trail &X"));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".titles.png", "PNG"));
        QTest::keyClick(list, Qt::Key_Return);
        QTRY_VERIFY(c->hasFocus() && c->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(c, "target");
        dialog = search(desk.get(), "trail &x");
        QVERIFY(dialog);
        auto *results = dialog->findChild<QTreeWidget *>("searchResults");
        preview = dialog->findChild<QPlainTextEdit *>("searchPreview");
        QTRY_COMPARE(results->topLevelItemCount(), 3);
        for (int i = 0; i < 3; ++i)
            QVERIFY(!results->topLevelItem(i)->isHidden() && results->topLevelItem(i)->text(5).contains("Trail &X"));
        auto *query = dialog->findChild<QLineEdit *>("searchQuery");
        query->setText("OTHER");
        QVERIFY(preview->toPlainText().contains(panes[1]) && preview->toPlainText().contains("opened: other"));
        QVERIFY(preview->toPlainText().contains("window: Trail &X"));
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".title-search.png", "PNG"));
        QTest::keyClick(query, Qt::Key_Down);
        QTRY_VERIFY(results->hasFocus());
        QTest::keyClick(results, Qt::Key_Return);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(b->hasFocus());
        auto *back = desk->findChild<QPushButton *>("navigateBack");
        back->click();
        QTRY_VERIFY(c->hasFocus());
        QTest::keyClicks(c, "-draft");
        QTRY_VERIFY(c->toPlainText().contains("target-draft"));
        // A long title can put even the previous tab outside the viewport.
        QTest::keyClick(c, Qt::Key_F6);
        QTest::keyClick(second, Qt::Key_Home);
        auto *viewport = desk->findChild<QScrollArea *>("tabStrip")->viewport();
        QTRY_VERIFY(first->hasFocus() && second->isChecked() && viewport->rect().contains(first->mapTo(viewport, first->rect().center())));
        QTest::mouseClick(first, Qt::LeftButton);
        QTRY_VERIFY(b->hasFocus());
        QTest::mouseClick(a->viewport(), Qt::LeftButton);
        QTRY_VERIFY(a->hasFocus());
        rename(a, "Trail &X", "no", true);
        QVERIFY(first->text().startsWith("Trail &&X"));
        rename(a, "Trail &X", "  ", false);
        QTRY_VERIFY(first->text().contains("App · new name"));
        a->setFocus();
        QTest::keyClicks(a, "b");
        QTRY_VERIFY(first->text().startsWith("Terminal · "));
        QTest::keyClicks(a, "c");
        QTRY_VERIFY(first->text().contains("App · final"));
        QCOMPARE(tabId(first), id);
        QVERIFY(first->toolTip().contains(id) && a->hasFocus());
        dialog = search(desk.get(), "final");
        QVERIFY(dialog);
        preview = dialog->findChild<QPlainTextEdit *>("searchPreview");
        QTRY_VERIFY(preview->toPlainText().contains("opened: final"));
        QFile signal("title-change");
        QVERIFY(signal.open(QIODevice::ReadWrite));
        QCOMPARE(signal.write(panes[2].toLatin1()), 32);
        signal.close();
        QTRY_COMPARE(a->windowTitle(), panes[2]);
        QVERIFY(preview->toPlainText().contains("opened: final") && preview->toPlainText().contains(panes[0]));
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        dialog = search(desk.get(), panes[2]);
        QVERIFY(dialog);
        preview = dialog->findChild<QPlainTextEdit *>("searchPreview");
        QTRY_VERIFY(preview->toPlainText().contains("Pane: " + panes[2]));
        results = dialog->findChild<QTreeWidget *>("searchResults");
        results->setCurrentItem(results->topLevelItem(1));
        QVERIFY(preview->toPlainText().contains("Pane: " + panes[0]) &&
                preview->toPlainText().contains("opened: " + panes[2]));
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        a->setFocus();
        QTest::keyClicks(a, "d");
        QTRY_VERIFY(a->toPlainText().contains("done"));
    }

    void tabPins()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1730, 690);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *row = desk->findChild<QWidget *>("tabs")->layout();
        QTRY_COMPARE(row->count(), 4);
        auto at = [row](int i) { return qobject_cast<QPushButton *>(row->itemAt(i)->widget()); };
        auto *a = at(0), *b = at(1), *c = at(2), *d = at(3);
        auto *shell = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        auto *park = desk->findChild<QPushButton *>("parkTab");
        QTRY_VERIFY(park->isEnabled() && shell->hasFocus() && shell->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(shell, "pass");
        auto pin = [](QPushButton *tab) { return tab->findChild<QAction *>("pinTab"); };
        pin(c)->trigger();
        QCOMPARE(at(0), c);
        QVERIFY(shell->hasFocus() && a->isChecked() && park->isEnabled());
        QVERIFY(!c->findChild<QAction *>("reviewTabPark")->isEnabled());
        QTest::mouseClick(c, Qt::MiddleButton);
        QVERIFY(!QApplication::activeModalWidget() && shell->hasFocus());
        QTest::keyClick(shell, Qt::Key_F6);
        QTest::keyClick(a, Qt::Key_P);
        QCOMPARE(at(0), a);
        QCOMPARE(at(1), c);
        QVERIFY(a->hasFocus() && !park->isEnabled());
        QTest::keyClick(a, Qt::Key_End, Qt::ControlModifier);
        QCOMPARE(at(0), c);
        QCOMPARE(at(1), a);
        QVERIFY(a->hasFocus() && c->toolTip().contains("Alt+1"));
        QTest::keyClick(a, Qt::Key_Right, Qt::ControlModifier);
        QCOMPARE(at(1), a);
        QTest::mousePress(b, Qt::LeftButton);
        auto point = b->mapFromGlobal(c->mapToGlobal(c->rect().center()));
        QTest::mouseMove(b, point);
        QVERIFY(!desk->findChild<QWidget *>("drop")->isVisible());
        QTest::mouseRelease(b, Qt::LeftButton, {}, point);
        QCOMPARE(at(2), b);
        QVERIFY(a->isChecked());
        QTest::keyClick(b, Qt::Key_M);
        auto *choices = desk->findChild<QListWidget *>("moreTabsList");
        QVERIFY(choices && choices->hasFocus());
        QVERIFY(choices->item(0)->text().contains("Pinned") && choices->item(1)->text().contains("Pinned"));
        QVERIFY(!choices->item(2)->text().contains("Pinned"));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".pins.png", "PNG"));
        QTest::keyClick(choices, Qt::Key_Escape);
        QTest::keyClick(b, Qt::Key_Escape);
        QTRY_VERIFY(shell->hasFocus());
        QTest::keyClick(shell, Qt::Key_X, Qt::AltModifier);
        QVERIFY(!QApplication::activeModalWidget() && shell->hasFocus());
        QVERIFY(desk->findChild<QLabel *>("keyboardHelp")->text().contains("tab.close"));
        auto other = makeDesk({}, true);
        other->show();
        QVERIFY(QTest::qWaitForWindowActive(other.get()));
        auto *unrelated = other->findChild<QWidget *>("tabs")->layout();
        QTRY_COMPARE(unrelated->count(), 4);
        QCOMPARE(tabId(unrelated->itemAt(0)->widget()), tabId(a));
        QVERIFY(!unrelated->itemAt(0)->widget()->accessibleDescription().contains("Pinned"));
        other.reset();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        pin(c)->trigger();
        QCOMPARE(at(0), a);
        QCOMPARE(at(1), b);
        QCOMPARE(at(2), c);
        QCOMPARE(at(3), d);
        d->setFocus();
        QTest::keyClick(d, Qt::Key_Home, Qt::ControlModifier);
        QCOMPARE(at(1), d);
        QCOMPARE(at(0), a);
        QTest::keyClick(d, Qt::Key_End, Qt::ControlModifier);
        QCOMPARE(at(3), d);
        pin(a)->trigger();
        QVERIFY(park->isEnabled() && a->isChecked() && !a->toolTip().contains("Pinned"));
        QVERIFY(a->toolTip().contains("Alt+1") && !c->toolTip().contains("Alt+1"));
        QTest::keyClick(d, Qt::Key_Escape);
        QTRY_VERIFY(shell->hasFocus());
        QTest::keyClicks(shell, "ed");
        QTRY_VERIFY(shell->toPlainText().contains("passed"));
    }

    void tabPositions()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1520, 720);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *row = desk->findChild<QWidget *>("tabs")->layout();
        QTRY_COMPARE(row->count(), 3);
        auto *first = qobject_cast<QPushButton *>(row->itemAt(0)->widget());
        auto *second = qobject_cast<QPushButton *>(row->itemAt(1)->widget());
        auto *third = qobject_cast<QPushButton *>(row->itemAt(2)->widget());
        auto *a = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        auto *b = desk->findChild<QWidget *>(panes[2])->findChild<QPlainTextEdit *>();
        auto *c = desk->findChild<QWidget *>(panes[3])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(a->hasFocus() && a->testAttribute(Qt::WA_InputMethodEnabled));
        QVERIFY(first->toolTip().contains("Alt+1"));
        QVERIFY(third->accessibleDescription().contains("Alt+3") && third->toolTip().contains("Last"));
        QVERIFY(third->toolTip().contains("Alt+0") && third->toolTip().contains("Ctrl+Space"));
        const auto bounds = third->geometry();
        const auto normal = third->grab().toImage();
        QTest::keyPress(a, Qt::Key_Alt);
        QVERIFY(third->grab().toImage() != normal);
        QCOMPARE(third->geometry(), bounds);
        QVERIFY(a->hasFocus() && first->isChecked());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".keycaps.png", "PNG"));
        QTest::keyRelease(a, Qt::Key_Alt);
        QCOMPARE(third->grab().toImage(), normal);
        QTest::keyClick(a, Qt::Key_9, Qt::AltModifier);
        QVERIFY(a->hasFocus());
        QTest::keyClicks(a, "a");
        QTest::keyClick(a, Qt::Key_0, Qt::AltModifier);
        QTRY_VERIFY(third->isChecked() && c->hasFocus() && c->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(c, "c");
        QTest::keyClick(c, Qt::Key_1, Qt::AltModifier);
        QTRY_VERIFY(a->hasFocus());
        const auto twice = [](QPushButton *tab) {
            QTest::mouseClick(tab, Qt::LeftButton);
            QTest::mouseDClick(tab, Qt::LeftButton);
            QTest::mouseRelease(tab, Qt::LeftButton);
        };
        twice(second);
        QTRY_VERIFY(second->isChecked() && b->hasFocus() && b->testAttribute(Qt::WA_InputMethodEnabled));
        QVERIFY(!QApplication::activeModalWidget());
        QTest::keyClicks(b, "b");
        twice(second);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *name = dialog->findChild<QLineEdit *>("tabName");
        QVERIFY(name);
        name->setText("Builder");
        dialog->findChild<QDialogButtonBox *>()->button(QDialogButtonBox::Save)->click();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QVERIFY(second->text().startsWith("Builder") && !third->text().contains("Builder"));
        second->setFocus();
        QTest::keyClick(second, Qt::Key_Right, Qt::ControlModifier);
        QCOMPARE(row->itemAt(2)->widget(), second);
        QVERIFY(second->accessibleDescription().contains("Last") && second->toolTip().contains("Alt+3"));
        QVERIFY(!third->toolTip().contains("Last") && !third->toolTip().contains("Alt+3"));
        first->click();
        QTRY_VERIFY(a->hasFocus());
        QTest::keyClick(a, Qt::Key_Space, Qt::ControlModifier);
        QTest::keyClick(a, Qt::Key_F);
        QTRY_VERIFY(b->hasFocus());
        QTest::keyPress(b, Qt::Key_Alt);
        QSaveFile profile(QDir::homePath() + "/.config/gentrix/gentrix.toml");
        QVERIFY(profile.open(QIODevice::WriteOnly));
        QVERIFY(profile.write("schema=1\n[bindings]\n\"ctrl+8\"=\"tab.last\"\n") > 0);
        QVERIFY(profile.commit());
        QTRY_VERIFY(second->toolTip().contains("Ctrl+8"));
        QVERIFY(!second->toolTip().contains("Alt+0") && !first->toolTip().contains("Alt+1"));
        const auto cleared = second->grab().toImage();
        QTest::keyRelease(b, Qt::Key_Alt);
        QCOMPARE(second->grab().toImage(), cleared);
        first->click();
        QTRY_VERIFY(a->hasFocus());
        QTest::keyClick(a, Qt::Key_8, Qt::ControlModifier);
        QTRY_VERIFY(b->hasFocus());
        QTest::keyClicks(b, "d");
        QTRY_VERIFY(b->toPlainText().contains("bd"));
    }

    void moreTabs()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *more = desk->findChild<QToolButton *>("moreTabs");
        QTRY_VERIFY(more && more->isVisible());
        auto *row = desk->findChild<QWidget *>("tabs")->layout();
        QTRY_COMPARE(row->count(), 5);
        auto *first = qobject_cast<QPushButton *>(row->itemAt(0)->widget());
        auto *screen = desk->findChild<QWidget *>(panes[0])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled));
        screen->setFocus();
        QTest::keyClicks(screen, "left");
        QTest::keyClick(screen, Qt::Key_F6);
        QTest::keyClick(first, Qt::Key_M);
        QPointer<QListWidget> list = desk->findChild<QListWidget *>("moreTabsList");
        QVERIFY(list && list->hasFocus() && list->accessibleDescription().contains("tabs hidden"));
        QTest::keyClick(list, Qt::Key_Down);
        QTest::keyClick(list, Qt::Key_Down);
        auto *neighbor = list->item(1), *chosen = list->item(2);
        QCOMPARE(list->currentItem(), chosen);
        const auto id = chosen->data(Qt::UserRole).toString();
        auto move = [&](QListWidgetItem *item) {
            QProcess proc;
            const auto tool = QCoreApplication::applicationDirPath() + "/gentrix";
            const auto tab = item->data(Qt::UserRole).toString();
            proc.start(tool, {"move-review", tab, "1", panes[1]});
            QVERIFY(proc.waitForFinished(3000) && !proc.exitCode());
            const auto review = QJsonDocument::fromJson(proc.readAllStandardOutput()).object();
            proc.start(tool, {"move", tab, "1", review["source"].toString(), panes[1], review["layout"].toString()});
            QVERIFY(proc.waitForFinished(3000) && !proc.exitCode());
            QTRY_VERIFY(list && !(item->flags() & Qt::ItemIsEnabled));
        };
        QVERIFY(chosen->text().contains("Alt+3"));
        QVERIFY(list->item(4)->text().contains("Alt+0"));
        move(neighbor);
        QCOMPARE(list->currentItem()->data(Qt::UserRole).toString(), id);
        QVERIFY(!neighbor->text().contains("Alt+2"));
        QVERIFY(chosen->flags() & Qt::ItemIsEnabled);
        QVERIFY(chosen->text().contains("Alt+2") && !chosen->text().contains("Alt+3"));
        move(chosen);
        QVERIFY(!chosen->text().contains("Alt+2"));
        QVERIFY(list->item(4)->text().contains("Alt+3") && list->item(4)->text().contains("Alt+0"));
        QVERIFY(list->hasFocus() && first->isChecked());
        QTest::keyClick(list, Qt::Key_Return);
        QVERIFY(list && list->hasFocus() && first->isChecked());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".more.png", "PNG"));
        QTest::keyClick(list, Qt::Key_Escape);
        QTRY_VERIFY(!list);
        QTest::keyClick(QApplication::focusWidget(), Qt::Key_F6);
        QVERIFY(screen->hasFocus());
        QTest::keyClicks(screen, "right");
        QTRY_COMPARE(screen->document()->firstBlock().text(), "leftright");
        QTest::mouseClick(more, Qt::LeftButton);
        list = desk->findChild<QListWidget *>("moreTabsList");
        QVERIFY(list && list->count() == 3);
        QTest::keyClick(list, Qt::Key_End);
        const auto last = list->currentItem()->data(Qt::UserRole).toString();
        QTest::keyClick(list, Qt::Key_Return);
        QTRY_VERIFY(!list && !screen->isVisible());
        QVERIFY(desk->windowTitle().contains(last));
    }

    void changingDrag()
    {
        auto desk = makeDesk({}, false);
        desk->resize(2340, 640);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *strip = desk->findChild<QScrollArea *>("tabStrip");
        auto *row = strip->widget()->layout();
        auto *drop = strip->findChild<QWidget *>("drop");
        const auto at = [row](int index) { return qobject_cast<QPushButton *>(row->itemAt(index)->widget()); };
        QTRY_COMPARE(row->count(), 6);
        auto *screen = desk->findChild<QWidget *>(panes.first())->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(screen->hasFocus() && screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(screen, "draft");
        auto *first = at(0), *held = at(1), *anchor = at(2), *neighbor = at(3), *last = at(4);
        const auto moveAway = [&](QPointer<QPushButton> tab) {
            const auto tool = QCoreApplication::applicationDirPath() + "/gentrix";
            const auto id = tabId(tab);
            QProcess proc;
            proc.start(tool, {"move-review", id, "1", panes[1]});
            QVERIFY(proc.waitForFinished(3000) && !proc.exitCode());
            const auto review = QJsonDocument::fromJson(proc.readAllStandardOutput()).object();
            proc.start(tool, {"move", id, "1", review["source"].toString(), panes[1], review["layout"].toString()});
            QVERIFY(proc.waitForFinished(3000) && !proc.exitCode());
            QTRY_VERIFY(!tab);
        };
        const auto point = [held](QWidget *w) { return held->mapFromGlobal(w->mapToGlobal(w->rect().center())); };
        const auto drag = [&](QPushButton *destination) {
            QTest::mousePress(held, Qt::LeftButton);
            QTest::mouseMove(held, point(destination));
            QTRY_VERIFY(drop->isVisible() && held->hasFocus() && first->isChecked());
        };
        drag(anchor);
        moveAway(at(5));
        QTRY_VERIFY(drop->isVisible() && drop->x() > anchor->geometry().right());
        QTest::mouseRelease(held, Qt::LeftButton, {}, point(anchor));
        QVERIFY(at(0) == first && at(1) == anchor && at(2) == held && first->isChecked());
        // Departure before the marker slides another tab beneath a still
        // pointer. Neither layout nor release may nominate the new occupant.
        drag(neighbor);
        const auto old = neighbor->mapToGlobal(neighbor->rect().center());
        moveAway(anchor);
        QTRY_VERIFY(!drop->isVisible() && last->rect().contains(last->mapFromGlobal(old)));
        QTest::mouseRelease(held, Qt::LeftButton, {}, held->mapFromGlobal(old));
        QVERIFY(at(1) == held && at(2) == neighbor && at(3) == last);
        drag(neighbor);
        moveAway(neighbor);
        QTRY_VERIFY(!drop->isVisible());
        QTest::mouseRelease(held, Qt::LeftButton, {}, point(last));
        QVERIFY(at(1) == held && at(2) == last);
        drag(last);
        moveAway(held);
        QTRY_VERIFY(!drop->isVisible() && strip->hasFocus());
        QTest::mouseRelease(last, Qt::LeftButton);
        QTest::keyClick(QApplication::focusWidget(), Qt::Key_Return);
        QVERIFY(at(0) == first && at(1) == last && first->isChecked() && strip->hasFocus());
        QTest::keyClick(strip, Qt::Key_Escape);
        QTRY_VERIFY(screen->hasFocus());
        QTest::keyClicks(screen, "safe");
        QTRY_COMPARE(screen->document()->firstBlock().text(), "draftsafe");
    }

    void tabOverflow()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1240, 660);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *strip = desk->findChild<QScrollArea *>("tabStrip");
        auto *before = desk->findChild<QToolButton *>("tabsBefore");
        auto *after = desk->findChild<QToolButton *>("tabsAfter");
        QVERIFY(strip && before && after);
        QTRY_VERIFY(after->isVisible() && after->isEnabled());
        auto *bar = strip->horizontalScrollBar();
        auto *row = strip->widget()->layout();
        QTRY_COMPARE(row->count(), 7);
        auto button = [row](int index) { return qobject_cast<QPushButton *>(row->itemAt(index)->widget()); };
        auto *first = button(0), *last = button(6);
        auto *screen = desk->findChild<QWidget *>(panes.first())->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled));
        screen->setFocus();
        QTest::keyClicks(screen, "draft");
        QTRY_COMPARE(screen->document()->firstBlock().text(), "draft");
        QVERIFY(first->isChecked() && !before->isEnabled());
        desk->setLayoutDirection(Qt::RightToLeft);
        QTRY_VERIFY(before->x() > after->x() && first->x() > last->x() && !before->isEnabled());
        QVERIFY(after->accessibleName().contains("on the left"));
        const auto viewport = strip->viewport();
        const auto inView = [viewport](QWidget *w) { return viewport->rect().contains(w->mapTo(viewport, w->rect().center())); };
        QCOMPARE(strip->widget()->geometry().right(), viewport->rect().right());
        QVERIFY(after->geometry().right() < viewport->x() && before->x() > viewport->geometry().right());
        QVERIFY(inView(first) && !inView(last));
        QTest::mouseClick(after, Qt::LeftButton);
        QVERIFY(bar->value() > 0 && before->isEnabled() && screen->hasFocus());
        QTest::keyClick(screen, Qt::Key_F6);
        QTest::keyClick(first, Qt::Key_Left);
        QVERIFY(button(1)->hasFocus() && first->isChecked());
        QTest::keyClick(button(1), Qt::Key_End);
        QTRY_VERIFY(last->hasFocus() && inView(last) && !after->isEnabled() && first->isChecked());
        QTest::keyClick(last, Qt::Key_Right, Qt::ControlModifier);
        QCOMPARE(button(5), last);
        QTest::keyClick(last, Qt::Key_Left, Qt::ControlModifier);
        QCOMPARE(button(6), last);
        const auto mirror = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!mirror.isEmpty()) QVERIFY(desk->grab().save(mirror + ".rtl-overflow.png", "PNG"));
        QTest::keyClick(last, Qt::Key_Home);
        QTRY_VERIFY(first->hasFocus() && inView(first) && !before->isEnabled());
        QTest::keyClick(first, Qt::Key_Escape);
        desk->unsetLayoutDirection();
        QTRY_VERIFY(before->x() < after->x() && inView(first) && !before->isEnabled() && screen->hasFocus());
        QVERIFY(before->geometry().right() < viewport->x() && after->x() > viewport->geometry().right());
        auto wheel = [&](QPoint pixels, int angle, Qt::ScrollPhase phase = Qt::NoScrollPhase) {
            const auto pos = strip->viewport()->rect().center();
            QWheelEvent event(pos, strip->viewport()->mapToGlobal(pos), pixels, QPoint(0, angle),
                              Qt::NoButton, Qt::NoModifier, phase, false);
            QApplication::sendEvent(strip->viewport(), &event);
            QVERIFY(event.isAccepted());
        };
        wheel({}, -60);
        QCOMPARE(bar->value(), 0);
        wheel({}, -60);
        QVERIFY(bar->value() > 0 && before->isEnabled());
        const int one = bar->value();
        wheel({-47, 0}, 0);
        wheel({10, 0}, 0);
        wheel({-1, 0}, 0);
        QCOMPARE(bar->value(), one);
        wheel({-47, 0}, 0);
        QVERIFY(bar->value() > one);
        const int two = bar->value();
        wheel({-50, 0}, 0, Qt::ScrollMomentum);
        QCOMPARE(bar->value(), two);
        wheel({0, 47}, 0);
        wheel({0, 2}, 0, Qt::ScrollBegin);
        QCOMPARE(bar->value(), two);
        wheel({}, 120);
        QVERIFY(bar->value() < two);
        QVERIFY(screen->hasFocus() && first->isChecked());
        QTest::mouseClick(after, Qt::LeftButton);
        QVERIFY(screen->hasFocus() && before->isEnabled() && after->isEnabled());
        auto counts = [&] {
            int left = 0, right = 0;
            for (int i = 0; i < row->count(); ++i) {
                const int x = button(i)->mapTo(strip->viewport(), QPoint()).x();
                left += x < 0;
                right += x + button(i)->width() > strip->viewport()->width();
            }
            QCOMPARE(before->text(), QString("‹ %1").arg(left));
            QCOMPARE(after->text(), QString("%1 ›").arg(right));
            QVERIFY(strip->accessibleDescription().contains(QString("%1 tabs hidden left").arg(left)));
        };
        counts();
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".overflow.png", "PNG"));

        auto save = [](const QByteArray &mode) {
            QSaveFile file(qEnvironmentVariable("HOME") + "/.config/gentrix/gentrix.toml");
            QVERIFY(file.open(QIODevice::WriteOnly));
            const auto data = "schema=1\n[navigation]\ntab_wheel='" + mode + "'\n";
            QCOMPARE(file.write(data), data.size());
            QVERIFY(file.commit());
        };
        save("off");
        QTRY_VERIFY(strip->toolTip().contains("wheel off"));
        const int stopped = bar->value();
        wheel({}, -240);
        wheel({100, 0}, 0);
        QCOMPARE(bar->value(), stopped);
        QTest::mouseClick(before, Qt::LeftButton);
        QVERIFY(bar->value() < stopped);
        save("fast");
        QTRY_VERIFY(!strip->toolTip().contains("wheel off"));
        const int from = bar->value();
        wheel({0, -24}, 0);
        QVERIFY(bar->value() > from);
        QTest::keyClick(screen, Qt::Key_F6);
        QVERIFY(first->hasFocus());
        QTest::keyClick(first, Qt::Key_End);
        QVERIFY(last->hasFocus() && !after->isEnabled() && first->isChecked());
        counts();
        QTest::keyClick(last, Qt::Key_Home, Qt::ControlModifier);
        QCOMPARE(button(0), last);
        QVERIFY(first->isChecked() && last->hasFocus());
        QTest::mousePress(last, Qt::LeftButton);
        auto point = [last](QWidget *w) { return last->mapFromGlobal(w->mapToGlobal(w->rect().center())); };
        QTest::mouseMove(last, point(after));
        QTRY_VERIFY(bar->value() > 4);
        QTest::mouseRelease(last, Qt::LeftButton, {}, point(after));
        QCOMPARE(button(0), last);
        QVERIFY(first->isChecked());
        QTest::keyClick(last, Qt::Key_Escape);
        QVERIFY(screen->hasFocus());
        QTest::keyClicks(screen, "safe");
        QTRY_COMPARE(screen->document()->firstBlock().text(), "draftsafe");
        desk->resize(2250, 660);
        QTRY_VERIFY(!before->isVisible() && !after->isVisible());
        QVERIFY(first->isChecked() && screen->hasFocus());
    }

    void tabEdges()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        desk->resize(1250, 490);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *strip = desk->findChild<QScrollArea *>("tabStrip");
        auto *before = desk->findChild<QToolButton *>("tabsBefore");
        auto *after = desk->findChild<QToolButton *>("tabsAfter");
        auto *handle = desk->findChild<QToolButton *>("showTabs");
        auto *rail = desk->findChild<QWidget *>("workspaceRail");
        auto *row = strip->widget()->layout();
        QTRY_COMPARE(row->count(), 10);
        auto button = [row](int i) { return qobject_cast<QPushButton *>(row->itemAt(i)->widget()); };
        auto *a = button(0), *b = button(1), *last = button(9);
        auto *screen = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(screen->hasFocus() && screen->testAttribute(Qt::WA_InputMethodEnabled));
        auto position = [&desk](QWidget *w) { return QRect(w->mapTo(desk.get(), QPoint()), w->size()); };
        QTRY_VERIFY(position(strip).right() < position(screen).left());
        QCOMPARE(strip->width(), 238);
        QVERIFY(a->fontMetrics().height() > screen->window()->fontMetrics().height());
        QVERIFY(after->isVisible() && !before->isEnabled() && after->isEnabled());
        QVERIFY(strip->accessibleDescription().contains("tabs hidden above"));
        QCOMPARE(strip->horizontalScrollBar()->maximum(), 0);
        QTest::keyClicks(screen, "abc");
        auto *bar = strip->verticalScrollBar();
        const auto pos = strip->viewport()->rect().center();
        auto wheel = [&](QPoint delta) {
            QWheelEvent event(pos, strip->viewport()->mapToGlobal(pos), delta, {},
                              Qt::NoButton, Qt::NoModifier, Qt::NoScrollPhase, false);
            QApplication::sendEvent(strip->viewport(), &event);
        };
        wheel({-48, 0});
        QCOMPARE(bar->value(), 0);
        wheel({0, -48});
        QVERIFY(bar->value() > 0 && before->isEnabled() && a->isChecked() && screen->hasFocus());
        QTest::mouseClick(before, Qt::LeftButton);
        QCOMPARE(bar->value(), 0);
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".rail-tabs.png", "PNG"));
        QTest::keyClick(screen, Qt::Key_F6);
        QTest::keyClick(a, Qt::Key_End);
        QVERIFY(last->hasFocus() && !after->isEnabled() && a->isChecked());
        QTest::keyClick(last, Qt::Key_Home);
        QTest::keyClick(a, Qt::Key_Down);
        QVERIFY(b->hasFocus() && a->isChecked());
        QTest::keyClick(b, Qt::Key_Up, Qt::ControlModifier);
        QCOMPARE(button(0), b);
        QTest::mousePress(b, Qt::LeftButton);
        const auto point = b->mapFromGlobal(a->mapToGlobal(a->rect().center()));
        QTest::mouseMove(b, point);
        auto *drop = strip->findChild<QWidget *>("drop");
        QVERIFY(drop->isVisible() && drop->width() > drop->height());
        QCOMPARE(button(0), b);
        QTest::mouseRelease(b, Qt::LeftButton, {}, point);
        QCOMPARE(button(0), a);
        QVERIFY(a->isChecked());
        QTest::keyClick(b, Qt::Key_Escape);
        QTRY_VERIFY(screen->hasFocus());
        const auto write = [](QByteArray config) {
            QSaveFile file(QDir::homePath() + "/.config/gentrix/gentrix.toml");
            QVERIFY(file.open(QIODevice::WriteOnly));
            config.prepend("schema=1\n[navigation]\n");
            QCOMPARE(file.write(config), config.size());
            QVERIFY(file.commit());
        };
        write("tab_edge='right'\ntab_width=140\ntabs='detailed_maps'\n");
        QTRY_VERIFY(position(strip).left() > position(screen).right());
        QCOMPARE(strip->width(), 140);
        QCOMPARE(strip->horizontalScrollBar()->maximum(), 0);
        QVERIFY(a->iconSize().width() == 64 && a->width() <= 140);
        QVERIFY(screen->hasFocus() && a->isChecked());
        QTest::keyClick(screen, Qt::Key_F6);
        QTest::keyClick(a, Qt::Key_M);
        QPointer<QListWidget> choices = desk->findChild<QListWidget *>("moreTabsList");
        QTRY_VERIFY(choices && choices->hasFocus());
        QVERIFY(choices->geometry().right() < position(strip).left());
        QTest::keyClick(choices, Qt::Key_Escape);
        QTRY_VERIFY(!choices);
        QTest::keyClick(a, Qt::Key_Escape);
        write("tab_edge='bottom'\ntab_fill='even'\n");
        QTRY_VERIFY(position(strip).top() > position(screen).bottom());
        QTRY_VERIFY(after->isVisible());
        desk->resize(1830, 620);
        QTRY_VERIFY(!after->isVisible());
        QVERIFY(qAbs(last->width() - b->width()) <= 1);
        QVERIFY(last->geometry().right() >= strip->width() - 5);
        QTest::keyClick(screen, Qt::Key_F6);
        QTest::keyClick(a, Qt::Key_M);
        choices = desk->findChild<QListWidget *>("moreTabsList");
        QVERIFY(choices && choices->geometry().bottom() < position(strip).top() && choices->height() > 100);
        QTest::keyClick(choices, Qt::Key_Escape);
        QTest::keyClick(a, Qt::Key_Escape);
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".bottom-tabs.png", "PNG"));
        write("tab_visibility='hidden'\n[bindings]\n'alt+t'='tab.list'\n");
        QTRY_VERIFY(handle->isVisible() && strip->isHidden() && screen->hasFocus());
        QVERIFY(rail->isVisible());
        QTest::keyClick(screen, Qt::Key_T, Qt::AltModifier);
        QTRY_VERIFY((choices = desk->findChild<QListWidget *>("moreTabsList")) && choices->isVisible());
        QVERIFY(strip->isVisible());
        QTest::keyClick(choices, Qt::Key_Escape);
        QTRY_VERIFY(!choices && screen->hasFocus() && strip->isHidden());
        QTest::keyClick(screen, Qt::Key_F6);
        QTRY_VERIFY(a->hasFocus() && strip->isVisible());
        QTest::keyClick(a, Qt::Key_F6);
        QTRY_VERIFY(screen->hasFocus() && strip->isHidden());
        write("tab_visibility='broken'\n");
        auto *warning = desk->findChild<QLabel *>("workspaceProfileWarning");
        QTRY_VERIFY(warning->isVisible());
        QVERIFY(handle->isVisible() && !strip->isVisible());
        write("tab_visibility='hover'\n");
        QTRY_VERIFY(!warning->isVisible());
        QTest::mouseMove(desk->windowHandle(), handle->mapTo(desk.get(), handle->rect().center()));
        QTRY_VERIFY(strip->isVisible());
        QVERIFY(screen->hasFocus() && a->isChecked());
        QTest::mouseMove(desk->windowHandle(), position(screen).center());
        QTRY_VERIFY(!strip->isVisible());
        write("tab_visibility='multiple'\n");
        QTRY_VERIFY(strip->isVisible() && !handle->isVisible());
        QVERIFY(position(strip).bottom() < position(screen).top());
        QTest::keyClicks(screen, "xyz");
        QTRY_VERIFY(screen->toPlainText().contains("abcxyz"));
    }

    void workspaceSettings()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1200, 700);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *terminal = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(terminal->hasFocus() && terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(terminal, "before");
        QTRY_VERIFY(terminal->toPlainText().contains("before"));
        QTest::keyClick(terminal, Qt::Key_Comma, Qt::ControlModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *settings = QApplication::activeModalWidget();
        auto *edit = settings->findChild<QPushButton *>("editWorkspace");
        auto *draft = settings->findChild<QPlainTextEdit *>("profileSource");
        auto *apply = settings->findChild<QPushButton *>("profileApply");
        QTRY_VERIFY(edit && edit->isEnabled());
        const auto original = draft->toPlainText();
        QWidget *dialog = nullptr;
        QComboBox *spaces = nullptr, *environment = nullptr;
        QPushButton *stage = nullptr;
        const auto open = [&] {
            edit->click();
            QTRY_VERIFY((dialog = QApplication::activeModalWidget()) && dialog->objectName() == "workspaceSettings");
            spaces = dialog->findChild<QComboBox *>("workspaceNewSpaces");
            environment = dialog->findChild<QComboBox *>("workspaceEnvironment");
            stage = dialog->findChild<QPushButton *>("stageWorkspace");
            QTRY_VERIFY(spaces->isEnabled() && spaces->hasFocus());
            QVERIFY(!stage->isEnabled());
        };
        open();
        QCOMPARE(spaces->currentText(), "Show launcher");
        QCOMPARE(environment->currentText(), "Host");
        QVERIFY(dialog->findChild<QLabel *>("workspaceOrigins")->text().contains("daily-1"));
        QTest::keyClick(spaces, Qt::Key_Down);
        QVERIFY(stage->isEnabled());
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), settings);
        QCOMPARE(draft->toPlainText(), original);
        QVERIFY(!apply->isEnabled());

        // A newer draft wins even if the editor is already waiting for the client.
        open();
        QTest::keyClick(spaces, Qt::Key_Down);
        stage->click();
        draft->appendPlainText("# newer draft");
        QTRY_COMPARE(QApplication::activeModalWidget(), settings);
        QVERIFY(draft->toPlainText().endsWith("# newer draft") && !apply->isEnabled());

        draft->appendPlainText("[workspace]\nauto_start=true\nstartup='Browser' # imported\nenvironment='Bay'");
        open();
        QVERIFY(spaces->currentText().contains("Browser"));
        QVERIFY(environment->currentText().contains("Bay"));
        QVERIFY(dialog->findChild<QLabel *>("workspaceWarning")->text().contains("unavailable"));
        QTest::keyClick(spaces, Qt::Key_Home);
        QCOMPARE(spaces->currentText(), "Show launcher");
        QVERIFY(stage->isEnabled());
        stage->click();
        QTRY_COMPARE(QApplication::activeModalWidget(), settings);
        QTRY_VERIFY(apply->isEnabled());
        QVERIFY(draft->toPlainText().contains("startup='Browser' # imported\nenvironment='Bay'"));
        open();
        QCOMPARE(spaces->currentText(), "Show launcher");
        QVERIFY(dialog->findChild<QLabel *>("workspaceOrigins")->text().contains("Browser"));
        QTest::keyClick(spaces, Qt::Key_Down);
        QCOMPARE(spaces->currentText(), "Plain shell");
        QVERIFY(environment->currentText().contains("Bay") && !stage->isEnabled());
        QVERIFY(dialog->findChild<QLabel *>("workspaceWarning")->text().contains("Host"));
        QTest::keyClick(spaces, Qt::Key_Tab);
        QCOMPARE(QApplication::focusWidget(), environment);
        QTest::keyClick(environment, Qt::Key_Home);
        QCOMPARE(environment->currentText(), "Host");
        QVERIFY(stage->isEnabled());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".workspace-settings.png", "PNG"));
        stage->click();
        QTRY_COMPARE(QApplication::activeModalWidget(), settings);
        QTRY_VERIFY(apply->isEnabled());
        QVERIFY(draft->toPlainText().contains("Plain shell") && draft->toPlainText().contains("Host"));
        QFile profile(".config/gentrix/gentrix.toml");
        QVERIFY(profile.open(QIODevice::ReadOnly));
        QCOMPARE(QString::fromUtf8(profile.readAll()), original);
        profile.close();
        apply->click();
        QTRY_VERIFY(settings->findChild<QLabel *>("profileStatus")->text().contains("Profile applied"));
        QTest::keyClick(settings, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(terminal->hasFocus());
        QTest::keyClicks(terminal, "after");
        QTRY_VERIFY(terminal->toPlainText().contains("beforeafter"));

        auto *create = desk->findChild<QPushButton *>("newSpace");
        QTRY_VERIFY(create->isEnabled());
        QTest::mouseClick(create, Qt::LeftButton);
        QTRY_VERIFY((dialog = QApplication::activeModalWidget()) && dialog->findChild<QLineEdit *>("spaceName"));
        QTest::keyClicks(dialog->findChild<QLineEdit *>("spaceName"), "Build");
        auto *confirm = dialog->findChild<QPushButton *>("newSpaceConfirm");
        QTRY_VERIFY(confirm->isEnabled());
        QVERIFY(dialog->findChild<QLabel *>("spaceStartup")->text().contains("Plain shell on Host"));
        QTest::mouseClick(confirm, Qt::LeftButton);
        QTRY_COMPARE(desk->findChild<QListWidget *>("spaceList")->currentRow(), 1);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QPlainTextEdit *started = nullptr;
        QTRY_VERIFY((started = qobject_cast<QPlainTextEdit *>(QApplication::focusWidget())) &&
                    started != terminal && started->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(started->toPlainText().contains("gx-ready>"));
        QTest::keyClicks(started, "echo $$ > workspace-shell");
        QTest::keyClick(started, Qt::Key_Return);
        QTRY_VERIFY(started->toPlainText().count("gx-ready>") >= 2);
    }

    void recoveryEditor()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        desk->resize(1360, 700);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *terminal = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(terminal->hasFocus() && terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(terminal, "draft");
        QTest::keyClick(terminal, Qt::Key_Comma, Qt::ControlModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *settings = QApplication::activeModalWidget();
        auto *edit = settings->findChild<QPushButton *>("editRecovery");
        auto *draft = settings->findChild<QPlainTextEdit *>("profileSource");
        auto *apply = settings->findChild<QPushButton *>("profileApply");
        QTRY_VERIFY(edit && edit->isEnabled());
        draft->appendPlainText("bay_empty_seconds = 633 # unsaved");
        const auto original = draft->toPlainText();
        QWidget *dialog = nullptr;
        QComboBox *parkUnit = nullptr;
        QLineEdit *bay = nullptr;
        const auto open = [&] {
            edit->click();
            QTRY_VERIFY((dialog = QApplication::activeModalWidget()) && dialog->objectName() == "recoverySettings");
            parkUnit = dialog->findChild<QComboBox *>("parkUnit");
            bay = dialog->findChild<QLineEdit *>("bayEmptyDuration");
            QTRY_VERIFY(parkUnit->isEnabled());
        };
        open();
        QCOMPARE(bay->text(), "633");
        QCOMPARE(parkUnit->currentText(), "Unlimited");
        QCOMPARE(parkUnit->count(), 4);
        QVERIFY(!dialog->findChild<QLineEdit *>("parkDuration")->isEnabled());
        dialog->findChild<QPushButton *>("restoreRecovery")->click();
        QCOMPARE(bay->text(), "600");
        QCOMPARE(dialog->findChild<QLineEdit *>("parkDuration")->text(), "600");
        QCOMPARE(parkUnit->currentText(), "Seconds");
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), settings);
        QCOMPARE(draft->toPlainText(), original);
        open();
        auto *park = dialog->findChild<QLineEdit *>("parkDuration");
        auto *bayUnit = dialog->findChild<QComboBox *>("bayEmptyUnit");
        auto *stage = dialog->findChild<QPushButton *>("stageRecovery");
        QVERIFY(!stage->isEnabled());
        parkUnit->setCurrentIndex(2);
        park->setFocus();
        park->selectAll();
        QTest::keyClicks(park, "596524");
        QVERIFY(!stage->isEnabled());
        QTest::keyClick(park, Qt::Key_Down);
        QCOMPARE(park->text(), "596523");
        QVERIFY(stage->isEnabled());
        QTest::keyClick(park, Qt::Key_Up);
        QCOMPARE(park->text(), "596523");
        park->setText("2");
        QTest::mouseClick(dialog->findChild<QPushButton *>("parkMinus"), Qt::LeftButton);
        QCOMPARE(park->text(), "1");
        QTest::mouseClick(dialog->findChild<QPushButton *>("parkPlus"), Qt::LeftButton);
        QCOMPARE(park->text(), "2");
        bayUnit->setCurrentIndex(1);
        bay->setText("35791395");
        QVERIFY(!stage->isEnabled());
        bay->setText("35791394");
        QVERIFY(stage->isEnabled());
        bayUnit->setCurrentIndex(3);
        QVERIFY(!bay->isEnabled() && stage->isEnabled());
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".timers.png", "PNG"));
        stage->click();
        QTRY_COMPARE(QApplication::activeModalWidget(), settings);
        QTRY_VERIFY(apply->isEnabled());
        QVERIFY(draft->toPlainText().contains("park_seconds = 7200 # saved"));
        QVERIFY(draft->toPlainText().contains("bay_empty_seconds = \"unlimited\" # unsaved"));
        QFile profile(".config/gentrix/gentrix.toml");
        QVERIFY(profile.open(QIODevice::ReadOnly));
        QVERIFY(profile.readAll().contains("park_seconds = 'unlimited' # saved"));
        profile.close();
        apply->click();
        QTRY_VERIFY(edit->isEnabled() && !apply->isEnabled());
        QTest::keyClick(settings, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(terminal->hasFocus());
        QTest::keyClicks(terminal, "more");
        QTRY_VERIFY(terminal->toPlainText().contains("draftmore"));
        auto *button = desk->findChild<QPushButton *>("parkTab");
        QTRY_VERIFY(button->isEnabled());
        button->click();
        QTRY_VERIFY((dialog = QApplication::activeModalWidget()) && dialog->objectName() == "parkDialog");
        QTRY_VERIFY(dialog->findChild<QPushButton *>("parkConfirm")->isEnabled());
        QCOMPARE(dialog->findChild<QLineEdit *>("parkDuration")->text(), "7200");
        QTest::keyClick(dialog, Qt::Key_Escape);
    }

    void quietChrome()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        desk->resize(1350, 790);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *row = desk->findChild<QWidget *>("tabs")->layout();
        QTRY_COMPARE(row->count(), 2);
        auto *first = qobject_cast<QPushButton *>(row->itemAt(0)->widget());
        auto *second = qobject_cast<QPushButton *>(row->itemAt(1)->widget());
        auto *terminal = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        auto *indicators = desk->findChild<QWidget *>("spaceStatus");
        auto *summary = indicators->findChild<QLabel *>("spaceStatusText");
        auto *more = indicators->findChild<QToolButton *>("spaceStatusMore");
        auto *machine = desk->findChild<QLabel *>("compactPlace");
        auto *rail = desk->findChild<QListWidget *>("spaceList");
        const auto id = tabId(first);
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_COMPARE(first->text(), QString("App · Build && Test"));
        QVERIFY(first->shortcut().isEmpty() && first->toolTip().contains(id));
        QCOMPARE(first->accessibleName(), "App · Build & Test · " + id.left(6));
        QTRY_VERIFY(summary->isVisible() && summary->text().contains("2 tabs") && summary->text().contains("3 panes"));
        QVERIFY(summary->text().startsWith("1 parked") && !more->isVisible());
        terminal->setFocus();
        QTest::keyClicks(terminal, "abc");
        const auto write = [](const QByteArray &settings) {
            QSaveFile file(".config/gentrix/gentrix.toml");
            QVERIFY(file.open(QIODevice::WriteOnly));
            QVERIFY(file.write("schema=1\n[navigation]\n" + settings) > 0);
            QVERIFY(file.commit());
        };
        write("tab_labels='position'\nstatus_order=['tabs','panes','parked','clock']\n");
        QTRY_COMPARE(first->text(), QString("1"));
        QCOMPARE(second->text(), QString("2"));
        QVERIFY(terminal->hasFocus() && summary->text().startsWith("2 tabs"));
        QTest::keyClick(terminal, Qt::Key_F6);
        QTRY_VERIFY(first->hasFocus());
        QTest::keyClick(first, Qt::Key_Right, Qt::ControlModifier);
        QCOMPARE(first->text(), QString("2"));
        QCOMPARE(second->text(), QString("1"));
        QCOMPARE(first->accessibleName(), "App · Build & Test · " + id.left(6));
        QVERIFY(first->accessibleDescription().startsWith("Tab 2 of 2"));
        QVERIFY(first->isChecked() && tabId(first) == id);
        QTest::keyClick(first, Qt::Key_M);
        auto *chooser = desk->findChild<QListWidget *>("moreTabsList");
        QTRY_VERIFY(chooser && chooser->isVisible());
        QVERIFY(chooser->item(1)->text().contains("Build & Test · " + id.left(6)));
        QTest::keyClick(chooser, Qt::Key_Escape);
        if (first->hasFocus())
            QTest::keyClick(first, Qt::Key_Escape);
        QTRY_VERIFY(terminal->hasFocus());
        desk->resize(580, 710);
        QTRY_VERIFY(machine->isVisible() && more->isVisible());
        QCOMPARE(desk->width(), 580);
        QVERIFY(machine->text().startsWith("Local · ") && machine->text().endsWith("Home"));
        QVERIFY(summary->text().startsWith("2 tabs") && !summary->text().contains(':'));
        QTest::mouseClick(more, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activePopupWidget());
        auto *popup = qobject_cast<QMenu *>(QApplication::activePopupWidget());
        QVERIFY(popup && !popup->actions().isEmpty());
        QCOMPARE(popup->actions().last()->data().toString(), QString("clock"));
        for (auto *item : popup->actions()) {
            if (item->data().toString() == "parked")
                QCOMPARE(item->text(), QString("Parked tabs: 1"));
            QVERIFY(item->data().toString() != "tabs");
        }
        QTest::keyClick(popup, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activePopupWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(terminal->hasFocus());
        write("tab_labels='full'\nstatus_order=['clock','clock']\n");
        auto *warning = desk->findChild<QLabel *>("workspaceProfileWarning");
        QTRY_VERIFY(warning->isVisible());
        QVERIFY(summary->text().startsWith("2 tabs") && first->text() == "2");
        write("tab_labels='position'\nstatus_order=['clock','panes','parked','tabs']\n");
        QTRY_VERIFY(!warning->isVisible() && summary->text().contains(':') && !summary->text().contains("tabs"));
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".status-priority.png", "PNG"));
        desk->resize(1350, 790);
        QTRY_VERIFY(!more->isVisible() && rail->isVisible());
        QTest::mouseClick(rail->viewport(), Qt::LeftButton, {}, rail->visualItemRect(rail->item(1)).center());
        QTRY_VERIFY(summary->text().contains("0 panes") && summary->text().endsWith("0 tabs"));
        QVERIFY(summary->text().contains("1 parked"));
        auto *keys = desk->findChild<QLabel *>("keyboardHelp");
        QVERIFY(!keys->text().contains("F6") && keys->text().contains("Search"));
        QVERIFY(!desk->findChild<QScrollArea *>("tabStrip")->isVisible());
        QVERIFY(!desk->findChild<QToolButton *>("showTabs")->isVisible());
        QTest::mouseClick(rail->viewport(), Qt::LeftButton, {}, rail->visualItemRect(rail->item(0)).center());
        QTRY_VERIFY(terminal->hasFocus() && keys->text().contains("F6"));
        auto *restored = qobject_cast<QPushButton *>(row->itemAt(1)->widget());
        QVERIFY(restored->text() == "2" && tabId(restored) == id);
        write("tab_labels='full'\nstatus_order=[]\n");
        QTRY_VERIFY(!indicators->isVisible() && restored->text().contains(id.left(6)));
        QTest::keyClicks(terminal, "def");
        QTRY_VERIFY(terminal->toPlainText().contains("abcdef"));
    }

    void tabEditor()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        desk->resize(1200, 700);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *terminal = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        auto *strip = desk->findChild<QScrollArea *>("tabStrip");
        auto *handle = desk->findChild<QToolButton *>("showTabs");
        QTRY_VERIFY(terminal->hasFocus() && terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QVERIFY(!strip->isVisible() && handle->isVisible());
        QTest::mouseClick(handle, Qt::LeftButton);
        auto *tab = strip->widget()->findChild<QPushButton *>();
        QTRY_VERIFY(tab->hasFocus());
        QTest::keyClick(tab, Qt::Key_Escape);
        QTRY_VERIFY(terminal->hasFocus() && !strip->isVisible());
        QTest::keyClicks(terminal, "a");
        QTest::keyClick(terminal, Qt::Key_Comma, Qt::ControlModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *settings = QApplication::activeModalWidget();
        auto *edit = settings->findChild<QPushButton *>("editTabDisplay");
        auto *draft = settings->findChild<QPlainTextEdit *>("profileSource");
        auto *apply = settings->findChild<QPushButton *>("profileApply");
        QTRY_VERIFY(edit && edit->isEnabled());
        draft->appendPlainText("park_seconds = 633 # unsaved");
        auto original = draft->toPlainText();
        QWidget *dialog = nullptr;
        QComboBox *edge = nullptr;
        auto open = [&] {
            edit->click();
            QTRY_VERIFY((dialog = QApplication::activeModalWidget()) && dialog->objectName() == "tabDisplayEditor");
            edge = dialog->findChild<QComboBox *>("tabEdge");
            QTRY_VERIFY(edge && edge->isEnabled());
        };
        open();
        QCOMPARE(edge->currentData().toString(), "right");
        dialog->findChild<QPushButton *>("restoreTabDisplay")->click();
        QCOMPARE(edge->currentData().toString(), "top");
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), settings);
        QCOMPARE(draft->toPlainText(), original);
        open();
        auto *width = dialog->findChild<QSpinBox *>("tabWidth");
        auto *mode = dialog->findChild<QComboBox *>("tabVisibility");
        auto *stage = dialog->findChild<QPushButton *>("stageTabDisplay");
        QCOMPARE(mode->currentData().toString(), "multiple");
        QCOMPARE(width->value(), 181);
        edge->setCurrentIndex(edge->findData("left"));
        mode->setCurrentIndex(mode->findData("always"));
        width->setValue(224);
        dialog->findChild<QSpinBox *>("tabText")->setValue(120);
        auto *labels = dialog->findChild<QComboBox *>("tabLabels");
        auto *order = dialog->findChild<QListWidget *>("statusOrder");
        labels->setCurrentIndex(labels->findData("position"));
        QVERIFY(dialog->findChild<QLabel *>("tabStatusOff")->isVisible());
        for (int i = 0; i < order->count(); ++i) {
            order->setCurrentRow(i);
            QTest::keyClick(order, Qt::Key_Space);
        }
        auto *up = dialog->findChild<QPushButton *>("statusUp");
        auto *down = dialog->findChild<QPushButton *>("statusDown");
        QTest::keyClick(up, Qt::Key_Space);
        QTest::keyClick(down, Qt::Key_Space);
        for (int i = 1; i < order->count(); ++i)
            QTest::keyClick(up, Qt::Key_Space);
        QCOMPARE(order->item(0)->data(Qt::UserRole).toString(), QString("clock"));
        auto *preview = dialog->findChild<QWidget *>("tabStatusPreview");
        QTRY_VERIFY(preview->isVisible() && preview->findChild<QToolButton *>("spaceStatusMore")->isVisible());
        QTRY_VERIFY(stage->isEnabled());
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".tab-editor.png", "PNG"));
        stage->click();
        QTRY_COMPARE(QApplication::activeModalWidget(), settings);
        QTRY_VERIFY(apply->isEnabled());
        QVERIFY(draft->toPlainText().contains("633 # unsaved"));
        QVERIFY(strip->isHidden());
        apply->click();
        QTRY_VERIFY(strip->isVisible() && strip->width() == 224);
        QCOMPARE(tab->text(), QString("1"));
        QVERIFY(desk->findChild<QWidget *>("spaceStatus")->isVisible());
        QVERIFY(strip->x() < terminal->mapTo(desk.get(), QPoint()).x());
        open();
        order = dialog->findChild<QListWidget *>("statusOrder");
        QCOMPARE(order->item(0)->data(Qt::UserRole).toString(), QString("clock"));
        for (int i = 0; i < order->count(); ++i) {
            order->setCurrentRow(i);
            QTest::keyClick(order, Qt::Key_Space);
        }
        QVERIFY(dialog->findChild<QLabel *>("tabStatusOff")->isVisible());
        dialog->findChild<QPushButton *>("stageTabDisplay")->click();
        QTRY_COMPARE(QApplication::activeModalWidget(), settings);
        QTRY_VERIFY(apply->isEnabled() && draft->toPlainText().contains("status_order = []"));
        QVERIFY(desk->findChild<QWidget *>("spaceStatus")->isVisible());
        QTest::keyClick(settings, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(terminal->hasFocus());
        QTest::keyClicks(terminal, "b");
        QTRY_VERIFY(terminal->toPlainText().contains("ab"));
    }

    void independentSizing()
    {
        auto editor = makeDesk({panes.first()}, false);
        editor->show();
        QVERIFY(QTest::qWaitForWindowActive(editor.get()));
        auto *writer = editor->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(writer->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(writer->toPlainText().contains("ready"));
        auto desk = makeDesk({}, false);
        desk->resize(1440, 820);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes.last()));
        auto *leaf = desk->findChild<QWidget *>(panes.first());
        auto *screen = leaf->findChild<QPlainTextEdit *>();
        auto *size = leaf->findChild<QToolButton *>("sizeControl");
        auto *requestInput = leaf->findChild<QPushButton *>("resumeInput");
        QTRY_VERIFY(requestInput->isVisible() && screen->toPlainText().contains("ready"));
        QVERIFY(!screen->testAttribute(Qt::WA_InputMethodEnabled));
        QVERIFY(size && size->isVisible());
        QDialog *dialog = nullptr;
        QPushButton *request = nullptr, *apply = nullptr, *release = nullptr, *fit = nullptr;
        QSpinBox *columns = nullptr, *rows = nullptr;
        QCheckBox *follow = nullptr;
        QLabel *status = nullptr;
        auto inspect = [&](QToolButton *button) {
            QTest::mouseClick(button, Qt::LeftButton);
            QTRY_VERIFY(QApplication::activeModalWidget());
            dialog = qobject_cast<QDialog *>(QApplication::activeModalWidget());
            QVERIFY(dialog && dialog->objectName() == "sizeDialog");
            request = dialog->findChild<QPushButton *>("sizeRequest");
            apply = dialog->findChild<QPushButton *>("sizeApply");
            release = dialog->findChild<QPushButton *>("sizeRelease");
            fit = dialog->findChild<QPushButton *>("sizeFit");
            columns = dialog->findChild<QSpinBox *>("sizeColumns");
            rows = dialog->findChild<QSpinBox *>("sizeRows");
            follow = dialog->findChild<QCheckBox *>("sizeFollow");
            status = dialog->findChild<QLabel *>("sizeStatus");
            QVERIFY(request && apply && release && fit && columns && rows && follow && status);
        };
        auto close = [&] {
            QTest::mouseClick(dialog->findChild<QPushButton *>("sizeClose"), Qt::LeftButton);
            QTRY_VERIFY(!QApplication::activeModalWidget());
        };
        auto activate = [](QWidget *window) {
            window->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(window));
        };
        inspect(size);
        QCOMPARE(columns->value(), 80);
        QCOMPARE(rows->value(), 24);
        QCOMPARE(columns->minimum(), 1);
        QCOMPARE(rows->minimum(), 1);
        QCOMPARE(columns->maximum(), 512);
        QCOMPARE(rows->maximum(), 256);
        QVERIFY(request->isEnabled() && !apply->isEnabled() && !follow->isChecked());
        QTest::mouseClick(request, Qt::LeftButton);
        QTRY_VERIFY(status->text().contains("Size control granted"));
        QVERIFY(!QFile::exists("sizes"));
        columns->setValue(512);
        rows->setValue(256);
        QVERIFY(!apply->isEnabled());
        columns->setValue(240);
        rows->setValue(200);
        QVERIFY(apply->isEnabled());
        rows->setValue(201);
        QVERIFY(!apply->isEnabled());
        columns->setValue(96);
        rows->setValue(30);
        QTest::mouseClick(apply, Qt::LeftButton);
        QVERIFY(!apply->isEnabled());
        QTRY_VERIFY(status->text().contains("Resize applied"));
        QTRY_VERIFY(writer->toPlainText().contains("winch 96x30"));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".sizing.png", "PNG"));
        close();
        QFile notify;
        QVERIFY(notify.open(stdout, QIODevice::WriteOnly));
        notify.write("size-owned\n");
        notify.flush();
        QTRY_VERIFY(QFile::exists("blocked"));
        activate(editor.get());
        writer->setFocus();
        QTest::keyClicks(writer, "a");
        QTRY_VERIFY(screen->toPlainText().contains("received a"));
        inspect(editor->findChild<QToolButton *>("sizeControl"));
        QTest::mouseClick(request, Qt::LeftButton);
        QTRY_VERIFY(status->text().contains("refused"));
        QVERIFY(!apply->isEnabled());
        close();
        auto observer = makeDesk({panes.first()}, true);
        observer->show();
        QVERIFY(QTest::qWaitForWindowActive(observer.get()));
        QTRY_VERIFY(observer->findChild<QPlainTextEdit *>()->toPlainText().contains("winch 96x30"));
        inspect(observer->findChild<QToolButton *>("sizeControl"));
        QVERIFY(!request->isEnabled() && !apply->isEnabled());
        close();
        observer->close();
        activate(desk.get());
        auto *branch = desk->findChild<QSplitter *>();
        auto *seam = branch->handle(1);
        QTest::keyClick(seam, Qt::Key_Left);
        inspect(size);
        QVERIFY(release->isEnabled() && !follow->isChecked());
        QTest::mouseClick(fit, Qt::LeftButton);
        const auto fitted = QSize(columns->value(), rows->value());
        QVERIFY(fitted != QSize(96, 30) && fitted.isValid());
        QTest::mouseClick(apply, Qt::LeftButton);
        QTRY_VERIFY(status->text().contains("Resize applied") && release->isEnabled());
        QTRY_VERIFY(writer->toPlainText().contains(QString("winch %1x%2").arg(fitted.width()).arg(fitted.height())));
        follow->setFocus();
        QTest::keyClick(follow, Qt::Key_Space);
        QVERIFY(follow->isChecked());
        close();
        activate(desk.get());
        const auto sizes = branch->sizes();
        const auto drag = [seam](int distance) {
            QTest::mousePress(seam, Qt::LeftButton);
            QTest::mouseMove(seam, seam->rect().center() + QPoint(distance, 0));
        };
        drag(64);
        QVERIFY(branch->sizes().first() > sizes.first());
        QTest::keyClick(seam, Qt::Key_Escape);
        QTest::mouseRelease(seam, Qt::LeftButton);
        QCOMPARE(branch->sizes(), sizes);
        drag(70);
        QTest::mouseRelease(seam, Qt::LeftButton, Qt::NoModifier, QPoint(0, -30));
        QCOMPARE(branch->sizes(), sizes);
        auto *spaces = desk->findChild<QListWidget *>("spaceList");
        const auto maps = [&] {
            const auto *tab = desk->findChild<QWidget *>("tabs")->findChild<QPushButton *>();
            return std::pair{tab->icon().pixmap(36, 24).toImage(), spaces->currentItem()->icon().pixmap(36, 24).toImage()};
        };
        const auto originalMaps = maps();
        for (auto end : {QEvent::TouchCancel, QEvent::UngrabMouse}) {
            drag(94);
            QVERIFY(branch->sizes() != sizes);
            const auto preview = maps();
            QVERIFY(preview.first != originalMaps.first && preview.second != originalMaps.second);
            QEvent event(end);
            QApplication::sendEvent(seam, &event);
            QTest::mouseRelease(seam, Qt::LeftButton);
            QCOMPARE(branch->sizes(), sizes);
            QVERIFY(maps() == originalMaps);
        }
        drag(104);
        QTest::mouseRelease(seam, Qt::LeftButton);
        QTRY_COMPARE(writer->toPlainText().count("winch"), 3);
        QTRY_VERIFY(size->text().contains("Fit"));
        seam->setFocus();
        QTest::keyClick(seam, Qt::Key_Right);
        QTest::keyClick(seam, Qt::Key_Right);
        QTRY_VERIFY(size->text().contains("Fit"));
        inspect(size);
        QTRY_VERIFY(release->isEnabled());
        const auto applied = columns->value();
        QVERIFY(applied > fitted.width());
        QTest::mouseClick(fit, Qt::LeftButton);
        QCOMPARE(columns->value(), applied);
        QTRY_VERIFY(writer->toPlainText().contains(QString("winch %1x").arg(applied)));
        close();
        activate(desk.get());
        auto *balance = desk->findChild<QAction *>("balanceSplits");
        QVERIFY(balance && balance->isEnabled());
        const auto beforeBalance = branch->sizes();
        balance->trigger();
        auto *preview = QApplication::activeModalWidget();
        QVERIFY(preview && preview->objectName() == "dividerReview");
        QCOMPARE(branch->sizes(), beforeBalance);
        QTest::keyClick(preview, Qt::Key_Escape);
        activate(desk.get());
        QCOMPARE(branch->sizes(), beforeBalance);
        balance->trigger();
        QApplication::activeModalWidget()->findChild<QPushButton *>("dividerApply")->click();
        activate(desk.get());
        QTRY_VERIFY(size->text().contains("Fit"));
        inspect(size);
        const auto balanced = columns->value();
        QVERIFY(balanced < applied);
        QTRY_VERIFY(writer->toPlainText().contains(QString("winch %1x").arg(balanced)));
        close();
        activate(desk.get());
        auto *undo = desk->findChild<QAction *>("undoSizes");
        QVERIFY(undo && undo->isEnabled());
        undo->trigger();
        QCOMPARE(branch->sizes(), beforeBalance);
        QTRY_COMPARE(writer->toPlainText().count(QString("winch %1x").arg(applied)), 2);
        screen->setFocus();
        QTest::keyClick(screen, Qt::Key_S, Qt::ControlModifier | Qt::ShiftModifier);
        QTest::keyClick(seam, Qt::Key_Left);
        inspect(size);
        QVERIFY(release->isEnabled() && !fit->isEnabled() && !follow->isEnabled());
        QTest::mouseClick(release, Qt::LeftButton);
        QTRY_VERIFY(status->text().contains("Size control released"));
        QVERIFY(!follow->isChecked() && !apply->isEnabled());
        close();
        activate(desk.get());
        QTest::keyClick(screen, Qt::Key_Escape);
        notify.write("size-released\n");
        notify.flush();
        QTRY_VERIFY(QFile::exists("can-park"));
        activate(editor.get());
        writer->setFocus();
        QTest::keyClicks(writer, "b");
        QTRY_VERIFY(screen->toPlainText().contains("received b"));
        activate(desk.get());
        inspect(size);
        QTest::mouseClick(request, Qt::LeftButton);
        QTRY_VERIFY(status->text().contains("Size control granted"));
        notify.write("size-lost-ready\n");
        notify.flush();
        QTRY_VERIFY(QFile::exists("size-restart"));
        QTRY_VERIFY(!release->isEnabled() && !apply->isEnabled());
        close();
        activate(desk.get());
        QTRY_COMPARE(requestInput->text(), "Reconnect view");
        QTest::mouseClick(requestInput, Qt::LeftButton);
        QTRY_COMPARE(requestInput->text(), "Request input");
        inspect(size);
        QVERIFY(request->isEnabled() && !release->isEnabled() && !follow->isChecked());
        close();
    }

    void reconnectOriginal()
    {
        const bool cold = panes.first() == "cold";
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes.last()));
        auto *pane = desk->findChild<QWidget *>(panes.last());
        auto *terminal = pane->findChild<QPlainTextEdit *>();
        auto *button = pane->findChild<QPushButton *>("resumeInput");
        auto *refresh = desk->findChild<QPushButton *>("refreshDesk");
        QVERIFY(terminal && button && refresh);
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(terminal->toPlainText().contains("gx-ready>"));
        terminal->setFocus();
        QTest::keyClicks(terminal, "echo $$ inter");
        QTRY_VERIFY(terminal->toPlainText().contains("$$ inter"));
        const auto chord = Qt::ControlModifier | Qt::ShiftModifier;
        QTest::keyClick(terminal, Qt::Key_F, chord);
        auto *query = pane->findChild<QLineEdit *>("findQuery");
        QVERIFY(query && query->hasFocus());
        QTest::keyClicks(query, "inter");
        QTRY_COMPARE(terminal->textCursor().selectedText(), "inter");
        auto reader = makeDesk({panes.last()}, true);
        reader->show();
        QVERIFY(QTest::qWaitForWindowActive(reader.get()));
        auto *other = reader->findChild<QPlainTextEdit *>();
        auto *retry = reader->findChild<QPushButton *>("resumeInput");
        QVERIFY(other && retry);
        QTRY_VERIFY(other->toPlainText().contains("$$ inter"));
        QFile notify;
        QVERIFY(notify.open(stdout, QIODevice::WriteOnly));
        notify.write("draft-ready\n");
        notify.flush();
        QTRY_VERIFY(button->isVisible() && retry->isVisible());
        QCOMPARE(button->text(), "Reconnect view");
        QCOMPARE(retry->text(), "Reconnect view");
        QTRY_VERIFY(QFile::exists("services-ready"));
        QTest::mouseClick(retry, Qt::LeftButton);
        if (cold) {
            QTRY_VERIFY(reader->findChild<QLabel *>("hint")->text().contains("keeper changed"));
            QCOMPARE(retry->text(), "Reconnect view");
            QVERIFY(!other->testAttribute(Qt::WA_InputMethodEnabled));
        } else {
            QTRY_COMPARE(reader->findChild<QLabel *>("status")->text(), "Read-only");
            QVERIFY(!retry->isVisible());
        }
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTest::mouseClick(refresh, Qt::LeftButton);
        QTRY_VERIFY(refresh->isEnabled());
        QCOMPARE(pane->findChild<QPlainTextEdit *>(), terminal);
        QCOMPARE(query->text(), "inter");
        QCOMPARE(terminal->textCursor().selectedText(), "inter");
        if (cold) {
            bool stale = false;
            for (auto *label : desk->findChildren<QLabel *>())
                stale |= label->isVisible() && label->text().contains("keeper changed");
            QVERIFY(stale);
            QCOMPARE(button->text(), "Reconnect view");
            return;
        }
        QTRY_COMPARE(button->text(), "Request input");
        QVERIFY(!button->isEnabled());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".reconnect.png", "PNG"));
        query->setFocus();
        QTest::keyClick(query, Qt::Key_Escape);
        QTest::keyClick(terminal, Qt::Key_Escape);
        QTRY_VERIFY(button->isEnabled());
        QVERIFY(!terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(terminal, "discarded");
        QProcess list;
        list.start(QCoreApplication::applicationDirPath() + "/gentrix", {"list"});
        QVERIFY(list.waitForFinished(3000));
        QCOMPARE(list.exitCode(), 0);
        auto rows = QJsonDocument::fromJson(list.readAllStandardOutput()).array();
        QCOMPARE(rows.size(), 1);
        auto grant = rows.first().toObject()["grants"].toObject()["writer"].toObject();
        QVERIFY(grant["owner"].isNull());
        QCOMPARE(grant["generation"].toString(), "1");
        QTest::mouseClick(button, Qt::LeftButton);
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(terminal, "rupted >> continued");
        QTest::keyClick(terminal, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("continued"));
        QTRY_VERIFY(other->toPlainText().contains("interrupted >> continued"));
        QVERIFY(!retry->isVisible() && !other->testAttribute(Qt::WA_InputMethodEnabled));
    }

    void cellRectangles()
    {
        auto desk = makeDesk({panes.last()}, false);
        desk->resize(1040, 860);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *screen = desk->findChild<QPlainTextEdit *>();
        auto *hint = desk->findChild<QLabel *>("hint");
        QTRY_VERIFY(screen && screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_COMPARE(screen->document()->lastBlock().text(), "abRTZ");
        screen->setFocus();
        const auto chord = Qt::ControlModifier | Qt::ShiftModifier;
        const QString narrow = "界\n界\né\n\U0001f600\n\nR";
        const QString wide = "界\n界!\néx\n\U0001f600Q\n\nRT";
        auto copied = [&] {
            QApplication::clipboard()->setText("unchanged");
            QTest::keyClick(screen, Qt::Key_C, chord);
            return QApplication::clipboard()->text();
        };
        QTest::keyClick(screen, Qt::Key_S, chord);
        QTest::keyClick(screen, Qt::Key_Home);
        QTest::keyClick(screen, Qt::Key_Right);
        QTest::keyClick(screen, Qt::Key_Right);
        QTest::keyClick(screen, Qt::Key_R, Qt::AltModifier);
        QCOMPARE(copied(), "R");
        for (int i = 0; i < 5; ++i)
            QTest::keyClick(screen, Qt::Key_Up, Qt::ShiftModifier);
        QCOMPARE(copied(), narrow);
        QTest::keyClick(screen, Qt::Key_Right);
        QCOMPARE(copied(), wide);
        QVERIFY(hint->text().contains("2×6"));
        QCOMPARE(screen->extraSelections().size(), 5);
        QTest::keyClick(screen, Qt::Key_P, Qt::AltModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *copy = dialog->findChild<QPlainTextEdit *>("copyText");
        QCOMPARE(copy->toPlainText(), wide);
        QVERIFY(!dialog->findChild<QCheckBox *>("copyPhysical")->isEnabled());
        QTest::keyClick(dialog->findChild<QCheckBox *>("copyStyled"), Qt::Key_Space);
        QCOMPARE(paintAt(copy, 0, 0).foreground().color(), QColor("#123456"));
        QTest::mouseClick(dialog->findChild<QPushButton *>("copyConfirm"), Qt::LeftButton);
        compareClipboard(wide);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(screen->hasFocus());
        QTest::keyClick(screen, Qt::Key_Escape);
        QVERIFY(screen->extraSelections().isEmpty());
        QVERIFY(!screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClick(screen, Qt::Key_F, chord);
        auto *field = desk->findChild<QLineEdit *>("findQuery");
        QTRY_COMPARE(screen->document()->blockCount(), 30);
        field->setText("ab界Z");
        QTRY_COMPARE(desk->findChild<QLabel *>("findCount")->text(), "1 / 2");
        QTest::keyClick(field, Qt::Key_Escape);
        screen->verticalScrollBar()->setValue(0);
        auto point = [screen](int row, int offset) {
            QTextCursor cursor(screen->document()->findBlockByNumber(row));
            cursor.setPosition(cursor.position() + offset);
            return screen->cursorRect(cursor).center() + QPoint(1, 0);
        };
        auto *view = screen->viewport();
        const auto start = point(5, 3), end = point(0, 2);
        QVERIFY(view->rect().contains(start) && view->rect().contains(end));
        QTest::mousePress(view, Qt::LeftButton, Qt::AltModifier, start);
        QTest::mouseMove(view, end);
        QTest::mouseRelease(view, Qt::LeftButton, Qt::AltModifier, end);
        QCOMPARE(copied(), wide);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".rectangle.png", "PNG"));
        QTest::keyClick(screen, Qt::Key_Escape);
        QTest::keyClick(screen, Qt::Key_Escape);
        QTRY_VERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(screen, "!");
        QTRY_VERIFY(screen->toPlainText().contains("finished"));
    }

    void inspectLinks()
    {
        auto desk = makeDesk({panes.last()}, true);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *screen = desk->findChild<QPlainTextEdit *>();
        auto *hint = desk->findChild<QLabel *>("hint");
        QTRY_COMPARE(screen->document()->firstBlock().text(), "界different.test");
        auto *clipboard = QApplication::clipboard();
        clipboard->setText("untouched");
        screen->setFocus();
        QTest::keyClick(screen, Qt::Key_S, Qt::ControlModifier | Qt::ShiftModifier);
        QTest::keyClick(screen, Qt::Key_A, Qt::ControlModifier);
        QTRY_COMPARE(screen->document()->firstBlock().text(), "earlier");
        QTest::keyClick(screen, Qt::Key_Home, Qt::ControlModifier);
        QTest::keyClick(screen, Qt::Key_I, Qt::AltModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *address = dialog->findChild<QPlainTextEdit *>("linkAddress");
        QTRY_VERIFY(address && address->toPlainText() == "urn:example:old");
        auto close = [&] {
            QTest::keyClick(dialog, Qt::Key_Escape);
            QTRY_VERIFY(!QApplication::activeModalWidget());
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            screen->setFocus();
        };
        close();
        QTextCursor hit(screen->document()->findBlockByNumber(1));
        hit.movePosition(QTextCursor::NextCharacter);
        const auto point = screen->cursorRect(hit).center() + QPoint(1, 0);
        QContextMenuEvent event(QContextMenuEvent::Mouse, point, screen->viewport()->mapToGlobal(point));
        QApplication::sendEvent(screen->viewport(), &event);
        auto *menu = qobject_cast<QMenu *>(QApplication::activePopupWidget());
        QVERIFY(menu);
        auto *inspect = menu->findChild<QAction *>("inspectLink");
        QVERIFY(inspect && inspect->isEnabled());
        menu->setActiveAction(inspect);
        QTest::keyClick(menu, Qt::Key_Return);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        address = dialog->findChild<QPlainTextEdit *>("linkAddress");
        const QString expected = "https://example.org/a?b=1&c=%0A";
        QTRY_VERIFY(address && address->toPlainText() == expected);
        QCOMPARE(clipboard->text(), "untouched");
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".link.png", "PNG"));
        QFile changed("change");
        QVERIFY(changed.open(QIODevice::WriteOnly));
        changed.close();
        QTRY_VERIFY(hint->text().contains("New output"));
        QTest::mouseClick(dialog->findChild<QPushButton *>("copyLink"), Qt::LeftButton);
        QCOMPARE(clipboard->text(), expected);
        close();
        QCOMPARE(screen->textCursor().position(), 0);
        QTest::keyClick(screen, Qt::Key_I, Qt::AltModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        QTRY_VERIFY(dialog->findChild<QLabel *>("linkStatus")->text().contains("Output changed"));
        QVERIFY(!dialog->findChild<QPushButton *>("copyLink")->isEnabled());
        QCOMPARE(clipboard->text(), expected);
        close();
        QTest::keyClick(screen, Qt::Key_Escape);
        QTRY_VERIFY(screen->toPlainText().contains("changed"));
    }

    void captureScopes()
    {
        auto desk = makeDesk({panes.last()}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *screen = desk->findChild<QPlainTextEdit *>();
        auto *hint = desk->findChild<QLabel *>("hint");
        QTRY_VERIFY(screen && screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_COMPARE(screen->document()->lastBlock().text(), "END");
        screen->setFocus();
        const auto chord = Qt::ControlModifier | Qt::ShiftModifier;
        const QString grid = "more1234567\nab界éY\nTAIL\nEND";
        const QString full = "early\n0123456789" + grid;
        auto *clipboard = QApplication::clipboard();
        clipboard->setText("untouched");
        QTest::keyClick(screen, Qt::Key_S, chord);
        QTest::keyClick(screen, Qt::Key_Home);
        QTest::keyClick(screen, Qt::Key_Right, Qt::ShiftModifier);
        QCOMPARE(screen->textCursor().selectedText(), "a");
        QWidget *dialog = nullptr;
        QComboBox *scope = nullptr;
        QPlainTextEdit *text = nullptr;
        QLabel *coverage = nullptr;
        QPushButton *confirm = nullptr;
        auto open = [&](bool byMenu = false) {
            if (byMenu) {
                const auto point = screen->viewport()->rect().center();
                QContextMenuEvent context(QContextMenuEvent::Keyboard, point, screen->viewport()->mapToGlobal(point));
                QApplication::sendEvent(screen->viewport(), &context);
                auto *menu = qobject_cast<QMenu *>(QApplication::activePopupWidget());
                QVERIFY(menu);
                for (auto *action : menu->actions())
                    if (action->text() == "Capture output…")
                        menu->setActiveAction(action);
                QTest::keyClick(menu, Qt::Key_Return);
            } else {
                QTest::keyClick(screen, Qt::Key_P, Qt::AltModifier);
            }
            QTRY_VERIFY(QApplication::activeModalWidget());
            dialog = QApplication::activeModalWidget();
            scope = dialog->findChild<QComboBox *>("copyScope");
            text = dialog->findChild<QPlainTextEdit *>("copyText");
            coverage = dialog->findChild<QLabel *>("copyCoverage");
            confirm = dialog->findChild<QPushButton *>("copyConfirm");
            QVERIFY(scope && text && coverage && confirm);
        };
        auto back = [&] {
            QTRY_VERIFY(!QApplication::activeModalWidget());
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            QTRY_VERIFY(screen->hasFocus());
        };
        open();
        QCOMPARE(scope->currentText(), "Selection");
        QCOMPARE(text->toPlainText(), "a");
        scope->setCurrentText("Screen grid");
        QCOMPARE(text->toPlainText(), grid);
        scope->setCurrentText("Screen before program cursor");
        QCOMPARE(text->toPlainText(), "more1234567\nab界é");
        scope->setCurrentText("Retained history + screen");
        QVERIFY(!confirm->isEnabled());
        scope->setCurrentText("Screen grid");
        QCOMPARE(text->toPlainText(), grid);
        scope->setCurrentText("Retained history + screen");
        QTRY_COMPARE(text->toPlainText(), full);
        QVERIFY(coverage->text().contains("2 history rows"));
        auto *physical = dialog->findChild<QCheckBox *>("copyPhysical");
        auto *styled = dialog->findChild<QCheckBox *>("copyStyled");
        QVERIFY(styled && !styled->isChecked());
        QTest::keyClick(styled, Qt::Key_Space);
        QCOMPARE(paintAt(text, 0, 2).foreground().color(), QColor("#0c2238"));
        QCOMPARE(paintAt(text, 1, 9).foreground().color(), QColor("#de5a13"));
        QCOMPARE(paintAt(text, 1, 10).foreground().color(), QColor("#de5a13"));
        QTest::keyClick(physical, Qt::Key_Space);
        QCOMPARE(text->toPlainText(), "early\n0123456789\nmore123456\n7\nab界éY\nTAIL\nEND");
        QVERIFY(paintAt(text, 2, 0).fontItalic());
        QVERIFY(!paintAt(text, 2, 4).fontItalic());
        scope->setCurrentText("Last marked command");
        QVERIFY(!confirm->isEnabled());
        QTRY_COMPARE(text->toPlainText(), "arly\n");
        QVERIFY(!styled->isChecked());
        QTest::keyClick(styled, Qt::Key_Space);
        QCOMPARE(paintAt(text, 0, 0).fontWeight(), int(QFont::Bold));
        scope->setCurrentText("Last marked output");
        QTRY_COMPARE(text->toPlainText(), "0123456789more1234567\nab界éY\nTAIL");
        QTest::keyClick(styled, Qt::Key_Space);
        QVERIFY(paintAt(text, 1, 4).fontUnderline() && !paintAt(text, 1, 5).fontUnderline());
        QVERIFY(coverage->text().contains("OSC 133"));
        const auto markedCapture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!markedCapture.isEmpty())
            QVERIFY(dialog->grab().save(markedCapture + ".marked.png", "PNG"));
        QTest::keyClick(physical, Qt::Key_Space);
        QCOMPARE(text->toPlainText(), "0123456789\nmore123456\n7\nab界éY\nTAIL");
        scope->setCurrentText("Last marked command");
        QCOMPARE(text->toPlainText(), "arly\n");
        QTest::keyClick(dialog, Qt::Key_Escape);
        back();
        QCOMPARE(clipboard->text(), "untouched");
        QCOMPARE(screen->document()->blockCount(), 5);
        QCOMPARE(screen->textCursor().selectedText(), "a");

        QTest::keyClick(screen, Qt::Key_F, chord);
        auto *query = desk->findChild<QLineEdit *>("findQuery");
        QTRY_COMPARE(screen->document()->blockCount(), 7);
        QTest::keyClick(query, Qt::Key_Escape);
        QCOMPARE(screen->textCursor().selectedText(), "a");
        QCOMPARE(paintAt(screen, 0, 1).foreground().color(), QColor("#0c2238"));
        open();
        scope->setCurrentText("Last marked output");
        QTRY_COMPARE(text->toPlainText(), "0123456789more1234567\nab界éY\nTAIL");
        QFile gate("alternate");
        QVERIFY(gate.open(QIODevice::WriteOnly));
        gate.close();
        QTRY_VERIFY(hint->text().contains("New output"));
        scope->setCurrentText("Last marked command");
        QTRY_VERIFY(coverage->text().contains("Output changed"));
        QVERIFY(text->toPlainText().isEmpty() && !confirm->isEnabled());
        scope->setCurrentText("Last marked output");
        QCOMPARE(text->toPlainText(), "0123456789more1234567\nab界éY\nTAIL");
        scope->setCurrentText("Screen before program cursor");
        QCOMPARE(text->toPlainText(), "more1234567\nab界é");
        styled = dialog->findChild<QCheckBox *>("copyStyled");
        QTest::keyClick(styled, Qt::Key_Space);
        QCOMPARE(paintAt(text, 1, 4).foreground().color(), QColor("#23cf78"));
        scope->setCurrentText("Retained history + screen");
        QCOMPARE(text->toPlainText(), full);
        QTest::keyClick(styled, Qt::Key_Space);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".capture.png", "PNG"));
        QTest::mouseClick(confirm, Qt::LeftButton);
        back();
        compareClipboard(full);
        const auto rich = clipboard->mimeData()->html();
        QVERIFY(rich.contains("#0c2238") && rich.contains("#de5a13") && rich.contains("#23cf78"));
        QVERIFY(!rich.contains("undisplayed"));
        QCOMPARE(screen->textCursor().selectedText(), "a");
        QTest::keyClick(screen, Qt::Key_Escape);
        QTRY_COMPARE(screen->document()->firstBlock().text(), "<img>&alt");
        open(true);
        QCOMPARE(scope->count(), 1);
        QCOMPARE(scope->currentText(), "Screen grid");
        QVERIFY(coverage->text().contains("cursor hidden"));
        QCOMPARE(text->toPlainText(), "<img>&alt\n\n\n\n");
        QTest::keyClick(dialog->findChild<QCheckBox *>("copyStyled"), Qt::Key_Space);
        QCOMPARE(paintAt(text, 0, 1).foreground().color(), QColor("#664422"));
        QCOMPARE(paintAt(text, 0, 1).background().color(), QColor("#123456"));
        confirm->click();
        back();
        const auto html = clipboard->mimeData()->html();
        QVERIFY(!html.contains("<img", Qt::CaseInsensitive) && html.contains("&lt;img&gt;&amp;alt"));
        compareClipboard("<img>&alt\n\n\n\n");
        QTest::keyClick(screen, Qt::Key_Escape);
        QTest::keyClicks(screen, "!");
        QTRY_VERIFY(screen->toPlainText().contains("done"));
    }

    void keyboardCopy()
    {
        auto desk = makeDesk({panes.last()}, false);
        desk->resize(930, 490);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *screen = desk->findChild<QPlainTextEdit *>();
        auto *hint = desk->findChild<QLabel *>("hint");
        QTRY_VERIFY(screen && screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(screen->toPlainText().contains("last row"));
        screen->setFocus();
        const auto chord = Qt::ControlModifier | Qt::ShiftModifier;
        auto key = [&](Qt::Key code, Qt::KeyboardModifiers mods = {}) { QTest::keyClick(screen, code, mods); };
        auto keys = [&](const char *text) { QTest::keyClicks(screen, text); };
        auto *clipboard = QApplication::clipboard();
        auto copy = [&] {
            clipboard->setText("unchanged");
            key(Qt::Key_C, chord);
            return clipboard->text();
        };
        auto *bar = screen->verticalScrollBar();
        key(Qt::Key_S, chord);
        key(Qt::Key_Home);
        key(Qt::Key_Right, Qt::ShiftModifier);
        QCOMPARE(copy(), "l");
        key(Qt::Key_K, Qt::AltModifier);
        // Do not wait for the history reader before moving and copying.
        clipboard->setText("sentinel");
        keys("gg2wve");
        key(Qt::Key_C, chord);
        QTRY_COMPARE(clipboard->text(), "three");
        QVERIFY(hint->text().contains("Row 1 · Column 13"));
        keys("ob");
        QCOMPARE(copy(), "two three");
        key(Qt::Key_Escape);
        QVERIFY(!screen->textCursor().hasSelection());
        key(Qt::Key_Escape);
        QCOMPARE(copy(), "l");
        QVERIFY(!screen->testAttribute(Qt::WA_InputMethodEnabled));
        bar->setValue(14);
        const auto top = bar->value();
        key(Qt::Key_K, Qt::AltModifier);
        keys("gg");
        key(Qt::Key_BraceRight, Qt::ShiftModifier);
        QCOMPARE(screen->textCursor().blockNumber(), 2);
        key(Qt::Key_BraceRight, Qt::ShiftModifier);
        QCOMPARE(screen->textCursor().blockNumber(), 6);
        key(Qt::Key_BraceLeft, Qt::ShiftModifier);
        QCOMPARE(screen->textCursor().blockNumber(), 2);
        keys("2gg2fx");
        QVERIFY(hint->text().contains("Row 2 · Column 5"));
        key(Qt::Key_Semicolon);
        QCOMPARE(screen->textCursor().positionInBlock(), 7);
        key(Qt::Key_Comma);
        QCOMPARE(screen->textCursor().positionInBlock(), 4);
        keys("0tx;");
        QCOMPARE(screen->textCursor().positionInBlock(), 3);
        key(Qt::Key_F, Qt::ShiftModifier);
        keys("x");
        QCOMPARE(screen->textCursor().positionInBlock(), 1);
        keys("fz");
        QCOMPARE(screen->textCursor().positionInBlock(), 1);
        QVERIFY(hint->text().contains("No character match"));
        keys("4ggl");
        key(Qt::Key_Right, Qt::ShiftModifier);
        QCOMPARE(copy(), "界é");
        QVERIFY(hint->text().contains("Row 4 · Column 4"));
        key(Qt::Key_Escape);
        keys("0l");
        key(Qt::Key_V, Qt::ControlModifier);
        keys("2j");
        QCOMPARE(copy(), "界\nb\n😀");
        keys("ol");
        QCOMPARE(copy(), "界é\nbc界\n😀Q");
        key(Qt::Key_Escape);
        keys("8gg");
        key(Qt::Key_V, Qt::ShiftModifier);
        const auto line = QString(79, 'p') + "q東京z";
        QCOMPARE(copy(), line);
        key(Qt::Key_Escape);
        keys("0fz");
        QVERIFY(hint->text().contains("Row 9 · Column 5"));
        key(Qt::Key_Home);
        key(Qt::Key_End);
        QCOMPARE(screen->textCursor().positionInBlock(), 2);
        key(Qt::Key_PageDown);
        QVERIFY(screen->textCursor().blockNumber() > 8);
        key(Qt::Key_G, Qt::ShiftModifier);
        QCOMPARE(screen->textCursor().block().text(), "last row");
        key(Qt::Key_H, Qt::ShiftModifier);
        QCOMPARE(screen->textCursor().blockNumber(), bar->value());
        key(Qt::Key_M, Qt::ShiftModifier);
        const int middle = screen->textCursor().blockNumber();
        QVERIFY(middle > bar->value());
        key(Qt::Key_L, Qt::ShiftModifier);
        QVERIFY(screen->textCursor().blockNumber() > middle);
        clipboard->setText("keep");
        keys("gg9");
        key(Qt::Key_Escape);
        QVERIFY(hint->text().contains("Keyboard copy"));
        key(Qt::Key_Escape);
        QCOMPARE(bar->value(), top);
        QCOMPARE(screen->textCursor().selectedText(), "l");
        QCOMPARE(clipboard->text(), "keep");
        key(Qt::Key_K, Qt::AltModifier);
        keys("4ggvl2");
        auto *find = desk->findChild<QToolButton *>("findOutput");
        find->setFocus();
        screen->setFocus();
        keys("l");
        QCOMPARE(copy(), "a界é");
        QFile gate("alternate");
        QVERIFY(gate.open(QIODevice::WriteOnly));
        gate.close();
        QTRY_VERIFY(hint->text().contains("New output"));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".motions.png", "PNG"));
        clipboard->setText("sentinel");
        keys("y");
        QCOMPARE(clipboard->text(), "a界é");
        QVERIFY(hint->text().contains("Copied 7 UTF-8 bytes"));
        QVERIFY(!hint->text().contains("Row 4"));
        key(Qt::Key_Escape);
        QTRY_COMPARE(screen->document()->firstBlock().text(), "only-alt");
        key(Qt::Key_S, chord);
        key(Qt::Key_K, Qt::AltModifier);
        keys("ggve");
        QCOMPARE(copy(), "only");
        QVERIFY(hint->text().contains("Alternate screen only"));
        key(Qt::Key_Escape);
        key(Qt::Key_Escape);
        key(Qt::Key_Escape);
        keys("!");
        QTRY_VERIFY(screen->toPlainText().contains("complete"));
    }

    void logicalSelection()
    {
        auto desk = makeDesk({panes.last()}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *screen = desk->findChild<QPlainTextEdit *>();
        auto *hint = desk->findChild<QLabel *>("hint");
        QTRY_VERIFY(screen && screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(screen->toPlainText().contains("final"));
        screen->setFocus();
        const auto chord = Qt::ControlModifier | Qt::ShiftModifier;
        const QString path = "/tmp/café/東京-42.rs:18";
        const auto first = QString(72, 'x') + " [" + path + "]  ";
        const QString second = "  indented，final";
        auto *view = screen->viewport();
        auto point = [screen](int row, int offset) {
            QTextCursor cursor(screen->document()->findBlockByNumber(row));
            cursor.setPosition(cursor.position() + offset);
            return screen->cursorRect(cursor).center() + QPoint(1, 0);
        };
        auto copied = [&] {
            QApplication::clipboard()->setText("unchanged");
            QTest::keyClick(screen, Qt::Key_C, chord);
            return QApplication::clipboard()->text();
        };
        const auto hit = point(1, 1);
        QTest::mouseDClick(view, Qt::LeftButton, {}, hit);
        QTest::mouseRelease(view, Qt::LeftButton, {}, hit);
        QVERIFY(!screen->testAttribute(Qt::WA_InputMethodEnabled));
        QCOMPARE(copied(), path);
        QTest::mouseClick(view, Qt::LeftButton, {}, hit);
        QCOMPARE(copied(), first);
        QTest::mouseDClick(view, Qt::LeftButton, {}, point(2, 3));
        QTest::mouseMove(view, hit);
        QTest::mouseRelease(view, Qt::LeftButton, {}, hit);
        QCOMPARE(copied(), path + "]  \n  indented");
        QTest::mouseClick(view, Qt::LeftButton, {}, point(2, 13));
        QTest::keyClick(screen, Qt::Key_W, Qt::AltModifier);
        QCOMPARE(copied(), "final");
        QTest::keyClick(screen, Qt::Key_L, Qt::AltModifier);
        QCOMPARE(copied(), second);
        QTest::mouseClick(view, Qt::LeftButton, {}, hit);
        QTest::keyClick(screen, Qt::Key_L, Qt::AltModifier);
        QCOMPARE(copied(), first);
        QTest::keyClick(screen, Qt::Key_Right, Qt::ShiftModifier);
        QTest::keyClick(screen, Qt::Key_End, Qt::ShiftModifier);
        const auto exact = first + "\n" + second;
        QCOMPARE(copied(), exact);
        QTest::keyClick(screen, Qt::Key_P, Qt::AltModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        QCOMPARE(dialog->objectName(), "copyPreview");
        auto *text = dialog->findChild<QPlainTextEdit *>("copyText");
        QVERIFY(text && text->isReadOnly());
        QCOMPARE(text->toPlainText(), exact);
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        QCOMPARE(QApplication::clipboard()->text(), exact);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTest::mouseClick(desk->findChild<QPushButton *>("previewCopy"), Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        text = dialog->findChild<QPlainTextEdit *>("copyText");
        auto *split = dialog->findChild<QCheckBox *>("copyPhysical");
        auto *clean = dialog->findChild<QCheckBox *>("copyClean");
        auto *newline = dialog->findChild<QCheckBox *>("copyNewline");
        QVERIFY(split && split->isEnabled() && clean && newline && text);
        QFile gate("alternate");
        QVERIFY(gate.open(QIODevice::WriteOnly));
        gate.close();
        QTRY_VERIFY(hint->text().contains("New output"));
        QCOMPARE(text->toPlainText(), exact);
        QTest::keyClick(dialog->findChild<QCheckBox *>("copyStyled"), Qt::Key_Space);
        QTest::keyClick(split, Qt::Key_Space);
        QCOMPARE(text->toPlainText(), exact.left(80) + "\n" + exact.mid(80));
        QCOMPARE(paintAt(text, 1, 0).foreground().color(), QColor("#616365"));
        QVERIFY(paintAt(text, 2, 11).fontStrikeOut());
        QTest::keyClick(split, Qt::Key_Space);
        QTest::keyClick(clean, Qt::Key_Space);
        QTest::keyClick(newline, Qt::Key_Space);
        const auto adjusted = first.chopped(2) + "\n" + second + "\n";
        QCOMPARE(text->toPlainText(), adjusted);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".copy.png", "PNG"));
        QTest::mouseClick(dialog->findChild<QPushButton *>("copyConfirm"), Qt::LeftButton);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        compareClipboard(adjusted);
        QVERIFY(QApplication::clipboard()->mimeData()->html().contains("#c77a40"));
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(screen->hasFocus());
        QCOMPARE(copied(), exact);
        QVERIFY(!QApplication::clipboard()->mimeData()->hasHtml());
        QTest::keyClick(screen, Qt::Key_Escape);
        QTRY_COMPARE(screen->document()->firstBlock().text(), "only-alt");
        QTest::keyClick(screen, Qt::Key_S, chord);
        QTest::keyClick(screen, Qt::Key_L, Qt::AltModifier);
        QCOMPARE(copied(), "only-alt");
        QTest::keyClick(screen, Qt::Key_Escape);
        QTest::keyClicks(screen, "!");
        QTRY_VERIFY(screen->toPlainText().contains("complete"));
    }

    void terminalFind()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes.last()));
        auto *pane = desk->findChild<QWidget *>(panes.last());
        auto *screen = pane->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(screen && screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_COMPARE(screen->document()->firstBlock().text(), "EdGe");
        screen->setFocus();
        auto *hint = pane->findChild<QLabel *>("hint");
        const auto chord = Qt::ControlModifier | Qt::ShiftModifier;
        QTest::keyClick(screen, Qt::Key_F, Qt::ControlModifier);
        QTest::keyClick(screen, Qt::Key_A, Qt::ControlModifier);
        QTest::keyClick(screen, Qt::Key_S, chord);
        // Dispatch without yielding to the asynchronous history socket.
        QKeyEvent select(QEvent::KeyPress, Qt::Key_A, Qt::ControlModifier);
        QApplication::sendEvent(screen, &select);
        QVERIFY(hint->text().contains("Reading retained output"));
        QKeyEvent cancel(QEvent::KeyPress, Qt::Key_Escape, Qt::NoModifier);
        QApplication::sendEvent(screen, &cancel);
        QVERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled));
        QCOMPARE(screen->document()->blockCount(), 24);
        QTest::keyClick(screen, Qt::Key_S, chord);
        QTest::keyClick(screen, Qt::Key_A, Qt::ControlModifier);
        QTRY_VERIFY(hint->text().contains("history rows") && screen->textCursor().hasSelection());
        QTest::keyClick(screen, Qt::Key_C, chord);
        const auto retained = QApplication::clipboard()->text();
        QVERIFY(retained.startsWith("before 0\nbefore 1\n"));
        QVERIFY(retained.contains(QString(79, 'x') + " EDGE\n" + QString(79, 'y') + "界é\n"));
        QVERIFY(retained.contains(QString(79, 'z') + " EdGe\nhard\nbreak\n"));
        QVERIFY(retained.endsWith("active 18"));
        QTest::keyClick(screen, Qt::Key_Escape);
        QTest::keyClick(screen, Qt::Key_Space, Qt::ControlModifier);
        QTest::keyClick(screen, Qt::Key_G);
        auto *query = pane->findChild<QLineEdit *>("findQuery");
        auto *count = pane->findChild<QLabel *>("findCount");
        auto *scope = pane->findChild<QLabel *>("findScope");
        QVERIFY(query && query->hasFocus() && count && scope);
        QTest::keyClicks(query, " edge");
        QTRY_COMPARE(count->text(), "1 / 3");
        QCOMPARE(screen->textCursor().selectionStart(), screen->document()->findBlockByNumber(63).position() + 79);
        QTest::keyClick(query, Qt::Key_C, chord);
        QCOMPARE(QApplication::clipboard()->text(), " EDGE");
        QTest::keyClick(query, Qt::Key_Return);
        QCOMPARE(count->text(), "2 / 3");
        QTest::keyClick(query, Qt::Key_C, chord);
        QCOMPARE(QApplication::clipboard()->text(), " EdGe");
        QTest::keyClick(query, Qt::Key_Return, Qt::ShiftModifier);
        QCOMPARE(count->text(), "1 / 3");
        QTest::keyClick(query, Qt::Key_Return, Qt::ShiftModifier);
        QCOMPARE(count->text(), "3 / 3");
        QTest::keyClick(query, Qt::Key_C, chord);
        QCOMPARE(QApplication::clipboard()->text(), " edge");
        QTest::keyClick(query, Qt::Key_Return);
        QCOMPARE(count->text(), "1 / 3");
        query->setText("hardbreak");
        QCOMPARE(count->text(), "No match");
        QVERIFY(!screen->textCursor().hasSelection());
        query->setText("y界é");
        QCOMPARE(count->text(), "1 / 1");
        QTest::keyClick(query, Qt::Key_C, chord);
        QCOMPARE(QApplication::clipboard()->text(), "y界é");
        auto *casing = pane->findChild<QComboBox *>("findCase");
        auto *regex = pane->findChild<QToolButton *>("findRegex");
        QVERIFY(casing && regex && !regex->isChecked());
        query->setText(" EdGe");
        QCOMPARE(count->text(), "1 / 1");
        casing->setCurrentText("Ignore case");
        QCOMPARE(count->text(), "1 / 3");
        casing->setCurrentText("Match case");
        query->setText(" Edge");
        QCOMPARE(count->text(), "No match");
        query->setText(" EDGE");
        QCOMPARE(count->text(), "1 / 1");
        QTest::mouseClick(regex, Qt::LeftButton);
        query->setFocus();
        query->setText(" Ed.e|y界e\\p{M}");
        QTRY_COMPARE(count->text(), "1 / 2");
        QTest::keyClick(query, Qt::Key_C, chord);
        QCOMPARE(QApplication::clipboard()->text(), "y界é");
        QTest::keyClick(query, Qt::Key_Return, Qt::ShiftModifier);
        QTest::keyClick(query, Qt::Key_C, chord);
        QCOMPARE(QApplication::clipboard()->text(), " EdGe");
        query->setText("^hard\\nbreak$");
        QTRY_COMPARE(count->text(), "1 / 1");
        QTest::keyClick(query, Qt::Key_C, chord);
        QCOMPARE(QApplication::clipboard()->text(), "hard\nbreak");
        query->setText("(?=edge)");
        QTRY_COMPARE(count->text(), "No match");
        QVERIFY(!screen->textCursor().hasSelection());
        query->setText("[");
        QTRY_VERIFY(count->text().startsWith("Invalid regex"));
        QTest::keyClick(query, Qt::Key_Return);
        QVERIFY(!screen->textCursor().hasSelection());
        query->setText("(*NO_AUTO_POSSESS)(*NO_START_OPT)^(x+)+Z");
        QTRY_VERIFY(count->text().startsWith("Regex limit"));
        QVERIFY(!screen->textCursor().hasSelection());
        query->setText("active \\d+");
        QCOMPARE(count->text(), "Searching…");
        query->setText("^(?:before 0|page 12)$| EDGE$");
        QTRY_COMPARE(count->text(), "1 / 3");
        QTest::keyClick(query, Qt::Key_Return);
        QTest::keyClick(query, Qt::Key_C, chord);
        QCOMPARE(QApplication::clipboard()->text(), " EDGE");
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".regex.png", "PNG"));
        QTest::keyClick(query, Qt::Key_Escape);
        QTest::keyClick(screen, Qt::Key_F3);
        QTest::keyClick(screen, Qt::Key_C, chord);
        QCOMPARE(QApplication::clipboard()->text(), "page 12");
        QTest::keyClick(screen, Qt::Key_Escape);
        QTest::keyClick(screen, Qt::Key_F, chord);
        query = pane->findChild<QLineEdit *>("findQuery");
        count = pane->findChild<QLabel *>("findCount");
        casing = pane->findChild<QComboBox *>("findCase");
        regex = pane->findChild<QToolButton *>("findRegex");
        QCOMPARE(query->selectedText(), "^(?:before 0|page 12)$| EDGE$");
        QVERIFY(regex->isChecked());
        QCOMPARE(casing->currentText(), "Match case");
        QTRY_COMPARE(count->text(), "1 / 3");
        query->setText("active \\d+");
        QTest::keyClick(query, Qt::Key_Escape);
        QTest::keyClick(screen, Qt::Key_A, Qt::ControlModifier);
        QVERIFY(screen->textCursor().selectedText().startsWith("before 0"));
        QTest::keyClick(screen, Qt::Key_F, chord);
        QTRY_COMPARE(count->text(), "1 / 19");
        casing->setCurrentText("Smart case");
        QTest::mouseClick(regex, Qt::LeftButton);
        query->setFocus();
        query->setText(" edge");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".find.png", "PNG"));
        QVERIFY(screen->cursorRect(QTextCursor(screen->document()->findBlockByNumber(63))).top() >= 0);
        const auto anchor = screen->verticalScrollBar()->value();
        const auto selection = screen->textCursor().selectedText();
        auto release = [](const QString &file) {
            QFile gate(file);
            QVERIFY(gate.open(QIODevice::WriteOnly));
        };
        release("flood");
        QTRY_VERIFY(hint->text().contains("New output"));
        QCOMPARE(screen->verticalScrollBar()->value(), anchor);
        QCOMPARE(screen->textCursor().selectedText(), selection);
        QTest::keyClick(query, Qt::Key_Escape);
        QVERIFY(screen->hasFocus() && !screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClick(screen, Qt::Key_F3);
        QTest::keyClick(screen, Qt::Key_C, chord);
        QCOMPARE(QApplication::clipboard()->text(), " EdGe");
        auto cursor = screen->textCursor();
        cursor.setPosition(cursor.selectionEnd() + 1);
        cursor.setPosition(cursor.position() + 10, QTextCursor::KeepAnchor);
        screen->setTextCursor(cursor);
        QTest::keyClick(screen, Qt::Key_C, chord);
        QCOMPARE(QApplication::clipboard()->text(), "hard\nbreak");
        QTest::keyClick(screen, Qt::Key_Escape);
        QTRY_VERIFY(screen->toPlainText().contains("after-flood"));
        QCOMPARE(screen->document()->blockCount(), 24);
        QTest::keyClick(screen, Qt::Key_F, chord);
        query = pane->findChild<QLineEdit *>("findQuery");
        QVERIFY(query && query->hasFocus());
        QCOMPARE(query->selectedText(), " edge");
        QTest::keyClick(query, Qt::Key_Escape);
        QTest::keyClick(screen, Qt::Key_Escape);
        QVERIFY(screen->hasFocus() && screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClick(screen, Qt::Key_F, chord);
        query = pane->findChild<QLineEdit *>("findQuery");
        QVERIFY(query && query->hasFocus());
        scope = pane->findChild<QLabel *>("findScope");
        QTRY_VERIFY_WITH_TIMEOUT(scope->text().contains("Earlier output lost"), 10000);
        regex = pane->findChild<QToolButton *>("findRegex");
        count = pane->findChild<QLabel *>("findCount");
        QTest::mouseClick(regex, Qt::LeftButton);
        query->setText("x(?=x)");
        QTRY_COMPARE(count->text(), "1 / 65536");
        query->setText("x");
        QTRY_VERIFY(count->text().contains("Over 65,536"));
        QVERIFY(!screen->textCursor().hasSelection());
        QTest::mouseClick(regex, Qt::LeftButton);
        query->setFocus();
        query->setText("after-flood");
        QCOMPARE(pane->findChild<QLabel *>("findCount")->text(), "1 / 1");
        QTest::keyClick(query, Qt::Key_Escape);
        QTest::keyClick(screen, Qt::Key_A, Qt::ControlModifier);
        QVERIFY(hint->text().contains("Earlier output lost"));
        QTest::keyClick(screen, Qt::Key_C, chord);
        QVERIFY(QApplication::clipboard()->text().startsWith("flood\n"));
        QVERIFY(QApplication::clipboard()->text().endsWith("after-flood"));
        auto captureHistory = [&] {
            QTest::keyClick(screen, Qt::Key_P, Qt::AltModifier);
            QTRY_VERIFY(QApplication::activeModalWidget());
            auto *preview = QApplication::activeModalWidget();
            auto *choice = preview->findChild<QComboBox *>("copyScope");
            choice->setCurrentText("Retained history + screen");
            auto *note = preview->findChild<QLabel *>("copyCoverage");
            auto *contents = preview->findChild<QPlainTextEdit *>("copyText");
            if (screen->document()->blockCount() > 24) {
                QVERIFY(note->text().contains("Earlier output lost"));
                QCOMPARE(contents->toPlainText(), QApplication::clipboard()->text());
            } else {
                QTRY_VERIFY(note->text().contains("Output changed"));
                QVERIFY(!preview->findChild<QPushButton *>("copyConfirm")->isEnabled());
                QVERIFY(contents->toPlainText().isEmpty());
            }
            QTest::keyClick(preview, Qt::Key_Escape);
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            QTRY_VERIFY(screen->hasFocus());
        };
        captureHistory();
        QTest::keyClick(screen, Qt::Key_Escape);
        QTest::keyClick(screen, Qt::Key_S, chord);
        release("alternate");
        QTRY_VERIFY(hint->text().contains("New output"));
        QTest::keyClick(screen, Qt::Key_A, Qt::ControlModifier);
        QTRY_VERIFY(hint->text().contains("Screen only"));
        QTest::keyClick(screen, Qt::Key_C, chord);
        QVERIFY(QApplication::clipboard()->text().endsWith("after-flood"));
        QVERIFY(!QApplication::clipboard()->text().contains("private-alt"));
        captureHistory();
        QTest::mouseClick(pane->findChild<QToolButton *>("findOutput"), Qt::LeftButton);
        scope = pane->findChild<QLabel *>("findScope");
        QTRY_VERIFY(scope->text().contains("Screen only"));
        query = pane->findChild<QLineEdit *>("findQuery");
        query->setText("after-flood");
        QCOMPARE(pane->findChild<QLabel *>("findCount")->text(), "1 / 1");
        QTest::keyClick(query, Qt::Key_Escape);
        QTest::keyClick(screen, Qt::Key_Escape);
        QTRY_VERIFY(screen->toPlainText().contains("private-alt"));
        auto reader = makeDesk({panes.last()}, true);
        reader->show();
        QVERIFY(QTest::qWaitForWindowActive(reader.get()));
        auto *other = reader->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(other->toPlainText().contains("private-alt"));
        other->setFocus();
        QTest::keyClick(other, Qt::Key_A, Qt::ControlModifier);
        QTest::keyClick(other, Qt::Key_C, chord);
        QCOMPARE(QApplication::clipboard()->text().trimmed(), "private-alt");
        QVERIFY(other->accessibleDescription().contains("Alternate screen only"));
        QTest::keyClick(other, Qt::Key_Escape);
        const auto point = other->viewport()->rect().center();
        QContextMenuEvent context(QContextMenuEvent::Mouse, point, other->viewport()->mapToGlobal(point));
        QApplication::sendEvent(other->viewport(), &context);
        auto *menu = qobject_cast<QMenu *>(QApplication::activePopupWidget());
        QVERIFY(menu);
        QTest::keyClick(menu, Qt::Key_Down);
        QVERIFY(menu->activeAction() && menu->activeAction()->text() == "Select alternate screen");
        QTest::keyClick(menu, Qt::Key_Return);
        QTRY_VERIFY(other->textCursor().hasSelection());
        QCOMPARE(other->textCursor().selectedText().trimmed(), "private-alt");
        other->setFocus();
        QTest::keyClick(other, Qt::Key_F, chord);
        QVERIFY(reader->findChild<QLabel *>("findScope")->text().startsWith("Alternate screen only"));
        auto *lookup = reader->findChild<QLineEdit *>("findQuery");
        QVERIFY(lookup->text().isEmpty());
        lookup->setText("after-flood");
        QCOMPARE(reader->findChild<QLabel *>("findCount")->text(), "No match");
        lookup->setText("private-alt");
        QCOMPARE(reader->findChild<QLabel *>("findCount")->text(), "1 / 1");
        reader->close();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        screen->setFocus();
        QTest::keyClicks(screen, "!");
        QTRY_VERIFY(screen->toPlainText().contains("completed"));
    }

    void plainHistory()
    {
        auto desk = makeDesk({panes.last()}, true);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *screen = desk->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(screen->toPlainText().contains("budget-ready"));
        plainRetained(screen, true);
    }

    static void refreshMap(QWidget *map, QTreeView *tree, QLineEdit *query, int count)
    {
        auto *model = tree->model();
        auto *scope = map->findChild<QPlainTextEdit *>("mapScope");
        auto *refresh = map->findChild<QPushButton *>("mapRefresh");
        auto *status = map->findChild<QLabel *>("mapStatus");
        auto *close = map->findChild<QPushButton *>("mapClose");
        const auto held = tree->currentIndex().siblingAtColumn(3).data().toString();
        query->setText("DUPLICATE");
        scope->setPlainText("unfinished private scope");
        auto cursor = scope->textCursor();
        cursor.movePosition(QTextCursor::NextWord, QTextCursor::KeepAnchor);
        scope->setTextCursor(cursor);
        auto *bar = tree->verticalScrollBar();
        const auto top = [&] { return tree->indexAt(QPoint(10, 0)); };
        tree->scrollTo(model->index(42, 0), QAbstractItemView::PositionAtTop);
        bar->setValue(bar->value() + 5);
        const int offset = tree->visualRect(top()).top();
        QCOMPARE(offset, -5);
        const auto anchor = top().siblingAtColumn(3).data().toString();
        QVERIFY(held != anchor && !tree->viewport()->rect().intersects(tree->visualRect(tree->currentIndex())));
        // A second writer publishes an entry above the anchor. Keep both
        // positions and do not let the response take back newer focus.
        const auto publish = [&](const QString &name) {
            const auto tool = QCoreApplication::applicationDirPath() + "/gentrix";
            QProcess writer;
            writer.start(tool, {"map", "preview", name});
            QVERIFY(writer.waitForFinished(3000) && !writer.exitCode());
            const auto token = QJsonDocument::fromJson(writer.readAllStandardOutput()).object()["review"].toString();
            writer.start(tool, {"map", "import", name, token});
            QVERIFY(writer.waitForFinished(3000) && !writer.exitCode());
        };
        publish("insert.json");
        refresh->click();
        close->setFocus();
        QTRY_VERIFY(refresh->isEnabled());
        QCOMPARE(model->rowCount(), count + 1);
        QVERIFY(close->hasFocus());
        QCOMPARE(query->text(), "DUPLICATE");
        QCOMPARE(top().row(), 43);
        QCOMPARE(top().siblingAtColumn(3).data().toString(), anchor);
        QCOMPARE(tree->visualRect(top()).top(), offset);
        QCOMPARE(tree->currentIndex().siblingAtColumn(3).data().toString(), held);
        QCOMPARE(scope->toPlainText(), "unfinished private scope");
        QCOMPARE(scope->textCursor().selectedText(), cursor.selectedText());
        // Replace the test library with a second, valid library. Reuse the
        // selected ID with different metadata, then remove it altogether.
        const auto book = qEnvironmentVariable("XDG_STATE_HOME") + "/gentrix-desktop/session-map";
        QVERIFY(QFile::rename(book, book + ".original"));
        publish("replacement.json");
        tree->setFocus();
        QTest::keyClick(tree, Qt::Key_F5);
        QVERIFY(tree->hasFocus() && !refresh->isEnabled() && !scope->isEnabled());
        QTRY_VERIFY(refresh->isEnabled());
        QVERIFY(tree->hasFocus());
        QCOMPARE(model->rowCount(), 1);
        QVERIFY(!tree->currentIndex().isValid() && !scope->isEnabled() && scope->document()->isEmpty());
        QVERIFY(status->text().contains("unavailable"));
        QTest::keyClick(tree, Qt::Key_Home);
        QVERIFY(scope->isEnabled());
        scope->setPlainText("do not retarget");
        QVERIFY(QFile::rename(book, book + ".replacement"));
        publish("insert.json");
        refresh->click();
        QTRY_VERIFY(refresh->isEnabled());
        QVERIFY(!tree->currentIndex().isValid() && !scope->isEnabled() && scope->document()->isEmpty());
        QVERIFY(status->text().contains("unavailable"));
        QVERIFY(QFile::rename(book, book + ".other") && QFile::rename(book + ".original", book));
        refresh->click();
        QTRY_VERIFY(refresh->isEnabled());
        QCOMPARE(model->rowCount(), count + 1);
        QVERIFY(!tree->currentIndex().isValid() && !scope->isEnabled());
    }

    static void largeMap(QWidget *map, int count)
    {
        auto *tree = map->findChild<QTreeView *>("mapTree");
        auto *model = tree->model();
        auto *query = map->findChild<QLineEdit *>("mapTreeFind");
        auto *status = map->findChild<QLabel *>("mapTreeCount");
        auto *details = map->findChild<QPlainTextEdit *>("mapDetails");
        auto *review = map->findChild<QPushButton *>("mapTerminal");
        QTRY_COMPARE(model->rowCount(), count);
        QTRY_VERIFY(tree->hasFocus());
        auto *accessible = QAccessible::queryAccessibleInterface(tree);
        QVERIFY(accessible && accessible->text(QAccessible::Name).contains("Session Map"));
        auto *table = accessible->tableInterface();
        QVERIFY(table && table->rowCount() == count);
        QTest::keyClick(tree, Qt::Key_End);
        QTRY_COMPARE(tree->currentIndex().row(), count - 1);
        QVERIFY(tree->viewport()->rect().intersects(tree->visualRect(tree->currentIndex())));
        QVERIFY(table->cellAt(count - 1, 0)->state().selected);
        QTest::keyClick(tree, Qt::Key_Home);
        QCOMPARE(tree->currentIndex().row(), 0);
        QTest::keyClick(tree, Qt::Key_End);
        const auto target = count >= 9999 ? 5000 : count / 2;
        const auto id = QString("%1").arg(target, 32, 16, QChar('0'));
        QTest::keyClick(tree, Qt::Key_F, Qt::ControlModifier);
        QVERIFY(query->hasFocus());
        query->setText(id.toUpper());
        QCOMPARE(model->rowCount(), 1);
        QVERIFY(!tree->currentIndex().isValid());
        QVERIFY(!review->isEnabled());
        QCOMPARE(details->toPlainText(), QString());
        QTest::keyClick(query, Qt::Key_Return);
        QVERIFY(tree->hasFocus() && review->isEnabled());
        QCOMPARE(tree->currentIndex().siblingAtColumn(3).data().toString(), id);
        QVERIFY(details->toPlainText().contains(id));
        QTest::keyClick(tree, Qt::Key_Escape);
        QCOMPARE(model->rowCount(), count);
        QCOMPARE(tree->currentIndex().row(), target - 1);
        QCOMPARE(table->rowCount(), count);
        auto *cell = table->cellAt(target - 1, 0);
        QVERIFY(cell && cell->state().selected && cell->text(QAccessible::Name) == "Duplicate");
        const auto description = cell->text(QAccessible::Description);
        QVERIFY(description.startsWith(QString("Entry %1 of %2 · ").arg(target).arg(count)) && description.endsWith(id));
        QTRY_VERIFY(tree->viewport()->rect().intersects(tree->visualRect(tree->currentIndex())));
        QVERIFY(status->text().contains(QString::number(count)) && tree->viewport()->findChildren<QWidget *>().size() < 80);
        if (count == 10000) {
            const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
            if (!capture.isEmpty()) QVERIFY(map->grab().save(capture + ".map-large.png", "PNG"));
        }
        auto *refresh = map->findChild<QPushButton *>("mapRefresh");
        QTest::keyClick(tree, Qt::Key_F5);
        QVERIFY(tree->hasFocus() && !review->isEnabled() && !refresh->isEnabled());
        QTest::keyClick(tree, Qt::Key_Down);
        QVERIFY(!review->isEnabled());
        QTRY_VERIFY(refresh->isEnabled());
        QVERIFY(tree->hasFocus() && review->isEnabled());
        QCOMPARE(tree->currentIndex().row(), target);
        QVERIFY(tree->viewport()->rect().intersects(tree->visualRect(tree->currentIndex())));
        QTest::keyClick(tree, Qt::Key_Up);
        QCOMPARE(tree->currentIndex().siblingAtColumn(3).data().toString(), id);
        tree->clearSelection();
        QVERIFY(!review->isEnabled());
        QTest::keyClick(tree, Qt::Key_F, Qt::ControlModifier);
        query->setText("Dup");
        QVERIFY(!tree->currentIndex().isValid() && !review->isEnabled());
        QTest::keyClick(query, Qt::Key_F5);
        QTest::keyClicks(query, "licate");
        QTRY_VERIFY(refresh->isEnabled());
        QVERIFY(query->hasFocus() && query->text() == "Duplicate");
        QVERIFY(!tree->currentIndex().isValid() && !review->isEnabled());
        query->setText(id);
        QTest::keyClick(query, Qt::Key_Return);
        QTest::keyClick(tree, Qt::Key_Escape);
        QCOMPARE(tree->currentIndex().siblingAtColumn(3).data().toString(), id);
        if (count == 9999) {
            refreshMap(map, tree, query, count);
            if (QTest::currentTestFailed()) return;
            ++count;
            tree->setFocus();
        }
        QTest::keyClick(tree, Qt::Key_F, Qt::ControlModifier);
        query->setText("no such entry");
        QTest::keyClick(query, Qt::Key_Down);
        QVERIFY(query->hasFocus() && !review->isEnabled() && !tree->currentIndex().isValid());
        QCOMPARE(model->rowCount(), 0);
        QTest::keyClick(query, Qt::Key_Escape);
        QCOMPARE(model->rowCount(), count);
        QVERIFY(!review->isEnabled());
        QTest::keyClick(query, Qt::Key_Down);
        QVERIFY(tree->hasFocus() && review->isEnabled());
        QTest::keyClick(tree, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
    }

    void sessionMap()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        const bool native = panes.size() == 3;
        auto desk = makeDesk({}, false);
        desk->resize(1280, 760);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *left = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(left->testAttribute(Qt::WA_InputMethodEnabled));
        left->setFocus();
        QTest::keyClicks(left, "echo original");
        QTRY_VERIFY(left->toPlainText().contains("echo original"));
        const auto modal = [] { return QApplication::activeModalWidget(); };
        const auto open = [&](QWidget *origin) {
            QTest::keyClick(origin, Qt::Key_P, Qt::ControlModifier | Qt::ShiftModifier);
            QTRY_VERIFY(modal() && modal()->findChild<QPushButton *>("searchActions"));
            modal()->findChild<QPushButton *>("searchActions")->click();
            auto *field = modal()->findChild<QLineEdit *>("paletteQuery");
            field->setText("import map");
            QTest::keyClick(field, Qt::Key_Return);
            QTRY_VERIFY(modal() && modal()->objectName() == "mapDialog");
            QTRY_VERIFY(modal()->findChild<QPushButton *>("mapRefresh")->isEnabled());
        };
        const auto press = [&](const QString &name) {
            QTRY_VERIFY(modal() && modal()->findChild<QPushButton *>(name) && modal()->findChild<QPushButton *>(name)->isEnabled());
            QTest::keyClick(modal()->findChild<QPushButton *>(name), Qt::Key_Space);
        };
        const auto select = [&] {
            auto *tree = modal()->findChild<QTreeView *>("mapTree");
            auto *model = tree->model();
            QTRY_COMPARE(model->rowCount(), 2);
            QAbstractItemModelTester audit(model, QAbstractItemModelTester::FailureReportingMode::QtTest);
            const auto group = model->index(1, 0);
            QCOMPARE(group.data().toString(), "Work / API");
            QCOMPARE(model->rowCount(group), 2);
            QCOMPARE(model->index(0, 3, group).data().toString(), QString(32, 'c'));
            QCOMPARE(model->index(1, 3, group).data().toString(), QString(32, 'b'));
            const auto detail = model->index(1, 0, group).data(Qt::AccessibleDescriptionRole).toString();
            QVERIFY(detail.startsWith("Entry 2 of 2 in Work / API · Parent ID " + QString(32, 'a')));
            QVERIFY(detail.endsWith(QString(32, 'b')));
            tree->setCurrentIndex(model->index(1, 0, group));
            tree->collapse(group);
            QVERIFY(!modal()->findChild<QPushButton *>("mapTerminal")->isEnabled());
            auto *query = modal()->findChild<QLineEdit *>("mapTreeFind");
            query->setText(QString(32, 'b'));
            QCOMPARE(model->rowCount(), 1);
            QVERIFY(tree->isExpanded(model->index(0, 0)));
            QCOMPARE(model->rowCount(model->index(0, 0)), 1);
            QTest::keyClick(query, Qt::Key_Down);
            QCOMPARE(tree->currentIndex().siblingAtColumn(3).data().toString(), QString(32, 'b'));
            QTest::keyClick(tree, Qt::Key_Escape);
            QVERIFY(!tree->isExpanded(model->index(1, 0)) && !tree->currentIndex().isValid());
            QVERIFY(!modal()->findChild<QPushButton *>("mapFocus")->isEnabled());
            tree->expand(model->index(1, 0));
            tree->setCurrentIndex(model->index(1, 0, model->index(1, 0)));
        };
        open(left);
        auto *map = modal();
        if (panes.first() == "--map-size") return largeMap(map, panes[2].toInt());
        if (!native) {
            map->findChild<QLineEdit *>("mapPath")->setText(panes[3]);
            for (bool apply : {false, true}) {
                press("mapPreview");
                QTRY_VERIFY(modal() && modal()->objectName() == "mapReview");
                auto *tree = modal()->findChild<QTreeView *>("mapCandidate");
                auto *model = tree->model();
                QCOMPARE(model->rowCount(), 2);
                QCOMPARE(model->index(1, 0, model->index(1, 0)).data(Qt::UserRole).toJsonObject()["parent"].toString(), QString(32, 'a'));
                auto *query = modal()->findChild<QLineEdit *>("mapCandidateFind");
                query->setFocus();
                QTest::keyClicks(query, "notes");
                QVERIFY(!modal()->findChild<QPushButton *>("mapImport")->isEnabled());
                QVERIFY(modal()->findChild<QPlainTextEdit *>("mapProof")->toPlainText().contains("all additions"));
                QCOMPARE(model->rowCount(model->index(0, 0)), 2);
                QTest::keyClick(query, Qt::Key_Escape);
                QVERIFY(modal()->findChild<QPushButton *>("mapImport")->isEnabled());
                press(apply ? "mapImport" : "mapCancel");
                QTRY_VERIFY(modal() == map);
                if (!apply)
                    QCOMPARE(map->findChild<QTreeView *>("mapTree")->model()->rowCount(), 0);
            }
        }
        select();
        if (native)
            map->findChild<QPlainTextEdit *>("mapScope")->setPlainText(panes[2]);
        press(native ? "mapGents" : "mapTerminal");
        QTRY_VERIFY(modal() && modal()->objectName() == "mapReview");
        const auto text = modal()->findChild<QPlainTextEdit *>("mapProof")->toPlainText();
        QVERIFY2(text.contains(native ? "first" : panes[1]), qPrintable(text));
        press("mapConfirm");
        QTRY_VERIFY(modal() == map && map->findChild<QPushButton *>("mapForget")->isEnabled());
        if (!capture.isEmpty())
            QVERIFY(map->grab().save(capture + (native ? ".map-gents.png" : ".map.png"), "PNG"));
        if (native) {
            press("mapInspect");
            QTRY_VERIFY(modal() && modal()->objectName() == "gentsWork");
            auto *rows = modal()->findChild<QTreeWidget *>("gentsRows");
            QCOMPARE(rows->topLevelItemCount(), 1);
            QCOMPARE(rows->currentItem()->text(0), "first");
            QVERIFY(modal()->findChild<QPushButton *>("gentsCopy")->isEnabled());
            QVERIFY(!modal()->findChild<QPlainTextEdit *>("gentsDetails")->toPlainText().contains("never-display"));
            QTest::keyClick(modal(), Qt::Key_Escape);
            QTRY_VERIFY(modal() == map);
            QTest::keyClick(map, Qt::Key_Escape);
            return;
        }
        QTest::keyClick(map, Qt::Key_Escape);
        QTRY_VERIFY(!modal());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *right = desk->findChild<QWidget *>(panes[2])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(right->testAttribute(Qt::WA_InputMethodEnabled));
        right->setFocus();
        QTest::keyClicks(right, "echo separate");
        QTRY_VERIFY(right->toPlainText().contains("echo separate"));
        open(right);
        select();
        press("mapFocus");
        QTRY_VERIFY(!modal());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(left->hasFocus());
        QTest::keyClicks(left, "-intact > receipt");
        QTest::keyClick(left, Qt::Key_Return);
        QTRY_VERIFY(QFileInfo::exists("receipt"));
        desk->findChild<QPushButton *>("navigateBack")->click();
        QTRY_VERIFY(right->hasFocus());
        QVERIFY(right->toPlainText().contains("echo separate"));
    }

    void gentsReply()
    {
        const auto owner = QJsonDocument::fromJson(panes[1].toUtf8()).object();
        const auto verified = QJsonDocument::fromJson(panes[2].toUtf8()).object();
        QFile expected("expected-reply");
        QVERIFY(expected.open(QIODevice::ReadOnly));
        const auto text = QString::fromUtf8(expected.readAll());
        QVERIFY(!text.isEmpty());
        QWidget parent;
        parent.show();
        showGents(&parent, owner, verified);
        const auto modal = [] { return QApplication::activeModalWidget(); };
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsWork");
        auto *work = modal();
        work->findChild<QPushButton *>("gentsHistory")->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsRequests");
        auto *history = modal();
        auto *rows = history->findChild<QTreeWidget *>("gentsRequestRows");
        auto *reply = history->findChild<QPushButton *>("gentsReadReply");
        auto *refresh = history->findChild<QPushButton *>("gentsRequestRefresh");
        auto *usage = history->findChild<QPushButton *>("gentsReadUsage");
        QVERIFY(usage && !usage->isEnabled());
        QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
        QVERIFY(reply && !reply->isEnabled());
        const auto found = rows->findItems(panes[3], Qt::MatchExactly, 4);
        QCOMPARE(found.size(), 1);
        rows->setCurrentItem(found.first());
        QVERIFY(reply->isEnabled());
        refresh->click();
        QVERIFY(!reply->isEnabled());
        QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
        QVERIFY(reply->isEnabled() && !history->findChild<QPlainTextEdit *>("gentsReplyBody"));
        const auto clipboard = QApplication::clipboard()->text();
        QTest::keyClick(reply, Qt::Key_Space);
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsReply");
        auto *body = modal()->findChild<QPlainTextEdit *>("gentsReplyBody");
        auto *state = modal()->findChild<QLabel *>("gentsReplyStatus");
        QTRY_VERIFY_WITH_TIMEOUT(!state->text().startsWith("Checking"), 9000);
        QVERIFY2(state->text().contains("Selected assistant message") && state->text().contains("Complete"), qPrintable(state->text()));
        QVERIFY(body && body->isReadOnly());
        QCOMPARE(body->toPlainText(), text);
        auto *accessible = QAccessible::queryAccessibleInterface(body);
        QVERIFY(accessible && accessible->textInterface());
        QCOMPARE(accessible->textInterface()->text(0, text.size()), text);
        QCOMPARE(QApplication::clipboard()->text(), clipboard);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(modal()->grab().save(capture + ".reply.png", "PNG"));
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_VERIFY(modal() == history && !history->findChild<QPlainTextEdit *>("gentsReplyBody"));
        QCOMPARE(rows->currentItem()->text(4), panes[3]);
        QFile evidence("expected-usage");
        QVERIFY(evidence.open(QIODevice::ReadOnly));
        const auto page = QJsonDocument::fromJson(evidence.readAll()).object();
        const auto call = page["calls"].toArray().first().toObject();
        QVERIFY(usage->isEnabled());
        QTest::keyClick(usage, Qt::Key_Space);
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsUsage");
        auto *summary = modal()->findChild<QLabel *>("gentsUsageStatus");
        QTRY_VERIFY_WITH_TIMEOUT(!summary->text().startsWith("Checking"), 9000);
        QVERIFY2(summary->text().contains("Input + output tokens: " + page["observedTokens"].toString()), qPrintable(summary->text()));
        auto *calls = modal()->findChild<QTreeWidget *>("gentsCalls");
        QCOMPARE(calls->topLevelItemCount(), 1);
        QVERIFY(calls->currentItem());
        QCOMPARE(calls->currentItem()->text(5), call["input"].toString());
        QCOMPARE(calls->currentItem()->text(6), call["output"].toString());
        auto *detail = modal()->findChild<QPlainTextEdit *>("gentsCallDetails");
        QVERIFY(detail && detail->isReadOnly());
        auto *view = QAccessible::queryAccessibleInterface(detail);
        QVERIFY(view && view->textInterface());
        QVERIFY(view->textInterface()->text(0, detail->toPlainText().size()).contains(call["callId"].toString()));
        QVERIFY(detail->toPlainText().contains("Model: local") && detail->toPlainText().contains("Limit tokens: Unknown"));
        QCOMPARE(QApplication::clipboard()->text(), clipboard);
        if (!capture.isEmpty())
            QVERIFY(modal()->grab().save(capture + ".usage.png", "PNG"));
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_VERIFY(modal() == history);
        QCOMPARE(rows->currentItem()->text(4), panes[3]);
        history->close();
        work->close();
    }

    void questionTasks()
    {
        const bool earlier = panes[2] == "earlier";
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        const auto modal = [] { return QApplication::activeModalWidget(); };
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *terminal = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        terminal->setFocus();
        QTest::keyClicks(terminal, "echo kept");
        QTRY_VERIFY(terminal->toPlainText().contains("echo kept"));
        QTest::keyClick(terminal, Qt::Key_P, Qt::ControlModifier | Qt::ShiftModifier);
        QTRY_VERIFY(modal());
        modal()->findChild<QPushButton *>("searchActions")->click();
        auto *field = modal()->findChild<QLineEdit *>("paletteQuery");
        field->setText(earlier ? "Question Inbox" : "Gents sessions");
        QTest::keyClick(field, Qt::Key_Return);
        if (!earlier) {
            QTRY_VERIFY(modal() && modal()->objectName() == "gentsWork");
            modal()->findChild<QPushButton *>("gentsInboxOpen")->click();
        }
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsInbox");
        auto *inbox = modal();
        auto *check = inbox->findChild<QPushButton *>("gentsOriginTasks");
        QVERIFY(check && !check->isEnabled());
        auto *questions = inbox->findChild<QTreeWidget *>("gentsQuestionRows");
        QTRY_COMPARE_WITH_TIMEOUT(questions->topLevelItemCount(), 1, 9000);
        QTest::keyClick(questions, Qt::Key_Home);
        QTRY_VERIFY(check->isEnabled());
        QTest::keyClick(check, Qt::Key_Space);
        QVERIFY(!check->isEnabled());
        QTRY_VERIFY_WITH_TIMEOUT(modal() && modal()->objectName() == "gentsOrigin", 9000);
        auto *dialog = modal();
        const auto metadata = dialog->findChild<QPlainTextEdit *>("originRequest")->toPlainText();
        QVERIFY(metadata.contains(panes[6]) && metadata.contains(panes[7]) && !metadata.contains("Which file?"));
        auto *rows = dialog->findChild<QTreeWidget *>("originTasks");
        auto *inspect = dialog->findChild<QPushButton *>("originPreview");
        auto *copy = dialog->findChild<QPushButton *>("originCopy");
        QCOMPARE(rows->topLevelItemCount(), 3);
        QVERIFY(!inspect->isEnabled() && !copy->isEnabled());
        rows->setFocus();
        QTest::keyClick(rows, Qt::Key_Home);
        QTRY_VERIFY(inspect->isEnabled());
        QTest::keyPress(rows, Qt::Key_Return);
        QTest::keyClick(rows, Qt::Key_Down);
        QTest::keyClick(rows, Qt::Key_Up);
        QTest::keyRelease(rows, Qt::Key_Return);
        QCOMPARE(modal(), dialog);
        const auto choose = [&](const QString &pane) {
            rows->setFocus();
            QTest::keyClick(rows, Qt::Key_Home);
            for (int i = 0; i < 2 && rows->currentItem()->text(1) != pane; ++i)
                QTest::keyClick(rows, Qt::Key_Down);
            QCOMPARE(rows->currentItem()->text(1), pane);
            QCOMPARE(rows->currentItem()->text(2), earlier ? "Earlier" : "Current");
            const auto task = rows->currentItem()->text(0);
            QTest::keyClick(copy, Qt::Key_Space);
            QCOMPARE(QApplication::clipboard()->text(), task);
            if (!capture.isEmpty() && !earlier && pane == panes[3])
                QVERIFY(dialog->grab().save(capture + ".origin-tasks.png", "PNG"));
            QTest::keyClick(rows, Qt::Key_Return);
            QTRY_VERIFY(modal() && modal()->objectName() == "taskSearch");
            auto *query = modal()->findChild<QLineEdit *>("searchQuery");
            QVERIFY(query->isReadOnly() && query->text() == task);
            QVERIFY(!modal()->findChild<QPushButton *>("searchActions")->isVisible());
            QVERIFY(!modal()->findChild<QPushButton *>("searchOutput")->isVisible());
        };
        auto *back = desk->findChild<QPushButton *>("navigateBack");
        const auto preview = [&] { return modal()->findChild<QPlainTextEdit *>("searchPreview")->toPlainText(); };
        if (earlier) {
            choose(panes[3]);
            auto *history = modal()->findChild<QPushButton *>("searchHistory");
            QTRY_VERIFY(history->isVisible() && history->isEnabled());
            QVERIFY(!modal()->findChild<QPushButton *>("searchJump")->isEnabled());
            QTest::keyClick(history, Qt::Key_Space);
            QTRY_VERIFY(preview().contains(panes[3]) && history->text().contains("Inspect saved layout"));
            if (!capture.isEmpty()) QVERIFY(modal()->grab().save(capture + ".origin-saved.png", "PNG"));
            QTest::keyClick(modal(), Qt::Key_Escape);
            QTRY_COMPARE(modal(), dialog);
            QTest::keyClick(dialog, Qt::Key_Escape);
            QTRY_COMPARE(modal(), inbox);
            QVERIFY(questions->currentItem()->text(3) == panes[6]);
            QTest::keyClick(inbox, Qt::Key_Escape);
            QTRY_VERIFY(!modal());
            QVERIFY(!back->isEnabled());
            return;
        }
        choose(panes[5]);
        QTRY_VERIFY(preview().contains("Pane removed") && preview().contains(panes[5]));
        QVERIFY(!preview().contains("private-removed") && !modal()->findChild<QPushButton *>("searchJump")->isEnabled());
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), dialog);
        QCOMPARE(rows->currentItem()->text(1), panes[5]);
        choose(panes[4]);
        QTRY_VERIFY(preview().contains("Parked") && preview().contains(panes[4]));
        QVERIFY(!modal()->findChild<QPushButton *>("searchJump")->isEnabled());
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), dialog);
        choose(panes[3]);
        QTRY_VERIFY(preview().contains("Moved") && preview().contains(panes[3]));
        QCOMPARE(modal()->findChild<QTreeWidget *>("searchResults")->topLevelItemCount(), 1);
        QVERIFY(!back->isEnabled() && terminal->isVisible());
        if (!capture.isEmpty()) QVERIFY(modal()->grab().save(capture + ".origin-moved.png", "PNG"));
        QTest::keyClick(modal()->findChild<QLineEdit *>("searchQuery"), Qt::Key_Return);
        QTRY_VERIFY(!modal());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(back->isEnabled() && desk->findChild<QWidget *>(panes[3]));
        auto *moved = desk->findChild<QWidget *>(panes[3])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(moved->hasFocus());
        QVERIFY(!moved->testAttribute(Qt::WA_InputMethodEnabled));
        back->click();
        QTRY_VERIFY(terminal->hasFocus() && terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(terminal, "-draft > origin-proof");
        QTest::keyClick(terminal, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("origin-proof"));
    }

    void gentsOldest()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        const auto modal = [] { return QApplication::activeModalWidget(); };
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *terminal = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        terminal->setFocus();
        QTest::keyClicks(terminal, "echo still");
        QTRY_VERIFY(terminal->toPlainText().contains("echo still"));
        QWidget *dialog = nullptr;
        QTreeWidget *rows = nullptr;
        QLabel *notice = nullptr;
        QPlainTextEdit *route = nullptr;
        QPushButton *snooze = nullptr, *restore = nullptr, *read = nullptr;
        const auto open = [&](bool leader = false) {
            QVERIFY(terminal->hasFocus());
            if (leader) {
                QTest::keyClick(terminal, Qt::Key_Space, Qt::ControlModifier);
                QTest::keyClick(terminal, Qt::Key_N);
            } else {
                QTest::keyClick(terminal, Qt::Key_N, Qt::ControlModifier | Qt::ShiftModifier);
            }
            QTRY_VERIFY(modal() && modal()->objectName() == "gentsInbox");
            dialog = modal();
            rows = dialog->findChild<QTreeWidget *>("gentsQuestionRows");
            notice = dialog->findChild<QLabel *>("gentsAttention");
            route = dialog->findChild<QPlainTextEdit *>("gentsInboxRoute");
            snooze = dialog->findChild<QPushButton *>("gentsSnooze");
            restore = dialog->findChild<QPushButton *>("gentsRestore");
            read = dialog->findChild<QPushButton *>("gentsReadQuestion");
            QTRY_COMPARE_WITH_TIMEOUT(rows->topLevelItemCount(), 2, 9000);
        };
        const auto close = [&] {
            QCOMPARE(modal(), dialog);
            QVERIFY(!dialog->findChild<QPlainTextEdit *>("gentsQuestionBody"));
            QTest::keyClick(dialog, Qt::Key_Escape);
            QTRY_VERIFY(!modal());
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            QTRY_VERIFY(terminal->hasFocus());
        };
        for (int i : {0, 1}) {
            open(i == 1);
            QTRY_VERIFY(notice->text().contains("Active:"));
            QVERIFY2(snooze->isEnabled(), qPrintable(notice->text() + " · focus: " +
                     (dialog->focusWidget() ? dialog->focusWidget()->objectName() : QString("none"))));
            QVERIFY(rows->hasFocus() && rows->currentItem() == rows->topLevelItem(i));
            QVERIFY(read->isEnabled() && dialog->findChild<QPushButton *>("gentsOriginTasks")->isEnabled());
            QVERIFY(route->toPlainText().contains(panes[2 + i]) && !route->toPlainText().contains("Which file?"));
            const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
            if (i && !capture.isEmpty()) QVERIFY(dialog->grab().save(capture + ".oldest-active.png", "PNG"));
            snooze->click();
            QTRY_VERIFY_WITH_TIMEOUT(restore->isEnabled(), 9000);
            QCOMPARE(rows->currentItem(), rows->topLevelItem(i));
            close();
        }
        open();
        QTRY_VERIFY(notice->text().contains("Active: 0 · Snoozed: 2"));
        QVERIFY(!read->isEnabled() && rows->selectedItems().isEmpty() && route->toPlainText().isEmpty());
        for (int i : {1, 0}) {
            rows->setCurrentItem(rows->topLevelItem(i));
            QVERIFY(restore->isEnabled());
            restore->click();
            QTRY_VERIFY_WITH_TIMEOUT(snooze->isEnabled(), 9000);
            QCOMPARE(rows->currentItem(), rows->topLevelItem(i));
        }
        close();
        const auto area = qEnvironmentVariable("XDG_STATE_HOME") + "/gentrix-desktop";
        // Delay the real projection. A newer choice or a cleared filter
        // must win even when the action was waiting for the first row.
        for (bool browse : {true, false}) {
            const int fd = ::open(QFile::encodeName(area), O_RDONLY | O_DIRECTORY | O_CLOEXEC);
            QVERIFY(fd >= 0 && ::flock(fd, LOCK_EX) == 0);
            open();
            QVERIFY(!read->isEnabled() && notice->text().contains("Checking local snoozes"));
            if (browse) {
                QTest::keyClick(rows, Qt::Key_End);
                QCOMPARE(rows->currentItem(), rows->topLevelItem(1));
                QVERIFY(read->isEnabled() && route->toPlainText().contains(panes[3]));
            } else {
                auto *find = dialog->findChild<QLineEdit *>("gentsInboxFind");
                QTest::keyClick(rows, Qt::Key_F, Qt::ControlModifier);
                QTRY_VERIFY(find->hasFocus());
                QTest::keyClicks(find, "second");
                QTest::keyClick(find, Qt::Key_Escape);
                QVERIFY(find->text().isEmpty());
                rows->setFocus();
            }
            QCOMPARE(::close(fd), 0);
            QTRY_VERIFY(notice->text().contains("Active: 2"));
            QCOMPARE(read->isEnabled(), browse);
            if (browse) QVERIFY(route->toPlainText().contains(panes[3]));
            else QVERIFY(rows->selectedItems().isEmpty() && route->toPlainText().isEmpty());
            close();
        }
        const auto record = area + "/question-snoozes";
        const auto mode = QFile::permissions(record);
        QVERIFY(QFile::setPermissions(record, mode | QFile::ReadGroup));
        open();
        QTRY_VERIFY(notice->text().contains("Local snoozes unavailable"));
        QVERIFY(!read->isEnabled() && rows->selectedItems().isEmpty());
        QVERIFY(QFile::setPermissions(record, mode));
        QTRY_VERIFY(notice->text().contains("Active: 2"));
        QVERIFY(!read->isEnabled() && rows->selectedItems().isEmpty());
        close();
        QTest::keyClicks(terminal, "-here > oldest-proof");
        QTest::keyClick(terminal, Qt::Key_Return);
        QTRY_VERIFY(QFileInfo::exists("oldest-proof"));
    }

    void gentsInbox()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        const auto modal = [] { return QApplication::activeModalWidget(); };
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *terminal = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        terminal->setFocus();
        QTest::keyClicks(terminal, "echo kept");
        QTRY_VERIFY(terminal->toPlainText().contains("echo kept"));
        QTest::keyClick(terminal, Qt::Key_P, Qt::ControlModifier | Qt::ShiftModifier);
        QTRY_VERIFY(modal());
        modal()->findChild<QPushButton *>("searchActions")->click();
        auto *field = modal()->findChild<QLineEdit *>("paletteQuery");
        field->setText("Question Inbox");
        QTest::keyClick(field, Qt::Key_Return);
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsInbox");
        auto *dialog = modal();
        auto *rows = dialog->findChild<QTreeWidget *>("gentsQuestionRows");
        auto *refresh = dialog->findChild<QPushButton *>("gentsQuestionRefresh");
        auto *read = dialog->findChild<QPushButton *>("gentsReadQuestion");
        auto *status = dialog->findChild<QLabel *>("gentsQuestionStatus");
        auto *route = dialog->findChild<QPlainTextEdit *>("gentsInboxRoute");
        QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
        QVERIFY2(rows->topLevelItemCount() == 2, qPrintable(status->text()));
        QVERIFY(!read->isEnabled() && route->isReadOnly() && route->toPlainText().isEmpty());
        QCOMPARE(rows->topLevelItem(0)->text(0), "focus");
        QCOMPARE(rows->topLevelItem(1)->text(0), "second");
        QTest::keyClick(rows, Qt::Key_Home);
        QCOMPARE(rows->currentItem(), rows->topLevelItem(0));
        QVERIFY(read->isEnabled() && route->toPlainText().contains(panes[4]));
        QTest::keyClick(rows, Qt::Key_End);
        QCOMPARE(rows->currentItem(), rows->topLevelItem(1));
        QVERIFY(read->isEnabled());
        const auto address = route->toPlainText();
        QVERIFY2(address.contains(panes[5]) && !address.contains(panes[4]), qPrintable(address));
        QVERIFY(!address.contains("Which file?") && !address.contains("Local review"));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto *links = dialog->findChild<QPushButton *>("gentsOriginTasks");
        QVERIFY(links && links->isEnabled());
        QTest::mousePress(links, Qt::LeftButton);
        QTest::keyClick(rows, Qt::Key_Home);
        QTest::keyClick(rows, Qt::Key_End);
        QTest::mouseRelease(links, Qt::LeftButton);
        QVERIFY(links->isEnabled() && modal() == dialog);
        QTest::keyClick(links, Qt::Key_Space);
        QTRY_VERIFY_WITH_TIMEOUT(modal() && modal()->objectName() == "gentsOrigin", 9000);
        QVERIFY(modal()->findChild<QLabel *>("originStatus")->text().contains("No task linked"));
        QVERIFY(!modal()->findChild<QPushButton *>("originPreview")->isVisible());
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), dialog);
        dialog->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(dialog));
        QTRY_VERIFY(links->hasFocus());
        QCOMPARE(route->toPlainText(), address);
        auto *snooze = dialog->findChild<QPushButton *>("gentsSnooze");
        auto *restore = dialog->findChild<QPushButton *>("gentsRestore");
        auto *notice = dialog->findChild<QLabel *>("gentsAttention");
        QTRY_VERIFY(snooze->isEnabled() && !restore->isEnabled());
        QVERIFY(notice->text().contains("Active: 2 · Snoozed: 0"));
        auto *oldest = dialog->findChild<QPushButton *>("gentsOldestActive");
        auto *filter = dialog->findChild<QLineEdit *>("gentsInboxFind");
        auto *matches = dialog->findChild<QLabel *>("gentsInboxMatches");
        QVERIFY(oldest && oldest->isEnabled() && filter && matches);
        QTest::mousePress(snooze, Qt::LeftButton);
        QTest::keyClick(rows, Qt::Key_Home);
        QVERIFY(snooze->isEnabled());
        QTest::mouseRelease(snooze, Qt::LeftButton);
        QVERIFY(refresh->isEnabled() && snooze->isEnabled() && !restore->isEnabled());
        QTest::keyClick(rows, Qt::Key_End);
        QCOMPARE(route->toPlainText(), address);
        QTest::keyPress(oldest, Qt::Key_Space);
        filter->setText(panes[5]);
        filter->clear();
        QTest::keyRelease(oldest, Qt::Key_Space);
        QCOMPARE(route->toPlainText(), address);
        // One failed private read must not suppress its sibling. A failed
        // inventory check cannot report either absence as a resolution.
        const auto home = qEnvironmentVariable("GENTRIX_GENTS_HOME");
        const auto mode = QFile::permissions(home);
        QVERIFY(QFile::setPermissions(home, mode | QFile::ExeGroup));
        read->click();
        QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
        QTRY_VERIFY(notice->text().contains("Active: 1 · Snoozed: 0 · Unverified: 1"));
        QCOMPARE(rows->currentItem()->text(4), "Unverified");
        QCOMPARE(route->toPlainText(), address);
        QVERIFY(!links->isEnabled());
        QVERIFY(!read->isEnabled() && !snooze->isEnabled() && !restore->isEnabled() && oldest->isEnabled());
        if (!capture.isEmpty()) QVERIFY(dialog->grab().save(capture + ".inbox-unverified.png", "PNG"));
        refresh->click();
        QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
        QCOMPARE(rows->topLevelItemCount(), 2);
        QVERIFY(!oldest->isEnabled() && !read->isEnabled() && !snooze->isEnabled());
        QVERIFY(notice->text().contains("Active count unknown"));
        QVERIFY(status->text().contains("Last snapshot retained"));
        QVERIFY(QFile::setPermissions(home, mode));
        refresh->click();
        QTRY_VERIFY_WITH_TIMEOUT(snooze->isEnabled(), 9000);
        QCOMPARE(route->toPlainText(), address);
        QVERIFY(notice->text().contains("Active: 2 · Snoozed: 0"));
        QTest::keyClick(oldest, Qt::Key_Space);
        QTRY_VERIFY(rows->hasFocus() && rows->currentItem() == rows->topLevelItem(0));
        QVERIFY(modal() == dialog && route->toPlainText().contains(panes[4]));
        QTest::keyClick(rows, Qt::Key_F, Qt::ControlModifier);
        QTRY_VERIFY(filter->hasFocus());
        filter->setText("Which file?");
        QCOMPARE(matches->text(), "Showing 0 of 2");
        QTest::keyClick(filter, Qt::Key_Return);
        QVERIFY(filter->hasFocus() && !rows->currentItem() && route->toPlainText().isEmpty());
        QVERIFY(!read->isEnabled() && !oldest->isEnabled() && !restore->isEnabled() && !snooze->isEnabled());
        filter->setText(panes[5]);
        QCOMPARE(matches->text(), "Showing 1 of 2");
        QVERIFY(oldest->isEnabled() && !read->isEnabled() && rows->topLevelItem(0)->isHidden());
        QTest::keyClick(filter, Qt::Key_Down);
        QVERIFY(rows->hasFocus() && rows->currentItem() == rows->topLevelItem(1));
        QTest::keyClick(rows, Qt::Key_Home);
        QCOMPARE(rows->currentItem(), rows->topLevelItem(1));
        QCOMPARE(route->toPlainText(), address);
        QTest::keyClick(snooze, Qt::Key_Space);
        QVERIFY(!read->isEnabled() && !refresh->isEnabled());
        QTRY_VERIFY_WITH_TIMEOUT(restore->isEnabled(), 9000);
        QVERIFY(!snooze->isEnabled() && read->isEnabled() && refresh->isEnabled());
        QCOMPARE(rows->topLevelItemCount(), 2);
        QCOMPARE(rows->currentItem()->text(4), "Snoozed");
        QCOMPARE(rows->topLevelItem(0)->text(4), "Active");
        QVERIFY(notice->text().contains("Active: 1 · Snoozed: 1"));
        QVERIFY(!oldest->isEnabled()); // no active matches, even with one active elsewhere
        filter->setText("SECOND");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".inbox-snooze.png", "PNG"));
        refresh->click();
        auto *close = dialog->findChild<QPushButton *>("gentsQuestionClose");
        close->setFocus();
        QTRY_VERIFY_WITH_TIMEOUT(restore->isEnabled(), 9000);
        QVERIFY(close->hasFocus() && !oldest->isEnabled());
        QCOMPARE(filter->text(), "SECOND");
        QCOMPARE(matches->text(), "Showing 1 of 2");
        QCOMPARE(route->toPlainText(), address);
        rows->setFocus();
        QTest::keyClick(rows, Qt::Key_Escape);
        QVERIFY(filter->text().isEmpty() && oldest->isEnabled() && modal() == dialog);
        QTest::keyClick(oldest, Qt::Key_Space);
        QCOMPARE(rows->currentItem(), rows->topLevelItem(0));
        QTest::keyClick(snooze, Qt::Key_Space);
        QTRY_VERIFY_WITH_TIMEOUT(restore->isEnabled(), 9000);
        QVERIFY(notice->text().contains("Active: 0 · Snoozed: 2") && !oldest->isEnabled());
        QTest::keyClick(rows, Qt::Key_End);
        QTest::keyClick(restore, Qt::Key_Space);
        QTRY_VERIFY_WITH_TIMEOUT(snooze->isEnabled(), 9000);
        QTest::keyClick(rows, Qt::Key_Home);
        QVERIFY(restore->isEnabled() && oldest->isEnabled());
        QTest::keyClick(oldest, Qt::Key_Space);
        QCOMPARE(route->toPlainText(), address); // skip the earlier, still snoozed document
        QTest::keyClick(rows, Qt::Key_Home);
        QTest::keyClick(restore, Qt::Key_Space);
        QTRY_VERIFY_WITH_TIMEOUT(snooze->isEnabled(), 9000);
        QTest::keyClick(rows, Qt::Key_End);
        QCOMPARE(route->toPlainText(), address);
        QTRY_VERIFY_WITH_TIMEOUT(snooze->isEnabled(), 9000);
        QCOMPARE(rows->currentItem()->text(4), "Active");
        QVERIFY(notice->text().contains("Active: 2 · Snoozed: 0"));
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".inbox.png", "PNG"));
        // A second local client changes attention while this snapshot is
        // open. Neither the file notification nor timer may move the row.
        const auto entry = rows->currentItem()->data(0, Qt::UserRole).toJsonObject();
        filter->setText(entry["item"].toObject()["requestId"].toString());
        QCOMPARE(matches->text(), "Showing 1 of 2");
        route->selectAll();
        const auto marked = route->textCursor().selectedText();
        QVERIFY(!marked.isEmpty());
        QProcess client;
        client.setProgram(QCoreApplication::applicationDirPath() + "/gentrix");
        client.setArguments({"gents", "attention"});
        client.start();
        client.write(QJsonDocument(QJsonArray{entry}).toJson());
        client.closeWriteChannel();
        QVERIFY(client.waitForFinished(3000) && client.exitCode() == 0);
        const auto revision = QJsonDocument::fromJson(client.readAllStandardOutput()).object()["revision"].toString();
        QVERIFY(!revision.isEmpty());
        client.setArguments({"tabs"});
        client.start();
        QVERIFY(client.waitForFinished(3000) && client.exitCode() == 0);
        const auto owner = QJsonDocument::fromJson(client.readAllStandardOutput()).object()["layout"].toObject()["instance"].toObject();
        client.setArguments({"gents", "snooze", "2", revision, "--instance", owner["boot"].toString(), owner["keeper"].toString()});
        client.start();
        client.write(QJsonDocument(entry).toJson());
        client.closeWriteChannel();
        QVERIFY(client.waitForFinished(9000) && client.exitCode() == 0);
        QTRY_VERIFY(restore->isEnabled());
        QCOMPARE(rows->currentItem()->text(4), "Snoozed");
        QVERIFY(!oldest->isEnabled());
        QTRY_VERIFY(snooze->isEnabled());
        QCOMPARE(rows->currentItem()->text(4), "Active");
        QVERIFY(oldest->isEnabled());
        QCOMPARE(route->toPlainText(), address);
        QCOMPARE(route->textCursor().selectedText(), marked);
        QTest::keyClick(read, Qt::Key_Space);
        QTRY_VERIFY_WITH_TIMEOUT(read->isEnabled(), 9000);
        QVERIFY2(modal() && modal()->objectName() == "gentsQuestion", qPrintable(status->text()));
        const auto source = modal()->findChild<QPlainTextEdit *>("gentsQuestionSource")->toPlainText();
        QVERIFY(source.contains(panes[5]) && source.contains("Session: second") && !source.contains(panes[4]));
        QVERIFY(modal()->findChild<QPlainTextEdit *>("gentsQuestionBody")->toPlainText().contains("Which file?"));
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), dialog);

        // Dismiss a different question externally. The original row moves,
        // but the selection must stay on its document, not its old index.
        QProcess issuer;
        issuer.start(panes[2], {"automation", "mailbox", "dismiss", panes[4], "--graphql", panes[3], "--output", "json"});
        QVERIFY(issuer.waitForFinished(8000) && issuer.exitCode() == 0);
        refresh->click();
        QVERIFY(!read->isEnabled() && route->toPlainText().isEmpty());
        QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
        QCOMPARE(rows->topLevelItemCount(), 1);
        QVERIFY(rows->currentItem() && rows->currentItem()->text(0) == "second" && read->isEnabled());
        QCOMPARE(route->toPlainText(), address);
        QCOMPARE(matches->text(), "Showing 1 of 1");
        filter->setText(panes[4]);
        QVERIFY(!oldest->isEnabled() && !read->isEnabled() && !rows->currentItem());
        QTest::keyClick(filter, Qt::Key_Escape);
        QVERIFY(!rows->currentItem() && !read->isEnabled());
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(!modal());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(terminal->hasFocus());
        QTest::keyClicks(terminal, "-draft > inbox-proof");
        QTest::keyClick(terminal, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("inbox-proof"));
    }

    void gentsQuestions()
    {
        const bool answered = panes.first() == "--gents-answered";
        const auto doc = panes.last();
        const auto owner = QJsonDocument::fromJson(panes[1].toUtf8()).object();
        const auto verified = QJsonDocument::fromJson(panes[2].toUtf8()).object();
        const auto scope = verified["sessions"].toArray().first().toObject()["scope"].toObject();
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        const auto modal = [] { return QApplication::activeModalWidget(); };
        QWidget parent;
        parent.show();
        showGents(&parent, owner, verified);
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsWork");
        auto *work = modal();
        auto *open = work->findChild<QPushButton *>("gentsOpenQuestions");
        QVERIFY(open && open->isEnabled());
        open->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsQuestions");
        auto *list = modal();
        auto *rows = list->findChild<QTreeWidget *>("gentsQuestionRows");
        auto *refresh = list->findChild<QPushButton *>("gentsQuestionRefresh");
        auto *read = list->findChild<QPushButton *>("gentsReadQuestion");
        auto *status = list->findChild<QLabel *>("gentsQuestionStatus");
        QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
        QVERIFY2(rows->topLevelItemCount() == 1, qPrintable(status->text()));
        QVERIFY(rows->selectedItems().isEmpty() && !read->isEnabled());
        auto *row = rows->topLevelItem(0);
        QCOMPARE(row->text(0), doc);
        const auto stamp = row->text(1), request = row->text(3);
        QVERIFY(!stamp.isEmpty() && !request.isEmpty());
        for (int i = 0; i < rows->columnCount(); ++i) {
            QVERIFY(!row->text(i).contains("Local review"));
            QVERIFY(!row->text(i).contains("Which file?"));
        }
        rows->setCurrentItem(row);
        QVERIFY(read->isEnabled());
        QTest::keyClick(rows, Qt::Key_Return);
        QCOMPARE(modal(), list);
        refresh->click();
        QVERIFY(!read->isEnabled() && !rows->isEnabled());
        QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
        QVERIFY(read->isEnabled() && rows->currentItem());
        QCOMPARE(rows->currentItem()->text(0), doc);
        QCOMPARE(rows->currentItem()->text(1), stamp);
        QVERIFY(!list->findChild<QPlainTextEdit *>("gentsQuestionBody"));
        if (!capture.isEmpty())
            QVERIFY(list->grab().save(capture + ".questions.png", "PNG"));

        if (!answered) {
            read->click();
            QTRY_VERIFY_WITH_TIMEOUT(modal() && modal()->objectName() == "gentsQuestion", 9000);
            const auto home = qEnvironmentVariable("GENTRIX_GENTS_HOME");
            const auto mode = QFile::permissions(home);
            QVERIFY(QFile::setPermissions(home, mode | QFile::ExeGroup));
            auto *pending = modal()->findChild<QPushButton *>("gentsCheckResolution");
            pending->click();
            QVERIFY(!pending->isEnabled());
            QTest::keyClick(modal(), Qt::Key_Escape);
            QTRY_VERIFY(modal() == list && !list->findChild<QPlainTextEdit *>("gentsQuestionBody"));
            QCOMPARE(rows->currentItem()->text(5), "Open");
            QVERIFY(read->isEnabled());
            refresh->click();
            QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
            QVERIFY(!read->isEnabled() && rows->currentItem()->text(5) == "Unverified");
            QVERIFY(QFile::setPermissions(home, mode));
            refresh->click();
            QTRY_VERIFY_WITH_TIMEOUT(read->isEnabled(), 9000);
            QCOMPARE(rows->currentItem()->text(0), doc);
            QCOMPARE(rows->currentItem()->text(5), "Open");
        }
        const auto before = QApplication::clipboard()->text();
        QTest::keyClick(read, Qt::Key_Space);
        QTRY_VERIFY_WITH_TIMEOUT(read->isEnabled(), 9000);
        QVERIFY2(modal() && modal()->objectName() == "gentsQuestion", qPrintable(status->text()));
        auto *body = modal()->findChild<QPlainTextEdit *>("gentsQuestionBody");
        QVERIFY(body && body->isReadOnly());
        auto *accessible = QAccessible::queryAccessibleInterface(body);
        QVERIFY(accessible && accessible->textInterface());
        const auto text = body->toPlainText();
        QVERIFY(text.contains("Local review") && text.contains("Which file?"));
        QVERIFY(text.contains("[one] Notes") && text.contains("[two] Index"));
        auto *source = modal()->findChild<QPlainTextEdit *>("gentsQuestionSource");
        QVERIFY(source && source->isReadOnly());
        const auto route = source->toPlainText();
        QVERIFY(route.contains(doc) && route.contains(stamp) && route.contains(request) && route.contains("sha256:"));
        for (const auto *key : {"sessionId", "nodeDid", "agentDid", "requesterDid"})
            QVERIFY(route.contains(scope[key].toString()));
        QCOMPARE(QApplication::clipboard()->text(), before);
        if (!capture.isEmpty())
            QVERIFY(modal()->grab().save(capture + ".question.png", "PNG"));
        auto *check = modal()->findChild<QPushButton *>("gentsCheckResolution");
        auto *resolution = modal()->findChild<QLabel *>("gentsQuestionOutcome");
        QTest::keyClick(check, Qt::Key_Space);
        QVERIFY(!check->isEnabled());
        QTRY_VERIFY_WITH_TIMEOUT(check->isEnabled(), 9000);
        QVERIFY2(resolution->text().contains("Still open"), qPrintable(resolution->text()));
        QCOMPARE(rows->currentItem()->text(0), doc);
        auto *question = modal();
        auto *input = question->findChild<QPushButton *>("gentsWinningInput");
        auto *output = question->findChild<QPushButton *>("gentsWinningOutput");
        auto *usage = question->findChild<QPushButton *>("gentsWinningUsage");
        auto *tools = question->findChild<QPushButton *>("gentsWinningTools");
        QVERIFY(tools && !tools->isVisible());
        QJsonObject expected;
        QVERIFY(!input->isVisible() && !output->isVisible() && !usage->isVisible());

        if (!answered) {
            const auto home = qEnvironmentVariable("GENTRIX_GENTS_HOME");
            const auto mode = QFile::permissions(home);
            for (int outage = 0; outage < 2; ++outage) {
                QVERIFY(QFile::setPermissions(home, mode | QFile::ExeGroup));
                check->click();
                QTRY_VERIFY_WITH_TIMEOUT(check->isEnabled(), 9000);
                QVERIFY(resolution->text().contains("Resolution unknown"));
                QVERIFY(!read->isEnabled() && !input->isVisible() && !output->isVisible());
                QCOMPARE(rows->topLevelItemCount(), 1);
                QCOMPARE(rows->currentItem()->text(0), doc);
                QCOMPARE(rows->currentItem()->text(5), "Unverified");
                QCOMPARE(body->toPlainText(), text);
                QVERIFY(QFile::setPermissions(home, mode));
                check->click();
                QTRY_VERIFY_WITH_TIMEOUT(check->isEnabled(), 9000);
                QVERIFY(resolution->text().contains("Still open") && read->isEnabled());
                QCOMPARE(rows->currentItem()->text(5), "Open");
            }
        }
        // Only the external issuer changes the mailbox.
        if (answered) {
            QFile ready("reading-question");
            QVERIFY(ready.open(QIODevice::WriteOnly));
            ready.close();
            QTRY_VERIFY_WITH_TIMEOUT(QFile::exists("check-response"), 85000);
            QFile file("linked-request");
            QVERIFY(file.open(QIODevice::ReadOnly));
            expected = QJsonDocument::fromJson(file.readAll()).object();
            check->click();
            QTRY_VERIFY_WITH_TIMEOUT(check->isEnabled(), 9000);
            QVERIFY2(resolution->text().contains("accepted a response"), qPrintable(resolution->text()));
            QVERIFY(resolution->text().contains(expected["documentId"].toString()));
            QVERIFY(resolution->text().contains(expected["requestId"].toString()));
            QVERIFY(!question->findChild<QPlainTextEdit *>("gentsMessageBody"));
            QVERIFY(!question->findChild<QPlainTextEdit *>("gentsReplyBody"));
            QVERIFY(input->isVisible() && output->isVisible() && usage->isVisible());
            if (!capture.isEmpty())
                QVERIFY(question->grab().save(capture + ".question-accepted.png", "PNG"));
            for (auto *button : {input, output}) {
                const bool answer = button == input;
                QTest::keyClick(button, Qt::Key_Space);
                QVERIFY(modal() && modal() != question);
                auto *snapshot = modal()->findChild<QPlainTextEdit *>(answer ? "gentsMessageBody" : "gentsReplyBody");
                auto *state = modal()->findChild<QLabel *>(answer ? "gentsMessageStatus" : "gentsReplyStatus");
                QVERIFY(snapshot && snapshot->isReadOnly() && state);
                QTRY_VERIFY_WITH_TIMEOUT(!state->text().startsWith("Checking"), 9000);
                QVERIFY2(state->text().contains("completed"), qPrintable(state->text()));
                QCOMPARE(snapshot->toPlainText(), expected[answer ? "message" : "reply"].toString());
                QTest::keyClick(modal(), Qt::Key_Escape);
                QTRY_COMPARE(modal(), question);
            }
            QTest::keyClick(usage, Qt::Key_Space);
            auto *details = modal()->findChild<QPlainTextEdit *>("gentsCallDetails");
            QVERIFY(details && details->isReadOnly());
            QTRY_VERIFY_WITH_TIMEOUT(details->toPlainText().contains(expected["call"].toString()), 9000);
            QTest::keyClick(modal(), Qt::Key_Escape);
            QTRY_COMPARE(modal(), question);
            QVERIFY(tools->isVisible());
            QTest::keyClick(tools, Qt::Key_Space);
            QTRY_VERIFY(modal() && modal()->objectName() == "gentsTools");
            auto *summary = modal()->findChild<QLabel *>("gentsToolsStatus");
            QTRY_VERIFY_WITH_TIMEOUT(summary->text().contains("Observed:"), 9000);
            QCOMPARE(modal()->findChild<QTreeWidget *>("gentsToolRows")->topLevelItemCount(), expected["tools"].toInt());
            QTest::keyClick(modal(), Qt::Key_Escape);
            QTRY_COMPARE(modal(), question);
            check->click();
            QVERIFY(!tools->isVisible());
            QVERIFY(!input->isVisible() && !output->isVisible() && !usage->isVisible());
            QTRY_VERIFY_WITH_TIMEOUT(input->isVisible(), 9000);
        } else {
            QProcess issuer;
            issuer.start(panes[3], {"automation", "mailbox", "dismiss", doc, "--graphql", panes[4], "--output", "json"});
            QVERIFY(issuer.waitForFinished(8000));
            QCOMPARE(issuer.exitStatus(), QProcess::NormalExit);
            QCOMPARE(issuer.exitCode(), 0);
            check->click();
            QTRY_VERIFY_WITH_TIMEOUT(check->isEnabled(), 9000);
            QVERIFY2(resolution->text().contains("Dismissed in Gents"), qPrintable(resolution->text()));
            QVERIFY(resolution->text().contains("No answer recorded"));
            QVERIFY(!input->isVisible() && !output->isVisible() && !usage->isVisible());
        }
        QCOMPARE(body->toPlainText(), text);
        QCOMPARE(source->toPlainText(), route);
        QCOMPARE(QApplication::clipboard()->text(), before);
        if (!capture.isEmpty())
            QVERIFY(modal()->grab().save(capture + (answered ? ".accepted-again.png" : ".question-resolution.png"), "PNG"));
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_VERIFY(modal() == list && !list->findChild<QPlainTextEdit *>("gentsQuestionBody"));
        QVERIFY(!read->isEnabled() && rows->topLevelItemCount() == 0);
        QVERIFY(status->text().contains("confirmed the selected question is closed"));
        refresh->click();
        QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
        QVERIFY2(status->text().contains("No open questions"), qPrintable(status->text()));
        QVERIFY(!read->isEnabled() && rows->topLevelItemCount() == 0 && rows->selectedItems().isEmpty());
        list->close();
        if (answered) {
            QTRY_COMPARE(modal(), work);
            work->findChild<QPushButton *>("gentsHistory")->click();
            QTRY_VERIFY(modal() && modal()->objectName() == "gentsRequests");
            auto *history = modal();
            auto *records = history->findChild<QTreeWidget *>("gentsRequestRows");
            auto *inspect = history->findChild<QPushButton *>("gentsReadTools");
            auto *reload = history->findChild<QPushButton *>("gentsRequestRefresh");
            QTRY_VERIFY_WITH_TIMEOUT(reload->isEnabled(), 9000);
            QVERIFY(!inspect->isEnabled());
            for (const auto &id : {request, expected["latest"].toString()}) {
                const auto matches = records->findItems(id, Qt::MatchExactly, 4);
                QCOMPARE(matches.size(), 1);
                records->setCurrentItem(matches.first());
                QVERIFY(inspect->isEnabled());
                reload->click();
                QVERIFY(!inspect->isEnabled());
                QTRY_VERIFY_WITH_TIMEOUT(inspect->isEnabled(), 9000);
                QVERIFY(!history->findChild<QPlainTextEdit *>("gentsToolDetails"));
                QTest::keyClick(inspect, Qt::Key_Space);
                QTRY_VERIFY(modal() && modal()->objectName() == "gentsTools");
                auto *summary = modal()->findChild<QLabel *>("gentsToolsStatus");
                QTRY_VERIFY_WITH_TIMEOUT(summary->text().contains("Observed:"), 9000);
                auto *table = modal()->findChild<QTreeWidget *>("gentsToolRows");
                auto *detail = modal()->findChild<QPlainTextEdit *>("gentsToolDetails");
                QVERIFY(detail && detail->isReadOnly());
                if (id == request) {
                    QCOMPARE(table->topLevelItemCount(), 1);
                    QVERIFY(table->currentItem());
                    QCOMPARE(table->currentItem()->text(1), "mailbox");
                    auto *view = QAccessible::queryAccessibleInterface(detail);
                    QVERIFY(view && view->textInterface());
                    const auto contents = view->textInterface()->text(0, detail->toPlainText().size());
                    QVERIFY(contents.contains(expected["sourceTool"].toString()));
                    QVERIFY(!contents.contains("Which file?") && !contents.contains("Local review"));
                    if (!capture.isEmpty())
                        QVERIFY(modal()->grab().save(capture + ".tools.png", "PNG"));
                } else {
                    QCOMPARE(table->topLevelItemCount(), 0);
                    QVERIFY(summary->text().contains("No tool records observed") && detail->toPlainText().isEmpty());
                }
                QTest::keyClick(modal(), Qt::Key_Escape);
                QTRY_VERIFY(modal() == history && !history->findChild<QPlainTextEdit *>("gentsToolDetails"));
                QCOMPARE(records->currentItem()->text(4), id);
                QCOMPARE(QApplication::clipboard()->text(), before);
            }
            history->close();
        }
        work->close();
    }

    void gentsUpdates()
    {
        const auto owner = QJsonDocument::fromJson(panes[1].toUtf8()).object();
        const auto verified = QJsonDocument::fromJson(panes[2].toUtf8()).object();
        const auto scope = verified["sessions"].toArray().first().toObject()["scope"].toObject();
        QWidget parent;
        parent.show();
        showGents(&parent, owner, verified);
        const auto modal = [] { return QApplication::activeModalWidget(); };
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsWork");
        auto *work = modal();
        work->findChild<QPushButton *>("gentsHistory")->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsRequests");
        auto *history = modal();
        auto *rows = history->findChild<QTreeWidget *>("gentsRequestRows");
        auto *summary = history->findChild<QLabel *>("gentsUpdates");
        auto *refresh = history->findChild<QPushButton *>("gentsRequestRefresh");
        auto *field = history->findChild<QLineEdit *>("gentsRequestFind");
        auto *mark = history->findChild<QPushButton *>("gentsMarkRead");
        auto *undo = history->findChild<QPushButton *>("gentsMarkUnread");
        auto *next = history->findChild<QPushButton *>("gentsNextUnread");
        auto *input = history->findChild<QPushButton *>("gentsReadMessage");
        auto *target = history->findChild<QLineEdit *>("gentsRequestTarget");
        QVERIFY(mark && undo && next && !mark->isEnabled() && !undo->isEnabled());
        QTRY_VERIFY_WITH_TIMEOUT(summary->text().contains("2 unread of 2"), 9000);
        QVERIFY(next->isEnabled() && !input->isEnabled());
        QTest::keyClick(next, Qt::Key_Space);
        QCOMPARE(rows->currentItem(), rows->topLevelItem(0));
        const auto request = rows->currentItem()->text(4);
        const auto doc = rows->currentItem()->text(9);
        const auto other = rows->topLevelItem(1)->text(4);
        QVERIFY(!doc.isEmpty() && target->text().contains(doc));
        QVERIFY(mark->isEnabled() && !undo->isEnabled() && !history->findChild<QPlainTextEdit *>("gentsMessageBody"));
        for (auto *button : {mark, input, history->findChild<QPushButton *>("gentsReadReply"),
                             history->findChild<QPushButton *>("gentsReadUsage"), history->findChild<QPushButton *>("gentsReadTools")}) {
            QVERIFY(button && button->isEnabled());
            QTest::mousePress(button, Qt::LeftButton);
            rows->setCurrentItem(rows->topLevelItem(1));
            QVERIFY(button->isEnabled());
            QTest::mouseRelease(button, Qt::LeftButton);
            QVERIFY(modal() == history && refresh->isEnabled() && mark->isEnabled());
            QCOMPARE(rows->currentItem()->text(4), other);
            rows->setCurrentItem(rows->topLevelItem(0));
        }
        QTest::keyClick(next, Qt::Key_Space);
        QCOMPARE(rows->currentItem()->text(4), other);
        QTest::keyClick(next, Qt::Key_Space);
        QCOMPARE(rows->currentItem()->text(4), request);
        field->setText(request);
        QTest::keyClick(mark, Qt::Key_Space);
        QVERIFY(!refresh->isEnabled() && !input->isEnabled() && !mark->isEnabled());
        QTRY_VERIFY_WITH_TIMEOUT(undo->isEnabled(), 9000);
        QVERIFY(!next->isEnabled() && summary->text().contains("1 unread of 2"));
        QCOMPARE(rows->currentItem()->text(7), "Read");
        input->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsMessage");
        auto *body = modal()->findChild<QPlainTextEdit *>("gentsMessageBody");
        QTRY_COMPARE_WITH_TIMEOUT(body->toPlainText(), QString("same private text"), 9000);
        // Finish the selected request behind an already open private view.
        QProcess issuer;
        issuer.start(panes[3], {"utils", "debug", "request", "interrupt", request, "--node-did", scope["nodeDid"].toString(),
                                "--output", "json", "--graphql", panes[4]});
        QVERIFY(issuer.waitForFinished(6000) && !issuer.exitCode());
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), history);
        QCOMPARE(rows->currentItem()->text(1), "pending");
        QCOMPARE(rows->currentItem()->text(7), "Read");
        undo->click();
        QTRY_VERIFY_WITH_TIMEOUT(summary->text().contains("Refresh before marking"), 9000);
        QVERIFY(!mark->isEnabled() && !undo->isEnabled());
        refresh->click();
        QTRY_VERIFY_WITH_TIMEOUT(summary->text().contains("2 unread of 2"), 9000);
        QVERIFY(mark->isEnabled() && !undo->isEnabled());
        QCOMPARE(rows->currentItem()->text(9), doc);
        QCOMPARE(rows->currentItem()->text(1), "interrupted");
        QCOMPARE(rows->currentItem()->text(7), "Unread");
        QVERIFY(rows->currentItem()->text(8).contains('T'));
        mark->click();
        QTRY_VERIFY_WITH_TIMEOUT(undo->isEnabled(), 9000);
        field->setText(other);
        QVERIFY(!mark->isEnabled() && !undo->isEnabled() && target->text().isEmpty());
        next->click();
        QCOMPARE(rows->currentItem()->text(4), other);
        input->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsMessage");
        QTRY_COMPARE_WITH_TIMEOUT(modal()->findChild<QPlainTextEdit *>("gentsMessageBody")->toPlainText(), QString("same private text"), 9000);
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), history);
        QVERIFY(summary->text().contains("1 unread of 2") && mark->isEnabled());
        // Another client undoes the hidden row. No movement, query change
        // or replacement of a text selection in this window's address.
        target->selectAll();
        const auto address = target->selectedText();
        const QStringList guard{"--instance", owner["boot"].toString(), owner["keeper"].toString()};
        QProcess client;
        client.setProgram(QCoreApplication::applicationDirPath() + "/gentrix");
        client.setArguments(QStringList{"gents", "updates", QString::fromUtf8(QJsonDocument(scope).toJson(QJsonDocument::Compact))} + guard);
        client.start();
        QVERIFY(client.waitForFinished(9000) && !client.exitCode());
        const auto page = client.readAllStandardOutput();
        const auto first = QJsonDocument::fromJson(page).object()["requests"].toArray().first();
        QCOMPARE(first.toObject()["requestId"].toString(), request);
        client.setArguments(QStringList{"gents", "read-state"} + guard);
        client.start();
        client.write(page);
        client.closeWriteChannel();
        QVERIFY(client.waitForFinished(3000) && !client.exitCode());
        const auto current = QJsonDocument::fromJson(client.readAllStandardOutput()).object()["marks"].toObject()[doc].toObject();
        QVERIFY(current["read"].toBool());
        QTest::keyPress(mark, Qt::Key_Space);
        client.setArguments(QStringList{"gents", "mark-unread", current["revision"].toString()} + guard);
        client.start();
        client.write(QJsonDocument(QJsonObject{{"scope", scope}, {"request", first}}).toJson());
        client.closeWriteChannel();
        QVERIFY(client.waitForFinished(9000) && !client.exitCode());
        QTRY_VERIFY(summary->text().contains("2 unread of 2"));
        QTest::keyRelease(mark, Qt::Key_Space);
        QVERIFY(refresh->isEnabled() && mark->isEnabled() && !undo->isEnabled());
        QCOMPARE(target->selectedText(), address);
        QCOMPARE(field->text(), other);
        QCOMPARE(rows->currentItem()->text(4), other);
        field->clear();
        mark->click();
        QTRY_VERIFY_WITH_TIMEOUT(undo->isEnabled(), 9000);
        QVERIFY(next->isEnabled());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) QVERIFY(history->grab().save(capture + ".updates.png", "PNG"));
        undo->click();
        QTRY_VERIFY_WITH_TIMEOUT(mark->isEnabled(), 9000);
        QVERIFY(summary->text().contains("2 unread of 2"));
        QFile local(qEnvironmentVariable("XDG_STATE_HOME") + "/gentrix-desktop/request-reads");
        QVERIFY(local.open(QIODevice::ReadWrite));
        const auto intact = local.readAll();
        QVERIFY(!intact.isEmpty() && local.resize(0));
        local.close();
        QTRY_VERIFY(summary->text().contains("Updates unknown"));
        QVERIFY(!mark->isEnabled() && !undo->isEnabled() && !next->isEnabled() && input->isEnabled());
        QCOMPARE(rows->currentItem()->text(7), "Unknown");
        QCOMPARE(rows->currentItem()->text(4), other);
        if (!capture.isEmpty()) QVERIFY(history->grab().save(capture + ".updates-unavailable.png", "PNG"));
        QVERIFY(local.open(QIODevice::WriteOnly) && local.write(intact) == intact.size());
        local.close();
        QTRY_VERIFY(summary->text().contains("2 unread of 2"));
        rows->clearSelection();
        QVERIFY(!mark->isEnabled() && !undo->isEnabled() && next->isEnabled());
        history->close();
        QTRY_COMPARE(modal(), work);
        work->close();
    }

    void gentsReading()
    {
        const auto owner = QJsonDocument::fromJson(panes[1].toUtf8()).object();
        const auto verified = QJsonDocument::fromJson(panes[2].toUtf8()).object();
        const auto scope = verified["sessions"].toArray().first().toObject()["scope"].toObject();
        QWidget parent;
        parent.show();
        showGents(&parent, owner, verified);
        const auto modal = [] { return QApplication::activeModalWidget(); };
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsWork");
        auto *work = modal();
        for (bool pending : {false, true}) {
            work->findChild<QPushButton *>(pending ? "gentsPending" : "gentsHistory")->click();
            QTRY_VERIFY(modal() && modal() != work);
            auto *dialog = modal();
            auto *tree = dialog->findChild<QTreeWidget *>("gentsRequestRows");
            auto *refresh = dialog->findChild<QPushButton *>("gentsRequestRefresh");
            auto *find = dialog->findChild<QLineEdit *>("gentsRequestFind");
            auto *read = dialog->findChild<QPushButton *>("gentsReadMessage");
            dialog->resize(760, 340);
            QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
            QCOMPARE(tree->topLevelItemCount(), pending ? 29 : 28);
            if (!pending) find->setText("PENDING");
            auto *bar = tree->verticalScrollBar();
            const auto top = [tree] { return tree->itemAt(1, 0); };
            tree->setCurrentItem(tree->topLevelItem(1));
            const auto held = tree->currentItem()->text(4);
            const auto displaced = tree->topLevelItem(0)->text(4);
            auto *target = dialog->findChild<QLineEdit *>("gentsRequestTarget");
            auto *reveal = dialog->findChild<QPushButton *>("gentsRevealRequest");
            QVERIFY(target && target->isReadOnly() && reveal && reveal->isEnabled());
            const auto evidence = target->text();
            QVERIFY(evidence.startsWith(held) && evidence.contains(tree->currentItem()->text(0)));
            if (pending) QVERIFY(evidence.contains(tree->currentItem()->text(3)));
            tree->scrollToItem(tree->topLevelItem(12), QAbstractItemView::PositionAtTop);
            bar->setValue(bar->value() + 5);
            QCOMPARE(tree->visualItemRect(top()).top(), -5);
            const auto reading = top()->text(4);
            QVERIFY(read->isEnabled() && !tree->viewport()->rect().intersects(tree->visualItemRect(tree->currentItem())));
            const auto issue = [&](QStringList args) {
                QProcess writer;
                writer.start(panes[3], QStringList{"utils", "debug", "request"} + args + QStringList{"--graphql", panes[4]});
                QVERIFY(writer.waitForFinished(6000) && !writer.exitCode());
            };
            if (pending) {
                issue({"interrupt", displaced, "--node-did", scope["nodeDid"].toString(), "--output", "json"});
            } else {
                // rc8 creation timestamps can tie at second precision. Cross
                // that boundary so the new request must sort first.
                const auto last = QDateTime::fromString(tree->topLevelItem(0)->text(0), Qt::ISODate);
                QVERIFY(last.isValid());
                QTRY_VERIFY(QDateTime::currentSecsSinceEpoch() > last.toSecsSinceEpoch());
                issue({"submit", "--session-id", scope["sessionId"].toString(), "--no-wait", "--content", "new question"});
            }
            refresh->click();
            QVERIFY(!read->isEnabled() && !reveal->isEnabled() && target->text().isEmpty());
            auto font = tree->font();
            font.setPixelSize(19);
            tree->setFont(font);
            QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
            QCOMPARE(tree->topLevelItemCount(), pending ? 28 : 29);
            QCOMPARE(find->text(), pending ? "" : "PENDING");
            QVERIFY(tree->currentItem() && read->isEnabled());
            QCOMPARE(tree->currentItem()->text(4), held);
            QVERIFY(top());
            QCOMPARE(top()->text(4), reading);
            QCOMPARE(tree->indexOfTopLevelItem(top()), pending ? 11 : 13);
            QCOMPARE(tree->visualItemRect(top()).top(), -5);
            const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
            QCOMPARE(target->text(), evidence);
            QVERIFY(!tree->viewport()->rect().intersects(tree->visualItemRect(tree->currentItem())));
            QVERIFY(reveal->isVisible() && reveal->isEnabled() && dialog->rect().contains(reveal->geometry()));
            if (!capture.isEmpty()) QVERIFY(dialog->grab().save(capture + (pending ? ".pending-place.png" : ".history-place.png"), "PNG"));
            const auto oldScroll = bar->value();
            reveal->setFocus();
            QTest::keyClick(reveal, Qt::Key_Space);
            QTRY_VERIFY(tree->hasFocus() && tree->viewport()->rect().intersects(tree->visualRect(tree->indexFromItem(tree->currentItem(), 4))));
            QVERIFY(modal() == dialog && read->isEnabled() && !dialog->findChild<QPlainTextEdit *>("gentsMessageBody"));
            QCOMPARE(tree->currentItem()->text(4), held);
            if (pending) {
                bar->setValue(oldScroll);
                issue({"interrupt", held, "--node-did", scope["nodeDid"].toString(), "--output", "json"});
                refresh->click();
                QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
                QCOMPARE(tree->topLevelItemCount(), 27);
                QVERIFY(tree->selectedItems().isEmpty() && !read->isEnabled());
                QVERIFY(target->text().isEmpty() && !reveal->isEnabled());
                QVERIFY(top() && top()->text(4) == reading);
                QCOMPARE(tree->visualItemRect(top()).top(), -5);
            }
            dialog->close();
            QTRY_COMPARE(modal(), work);
        }
        work->close();
    }

    void gentsQueue()
    {
        const auto owner = QJsonDocument::fromJson(panes[1].toUtf8()).object();
        const auto verified = QJsonDocument::fromJson(panes[2].toUtf8()).object();
        const auto scope = verified["sessions"].toArray().first().toObject()["scope"].toObject();
        QWidget parent;
        parent.show();
        showGents(&parent, owner, verified);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *work = QApplication::activeModalWidget();
        auto *pending = work->findChild<QPushButton *>("gentsPending");
        QVERIFY(pending && pending->isEnabled());
        pending->click();
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "gentsQueue");
        auto *queue = QApplication::activeModalWidget();
        auto *rows = queue->findChild<QTreeWidget *>("gentsRequestRows");
        auto *refresh = queue->findChild<QPushButton *>("gentsRequestRefresh");
        auto *message = queue->findChild<QPushButton *>("gentsReadMessage");
        auto *summary = queue->findChild<QLabel *>("gentsRequestStatus");
        QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
        QCOMPARE(rows->topLevelItemCount(), 2);
        for (int i = 0; i < 2; ++i) {
            auto *row = rows->topLevelItem(i);
            QCOMPARE(row->text(1), QString::number(i + 1));
            QCOMPARE(row->text(2), "1");
            QCOMPARE(row->text(3), panes[5 + i]);
        }
        rows->setCurrentItem(rows->topLevelItem(1));
        QVERIFY(message->isEnabled());
        QTest::mousePress(message, Qt::LeftButton);
        rows->setCurrentItem(rows->topLevelItem(0));
        rows->setCurrentItem(rows->topLevelItem(1));
        QTest::mouseRelease(message, Qt::LeftButton);
        QVERIFY(QApplication::activeModalWidget() == queue && message->isEnabled());
        rows->clearSelection();
        QVERIFY(!message->isEnabled() && rows->currentItem());
        auto *target = queue->findChild<QLineEdit *>("gentsRequestTarget");
        auto *reveal = queue->findChild<QPushButton *>("gentsRevealRequest");
        QVERIFY(target->text().isEmpty() && !reveal->isEnabled());
        refresh->click();
        QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
        QVERIFY(!message->isEnabled() && rows->selectedItems().isEmpty());
        auto *filter = queue->findChild<QLineEdit *>("gentsRequestFind");
        auto *matches = queue->findChild<QLabel *>("gentsRequestMatches");
        QTest::keyClick(rows, Qt::Key_F, Qt::ControlModifier);
        QTRY_VERIFY(filter->hasFocus());
        filter->setText("two identical messages");
        QCOMPARE(matches->text(), "Showing 0 of 2");
        QTest::keyClick(filter, Qt::Key_Return);
        QVERIFY(filter->hasFocus() && !message->isEnabled());
        filter->setText(panes[6]);
        QCOMPARE(matches->text(), "Showing 1 of 2");
        QTest::keyClick(filter, Qt::Key_Down);
        QVERIFY(message->isEnabled() && rows->currentItem() == rows->topLevelItem(1));
        QVERIFY(!queue->findChild<QPushButton *>("gentsEarlier") && !queue->findChild<QPushButton *>("gentsLater"));
        refresh->click();
        QVERIFY(!message->isEnabled());
        QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
        QVERIFY(rows->currentItem() && rows->currentItem()->text(3) == panes[6]);
        QCOMPARE(filter->text(), panes[6]);
        QVERIFY(rows->topLevelItem(0)->isHidden() && message->isEnabled());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(queue->grab().save(capture + ".queue.png", "PNG"));
        message->click();
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "gentsMessage");
        auto *body = QApplication::activeModalWidget()->findChild<QPlainTextEdit *>("gentsMessageBody");
        QTRY_COMPARE_WITH_TIMEOUT(body->toPlainText(), "two identical messages", 9000);
        QTest::keyClick(QApplication::activeModalWidget(), Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), queue);
        // A different client reorders the pair while the window stays open.
        QProcess issuer;
        issuer.start(panes[3], {"utils", "debug", "request", "reorder-pending", "--graphql", panes[4], "--output", "json",
                               "--session-id", scope["sessionId"].toString(), "--node-did", scope["nodeDid"].toString(),
                               "--expected-request-doc-id", panes[5], "--expected-request-doc-id", panes[6],
                               "--request-doc-id", panes[6], "--request-doc-id", panes[5]});
        QVERIFY(issuer.waitForFinished(8000));
        QCOMPARE(issuer.exitCode(), 0);
        const auto receipt = QJsonDocument::fromJson(issuer.readAllStandardOutput()).object();
        QCOMPARE(receipt["outcome"].toString(), "applied");
        const auto replacements = receipt["request_doc_ids"].toArray();
        QCOMPARE(replacements.size(), 2);
        refresh->click();
        QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
        QCOMPARE(rows->topLevelItemCount(), 2);
        for (int i = 0; i < 2; ++i)
            QCOMPARE(rows->topLevelItem(i)->text(3), replacements[i].toString());
        QVERIFY(rows->selectedItems().isEmpty() && !message->isEnabled());
        QVERIFY(summary->text().contains("no longer"));
        QCOMPARE(matches->text(), "Showing 0 of 2");
        QTest::keyClick(filter, Qt::Key_Escape);
        QVERIFY(filter->text().isEmpty() && rows->selectedItems().isEmpty() && !message->isEnabled());
        QVERIFY(target->text().isEmpty() && !reveal->isEnabled());
        queue->close();
        work->close();
    }

    void gentsMove()
    {
        const auto owner = QJsonDocument::fromJson(panes[1].toUtf8()).object();
        const auto verified = QJsonDocument::fromJson(panes[2].toUtf8()).object();
        const auto scope = verified["sessions"].toArray().first().toObject()["scope"].toObject();
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        const auto modal = [] { return QApplication::activeModalWidget(); };
        QWidget parent;
        parent.show();
        showGents(&parent, owner, verified, true);
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsWork");
        auto *work = modal();
        work->findChild<QPushButton *>("gentsPending")->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsQueue");
        auto *queue = modal();
        auto *rows = queue->findChild<QTreeWidget *>("gentsRequestRows");
        auto *refresh = queue->findChild<QPushButton *>("gentsRequestRefresh");
        auto *earlier = queue->findChild<QPushButton *>("gentsEarlier");
        auto *later = queue->findChild<QPushButton *>("gentsLater");
        auto *message = queue->findChild<QPushButton *>("gentsReadMessage");
        auto *outcome = queue->findChild<QLabel *>("gentsMoveOutcome");
        QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
        QCOMPARE(rows->topLevelItemCount(), 2);
        QVERIFY(earlier && earlier->isVisible() && later && later->isVisible());
        const QStringList documents{rows->topLevelItem(0)->text(3), rows->topLevelItem(1)->text(3)};
        const QStringList requests{rows->topLevelItem(0)->text(4), rows->topLevelItem(1)->text(4)};
        auto *filter = queue->findChild<QLineEdit *>("gentsRequestFind");
        rows->setCurrentItem(rows->topLevelItem(1));
        QVERIFY(earlier->isEnabled());
        QTest::mousePress(earlier, Qt::LeftButton);
        rows->setCurrentItem(rows->topLevelItem(0));
        rows->setCurrentItem(rows->topLevelItem(1));
        QTest::mouseRelease(earlier, Qt::LeftButton);
        QVERIFY(refresh->isEnabled() && earlier->isEnabled());
        filter->setText(documents[1]);
        QVERIFY(!earlier->isEnabled() && !later->isEnabled() && !message->isEnabled());
        QTest::keyClick(filter, Qt::Key_Return);
        QVERIFY(message->isEnabled() && !earlier->isEnabled() && !later->isEnabled());
        QCOMPARE(rows->currentItem()->text(1), "2");
        QTest::keyClick(rows, Qt::Key_Escape);
        QVERIFY(filter->text().isEmpty() && !earlier->isEnabled() && !later->isEnabled() && !message->isEnabled());
        QString previous, operation;
        for (bool apply : {false, true}) {
            rows->setCurrentItem(rows->topLevelItem(0));
            QVERIFY(!earlier->isEnabled() && later->isEnabled());
            QTest::keyClick(rows, Qt::Key_Down);
            QVERIFY(earlier->isEnabled() && !later->isEnabled());
            QTest::keyClick(earlier, Qt::Key_Space);
            QVERIFY(!refresh->isEnabled() && !message->isEnabled() && !earlier->isEnabled());
            QTRY_VERIFY_WITH_TIMEOUT(modal() && modal()->objectName() == "gentsMoveReview", 9000);
            auto *review = modal();
            auto *cancel = review->findChild<QPushButton *>("gentsMoveCancel");
            auto *approve = review->findChild<QPushButton *>("gentsMoveConfirm");
            auto *proof = review->findChild<QPlainTextEdit *>("gentsMoveProof");
            QVERIFY(cancel->isDefault() && !approve->isDefault() && !approve->autoDefault());
            QVERIFY(proof->isReadOnly());
            const auto text = proof->toPlainText();
            for (const auto &value : scope)
                QVERIFY(text.contains(value.toString()));
            for (const auto &request : requests)
                QVERIFY(text.contains(request));
            QVERIFY(text.contains("1. " + documents[1] + "\n2. " + documents[0]));
            operation = text.section("\nOperation: ", -1);
            QCOMPARE(operation.size(), 32);
            QVERIFY(operation != previous);
            if (!apply) {
                previous = operation;
                QTest::keyClick(review, Qt::Key_Return);
                QTRY_COMPARE(modal(), queue);
                QVERIFY(refresh->isEnabled() && !outcome->isVisible());
                refresh->click();
                QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
                QCOMPARE(rows->topLevelItemCount(), 2);
                for (int i = 0; i < 2; ++i)
                    QCOMPARE(rows->topLevelItem(i)->text(3), documents[i]);
                continue;
            }
            if (!capture.isEmpty())
                QVERIFY(review->grab().save(capture + ".queue-move.png", "PNG"));
            QTest::keyClick(approve, Qt::Key_Space);
            QVERIFY(!refresh->isEnabled() && !message->isEnabled());
            QCOMPARE(rows->topLevelItemCount(), 0);
        }
        QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
        QVERIFY2(outcome->text().contains("Move recorded") && outcome->text().contains(operation), qPrintable(outcome->text()));
        QVERIFY(!earlier->isVisible() && !later->isVisible());
        refresh->click();
        QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
        QCOMPARE(rows->topLevelItemCount(), 2);
        QVERIFY(rows->selectedItems().isEmpty() && !message->isEnabled() && !earlier->isEnabled() && !later->isEnabled());
        QStringList replacements;
        for (int i = 0; i < 2; ++i) {
            auto *row = rows->topLevelItem(i);
            QVERIFY(!documents.contains(row->text(3)) && !requests.contains(row->text(4)));
            replacements << QString::number(i + 1) + ". Request: " + row->text(4) + "\n    Document: " + row->text(3);
        }
        queue->close();
        work->close();

        ::inspectOperations(&parent, owner, false, true);
        QTRY_VERIFY(modal() && modal()->objectName() == "operationsDialog");
        auto *operations = modal();
        auto *id = operations->findChild<QLineEdit *>("operationId");
        auto *inspect = operations->findChild<QPushButton *>("inspectOperation");
        auto *details = operations->findChild<QPlainTextEdit *>("operationDetails");
        QTRY_VERIFY_WITH_TIMEOUT(id->isEnabled(), 9000);
        id->setText(operation);
        QVERIFY(inspect->isEnabled());
        inspect->click();
        QTRY_VERIFY_WITH_TIMEOUT(inspect->isEnabled(), 9000);
        const auto receipt = details->toPlainText();
        QVERIFY2(receipt.contains("Gents queue move recorded") && receipt.contains(operation), qPrintable(receipt));
        QVERIFY(receipt.contains("sha256:") && receipt.contains(replacements.join('\n')));
        if (!capture.isEmpty()) {
            operations->resize(960, 760);
            QVERIFY(operations->grab().save(capture + ".queue-receipt.png", "PNG"));
        }
        operations->close();
    }

    void gentsSessions()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1180, 740);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *terminal = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        terminal->setFocus();
        QTest::keyClicks(terminal, "echo unsubmitted");
        QTRY_VERIFY(terminal->toPlainText().contains("echo unsubmitted"));
        QTest::keyClick(terminal, Qt::Key_P, Qt::ControlModifier | Qt::ShiftModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        QApplication::activeModalWidget()->findChild<QPushButton *>("searchActions")->click();
        auto *next = QApplication::activeModalWidget()->findChild<QLineEdit *>("paletteQuery");
        next->setText("Oldest active question");
        QTest::keyClick(next, Qt::Key_Return);
        auto *oldest = QApplication::activeModalWidget();
        QVERIFY(oldest && oldest->objectName() == "gentsInbox");
        QTRY_VERIFY_WITH_TIMEOUT(oldest->findChild<QPushButton *>("gentsQuestionRefresh")->isEnabled(), 9000);
        QVERIFY(oldest->findChild<QLabel *>("gentsQuestionStatus")->text().contains(panes.size() == 2 ? "Not configured" : "No open questions"));
        QVERIFY(!oldest->findChild<QPushButton *>("gentsReadQuestion")->isEnabled());
        QTest::keyClick(oldest, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(terminal->hasFocus());
        QTest::keyClick(terminal, Qt::Key_P, Qt::ControlModifier | Qt::ShiftModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        QApplication::activeModalWidget()->findChild<QPushButton *>("searchActions")->click();
        auto *field = QApplication::activeModalWidget()->findChild<QLineEdit *>("paletteQuery");
        field->setText("gents sessions");
        QTest::keyClick(field, Qt::Key_Return);
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "gentsWork");
        auto *work = QApplication::activeModalWidget();
        auto *list = work->findChild<QPushButton *>("gentsList");
        auto *inspect = work->findChild<QPushButton *>("gentsInspect");
        auto *copy = work->findChild<QPushButton *>("gentsCopy");
        auto *history = work->findChild<QPushButton *>("gentsHistory");
        auto *pending = work->findChild<QPushButton *>("gentsPending");
        auto *questions = work->findChild<QPushButton *>("gentsOpenQuestions");
        QVERIFY(!history->isEnabled() && !pending->isEnabled() && !questions->isEnabled());
        auto *inbox = work->findChild<QPushButton *>("gentsInboxOpen");
        QTest::keyClick(inbox, Qt::Key_Space);
        auto *attention = QApplication::activeModalWidget();
        QVERIFY(attention && attention->objectName() == "gentsInbox");
        QTRY_VERIFY_WITH_TIMEOUT(attention->findChild<QPushButton *>("gentsQuestionRefresh")->isEnabled(), 9000);
        const auto summary = attention->findChild<QLabel *>("gentsQuestionStatus")->text();
        QVERIFY2(summary.contains(panes.size() == 2 ? "Not configured" : "No open questions"), qPrintable(summary));
        QVERIFY(!attention->findChild<QPushButton *>("gentsReadQuestion")->isEnabled());
        QTest::keyClick(attention, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), work);
        work->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(work));
        auto *rows = work->findChild<QTreeWidget *>("gentsRows");
        auto *status = work->findChild<QLabel *>("gentsStatus");
        auto *details = work->findChild<QPlainTextEdit *>("gentsDetails");
        QVERIFY(rows->topLevelItemCount() == 0 && !inspect->isEnabled() && !copy->isEnabled());
        list->click();
        QTRY_VERIFY_WITH_TIMEOUT(list->isEnabled(), 9000);
        if (panes.size() == 2) {
            QVERIFY2(status->text().contains("Not configured"), qPrintable(status->text()));
            QVERIFY(!inspect->isEnabled() && !copy->isEnabled() && details->toPlainText().isEmpty());
        } else {
            const auto scope = QJsonDocument::fromJson(panes[2].toUtf8()).object();
            QVERIFY2(rows->topLevelItemCount() == 2, qPrintable(status->text()));
            const auto matches = rows->findItems(scope["sessionId"].toString(), Qt::MatchExactly);
            QCOMPARE(matches.size(), 1);
            auto *original = matches.first();
            auto *newer = rows->findItems("newer", Qt::MatchExactly).value(0);
            QVERIFY(newer && newer != original);
            rows->setCurrentItem(original);
            QVERIFY(!copy->isEnabled() && !questions->isEnabled());
            QTest::keyPress(rows, Qt::Key_Return);
            QVERIFY(list->isEnabled());
            rows->setCurrentItem(newer);
            rows->setCurrentItem(original);
            QTest::keyRelease(rows, Qt::Key_Return);
            QVERIFY(list->isEnabled() && inspect->isEnabled() && !copy->isEnabled());
            QTest::mousePress(inspect, Qt::LeftButton);
            rows->setCurrentItem(newer);
            QTest::mouseRelease(inspect, Qt::LeftButton);
            QVERIFY(list->isEnabled() && inspect->isEnabled() && !copy->isEnabled());
            rows->setCurrentItem(original);
            QTest::keyClick(rows, Qt::Key_Return);
            QVERIFY(!list->isEnabled() && !inspect->isEnabled() && rows->topLevelItemCount() == 2);
            rows->setCurrentItem(newer);
            QVERIFY(details->toPlainText().contains("Session: newer"));
            rows->setCurrentItem(original);
            details->setFocus();
            QVERIFY(details->hasFocus());
            QTRY_VERIFY_WITH_TIMEOUT(list->isEnabled(), 9000);
            QVERIFY(details->hasFocus());
            QVERIFY(details->toPlainText().contains("List preview"));
            QVERIFY(status->text().contains("Selection changed") && inspect->isEnabled());
            QVERIFY(!copy->isEnabled() && !questions->isEnabled() && !history->isEnabled() && !pending->isEnabled());
            QTest::keyClick(rows, Qt::Key_Return);
            details->setFocus();
            QTRY_VERIFY_WITH_TIMEOUT(list->isEnabled(), 9000);
            QVERIFY2(copy->isEnabled() && details->hasFocus(), qPrintable(status->text()));
            QCOMPARE(rows->topLevelItemCount(), 2);
            QCOMPARE(rows->currentItem(), original);
            QVERIFY(status->text().contains("Other rows"));
            auto *search = work->findChild<QLineEdit *>("gentsSessionFind");
            auto *found = work->findChild<QLabel *>("gentsSessionMatches");
            QTest::keyClick(details, Qt::Key_F, Qt::ControlModifier);
            QTRY_VERIFY(search->hasFocus());
            QApplication::clipboard()->setText("private clipboard");
            for (auto *button : {copy, history, pending, questions}) {
                QTest::keyPress(button, Qt::Key_Space);
                search->setText(scope["requesterDid"].toString());
                search->clear();
                QTest::keyRelease(button, Qt::Key_Space);
                QVERIFY(button->isEnabled() && QApplication::activeModalWidget() == work);
                QCOMPARE(QApplication::clipboard()->text(), "private clipboard");
            }
            search->setText(scope["requesterDid"].toString());
            QVERIFY(!original->isHidden() && copy->isEnabled());
            search->setText("private-message-original");
            QCOMPARE(found->text(), "Showing 0 of 2");
            QVERIFY(!copy->isEnabled() && !inspect->isEnabled() && !history->isEnabled() && details->toPlainText().isEmpty());
            search->setText("ORIGINAL");
            QCOMPARE(found->text(), "Showing 1 of 2");
            QVERIFY(!copy->isEnabled() && !inspect->isEnabled());
            QTest::keyClick(search, Qt::Key_Down);
            QCOMPARE(rows->currentItem(), original);
            QVERIFY(inspect->isEnabled() && !copy->isEnabled());
            QTest::keyClick(rows, Qt::Key_Escape);
            QVERIFY(search->text().isEmpty() && !newer->isHidden());
            QVERIFY(rows->selectionModel()->isRowSelected(rows->indexOfTopLevelItem(original), {}));
            rows->clearSelection();
            QVERIFY(!inspect->isEnabled() && !copy->isEnabled() && !history->isEnabled() && !questions->isEnabled() && !pending->isEnabled());
            QVERIFY(details->toPlainText().isEmpty());
            rows->setCurrentItem(original, 0, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
            QVERIFY(inspect->isEnabled() && !copy->isEnabled());
            inspect->click();
            QTRY_VERIFY_WITH_TIMEOUT(copy->isEnabled(), 9000);
            QVERIFY(details->isReadOnly() && details->toPlainText().contains(scope["requesterDid"].toString()));
            QCOMPARE(rows->currentItem()->text(2), "unavailable");
            QVERIFY(history->isEnabled() && questions->isEnabled());
            questions->click();
            QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "gentsQuestions");
            auto *mailbox = QApplication::activeModalWidget();
            QTRY_VERIFY_WITH_TIMEOUT(mailbox->findChild<QPushButton *>("gentsQuestionRefresh")->isEnabled(), 9000);
            auto *evidence = mailbox->findChild<QLabel *>("gentsQuestionStatus");
            QVERIFY2(evidence->text().contains("No open questions"), qPrintable(evidence->text()));
            QVERIFY(!mailbox->findChild<QPushButton *>("gentsReadQuestion")->isEnabled());
            QTest::keyClick(mailbox, Qt::Key_Escape);
            QTRY_VERIFY(QApplication::activeModalWidget() == work);
            history->click();
            QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "gentsRequests");
            auto *requests = QApplication::activeModalWidget();
            auto *physical = requests->findChild<QTreeWidget *>("gentsRequestRows");
            auto *refresh = requests->findChild<QPushButton *>("gentsRequestRefresh");
            auto *read = requests->findChild<QPushButton *>("gentsReadMessage");
            QVERIFY(read && !read->isEnabled());
            QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
            QCOMPARE(physical->topLevelItemCount(), 1);
            physical->setCurrentItem(physical->topLevelItem(0));
            QCOMPARE(physical->currentItem()->text(1), "pending");
            const auto request = physical->currentItem()->text(4);
            QVERIFY(!request.isEmpty());
            auto *filter = requests->findChild<QLineEdit *>("gentsRequestFind");
            filter->setText("private-message-original");
            QVERIFY(!physical->currentItem() && !read->isEnabled());
            QVERIFY(requests->findChild<QLineEdit *>("gentsRequestTarget")->text().isEmpty());
            QVERIFY(!requests->findChild<QPushButton *>("gentsRevealRequest")->isEnabled());
            for (const auto *control : {"gentsReadReply", "gentsReadUsage", "gentsReadTools", "gentsLink"})
                QVERIFY(!requests->findChild<QPushButton *>(control)->isEnabled());
            filter->setText("PENDING");
            QVERIFY(!read->isEnabled());
            QTest::keyClick(filter, Qt::Key_Return);
            QVERIFY(read->isEnabled() && physical->currentItem()->text(4) == request);
            filter->setText(request);
            refresh->click();
            QCOMPARE(physical->topLevelItemCount(), 0);
            QVERIFY(!read->isEnabled());
            QTRY_VERIFY_WITH_TIMEOUT(refresh->isEnabled(), 9000);
            QVERIFY(physical->currentItem());
            QCOMPARE(physical->currentItem()->text(4), request);
            QCOMPARE(filter->text(), request);
            const auto requestCapture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
            if (!requestCapture.isEmpty())
                QVERIFY(requests->grab().save(requestCapture + ".requests.png", "PNG"));
            auto *link = requests->findChild<QPushButton *>("gentsLink");
            QVERIFY(link && link->isEnabled());
            QTest::mousePress(link, Qt::LeftButton);
            filter->clear();
            filter->setText(request);
            QTest::mouseRelease(link, Qt::LeftButton);
            QVERIFY(link->isEnabled() && QApplication::activeModalWidget() == requests);
            for (int pass = 0; pass < 2; ++pass) {
                link->click();
                auto *review = QApplication::activeModalWidget();
                QVERIFY(review && review->objectName() == "gentsLinkReview");
                auto *confirm = review->findChild<QPushButton *>("gentsLinkConfirm");
                auto *proof = review->findChild<QPlainTextEdit *>("gentsLinkProof");
                auto *status = review->findChild<QLabel *>("gentsLinkStatus");
                QVERIFY(!confirm->isEnabled() && !confirm->isDefault());
                QTRY_VERIFY_WITH_TIMEOUT(!status->text().startsWith("Checking"), 9000);
                QVERIFY2(confirm->isEnabled() && proof->isReadOnly(), qPrintable(status->text()));
                const auto text = proof->toPlainText();
                QVERIFY(text.contains(request) && text.contains(panes[1]) && text.contains("Session: original"));
                QVERIFY(!text.contains("private-message") && !text.contains("unsubmitted"));
                if (pass) {
                    if (!requestCapture.isEmpty()) QVERIFY(review->grab().save(requestCapture + ".link-review.png", "PNG"));
                    confirm->click();
                    QVERIFY(!confirm->isEnabled());
                    QTRY_VERIFY_WITH_TIMEOUT(!status->text().startsWith("Rechecking"), 9000);
                    QVERIFY2(status->text().contains("History link saved"), qPrintable(status->text()));
                }
                QTest::keyClick(review, Qt::Key_Escape);
                QTRY_COMPARE(QApplication::activeModalWidget(), requests);
                QCOMPARE(physical->currentItem()->text(4), request);
            }
            QVERIFY(read->isEnabled() && !requests->findChild<QPlainTextEdit *>("gentsMessageBody"));
            const auto before = QApplication::clipboard()->text();
            read->click();
            QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "gentsMessage");
            auto *message = QApplication::activeModalWidget();
            auto *body = message->findChild<QPlainTextEdit *>("gentsMessageBody");
            auto *state = message->findChild<QLabel *>("gentsMessageStatus");
            QTRY_VERIFY_WITH_TIMEOUT(!state->text().startsWith("Checking"), 9000);
            QVERIFY2(state->text().contains("pending"), qPrintable(state->text()));
            QVERIFY(body->isReadOnly());
            QCOMPARE(body->toPlainText(), "private-message-original\n<b>literal</b>⟨U+001B⟩[2J⟨U+202E⟩ok");
            QCOMPARE(QApplication::clipboard()->text(), before);
            if (!requestCapture.isEmpty())
                QVERIFY(message->grab().save(requestCapture + ".message.png", "PNG"));
            QTest::keyClick(message, Qt::Key_Escape);
            QTRY_VERIFY(QApplication::activeModalWidget() == requests && !requests->findChild<QPlainTextEdit *>("gentsMessageBody"));
            QCOMPARE(physical->currentItem()->text(4), request);
            auto *reply = requests->findChild<QPushButton *>("gentsReadReply");
            QVERIFY(reply && reply->isEnabled());
            reply->click();
            QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "gentsReply");
            auto *output = QApplication::activeModalWidget();
            auto *reason = output->findChild<QLabel *>("gentsReplyStatus");
            QTRY_VERIFY_WITH_TIMEOUT(!reason->text().startsWith("Checking"), 9000);
            QVERIFY2(reason->text().contains("pending") && reason->text().contains("No output observed"), qPrintable(reason->text()));
            QVERIFY(output->findChild<QPlainTextEdit *>("gentsReplyBody")->toPlainText().isEmpty());
            QCOMPARE(QApplication::clipboard()->text(), before);
            QTest::keyClick(output, Qt::Key_Escape);
            QTRY_VERIFY(QApplication::activeModalWidget() == requests);
            requests->findChild<QPushButton *>("gentsReadUsage")->click();
            QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "gentsUsage");
            auto *usage = QApplication::activeModalWidget();
            auto *meter = usage->findChild<QLabel *>("gentsUsageStatus");
            QTRY_VERIFY_WITH_TIMEOUT(!meter->text().startsWith("Checking"), 9000);
            QVERIFY2(meter->text().contains("No calls observed") && meter->text().contains("tokens: Unknown"), qPrintable(meter->text()));
            QCOMPARE(usage->findChild<QTreeWidget *>("gentsCalls")->topLevelItemCount(), 0);
            QTest::keyClick(usage, Qt::Key_Escape);
            QTRY_VERIFY(QApplication::activeModalWidget() == requests);
            QTest::keyClick(requests, Qt::Key_Escape);
            QTRY_VERIFY(QApplication::activeModalWidget() == work);
            copy->click();
            QCOMPARE(QJsonDocument::fromJson(QApplication::clipboard()->text().toUtf8()).object(), scope);
            inspect->click();
            QVERIFY(!copy->isEnabled() && details->toPlainText().isEmpty());
            QTRY_VERIFY(copy->isEnabled());
            const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
            if (!capture.isEmpty())
                QVERIFY(work->grab().save(capture + ".gents.png", "PNG"));
            rows->setCurrentItem(newer);
            QVERIFY(!copy->isEnabled() && !history->isEnabled() && !questions->isEnabled() && !pending->isEnabled());
            work->findChild<QPushButton *>("linkedHistory")->click();
            auto *linked = QApplication::activeModalWidget();
            QVERIFY(linked && linked->objectName() == "gentsLinked");
            auto *pin = linked->findChild<QPlainTextEdit *>("gentsLinkedDetails");
            QTRY_VERIFY(pin->toPlainText().contains(request));
            QVERIFY(pin->toPlainText().contains("Session: original") && !pin->toPlainText().contains("Session: newer"));
            linked->close();
            QTRY_COMPARE(QApplication::activeModalWidget(), work);
            QCOMPARE(rows->currentItem(), newer);
            QVERIFY(details->toPlainText().contains("Session: newer") && !details->toPlainText().contains("Latest observed"));
            rows->setCurrentItem(original);
            QVERIFY(!copy->isEnabled());
            list->click();
            QTRY_COMPARE(rows->topLevelItemCount(), 2);
            QVERIFY(rows->currentItem() && !copy->isEnabled() && !history->isEnabled() && !pending->isEnabled() && !questions->isEnabled());
            QCOMPARE(rows->currentItem()->text(0), scope["sessionId"].toString());
        }
        QTest::keyClick(work, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        // The offscreen plugin has no window manager to reactivate the
        // parent. Do not set focus: the desk must retain the right editor.
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(terminal->hasFocus());
        QTest::keyClicks(terminal, "-intact > proof");
        QTest::keyClick(terminal, Qt::Key_Return);
        QTRY_VERIFY(QFileInfo::exists("proof"));
    }

    void linkedActivity()
    {
        const bool online = panes[1] == "online";
        auto desk = makeDesk({}, true);
        desk->resize(1200, 700);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *open = desk->findChild<QPushButton *>("openActivity");
        QTRY_VERIFY(open->isEnabled());
        open->click();
        const auto modal = [] { return QApplication::activeModalWidget(); };
        QTRY_VERIFY(modal() && modal()->objectName() == "taskActivity");
        auto *list = modal();
        auto *rows = list->findChild<QTreeWidget *>("activityRows");
        auto *field = list->findChild<QLineEdit *>("activityQuery");
        auto *linked = list->findChild<QPushButton *>("linkedHistory");
        auto *info = list->findChild<QPlainTextEdit *>("activityPreview");
        QTRY_COMPARE(rows->topLevelItemCount(), 3);
        for (int index : {2, 3}) {
            const auto record = QJsonDocument::fromJson(panes[index].toUtf8()).object();
            const auto task = record["task"].toString(), document = record["document"].toString();
            field->setText(task);
            auto *row = rows->currentItem();
            QVERIFY(row && row->text(3) == "Other" && linked->isEnabled());
            const auto summary = info->toPlainText();
            QVERIFY(summary.contains(task) && !summary.contains(document));
            linked->setFocus();
            QTest::keyClick(linked, Qt::Key_Space);
            QTRY_VERIFY(modal() && modal()->objectName() == "gentsLinked");
            auto *link = modal();
            auto *check = link->findChild<QPushButton *>("gentsCheckRequest");
            auto *progress = link->findChild<QLabel *>("gentsLinkedStatus");
            auto *details = link->findChild<QPlainTextEdit *>("gentsLinkedDetails");
            QTRY_VERIFY(check->isEnabled());
            const auto text = details->toPlainText();
            QVERIFY(text.contains("task:" + task) && text.contains("Document: " + document));
            QVERIFY(text.contains("Placement at review · Space: " + record["space"].toString()));
            QVERIFY(text.contains("Session: " + record["session"].toString()));
            QVERIFY(!text.contains("private-history-") && !text.contains("newer"));
            QVERIFY(progress->text().contains("not been checked"));
            check->click();
            QTRY_VERIFY_WITH_TIMEOUT(check->isEnabled(), 9000);
            QVERIFY2(progress->text().contains(online ? "Request: pending" : "status unknown"), qPrintable(progress->text()));
            QCOMPARE(details->toPlainText(), text);
            QVERIFY(!link->findChild<QPlainTextEdit *>("gentsMessageBody"));
            const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
            if (index == 2 && !capture.isEmpty())
                QVERIFY(link->grab().save(capture + (online ? ".activity-linked.png" : ".activity-offline.png"), "PNG"));
            QTest::keyClick(link, Qt::Key_Escape);
            QTRY_COMPARE(modal(), list);
            QCOMPARE(field->text(), task);
            QCOMPARE(rows->currentItem(), row);
            QCOMPARE(info->toPlainText(), summary);
        }
    }

    void linkedRecovery()
    {
        const bool online = panes[1] == "online";
        auto desk = makeDesk({}, true);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        const auto modal = [] { return QApplication::activeModalWidget(); };
        auto *open = desk->findChild<QPushButton *>("interruptedLayout");
        QTRY_VERIFY(open && open->isVisible());
        open->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "recoveryDialog");
        auto *snapshot = modal();
        auto *rows = snapshot->findChild<QTreeWidget *>("recoveryTree");
        auto *initial = rows->currentItem();
        QVERIFY(initial && !snapshot->findChild<QPushButton *>("reviewFreshShell")->isVisible());
        snapshot->findChild<QPushButton *>("checkRecovery")->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "recoveryCard");
        auto *card = modal();
        QTRY_VERIFY(card->findChild<QPushButton *>("refreshEvidence")->isEnabled());
        const auto metadata = card->findChild<QPlainTextEdit *>("recoveryEvidence")->toPlainText();
        QVERIFY2(metadata.contains("Gents request saved · Availability not checked") && metadata.contains("Recovery folder · Saved · Location not checked"), qPrintable(metadata));
        QVERIFY(!metadata.contains(panes[3]) && !metadata.contains("private-message") && !metadata.contains("newer"));
        QVERIFY(card->findChild<QPushButton *>("inspectRecoveryFolder")->isEnabled());
        const auto evidenceCapture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!evidenceCapture.isEmpty() && !online) QVERIFY(card->grab().save(evidenceCapture + ".offline-references.png", "PNG"));
        card->findChild<QPushButton *>("linkedHistory")->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsLinked");
        auto *dialog = modal();
        auto *details = dialog->findChild<QPlainTextEdit *>("gentsLinkedDetails");
        auto *check = dialog->findChild<QPushButton *>("gentsCheckRequest");
        auto *progress = dialog->findChild<QLabel *>("gentsLinkedStatus");
        auto *input = dialog->findChild<QPushButton *>("gentsReadMessage");
        auto *reply = dialog->findChild<QPushButton *>("gentsReadReply");
        QTRY_VERIFY(input->isEnabled() && reply->isEnabled());
        QVERIFY(!dialog->findChild<QPushButton *>("gentsLinkConfirm"));
        const auto text = details->toPlainText();
        QVERIFY(details->isReadOnly() && text.contains("Session: original") && text.contains(panes[2]) && text.contains(panes[3]));
        QVERIFY(!text.contains("private-message") && !text.contains("newer"));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty() && online) QVERIFY(dialog->grab().save(capture + ".linked-history.png", "PNG"));
        QVERIFY(check && check->isEnabled() && progress->text().contains("not been checked"));
        QTest::keyClick(check, Qt::Key_Space);
        QVERIFY(!check->isEnabled() && !input->isEnabled() && !reply->isEnabled());
        QTRY_VERIFY_WITH_TIMEOUT(check->isEnabled(), 9000);
        QVERIFY(input->isEnabled() && reply->isEnabled());
        QVERIFY(!dialog->findChild<QPlainTextEdit *>("gentsMessageBody"));
        QCOMPARE(details->toPlainText(), text);
        if (online) {
            QVERIFY2(progress->text().contains("Request: pending · Observed:") && progress->text().contains("Not finished"), qPrintable(progress->text()));
        } else {
            QVERIFY2(progress->text().contains("status unknown") && progress->text().contains("unavailable"), qPrintable(progress->text()));
        }
        if (!capture.isEmpty()) QVERIFY(dialog->grab().save(capture + (online ? ".linked-pending.png" : ".linked-unavailable.png"), "PNG"));
        input->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsMessage");
        auto *message = modal();
        auto *body = message->findChild<QPlainTextEdit *>("gentsMessageBody");
        auto *state = message->findChild<QLabel *>("gentsMessageStatus");
        QTRY_VERIFY_WITH_TIMEOUT(!state->text().startsWith("Checking"), 9000);
        QVERIFY(body->isReadOnly());
        if (online) {
            QCOMPARE(body->toPlainText(), "private-message-original\n<b>literal</b>⟨U+001B⟩[2J⟨U+202E⟩ok");
            QVERIFY(state->text().contains("pending"));
        } else {
            QVERIFY(body->toPlainText().isEmpty());
            QVERIFY2(state->text().contains("unavailable"), qPrintable(state->text()));
        }
        message->close();
        QTRY_COMPARE(modal(), dialog);
        if (online) {
            // The issuer changes only the original request, leaving the newer one pending.
            QProcess issuer;
            issuer.start(panes[4], {"utils", "debug", "request", "interrupt", panes[3], "--node-did", panes[6],
                                    "--output", "json", "--graphql", panes[5]});
            QVERIFY(issuer.waitForFinished(5000) && issuer.exitCode() == 0);
            QVERIFY(progress->text().contains("pending"));
            check->click();
            QVERIFY(!progress->text().contains("pending"));
            QTRY_VERIFY_WITH_TIMEOUT(check->isEnabled(), 9000);
            QVERIFY2(progress->text().contains("Request: interrupted") && progress->text().contains("Ended"), qPrintable(progress->text()));
            if (!capture.isEmpty()) QVERIFY(dialog->grab().save(capture + ".linked-interrupted.png", "PNG"));
        }
        QCOMPARE(details->toPlainText(), text);
        dialog->close();
        QTRY_COMPARE(modal(), card);
        card->close();
        QTRY_COMPARE(modal(), snapshot);
        QCOMPARE(rows->currentItem(), initial);
        snapshot->close();
        QTRY_VERIFY(!modal());
        // WA_DeleteOnClose releases the read-only views on the next event turn.
        QTRY_VERIFY(!desk->findChild<QPlainTextEdit *>());
    }

    void explainAction()
    {
        const bool observer = panes.first() == "--explain-empty";
        const auto modal = [] { return QApplication::activeModalWidget(); };
        auto desk = makeDesk({}, observer);
        desk->resize(1190, 700);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *screen = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        if (observer) {
            auto *rail = desk->findChild<QListWidget *>("spaceList");
            QTRY_COMPARE(rail->count(), 2);
            QTest::mouseClick(rail->viewport(), Qt::LeftButton, {}, rail->visualItemRect(rail->item(1)).center());
            QTRY_VERIFY(desk->findChild<QPushButton *>("launcherSearch"));
            desk->findChild<QPushButton *>("launcherSearch")->click();
        } else {
            QTRY_VERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled));
            screen->setFocus();
            QTest::keyClicks(screen, "kept-draft");
            QTRY_VERIFY(screen->toPlainText().contains("kept-draft"));
            QTest::keyClick(screen, Qt::Key_P, Qt::ControlModifier | Qt::ShiftModifier);
        }
        QTRY_VERIFY(modal() && modal()->objectName() == "taskSearch");
        modal()->findChild<QPushButton *>("searchActions")->click();
        auto *palette = modal();
        QVERIFY(palette && palette->objectName() == "commandPalette");
        auto *field = palette->findChild<QLineEdit *>("paletteQuery");
        auto *rows = palette->findChild<QTreeWidget *>("paletteRows");
        auto *explain = palette->findChild<QPushButton *>("paletteExplain");
        auto *go = palette->findChild<QPushButton *>("paletteOpen");
        QApplication::clipboard()->setText("original");
        field->setText("no such action");
        QVERIFY(!explain->isEnabled());
        QTest::keyClick(field, Qt::Key_F1);
        QCOMPARE(modal(), palette);
        const auto context = [rows](QPoint point) {
            QContextMenuEvent event(QContextMenuEvent::Mouse, point, rows->viewport()->mapToGlobal(point));
            QApplication::sendEvent(rows->viewport(), &event);
        };
        context(rows->viewport()->rect().center());
        QVERIFY(!QApplication::activePopupWidget());
        field->setText("split ri");
        QTRY_VERIFY(explain->isEnabled());
        QInputMethodEvent compose("に", {}), end;
        QApplication::sendEvent(field, &compose);
        QTest::keyClick(field, Qt::Key_F1);
        QCOMPARE(modal(), palette);
        QApplication::sendEvent(field, &end);
        QKeyEvent repeat(QEvent::KeyPress, Qt::Key_F1, Qt::NoModifier, {}, true);
        QApplication::sendEvent(field, &repeat);
        QCOMPARE(modal(), palette);
        QWidget *dialog = nullptr;
        QPlainTextEdit *details = nullptr;
        QPushButton *copy = nullptr;
        const auto inspect = [&](const QString &expected) {
            QTRY_VERIFY(modal() && modal()->objectName() == "actionExplanation");
            dialog = modal();
            details = dialog->findChild<QPlainTextEdit *>("explainDetails");
            copy = dialog->findChild<QPushButton *>("explainCopy");
            QTRY_VERIFY(dialog->findChild<QPushButton *>("explainRefresh")->isEnabled());
            const auto text = details->toPlainText();
            QVERIFY2(text.contains(expected), qPrintable(text + dialog->findChild<QLabel *>("explainStatus")->text()));
            QVERIFY(text.contains("Undo:") && text.contains("Control ") && text.contains("outstanding"));
            QVERIFY(!text.contains("private-purpose") && !text.contains("kept-draft") && !text.contains("writer"));
            QVERIFY(details->isReadOnly());
        };
        const auto close = [&] {
            QTest::keyClick(dialog, Qt::Key_Escape);
            QTRY_COMPARE(modal(), palette);
        };
        field->setText("attention.next");
        QTRY_VERIFY(rows->currentItem() && rows->currentItem()->text(0) == "Oldest active question");
        QTest::keyClick(field, Qt::Key_F1);
        inspect("local snoozes once");
        QVERIFY(copy->isEnabled() && details->toPlainText().contains("gentrix gents inbox --instance"));
        close();
        for (bool inbox : {true, false}) {
            const QString title = inbox ? "Question Inbox" : "Gents sessions";
            field->setText(title);
            QTRY_VERIFY(rows->currentItem() && rows->currentItem()->text(0) == title);
            QTest::keyClick(field, Qt::Key_F1);
            inspect(inbox ? "Find linked tasks" : "Read marks are explicit and local");
            const auto text = details->toPlainText();
            QVERIFY(text.contains(inbox ? "gents.origin · Verify" : "gents.updates · Inspect"));
            QVERIFY(text.contains(inbox ? "gents.question · Read one private" : "gents.queue · Read"));
            QVERIFY(text.contains("Contacts the configured local Gents runtime"));
            QVERIFY(!text.contains("not_configured") && !text.contains("gents.reorder"));
            QVERIFY(copy->isEnabled());
            const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
            if (!capture.isEmpty()) QVERIFY(dialog->grab().save(capture + (inbox ? ".explain-inbox.png" : ".explain-sessions.png"), "PNG"));
            copy->click();
            const auto command = QApplication::clipboard()->text();
            const auto words = command.split(' ');
            QCOMPARE(words.size(), 6);
            QCOMPARE(words.mid(0, 4), QStringList({"gentrix", "gents", inbox ? "inbox" : "list", "--instance"}));
            QVERIFY(text.contains("Local keeper " + words.last()) && !command.contains(panes[1]));
            close();
            QCOMPARE(field->text(), title);
        }
        QApplication::clipboard()->setText("original");
        field->setText("split ri");
        if (observer) {
            QVERIFY(!go->isEnabled());
            explain->click();
            inspect("No active pane");
            QVERIFY(!copy->isEnabled() && details->toPlainText().contains(panes[2]) && !details->toPlainText().contains(panes[1]));
            const auto heading = dialog->findChild<QLabel *>("explainHeading")->text();
            QVERIFY(heading.contains("Read-only window") && heading.contains("Unavailable here"));
        } else {
            QTest::keyClick(field, Qt::Key_F1);
            inspect("Anchor: Pane " + panes[1]);
            QVERIFY(!copy->isEnabled() && details->toPlainText().contains("pane.transfer"));
            QVERIFY(details->toPlainText().contains("pane.split") && details->toPlainText().contains("shell.split_directory"));
            close();
            QCOMPARE(field->text(), "split ri");
            QCOMPARE(rows->currentItem()->text(0), "Split right");
            field->setText("Activity");
            QTRY_VERIFY(rows->currentItem() && rows->currentItem()->text(0) == "Activity");
            explain->click();
            inspect("private terminal claims");
            QVERIFY(details->toPlainText().contains("gents.link_check") && !copy->isEnabled());
            close();
            field->setText("nav park sec");
            QTRY_VERIFY(rows->currentItem() && rows->currentItem()->text(0) == "navigation.park_seconds");
            explain->click();
            inspect("Local profile");
            QVERIFY(!copy->isEnabled() && !details->toPlainText().contains("tab.edit"));
            close();
            field->setText("rename tab");
            QTest::keyClick(rows, Qt::Key_F1);
            inspect("A label is not an address");
            QVERIFY(!copy->isEnabled());
            close();
            field->setText("tab");
            auto *park = rows->findItems("Park tab", Qt::MatchExactly).value(0);
            auto *rename = rows->findItems("Rename tab", Qt::MatchExactly).value(0);
            QVERIFY(park && rename && !park->isHidden());
            rows->setCurrentItem(rename);
            rows->scrollToItem(park);
            context(rows->visualItemRect(park).center());
            QTRY_VERIFY(QApplication::activePopupWidget());
            auto *menu = qobject_cast<QMenu *>(QApplication::activePopupWidget());
            QVERIFY(menu && menu->objectName() == "paletteContextMenu");
            auto *action = menu->findChild<QAction *>("paletteContextExplain");
            QVERIFY(action && action->isEnabled());
            QTest::mouseClick(menu, Qt::LeftButton, {}, menu->actionGeometry(action).center());
            inspect("changed with a hold");
            QVERIFY(details->toPlainText().contains("tab.edit") && details->toPlainText().contains("original hold"));
            QVERIFY(details->toPlainText().contains(panes[2]) && details->toPlainText().contains(panes[1]));
            QCOMPARE(QApplication::clipboard()->text(), "original");
            dialog->resize(520, 460);
            QTRY_VERIFY(copy->isEnabled() && copy->isVisibleTo(dialog));
            const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
            if (!capture.isEmpty())
                QVERIFY(dialog->grab().save(capture + ".explain.png", "PNG"));
            copy->click();
            QCOMPARE(QApplication::clipboard()->text(), panes[2]);
        }
        QProcess change;
        change.start(QCoreApplication::applicationDirPath() + "/gentrix", observer ?
                     QStringList{"open", "--space", panes[2], "--", "/bin/cat"} : QStringList{"space-new", "Elsewhere"});
        QTRY_COMPARE(change.state(), QProcess::NotRunning);
        QCOMPARE(change.exitCode(), 0);
        dialog->findChild<QPushButton *>("explainRefresh")->click();
        QTRY_VERIFY(dialog->findChild<QLabel *>("explainStatus")->text().contains("unavailable"));
        QVERIFY(!copy->isEnabled() && details->toPlainText().isEmpty());
        QCOMPARE(QApplication::clipboard()->text(), observer ? QString("original") : panes[2]);
        close();
        QCOMPARE(field->text(), observer ? QString("split ri") : QString("tab"));
        QTest::keyClick(palette, Qt::Key_Escape);
        QTRY_VERIFY(modal() && modal()->objectName() == "taskSearch");
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_VERIFY(!modal());
        if (!observer) {
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            QTRY_VERIFY(screen->hasFocus());
            QTest::keyClicks(screen, "-returned");
            QTRY_VERIFY(screen->toPlainText().contains("kept-draft-returned"));
        }
    }

    void showMethods()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1240, 720);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *screen = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled));
        screen->setFocus();
        QTest::keyClicks(screen, "untouched");
        QTRY_VERIFY(screen->toPlainText().contains("untouched"));
        QTest::keyClick(screen, Qt::Key_P, Qt::ControlModifier | Qt::ShiftModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        QApplication::activeModalWidget()->findChild<QPushButton *>("searchActions")->click();
        auto *palette = QApplication::activeModalWidget();
        auto *field = palette->findChild<QLineEdit *>("paletteQuery");
        field->setText("show op");
        QTest::keyClick(field, Qt::Key_Return);
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "methodDialog");
        auto *dialog = QApplication::activeModalWidget();
        auto *query = dialog->findChild<QLineEdit *>("methodQuery");
        auto *copy = dialog->findChild<QPushButton *>("methodCopy");
        auto *scope = dialog->findChild<QPushButton *>("methodScope");
        auto *details = dialog->findChild<QPlainTextEdit *>("methodDetails");
        auto *authority = dialog->findChild<QLabel *>("methodAuthority");
        QTRY_VERIFY2(query->isEnabled(), qPrintable(authority->text()));
        QVERIFY(authority->text().contains("Protocol v1"));
        query->setText("terminal.input");
        QVERIFY(!copy->isEnabled() && scope->isEnabled());
        QVERIFY(details->toPlainText().contains("no undo"));
        query->setText("gents.origin");
        QVERIFY(!copy->isEnabled() && details->toPlainText().contains("stdin"));
        query->setText("gents.inbox");
        QVERIFY(copy->isEnabled());
        QVERIFY(details->toPlainText().contains("gentrix gents inbox --instance"));
        QVERIFY(!details->toPlainText().contains("my-private-purpose"));
        query->setText("run.resources");
        QVERIFY(copy->isEnabled());
        QVERIFY(details->toPlainText().contains(panes[2]));
        QVERIFY(!details->toPlainText().contains("my-private-purpose"));
        scope->click();
        const auto json = QJsonDocument::fromJson(QApplication::clipboard()->text().toUtf8()).object();
        QCOMPARE(json["scope"].toObject()["target"].toObject()["pane"].toString(), panes[1]);
        QCOMPARE(json["capability"].toString(), QString("run.resources"));
        dialog->resize(555, 505);
        QTRY_VERIFY(copy->isVisibleTo(dialog));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".methods.png", "PNG"));
        copy->click();
        QCOMPARE(QApplication::clipboard()->text(), panes[2]);
        query->setText("missing.method");
        QVERIFY(!copy->isEnabled() && !scope->isEnabled() && details->toPlainText().isEmpty());
        query->setText("tab.inspect");
        QVERIFY(copy->isEnabled());
        QProcess split;
        split.start(QCoreApplication::applicationDirPath() + "/gentrix", {"split", panes[1], "right", "1", "--", "/bin/cat"});
        QTRY_COMPARE(split.state(), QProcess::NotRunning);
        QCOMPARE(split.exitCode(), 0);
        dialog->findChild<QPushButton *>("methodRefresh")->click();
        QTRY_VERIFY(authority->text().contains("unavailable"));
        QVERIFY(!copy->isEnabled() && !scope->isEnabled() && details->toPlainText().isEmpty());
        QCOMPARE(QApplication::clipboard()->text(), panes[2]);
        QTest::keyClick(dialog, Qt::Key_Escape);
    }

    void olderKeeper()
    {
        auto desk = makeDesk({panes.last()}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *screen = desk->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(screen->toPlainText().contains("echo preserved"));
        plainRetained(screen, false);
        QTRY_VERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled));
        auto *view = screen->viewport();
        const auto point = view->rect().center();
        QContextMenuEvent menuEvent(QContextMenuEvent::Keyboard, point, view->mapToGlobal(point));
        QApplication::sendEvent(view, &menuEvent);
        auto *menu = qobject_cast<QMenu *>(QApplication::activePopupWidget());
        QVERIFY(menu && menu->findChild<QAction *>("followMouse"));
        for (const auto *name : {"clearView", "clearAbovePrompt", "purgeHistory", "resetTerminal"})
            QVERIFY(!menu->findChild<QAction *>(name));
        menu->close();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        const auto location = QJsonDocument::fromJson(panes[1].toUtf8()).object();
        Ticket pin{location["space"].toString(), location["tab"].toString(), location["task"].toString(),
                   location["target"].toObject(), location["tabRevision"].toString()};
        QCOMPARE(pin.pane(), panes.last());
        showTaskResources(desk.get(), pin);
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "taskResources");
        auto *viewResources = QApplication::activeModalWidget();
        QTRY_VERIFY(viewResources->findChild<QPushButton *>("refreshResources")->isEnabled());
        QVERIFY(!viewResources->findChild<QPushButton *>("memoryDetails")->isEnabled());
        QVERIFY(viewResources->findChild<QLabel *>("memorySummary")->text().contains("unavailable"));
        QTest::keyClick(viewResources, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        screen->setFocus();
        QTest::keyClicks(screen, "-live");
        QTRY_VERIFY(screen->toPlainText().contains("echo preserved-live"));
    }

    void inlineImages()
    {
        auto desk = makeDesk({panes.last()}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *screen = desk->findChild<QPlainTextEdit *>();
        auto *hint = desk->findChild<QLabel *>("hint");
        QTRY_VERIFY(screen && screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_COMPARE(screen->document()->firstBlock().text(), "Original color grid");
        screen->setFocus();

        // Sample quadrant interiors of a 16x4-cell image at (4,1). The ASCII
        // title gives us column positions even though the rows below are blank.
        auto checkGrid = [screen](QColor upperLeft, QColor upperRight, QColor lowerLeft) {
            const auto image = screen->viewport()->grab().toImage();
            auto sample = [&](int col, int row) {
                QTextCursor x(screen->document()->firstBlock());
                x.setPosition(col);
                QTextCursor y(screen->document()->findBlockByNumber(row));
                const QPoint point(screen->cursorRect(x).left(), screen->cursorRect(y).top());
                return image.pixelColor(point * image.devicePixelRatio());
            };
            auto check = [&](int col, int row, QColor expected) {
                if (!expected.isValid())
                    expected = sample(1, row); // unobstructed terminal background
                const auto actual = sample(col, row);
                QVERIFY2(std::abs(actual.red() - expected.red()) <= 8 &&
                         std::abs(actual.green() - expected.green()) <= 8 &&
                         std::abs(actual.blue() - expected.blue()) <= 8,
                         qPrintable(QString("Cell %1,%2: expected %3, saw %4")
                                        .arg(col).arg(row).arg(expected.name(), actual.name())));
            };
            check(8, 2, upperLeft);
            check(16, 2, upperRight);
            check(8, 4, lowerLeft);
            check(16, 4, {}); // fully transparent white
        };
        const QColor red("#f34f6a"), green("#41d69d"), blue("#367ef2");
        checkGrid(red, green, blue);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".images.png", "PNG"));

        QTest::keyClick(screen, Qt::Key_S, Qt::ControlModifier | Qt::ShiftModifier);
        QVERIFY(!screen->testAttribute(Qt::WA_InputMethodEnabled));
        QFile advance("advance");
        QVERIFY(advance.open(QIODevice::WriteOnly | QIODevice::Unbuffered));
        QCOMPARE(advance.write("a"), 1);
        advance.close();
        QTRY_VERIFY(hint->text().contains("New output"));
        QCOMPARE(screen->document()->firstBlock().text(), "Original color grid");
        checkGrid(red, green, blue);

        QTest::keyClick(screen, Qt::Key_Escape);
        QTRY_VERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_COMPARE(screen->document()->firstBlock().text(), "Replaced color grid");
        checkGrid(green, blue, red);
        QTest::keyClicks(screen, "!");
        QTRY_COMPARE(screen->document()->firstBlock().text(), "Over limit on images");
        QVERIFY(hint->text().contains("images omitted"));
        checkGrid({}, {}, {});
        QVERIFY(advance.open(QIODevice::WriteOnly | QIODevice::Unbuffered));
        QCOMPARE(advance.write("b"), 1);
        advance.close();
        QTRY_COMPARE(screen->document()->firstBlock().text(), "Cleared color grid");
        checkGrid({}, {}, {});
        QVERIFY(!hint->text().contains("images omitted"));
    }

    void terminalMaintenance()
    {
        auto desk = makeDesk({panes.last()}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *screen = desk->findChild<QPlainTextEdit *>();
        auto *hint = desk->findChild<QLabel *>("hint");
        QTRY_VERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled) && screen->toPlainText().contains("ready"));
        auto reader = makeDesk({panes.last()}, true);
        reader->show();
        QVERIFY(QTest::qWaitForWindowActive(reader.get()));
        auto *held = reader->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(held->toPlainText().contains("ready"));
        held->setFocus();
        QTest::keyClick(held, Qt::Key_A, Qt::ControlModifier);
        QTRY_VERIFY(held->textCursor().selectedText().contains("oldest"));
        const auto original = held->textCursor().selectedText();
        auto activate = [&] {
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            screen->setFocus();
        };
        auto menuFor = [](QPlainTextEdit *edit) {
            auto *viewport = edit->viewport();
            const auto point = viewport->rect().center();
            QContextMenuEvent event(QContextMenuEvent::Keyboard, point, viewport->mapToGlobal(point));
            QApplication::sendEvent(viewport, &event);
            return qobject_cast<QMenu *>(QApplication::activePopupWidget());
        };
        auto *observerMenu = menuFor(held);
        QVERIFY(observerMenu && !observerMenu->findChild<QAction *>("resetTerminal"));
        observerMenu->close();
        activate();
        QDialog *dialog = nullptr;
        auto open = [&](const QString &name, bool alternate = false) {
            auto *menu = menuFor(screen);
            QVERIFY(menu);
            for (const auto *id : {"clearView", "clearAbovePrompt", "purgeHistory"})
                QCOMPARE(menu->findChild<QAction *>(id)->isEnabled(), !alternate);
            auto *action = menu->findChild<QAction *>(name);
            QVERIFY(action && action->isEnabled());
            QTest::mouseClick(menu, Qt::LeftButton, Qt::NoModifier, menu->actionGeometry(action).center());
            QTRY_VERIFY(QApplication::activeModalWidget());
            dialog = qobject_cast<QDialog *>(QApplication::activeModalWidget());
            QVERIFY(dialog && dialog->objectName() == "terminalReview");
            QVERIFY(dialog->findChild<QDialogButtonBox *>()->button(QDialogButtonBox::Cancel)->isDefault());
            auto *effect = dialog->findChild<QLabel *>("terminalEffect");
            QVERIFY(effect->text().contains("all live views"));
            QVERIFY(effect->height() >= effect->heightForWidth(effect->width()));
        };
        auto confirm = [&](const QString &result) {
            QTest::mouseClick(dialog->findChild<QPushButton *>("terminalConfirm"), Qt::LeftButton);
            activate();
            QTRY_VERIFY(hint->text().contains(result));
            QTRY_VERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled));
        };
        open("clearAbovePrompt");
        confirm("No safe OSC 133");
        QVERIFY(screen->toPlainText().contains("ready"));
        open("purgeHistory");
        QTest::keyClick(dialog, Qt::Key_Return);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        activate();
        open("clearView");
        QFile advance("advance");
        QVERIFY(advance.open(QIODevice::WriteOnly | QIODevice::Unbuffered));
        QCOMPARE(advance.write("a"), 1);
        advance.close();
        QTRY_VERIFY(screen->toPlainText().contains("newer"));
        confirm("Not applied");
        QVERIFY(screen->toPlainText().contains("ready"));
        open("clearAbovePrompt");
        const auto promptCapture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!promptCapture.isEmpty())
            QVERIFY(dialog->grab().save(promptCapture + ".prompt.png", "PNG"));
        confirm("Cleared above prompt");
        QVERIFY(!screen->toPlainText().contains("ready"));
        QVERIFY(screen->toPlainText().contains("shell> newer"));
        QCOMPARE(held->textCursor().selectedText(), original);
        open("clearView");
        confirm("View cleared");
        QVERIFY(screen->toPlainText().trimmed().isEmpty());
        auto history = [&] {
            QProcess client;
            client.start(QCoreApplication::applicationDirPath() + "/gentrix", {"history", panes.last()});
            if (!client.waitForFinished(3000) || client.exitCode())
                return QJsonObject();
            return QJsonDocument::fromJson(client.readAllStandardOutput()).object()["history"].toObject();
        };
        auto before = history();
        QVERIFY(before["retained"].toInt() > 24);
        QVERIFY(QJsonDocument(before).toJson().contains("oldest"));
        QTest::keyClick(screen, Qt::Key_Up);
        QTRY_VERIFY(screen->toPlainText().contains("primary"));
        open("purgeHistory");
        confirm("Retained history purged");
        QCOMPARE(history()["retained"].toInt(-1), 0);
        QVERIFY(screen->toPlainText().contains("primary"));
        QTest::keyClicks(screen, "x");
        QTRY_VERIFY(screen->toPlainText().contains("alternate"));
        open("resetTerminal", true);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".reset.png", "PNG"));
        confirm("Terminal reset");
        QVERIFY(screen->toPlainText().trimmed().isEmpty());
        QCOMPARE(held->textCursor().selectedText(), original);
        QTest::keyClick(screen, Qt::Key_Up);
        QTRY_VERIFY(screen->toPlainText().contains("done"));
    }

    void mouseReporting()
    {
        auto desk = makeDesk({panes.last()}, false);
        desk->resize(900, 470);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *screen = desk->findChild<QPlainTextEdit *>();
        auto *hint = desk->findChild<QLabel *>("hint");
        QTRY_VERIFY(screen && screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(hint->text().contains("Program mouse"));
        screen->setFocus();
        auto *view = screen->viewport();
        screen->verticalScrollBar()->setValue(0);
        auto point = [screen](int row, int offset) {
            QTextCursor cursor(screen->document()->findBlockByNumber(row));
            cursor.setPosition(cursor.position() + offset);
            return screen->cursorRect(cursor).center() + QPoint(1, 0);
        };
        const auto start = point(0, 0);
        const auto end = point(1, 5); // after a wide glyph and a combining mark
        auto mouse = [view](QEvent::Type type, QPoint at, Qt::MouseButton button, Qt::MouseButtons buttons,
                            Qt::KeyboardModifiers mods = Qt::NoModifier) {
            QMouseEvent event(type, at, view->mapToGlobal(at), button, buttons, mods);
            QApplication::sendEvent(view, &event);
        };
        auto wheel = [](QWidget *widget, QPoint at, int delta, Qt::KeyboardModifiers mods = Qt::NoModifier) {
            QWheelEvent event(at, widget->mapToGlobal(at), {}, QPoint(0, delta), Qt::NoButton, mods,
                              Qt::NoScrollPhase, false);
            QApplication::sendEvent(widget, &event);
        };
        mouse(QEvent::MouseButtonPress, start, Qt::LeftButton, Qt::LeftButton, Qt::ControlModifier);
        mouse(QEvent::MouseMove, start + QPoint(1, 0), Qt::NoButton, Qt::LeftButton);
        mouse(QEvent::MouseMove, end, Qt::NoButton, Qt::LeftButton, Qt::ShiftModifier);
        mouse(QEvent::MouseButtonRelease, end, Qt::LeftButton, Qt::NoButton);
        QVERIFY(!screen->textCursor().hasSelection());
        wheel(view, start, 60);
        wheel(view, start, 60);
        wheel(view, end, -120);
        auto *bar = screen->verticalScrollBar();
        QVERIFY(bar->maximum() > 0);
        wheel(bar, bar->rect().center(), -120);
        QVERIFY(bar->value() > 0);
        bar->setValue(0);
        wheel(view, start, -120, Qt::ShiftModifier);
        bar->setValue(0);

        // Releasing Shift during the selection cannot turn it into a guest drag.
        mouse(QEvent::MouseButtonPress, start, Qt::LeftButton, Qt::LeftButton, Qt::ShiftModifier);
        mouse(QEvent::MouseMove, point(0, 5), Qt::NoButton, Qt::LeftButton);
        mouse(QEvent::MouseButtonRelease, point(0, 5), Qt::LeftButton, Qt::NoButton);
        QTRY_COMPARE(screen->textCursor().selectedText(), QString("local"));
        QTest::keyClick(screen, Qt::Key_C, Qt::ControlModifier | Qt::ShiftModifier);
        QCOMPARE(QApplication::clipboard()->text(), "local");
        QTest::keyClick(screen, Qt::Key_Escape);
        QTRY_VERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled));
        mouse(QEvent::MouseButtonPress, start, Qt::MiddleButton, Qt::MiddleButton);
        screen->clearFocus();
        screen->setFocus();
        mouse(QEvent::MouseButtonRelease, end, Qt::MiddleButton, Qt::NoButton);

        mouse(QEvent::MouseButtonPress, start, Qt::RightButton, Qt::RightButton);
        mouse(QEvent::MouseButtonRelease, start, Qt::RightButton, Qt::NoButton);
        QContextMenuEvent context(QContextMenuEvent::Mouse, start, view->mapToGlobal(start));
        QApplication::sendEvent(view, &context);
        QVERIFY(!QApplication::activePopupWidget());
        mouse(QEvent::MouseButtonPress, start, Qt::RightButton, Qt::RightButton, Qt::ShiftModifier);
        mouse(QEvent::MouseButtonRelease, start, Qt::RightButton, Qt::NoButton, Qt::ShiftModifier);
        QContextMenuEvent menuEvent(QContextMenuEvent::Mouse, start, view->mapToGlobal(start), Qt::ShiftModifier);
        QApplication::sendEvent(view, &menuEvent);
        QTRY_VERIFY(QApplication::activePopupWidget());
        auto *menu = qobject_cast<QMenu *>(QApplication::activePopupWidget());
        QVERIFY(menu);
        auto *route = menu->findChild<QAction *>("followMouse");
        QVERIFY(route && route->isChecked());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) {
            QVERIFY(menu->grab().save(capture + ".routing.png", "PNG"));
            QVERIFY(desk->grab().save(capture + ".mouse.png", "PNG"));
        }
        QTest::mouseClick(menu, Qt::LeftButton, Qt::NoModifier, menu->actionGeometry(route).center());
        QTRY_VERIFY(hint->text().contains("Local mouse"));
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        screen->setFocus();
        QTest::mouseClick(view, Qt::LeftButton, Qt::NoModifier, start);
        wheel(view, start, -120);
        bar->setValue(0);
        {
            auto other = makeDesk({panes.last()}, true);
            other->show();
            other->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(other.get()));
            auto *observer = other->findChild<QPlainTextEdit *>();
            QTRY_VERIFY(observer && observer->toPlainText().contains("local"));
            QVERIFY(!observer->testAttribute(Qt::WA_InputMethodEnabled));
            QTest::mouseClick(observer->viewport(), Qt::LeftButton, Qt::NoModifier, start);
            wheel(observer->viewport(), start, 120);
        }
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        screen->setFocus();
        QTest::keyClicks(screen, "!");
        QTRY_VERIFY(screen->toPlainText().contains("done"));
    }

    void negotiatedKeys()
    {
        auto desk = makeDesk({panes.last()}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *screen = desk->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(screen && screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(screen->toPlainText().contains("protocol-ready"));
        screen->setFocus();
        QTest::keyPress(screen, Qt::Key_K, Qt::ControlModifier);
        QKeyEvent repeat(QEvent::KeyPress, Qt::Key_K, Qt::ControlModifier, {}, true);
        QApplication::sendEvent(screen, &repeat);
        QTest::keyRelease(screen, Qt::Key_K, Qt::ControlModifier);
        QTest::keyClick(screen, Qt::Key_Return, Qt::ShiftModifier);
        QTest::keyClick(screen, Qt::Key_Escape);
        // Shortcut and selection releases must not become guest events.
        QTest::keyClick(screen, Qt::Key_S, Qt::ControlModifier | Qt::ShiftModifier);
        QTest::keyClick(screen, Qt::Key_B, Qt::ControlModifier);
        QTest::keyClick(screen, Qt::Key_Escape);
        QKeyEvent altGr(QEvent::KeyPress, Qt::Key_E, Qt::ControlModifier | Qt::AltModifier, "€");
        QApplication::sendEvent(screen, &altGr);
        QTest::keyRelease(screen, Qt::Key_E, Qt::ControlModifier | Qt::AltModifier);
        QInputMethodEvent preedit("に", {});
        QApplication::sendEvent(screen, &preedit);
        QTest::keyClick(screen, Qt::Key_Space);
        QInputMethodEvent commit;
        commit.setCommitString("日");
        QApplication::sendEvent(screen, &commit);
        QTRY_VERIFY(screen->toPlainText().contains("all-keys"));
        QTest::keyClick(screen, Qt::Key_Return, Qt::ShiftModifier);
        QTest::keyClick(screen, Qt::Key_X);
        const auto key = [screen](QEvent::Type type, int logical, Qt::KeyboardModifiers mods,
                                  quint32 scan, const QString &text = {}) {
            QKeyEvent event(type, logical, mods, scan, 0, 0, text);
            QApplication::sendEvent(screen, &event);
        };
        key(QEvent::KeyPress, Qt::Key_E, Qt::NoModifier, 26, "𐐀");
        key(QEvent::KeyRelease, Qt::Key_E, Qt::NoModifier, 26);
        key(QEvent::KeyPress, Qt::Key_Exclam, Qt::ShiftModifier, 10, "!");
        key(QEvent::KeyRelease, Qt::Key_Exclam, Qt::ShiftModifier, 11); // unrelated
        key(QEvent::KeyRelease, Qt::Key_1, Qt::NoModifier, 10);
        key(QEvent::KeyRelease, Qt::Key_Exclam, Qt::ShiftModifier, 10); // duplicate
        QTest::keyPress(screen, Qt::Key_B);
        // A stale release after crossing the Review fence cannot affect the guest.
        QTest::keyClick(screen, Qt::Key_S, Qt::ControlModifier | Qt::ShiftModifier);
        QTest::keyClick(screen, Qt::Key_Escape);
        QTest::keyRelease(screen, Qt::Key_B);
        QInputMethodEvent finalCommit;
        finalCommit.setCommitString("語");
        QApplication::sendEvent(screen, &finalCommit);
        QTRY_VERIFY(screen->toPlainText().contains("legacy-ready"));
        QTest::keyClick(screen, Qt::Key_A, Qt::ControlModifier);
        QTest::keyClick(screen, Qt::Key_C, Qt::ControlModifier);
        QTest::keyClick(screen, Qt::Key_D, Qt::ControlModifier);
        const auto shiftedCtrl = Qt::ControlModifier | Qt::ShiftModifier;
        key(QEvent::KeyPress, Qt::Key_At, Qt::ControlModifier, 34, QChar(0));
        key(QEvent::KeyRelease, Qt::Key_At, Qt::ControlModifier, 34);
        key(QEvent::KeyPress, Qt::Key_At, shiftedCtrl, 11, QChar(0));
        key(QEvent::KeyRelease, Qt::Key_2, Qt::NoModifier, 11);
        key(QEvent::KeyPress, Qt::Key_Question, shiftedCtrl, 61, QChar(127));
        key(QEvent::KeyRelease, Qt::Key_Slash, Qt::NoModifier, 61);
        QTest::keyClick(screen, Qt::Key_2, Qt::ControlModifier);
        QTest::keyClick(screen, Qt::Key_Backspace);
        QTest::keyClick(screen, Qt::Key_Tab);
        QTest::keyClick(screen, Qt::Key_Up, Qt::ControlModifier);
        QTest::keyClicks(screen, "!");
        QTRY_VERIFY(screen->toPlainText().contains("keys-received"));
    }

    void styleAndModePath()
    {
        auto desk = makeDesk({probe}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *terminal = qobject_cast<QPlainTextEdit *>(QApplication::focusWidget());
        QVERIFY(terminal);
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_COMPARE(terminal->document()->firstBlock().text(), QString("READY"));
        auto formats = [terminal] { return terminal->document()->firstBlock().layout()->formats(); };
        QTRY_COMPARE(formats().size(), 1);
        auto first = formats().first().format;
        QCOMPARE(first.foreground().color(), QColor(12, 210, 96));
        QCOMPARE(first.background().color(), QColor(32, 48, 64));
        QCOMPARE(first.fontWeight(), int(QFont::Bold));
        QVERIFY(first.fontUnderline());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".style.png", "PNG"));
        QTest::keyClick(terminal, Qt::Key_Up);
        QTRY_VERIFY(formats().size() == 1 && formats().first().format.foreground().color() == QColor(225, 60, 75));
        QVERIFY(!formats().first().format.fontUnderline());
        QCOMPARE(terminal->document()->firstBlock().text(), QString("READY"));
        QTest::keyClick(terminal, Qt::Key_Up);
        QTRY_VERIFY(terminal->toPlainText().contains("modes confirmed"));
    }

    void readlinePaste()
    {
        auto desk = makeDesk({shell}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *terminal = qobject_cast<QPlainTextEdit *>(QApplication::focusWidget());
        QVERIFY(terminal);
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(terminal->toPlainText().contains("gx-ready>"));
        auto *clipboard = QApplication::clipboard();
        const auto chord = Qt::ControlModifier | Qt::ShiftModifier;
        clipboard->setText("echo first >> inserted\necho second >> inserted");
        QTest::keyClick(terminal, Qt::Key_V, chord);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        QCOMPARE(dialog->windowTitle(), QString("Review paste"));
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(terminal->hasFocus());
        QVERIFY(!terminal->toPlainText().contains("echo first"));
        QTest::keyClick(terminal, Qt::Key_V, chord);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        auto *buttons = dialog->findChild<QDialogButtonBox *>();
        QVERIFY(buttons && buttons->button(QDialogButtonBox::Cancel)->isDefault());
        clipboard->setText("not the reviewed text");
        for (auto *button : buttons->buttons()) {
            if (buttons->buttonRole(button) == QDialogButtonBox::AcceptRole)
                QTest::mouseClick(button, Qt::LeftButton);
        }
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(terminal->hasFocus());
        QTRY_VERIFY(terminal->toPlainText().contains("echo second"));
        QVERIFY(!QFile::exists("inserted"));
        QTest::keyClick(terminal, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("inserted"));
        QTRY_VERIFY(terminal->toPlainText().count("gx-ready>") >= 2);
    }

    void splitWindow()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        const bool project = panes[1] == "project", late = panes[1] == "late";
        auto desk = makeDesk({}, false);
        const QSize wide(1640, 680);
        desk->resize(wide);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[2]));
        auto *source = desk->findChild<QWidget *>(panes[2]);
        auto *origin = source->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(origin->hasFocus() && origin->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(origin, "local");
        QTRY_VERIFY(origin->toPlainText().contains("local"));
        if (project)
            source->findChild<QAction *>("floatFromPane")->trigger();
        auto *before = source->parentWidget();
        const auto bounds = before->geometry();
        const auto activate = [&] {
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        };
        const auto choose = [&] {
            if (project) {
                QTest::keyClick(origin, Qt::Key_Space, Qt::ControlModifier);
                QTest::keyClick(origin, Qt::Key_W);
            } else {
                QTest::keyClick(origin, Qt::Key_W, Qt::AltModifier | Qt::ShiftModifier);
            }
            auto *dialog = QApplication::activeModalWidget();
            QVERIFY(dialog && dialog->objectName() == "splitPlacement");
            auto *window = dialog->findChild<QToolButton *>("window");
            QVERIFY(window && window->isChecked() && window->text().contains(project ? "Ctrl+Space" : "Alt+Shift+W"));
            const auto choice = dialog->findChild<QLabel *>("splitChoice")->text();
            QVERIFY(choice.contains("Float here") && choice.contains("tile right"));
            QCOMPARE(choice.contains("Project "), project);
            QCOMPARE(dialog->findChild<QPushButton *>("splitFolder") == nullptr, project);
            auto *percent = dialog->findChild<QSpinBox *>("splitShare");
            const auto preview = window->icon().pixmap(192, 104).toImage();
            percent->setValue(37);
            QVERIFY(preview != window->icon().pixmap(192, 104).toImage());
            if (!capture.isEmpty() && project)
                QVERIFY(dialog->grab().save(capture + ".window-choice.png", "PNG"));
        };
        choose();
        QTest::keyClick(QApplication::activeModalWidget(), Qt::Key_Escape);
        activate();
        QTRY_VERIFY(origin->hasFocus());
        QCOMPARE(source->parentWidget(), before);
        QCOMPARE(before->geometry(), bounds);
        QCOMPARE(desk->findChildren<QPlainTextEdit *>().size(), 1);
        choose();
        QApplication::activeModalWidget()->findChild<QPushButton *>("splitOpen")->click();
        if (late) {
            origin->setFocus();
            QTest::keyClicks(origin, "-later");
        }
        activate();
        QTRY_COMPARE(desk->findChildren<QPlainTextEdit *>().size(), 2);
        auto views = desk->findChildren<QPlainTextEdit *>();
        views.removeOne(origin);
        auto *added = views.first();
        auto *incoming = added->parentWidget();
        if (late) {
            QTRY_VERIFY(origin->hasFocus() && origin->toPlainText().contains("local-later"));
            QVERIFY(!added->testAttribute(Qt::WA_InputMethodEnabled));
            QVERIFY(qobject_cast<QSplitter *>(incoming->parentWidget()));
            QVERIFY(!desk->findChild<QWidget *>("paneFloat"));
            return;
        }
        QTRY_VERIFY(added->hasFocus() && added->testAttribute(Qt::WA_InputMethodEnabled));
        auto *frame = incoming->parentWidget();
        QCOMPARE(frame->objectName(), "paneFloat");
        QVERIFY(frame->isVisible() && source->isVisible());
        if (project) {
            QCOMPARE(source->parentWidget(), before);
            QCOMPARE(before->geometry(), bounds);
        }
        QTest::keyClicks(added, "pwd > $HOME/window-path");
        QTest::keyClick(added, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("window-path"));
        if (!capture.isEmpty() && project)
            QVERIFY(desk->grab().save(capture + ".window-placed.png", "PNG"));
        const auto saved = frame->geometry();
        desk->resize(590, 580);
        QTRY_VERIFY(added->isVisible() && !origin->isVisible());
        desk->resize(wide);
        QTRY_VERIFY(added->isVisible() && origin->isVisible());
        QCOMPARE(frame->geometry(), saved);
        auto observer = makeDesk({}, true);
        observer->resize(wide);
        observer->show();
        QVERIFY(QTest::qWaitForWindowActive(observer.get()));
        QTRY_VERIFY(observer->findChild<QWidget *>(incoming->objectName()));
        auto *other = observer->findChild<QWidget *>(incoming->objectName());
        QVERIFY(qobject_cast<QSplitter *>(other->parentWidget()));
        QVERIFY(!other->focusProxy()->testAttribute(Qt::WA_InputMethodEnabled));
        observer->close();
        activate();
        frame->findChild<QToolButton *>("floatDock")->click();
        if (project)
            before->findChild<QToolButton *>("floatDock")->click();
        auto *pair = qobject_cast<QSplitter *>(incoming->parentWidget());
        QVERIFY(pair && pair->widget(0) == source && pair->widget(1) == incoming);
        QTRY_COMPARE(qRound(100.0 * pair->sizes()[1] / (pair->sizes()[0] + pair->sizes()[1])), 37);
        QVERIFY(origin->toPlainText().contains("local"));
    }

    void splitShares()
    {
        auto desk = makeDesk({}, false);
        desk->setLayoutDirection(Qt::RightToLeft);
        desk->resize(1840, 620);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *split = desk->findChild<QPushButton *>("splitPane");
        QTRY_VERIFY(split && split->isEnabled());
        auto *source = desk->findChild<QWidget *>(panes.last());
        auto *terminal = source->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        terminal->setFocus();
        QTest::keyClicks(terminal, "original");
        QTRY_COMPARE(terminal->document()->firstBlock().text(), "original");
        const auto share = [](QSplitter *branch, int index) {
            const auto sizes = branch->sizes();
            return qRound(100.0 * sizes[index] / (sizes[0] + sizes[1]));
        };
        int count = 0;
        for (const auto &side : {QString("left"), QString("above"), QString("right"), QString("below")}) {
            const auto horizontal = side == "left" || side == "right";
            const auto first = side == "left" || side == "above";
            if (count == 1)
                desk->resize(2040, 1200);
            terminal->setFocus();
            QTRY_VERIFY(terminal->hasFocus() && split->isEnabled());
            split->click();
            auto *dialog = QApplication::activeModalWidget();
            QVERIFY(dialog);
            auto *fit = dialog->findChild<QPushButton *>("splitBest");
            auto *percent = dialog->findChild<QSpinBox *>("splitShare");
            auto *apply = dialog->findChild<QPushButton *>("splitOpen");
            QVERIFY(fit && percent && apply && !apply->isEnabled());
            fit->click();
            QVERIFY(apply->isEnabled());
            if (count < 2)
                QVERIFY(dialog->findChild<QToolButton *>(count ? "below" : "right")->isChecked());
            auto *item = dialog->findChild<QToolButton *>(side);
            item->click();
            const auto before = item->icon().pixmap(192, 104).toImage();
            if (!count) {
                percent->setValue(1);
                QCOMPARE(percent->value(), 10);
                percent->setValue(100);
                QCOMPARE(percent->value(), 90);
            }
            const int requested = first ? 36 : 61;
            percent->setValue(requested);
            const auto after = item->icon().pixmap(192, 104).toImage();
            QVERIFY(before != after);
            if (!count) {
                QCOMPARE(after.pixelColor(81, 8), desk->palette().shadow().color());
                QCOMPARE(before.pixelColor(81, 8), desk->palette().link().color());
            }
            apply->click();
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            ++count;
            QTRY_COMPARE(desk->findChildren<QSplitter *>().size(), count);
            auto *pair = qobject_cast<QSplitter *>(source->parentWidget());
            QVERIFY(pair && pair->widget(first ? 1 : 0) == source);
            QCOMPARE(pair->orientation(), horizontal ? Qt::Horizontal : Qt::Vertical);
            QTRY_COMPARE(share(pair, first ? 0 : 1), requested);
            auto *incoming = pair->widget(first ? 0 : 1);
            QCOMPARE(incoming->layoutDirection(), Qt::RightToLeft);
            QCOMPARE(source->layoutDirection(), Qt::RightToLeft);
            if (horizontal)
                QCOMPARE(incoming->x() < source->x(), first);
            else
                QCOMPARE(incoming->y() < source->y(), first);
            auto *added = pair->widget(first ? 0 : 1)->findChild<QPlainTextEdit *>();
            QTRY_VERIFY(added->hasFocus() && added->testAttribute(Qt::WA_InputMethodEnabled));
            QCOMPARE(terminal->document()->firstBlock().text(), "original");
        }
        auto *root = desk->findChildren<QSplitter *>().first();
        desk->resize(590, 640);
        QTRY_VERIFY(!root->handle(1)->isVisible());
        desk->resize(2040, 1200);
        QTRY_VERIFY(root->handle(1)->isVisible());
        QCOMPARE(share(root, 0), 36);
        auto observer = makeDesk({}, true);
        observer->resize(2040, 1200);
        observer->show();
        QTRY_COMPARE(observer->findChildren<QSplitter *>().size(), 4);
        for (const auto direction : {Qt::LeftToRight, Qt::RightToLeft}) {
            observer->setLayoutDirection(direction);
            auto *leaf = observer->findChild<QWidget *>(panes.last());
            QCOMPARE(leaf->layoutDirection(), direction);
            for (auto *pair : observer->findChildren<QSplitter *>()) {
                QCOMPARE(share(pair, 0), 50);
                if (pair->orientation() == Qt::Horizontal)
                    QVERIFY(pair->widget(0)->x() < pair->widget(1)->x());
                else
                    QVERIFY(pair->widget(0)->y() < pair->widget(1)->y());
            }
        }
    }

    void workspacePath()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1360, 780);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(sibling));
        auto *split = desk->findChild<QSplitter *>();
        QVERIFY(split);
        QCOMPARE(split->orientation(), Qt::Horizontal);
        QCOMPARE(split->widget(0)->objectName(), panes.first());
        QCOMPARE(split->widget(1)->objectName(), sibling);
        auto *right = split->widget(1)->findChild<QPlainTextEdit *>();
        QVERIFY(right);
        QTRY_VERIFY(right->testAttribute(Qt::WA_InputMethodEnabled));
        right->setFocus();
        QTest::keyClicks(right, "right-side");
        QTRY_COMPARE(right->document()->firstBlock().text(), QString("right-side"));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".desk.png", "PNG"));
        auto *seam = split->handle(1);
        auto *rail = desk->findChild<QListWidget *>("spaceList");
        QTest::keyClick(right, Qt::Key_F6);
        auto *current = qobject_cast<QPushButton *>(QApplication::focusWidget());
        QVERIFY(current && current->isChecked() && rail && seam);
        QTest::keyClick(current, Qt::Key_R);
        QTRY_VERIFY(seam->hasFocus());
        QVERIFY(seam->accessibleDescription().contains("from left"));
        auto *column = QAccessible::queryAccessibleInterface(seam);
        QVERIFY(column && column->role() == QAccessible::Splitter && column->state().focused);
        auto *value = column->valueInterface();
        QVERIFY(value && value->minimumStepSize().toInt() == 1);
        for (const auto direction : {Qt::RightToLeft, Qt::LeftToRight}) {
            desk->setLayoutDirection(direction);
            QTRY_COMPARE(split->widget(1)->layoutDirection(), direction);
            QCOMPARE(split->widget(0)->layoutDirection(), direction);
            QVERIFY(split->widget(0)->x() < seam->x() && split->widget(1)->x() > seam->x());
            QTest::keyClick(seam, Qt::Key_Return);
            const auto drawn = current->icon().pixmap(36, 24).toImage();
            QCOMPARE(drawn.pixelColor(30, 10), desk->palette().link().color());
            QCOMPARE(drawn.pixelColor(5, 10), desk->palette().shadow().color());
            QCOMPARE(rail->currentItem()->icon().pixmap(36, 24).toImage(), drawn);
            if (direction == Qt::RightToLeft && !capture.isEmpty())
                QVERIFY(desk->grab().save(capture + ".split-rtl.png", "PNG"));
            const auto x = seam->x();
            QCOMPARE(value->currentValue().toInt(), x);
            QVERIFY(value->minimumValue().toInt() < x && value->maximumValue().toInt() > x);
            value->setCurrentValue(x + 1);
            QCOMPARE(seam->x(), x + 1);
            QCOMPARE(split->widget(0)->width(), x + 1);
            QCOMPARE(split->widget(1)->x(), x + 1 + seam->width());
            QTest::keyClick(seam, Qt::Key_Left);
            QVERIFY(seam->x() < x);
            QTest::keyClick(seam, Qt::Key_End);
            QCOMPARE(seam->x(), value->maximumValue().toInt());
            value->setCurrentValue(0);
            QCOMPARE(seam->x(), value->minimumValue().toInt());
            QTest::keyClick(seam, Qt::Key_Return);
            const auto sizes = split->sizes();
            QTest::mousePress(seam, Qt::LeftButton);
            QTest::mouseMove(seam, seam->rect().center() + QPoint(72, 0));
            QCOMPARE(seam->x(), x + 72);
            value->setCurrentValue(x - 32);
            QCOMPARE(value->currentValue().toInt(), x + 72);
            desk->setLayoutDirection(direction == Qt::RightToLeft ? Qt::LeftToRight : Qt::RightToLeft);
            QTest::mouseRelease(seam, Qt::LeftButton);
            QCOMPARE(split->sizes(), sizes);
        }
        desk->setLayoutDirection(Qt::LeftToRight);
        QTest::keyClick(seam, Qt::Key_Return);
        const auto centered = split->sizes();
        QVERIFY(qAbs(centered[0] - centered[1]) <= 1);
        const auto map = [](const QIcon &icon) { return icon.pixmap(36, 24).toImage(); };
        const auto initial = map(current->icon());
        const auto railMap = [rail, map] { return map(rail->currentItem()->icon()); };
        QCOMPARE(initial, railMap());
        QTest::keyClick(seam, Qt::Key_Right);
        const auto step = split->sizes()[0] - centered[0];
        QVERIFY(step > 0);
        QTest::keyClick(seam, Qt::Key_Left, Qt::ShiftModifier);
        QVERIFY(split->sizes()[0] > centered[0] && split->sizes()[0] < centered[0] + step);
        QTest::keyClick(seam, Qt::Key_End);
        const auto limit = split->sizes();
        QVERIFY(limit[1] >= split->widget(1)->minimumSizeHint().width());
        QTest::keyClick(seam, Qt::Key_Right);
        QCOMPARE(split->sizes(), limit);
        QTest::keyClick(seam, Qt::Key_Home);
        QVERIFY(split->sizes()[0] < centered[0] && split->sizes()[0] >= split->widget(0)->minimumSizeHint().width());
        QTest::mouseDClick(seam, Qt::LeftButton);
        QCOMPARE(split->sizes(), centered);
        const auto drag = [seam] {
            QTest::mousePress(seam, Qt::LeftButton);
            QTest::mouseMove(seam, seam->rect().center() + QPoint(110, 0));
        };
        drag();
        QVERIFY(split->sizes()[0] > centered[0]);
        QVERIFY(initial != map(current->icon()));
        QCOMPARE(railMap(), map(current->icon()));
        QTest::keyClick(seam, Qt::Key_Escape);
        QTest::mouseRelease(seam, Qt::LeftButton);
        QCOMPARE(split->sizes(), centered);
        QCOMPARE(railMap(), initial);
        QVERIFY(right->hasFocus());
        drag();
        QEvent lost(QEvent::UngrabMouse);
        QApplication::sendEvent(seam, &lost);
        QTest::mouseRelease(seam, Qt::LeftButton);
        QCOMPARE(split->sizes(), centered);
        QCOMPARE(map(current->icon()), initial);
        drag();
        QTest::mouseRelease(seam, Qt::LeftButton);
        const auto resized = split->sizes();
        QVERIFY(resized[0] > centered[0]);
        QCOMPARE(railMap(), map(current->icon()));
        QTest::keyClick(seam, Qt::Key_Escape);
        QCOMPARE(split->sizes(), resized);
        QVERIFY(right->hasFocus());

        auto *place = desk->findChild<QPushButton *>("splitPane");
        QVERIFY(place && place->isEnabled());
        QTest::mouseClick(place, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        QCOMPARE(dialog->objectName(), QString("splitPlacement"));
        QVERIFY(dialog->findChild<QLabel *>("splitTarget")->text().contains(sibling));
        value->setCurrentValue(value->minimumValue());
        QCOMPARE(split->sizes(), resized);
        auto *open = dialog->findChild<QPushButton *>("splitOpen");
        QVERIFY(open && !open->isEnabled());
        const auto side = [dialog](const QString &id) { return dialog->findChild<QToolButton *>(id); };
        const auto boundary = qRound(192.0 * resized[0] / (resized[0] + resized[1]));
        const auto near = boundary + 5;
        for (const auto &id : {QString("left"), QString("right"), QString("above"), QString("below")}) {
            auto *item = side(id);
            QVERIFY(item);
            const auto image = item->icon().pixmap(192, 104).toImage();
            const auto fresh = [&image, desk = desk.get()](int x, int y) {
                return image.pixelColor(x, y) == desk->palette().link().color();
            };
            QVERIFY(!fresh(5, 5));
            QCOMPARE(fresh(near, 5), id == "left" || id == "above");
            QCOMPARE(fresh(186, 96), id == "right" || id == "below");
            QCOMPARE(fresh(near, 96), id == "left" || id == "below");
            QTest::mouseClick(item, Qt::LeftButton);
            QVERIFY(item->isChecked() && open->isEnabled());
            QCOMPARE(split->sizes(), resized);
        }
        dialog->findChild<QSpinBox *>("splitShare")->setValue(32);
        QCOMPARE(split->sizes(), resized);
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".split.png", "PNG"));
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(right->hasFocus());
        QCOMPARE(desk->findChildren<QSplitter *>().size(), 1);
        QCOMPARE(split->sizes(), resized);
        QCOMPARE(right->document()->firstBlock().text(), QString("right-side"));
        QTest::mouseClick(place, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        auto *below = dialog->findChild<QToolButton *>("below");
        QVERIFY(below);
        below->setFocus();
        QTest::keyClick(below, Qt::Key_Space);
        QTest::mouseClick(dialog->findChild<QPushButton *>("splitOpen"), Qt::LeftButton);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_COMPARE(desk->findChildren<QSplitter *>().size(), 2);
        auto *nested = qobject_cast<QSplitter *>(split->widget(1));
        QVERIFY(nested);
        QCOMPARE(nested->orientation(), Qt::Vertical);
        QCOMPARE(nested->widget(0)->objectName(), sibling);
        QCOMPARE(nested->widget(0)->findChild<QPlainTextEdit *>(), right);
        auto *child = nested->widget(1)->findChild<QPlainTextEdit *>();
        QVERIFY(child);
        QTRY_VERIFY(child->testAttribute(Qt::WA_InputMethodEnabled));
        QCOMPARE(desk->focusWidget(), child);
        QTRY_VERIFY(child->hasFocus());
        auto *row = nested->handle(1);
        row->setFocus();
        auto *separator = QAccessible::queryAccessibleInterface(row);
        QVERIFY(separator && separator->role() == QAccessible::Splitter && separator->text(QAccessible::Name) == "Row divider");
        auto *height = separator->valueInterface();
        QVERIFY(height && height->currentValue().toInt() == row->y());
        const int priorY = row->y();
        height->setCurrentValue(height->maximumValue());
        QVERIFY(row->y() > priorY && height->maximumValue().toInt() == row->y());
        QTest::keyClick(row, Qt::Key_Home);
        QCOMPARE(height->minimumValue().toInt(), row->y());
        height->setCurrentValue(priorY);
        QCOMPARE(row->y(), priorY);
        QTest::keyClick(row, Qt::Key_Up);
        QVERIFY(nested->sizes()[0] < nested->sizes()[1]);
        QCOMPARE(split->sizes(), resized);
        QTest::keyClick(row, Qt::Key_Escape);
        QVERIFY(child->hasFocus());
        const auto vertical = nested->sizes();
        const auto fullMap = railMap();
        QTest::keyClicks(child, "echo ");
        QTRY_VERIFY(child->toPlainText().contains("echo "));
        QTest::keyClick(child, Qt::Key_F6);
        QTest::keyClick(current, Qt::Key_Z);
        QTRY_VERIFY(!right->isVisible() && !split->widget(0)->isVisible());
        QVERIFY(child->hasFocus() && current->text().contains("Zoomed"));
        QTRY_VERIFY(child->width() > resized[1]);
        QCOMPARE(railMap(), fullMap);
        QCOMPARE(map(current->icon()), fullMap);
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".zoom.png", "PNG"));
        QInputMethodEvent composing("に", {});
        QApplication::sendEvent(child, &composing);
        QTest::keyClick(child, Qt::Key_Escape);
        QVERIFY(!right->isVisible());
        QTest::keyClick(child, Qt::Key_S, Qt::ControlModifier | Qt::ShiftModifier);
        QTest::keyClick(child, Qt::Key_Left, Qt::ShiftModifier);
        QVERIFY(child->textCursor().hasSelection());
        QTest::keyClick(child, Qt::Key_Escape);
        QVERIFY(!right->isVisible());
        QTest::keyClick(child, Qt::Key_Escape);
        QTRY_VERIFY(right->isVisible() && split->widget(0)->isVisible());
        QCOMPARE(split->sizes(), resized);
        QCOMPARE(nested->sizes(), vertical);
        QCOMPARE(railMap(), fullMap);
        QVERIFY(child->hasFocus());
        auto *balance = current->findChild<QAction *>("balanceSplits");
        auto *undo = current->findChild<QAction *>("undoSizes");
        QVERIFY(balance && balance->isEnabled() && undo && !undo->isEnabled());
        QTest::keyClick(child, Qt::Key_Space, Qt::ControlModifier);
        QTest::keyClick(child, Qt::Key_Equal);
        dialog = QApplication::activeModalWidget();
        QVERIFY(dialog && dialog->objectName() == "dividerReview");
        auto *changes = dialog->findChild<QTreeWidget *>("dividerChanges");
        QCOMPARE(changes->topLevelItemCount(), 2);
        QCOMPARE(changes->topLevelItem(0)->text(2), "50% / 50%");
        QCOMPARE(changes->topLevelItem(1)->text(0), "Right › Top / Bottom");
        QCOMPARE(railMap(), fullMap);
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".balance.png", "PNG"));
        dialog->findChild<QPushButton *>("dividerApply")->click();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        for (auto *branch : {split, nested})
            QVERIFY(qAbs(branch->sizes()[0] - branch->sizes()[1]) <= 1);
        QCOMPARE(railMap(), map(current->icon()));
        QVERIFY(undo->isEnabled());
        QTest::keyClick(child, Qt::Key_F6);
        QTest::keyClick(current, Qt::Key_Z, Qt::ControlModifier);
        QCOMPARE(split->sizes(), resized);
        QCOMPARE(nested->sizes(), vertical);
        QCOMPARE(railMap(), fullMap);
        QVERIFY(child->hasFocus() && !undo->isEnabled());
        const auto emphasize = [&] {
            QTest::keyClick(child, Qt::Key_F6);
            QTest::keyClick(current, Qt::Key_E);
            dialog = QApplication::activeModalWidget();
            QVERIFY(dialog && dialog->objectName() == "dividerReview");
            changes = dialog->findChild<QTreeWidget *>("dividerChanges");
        };
        // A nested boundary can change while the outer window stays put.
        emphasize();
        nested->setSizes({vertical[0] + 10, vertical[1] - 10});
        QTRY_VERIFY(!QApplication::activeModalWidget() && child->hasFocus());
        QVERIFY(!undo->isEnabled() && split->sizes() == resized);
        nested->setSizes(vertical);
        emphasize();
        const int span = resized[0] + resized[1];
        const int floor = span * 2 / 5;
        auto *left = split->widget(0);
        const int priorMinimum = left->minimumWidth();
        QVERIFY(floor > left->minimumSizeHint().width() && floor < resized[0]);
        left->setMinimumWidth(floor);
        auto *stale = dialog->findChild<QPushButton *>("dividerApply");
        stale->click();
        QVERIFY(!stale->isEnabled() && dialog->findChild<QLabel *>("dividerStatus")->text().contains("review again"));
        QCOMPARE(split->sizes(), resized);
        QCOMPARE(nested->sizes(), vertical);
        QVERIFY(!undo->isEnabled());
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        emphasize();
        QCOMPARE(changes->topLevelItemCount(), 2);
        QCOMPARE(changes->topLevelItem(0)->text(3), QString("Left · %1 px").arg(floor));
        QCOMPARE(changes->topLevelItem(0)->text(2), "40% / 60%");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".limited.png", "PNG"));
        dialog->findChild<QPushButton *>("dividerApply")->click();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(child->hasFocus());
        QCOMPARE(split->sizes(), QList<int>({floor, span - floor}));
        QCOMPARE(railMap(), map(current->icon()));
        QVERIFY(railMap() != fullMap && undo->isEnabled());
        emphasize();
        QVERIFY(!dialog->findChild<QPushButton *>("dividerApply"));
        QVERIFY(dialog->findChild<QLabel *>("dividerStatus")->text().contains("Already at the limit"));
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTest::keyClick(child, Qt::Key_F6);
        QTest::keyClick(current, Qt::Key_Z, Qt::ControlModifier);
        QCOMPARE(split->sizes(), resized);
        QCOMPARE(nested->sizes(), vertical);
        QCOMPARE(railMap(), fullMap);
        left->setMinimumWidth(priorMinimum);
        desk->resize(desk->width() + floor, desk->height() + 220);
        QTRY_VERIFY(split->width() > 3 * left->minimumSizeHint().width() + split->handleWidth());
        emphasize();
        QCOMPARE(changes->topLevelItemCount(), 2);
        QVERIFY(changes->isColumnHidden(3));
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".emphasize.png", "PNG"));
        dialog->findChild<QPushButton *>("dividerApply")->click();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(child->hasFocus() && right->isVisible() && split->widget(0)->isVisible());
        for (auto *pair : {split, nested})
            QVERIFY(qAbs(2 * pair->sizes()[0] - pair->sizes()[1]) <= 2);
        QVERIFY(undo->isEnabled());
        drag();
        QTest::keyClick(seam, Qt::Key_Escape);
        QTest::mouseRelease(seam, Qt::LeftButton);
        QVERIFY(undo->isEnabled());
        seam->setFocus();
        QTest::keyClick(seam, Qt::Key_Right);
        QVERIFY(!undo->isEnabled());
        QTest::keyClick(seam, Qt::Key_Escape);
        QTest::keyClick(child, Qt::Key_F6);
        QTest::keyClick(current, Qt::Key_B);
        dialog = QApplication::activeModalWidget();
        QVERIFY(dialog && dialog->objectName() == "dividerReview");
        dialog->findChild<QPushButton *>("dividerApply")->click();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(child->hasFocus());
        QTest::keyClick(child, Qt::Key_F6);
        auto *tab = qobject_cast<QPushButton *>(QApplication::focusWidget());
        QVERIFY(tab && tab->isChecked());
        QTest::keyClick(tab, Qt::Key_C, Qt::ControlModifier);
        const auto ref = QApplication::clipboard()->text();
        QVERIFY(ref.startsWith("task:") && ref.size() == 37);
        QTest::keyClick(tab, Qt::Key_Escape);
        QVERIFY(child->hasFocus());
        QTest::keyClicks(child, "hello $GENTRIX_TASK");
        QTest::keyClick(child, Qt::Key_Return);
        QTRY_VERIFY(child->toPlainText().contains("\nhello " + ref + "\n"));
        QTest::keyClick(child, Qt::Key_F6);
        QTest::keyClick(current, Qt::Key_Z);
        QVERIFY(!right->isVisible());
        QTest::mouseClick(place, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        QTest::mouseClick(dialog->findChild<QToolButton *>("above"), Qt::LeftButton);
        dialog->findChild<QSpinBox *>("splitShare")->setValue(74);
        QProcess client;
        client.start(QCoreApplication::applicationDirPath() + "/gentrix",
                     {"split", sibling, "above", "3", "--", "/bin/cat"});
        QVERIFY(client.waitForFinished(3000));
        QCOMPARE(client.exitCode(), 0);
        const auto external = QString::fromUtf8(client.readAllStandardOutput().trimmed());
        QTest::mouseClick(dialog->findChild<QPushButton *>("splitOpen"), Qt::LeftButton);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(external));
        QCOMPARE(desk->findChildren<QSplitter *>().size(), 3);
        QVERIFY(!undo->isEnabled());
        QVERIFY(child->isVisible() && !right->isVisible() && !desk->findChild<QWidget *>(external)->isVisible());
        QTest::keyClick(desk->focusWidget(), Qt::Key_F6);
        QTRY_VERIFY(current->hasFocus());
        QTest::keyClick(current, Qt::Key_Z);
        QTRY_VERIFY(child->isVisible() && right->isVisible() && desk->findChild<QWidget *>(external)->isVisible());
        QCOMPARE(right->document()->firstBlock().text(), "right-side");
        QTest::keyClick(child, Qt::Key_W, Qt::ControlModifier | Qt::ShiftModifier);
        QVERIFY(!desk->isVisible());
    }

    void resetShortcut()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *settings = desk->findChild<QPushButton *>("profileSettings");
        QTRY_VERIFY(settings->isEnabled() && desk->findChild<QWidget *>(panes[1]));
        auto *origin = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled));
        origin->setFocus();
        QTest::keyClicks(origin, "echo kept");
        QTRY_VERIFY(origin->toPlainText().contains("echo kept"));
        auto *back = desk->findChild<QPushButton *>("navigateBack");
        QVERIFY(back->accessibleDescription().contains("Alt+Left"));
        settings->click();
        auto *profile = QApplication::activeModalWidget();
        QVERIFY(profile);
        auto *source = profile->findChild<QPlainTextEdit *>("profileSource");
        auto *tabs = profile->findChild<QTabWidget *>();
        auto *rows = profile->findChild<QTreeWidget *>("profileShortcuts");
        auto *filter = profile->findChild<QLineEdit *>("shortcutSearch");
        auto *reset = profile->findChild<QPushButton *>("profileResetKey");
        auto *plan = profile->findChild<QPushButton *>("profilePlan");
        auto *apply = profile->findChild<QPushButton *>("profileApply");
        auto *rollback = profile->findChild<QPushButton *>("profileRollback");
        auto *edit = profile->findChild<QPushButton *>("profileEditKeys");
        QTRY_VERIFY(edit->isEnabled());
        tabs->setCurrentIndex(2);
        filter->setText("leader b");
        QVERIFY(reset->isEnabled());
        QCOMPARE(rows->currentItem()->text(1), "navigation.forward");
        auto *info = profile->findChild<QLabel *>("shortcutInfo");
        QVERIFY(info->text().contains("Overrides navigation.back"));
        QTRY_VERIFY(info->height() >= info->heightForWidth(info->width()));
        const auto original = source->toPlainText();
        QTest::mousePress(reset, Qt::LeftButton);
        filter->setText("primary+k");
        filter->setText("leader b");
        QTest::mouseRelease(reset, Qt::LeftButton);
        QVERIFY(!source->isReadOnly() && !apply->isEnabled());
        QCOMPARE(source->toPlainText(), original);
        rows->clearSelection();
        QVERIFY(!reset->isEnabled());
        filter->setText("list_keys.search_next");
        QVERIFY(rows->currentItem() && !reset->isEnabled());
        filter->setText("leader shift+b");
        QVERIFY(rows->currentItem() && !reset->isEnabled());
        filter->setText("primary+k");
        QCOMPARE(rows->currentItem()->text(0), "ctrl+shift+k");
        QVERIFY(reset->isEnabled());
        reset->click();
        source->appendPlainText("# private draft");
        QTRY_VERIFY(!source->isReadOnly());
        QVERIFY(!reset->isEnabled() && !apply->isEnabled());
        QVERIFY(source->toPlainText().contains("primary+k") && source->toPlainText().endsWith("# private draft"));
        plan->click();
        QTRY_VERIFY(apply->isEnabled());
        tabs->setCurrentIndex(2);
        QVERIFY(reset->isEnabled());
        reset->click();
        QTRY_VERIFY(apply->isEnabled());
        QVERIFY(!source->toPlainText().contains("primary+k") && source->toPlainText().contains("# portable"));
        tabs->setCurrentIndex(2);
        edit->click();
        auto *editor = QApplication::activeModalWidget();
        QVERIFY(editor && editor->objectName() == "shortcutDialog");
        auto *rules = editor->findChild<QTreeWidget *>("shortcutRows");
        auto *format = editor->findChild<QComboBox *>("shortcutFormat");
        QTRY_VERIFY(format->isEnabled() && rules->topLevelItemCount() == 4);
        format->setCurrentText("Gentrix");
        editor->findChild<QPlainTextEdit *>("shortcutSource")->setPlainText(original);
        editor->findChild<QPushButton *>("shortcutRead")->click();
        QTRY_VERIFY(format->isEnabled() && rules->topLevelItemCount() == 5);
        for (auto name : {"tab.close", "pane.close"})
            QCOMPARE(rules->findItems(name, Qt::MatchExactly, 2).first()->checkState(0), Qt::Unchecked);
        format->setCurrentIndex(0);
        QTRY_VERIFY(format->isEnabled() && rules->topLevelItemCount() == 4);
        for (auto name : {"tab.close", "pane.close"})
            QCOMPARE(rules->findItems(name, Qt::MatchExactly, 2).first()->checkState(0), Qt::Checked);
        rules->setCurrentItem(rules->findItems("navigation.back", Qt::MatchExactly, 2).first());
        auto *key = editor->findChild<QLineEdit *>("shortcutChord");
        key->selectAll();
        QTest::keyClicks(key, "alt+m");
        editor->findChild<QPushButton *>("shortcutStage")->click();
        QTRY_VERIFY(QApplication::activeModalWidget() == profile && apply->isEnabled());
        tabs->setCurrentIndex(2);
        filter->setText("leader b");
        QVERIFY(reset->isEnabled());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) QVERIFY(profile->grab().save(capture + ".reset-key.png", "PNG"));
        QTest::mouseClick(reset, Qt::LeftButton);
        QTRY_VERIFY(apply->isEnabled());
        tabs->setCurrentIndex(2);
        QCOMPARE(rows->currentItem()->text(1), "navigation.back");
        QVERIFY(!reset->isEnabled());
        filter->setText("alt+m");
        QCOMPARE(rows->currentItem()->text(1), "navigation.back");
        QVERIFY(reset->isEnabled());
        QVERIFY(back->accessibleDescription().contains("Alt+Left"));
        apply->click();
        QTRY_VERIFY(rollback->isEnabled() && back->accessibleDescription().contains("Alt+M"));
        rollback->click();
        QTRY_VERIFY(apply->isEnabled());
        tabs->setCurrentIndex(2);
        filter->setText("primary+k");
        QVERIFY(rows->currentItem() && !reset->isEnabled());
        rollback->click();
        QVERIFY(!apply->isEnabled());
        QTest::keyClick(profile, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        for (bool manual : {false, true}) {
            desk->findChild<QPushButton *>("searchTasks")->click();
            auto *search = QApplication::activeModalWidget();
            QVERIFY(search);
            search->findChild<QLineEdit *>("searchQuery")->setText(panes[2]);
            auto *jump = search->findChild<QPushButton *>("searchJump");
            QTRY_VERIFY(jump->isEnabled());
            jump->click();
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            QTRY_VERIFY(back->isEnabled());
            auto *other = desk->findChild<QWidget *>(panes[2])->findChild<QPlainTextEdit *>();
            QTRY_VERIFY(other->hasFocus());
            if (manual) QTest::keyClick(other, Qt::Key_M, Qt::AltModifier);
            else {
                QTest::keyClick(other, Qt::Key_Space, Qt::ControlModifier);
                QTest::keyClick(other, Qt::Key_B);
            }
            QTRY_VERIFY(origin->hasFocus());
        }
        QTest::keyClicks(origin, "-draft > proof");
        QTest::keyClick(origin, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("proof"));
    }

    void shortcutImport()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes.last()));
        auto *terminal = desk->findChild<QWidget *>(panes.last())->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled) && terminal->toPlainText().contains("READY"));
        terminal->setFocus();
        QTest::keyClicks(terminal, "a");
        QTRY_VERIFY(terminal->toPlainText().contains("61"));
        auto *hint = desk->findChild<QLabel *>("keyboardHelp");
        auto *settings = desk->findChild<QPushButton *>("profileSettings");
        QTest::mouseClick(settings, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *profile = QApplication::activeModalWidget();
        auto *source = profile->findChild<QPlainTextEdit *>("profileSource");
        auto *tabs = profile->findChild<QTabWidget *>();
        auto *apply = profile->findChild<QPushButton *>("profileApply");
        auto *edit = profile->findChild<QPushButton *>("profileEditKeys");
        QTRY_VERIFY(edit && edit->isEnabled());
        tabs->setCurrentIndex(2);
        const auto original = source->toPlainText();
        QVERIFY(original.contains("# retain"));
        QTest::mouseClick(edit, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget() != profile);
        auto *dialog = QApplication::activeModalWidget();
        auto *format = dialog->findChild<QComboBox *>("shortcutFormat");
        auto *rules = dialog->findChild<QTreeWidget *>("shortcutRows");
        auto *stage = dialog->findChild<QPushButton *>("shortcutStage");
        auto *status = dialog->findChild<QLabel *>("shortcutStatus");
        auto *input = dialog->findChild<QPlainTextEdit *>("shortcutSource");
        auto *read = dialog->findChild<QPushButton *>("shortcutRead");
        auto *mode = dialog->findChild<QComboBox *>("shortcutMode");
        QVERIFY(format && rules && stage && status && input && read && mode);
        QTRY_VERIFY(format->isEnabled() && rules->topLevelItemCount() == 1);
        QCOMPARE(mode->currentData().toString(), "replace");
        format->setCurrentText("T3");
        auto paste = [&](const QString &text) {
            QApplication::clipboard()->setText(text);
            input->setFocus();
            QTest::keyClick(input, Qt::Key_A, Qt::ControlModifier);
            QTest::keyClick(input, Qt::Key_V, Qt::ControlModifier);
        };
        auto rejected = [&] {
            QTest::mouseClick(read, Qt::LeftButton);
            QTRY_VERIFY(read->isEnabled() && status->text().contains("Invalid JSON"));
            QCOMPARE(rules->topLevelItemCount(), 0);
            QVERIFY(!stage->isEnabled());
        };
        // NBSP is not JSON whitespace. Neither an import nor a later edit
        // may change it into a valid mapping before the CLI sees it.
        const QString invalid = "[\u00a0{\"key\":\"mod+g\",\"command\":\"terminal.toggle\"}]\r\n";
        paste(invalid);
        rejected();
        input->moveCursor(QTextCursor::End);
        QTest::keyClicks(input, " ");
        rejected();
        paste(QString(131073, QChar(0x00e9)));
        QVERIFY(status->text().contains("256 KiB"));
        rejected();
        auto openFile = [&](const QString &name) {
            QTest::mouseClick(dialog->findChild<QPushButton *>("shortcutFile"), Qt::LeftButton);
            QTRY_VERIFY(qobject_cast<QFileDialog *>(QApplication::activeModalWidget()));
            auto *picker = qobject_cast<QFileDialog *>(QApplication::activeModalWidget());
            picker->selectFile(QDir::current().absoluteFilePath(name));
            static_cast<QDialog *>(picker)->accept();
            QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
        };
        openFile("invalid-utf8.json");
        QVERIFY(status->text().contains("not valid UTF-8"));
        openFile("not-whitespace.json");
        rejected();
        auto *starter = dialog->findChild<QPushButton *>("shortcutStarter");
        QTest::mouseClick(starter, Qt::LeftButton);
        QTest::mouseClick(read, Qt::LeftButton);
        input->setPlainText(invalid);
        QTRY_VERIFY(read->isEnabled() && status->text().contains("Excerpt changed"));
        QCOMPARE(rules->topLevelItemCount(), 0);
        QTest::mouseClick(starter, Qt::LeftButton);
        QTest::mouseClick(read, Qt::LeftButton);
        QTRY_VERIFY(read->isEnabled() && rules->topLevelItemCount() == 2);
        QTest::mouseClick(dialog->findChild<QPushButton *>("shortcutNone"), Qt::LeftButton);
        QVERIFY(!stage->isEnabled());
        QTest::mouseClick(dialog->findChild<QPushButton *>("shortcutMapped"), Qt::LeftButton);
        QCOMPARE(rules->topLevelItem(0)->checkState(0), Qt::Checked);
        QCOMPARE(rules->topLevelItem(1)->checkState(0), Qt::Unchecked);
        QVERIFY(rules->topLevelItem(1)->text(3).contains("global"));
        format->setCurrentText("tmux");
        QVERIFY(!stage->isEnabled());
        QCOMPARE(mode->currentData().toString(), "merge");
        QApplication::clipboard()->setText("set -g prefix C-b\nbind z resize-pane -Z\nbind x run-shell 'touch forbidden'\n");
        input->setFocus();
        QTest::keyClick(input, Qt::Key_A, Qt::ControlModifier);
        QTest::keyClick(input, Qt::Key_V, Qt::ControlModifier);
        QTest::mouseClick(read, Qt::LeftButton);
        QTRY_VERIFY(read->isEnabled() && rules->topLevelItemCount() == 3);
        QCOMPARE(rules->topLevelItem(2)->checkState(0), Qt::Unchecked);
        QTest::mouseClick(dialog->findChild<QPushButton *>("shortcutAdd"), Qt::LeftButton);
        auto *chord = dialog->findChild<QLineEdit *>("shortcutChord");
        auto *action = dialog->findChild<QComboBox *>("shortcutAction");
        auto *direct = dialog->findChild<QPushButton *>("shortcutDirect");
        auto *leaf = dialog->findChild<QPushButton *>("shortcutLeaf");
        QVERIFY(direct && leaf && direct->isEnabled());
        direct->setFocus();
        QTest::keyClick(direct, Qt::Key_Space);
        QTRY_VERIFY(QApplication::activeModalWidget() != dialog);
        auto *recording = QApplication::activeModalWidget();
        auto *feedback = recording->findChild<QLabel *>("chordFeedback");
        QVERIFY(feedback);
        QTest::keyClick(recording, Qt::Key_K);
        QVERIFY(feedback->text().contains("direct shortcut"));
        QTest::keyClick(recording, Qt::Key_C, Qt::ControlModifier);
        QVERIFY(feedback->text().contains("Protected"));
        QKeyEvent compose(QEvent::KeyPress, Qt::Key_E, Qt::ControlModifier | Qt::AltModifier, "€");
        QApplication::sendEvent(recording, &compose);
        QVERIFY(feedback->text().contains("AltGr"));
        QTest::keyClick(recording, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
        QVERIFY(chord->text().isEmpty());
        QTest::mouseClick(direct, Qt::LeftButton);
        recording = QApplication::activeModalWidget();
        QTest::keyClick(recording, Qt::Key_F6);
        QTRY_COMPARE(chord->text(), "f6");
        QTest::mouseClick(direct, Qt::LeftButton);
        recording = QApplication::activeModalWidget();
        QTest::keyClick(recording, Qt::Key_PageUp, Qt::AltModifier | Qt::ShiftModifier);
        QTRY_COMPARE(chord->text(), "alt+shift+pageup");
        QTest::mouseClick(leaf, Qt::LeftButton);
        recording = QApplication::activeModalWidget();
        QTest::keyClick(recording, Qt::Key_Percent, Qt::ShiftModifier);
        QTRY_COMPARE(chord->text(), "leader shift+5");
        QTest::mouseClick(leaf, Qt::LeftButton);
        recording = QApplication::activeModalWidget();
        QTest::keyClick(recording, Qt::Key_Z);
        QTRY_COMPARE(chord->text(), "leader z");
        action->setCurrentText("palette");
        QTest::mouseClick(stage, Qt::LeftButton);
        QTRY_VERIFY(stage->isEnabled() && status->text().contains("duplicate"));
        QCOMPARE(source->toPlainText(), original);
        chord->setFocus();
        chord->selectAll();
        QTest::keyClicks(chord, "leader ctrl+b");
        action->setCurrentText("remove");
        QTest::mouseClick(dialog->findChild<QPushButton *>("shortcutAdd"), Qt::LeftButton);
        QTest::keyClicks(chord, "leader leader");
        action->setCurrentText("leader.send");
        QTest::mouseClick(stage, Qt::LeftButton);
        QTRY_VERIFY(stage->isEnabled() && status->text().contains("conflict"));
        QCOMPARE(source->toPlainText(), original);
        rules->topLevelItem(4)->setCheckState(0, Qt::Unchecked);
        rules->setCurrentItem(rules->topLevelItem(3));
        QTest::mouseClick(leaf, Qt::LeftButton);
        recording = QApplication::activeModalWidget();
        QKeyEvent repeat(QEvent::KeyPress, Qt::Key_P, Qt::NoModifier, "p", true);
        QApplication::sendEvent(recording, &repeat);
        QTest::keyPress(recording, Qt::Key_K);
        QTest::keyRelease(recording, Qt::Key_P);
        QCOMPARE(chord->text(), "leader ctrl+b");
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(recording->grab().save(capture + ".record.png", "PNG"));
        QTest::keyRelease(recording, Qt::Key_K);
        QTRY_COMPARE(chord->text(), "leader k");
        action->setCurrentText("palette");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".migration.png", "PNG"));
        QTest::mouseClick(stage, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget() == profile && apply->isEnabled());
        QVERIFY(source->toPlainText().contains("leader k") && source->toPlainText().contains("# retain"));
        QVERIFY(!source->toPlainText().contains("forbidden"));
        QVERIFY(hint->toolTip().contains("Ctrl+Space"));
        QTest::mouseClick(apply, Qt::LeftButton);
        QTRY_VERIFY(edit->isEnabled() && hint->toolTip().contains("Ctrl+B"));
        tabs->setCurrentIndex(2);
        QTest::mouseClick(edit, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget() != profile);
        dialog = QApplication::activeModalWidget();
        mode = dialog->findChild<QComboBox *>("shortcutMode");
        QTRY_VERIFY(mode->isEnabled());
        mode->setCurrentText("Reset shortcuts");
        source->appendPlainText("# newer draft");
        QTest::mouseClick(dialog->findChild<QPushButton *>("shortcutStage"), Qt::LeftButton);
        QTRY_COMPARE(QApplication::activeModalWidget(), profile);
        QTRY_VERIFY(profile->findChild<QLabel *>("profileStatus")->text().contains("Draft changed"));
        QVERIFY(!apply->isEnabled());
        QVERIFY(source->toPlainText().endsWith("# newer draft"));
        QTest::mouseClick(edit, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget() != profile);
        dialog = QApplication::activeModalWidget();
        mode = dialog->findChild<QComboBox *>("shortcutMode");
        QTRY_VERIFY(mode->isEnabled());
        mode->setCurrentText("Reset shortcuts");
        QTest::mouseClick(dialog->findChild<QPushButton *>("shortcutStage"), Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget() == profile && apply->isEnabled());
        QVERIFY(!source->toPlainText().contains("leader k"));
        QVERIFY(source->toPlainText().contains("# retain"));
        QTest::keyClick(profile, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        terminal->setFocus();
        QTest::keyClick(terminal, Qt::Key_B, Qt::ControlModifier);
        QTest::keyClick(terminal, Qt::Key_K);
        QTRY_VERIFY(QApplication::activeModalWidget());
        QCOMPARE(QApplication::activeModalWidget()->objectName(), "taskSearch");
        QTest::keyClick(QApplication::activeModalWidget(), Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        terminal->setFocus();
        QTest::keyClick(terminal, Qt::Key_B, Qt::ControlModifier);
        QTest::keyClick(terminal, Qt::Key_B, Qt::ControlModifier);
        QTest::keyClicks(terminal, "!");
        QTRY_VERIFY(terminal->toPlainText().contains("610221"));
    }

    void firstUse()
    {
        const auto mode = panes.last();
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, mode == "observer");
        desk->resize(1020, 660);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QPlainTextEdit *>());
        auto *screen = desk->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(screen->toPlainText().contains("gx-ready>"));
        auto *bar = desk->findChild<QWidget *>("guideBar");
        if (mode == "observer") {
            QVERIFY(!bar && !screen->testAttribute(Qt::WA_InputMethodEnabled));
            return;
        }
        QVERIFY(bar);
        auto *quiet = bar->findChild<QPushButton *>("quietStart");
        auto *guided = bar->findChild<QPushButton *>("guidedStart");
        const bool resume = mode.startsWith("resume");
        if (mode == "repeat" || resume) {
            QVERIFY(!bar->isVisible());
            if (mode == "repeat") return;
        } else {
            QTRY_VERIFY(quiet->isVisible() && guided->isVisible());
            QVERIFY(!QApplication::activeModalWidget());
            QTRY_VERIFY(screen->hasFocus() && screen->testAttribute(Qt::WA_InputMethodEnabled));
            QTest::keyClicks(screen, "echo private-draft");
            QTRY_VERIFY(screen->toPlainText().contains("echo private-draft"));
            if (!capture.isEmpty())
                QVERIFY(desk->grab().save(capture + ".welcome.png", "PNG"));
            if (mode == "quiet") {
                QTest::mouseClick(quiet, Qt::LeftButton);
                auto *dismiss = bar->findChild<QPushButton *>("dismissGuide");
                QTRY_VERIFY(dismiss->isVisible() && dismiss->isEnabled());
                QVERIFY(bar->findChild<QLabel *>("guideHint")->text().contains("Ctrl+G"));
                QVERIFY(screen->hasFocus());
                QTest::mouseClick(dismiss, Qt::LeftButton);
                QVERIFY(!bar->isVisible());
                return;
            }
        }
        auto reopen = [screen, &desk] {
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            screen->setFocus();
            QTest::keyClick(screen, Qt::Key_P, Qt::ControlModifier | Qt::ShiftModifier);
            auto *search = QApplication::activeModalWidget();
            QVERIFY(search && search->objectName() == "taskSearch");
            QTest::keyClick(search->findChild<QLineEdit *>("searchQuery"), Qt::Key_Greater);
            auto *palette = QApplication::activeModalWidget();
            QVERIFY(palette && palette->objectName() == "commandPalette");
            auto *field = palette->findChild<QLineEdit *>("paletteQuery");
            QTest::keyClicks(field, "guided setup");
            QTest::keyClick(field, Qt::Key_Return);
        };
        if (resume) reopen();
        else QTest::mouseClick(guided, Qt::LeftButton);
        auto *tour = QApplication::activeModalWidget();
        QVERIFY(tour && tour->objectName() == "guidedSetup");
        auto *next = tour->findChild<QPushButton *>("guideNext");
        auto *progress = tour->findChild<QLabel *>("guideProgress");
        const auto advance = [](QPushButton *button) {
            QTRY_VERIFY(button->hasFocus() && button->isEnabled());
            QTest::keyClick(button, Qt::Key_Return);
        };
        if (mode.startsWith("resume-example-")) {
            const auto name = mode.sliced(QString("resume-example-").size());
            tour->resize(336, 345);
            QTRY_VERIFY(next->isEnabled() && progress->text().contains("Resumed") && next->text() == "Finish");
            auto *back = tour->findChild<QPushButton *>("guideBack");
            const auto check = [&] {
                QTRY_VERIFY(next->isEnabled() && next->hasFocus() && next->text() == "Finish");
                QVERIFY(tour->width() <= 340 && next->visibleRegion().contains(next->rect().center()));
                if (name == "harness") {
                    auto *status = tour->findChild<QLabel *>("guideStartup");
                    QVERIFY(status);
                    QTRY_VERIFY(status->text().contains("agent:Gents · Host · unavailable"));
                } else if (name == "remote") {
                    QTRY_VERIFY(tour->findChild<QTreeWidget *>("setupRoutes"));
                    auto *rows = tour->findChild<QTreeWidget *>("setupRoutes");
                    QCOMPARE(rows->palette().base(), desk->palette().base());
                    QCOMPARE(rows->palette().highlight(), desk->palette().highlight());
                    QVERIFY(rows->currentItem());
                    QCOMPARE(rows->currentItem()->text(1), "unsupported place");
                    QCOMPARE(rows->currentItem()->text(2), "lab");
                    QCOMPARE(rows->topLevelItem(0)->text(1), "unbound");
                    QVERIFY(!tour->findChild<QPushButton *>("setupBind"));
                } else if (name == "bay") {
                    QTRY_VERIFY(tour->findChild<QTreeView *>("guideBay"));
                    auto *bay = tour->findChild<QTreeView *>("guideBay");
                    QCOMPARE(bay->palette().base(), desk->palette().base());
                    QCOMPARE(bay->palette().highlight(), desk->palette().highlight());
                    auto current = bay->currentIndex();
                    QCOMPARE(current.siblingAtColumn(1).data().toString(), "bay");
                    QVERIFY(current.siblingAtColumn(2).data().toString().contains("reference only"));
                } else {
                    auto *result = tour->findChild<QLabel *>("guideImport");
                    QVERIFY(result);
                    QTRY_VERIFY(result->text().contains("split.right"));
                }
            };
            check();
            if (!capture.isEmpty()) QVERIFY(tour->grab().save(capture + ".guide-" + name + ".png", "PNG"));
            const auto pick = [&] {
                QTest::keyClick(back, Qt::Key_Space);
                QTRY_VERIFY(next->isEnabled() && tour->findChild<QComboBox *>("guideExamples"));
                QVERIFY(next->visibleRegion().contains(next->rect().center()));
            };
            pick();
            auto *choice = tour->findChild<QComboBox *>("guideExamples");
            const QStringList names{"shortcuts", "harness", "remote", "bay"};
            QCOMPARE(choice->currentIndex(), names.indexOf(name));
            choice->setFocus();
            QTest::keyClick(choice, Qt::Key_Home);
            for (int i = 0; i < names.indexOf(name); ++i) QTest::keyClick(choice, Qt::Key_Down);
            if (!capture.isEmpty()) QVERIFY(tour->grab().save(capture + ".guide-choices.png", "PNG"));
            QTest::keyClick(choice, Qt::Key_Return);
            check();
            pick();
            choice = tour->findChild<QComboBox *>("guideExamples");
            choice->setFocus();
            QTest::keyClick(choice, Qt::Key_End);
            QCOMPARE(choice->currentText(), "Skip");
            QCOMPARE(next->text(), "Finish");
            QTest::keyClick(back, Qt::Key_Space);
            QTRY_VERIFY(next->isEnabled() && progress->text().contains("6 / 8"));
            advance(next);
            QTRY_VERIFY(next->isEnabled() && progress->text().contains("7 / 8"));
            QCOMPARE(tour->findChild<QComboBox *>("guideExamples")->currentText(), "Skip");
            QCOMPARE(next->text(), "Finish");
            QTest::keyClick(next, Qt::Key_Space);
            QTRY_VERIFY(!QApplication::activeModalWidget());
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            QTRY_VERIFY(screen->hasFocus());
            return;
        }
        if (!resume) {
            QTRY_VERIFY(next->isEnabled() && next->accessibleDescription().contains("Ctrl+G"));
            auto *accessible = QAccessible::queryAccessibleInterface(next);
            QVERIFY(accessible && accessible->text(QAccessible::Description).contains("Preview a split"));
            if (!capture.isEmpty())
                QVERIFY(tour->grab().save(capture + ".tour.png", "PNG"));
            advance(next);
            QTRY_VERIFY(next->isEnabled() && next->accessibleDescription().contains("Two panes"));
            advance(next);
        }
        if (!resume || mode == "resume-changes") {
            QTRY_VERIFY(next->isEnabled() && progress->text().contains("3 / 8"));
            QCOMPARE(progress->text().contains("Resumed"), resume);
            auto *patch = tour->findChild<QPlainTextEdit *>("practicePatch");
            QVERIFY(patch && patch->isReadOnly() && patch->toPlainText().contains("-Run locally\n+Run on Linux"));
            QCOMPARE(patch->extraSelections().size(), 1);
            QVERIFY(!tour->findChild<QPushButton *>("foldHunk"));
            if (!capture.isEmpty()) QVERIFY(tour->grab().save(capture + ".tour-diff.png", "PNG"));
            advance(next);
        }
        if (!resume || mode == "resume-changes" || mode == "resume-question") {
            QTRY_VERIFY(next->isEnabled() && progress->text().contains("4 / 8"));
            QCOMPARE(progress->text().contains("Resumed"), mode == "resume-question");
            auto *inbox = tour->findChild<QTreeWidget *>("gentsQuestionRows");
            QVERIFY(inbox && inbox->currentItem() && !tour->findChild<QPushButton *>("gentsReadQuestion"));
            QCOMPARE(inbox->currentItem()->text(0), inbox->topLevelItem(0)->text(0));
            QCOMPARE(inbox->currentItem()->text(3), "logs-42");
            QVERIFY(inbox->currentItem()->data(0, Qt::UserRole + 1).toString().contains("build-42"));
            if (!capture.isEmpty()) QVERIFY(tour->grab().save(capture + ".tour-inbox.png", "PNG"));
            advance(next);
        }
        if (mode != "resume") {
            QTRY_VERIFY(next->isEnabled() && progress->text().contains("5 / 8"));
            QCOMPARE(progress->text().contains("Resumed"), mode == "resume-source");
            auto *source = tour->findChild<QTreeWidget *>("searchResults");
            QVERIFY(source && source->currentItem() && !source->currentItem()->isHidden());
            QCOMPARE(source->currentItem()->text(2), "Studio");
            QCOMPARE(source->currentItem()->text(3), "Logs");
            QCOMPARE(tour->findChild<QLineEdit *>()->text(), "task:ace041");
            if (!capture.isEmpty()) QVERIFY(tour->grab().save(capture + ".tour-source.png", "PNG"));
            advance(next);
        }
        QTRY_VERIFY(next->isEnabled() && progress->text().contains("6 / 8"));
        QCOMPARE(progress->text().contains("Resumed"), mode == "resume");
        auto *rows = tour->findChild<QTreeWidget *>("searchResults");
        QVERIFY(rows && rows->currentItem() && !rows->topLevelItem(0)->isHidden());
        QCOMPARE(rows->topLevelItem(0)->text(2), "Archive");
        QCOMPARE(rows->currentItem()->text(2), "Studio");
        QCOMPARE(rows->currentItem()->text(3), "Notes");
        QCOMPARE(tour->findChild<QLineEdit *>()->text(), "Shell");
        if (mode == "crash") {
            puts("at-search");
            fflush(stdout);
            getchar();
            QFAIL("Expected the harness to kill this window");
        }
        tour->resize(336, 345);
        QTRY_VERIFY(tour->width() <= 340 && next->visibleRegion().contains(next->rect().center()));
        if (!capture.isEmpty())
            QVERIFY(tour->grab().save(capture + ".tour-search.png", "PNG"));
        auto *back = tour->findChild<QPushButton *>("guideBack");
        QTest::keyClick(back, Qt::Key_Space);
        QTRY_VERIFY(next->isEnabled() && progress->text().contains("5 / 8"));
        QVERIFY(next->visibleRegion().contains(next->rect().center()));
        if (!capture.isEmpty()) QVERIFY(tour->grab().save(capture + ".tour-narrow-source.png", "PNG"));
        QTest::keyClick(tour->findChild<QPushButton *>("guideReplay"), Qt::Key_Space);
        QTRY_VERIFY(next->isEnabled() && !back->isEnabled());
        QTest::keyClick(tour->findChild<QPushButton *>("guidePause"), Qt::Key_Space);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(screen->hasFocus());
        QVERIFY(!bar->isVisible());
        reopen();
        tour = QApplication::activeModalWidget();
        QVERIFY(tour && tour->objectName() == "guidedSetup");
        next = tour->findChild<QPushButton *>("guideNext");
        QTRY_VERIFY(next->isEnabled() && next->accessibleDescription().contains("Preview a split"));
        for (int i = 0; i < 7; ++i) advance(next);
        QTRY_VERIFY(tour->findChild<QLabel *>("guideImport") && tour->findChild<QLabel *>("guideImport")->text().contains("split.right"));
        if (!capture.isEmpty())
            QVERIFY(tour->grab().save(capture + ".tour-keys.png", "PNG"));
        advance(next);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(screen->hasFocus());
        QVERIFY(screen->toPlainText().contains("echo private-draft"));
        QTest::keyClicks(screen, "-after > proof");
        QTest::keyClick(screen, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("proof"));
    }

    void safeKeys()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes.last()));
        auto *terminal = desk->findChild<QWidget *>(panes.last())->findChild<QPlainTextEdit *>();
        auto *restore = desk->findChild<QPushButton *>("restoreProfileKeys");
        auto *hint = desk->findChild<QLabel *>("keyboardHelp");
        auto *warning = desk->findChild<QLabel *>("workspaceProfileWarning");
        QTRY_VERIFY(terminal && terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(hint->toolTip().contains("Ctrl+Space") && restore->isVisible());
        QVERIFY(warning->isVisible());
        QVERIFY(!restore->isEnabled());
        terminal->setFocus();
        QTest::keyClick(terminal, Qt::Key_B, Qt::ControlModifier);
        QTRY_VERIFY(terminal->toPlainText().contains("02"));
        QSaveFile file(".config/gentrix/gentrix.toml");
        QVERIFY(file.open(QIODevice::WriteOnly));
        const QByteArray profile = "schema=1\n[bindings]\n'ctrl+b'='leader'\n[list_keys]\nsearch_next='ctrl+j'\n";
        QCOMPARE(file.write(profile), profile.size());
        QVERIFY(file.commit());
        QTRY_VERIFY(restore->isEnabled() && !warning->isVisible());
        QVERIFY(hint->toolTip().contains("Ctrl+Space"));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".safe.png", "PNG"));
        QTest::mouseClick(restore, Qt::LeftButton);
        QTRY_VERIFY(!restore->isVisible() && hint->toolTip().contains("Ctrl+B"));
        terminal->setFocus();
        QTest::keyClick(terminal, Qt::Key_B, Qt::ControlModifier);
        QVERIFY(desk->findChild<QLabel *>("leaderGuide")->isVisible());
        QTest::keyClick(terminal, Qt::Key_Escape);
        QTest::mouseClick(desk->findChild<QPushButton *>("profileSettings"), Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *safe = dialog->findChild<QCheckBox *>("safeKeys");
        dialog->findChild<QTabWidget *>()->setCurrentIndex(2);
        QTRY_VERIFY(safe && safe->isVisible() && safe->isEnabled());
        QVERIFY(!safe->isChecked());
        safe->setFocus();
        QTest::keyClick(safe, Qt::Key_Space);
        QVERIFY(restore->isVisible() && hint->toolTip().contains("Ctrl+Space"));
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        terminal->setFocus();
        QTest::keyClick(terminal, Qt::Key_B, Qt::ControlModifier);
        QTest::keyClicks(terminal, "!");
        QTRY_VERIFY(terminal->toPlainText().contains("020221"));
        QFile saved(file.fileName());
        QVERIFY(saved.open(QIODevice::ReadOnly));
        QCOMPARE(saved.readAll(), profile);
    }

    void profileReload()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes.last()));
        auto *terminal = desk->findChild<QWidget *>(panes.last())->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(terminal && terminal->testAttribute(Qt::WA_InputMethodEnabled));
        auto *hint = desk->findChild<QLabel *>("keyboardHelp");
        auto *warning = desk->findChild<QLabel *>("workspaceProfileWarning");
        auto *tab = desk->findChild<QWidget *>("tabs")->findChild<QPushButton *>();
        QTRY_VERIFY(hint->toolTip().contains("Ctrl+Space"));
        terminal->setFocus();
        QTest::keyClicks(terminal, "left");
        QTRY_VERIFY(terminal->toPlainText().contains("left"));
        auto save = [](const QString &path, const QByteArray &content) {
            QSaveFile file(path);
            QVERIFY(file.open(QIODevice::WriteOnly));
            QCOMPARE(file.write(content), content.size());
            QVERIFY(file.commit());
        };
        const auto dir = qEnvironmentVariable("XDG_CONFIG_HOME") + "/gentrix";
        const auto path = dir + "/gentrix.toml";
        const QByteArray custom = "schema=1\n[navigation]\ntabs='detailed_maps'\n[bindings]\n'ctrl+b'='leader'\n";
        const QByteArray defaults = "schema=1\n";
        QVERIFY(!QFile::exists(dir));
        QVERIFY(QDir().mkpath(dir));
        save(path, custom);
        QTRY_COMPARE(tab->iconSize(), QSize(64, 36));
        QVERIFY(hint->toolTip().contains("Ctrl+B") && terminal->hasFocus());
        save(path, "schema=1\nsecret='not-a-diagnostic'\n");
        QTRY_VERIFY(warning->isVisible() && warning->text().contains("line 2"));
        QVERIFY(!warning->text().contains("not-a-diagnostic"));
        QCOMPARE(tab->iconSize(), QSize(64, 36));
        QVERIFY(hint->toolTip().contains("Ctrl+B"));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".reload.png", "PNG"));

        QInputMethodEvent preedit("かな", {});
        QApplication::sendEvent(terminal, &preedit);
        save(path, defaults);
        QTest::qWait(350); // cross the debounce while input belongs to the IME
        QVERIFY(warning->isVisible() && hint->toolTip().contains("Ctrl+B"));
        QInputMethodEvent commit;
        commit.setCommitString("日");
        QApplication::sendEvent(terminal, &commit);
        QTRY_VERIFY(hint->toolTip().contains("Ctrl+Space"));
        QCOMPARE(tab->iconSize(), QSize(36, 24));
        QVERIFY(!warning->isVisible());
        QTRY_VERIFY(terminal->toPlainText().contains("left日"));

        const auto target = QDir::current().absoluteFilePath("managed.toml");
        save(target, custom);
        QTest::mouseClick(desk->findChild<QPushButton *>("profileSettings"), Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *draft = dialog->findChild<QPlainTextEdit *>("profileSource");
        QTRY_VERIFY(draft && draft->toPlainText() == defaults);
        draft->setPlainText("schema=1\n# private draft");
        QVERIFY(QFile::remove(path));
        QVERIFY(QFile::link(target, path));
        QTest::qWait(350);
        QVERIFY(hint->toolTip().contains("Ctrl+Space"));
        QCOMPARE(draft->toPlainText(), "schema=1\n# private draft");
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(hint->toolTip().contains("Ctrl+B"));
        save(target, defaults);
        QTRY_VERIFY(hint->toolTip().contains("Ctrl+Space"));
        QFile direct(target);
        QVERIFY(direct.open(QIODevice::WriteOnly | QIODevice::Truncate));
        QCOMPARE(direct.write(custom), custom.size());
        direct.close();
        QTRY_VERIFY(hint->toolTip().contains("Ctrl+B"));
        QVERIFY(QFile::remove(target));
        QTRY_VERIFY(warning->isVisible() && warning->text().contains("cannot resolve"));
        QVERIFY(QFile::exists(dir) && QFileInfo(path).isSymbolicLink());
        save(target, defaults);
        QTRY_VERIFY(!warning->isVisible() && hint->toolTip().contains("Ctrl+Space"));
        save(target, custom);
        QTRY_VERIFY(hint->toolTip().contains("Ctrl+B"));
        QVERIFY(QFile::remove(path));
        QTRY_VERIFY(warning->isVisible() && warning->text().contains("removed"));
        QVERIFY(hint->toolTip().contains("Ctrl+B"));
        save(path, defaults);
        QTRY_VERIFY(!warning->isVisible() && hint->toolTip().contains("Ctrl+Space"));
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        terminal->setFocus();
        QTest::keyClicks(terminal, "right");
        QTRY_VERIFY(terminal->toPlainText().contains("left日right"));
    }

    void cursorMotion()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        const bool reduced = qEnvironmentVariableIntValue("GENTRIX_REDUCE_MOTION");
        auto desk = makeDesk({}, false);
        desk->resize(1320, 640);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *terminal = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        auto *scene = desk->findChild<DeskScene *>("deskScene");
        auto *echo = terminal->findChild<QAbstractAnimation *>("caretEcho");
        auto *shadow = terminal->findChild<QAbstractAnimation *>("pointerShadow");
        QVERIFY(scene && echo && shadow);
        QTRY_VERIFY(terminal->hasFocus() && terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(terminal->toPlainText().contains("ready"));
        for (auto *effect : {echo, shadow})
            connect(effect, &QAbstractAnimation::stateChanged, effect, [effect](auto state) {
                if (state == QAbstractAnimation::Running)
                    effect->pause();
            });
        const auto stopped = QAbstractAnimation::Stopped;
        const auto paused = QAbstractAnimation::Paused;
        auto *surface = terminal->viewport();
        const auto move = [surface, &desk](int x) {
            QTest::mouseMove(desk->windowHandle(), surface->mapTo(desk.get(), QPoint(x, 92)));
        };
        QCOMPARE(echo->state(), stopped);
        QTest::keyClicks(terminal, "a");
        QTRY_VERIFY(terminal->toPlainText().contains("ready>a"));
        QCOMPARE(echo->state(), reduced ? stopped : paused);
        move(40);
        move(105);
        QCOMPARE(shadow->state(), reduced ? stopped : paused);
        if (!reduced) {
            QCOMPARE(echo->duration(), 245);
            echo->setCurrentTime(60);
            shadow->setCurrentTime(40);
            const auto marked = surface->grab().toImage();
            if (!capture.isEmpty())
                QVERIFY(desk->grab().save(capture + ".cursor.png", "PNG"));
            scene->configure({{"background", "Off"}, {"caret_echo", false}});
            QCOMPARE(echo->state(), stopped);
            QCOMPARE(shadow->state(), stopped);
            const auto clear = surface->grab().toImage();
            QVERIFY(marked != clear);
            const auto row = terminal->cursorRect();
            QCOMPARE(marked.copy(0, row.top(), row.left(), row.height()), clear.copy(0, row.top(), row.left(), row.height()));
            const QRect mark(row.x() - 12, row.bottom() + 1, 28, 3);
            QVERIFY(marked.copy(mark) != clear.copy(mark));
        }
        scene->configure({{"background", "Off"}, {"caret_echo", false}});
        QTest::keyClicks(terminal, "b");
        QTRY_VERIFY(terminal->toPlainText().contains("ready>ab"));
        QCOMPARE(echo->state(), stopped);
        move(70);
        move(155);
        QCOMPARE(shadow->state(), reduced ? stopped : paused);
        QInputMethodEvent composition("preedit", {});
        QApplication::sendEvent(terminal, &composition);
        QCOMPARE(shadow->state(), stopped);
        move(120);
        move(180);
        QCOMPARE(shadow->state(), stopped);
        QInputMethodEvent cancel;
        QApplication::sendEvent(terminal, &cancel);
        scene->configure({{"background", "Off"}, {"pointer_shadow", false}});
        QTest::keyClicks(terminal, "c");
        QTRY_VERIFY(terminal->toPlainText().contains("ready>abc"));
        QCOMPARE(echo->state(), reduced ? stopped : paused);
        move(130);
        move(200);
        QCOMPARE(shadow->state(), stopped);
        QTest::mousePress(surface, Qt::LeftButton, {}, QPoint(11, 8));
        QCOMPARE(echo->state(), stopped);
        QTest::mouseRelease(surface, Qt::LeftButton, {}, QPoint(11, 8));
        scene->configure({{"background", "Off"}});
        QTest::keyClick(terminal, Qt::Key_Return);
        QTRY_VERIFY(terminal->toPlainText().contains("hidden>"));
        QCOMPARE(echo->state(), stopped);
        move(42);
        move(148);
        QCOMPARE(shadow->state(), stopped);
        QTest::keyClicks(terminal, "private");
        QTest::keyClick(terminal, Qt::Key_Return);
        QTRY_VERIFY(terminal->toPlainText().contains("restored>"));
        QVERIFY(!terminal->toPlainText().contains("private"));
        QCOMPARE(echo->state(), stopped);
        QTest::keyClicks(terminal, "d");
        QTRY_VERIFY(terminal->toPlainText().contains("restored>d"));
        QCOMPARE(echo->state(), reduced ? stopped : paused);
        desk->findChild<QPushButton *>("parkTab")->setFocus();
        QCOMPARE(echo->state(), stopped);
        terminal->setFocus();
        move(145);
        move(200);
        QCOMPARE(shadow->state(), reduced ? stopped : paused);
        desk->resize(1310, 620);
        QCOMPARE(shadow->state(), stopped);
        scene->configure({{"background", "Off"}, {"motion", "Subtle"}});
        QTest::keyClicks(terminal, "e");
        QTRY_VERIFY(terminal->toPlainText().contains("restored>de"));
        move(88);
        move(130);
        QCOMPARE(echo->state(), stopped);
        QCOMPARE(shadow->state(), stopped);
    }

    void importSettings()
    {
        const auto contents = [] {
            QFile file(QDir::homePath() + "/.config/gentrix/gentrix.toml");
            return file.open(QIODevice::ReadOnly) ? file.readAll() : QByteArray();
        };
        const auto initial = contents();
        QVERIFY(initial.contains("# local look"));
        auto desk = makeDesk({}, false);
        desk->resize(1300, 760);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *terminal = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled) && terminal->toPlainText().contains("ready>"));
        terminal->setFocus();
        QTest::keyClicks(terminal, "before");
        QTRY_VERIFY(terminal->toPlainText().contains("ready>before"));
        QTest::keyClick(terminal, Qt::Key_Comma, Qt::ControlModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *settings = QApplication::activeModalWidget();
        auto *draft = settings->findChild<QPlainTextEdit *>("profileSource");
        auto *apply = settings->findChild<QPushButton *>("profileApply");
        auto *start = settings->findChild<QPushButton *>("profileImportSettings");
        QTRY_VERIFY(start->isEnabled() && draft->toPlainText().contains("Source"));
        const auto mine = draft->toPlainText().replace("Source", "Iris").replace("31", "73") + "# unsaved\n";
        draft->setPlainText(mine);

        QWidget *dialog = nullptr;
        QPlainTextEdit *input = nullptr;
        QTreeWidget *groups = nullptr;
        QPushButton *preview = nullptr, *stage = nullptr;
        QLabel *ignored = nullptr, *status = nullptr;
        const auto open = [&] {
            start->click();
            dialog = QApplication::activeModalWidget();
            QVERIFY(dialog && dialog->objectName() == "settingsImport");
            input = dialog->findChild<QPlainTextEdit *>("importSource");
            groups = dialog->findChild<QTreeWidget *>("importGroups");
            preview = dialog->findChild<QPushButton *>("importPreview");
            stage = dialog->findChild<QPushButton *>("stageImport");
            ignored = dialog->findChild<QLabel *>("importIgnored");
            status = dialog->findChild<QLabel *>("importStatus");
            QVERIFY(!stage->isEnabled() && groups->topLevelItemCount() == 0);
        };
        const auto paste = [&](const QString &text) {
            QApplication::clipboard()->setText(text);
            input->setFocus();
            QTest::keyClick(input, Qt::Key_A, Qt::ControlModifier);
            QTest::keyClick(input, Qt::Key_V, Qt::ControlModifier);
            QVERIFY(!stage->isEnabled() && groups->topLevelItemCount() == 0 && ignored->text().isEmpty());
        };
        const auto toggle = [&](const QString &group) {
            auto rows = groups->findItems(group, Qt::MatchExactly);
            QCOMPARE(rows.size(), 1);
            groups->setCurrentItem(rows.first());
            groups->setFocus();
            QTest::keyClick(groups, Qt::Key_Space);
            QCOMPARE(rows.first()->checkState(0), Qt::Checked);
            QVERIFY(stage->isEnabled());
        };
        open();
        dialog->findChild<QPushButton *>("importOpen")->click();
        QTRY_VERIFY(qobject_cast<QFileDialog *>(QApplication::activeModalWidget()));
        auto *picker = qobject_cast<QFileDialog *>(QApplication::activeModalWidget());
        picker->selectFile(QDir::current().absoluteFilePath("incoming.toml"));
        static_cast<QDialog *>(picker)->accept();
        QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
        const auto incoming = input->toPlainText();
        preview->click();
        QTRY_COMPARE(groups->topLevelItemCount(), 6);
        QVERIFY(!stage->isEnabled() && !apply->isEnabled());
        for (const auto *name : {"Appearance", "New spaces", "Startup tool", "Terminal default", "New Bay defaults", "Navigation"}) {
            const auto rows = groups->findItems(name, Qt::MatchExactly);
            QCOMPARE(rows.size(), 1);
            QCOMPARE(rows.first()->checkState(0), Qt::Unchecked);
        }
        const auto change = [&](const QString &key, const QString &before, const QString &after) {
            const auto rows = groups->findItems(key, Qt::MatchExactly | Qt::MatchRecursive);
            QCOMPARE(rows.size(), 1);
            QCOMPARE(rows.first()->text(1), before);
            QCOMPARE(rows.first()->text(2), after);
        };
        change("appearance.theme", "\"Iris\"", "\"Tide\"");
        change("appearance.background", "\"Off\"", "\"Matrix\"");
        change("workspace.auto_start", "false", "true");
        change("navigation.tabs", "\"mini_maps\"", "\"detailed_maps\"");
        QVERIFY(ignored->text().contains("bindings") && ignored->text().contains("list_keys"));
        toggle("Appearance");
        toggle("Navigation");
        QTest::keyClick(groups, Qt::Key_Return);
        stage->setFocus();
        QTest::keyClick(stage, Qt::Key_Return);
        QVERIFY(stage->isEnabled() && QApplication::activeModalWidget() == dialog);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".import-settings.png", "PNG"));
        QTest::keyClick(stage, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), settings);
        QCOMPARE(draft->toPlainText(), mine);
        QCOMPARE(contents(), initial);

        open();
        paste(incoming);
        preview->click();
        // A late valid preview must not authorize this now-invalid text.
        input->setPlainText("schema=1\nappearance.theme='Tide'\nnavigation.tabs='compact'\n");
        QTRY_VERIFY(preview->isEnabled());
        QCOMPARE(groups->topLevelItemCount(), 0);
        preview->click();
        QTRY_VERIFY(preview->isEnabled() && status->text().contains("Cannot import"));
        QVERIFY(!stage->isEnabled() && groups->topLevelItemCount() == 0);
        paste(incoming);
        preview->click();
        QTRY_COMPARE(groups->topLevelItemCount(), 6);
        toggle("Startup tool");
        paste(QString(131073, QChar(0x00e9)));
        QVERIFY(status->text().contains("256 KiB"));
        preview->click();
        QTRY_COMPARE(groups->topLevelItemCount(), 6);
        toggle("Terminal default");
        paste("schema=1\nnavigation.tabs='detailed_maps'\n");
        preview->click();
        QTRY_COMPARE(groups->topLevelItemCount(), 1);
        QVERIFY(!stage->isEnabled());
        toggle("Navigation");
        stage->click();
        input->setPlainText(incoming);
        QTRY_VERIFY(preview->isEnabled());
        QCOMPARE(QApplication::activeModalWidget(), dialog);
        QCOMPARE(draft->toPlainText(), mine);
        QVERIFY(!stage->isEnabled() && !apply->isEnabled());
        preview->click();
        QTRY_COMPARE(groups->topLevelItemCount(), 6);
        toggle("Appearance");
        toggle("Navigation");
        QTest::keyClick(stage, Qt::Key_Space);
        QTRY_VERIFY(QApplication::activeModalWidget() == settings && apply->isEnabled());
        const auto staged = draft->toPlainText();
        QVERIFY(staged.contains("Tide") && staged.contains("Matrix") && staged.contains("detailed_maps"));
        QVERIFY(staged.contains("park_seconds=73") && staged.contains("# unsaved"));
        QVERIFY(!staged.contains("Browser") && !staged.contains("alt+k") && !staged.contains("search_next"));
        auto *changes = settings->findChild<QTreeWidget *>("profileChanges");
        QVERIFY(changes->isVisible());
        QCOMPARE(changes->findItems("navigation.park_seconds", Qt::MatchExactly).size(), 1);
        QCOMPARE(contents(), initial);
        apply->click();
        QTRY_VERIFY(start->isEnabled() && !apply->isEnabled());
        QCOMPARE(contents(), QString(staged).replace("\n", "\r\n").toUtf8());
        QTest::keyClick(settings, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(terminal->hasFocus());
        QTest::keyClicks(terminal, "after");
        QTRY_VERIFY(terminal->toPlainText().contains("ready>beforeafter"));
    }

    void customize()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        const auto contents = [] {
            QFile file(QDir::homePath() + "/.config/gentrix/gentrix.toml");
            return file.open(QIODevice::ReadOnly) ? file.readAll() : QByteArray();
        };
        const auto initial = contents();
        auto desk = makeDesk({}, false);
        desk->resize(1300, 760);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *terminal = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        terminal->setFocus();
        QTest::keyClicks(terminal, "first");
        QTRY_VERIFY(terminal->toPlainText().contains("first"));
        QTest::keyClick(terminal, Qt::Key_Comma, Qt::ControlModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *settings = QApplication::activeModalWidget();
        auto *customize = settings->findChild<QPushButton *>("customizeAppearance");
        auto *draft = settings->findChild<QPlainTextEdit *>("profileSource");
        auto *apply = settings->findChild<QPushButton *>("profileApply");
        QTRY_VERIFY(customize->isEnabled());
        draft->appendPlainText("# unsaved outside the editor");
        const auto originalDraft = draft->toPlainText();
        QWidget *dialog = nullptr;
        QPushButton *stage = nullptr;
        QComboBox *filter = nullptr;
        QListWidget *tiles = nullptr;
        DeskScene *scene = nullptr;
        QLabel *sample = nullptr;
        const auto open = [&] {
            customize->click();
            QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget() != settings);
            dialog = QApplication::activeModalWidget();
            QCOMPARE(dialog->objectName(), "appearanceEditor");
            filter = dialog->findChild<QComboBox *>("galleryFilter");
            tiles = dialog->findChild<QListWidget *>("themeTiles");
            scene = dialog->findChild<DeskScene *>("sampleScene");
            stage = dialog->findChild<QPushButton *>("stageAppearance");
            sample = dialog->findChild<QLabel *>("sampleHeading");
            QVERIFY(filter && tiles && stage && scene && sample);
            QTRY_VERIFY(tiles->isEnabled());
            QVERIFY(!stage->isEnabled());
        };
        const auto select = [&](const QString &name) {
            for (int i = 0; i < tiles->count(); ++i) {
                auto *tile = tiles->item(i);
                if (tile->data(Qt::UserRole).toString() == name && !tile->isHidden()) {
                    tiles->scrollToItem(tile);
                    tiles->setFocus();
                    tiles->setCurrentItem(tile);
                    return;
                }
            }
            QFAIL("No matching theme tile");
        };
        open();
        QCOMPARE(tiles->count(), 35);
        QVERIFY(QTest::qWaitForWindowActive(dialog));
        auto *tile = tiles->item(1);
        QCOMPARE(tile->data(Qt::UserRole).toString(), "Iris");
        tiles->scrollToItem(tile);
        QTRY_VERIFY(tiles->viewport()->rect().contains(tiles->visualItemRect(tile).center()));
        const auto iris = tiles->visualItemRect(tile).center();
        QCOMPARE(tiles->itemAt(iris), tile);
        const auto hit = tiles->viewport()->mapTo(dialog, iris);
        QCOMPARE(dialog->childAt(hit), tiles->viewport());
        QVERIFY(tiles->viewport()->hasMouseTracking());
        // The widget overload warps the system cursor for buttonless moves;
        // the offscreen platform needs delivery to the actual modal window.
        QTest::mouseMove(dialog->windowHandle(), hit);
        QTRY_COMPARE(scene->palette().base().color(), QColor("#0c0c16"));
        QCOMPARE(contents(), initial);
        QTest::mouseMove(dialog->windowHandle(), filter->mapTo(dialog, filter->rect().center()));
        QTRY_COMPARE(scene->palette().base().color(), QColor("#0b0b0b"));
        const auto visible = [&] {
            int count = 0;
            for (int i = 0; i < tiles->count(); ++i)
                count += !tiles->item(i)->isHidden();
            return count;
        };
        filter->setCurrentText("Vim");
        QCOMPARE(visible(), 11);
        select("TokyoNight");
        filter->setCurrentText("Light");
        QVERIFY(visible() > 1 && visible() < 20);
        select("Delft");
        QTRY_COMPARE(scene->palette().base().color(), QColor("#e8edf5"));
        QCOMPARE(desk->palette().base().color(), QColor("#0b0b0b"));
        QVERIFY(!stage->isEnabled());
        QTest::keyClick(tiles, Qt::Key_Escape);
        QTRY_COMPARE(scene->palette().base().color(), QColor("#0b0b0b"));
        QCOMPARE(QApplication::activeModalWidget(), dialog);
        filter->setCurrentText("Dark");
        select("Nord");
        QTest::keyClick(tiles, Qt::Key_Return);
        QTRY_VERIFY(stage->isEnabled());
        dialog->findChild<QToolButton *>("scene_Aurora")->click();
        dialog->findChild<QSpinBox *>("speedPercent")->setValue(150);
        dialog->findChild<QPushButton *>("cancelAppearance")->click();
        QTRY_COMPARE(QApplication::activeModalWidget(), settings);
        QCOMPARE(contents(), initial);
        QCOMPARE(draft->toPlainText(), originalDraft);
        open();
        dialog->findChild<QToolButton *>("scene_Ripples")->click();
        draft->appendPlainText("# newer edit");
        stage->click();
        QTRY_COMPARE(QApplication::activeModalWidget(), settings);
        QTRY_VERIFY(settings->findChild<QLabel *>("profileStatus")->text().contains("Draft changed"));
        QVERIFY(draft->toPlainText().endsWith("# newer edit"));
        QVERIFY(!apply->isEnabled());
        open();
        auto *motion = dialog->findChild<QComboBox *>("motionChoice");
        auto *shadow = dialog->findChild<QCheckBox *>("pointer_shadow");
        auto *echo = dialog->findChild<QCheckBox *>("caret_echo");
        auto *example = dialog->findChild<QWidget *>("appearanceSample");
        auto *glow = example->findChild<QAbstractAnimation *>("pointerShadow");
        auto *trace = example->findChild<QAbstractAnimation *>("caretEcho");
        QVERIFY(shadow && echo && glow && trace && shadow->isChecked() && echo->isChecked());
        auto *kind = dialog->findChild<QComboBox *>("motionExample");
        auto *transition = example->findChild<QVariantAnimation *>("sampleTransition");
        auto *replay = dialog->findChild<QPushButton *>("sampleReplay");
        auto *still = dialog->findChild<QPushButton *>("sampleStill");
        QVERIFY(kind && transition && replay && still);
        connect(transition, &QAbstractAnimation::stateChanged, transition, [transition](auto state) {
            if (state == QAbstractAnimation::Running) transition->pause();
        });
        for (const auto &name : {"Enter space", "Park tab", "Recover tab", "End tab"}) {
            kind->setCurrentText(name);
            QCOMPARE(transition->state(), QAbstractAnimation::Paused);
            QCOMPARE(transition->startValue().toDouble(), name == QString("Recover tab") ? 1. : 0.);
            transition->setCurrentTime(transition->duration() / 2);
            const auto halfway = example->grab().toImage();
            if (!capture.isEmpty() && name == QString("Park tab"))
                QVERIFY(dialog->grab().save(capture + ".park-preview.png", "PNG"));
            still->click();
            QCOMPARE(transition->state(), QAbstractAnimation::Stopped);
            QVERIFY(!stage->isEnabled() && !scene->running());
            example->setFocus();
            QTest::keyClick(example, Qt::Key_Left);
            const auto before = example->grab().toImage();
            QTest::keyClick(example, Qt::Key_Right);
            const auto after = example->grab().toImage();
            QVERIFY(before != after && halfway != after && halfway != before);
            QCOMPARE(transition->state(), QAbstractAnimation::Stopped);
            replay->click();
            QCOMPARE(transition->state(), QAbstractAnimation::Paused);
            QVERIFY(!stage->isEnabled());
        }
        motion->setCurrentText("Subtle");
        QCOMPARE(transition->state(), QAbstractAnimation::Stopped);
        replay->click();
        QCOMPARE(transition->duration(), 95);
        motion->setCurrentText("Still");
        replay->click();
        QCOMPARE(transition->state(), QAbstractAnimation::Stopped);
        motion->setCurrentText("Expressive");
        kind->setCurrentText("Cursor");
        QVERIFY(!stage->isEnabled());
        example->setFocus();
        QTest::keyClick(example, Qt::Key_Right);
        QCOMPARE(glow->state(), QAbstractAnimation::Running);
        QCOMPARE(trace->state(), QAbstractAnimation::Running);
        dialog->findChild<QPushButton *>("sampleStill")->click();
        QCOMPARE(motion->currentText(), "Expressive");
        QCOMPARE(scene->effectiveMotion(), "Still");
        QCOMPARE(glow->state(), QAbstractAnimation::Stopped);
        QCOMPARE(trace->state(), QAbstractAnimation::Stopped);
        QVERIFY(!stage->isEnabled());
        QTest::keyClick(example, Qt::Key_Left);
        QCOMPARE(trace->state(), QAbstractAnimation::Stopped);
        shadow->click();
        dialog->findChild<QPushButton *>("sampleReplay")->click();
        QCOMPARE(glow->state(), QAbstractAnimation::Stopped);
        QCOMPARE(trace->state(), QAbstractAnimation::Running);
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".cursor-preview.png", "PNG"));
        auto *speed = dialog->findChild<QSpinBox *>("speedPercent");
        auto *intensity = dialog->findChild<QSlider *>("intensitySlider");
        motion->setCurrentText("Still");
        QVERIFY(!shadow->isEnabled() && !echo->isEnabled() && !shadow->isChecked() && echo->isChecked());
        intensity->setValue(154);
        speed->setValue(72);
        dialog->findChild<QToolButton *>("scene_Contours")->click();
        const auto frozen = scene->phase();
        select("Delft");
        const auto position = tiles->visualItemRect(tiles->currentItem()).center();
        QTest::mouseClick(tiles->viewport(), Qt::LeftButton, Qt::NoModifier, position);
        QTRY_COMPARE(scene->palette().base().color(), QColor("#e8edf5"));
        QCOMPARE(scene->phase(), frozen);
        QVERIFY(!scene->running());
        QCOMPARE(speed->value(), 72);
        QCOMPARE(intensity->value(), 154);
        QVERIFY(dialog->findChild<QToolButton *>("scene_Contours")->isChecked());
        auto *accent = dialog->findChild<QLineEdit *>("swatch_accent");
        auto *secondary = dialog->findChild<QLineEdit *>("swatch_secondary");
        accent->setFocus();
        accent->selectAll();
        QTest::keyClicks(accent, "344aae");
        QCOMPARE(dialog->findChild<QLineEdit *>("swatch_panel")->text(), "#fafbff");
        QVERIFY(sample->text().contains("Custom"));
        secondary->setFocus();
        secondary->selectAll();
        QTest::keyClicks(secondary, "#ff");
        QVERIFY(!stage->isEnabled());
        QVERIFY(dialog->findChild<QLabel *>("appearanceStatus")->text().contains("Incomplete"));
        QCOMPARE(contents(), initial);
        const auto beforePractice = draft->toPlainText();
        auto *practice = dialog->findChild<QPushButton *>("appearanceGuide");
        QVERIFY(practice && practice->isEnabled());
        const auto wide = dialog->size();
        dialog->resize(480, 385);
        for (int pass = 0; pass < 2; ++pass) {
            auto *cancel = dialog->findChild<QPushButton *>("cancelAppearance");
            cancel->setFocus();
            QTest::keyClick(cancel, Qt::Key_Backtab, Qt::ShiftModifier);
            QTRY_VERIFY(practice->hasFocus() && practice->visibleRegion().contains(practice->rect().center()));
            QTest::keyClick(practice, Qt::Key_Space);
            QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "guidedSetup");
            auto *tour = QApplication::activeModalWidget();
            QCOMPARE(tour->parentWidget(), dialog);
            auto *next = tour->findChild<QPushButton *>("guideNext");
            QTRY_VERIFY(next->isEnabled() && next->hasFocus());
            if (!pass) {
                QVERIFY(next->accessibleDescription().contains("Ctrl+G"));
                QTest::keyClick(next, Qt::Key_Return);
                QTRY_VERIFY(next->isEnabled() && next->accessibleDescription().contains("Two panes"));
            } else {
                QVERIFY(tour->findChild<QLabel *>("guideProgress")->text().contains("Resumed"));
                QVERIFY(next->accessibleDescription().contains("Two panes"));
            }
            QTest::keyClick(tour, Qt::Key_Escape);
            QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
            dialog->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(dialog));
            QTRY_VERIFY(practice->hasFocus());
            QCOMPARE(secondary->text(), "#ff");
            QVERIFY(!stage->isEnabled() && sample->text().contains("Custom"));
            QCOMPARE(draft->toPlainText(), beforePractice);
            QCOMPARE(terminal->palette().base().color(), QColor("#0b0b0b"));
            QCOMPARE(contents(), initial);
        }
        if (!capture.isEmpty()) QVERIFY(dialog->grab().save(capture + ".customize-guide.png", "PNG"));
        dialog->resize(wide);
        secondary->setFocus();
        secondary->selectAll();
        QTest::keyClicks(secondary, "#fafbff");
        auto *details = dialog->findChild<QLabel *>("contrastDetails");
        QVERIFY(details->text().contains("adjusted"));
        auto *fallback = desk->findChild<QLabel *>("typeFallback");
        QVERIFY(fallback->isVisible());
        QCOMPARE(terminal->font().pixelSize(), 14);
        for (int pass = 0; pass < 2; ++pass) {
            dialog->findChild<QPushButton *>("previewType")->click();
            QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget() != dialog);
            auto *type = QApplication::activeModalWidget();
            auto *sampleText = type->findChild<QPlainTextEdit *>("typeSample");
            auto *font = type->findChild<QComboBox *>("typeFamily");
            auto *pixels = type->findChild<QSpinBox *>("typeSize");
            auto *warning = type->findChild<QLabel *>("typeWarning");
            auto *metrics = type->findChild<QLabel *>("typeMetrics");
            QCOMPARE(font->currentText(), QString("My Mono"));
            QCOMPARE(pixels->value(), 14);
            QVERIFY(warning->text().contains("unavailable"));
            if (!pass) {
                pixels->setValue(1);
                QCOMPARE(sampleText->font().pixelSize(), 8);
                QVERIFY(warning->text().contains("8 px"));
                pixels->setValue(256);
                QCOMPARE(sampleText->font().pixelSize(), 64);
                type->findChild<QPushButton *>("typeReset")->click();
                QCOMPARE(font->currentText(), QString("bundled-mono-1"));
                pixels->setValue(28);
                QVERIFY2(metrics->text().contains("Commit"), qPrintable(metrics->text() + warning->text()));
                QVERIFY(warning->isHidden());
                sampleText->setFocus();
                QInputMethodEvent preedit("n", {});
                QApplication::sendEvent(sampleText, &preedit);
                QInputMethodEvent commit;
                commit.setCommitString("山道é");
                QApplication::sendEvent(sampleText, &commit);
                QVERIFY(sampleText->toPlainText().endsWith("山道é"));
                QCOMPARE(sampleText->font().pixelSize(), 28);
                QCOMPARE(sampleText->palette().base().color(), QColor("#e8edf5"));
                QCOMPARE(terminal->palette().base().color(), QColor("#0b0b0b"));
                QVERIFY(!terminal->toPlainText().contains("山道"));
                if (!capture.isEmpty())
                    QVERIFY(type->grab().save(capture + ".type.png", "PNG"));
                QTest::keyClick(type, Qt::Key_Escape);
            } else {
                pixels->setValue(22);
                type->findChild<QPushButton *>("typeChoose")->click();
            }
            QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
            QCOMPARE(terminal->font().pixelSize(), 14);
        }
        QTRY_VERIFY(details->height() >= details->heightForWidth(details->width()));
        QVERIFY(stage->isEnabled());
        QCOMPARE(terminal->palette().base().color(), QColor("#0b0b0b"));
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".customize.png", "PNG"));
        stage->click();
        QTRY_COMPARE(QApplication::activeModalWidget(), settings);
        QTRY_VERIFY(apply->isEnabled());
        QCOMPARE(contents(), initial);
        QVERIFY(draft->toPlainText().contains("# newer edit"));
        QCOMPARE(terminal->palette().base().color(), QColor("#0b0b0b"));
        apply->click();
        QTRY_COMPARE(terminal->palette().base().color(), QColor("#e8edf5"));
        QVERIFY(contents().contains("theme") && !contents().contains("background"));
        QCOMPARE(terminal->font().pixelSize(), 22);
        QVERIFY(fallback->isVisible());
        QTest::keyClick(settings, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(terminal->hasFocus());
        QTest::keyClicks(terminal, "last");
        QTRY_VERIFY(terminal->toPlainText().contains("firstlast"));
    }

    void appearance()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        const auto path = QDir::homePath() + "/.config/gentrix/gentrix.toml";
        const auto save = [&path](const QByteArray &source) {
            QSaveFile file(path);
            QVERIFY(file.open(QIODevice::WriteOnly));
            QCOMPARE(file.write(source), source.size());
            QVERIFY(file.commit());
        };
        const QByteArray header("schema=1\n[appearance]\n");
        auto desk = makeDesk({}, false);
        desk->resize(1280, 800);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *terminal = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        auto *scene = desk->findChild<DeskScene *>();
        auto *warning = desk->findChild<QLabel *>("workspaceProfileWarning");
        auto *adjusted = desk->findChild<QLabel *>("appearanceWarning");
        QVERIFY(scene && warning && adjusted);
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled) && terminal->toPlainText().contains("REVERSE"));
        QCOMPARE(terminal->palette().base().color(), QColor("#0c0c16"));
        QCOMPARE(scene->effectiveMotion(), "Still");
        QVERIFY(!scene->running());
        terminal->setFocus();
        QTest::keyClicks(terminal, "before");
        QTRY_VERIFY(terminal->toPlainText().contains("before"));
        auto cursor = terminal->textCursor();
        cursor.setPosition(0);
        cursor.setPosition(3, QTextCursor::KeepAnchor);
        terminal->setTextCursor(cursor);
        QCOMPARE(cursor.selectedText(), "RGB");
        const auto cut = terminal->toPlainText();
        const auto tab = desk->findChild<QWidget *>("tabs")->findChild<QPushButton *>();
        const auto original = tab->icon().pixmap(36, 24).toImage();
        const auto light = header + "theme=\"Delft\"\nbackground=\"Contours\"\nmotion=\"Still\"\nsize=28\n";
        save(light);
        QTRY_COMPARE(desk->palette().window().color(), QColor("#fafbff"));
        QCOMPARE(terminal->palette().base().color(), QColor("#e8edf5"));
        QVERIFY(original != tab->icon().pixmap(36, 24).toImage());
        QCOMPARE(paintAt(terminal, 0, 0).foreground().color(), QColor("#0c0c16"));
        QCOMPARE(paintAt(terminal, 0, 0).background().color(), QColor("#e8edf5"));
        QCOMPARE(paintAt(terminal, 0, 4).background().color(), terminal->palette().text().color());
        QCOMPARE(paintAt(terminal, 0, 4).foreground().color(), QColor("#e8edf5"));
        QVERIFY(terminal->hasFocus());
        QCOMPARE(terminal->textCursor().selectedText(), "RGB");
        QCOMPARE(terminal->toPlainText(), cut);
        QCOMPARE(terminal->font().pixelSize(), 28);
        QCOMPARE(terminal->document()->defaultFont().pixelSize(), 28);
        QVERIFY(!desk->findChild<QLabel *>("typeFallback")->isVisible());
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".light.png", "PNG"));
        save(light + "speed=201\n");
        QTRY_VERIFY(warning->isVisible());
        QCOMPARE(terminal->font().pixelSize(), 28);
        QCOMPARE(terminal->textCursor().selectedText(), "RGB");
        QCOMPARE(terminal->palette().base().color(), QColor("#e8edf5"));
        QVERIFY(!scene->running());
        QTest::keyClick(terminal, Qt::Key_Escape);
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClick(terminal, Qt::Key_Comma, Qt::ControlModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *settings = QApplication::activeModalWidget();
        auto *source = settings->findChild<QPlainTextEdit *>("profileSource");
        QCOMPARE(source->palette().base().color(), QColor("#e8edf5"));
        QTest::keyClick(settings, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        const auto custom = header + "theme=\"Custom\"\nbackground=\"Off\"\n[appearance.custom]\n"
                                     "base=\"#111819\"\npanel=\"#222729\"\naccent=\"#222729\"\nsecondary=\"#222729\"\n";
        save(custom);
        QTRY_VERIFY(!warning->isVisible() && adjusted->isVisible());
        QCOMPARE(terminal->palette().base().color(), QColor("#111819"));
        QVERIFY(!scene->running());
        QTest::keyClick(terminal, Qt::Key_Comma, Qt::ControlModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        settings = QApplication::activeModalWidget();
        source = settings->findChild<QPlainTextEdit *>("profileSource");
        auto *plan = settings->findChild<QPushButton *>("profilePlan");
        auto *apply = settings->findChild<QPushButton *>("profileApply");
        QTRY_VERIFY(plan->isEnabled());
        source->setPlainText(header + "theme=\"Source\"\nbackground=\"Matrix\"\n");
        plan->click();
        QTRY_VERIFY(apply->isEnabled());
        QCOMPARE(terminal->palette().base().color(), QColor("#111819"));
        apply->click();
        QTRY_COMPARE(terminal->palette().base().color(), QColor("#0b0b0b"));
        QCOMPARE(source->palette().base().color(), QColor("#0b0b0b"));
        QVERIFY(!adjusted->isVisible());
        QTest::keyClick(settings, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(terminal->hasFocus());
        QTest::keyClicks(terminal, "after");
        QTRY_VERIFY(terminal->toPlainText().contains("beforeafter"));
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".source.png", "PNG"));
    }

    void paletteContrast()
    {
        auto luminance = [](QColor color) {
            auto channel = [](double s) { return s <= 0.04045 ? s / 12.92 : std::pow((s + 0.055) / 1.055, 2.4); };
            return 0.2126 * channel(color.redF()) + 0.7152 * channel(color.greenF()) + 0.0722 * channel(color.blueF());
        };
        const auto names = deskThemes();
        QCOMPARE(names.size(), 34);
        for (const auto &name : names + QStringList{"Custom"}) {
            const auto raw = name == "Custom"
                ? QJsonObject{{"base", "#000000"}, {"panel", "#ffffff"}, {"accent", "#000000"}, {"secondary", "#ffffff"}}
                : deskSwatches(name);
            const QJsonObject look{{"theme", name}, {"custom", raw}};
            const auto palette = deskColors(look);
            const auto check = [&](QPalette::ColorRole a, QPalette::ColorRole b, double target) {
                const auto fg = palette.color(a), bg = palette.color(b);
                const auto first = luminance(fg), second = luminance(bg);
                const auto ratio = (qMax(first, second) + 0.05) / (qMin(first, second) + 0.05);
                QVERIFY2(ratio >= target, qPrintable(name + ": " + fg.name() + " on " + bg.name() + " " + QString::number(ratio)));
            };
            if (name == "Custom")
                QVERIFY(deskContrastAdjusted(look));
            else {
                QCOMPARE(palette.base().color(), QColor(raw["base"].toString()));
                QCOMPARE(palette.window().color(), QColor(raw["panel"].toString()));
            }
            for (const auto bg : {QPalette::Base, QPalette::Window, QPalette::Button, QPalette::AlternateBase}) {
                check(QPalette::Text, bg, 4.5);
                check(QPalette::Link, bg, 4.5);
                check(QPalette::BrightText, bg, 3.0);
            }
            check(QPalette::HighlightedText, QPalette::Highlight, 4.5);
        }
    }

    void scenes()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        QWidget example;
        example.resize(540, 240);
        example.setPalette(deskColors({}));
        DeskScene scene(&example);
        scene.configure({});
        example.show();
        QVERIFY(QTest::qWaitForWindowActive(&example));
        QCOMPARE(scene.size(), example.size());
        QVERIFY(scene.testAttribute(Qt::WA_TransparentForMouseEvents));
        if (qEnvironmentVariableIntValue("GENTRIX_REDUCE_MOTION")) {
            QVERIFY(!scene.running());
            QCOMPARE(scene.effectiveMotion(), "Still");
            return;
        }
        QTRY_VERIFY(scene.running());
        const auto start = scene.phase();
        QTRY_VERIFY(scene.phase() > start);
        example.hide();
        QTRY_VERIFY(!scene.running());
        const auto held = scene.phase();
        QTest::qWait(90);
        QCOMPARE(scene.phase(), held);
        example.show();
        QTRY_VERIFY(scene.running());
        scene.configure({{"motion", "Subtle"}, {"speed", 200}, {"intensity", 10}});
        QCOMPARE(scene.effectiveMotion(), "Subtle");
        QVERIFY(scene.phase() >= held);
        QTRY_VERIFY(scene.running());
        const auto off = DeskScene::sample("Off", example.palette());
        for (const auto &name : {"Matrix", "Aurora", "Constellation", "Ripples", "Contours"})
            QVERIFY(DeskScene::sample(name, example.palette()) != off);
        QImage sheet(1080, 720, QImage::Format_RGB32);
        QPainter painter(&sheet);
        QList<QImage> distinct;
        for (const auto &name : {"Off", "Matrix", "Aurora", "Constellation", "Ripples", "Contours"}) {
            QJsonObject values{{"motion", "Still"}, {"background", name}, {"intensity", 200}};
            scene.configure(values);
            QVERIFY(!scene.running());
            const auto image = scene.grab().toImage();
            QCOMPARE(image, scene.grab().toImage());
            QVERIFY(!distinct.contains(image));
            const int index = distinct.size();
            painter.drawImage((index % 2) * 540, (index / 2) * 240, image);
            distinct.append(image);
            values.insert("intensity", 10);
            scene.configure(values);
            QCOMPARE(image == scene.grab().toImage(), index == 0);
        }
        painter.end();
        if (!capture.isEmpty())
            QVERIFY(sheet.save(capture + ".scenes.png"));
        const auto stopped = scene.phase();
        example.setPalette(deskColors({{"theme", "Clay"}}));
        QCOMPARE(scene.phase(), stopped);
        scene.configure({{"background", "Off"}, {"motion", "Expressive"}});
        QVERIFY(!scene.running());
    }

    void profileConflict()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        const auto file = QDir::homePath() + "/.config/gentrix/gentrix.toml";
        auto save = [](const QString &path, const QByteArray &bytes) {
            QSaveFile out(path);
            QVERIFY(out.open(QIODevice::WriteOnly));
            QCOMPARE(out.write(bytes), bytes.size());
            QVERIFY(out.commit());
        };
        const auto contents = [file] {
            QFile source(file);
            return source.open(QIODevice::ReadOnly) ? source.readAll() : QByteArray();
        };
        const auto initial = contents();
        auto external = QByteArray(initial).replace("20", "31").replace("mini_maps", "detailed_maps");
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *terminal = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        terminal->setFocus();
        QTest::keyClicks(terminal, "before");
        QTRY_VERIFY(terminal->toPlainText().contains("before"));
        QTest::keyClick(terminal, Qt::Key_Comma, Qt::ControlModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *profile = QApplication::activeModalWidget();
        QVERIFY(profile);
        auto *draft = profile->findChild<QPlainTextEdit *>("profileSource");
        auto *plan = profile->findChild<QPushButton *>("profilePlan");
        auto *apply = profile->findChild<QPushButton *>("profileApply");
        auto *rollback = profile->findChild<QPushButton *>("profileRollback");
        auto *status = profile->findChild<QLabel *>("profileStatus");
        QTRY_VERIFY(plan->isEnabled() && draft->toPlainText().contains("original"));
        const auto mine = draft->toPlainText().replace("original", "draft").replace("20", "25");
        draft->setPlainText(mine);
        save(file, external);
        QWidget *comparison = nullptr;
        QPushButton *stage = nullptr;
        auto compare = [&](QPushButton *trigger) {
            trigger->click();
            QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget() != profile);
            comparison = QApplication::activeModalWidget();
            QCOMPARE(comparison->objectName(), "profileConflict");
            stage = comparison->findChild<QPushButton *>("stageResolution");
            QVERIFY(stage && !apply->isEnabled());
        };
        auto choose = [&](const char *which, const QString &disk) {
            auto *next = comparison->findChild<QPushButton *>("conflictNext");
            auto *proposed = comparison->findChild<QPlainTextEdit *>("conflictDraft");
            for (int i = 0; i < 4 && !proposed->toPlainText().contains("park_seconds=25"); ++i)
                next->click();
            QVERIFY(proposed->toPlainText().contains("park_seconds=25"));
            QVERIFY(comparison->findChild<QPlainTextEdit *>("conflictDisk")->toPlainText().contains("park_seconds=" + disk));
            QVERIFY(!stage->isEnabled());
            comparison->findChild<QPushButton *>(which)->click();
            QVERIFY(stage->isEnabled());
        };
        compare(plan);
        choose("chooseDraft", "31");
        if (!capture.isEmpty())
            QVERIFY(comparison->grab().save(capture + ".profile-conflict.png", "PNG"));
        QTest::keyClick(comparison, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), profile);
        QCOMPARE(draft->toPlainText(), mine);
        QCOMPARE(contents(), external);
        compare(plan);
        choose("chooseDraft", "31");
        external.replace("31", "32");
        save(file, external);
        stage->click();
        QTRY_VERIFY(plan->isEnabled() && status->text().contains("changed again"));
        QCOMPARE(draft->toPlainText(), mine);
        QVERIFY(!apply->isEnabled());
        compare(plan);
        choose("chooseDraft", "32");
        stage->click();
        QTRY_VERIFY(apply->isEnabled());
        QVERIFY(draft->toPlainText().contains("detailed_maps") && draft->toPlainText().contains("park_seconds=25"));
        QCOMPARE(contents(), external);
        external.replace("32", "44");
        save(file, external);
        compare(apply);
        choose("chooseDisk", "44");
        stage->click();
        QTRY_VERIFY(apply->isEnabled());
        QCOMPARE(contents(), external);
        const auto merged = QByteArray(external).replace("original", "draft");
        apply->click();
        QTRY_VERIFY(rollback->isEnabled() && contents() == merged);
        rollback->click();
        QTRY_VERIFY(apply->isEnabled() && apply->text().contains("rollback"));
        const QByteArray invalid("schema=1\n[bad\n");
        save(file, invalid);
        compare(apply);
        QVERIFY(!stage->isEnabled());
        comparison->findChild<QPushButton *>("cancelResolution")->click();
        QTRY_COMPARE(QApplication::activeModalWidget(), profile);
        QCOMPARE(contents(), invalid);
        QCOMPARE(draft->toPlainText(), QString::fromUtf8(merged).replace("\r\n", "\n"));
        const auto target = QDir::homePath() + "/retarget.toml";
        save(target, merged);
        QVERIFY(QFile::remove(file));
        QVERIFY(QFile::link(target, file));
        compare(plan);
        QVERIFY(stage->isEnabled());
        stage->click();
        QTRY_VERIFY(apply->isEnabled());
        QVERIFY(profile->findChild<QLabel *>("profilePath")->text().contains(target));
        QCOMPARE(contents(), merged);
        QTest::keyClick(profile, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(terminal->hasFocus());
        QTest::keyClicks(terminal, "after");
        QTRY_VERIFY(terminal->toPlainText().contains("beforeafter"));
    }

    void compareSetups()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1280, 760);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *settings = desk->findChild<QPushButton *>("profileSettings");
        QTRY_VERIFY(settings->isEnabled() && desk->findChild<QPushButton *>("interruptedLayout"));
        QTRY_VERIFY(desk->findChild<QPlainTextEdit *>() && desk->findChild<QPlainTextEdit *>()->testAttribute(Qt::WA_InputMethodEnabled));
        settings->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *profile = QApplication::activeModalWidget();
        auto *draft = profile->findChild<QPlainTextEdit *>("profileSource");
        QTRY_VERIFY(draft->toPlainText().contains("device-private"));
        draft->appendPlainText("# pending edit");
        profile->findChild<QPushButton *>("compareSetups")->click();
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget() != profile);
        auto *dialog = QApplication::activeModalWidget();
        auto button = [dialog](const char *name) { return dialog->findChild<QPushButton *>(name); };
        auto *pages = dialog->findChild<QTabWidget *>("setupPages");
        auto *routes = dialog->findChild<QTreeWidget *>("setupRoutes");
        auto *diff = dialog->findChild<QTreeWidget *>("setupDiff");
        auto *summary = dialog->findChild<QLabel *>("setupComparison");
        auto *status = dialog->findChild<QLabel *>("setupStatus");
        auto *projects = dialog->findChild<QComboBox *>("setupProject");
        QTRY_COMPARE(routes->topLevelItemCount(), 2);
        pages->setCurrentIndex(1);
        button("setupCopy")->click();
        const auto original = QApplication::clipboard()->text();
        QVERIFY(original.contains("atlas") && !original.contains("private") && !original.contains(panes[1]));
        QVERIFY(!original.contains("checkout") && !original.contains("label") && !original.contains("keeper"));
        auto *review = button("setupBind"), *remove = button("setupRemove");
        QVERIFY(!review->isEnabled() && !remove->isEnabled());
        projects->setCurrentIndex(projects->findData(panes[1]));
        routes->setCurrentItem(routes->topLevelItem(1));
        QVERIFY(!review->isEnabled());
        routes->setCurrentItem(routes->topLevelItem(0));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        for (int pass = 0; pass < 2; ++pass) {
            QVERIFY(review->isEnabled());
            review->click();
            QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget() != dialog);
            auto *confirm = QApplication::activeModalWidget()->findChild<QPushButton *>("setupConfirm");
            QVERIFY(confirm && !confirm->isDefault());
            if (!pass) {
                QTest::keyClick(QApplication::activeModalWidget(), Qt::Key_Return);
                QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
                QCOMPARE(routes->topLevelItem(0)->text(1), QString("unbound"));
            } else {
                confirm->click();
            }
        }
        QTRY_VERIFY(remove->isEnabled());
        QCOMPARE(routes->topLevelItem(0)->text(1), QString("available"));
        QCOMPARE(routes->topLevelItem(0)->text(5), panes[1]);
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".matches.png", "PNG"));
        pages->setCurrentIndex(0);
        button("setupPasteB")->click();
        QTRY_VERIFY(summary->text().contains("Same portable fingerprint"));
        QCOMPARE(diff->topLevelItem(2)->text(1), QString("available"));
        QCOMPARE(diff->topLevelItem(2)->text(2), QString("unbound"));
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".compare.png", "PNG"));
        QApplication::clipboard()->setText("{\"invalid\":true}");
        button("setupPasteA")->click();
        QTRY_VERIFY(status->text().contains("Invalid"));
        QCOMPARE(diff->topLevelItem(2)->text(1), QString("available"));
        auto copied = QJsonDocument::fromJson(original.toUtf8()).object();
        copied["fingerprint"] = QString(64, 'b');
        QApplication::clipboard()->setText(QString::fromUtf8(QJsonDocument(copied).toJson()));
        button("setupPasteA")->click();
        QTRY_VERIFY(summary->text().contains("Different portable"));
        QCOMPARE(diff->topLevelItem(2)->text(1), QString("unbound"));
        button("setupLocal")->click();
        QVERIFY(summary->text().contains("Same portable"));
        pages->setCurrentIndex(1);
        remove->click();
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget() != dialog);
        QApplication::activeModalWidget()->findChild<QPushButton *>("setupConfirm")->click();
        QTRY_VERIFY(routes->isEnabled() && routes->topLevelItemCount() && routes->topLevelItem(0)->text(1) == "unbound");
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), profile);
        QVERIFY(draft->toPlainText().contains("# pending edit"));
    }

    void profileReview()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *settings = desk->findChild<QPushButton *>("profileSettings");
        QVERIFY(settings);
        QTest::mouseClick(settings, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        QCOMPARE(dialog->objectName(), QString("profileDialog"));
        auto *source = dialog->findChild<QPlainTextEdit *>("profileSource");
        auto *search = dialog->findChild<QLineEdit *>("profileSearch");
        auto *keys = dialog->findChild<QTreeWidget *>("profileKeys");
        auto *changes = dialog->findChild<QTreeWidget *>("profileChanges");
        auto *plan = dialog->findChild<QPushButton *>("profilePlan");
        auto *apply = dialog->findChild<QPushButton *>("profileApply");
        auto *rollback = dialog->findChild<QPushButton *>("profileRollback");
        QVERIFY(source && search && keys && changes && plan && apply && rollback);
        QTRY_VERIFY(source->isEnabled() && !source->isReadOnly() && source->toPlainText().contains("schema"));
        QVERIFY(!apply->isEnabled());
        const auto original = source->toPlainText();
        QTest::keyClicks(search, "park_seconds");
        QTRY_VERIFY(keys->findItems("park_seconds", Qt::MatchContains | Qt::MatchRecursive).size() > 0);
        search->clear();
        auto *hint = desk->findChild<QLabel *>("keyboardHelp");
        QTRY_VERIFY(hint && hint->toolTip().contains("Ctrl+Space"));
        const QString text = "schema = 1\n[navigation]\ntabs = \"detailed_maps\"\npark_seconds = 173\n"
                             "[bindings]\n\"ctrl+b\" = \"leader\"\n\"primary+k\" = \"palette\"\n"
                             "\"leader z\" = \"files.open\"\n\"alt+f4\" = \"pane.zoom\"\n";
        source->setFocus();
        QApplication::clipboard()->setText(text);
        QTest::keyClick(source, Qt::Key_A, Qt::ControlModifier);
        QTest::keyClick(source, Qt::Key_V, Qt::ControlModifier);
        QCOMPARE(source->toPlainText(), text);
        QTest::mouseClick(plan, Qt::LeftButton);
        QTRY_VERIFY(apply->isEnabled());
        QVERIFY(changes->topLevelItemCount() > 0);
        QVERIFY(hint->toolTip().contains("Ctrl+Space"));
        auto *shortcuts = dialog->findChild<QTreeWidget *>("profileShortcuts");
        auto *filter = dialog->findChild<QLineEdit *>("shortcutSearch");
        auto *info = dialog->findChild<QLabel *>("shortcutInfo");
        auto *tabs = dialog->findChild<QTabWidget *>();
        QVERIFY(shortcuts && filter && info && tabs);
        tabs->setCurrentIndex(2);
        QTest::keyClicks(filter, "files.open");
        auto *item = shortcuts->currentItem();
        QVERIFY(item && !item->isHidden());
        QCOMPARE(item->text(0), QString("ctrl+b → z"));
        QCOMPARE(item->text(2), QString("Check"));
        QVERIFY(info->text().contains("Overrides pane.zoom") && info->text().contains("Files/Changes"));
        filter->setText("primary+k");
        QCOMPARE(shortcuts->currentItem()->text(0), QString("ctrl+shift+k"));
        filter->setText("reserve");
        QCOMPARE(shortcuts->currentItem()->text(0), QString("alt+f4"));
        filter->clear();
        const auto file = qEnvironmentVariable("XDG_CONFIG_HOME") + "/gentrix/gentrix.toml";
        QVERIFY(!QFile::exists(file));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) {
            QVERIFY(dialog->grab().save(capture + ".shortcuts.png", "PNG"));
            tabs->setCurrentIndex(1);
            QVERIFY(dialog->grab().save(capture + ".profile.png", "PNG"));
        }
        QTest::keyClicks(source, "# revised");
        QVERIFY(!apply->isEnabled());
        QTest::mouseClick(plan, Qt::LeftButton);
        QTRY_VERIFY(apply->isEnabled());
        QTest::mouseClick(apply, Qt::LeftButton);
        QTRY_VERIFY(rollback->isEnabled() && QFile::exists(file));
        QVERIFY(hint->toolTip().contains("Ctrl+B"));
        auto contents = [file] {
            QFile saved(file);
            return saved.open(QIODevice::ReadOnly) ? QString::fromUtf8(saved.readAll()) : QString();
        };
        QCOMPARE(contents(), text + "# revised");
        auto *strip = desk->findChild<QWidget *>("tabs");
        QVERIFY(strip);
        QTRY_VERIFY(strip->findChild<QPushButton *>());
        auto *tab = strip->findChild<QPushButton *>();
        QCOMPARE(tab->iconSize(), QSize(64, 36));
        const auto *page = desk->findChild<QWidget *>(tabId(tab));
        QVERIFY(page);
        const auto count = page->findChildren<QPlainTextEdit *>().size();
        QVERIFY(count > 1);
        QVERIFY(tab->text().contains(QString("%1 panes").arg(count)));
        QTest::mouseClick(rollback, Qt::LeftButton);
        QTRY_VERIFY(apply->isEnabled());
        QCOMPARE(contents(), text + "# revised");
        QTest::mouseClick(apply, Qt::LeftButton);
        QTRY_COMPARE(contents(), original);
        QTRY_VERIFY(!source->isReadOnly() && source->toPlainText() == original);
        QVERIFY(hint->toolTip().contains("Ctrl+Space"));
        filter->setText("files.open");
        QVERIFY(shortcuts->currentItem());
        QCOMPARE(shortcuts->currentItem()->text(0), QString("ctrl+space → f"));
        QVERIFY(!info->text().contains("Overrides"));
        QCOMPARE(tab->iconSize(), QSize(36, 24));
        QVERIFY(!apply->isEnabled());
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
    }

    void groupPark()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1580, 750);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *row = desk->findChild<QWidget *>("tabs")->layout();
        QTRY_COMPARE(row->count(), 4);
        const auto tab = [row](int i) { return static_cast<QPushButton *>(row->itemAt(i)->widget()); };
        auto *keep = tab(0), *split = tab(1), *single = tab(2), *pin = tab(3);
        const auto splitId = tabId(split), singleId = tabId(single);
        pin->findChild<QAction *>("pinTab")->trigger();
        QCOMPARE(tab(0), pin);
        const auto terminal = [&](int i) {
            return desk->findChild<QWidget *>(panes[i])->findChild<QPlainTextEdit *>();
        };
        auto *active = terminal(1), *left = terminal(2), *right = terminal(3), *guest = terminal(4);
        for (auto *screen : {active, left, right, guest, terminal(5)})
            QTRY_VERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled));
        split->click();
        right->setFocus();
        QTest::keyClicks(right, "right");
        QTRY_VERIFY(right->toPlainText().contains("right"));
        single->click();
        QTest::keyClicks(guest, "guest");
        QTRY_VERIFY(guest->toPlainText().contains("guest"));
        keep->click();
        QTRY_VERIFY(active->hasFocus());
        QTest::keyClicks(active, "keep");
        QTRY_VERIFY(active->toPlainText().contains("keep"));

        // Select can park on a one-space desk. Selecting a pin cannot
        // silently reduce the reviewed set.
        auto select = [&] {
            split->findChild<QAction *>("selectTabs")->trigger();
            QTRY_VERIFY(QApplication::activeModalWidget());
            auto *dialog = QApplication::activeModalWidget();
            auto *tabs = dialog->findChild<QListWidget *>("tabSelection");
            auto *park = dialog->findChild<QPushButton *>("reviewSelectedPark");
            QVERIFY(!dialog->findChild<QPushButton *>("reviewSelectedMove")->isEnabled());
            QTest::keyClick(tabs, Qt::Key_A, Qt::ControlModifier);
            QCOMPARE(tabs->selectedItems().size(), 4);
            QVERIFY(!park->isEnabled());
            QTest::keyClick(tabs, Qt::Key_End);
            QTest::keyClick(tabs, Qt::Key_Up, Qt::ShiftModifier);
            QCOMPARE(tabs->selectedItems().size(), 2);
            QVERIFY(park->isEnabled());
            QTest::mouseClick(park, Qt::LeftButton);
        };
        auto others = [&] {
            auto *action = keep->findChild<QAction *>("parkOtherTabs");
            QVERIFY(action && action->isEnabled());
            action->trigger();
        };
        const bool direct = panes[0] == "others";
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        for (bool submit : {false, true}) {
            if (submit == direct)
                others();
            else
                select();
            QTRY_VERIFY(QApplication::activeModalWidget());
            auto *dialog = QApplication::activeModalWidget();
            auto *confirm = dialog->findChild<QPushButton *>("parkConfirm");
            QTRY_VERIFY(confirm && confirm->isEnabled());
            auto *tree = dialog->findChild<QTreeWidget *>("parkMembers");
            QCOMPARE(tree->topLevelItemCount(), 2);
            auto *a = tree->topLevelItem(0), *b = tree->topLevelItem(1);
            QVERIFY(a->text(0).contains(splitId) && b->text(0).contains(singleId));
            QCOMPARE(a->childCount(), 2);
            QCOMPARE(b->childCount(), 1);
            QCOMPARE(a->child(0)->text(3), panes[2]);
            QCOMPARE(a->child(1)->text(3), panes[3]);
            QCOMPARE(b->child(0)->text(3), panes[4]);
            QVERIFY(a->child(1)->text(2).contains("active writer"));
            QVERIFY(dialog->findChild<QPushButton *>("parkCancel")->hasFocus());
            auto *duration = dialog->findChild<QLineEdit *>("parkDuration");
            QCOMPARE(duration->text(), "600");
            duration->setText("7");
            dialog->findChild<QComboBox *>("parkUnit")->setCurrentIndex(1);
            if (!submit) {
                QTest::keyClick(dialog, Qt::Key_Escape);
                QTRY_VERIFY(!QApplication::activeModalWidget());
                desk->activateWindow();
                QVERIFY(QTest::qWaitForWindowActive(desk.get()));
                QTRY_VERIFY(keep->isChecked() && active->hasFocus());
                QCOMPARE(row->count(), 4);
                for (auto *screen : {left, right, guest})
                    QVERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled));
                continue;
            }
            if (!capture.isEmpty())
                QVERIFY(dialog->grab().save(capture + ".park-tabs.png", "PNG"));
            QTest::mouseClick(confirm, Qt::LeftButton);
        }
        auto *shelf = desk->findChild<QPushButton *>("parkedShelf");
        QTRY_VERIFY(shelf->isVisible() && shelf->isEnabled() && row->count() == 2);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(active->hasFocus());
        QCOMPARE(tab(0), pin);
        QCOMPARE(tab(1), keep);
        QVERIFY(!keep->findChild<QAction *>("parkOtherTabs")->isEnabled());
        QVERIFY(keep->isChecked() && terminal(5)->testAttribute(Qt::WA_InputMethodEnabled));
        for (auto *screen : {left, right, guest})
            QVERIFY(!screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(active, "ing");
        QTRY_VERIFY(active->toPlainText().contains("keeping"));

        QProcess parked;
        parked.start(QCoreApplication::applicationDirPath() + "/gentrix", {"parked"});
        QVERIFY(parked.waitForFinished(5000));
        QCOMPARE(parked.exitCode(), 0);
        const auto holds = QJsonDocument::fromJson(parked.readAllStandardOutput()).object()["layout"].toObject()["tabs"].toArray();
        QCOMPARE(holds.size(), 2);
        const auto hold = holds.first().toObject()["hold"].toObject();
        QCOMPARE(hold, holds.last().toObject()["hold"].toObject());
        QCOMPARE(hold["seconds"].toInt(), 420);
        const auto op = hold["operation"].toString();
        auto recover = [&](const QString &pane) {
            shelf->click();
            QTRY_VERIFY(QApplication::activeModalWidget());
            auto *dialog = QApplication::activeModalWidget();
            dialog->findChild<QLineEdit *>("shelfQuery")->setText(pane);
            auto *button = dialog->findChild<QPushButton *>("shelfRecover");
            QTRY_VERIFY(button->isEnabled() &&
                        dialog->findChild<QPlainTextEdit *>("shelfPreview")->toPlainText().contains(pane));
            QTest::mouseClick(button, Qt::LeftButton);
            QTRY_VERIFY(!QApplication::activeModalWidget());
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        };
        recover(panes[4]);
        QTRY_VERIFY(row->count() == 3 && guest->hasFocus() && guest->testAttribute(Qt::WA_InputMethodEnabled));
        QVERIFY(!right->testAttribute(Qt::WA_InputMethodEnabled) && !left->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(guest, "back");
        QTRY_VERIFY(guest->toPlainText().contains("guestback"));
        recover(panes[3]);
        QTRY_VERIFY(row->count() == 4 && right->hasFocus() && right->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(left->testAttribute(Qt::WA_InputMethodEnabled));
        QCOMPARE(tabId(tab(2)), splitId);
        QCOMPARE(tabId(tab(3)), singleId);
        QTest::keyClicks(right, "back");
        QTRY_VERIFY(right->toPlainText().contains("rightback"));
        desk->findChild<QPushButton *>("operations")->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *field = dialog->findChild<QLineEdit *>("operationId");
        QTRY_VERIFY(field->isEnabled());
        QTest::keyClicks(field, op);
        auto *inspect = dialog->findChild<QPushButton *>("inspectOperation");
        QTRY_VERIFY(inspect->isEnabled());
        inspect->click();
        auto *details = dialog->findChild<QPlainTextEdit *>("operationDetails");
        QTRY_VERIFY(details->toPlainText().contains("Park recorded for 2 tabs"));
        const auto receipt = details->toPlainText();
        QVERIFY(receipt.contains(splitId) && receipt.contains(singleId) && receipt.contains("420 seconds"));
        QVERIFY(!receipt.contains(tabId(keep)) && !receipt.contains(tabId(pin)));
        QTest::keyClick(dialog, Qt::Key_Escape);
    }

    void backgroundPark()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1550, 670);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *row = desk->findChild<QWidget *>("tabs")->layout();
        QTRY_COMPARE(row->count(), 2);
        auto *first = qobject_cast<QPushButton *>(row->itemAt(0)->widget());
        auto *other = qobject_cast<QPushButton *>(row->itemAt(1)->widget());
        const auto otherId = tabId(other);
        auto *screen = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        auto *draft = desk->findChild<QWidget *>(panes[2])->findChild<QPlainTextEdit *>();
        auto *tail = desk->findChild<QWidget *>(panes[3])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(screen->hasFocus() && screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(tail->testAttribute(Qt::WA_InputMethodEnabled));
        other->click();
        draft->setFocus();
        QTest::keyClicks(draft, "hold");
        QTRY_VERIFY(draft->toPlainText().contains("hold"));
        first->click();
        QTRY_VERIFY(screen->hasFocus());
        QTest::keyClicks(screen, "first");
        QTest::mousePress(other, Qt::MiddleButton);
        QVERIFY(!QApplication::activeModalWidget());
        QTest::mouseMove(other, QPoint(12, 12));
        QTest::mouseRelease(other, Qt::MiddleButton);
        QVERIFY(!QApplication::activeModalWidget());
        QVERIFY(screen->hasFocus());
        QTest::mouseClick(other, Qt::MiddleButton, Qt::ShiftModifier);
        QVERIFY(!QApplication::activeModalWidget() && first->isChecked());
        const auto dismiss = [&] {
            QTest::keyClick(QApplication::activeModalWidget(), Qt::Key_Escape);
            QTRY_VERIFY(!QApplication::activeModalWidget());
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            QTRY_VERIFY(screen->hasFocus());
            QVERIFY(first->isChecked() && row->count() == 2);
        };
        QTest::keyClick(screen, Qt::Key_X, Qt::AltModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        QCOMPARE(dialog->objectName(), "parkDialog");
        auto *members = dialog->findChild<QTreeWidget *>("parkMembers");
        QTRY_COMPARE(members->topLevelItemCount(), 1);
        QCOMPARE(members->topLevelItem(0)->text(3), panes[1]);
        QVERIFY(dialog->findChild<QPushButton *>("parkCancel")->hasFocus());
        dismiss();
        auto *action = other->findChild<QAction *>("reviewTabPark");
        QVERIFY(action && action->isEnabled());
        action->trigger();
        QTRY_VERIFY(QApplication::activeModalWidget());
        members = QApplication::activeModalWidget()->findChild<QTreeWidget *>("parkMembers");
        QTRY_COMPARE(members->topLevelItemCount(), 2);
        dismiss();
        QTest::mouseClick(other, Qt::MiddleButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        members = dialog->findChild<QTreeWidget *>("parkMembers");
        auto *confirm = dialog->findChild<QPushButton *>("parkConfirm");
        QTRY_VERIFY(confirm->isEnabled());
        QCOMPARE(members->topLevelItemCount(), 2);
        QSet<QString> targets{members->topLevelItem(0)->text(3), members->topLevelItem(1)->text(3)};
        QCOMPARE(targets, QSet<QString>({panes[2], panes[3]}));
        QVERIFY(first->isChecked() && screen->isVisible() && !draft->isVisible());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".background-park.png", "PNG"));
        confirm->click();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *shelf = desk->findChild<QPushButton *>("parkedShelf");
        QTRY_VERIFY(shelf->isVisible() && shelf->isEnabled() && row->count() == 1);
        QTRY_VERIFY(screen->hasFocus() && first->isChecked());
        QVERIFY(!draft->testAttribute(Qt::WA_InputMethodEnabled) && !tail->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(screen, "still");
        QTRY_VERIFY(screen->toPlainText().contains("firststill"));
        shelf->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *recover = QApplication::activeModalWidget()->findChild<QPushButton *>("shelfRecover");
        QTRY_VERIFY(recover && recover->isEnabled());
        recover->click();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(row->count() == 2 && draft->hasFocus() && draft->testAttribute(Qt::WA_InputMethodEnabled));
        QCOMPARE(tabId(row->itemAt(1)->widget()), otherId);
        QTest::keyClicks(draft, "ing");
        QTRY_VERIFY(draft->toPlainText().contains("holding"));
        auto reader = makeDesk({}, true);
        reader->resize(1500, 680);
        reader->show();
        QVERIFY(QTest::qWaitForWindowActive(reader.get()));
        auto *tabs = reader->findChild<QWidget *>("tabs")->layout();
        QTRY_COMPARE(tabs->count(), 2);
        auto *target = tabs->itemAt(1)->widget();
        QVERIFY(!target->findChild<QAction *>("reviewTabPark"));
        QTest::mouseClick(target, Qt::MiddleButton);
        auto *view = reader->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        view->setFocus();
        QTest::keyClick(view, Qt::Key_X, Qt::AltModifier);
        QVERIFY(!QApplication::activeModalWidget() && view->hasFocus());
        QVERIFY(reader->findChild<QLabel *>("keyboardHelp")->text().contains("tab.close"));
    }

    void shelfMotion()
    {
        const bool narrow = panes[0] == "narrow";
        const auto mode = narrow ? QString("Expressive") : panes[0];
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        desk->resize(1480, 720);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *scene = desk->findChild<DeskScene *>();
        auto *effect = desk->findChild<ShelfMotion *>();
        auto *receipt = desk->findChild<QLabel *>("shelfReceipt");
        auto *shelf = desk->findChild<QPushButton *>("parkedShelf");
        auto *park = desk->findChild<QPushButton *>("parkTab");
        auto *animation = effect->findChild<QVariantAnimation *>();
        auto *screen = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        auto *split = desk->findChild<QSplitter *>();
        QVERIFY(scene && receipt && shelf && park && animation && split);
        QCOMPARE(scene->effectiveMotion(), mode);
        QVERIFY(!effect->isVisible() && !receipt->isVisible() && !shelf->isVisible());
        QVERIFY(effect->testAttribute(Qt::WA_TransparentForMouseEvents));
        auto *accessible = QAccessible::queryAccessibleInterface(effect);
        QVERIFY(accessible && accessible->state().invisible && accessible->rect().isEmpty());
        QTRY_VERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled));
        auto *rail = desk->findChild<QListWidget *>("spaceList");
        auto *entry = rail->findChild<QVariantAnimation *>("spaceEntry");
        QVERIFY(entry && rail->count() == 2 && rail->isVisible());
        connect(entry, &QAbstractAnimation::stateChanged, entry, [entry](auto state) {
            if (state == QAbstractAnimation::Running) entry->pause();
        });
        rail->setFocus();
        QTest::keyClick(rail, Qt::Key_Down);
        QCOMPARE(entry->state(), QAbstractAnimation::Stopped);
        QTest::keyClick(rail, Qt::Key_Return);
        QVERIFY(rail->item(1)->isSelected() && desk->findChild<QWidget *>("spaceLauncher")->isVisible());
        const auto expected = mode == "Still" ? QAbstractAnimation::Stopped : QAbstractAnimation::Paused;
        QCOMPARE(entry->state(), expected);
        if (expected == QAbstractAnimation::Paused) {
            entry->setCurrentTime(entry->duration() / 2);
            desk->resize(1370, 675);
            QCOMPARE(entry->state(), QAbstractAnimation::Paused);
            const auto area = rail->visualItemRect(rail->item(1));
            const auto active = rail->viewport()->grab(area).toImage();
            if (mode == "Subtle") QCOMPARE(entry->duration(), 95);
            if (!capture.isEmpty() && !narrow)
                QVERIFY(desk->grab().save(capture + ".entry-" + mode + ".png", "PNG"));
            entry->setCurrentTime(entry->duration());
            QVERIFY(rail->viewport()->grab(area).toImage() != active);
        }
        QTest::keyClick(rail, Qt::Key_Home);
        QTest::keyClick(rail, Qt::Key_Return);
        QCOMPARE(entry->state(), expected);
        QVERIFY(screen->isVisible() && !effect->isVisible() && !receipt->isVisible());
        split->setSizes({640, 360});
        const auto sizes = split->sizes();
        screen->setFocus();
        QTest::keyClicks(screen, "private-draft");
        QCOMPARE(entry->state(), QAbstractAnimation::Stopped);
        QTRY_VERIFY(screen->toPlainText().contains("private-draft"));
        // Drive the actual Qt clock to exact samples, not a wall-clock race.
        connect(animation, &QVariantAnimation::stateChanged, animation, [animation](QAbstractAnimation::State state) {
            if (state == QAbstractAnimation::Running)
                animation->pause();
        });
        const auto confirm = [&] {
            park->click();
            QTRY_VERIFY(QApplication::activeModalWidget());
            auto *approve = QApplication::activeModalWidget()->findChild<QPushButton *>("parkConfirm");
            QTRY_VERIFY(approve && approve->isEnabled());
            QVERIFY(!effect->isVisible() && !receipt->isVisible());
            QTest::mouseClick(approve, Qt::LeftButton);
        };
        park->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        QTest::keyClick(QApplication::activeModalWidget(), Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QVERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled) && !receipt->isVisible() && !effect->isVisible());
        auto *more = desk->findChild<QToolButton *>("workspaceActions");
        if (narrow) {
            // Constrain the real action row to its keyboard menu, independent of font metrics.
            shelf->parentWidget()->setFixedWidth(more->sizeHint().width());
            QTRY_VERIFY(more->isVisible() && !park->isVisible());
        }
        confirm();
        QTRY_VERIFY(receipt->isVisible() && shelf->isEnabled());
        QVERIFY(receipt->text().startsWith("Parked tab "));
        const auto parkedId = receipt->accessibleName().right(32);
        QVERIFY(!receipt->accessibleName().contains("private-draft"));
        QVERIFY(!screen->isVisible() && !screen->testAttribute(Qt::WA_InputMethodEnabled));
        const auto anchor = effect->anchor();
        QCOMPARE(anchor.isEmpty(), narrow);
        QCOMPARE(effect->isVisible(), !narrow && mode != "Still");
        double folded = 1.;
        if (effect->isVisible()) {
            QCOMPARE(animation->state(), QAbstractAnimation::Paused);
            animation->setCurrentTime(animation->duration() / 2);
            folded = animation->currentValue().toDouble();
            QImage layer(effect->size(), QImage::Format_ARGB32_Premultiplied);
            layer.fill(Qt::transparent);
            effect->render(&layer, QPoint(), QRegion(), QWidget::DrawChildren);
            int near = 0, far = 0;
            const auto halo = anchor.adjusted(-4, -4, 4, 4);
            for (int y = 0; y < layer.height(); ++y) {
                const auto *row = reinterpret_cast<const QRgb *>(layer.constScanLine(y));
                for (int x = 0; x < layer.width(); ++x)
                    if (qAlpha(row[x]))
                        ++(halo.contains(x, y) ? near : far);
            }
            if (mode == "Subtle") {
                QCOMPARE(animation->duration(), 95);
                QVERIFY(near > 0 && far == 0);
            } else {
                QVERIFY(far > 1000);
                if (!capture.isEmpty())
                    QVERIFY(desk->grab().save(capture + ".fold.png", "PNG"));
            }
        } else {
            QCOMPARE(animation->state(), QAbstractAnimation::Stopped);
        }
        // Recover before the Park picture finishes. Keep the exact geometry
        // in progress until the second keeper result has actually arrived.
        if (narrow) {
            QVERIFY(!shelf->isVisible());
            if (!capture.isEmpty())
                QVERIFY(desk->grab().save(capture + ".shelf-hidden.png", "PNG"));
            QTimer::singleShot(0, more, [more, shelf] {
                auto *menu = more->menu();
                for (auto *action : menu->actions())
                    if (action->text() == shelf->text()) {
                        menu->close();
                        action->trigger();
                        return;
                    }
                menu->close();
            });
            more->showMenu();
        } else {
            QTest::mouseClick(shelf, Qt::LeftButton);
        }
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *approve = dialog->findChild<QPushButton *>("shelfRecover");
        QTRY_VERIFY(approve && approve->isEnabled());
        QVERIFY(receipt->text().startsWith("Parked"));
        QVERIFY(!screen->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::mouseClick(approve, Qt::LeftButton);
        QTRY_VERIFY(receipt->text().startsWith("Recovered tab "));
        QVERIFY(receipt->accessibleName().right(32) != parkedId);
        QCOMPARE(effect->isVisible(), !narrow && mode != "Still");
        if (effect->isVisible()) {
            QCOMPARE(animation->startValue().toDouble(), folded);
            QCOMPARE(animation->endValue().toDouble(), 0.);
            animation->setCurrentTime(animation->duration() / 2);
            if (mode == "Expressive" && !capture.isEmpty())
                QVERIFY(desk->grab().save(capture + ".unfold.png", "PNG"));
        }
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(screen->hasFocus() && screen->testAttribute(Qt::WA_InputMethodEnabled));
        QCOMPARE(split->sizes(), sizes);
        QTest::keyClicks(screen, "continued");
        QVERIFY(!effect->isVisible() && !receipt->isVisible());
        QCOMPARE(animation->state(), QAbstractAnimation::Stopped);
        QTRY_VERIFY(screen->toPlainText().contains("private-draftcontinued"));
        if (mode == "Expressive" && !narrow) {
            confirm();
            QTRY_VERIFY(effect->isVisible());
            scene->configure({{"motion", "Still"}});
            QVERIFY(!effect->isVisible() && receipt->isVisible());
            QCOMPARE(animation->state(), QAbstractAnimation::Stopped);
            desk->hide();
            QVERIFY(!receipt->isVisible());
        }
    }

    void parkAndRecover()
    {
        auto desk = makeDesk({}, false);
        // Both drafts must be entered in visible tiles, not by sending
        // synthetic keys to a hidden sibling in the compact pager.
        desk->resize(1320, 780);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *park = desk->findChild<QPushButton *>("parkTab");
        QVERIFY(park);
        QTRY_VERIFY(park->isEnabled());
        auto *left = desk->findChild<QWidget *>(panes.first())->findChild<QPlainTextEdit *>();
        auto *right = desk->findChild<QWidget *>(panes.last())->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(left->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(right->testAttribute(Qt::WA_InputMethodEnabled));
        auto *split = desk->findChild<QSplitter *>();
        QVERIFY(split);
        split->setSizes({420, 580});
        QTRY_VERIFY(left->isVisible() && right->isVisible());
        left->setFocus();
        QTRY_VERIFY(left->hasFocus());
        QTest::keyClicks(left, "echo $$ le");
        QTRY_VERIFY(left->toPlainText().contains("$$ le"));
        QTest::keyClick(left, Qt::Key_S, Qt::ControlModifier | Qt::ShiftModifier);
        QTest::keyClick(left, Qt::Key_Left, Qt::ShiftModifier);
        QCOMPARE(left->textCursor().selectedText(), "e");
        right->setFocus();
        QTRY_VERIFY(right->hasFocus());
        QTest::keyClicks(right, "echo $$ ri");
        QTest::mouseClick(park, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        QCOMPARE(dialog->objectName(), "parkDialog");
        auto *cancel = dialog->findChild<QPushButton *>("parkCancel");
        QVERIFY(cancel && cancel->isDefault());
        QTest::keyClick(dialog, Qt::Key_Return);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        right->setFocus();
        QTRY_VERIFY(right->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(right, "gh");
        QTest::mouseClick(park, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        auto *confirm = dialog->findChild<QPushButton *>("parkConfirm");
        auto *duration = dialog->findChild<QLineEdit *>("parkDuration");
        auto *unit = dialog->findChild<QComboBox *>("parkUnit");
        auto *members = dialog->findChild<QTreeWidget *>("parkMembers");
        QVERIFY(confirm && duration && unit && members);
        QTRY_VERIFY(confirm->isEnabled());
        QCOMPARE(members->topLevelItemCount(), 2);
        QCOMPARE(unit->currentIndex(), 0);
        QCOMPARE(duration->text(), "173");
        auto *message = dialog->findChild<QLabel *>("parkStatus");
        auto *plus = dialog->findChild<QPushButton *>("parkPlus");
        auto *minus = dialog->findChild<QPushButton *>("parkMinus");
        for (const auto invalid : {"", "0", "1.2", "-1", "2147483648", "2h", " 3", "10000000000000000000"}) {
            duration->setFocus();
            duration->selectAll();
            QTest::keyClick(duration, Qt::Key_Backspace);
            QTest::keyClicks(duration, invalid);
            unit->setFocus();
            QVERIFY(!confirm->isEnabled());
            QCOMPARE(duration->text(), invalid);
        }
        duration->setText("2147483647");
        QVERIFY(confirm->isEnabled() && !plus->isEnabled());
        unit->setCurrentIndex(2);
        QVERIFY(!confirm->isEnabled() && message->text().contains("596523"));
        unit->setCurrentIndex(3);
        QVERIFY(confirm->isEnabled() && !duration->isEnabled() && !plus->isEnabled() && !minus->isEnabled());
        QVERIFY(message->text().contains("No review deadline"));
        unit->setCurrentIndex(1);
        QVERIFY(!confirm->isEnabled());
        duration->setText("1");
        QVERIFY(!minus->isEnabled() && plus->isEnabled());
        QTest::keyClick(duration, Qt::Key_Up);
        QTest::mouseClick(plus, Qt::LeftButton);
        QCOMPARE(duration->text(), "3");
        QVERIFY(confirm->isEnabled() && message->text().contains("180 seconds after acceptance"));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".park.png", "PNG"));
        const auto sizes = split->sizes();
        QTest::mouseClick(confirm, Qt::LeftButton);
        auto *shelf = desk->findChild<QPushButton *>("parkedShelf");
        QVERIFY(shelf);
        QTRY_VERIFY(shelf->isVisible() && shelf->isEnabled());
        QVERIFY(!right->isVisible() && !left->isVisible());
        QVERIFY(!right->testAttribute(Qt::WA_InputMethodEnabled));
        QVERIFY(!park->isEnabled());
        QVERIFY(!QFile::exists("left") && !QFile::exists("right"));
        QProcess client;
        client.setProgram(QCoreApplication::applicationDirPath() + "/gentrix");
        client.setArguments({"parked"});
        client.start();
        QVERIFY(client.waitForFinished(3000));
        QCOMPARE(client.exitCode(), 0);
        const auto data = QJsonDocument::fromJson(client.readAllStandardOutput()).object();
        const auto held = data["layout"].toObject()["tabs"].toArray();
        QCOMPARE(held.size(), 1);
        QCOMPARE(held.first().toObject()["hold"].toObject()["seconds"].toInt(), 180);
        QTest::mouseClick(shelf, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        auto *recover = dialog->findChild<QPushButton *>("shelfRecover");
        QTRY_VERIFY(recover && recover->isEnabled());
        auto *preview = dialog->findChild<QPlainTextEdit *>("shelfPreview");
        QVERIFY(preview && preview->toPlainText().contains(panes.first()) && preview->toPlainText().contains(panes.last()));
        QTest::mouseClick(recover, Qt::LeftButton);
        QTRY_VERIFY(park->isEnabled());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(right->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(right->hasFocus());
        QCOMPARE(split->sizes(), sizes);
        QCOMPARE(left->textCursor().selectedText(), "e");
        desk->resize(600, 620);
        QTRY_VERIFY(!left->isVisible() && right->isVisible() && right->hasFocus());
        desk->resize(1320, 780);
        QTRY_VERIFY(left->isVisible() && right->isVisible() && right->hasFocus());
        QCOMPARE(split->sizes(), sizes);
        QTest::keyClicks(right, "t >> right");
        QTest::keyClick(right, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("right"));
        left->setFocus();
        QTest::keyClick(left, Qt::Key_Escape);
        QTRY_VERIFY(left->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(left, "ft >> left");
        QTest::keyClick(left, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("left"));

        // A new split after review invalidates the entire park. Released
        // writers stay released until the user explicitly requests input.
        QTest::mouseClick(park, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        confirm = dialog->findChild<QPushButton *>("parkConfirm");
        QVERIFY(confirm);
        QTRY_VERIFY(confirm->isEnabled());
        unit = dialog->findChild<QComboBox *>("parkUnit");
        QCOMPARE(unit->currentIndex(), 0);
        QCOMPARE(dialog->findChild<QLineEdit *>("parkDuration")->text(), "173");
        unit->setCurrentIndex(3);
        client.setArguments({"split", panes.first(), "below", "4", "--", "/bin/cat"});
        client.start();
        QVERIFY(client.waitForFinished(3000));
        QCOMPARE(client.exitCode(), 0);
        const auto child = QString::fromUtf8(client.readAllStandardOutput().trimmed());
        QTest::mouseClick(confirm, Qt::LeftButton);
        auto *resume = left->parentWidget()->findChild<QPushButton *>("resumeInput");
        QVERIFY(resume);
        QTRY_VERIFY(resume->isVisible() && resume->isEnabled());
        QVERIFY(!left->testAttribute(Qt::WA_InputMethodEnabled));
        QVERIFY(!shelf->isVisible());

        auto other = makeDesk({panes.first()}, false);
        other->show();
        QVERIFY(QTest::qWaitForWindowActive(other.get()));
        auto *owner = other->findChild<QPlainTextEdit *>();
        QVERIFY(owner);
        QTRY_VERIFY(owner->testAttribute(Qt::WA_InputMethodEnabled));
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTest::mouseClick(resume, Qt::LeftButton);
        QTRY_VERIFY(resume->isEnabled());
        QVERIFY(!left->testAttribute(Qt::WA_InputMethodEnabled));
        QVERIFY(left->parentWidget()->findChild<QLabel *>("hint")->text().contains("Busy"));
        bool released = false;
        drainPane(owner->parentWidget(), [&released](bool ok) { released = ok; });
        QTRY_VERIFY(released);
        QVERIFY(!left->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::mouseClick(resume, Qt::LeftButton);
        QTRY_VERIFY(left->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(left, "echo intact > after");
        QTest::keyClick(left, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("after"));
        QTRY_VERIFY(desk->findChild<QWidget *>(child));
        QVERIFY(!right->testAttribute(Qt::WA_InputMethodEnabled));
    }

    void reviewThreshold()
    {
        auto desk = makeDesk({}, panes[1] == "Read-only");
        desk->resize(1260, 750);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *shelf = desk->findChild<QPushButton *>("parkedShelf");
        QTRY_VERIFY(shelf && shelf->isVisible() && shelf->isEnabled());
        auto *launcher = desk->findChild<QWidget *>("spaceLauncher");
        QVERIFY(launcher && launcher->isVisible());
        for (const auto *name : {"launcherShell", "launcherFolder", "launcherProjects"})
            QCOMPARE(launcher->findChild<QPushButton *>(name)->isVisible(), panes[1] == "Recover");
        auto *holds = launcher->findChild<QPushButton *>("launcherParked");
        QVERIFY(holds && holds->isVisible() && holds->isEnabled());
        QTest::keyClick(holds, Qt::Key_Space);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *scope = dialog->findChild<QComboBox *>("shelfScope");
        auto *query = dialog->findChild<QLineEdit *>("shelfQuery");
        auto *rows = dialog->findChild<QTreeWidget *>("shelfResults");
        auto *preview = dialog->findChild<QPlainTextEdit *>("shelfPreview");
        auto *recover = dialog->findChild<QPushButton *>("shelfRecover");
        auto *end = dialog->findChild<QPushButton *>("shelfEnd");
        QCOMPARE(rows->topLevelItemCount(), 2);
        auto *untimed = rows->topLevelItem(0);
        auto *timed = rows->topLevelItem(1);
        QCOMPARE(untimed->text(4), QString("No deadline"));
        scope->setCurrentIndex(2);
        QVERIFY(untimed->isHidden());
        const bool waiting = timed->isHidden();
        QTRY_VERIFY(shelf->text().contains("1 due"));
        QTRY_VERIFY(!timed->isHidden() && timed->text(4) == "Needs review");
        if (waiting) {
            QVERIFY(!rows->currentItem());
            QVERIFY(!recover->isEnabled());
        }
        query->setText("Studio");
        QTRY_VERIFY(preview->toPlainText().contains(panes[2]) && preview->toPlainText().contains("No exit reported"));
        if (panes[1] != "Recover") {
            QVERIFY(!recover->isEnabled() && recover->isHidden() && end->isHidden());
            QVERIFY(dialog->findChild<QLabel *>("shelfAccess")->text().contains(panes[1]));
            QTest::keyClick(query, Qt::Key_Return);
            if (QApplication::activeModalWidget())
                QTest::keyClick(dialog, Qt::Key_Escape);
            return;
        }
        QTRY_VERIFY(recover->isEnabled() && end->isEnabled());
        dialog->resize(610, 451);
        QTRY_VERIFY(recover->isVisible());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".due.png", "PNG"));
        QTest::keyClick(query, Qt::Key_Return);
        QTRY_VERIFY(!QApplication::activeModalWidget() && !shelf->text().contains("due"));
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[2]));
        auto *terminal = desk->findChild<QWidget *>(panes[2])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(terminal->hasFocus() && terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(terminal, "continued > recovered");
        QTest::keyClick(terminal, Qt::Key_Return);
        QTRY_VERIFY(terminal->toPlainText().count("gx-ready>") >= 2);
    }

    void shelfRecovery()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1260, 820);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *shelf = desk->findChild<QPushButton *>("parkedShelf");
        auto *rail = desk->findChild<QListWidget *>("spaceList");
        QTRY_VERIFY(shelf && shelf->isVisible() && shelf->isEnabled());
        // Open synchronously, before any asynchronous jobs reply can add
        // program names to the searchable terms.
        shelf->click();
        auto *dialog = QApplication::activeModalWidget();
        QVERIFY(dialog);
        auto *scope = dialog->findChild<QComboBox *>("shelfScope");
        auto *query = dialog->findChild<QLineEdit *>("shelfQuery");
        auto *recover = dialog->findChild<QPushButton *>("shelfRecover");
        auto *end = dialog->findChild<QPushButton *>("shelfEnd");
        auto *rows = dialog->findChild<QTreeWidget *>("shelfResults");
        auto *preview = dialog->findChild<QPlainTextEdit *>("shelfPreview");
        QVERIFY(scope && query && recover && preview && end && rows);
        QCOMPARE(scope->currentIndex(), 0);
        query->setText("gx-shelf-unarmed");
        QVERIFY(!recover->isEnabled() && !rows->currentItem());
        QTest::keyPress(query, Qt::Key_Return);
        QTRY_VERIFY(preview->toPlainText().contains("Select a tab"));
        QTest::keyRelease(query, Qt::Key_Return);
        QVERIFY(!recover->isEnabled() && !end->isEnabled() && !rows->currentItem());
        QTest::keyClick(query, Qt::Key_Return);
        QCOMPARE(QApplication::activeModalWidget(), dialog);
        QTest::keyClick(query, Qt::Key_Down);
        QTRY_VERIFY(rows->hasFocus() && recover->isEnabled() && preview->toPlainText().contains(panes[0]));
        QVERIFY(rows->currentItem()->data(0, Qt::AccessibleDescriptionRole).toString().contains("Hold "));
        QTest::keyPress(rows, Qt::Key_Return);
        rows->clearSelection();
        QVERIFY(!recover->isEnabled() && !end->isEnabled());
        rows->currentItem()->setSelected(true);
        QTest::keyRelease(rows, Qt::Key_Return);
        QCOMPARE(QApplication::activeModalWidget(), dialog);
        query->setFocus();
        QInputMethodEvent compose("に", {}), clear;
        QApplication::sendEvent(query, &compose);
        QTest::keyClick(query, Qt::Key_Return);
        QApplication::sendEvent(query, &clear);
        QCOMPARE(QApplication::activeModalWidget(), dialog);
        query->clear();
        QTest::keyPress(query, Qt::Key_Return);
        scope->setCurrentIndex(1);
        scope->setCurrentIndex(0);
        QTest::keyRelease(query, Qt::Key_Return);
        QCOMPARE(QApplication::activeModalWidget(), dialog);
        query->setText("Studio");
        QTRY_VERIFY(!recover->isEnabled());
        scope->setCurrentIndex(1);
        QTRY_VERIFY(recover->isEnabled() && preview->toPlainText().contains(panes[1]));
        for (auto *button : {recover, end}) {
            QTest::mousePress(button, Qt::LeftButton);
            query->setText(panes[0]);
            QVERIFY(recover->isEnabled() && preview->toPlainText().contains(panes[0]));
            QTest::mouseRelease(button, Qt::LeftButton);
            QCOMPARE(QApplication::activeModalWidget(), dialog);
            query->setText(panes[2]);
            QVERIFY(recover->isEnabled() && preview->toPlainText().contains(panes[1]));
        }
        preview->setFocus();
        QTest::keyClick(preview, Qt::Key_Return);
        QCOMPARE(QApplication::activeModalWidget(), dialog);
        query->setFocus();
        QTest::keyPress(query, Qt::Key_Return);
        query->setText(panes[1]);
        QTest::keyRelease(query, Qt::Key_Return);
        QCOMPARE(QApplication::activeModalWidget(), dialog);
        QTRY_VERIFY(recover->isEnabled() && preview->toPlainText().contains(panes[1]));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".shelf.png", "PNG"));
        query->setFocus();
        QTest::keyClick(query, Qt::Key_Return);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        QTRY_COMPARE(rail->currentRow(), 1);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *terminal = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(terminal->isVisible() && terminal->hasFocus() && terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(terminal, "continued > recovered");
        QTest::keyClick(terminal, Qt::Key_Return);
        QTRY_VERIFY(terminal->toPlainText().count("gx-ready>") >= 2);
        QTest::mouseClick(shelf, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        QCOMPARE(dialog->findChild<QComboBox *>("shelfScope")->currentIndex(), 1);
        QTRY_VERIFY(dialog->findChild<QPlainTextEdit *>("shelfPreview")->toPlainText().contains(panes[0]));
        auto *cancel = dialog->findChild<QPushButton *>("shelfCancel");
        cancel->setFocus();
        QTest::keyClick(cancel, Qt::Key_Return);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        QCOMPARE(rail->currentRow(), 1);
    }

    void emergencyStop()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1280, 760);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[0]));
        auto *terminal = desk->findChild<QWidget *>(panes[0])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QVERIFY(!terminal->findChild<QAction *>("stopFromPane")->isEnabled());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        for (int i : {0, 1, 2}) {
            const bool temporary = i == 2;
            auto *open = desk->findChild<QPushButton *>(temporary ? "temporaryShells" : "openActivity");
            QTRY_VERIFY(open && open->isEnabled());
            open->click();
            QTRY_VERIFY(QApplication::activeModalWidget());
            auto *list = QApplication::activeModalWidget();
            if (temporary) {
                auto *rows = list->findChild<QTreeWidget *>("temporaryRows");
                QTRY_COMPARE(rows->topLevelItemCount(), 1);
                rows->setCurrentItem(rows->topLevelItem(0));
            } else {
                list->findChild<QLineEdit *>("activityQuery")->setText(panes[i]);
                QTRY_VERIFY(list->findChild<QPlainTextEdit *>("activityPreview")->toPlainText().contains(panes[i]));
            }
            auto *start = list->findChild<QPushButton *>("emergencyStop");
            QTRY_VERIFY(start && start->isEnabled() && start->isVisible());
            if (!temporary) {
                auto *field = list->findChild<QLineEdit *>("activityQuery");
                list->findChild<QPushButton *>("linkedHistory")->click();
                auto *link = QApplication::activeModalWidget();
                QVERIFY(link && link->objectName() == "gentsLinked");
                QTRY_VERIFY(link->findChild<QLabel *>("gentsLinkedStatus")->text().contains("storage blocked"));
                QVERIFY(!link->findChild<QPushButton *>("gentsCheckRequest")->isEnabled());
                link->close();
                QTRY_COMPARE(QApplication::activeModalWidget(), list);
                QTest::mousePress(start, Qt::LeftButton);
                // The first signal can already have ended the live pane.
                // On the held pane, change the query but keep the same target.
                field->setText(i == 0 ? panes[1] : "Pane: " + panes[i]);
                QVERIFY(start->isEnabled());
                QTest::mouseRelease(start, Qt::LeftButton);
                QCOMPARE(QApplication::activeModalWidget(), list);
                field->setText(panes[i]);
            }
            start->click();
            QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget() != list);
            auto *dialog = QApplication::activeModalWidget();
            auto *confirm = dialog->findChild<QPushButton *>("endConfirm");
            auto *saved = dialog->findChild<QCheckBox *>("endSaved");
            auto *status = dialog->findChild<QLabel *>("endStatus");
            auto *release = dialog->findChild<QPushButton *>("stopInspect");
            QVERIFY(confirm && !confirm->isEnabled() && saved && status);
            QCOMPARE(bool(release), i == 0);
            if (release) {
                QVERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
                release->click();
            }
            QTRY_VERIFY2_WITH_TIMEOUT(saved->isEnabled(), qPrintable(status->text()), 3000);
            auto *members = dialog->findChild<QTreeWidget *>("endMembers");
            QCOMPARE(members->topLevelItemCount(), 1);
            QCOMPARE(members->topLevelItem(0)->text(0), panes[i]);
            QTRY_VERIFY(dialog->findChild<QPushButton *>("endCancel")->hasFocus());
            if (!capture.isEmpty() && i == 1)
                QVERIFY(dialog->grab().save(capture + ".emergency.png", "PNG"));
            saved->click();
            confirm->click();
            QTRY_VERIFY2_WITH_TIMEOUT(status->text().contains("does not prove exit"), qPrintable(status->text()), 3000);
            QVERIFY(status->text().contains("gentrix emergency-inspect") && status->text().contains(panes[i]));
            QCOMPARE(members->topLevelItem(0)->text(4), "Active");
            QCOMPARE(members->topLevelItem(0)->text(5), "requested");
            QVERIFY(!dialog->findChild<QWidget *>("endMap"));
            QVERIFY(!confirm->isEnabled());
            if (!capture.isEmpty() && temporary)
                QVERIFY(dialog->grab().save(capture + ".emergency-result.png", "PNG"));
            QTest::keyClick(dialog, Qt::Key_Escape);
            QTRY_COMPARE(QApplication::activeModalWidget(), list);
            QTest::keyClick(list, Qt::Key_Escape);
            QTRY_VERIFY(!QApplication::activeModalWidget());
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        }
    }

    static void explainUnavailableBack(QWidget *desk, const QString &pane, const QString &reason, const QString &privateText)
    {
        const auto modal = [] { return QApplication::activeModalWidget(); };
        auto *back = desk->findChild<QPushButton *>("navigateBack");
        QTRY_VERIFY(back->isEnabled());
        desk->findChild<QPushButton *>("searchTasks")->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "taskSearch");
        modal()->findChild<QPushButton *>("searchActions")->click();
        auto *palette = modal();
        auto *query = palette->findChild<QLineEdit *>("paletteQuery");
        query->setText("navigation.back");
        QTest::keyClick(query, Qt::Key_F1);
        QTRY_VERIFY(modal() && modal()->objectName() == "actionExplanation");
        auto *dialog = modal();
        QTRY_VERIFY(dialog->findChild<QPushButton *>("explainRefresh")->isEnabled());
        const auto text = dialog->findChild<QPlainTextEdit *>("explainDetails")->toPlainText();
        QVERIFY2(text.contains(reason), qPrintable(text + dialog->findChild<QLabel *>("explainStatus")->text()));
        QVERIFY(text.contains(pane) && text.contains("Operation ") && text.contains("read-only retained output"));
        QVERIFY(!text.contains(privateText) && !text.contains("park-review"));
        QVERIFY(dialog->findChild<QPushButton *>("explainCopy")->isEnabled() && text.contains("gentrix evidence task:"));
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_COMPARE(modal(), palette);
        QTest::keyClick(palette, Qt::Key_Escape);
        QTRY_VERIFY(modal() && modal()->objectName() == "taskSearch");
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_VERIFY(!modal());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk));
        QTRY_VERIFY(back->isEnabled());
    }

    void removeSplit()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1320, 780);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *left = desk->findChild<QWidget *>(panes[0]);
        QPointer<QWidget> right = desk->findChild<QWidget *>(panes[1]);
        auto *shell = left->findChild<QPlainTextEdit *>();
        auto *done = right->findChild<QPlainTextEdit *>();
        auto *remove = right->findChild<QToolButton *>("removeSplit");
        auto *stay = left->findChild<QToolButton *>("removeSplit");
        QTRY_VERIFY(stay && stay->isVisible() && remove && remove->isVisible());
        QTRY_VERIFY(shell->testAttribute(Qt::WA_InputMethodEnabled) && done->toPlainText().contains("retained"));
        shell->setFocus();
        QTest::keyClicks(shell, "echo unchanged");
        QTRY_VERIFY(shell->toPlainText().contains("echo unchanged"));
        QTest::mouseClick(stay, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        QTRY_VERIFY(dialog->findChild<QLabel *>("endStatus")->text().contains("blocked"));
        QVERIFY(!dialog->findChild<QPushButton *>("endConfirm")->isEnabled());
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QVERIFY(shell->testAttribute(Qt::WA_InputMethodEnabled));
        done->setFocus();
        QTest::keyClick(done, Qt::Key_X, Qt::AltModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        QTRY_VERIFY(dialog->findChild<QCheckBox *>("endSaved")->isEnabled());
        QTRY_VERIFY(dialog->findChild<QPushButton *>("endCancel")->hasFocus());
        QTest::keyClick(dialog, Qt::Key_Return);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        done->setFocus();
        QTest::keyClick(done, Qt::Key_F, Qt::ControlModifier | Qt::ShiftModifier);
        auto *find = right->findChild<QLineEdit *>("findQuery");
        QVERIFY(find);
        find->setText("17777");
        QTRY_COMPARE(done->textCursor().selectedText(), "17777");
        QTest::keyClick(find, Qt::Key_Escape);
        desk->findChild<QPushButton *>("searchTasks")->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        auto *query = dialog->findChild<QLineEdit *>("searchQuery");
        query->setText(panes[0]);
        QTRY_VERIFY(dialog->findChild<QPushButton *>("searchJump")->isEnabled());
        QTest::keyClick(query, Qt::Key_Return);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *back = desk->findChild<QPushButton *>("navigateBack");
        QTRY_VERIFY(shell->hasFocus() && back->isEnabled());
        done->setFocus();
        QVERIFY(right && right->isVisible());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".split-chrome.png", "PNG"));
        QTest::mouseClick(remove, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        auto *saved = dialog->findChild<QCheckBox *>("endSaved");
        auto *confirm = dialog->findChild<QPushButton *>("endConfirm");
        auto *status = dialog->findChild<QLabel *>("endStatus");
        QTRY_VERIFY(saved->isEnabled());
        auto *members = dialog->findChild<QTreeWidget *>("endMembers");
        QCOMPARE(members->topLevelItemCount(), 1);
        QCOMPARE(members->topLevelItem(0)->text(0), panes[1]);
        QVERIFY(members->topLevelItem(0)->text(4).contains("18"));
        auto *map = dialog->findChild<QWidget *>("endMap");
        QVERIFY(map && map->isVisible());
        auto *effect = map->findChild<QVariantAnimation *>("endTransition");
        QVERIFY(effect && effect->state() == QAbstractAnimation::Stopped);
        const auto before = map->grab().toImage();
        connect(effect, &QAbstractAnimation::stateChanged, effect, [effect](auto state) {
            if (state == QAbstractAnimation::Running) effect->pause();
        });
        QVERIFY(!confirm->isEnabled() && !dialog->findChild<QPushButton *>("stopInspect"));
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".remove.png", "PNG"));
        saved->click();
        QTest::mouseClick(confirm, Qt::LeftButton);
        QTRY_VERIFY(status->text().contains("Pane removed") && status->text().contains("Operation "));
        QCOMPARE(members->topLevelItem(0)->text(4), "Exited · 18");
        QCOMPARE(members->topLevelItem(0)->text(5), "Removed");
        QCOMPARE(effect->state(), QAbstractAnimation::Paused);
        effect->setCurrentTime(effect->duration() / 2);
        const auto halfway = map->grab().toImage();
        const QRect sibling(0, 0, before.width() / 2, before.height());
        QVERIFY(halfway != before && halfway.copy(sibling) == before.copy(sibling));
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".removed.png", "PNG"));
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(right.isNull() && !stay->isVisible());
        QVERIFY(!shell->hasFocus());
        QCOMPARE(left, desk->findChild<QWidget *>(panes[0]));
        QVERIFY(shell->testAttribute(Qt::WA_InputMethodEnabled));
        desk->findChild<QPushButton *>("searchTasks")->click();
        dialog = QApplication::activeModalWidget();
        QVERIFY(dialog);
        query = dialog->findChild<QLineEdit *>("searchQuery");
        query->setText("task:" + panes[2]);
        auto *retained = dialog->findChild<QPushButton *>("searchHistory");
        QTRY_VERIFY(retained->isVisible());
        QCOMPARE(retained->text(), "Read retained output…");
        QVERIFY(!dialog->findChild<QPushButton *>("searchJump")->isEnabled());
        QVERIFY(!dialog->findChild<QPlainTextEdit *>("retainedOutput"));
        retained->click();
        auto *evidence = QApplication::activeModalWidget();
        QVERIFY(evidence && evidence->objectName() == "routeEvidence");
        QTRY_COMPARE(evidence->findChild<QPlainTextEdit *>("retainedOutput")->toPlainText().trimmed(), "retained");
        QTest::keyClick(evidence, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QVERIFY(back->isEnabled());
        explainUnavailableBack(desk.get(), panes[1], "Pane removed", "unchanged");
        back->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        auto *facts = dialog->findChild<QLabel *>("evidenceDetails");
        auto *text = dialog->findChild<QPlainTextEdit *>("retainedOutput");
        auto *older = dialog->findChild<QPushButton *>("evidenceEarlier");
        auto *newer = dialog->findChild<QPushButton *>("evidenceLater");
        auto *screen = dialog->findChild<QPushButton *>("evidenceScreen");
        QVERIFY(text && text->isReadOnly() && facts && older && newer && screen);
        QTRY_VERIFY2_WITH_TIMEOUT(older->isEnabled(), qPrintable(facts->text()), 3000);
        QVERIFY(facts->text().contains("Exited (18)") && facts->text().contains("Pane removed · Operation"));
        QVERIFY(facts->text().contains("Gap") && newer->isEnabled());
        auto *savedPosition = dialog->findChild<QPushButton *>("evidenceSaved");
        QVERIFY(savedPosition->isVisible() && savedPosition->isEnabled());
        QCOMPARE(text->textCursor().selectedText(), "17777");
        dialog->resize(540, 480);
        QTRY_VERIFY(text->viewport()->rect().intersects(text->cursorRect()));
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".return-match.png", "PNG"));
        screen->click();
        QCOMPARE(text->toPlainText().trimmed(), "retained");
        savedPosition->click();
        QTRY_COMPARE(text->textCursor().selectedText(), "17777");
        screen->click();
        older->click();
        QTRY_VERIFY(screen->isEnabled());
        const auto page = text->toPlainText().split('\n');
        QCOMPARE(page.size(), 64);
        QVERIFY(page.first().toInt() > 17000);
        QVERIFY(!newer->isEnabled());
        older->click();
        QTRY_VERIFY(newer->isEnabled());
        QCOMPARE(text->toPlainText().section('\n', -1).toInt(), page.first().toInt() - 1);
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".removed-history.png", "PNG"));
        newer->click();
        QTRY_COMPARE(text->toPlainText().split('\n'), page);
        screen->click();
        QCOMPARE(text->toPlainText().trimmed(), "retained");
        QVERIFY(!back->isEnabled() && !desk->findChild<QPushButton *>("navigateForward")->isEnabled());
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        desk->findChild<QPushButton *>("openActivity")->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        dialog->findChild<QLineEdit *>("activityQuery")->setText(panes[1]);
        auto *preview = dialog->findChild<QPlainTextEdit *>("activityPreview");
        QTRY_VERIFY(preview->toPlainText().contains("Pane removed"));
        QVERIFY(preview->toPlainText().contains("Exited (18)"));
        QVERIFY(!dialog->findChild<QPushButton *>("activityJump")->isEnabled());
        QVERIFY(!dialog->findChild<QPushButton *>("activityObserver")->isEnabled());
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".removed-activity.png", "PNG"));
        auto *output = dialog->findChild<QPushButton *>("activityOutput");
        QVERIFY(output && output->isVisible() && output->isEnabled());
        output->click();
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget() != dialog);
        auto *history = QApplication::activeModalWidget();
        QTRY_COMPARE(history->findChild<QPlainTextEdit *>("retainedOutput")->toPlainText().trimmed(), "retained");
        QVERIFY(!history->findChild<QPushButton *>("evidenceSaved")->isVisible());
        QTest::keyClick(history, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
        QVERIFY(preview->toPlainText().contains(panes[1]));
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        shell->setFocus();
        QTest::keyClicks(shell, "-draft > proof");
        QTest::keyClick(shell, Qt::Key_Return);
        QTRY_VERIFY(shell->toPlainText().count("gx-ready>") >= 2);
    }

    void buildAdmission()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1200, 720);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *editor = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(editor->testAttribute(Qt::WA_InputMethodEnabled));
        editor->setFocus();
        QTest::keyClicks(editor, "guarded");
        QTRY_VERIFY(editor->toPlainText().contains("guarded"));
        auto reader = makeDesk({}, true);
        reader->show();
        auto *live = desk->findChild<PressureNotice *>();
        auto *observer = reader->findChild<PressureNotice *>();
        QTRY_VERIFY(live && live->current() && observer && observer->current());
        const auto deferred = [](PressureNotice *watch) { return watch->report()["builds"].toObject()["deferred"].toBool(); };
        auto modal = [] { return QApplication::activeModalWidget(); };
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        live->inspect(desk.get());
        QTRY_VERIFY(modal() && modal()->objectName() == "pressureWarnings");
        auto *change = modal()->findChild<QPushButton *>("buildAdmission");
        QVERIFY(change && change->isVisible() && change->isEnabled());
        QCOMPARE(change->text(), "Defer new builds");
        change->click();
        QVERIFY(!change->isEnabled());
        QTRY_VERIFY(deferred(live) && deferred(observer) && change->isEnabled());
        QCOMPARE(change->text(), "Allow new builds");
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) QVERIFY(modal()->grab().save(capture + ".build-gate.png", "PNG"));
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_VERIFY(!modal());
        QVERIFY(live->isVisible() && observer->isVisible());
        reader->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(reader.get()));
        observer->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "pressureWarnings");
        QVERIFY(modal()->findChild<QLabel *>("buildPolicy")->text().contains("deferred"));
        QVERIFY(!modal()->findChild<QPushButton *>("buildAdmission")->isVisible());
        QVERIFY(!modal()->findChild<QPushButton *>("pressureReviewStop")->isVisible());
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_VERIFY(!modal());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        live->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "pressureWarnings");
        change = modal()->findChild<QPushButton *>("buildAdmission");
        QCOMPARE(change->text(), "Allow new builds");
        change->click();
        QTRY_VERIFY(!deferred(live) && !deferred(observer) && change->isEnabled());
        QCOMPARE(live->isVisible(), !live->report()["alerts"].toArray().isEmpty());
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_VERIFY(!modal());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        editor->setFocus();
        QTRY_VERIFY(editor->hasFocus() && editor->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(editor, "-draft");
        QTRY_VERIFY(editor->toPlainText().contains("guarded-draft"));
    }

    void pressureStop()
    {
        const auto target = QJsonDocument::fromJson(panes[3].toUtf8()).object();
        const auto owner = target["instance"].toObject();
        const auto run = target["run"].toString();
        auto desk = makeDesk({}, false);
        desk->resize(1320, 760);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[2]));
        auto *origin = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        auto *leaf = desk->findChild<QWidget *>(panes[2]);
        auto *editor = leaf->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled) && editor->testAttribute(Qt::WA_InputMethodEnabled));
        origin->setFocus();
        QTest::keyClicks(origin, "echo sibling");
        QTRY_VERIFY(origin->toPlainText().contains("echo sibling"));
        auto *watch = desk->findChild<PressureNotice *>();
        QTRY_VERIFY(watch && watch->current());
        // Feed a controlled episode into the actual workspace; process
        // inspection, writer release, approval and exit are all live.
        const auto base = watch->report()["revision"].toString().toULongLong();
        const auto update = [&](int revision, QJsonArray members) {
            QJsonObject group{{"device", "9"}, {"inode", "43"}, {"keeper", false}, {"runs", members}};
            QJsonObject reason{{"signal", "max"}, {"phase", members.isEmpty() ? "unknown" : "critical"}, {"sinceMs", "1000"}};
            QJsonObject alert{{"group", group}, {"openedMs", "7000"}, {"critical", true}, {"reasons", QJsonArray{reason}}};
            return watch->receive(owner, {{"instance", owner}, {"revision", QString::number(base + revision)},
                {"sampledMs", QString::number(8000 + revision * 2000)}, {"alerts", QJsonArray{alert}}});
        };
        const QString absent(32, 'b');
        QVERIFY(update(1, {absent, run}));
        QVERIFY(origin->hasFocus());
        watch->click();
        auto modal = [] { return QApplication::activeModalWidget(); };
        QTRY_VERIFY(modal() && modal()->objectName() == "pressureWarnings");
        auto *warning = modal();
        auto *runs = warning->findChild<QComboBox *>("pressureRuns");
        auto *review = warning->findChild<QPushButton *>("pressureReviewStop");
        QVERIFY(review && review->isVisible() && !review->isEnabled());
        runs->setCurrentIndex(0);
        review->click();
        QCOMPARE(modal(), warning);
        QVERIFY(warning->findChild<QLabel *>("pressureState")->text().contains("No signal sent"));
        QVERIFY(editor->testAttribute(Qt::WA_InputMethodEnabled));
        for (int pass = 0; pass < 3; ++pass) {
            runs->setCurrentText(run);
            QVERIFY(review->isEnabled());
            review->click();
            QTRY_VERIFY(modal() && modal()->objectName() == "endDialog");
            auto *dialog = modal();
            auto *inspect = dialog->findChild<QPushButton *>("stopInspect");
            auto *cancel = dialog->findChild<QPushButton *>("endCancel");
            auto *confirm = dialog->findChild<QPushButton *>("endConfirm");
            auto *saved = dialog->findChild<QCheckBox *>("endSaved");
            auto *state = dialog->findChild<QLabel *>("endStatus");
            QVERIFY(inspect && inspect->isEnabled() && !confirm->isEnabled());
            if (!pass) {
                QTest::keyClick(cancel, Qt::Key_Return);
                QTRY_COMPARE(modal(), warning);
                QVERIFY(editor->testAttribute(Qt::WA_InputMethodEnabled));
                continue;
            }
            inspect->click();
            QTRY_VERIFY(saved->isEnabled());
            auto *members = dialog->findChild<QTreeWidget *>("endMembers");
            QCOMPARE(members->topLevelItemCount(), 1);
            QCOMPARE(members->topLevelItem(0)->text(0), panes[2]);
            saved->click();
            if (pass == 1) {
                QVERIFY(update(2, {}));
                QVERIFY(!review->isEnabled());
                QVERIFY(update(3, {run}));
                QVERIFY(!review->isEnabled());
                confirm->click();
                QVERIFY(state->text().contains("No signal sent"));
            } else {
                QVERIFY(update(4, {run, absent}));
                confirm->click();
                QTRY_VERIFY(state->text().contains("does not prove exit"));
                QCOMPARE(members->topLevelItem(0)->text(4), "Active");
                QCOMPARE(members->topLevelItem(0)->text(5), "requested");
            }
            cancel->click();
            QTRY_COMPARE(modal(), warning);
        }
        QTest::keyClick(warning, Qt::Key_Escape);
        QTRY_VERIFY(!modal());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        origin->setFocus();
        QTest::keyClicks(origin, "-alive > proof");
        QTest::keyClick(origin, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("proof"));
    }

    void stopJob()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        desk->resize(1320, 760);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[2]));
        auto *origin = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        auto *leaf = desk->findChild<QWidget *>(panes[2]);
        auto *target = leaf->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled) && target->testAttribute(Qt::WA_InputMethodEnabled));
        origin->setFocus();
        QTest::keyClicks(origin, "echo sibling");
        QTRY_VERIFY(origin->toPlainText().contains("echo sibling"));
        target->setFocus();
        QTest::keyClicks(target, "private");
        QTRY_COMPARE(target->document()->firstBlock().text(), "private");
        auto *action = leaf->findChild<QAction *>("stopFromPane");
        QVERIFY(action && action->isEnabled());
        QWidget *dialog = nullptr;
        QPushButton *inspect = nullptr, *confirm = nullptr, *cancel = nullptr;
        QLabel *status = nullptr;
        QCheckBox *saved = nullptr;
        const auto open = [&] {
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            const QPoint point(6, 6);
            QContextMenuEvent event(QContextMenuEvent::Keyboard, point, target->viewport()->mapToGlobal(point));
            QApplication::sendEvent(target->viewport(), &event);
            auto *menu = qobject_cast<QMenu *>(QApplication::activePopupWidget());
            QVERIFY(menu && menu->actions().contains(action));
            menu->setActiveAction(action);
            QTest::keyClick(menu, Qt::Key_Return);
            QTRY_VERIFY(QApplication::activeModalWidget());
            dialog = QApplication::activeModalWidget();
            inspect = dialog->findChild<QPushButton *>("stopInspect");
            cancel = dialog->findChild<QPushButton *>("endCancel");
            confirm = dialog->findChild<QPushButton *>("endConfirm");
            saved = dialog->findChild<QCheckBox *>("endSaved");
            status = dialog->findChild<QLabel *>("endStatus");
            QTRY_VERIFY(cancel && cancel->hasFocus() && cancel->isDefault());
            QVERIFY(inspect && inspect->isEnabled() && !confirm->isEnabled() && !saved->isEnabled());
        };
        open();
        QTest::keyClick(cancel, Qt::Key_Return);
        QTRY_VERIFY(!QApplication::activeModalWidget() && target->testAttribute(Qt::WA_InputMethodEnabled));
        open();
        inspect->click();
        QTRY_VERIFY_WITH_TIMEOUT(saved->isEnabled() || cancel->text() == "Close", 3000);
        if (panes[0] == "denied") {
            QVERIFY2(status->text().contains("blocked"), qPrintable(status->text()));
            QVERIFY(!saved->isEnabled() && !confirm->isEnabled());
            cancel->click();
            return;
        }
        QVERIFY2(saved->isEnabled(), qPrintable(status->text()));
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget() && !target->testAttribute(Qt::WA_InputMethodEnabled));
        auto *resume = leaf->findChild<QPushButton *>("resumeInput");
        QTRY_VERIFY(resume->isVisible() && resume->isEnabled());
        resume->click();
        QTRY_VERIFY(target->testAttribute(Qt::WA_InputMethodEnabled));
        open();
        inspect->click();
        QTRY_VERIFY(saved->isEnabled());
        auto *members = dialog->findChild<QTreeWidget *>("endMembers");
        QCOMPARE(members->topLevelItemCount(), 1);
        QCOMPARE(members->topLevelItem(0)->text(0), panes[2]);
        QVERIFY(members->topLevelItem(0)->text(1).endsWith("/cat"));
        if (!capture.isEmpty() && panes[0] == "approved")
            QVERIFY(dialog->grab().save(capture + ".stop-job.png", "PNG"));
        saved->click();
        QVERIFY(confirm->isEnabled());
        if (panes[0] == "disconnect") {
            QFile notify;
            QVERIFY(notify.open(stdout, QIODevice::WriteOnly));
            notify.write("review-ready\n");
            notify.flush();
            QTRY_VERIFY(QFile::exists("node-stopped"));
        } else if (panes[0] == "stale") {
            QProcess writer;
            writer.start(QCoreApplication::applicationDirPath() + "/gentrix", {"send", panes[2]});
            writer.write("-change");
            writer.closeWriteChannel();
            QVERIFY(writer.waitForFinished(3000) && !writer.exitCode());
            QTRY_VERIFY(target->toPlainText().contains("private-change"));
        }
        confirm->click();
        QTRY_VERIFY(cancel->isEnabled() && status->text().contains("Operation "));
        QVERIFY(!confirm->isEnabled());
        if (panes[0] == "disconnect") {
            QVERIFY(status->text().contains("result unknown"));
        } else if (panes[0] == "stale") {
            QVERIFY(status->text().contains("Stop refused"));
        } else {
            QVERIFY(status->text().contains("does not prove exit") && status->text().contains("stays open"));
            QCOMPARE(members->topLevelItem(0)->text(4), "Active");
            QCOMPARE(members->topLevelItem(0)->text(5), "requested");
            QVERIFY(!dialog->findChild<QWidget *>("endMap"));
        }
        cancel->click();
        if (panes[0] != "approved")
            return;
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(leaf->isVisible() && origin->testAttribute(Qt::WA_InputMethodEnabled));
        origin->setFocus();
        QTest::keyClicks(origin, "-alive > proof");
        QTest::keyClick(origin, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("proof"));
        QCOMPARE(target->document()->firstBlock().text(), "private");
    }

    void shelfEnd()
    {
        const auto partial = endReport({{"hold", QJsonObject{{"operation", panes[4]}}},
                                        {"stops", QJsonArray{QJsonObject{{"state", "requested"}}, QJsonObject{{"state", "unknown"}},
                                                             QJsonObject{{"state", "blocked"}}}}});
        QVERIFY(!partial.ended && partial.text.contains("remains parked") && partial.text.contains("Unknown: 1") &&
                partial.text.contains("Blocked: 1") && partial.text.contains("does not prove exit"));
        auto desk = makeDesk({}, false);
        desk->resize(1260, 820);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *shelf = desk->findChild<QPushButton *>("parkedShelf");
        QWidget *dialog = nullptr;
        QPushButton *cancel = nullptr, *confirm = nullptr;
        QCheckBox *saved = nullptr;
        QLabel *status = nullptr;
        QVariantAnimation *effect = nullptr;
        QWidget *map = nullptr;
        const auto review = [&] {
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            QTRY_VERIFY(shelf && shelf->isVisible() && shelf->isEnabled());
            QTest::mouseClick(shelf, Qt::LeftButton);
            QTRY_VERIFY(QApplication::activeModalWidget());
            auto *end = QApplication::activeModalWidget()->findChild<QPushButton *>("shelfEnd");
            QTRY_VERIFY(end && end->isEnabled());
            end->setFocus();
            QTest::keyClick(end, Qt::Key_Return);
            QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "endDialog");
            dialog = QApplication::activeModalWidget();
            cancel = dialog->findChild<QPushButton *>("endCancel");
            confirm = dialog->findChild<QPushButton *>("endConfirm");
            saved = dialog->findChild<QCheckBox *>("endSaved");
            status = dialog->findChild<QLabel *>("endStatus");
            QVERIFY(cancel && confirm && saved && status && !confirm->isEnabled());
            QTRY_VERIFY(cancel->hasFocus() && cancel->isDefault());
            map = dialog->findChild<QWidget *>("endMap");
            QVERIFY(map && map->isVisible() && map->testAttribute(Qt::WA_TransparentForMouseEvents));
            QVERIFY(QAccessible::queryAccessibleInterface(map)->state().invisible);
            effect = map->findChild<QVariantAnimation *>("endTransition");
            QVERIFY(effect && effect->state() == QAbstractAnimation::Stopped);
            connect(effect, &QAbstractAnimation::stateChanged, effect, [effect](auto state) {
                if (state == QAbstractAnimation::Running) effect->pause();
            });
        };
        review();
        if (panes[0] == "denied") {
            QTRY_VERIFY(status->text().contains("blocked"));
            QVERIFY(!saved->isEnabled() && !confirm->isEnabled());
            QTest::mouseClick(cancel, Qt::LeftButton);
            return;
        }
        QTRY_VERIFY(saved->isEnabled());
        auto *members = dialog->findChild<QTreeWidget *>("endMembers");
        QCOMPARE(members->topLevelItemCount(), 2);
        QCOMPARE(members->topLevelItem(0)->text(0), panes[1]);
        QCOMPARE(members->topLevelItem(1)->text(0), panes[2]);
        QVERIFY(members->topLevelItem(0)->text(1).endsWith("/cat"));
        QVERIFY(members->topLevelItem(1)->text(4).contains("23"));
        QVERIFY(status->text().contains("1 active · 1 exited"));
        QSignalSpy canceled(effect, &QAbstractAnimation::stateChanged);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".end.png", "PNG"));
        QTest::keyClick(cancel, Qt::Key_Return);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        QVERIFY(canceled.isEmpty());
        review();
        QTRY_VERIFY(saved->isEnabled());
        const auto before = map->grab().toImage();
        QTest::keyClick(saved, Qt::Key_Space);
        QCOMPARE(effect->state(), QAbstractAnimation::Stopped);
        QVERIFY(confirm->isEnabled());
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".end-checked.png", "PNG"));
        if (panes[0] == "disconnect") {
            QFile notify;
            QVERIFY(notify.open(stdout, QIODevice::WriteOnly));
            notify.write("review-ready\n");
            notify.flush();
            QTRY_VERIFY(QFile::exists("node-stopped"));
        }
        if (panes[0] == "stale") {
            QProcess other;
            other.start(QCoreApplication::applicationDirPath() + "/gentrix", {"recover", panes[3], "3", panes[4]});
            QVERIFY(other.waitForFinished(4000));
            QCOMPARE(other.exitCode(), 0);
        }
        QTest::mouseClick(confirm, Qt::LeftButton);
        QVERIFY(!confirm->isEnabled());
        QTRY_VERIFY(cancel->isEnabled() && status->text().contains("Operation "));
        if (panes[0] == "disconnect") {
            QVERIFY(status->text().contains("result unknown") && !confirm->isEnabled());
            QCOMPARE(effect->state(), QAbstractAnimation::Stopped);
            QCOMPARE(map->grab().toImage(), before);
            QTest::mouseClick(cancel, Qt::LeftButton);
            QVERIFY(shelf->isVisible());
            return;
        }
        if (panes[0] == "stale") {
            QVERIFY(status->text().contains("End refused"));
            QCOMPARE(effect->state(), QAbstractAnimation::Stopped);
            QCOMPARE(map->grab().toImage(), before);
        } else {
            members = dialog->findChild<QTreeWidget *>("endMembers");
            QCOMPARE(members->topLevelItem(0)->text(4), "Active");
            QCOMPARE(members->topLevelItem(1)->text(4), "Exited · 23");
            QCOMPARE(members->topLevelItem(0)->text(5), "requested");
            QCOMPARE(members->topLevelItem(1)->text(5), "exited");
            QVERIFY(status->text().contains("does not prove exit") && status->text().contains("Already exited: 1"));
            const auto mode = desk->findChild<DeskScene *>("deskScene")->effectiveMotion();
            if (mode == "Still") {
                QCOMPARE(effect->state(), QAbstractAnimation::Stopped);
            } else {
                QCOMPARE(effect->state(), QAbstractAnimation::Paused);
                if (mode == "Subtle") QCOMPARE(effect->duration(), 95);
                effect->setCurrentTime(effect->duration() / 2);
                if (!capture.isEmpty())
                    QVERIFY(dialog->grab().save(capture + ".ended-" + mode + ".png", "PNG"));
            }
            QVERIFY(before != map->grab().toImage());
            desk->findChild<DeskScene *>("deskScene")->configure({{"motion", "Still"}});
            QCOMPARE(effect->state(), QAbstractAnimation::Stopped);
        }
        QTest::mouseClick(cancel, Qt::LeftButton);
        QTRY_VERIFY(!shelf->isVisible());
    }

    void directPlacement()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1360, 800);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *source = desk->findChild<QWidget *>(panes[0]);
        auto *target = desk->findChild<QWidget *>(panes[1]);
        auto *grip = source->findChild<QToolButton *>("paneGrip");
        auto *shell = source->findChild<QPlainTextEdit *>();
        auto *tab = desk->findChild<QWidget *>("tabs")->findChild<QPushButton *>();
        QVERIFY(grip && shell && tab);
        QTRY_VERIFY(grip->isEnabled() && shell->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(shell, "echo $$ drag-");
        QTRY_VERIFY(shell->toPlainText().contains("drag-"));
        QTest::mouseClick(grip, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        QCOMPARE(dialog->findChild<QComboBox *>("arrangeChoice")->currentData().toString(), QString("place"));
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(shell->hasFocus());
        const auto point = [grip, target](double x, double y) {
            return grip->mapFromGlobal(target->mapToGlobal(QPoint(int(target->width() * x), int(target->height() * y))));
        };
        auto marker = [&desk] { return desk->findChild<QLabel *>("dropCell"); };
        auto split = [source] { return qobject_cast<QSplitter *>(source->parentWidget()); };
        auto start = [grip] { QTest::mousePress(grip, Qt::LeftButton); };
        auto drag = [grip](QPoint pos) { QTest::mouseMove(grip, pos); };
        auto release = [grip](QPoint pos) { QTest::mouseRelease(grip, Qt::LeftButton, {}, pos); };
        start();
        drag(point(.5, .5));
        QTRY_VERIFY(marker() && marker()->isVisible());
        QCOMPARE(marker()->text(), QString("Swap panes"));
        QCOMPARE(marker()->size(), target->size());
        auto *outline = desk->findChild<QWidget *>("dragSource");
        QVERIFY(outline && outline->isVisible() && outline->size() == source->size());
        drag(point(.1, .5));
        QCOMPARE(marker()->text(), QString("Place left"));
        QCOMPARE(marker()->width(), target->width() / 2);
        drag(point(.9, .5));
        QCOMPARE(marker()->text(), QString("Place right"));
        drag(point(.5, .9));
        QCOMPARE(marker()->text(), QString("Place below"));
        drag(point(.5, .1));
        QCOMPARE(marker()->text(), QString("Place above"));
        QCOMPARE(marker()->height(), target->height() / 2);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".drop.png", "PNG"));
        QTest::keyClick(grip, Qt::Key_Escape);
        QVERIFY(!marker() && shell->hasFocus());
        release(point(.5, .1));
        for (auto event : {QEvent::UngrabMouse, QEvent::TouchCancel, QEvent::WindowDeactivate}) {
            start();
            drag(point(.5, .5));
            QVERIFY(marker());
            QEvent cancel(event);
            QApplication::sendEvent(grip, &cancel);
            QVERIFY(!marker());
            release(point(.5, .5));
        }
        start();
        drag(point(.5, .5));
        release(point(.1, .5)); // different from the last pictured cell
        QVERIFY(!marker() && grip->isEnabled());
        start();
        drag(point(.5, .5));
        drag(grip->rect().center());
        QVERIFY(marker() && !marker()->isVisible());
        release(grip->rect().center());
        QVERIFY(!marker() && grip->isEnabled() && !QApplication::activeModalWidget());
        QCOMPARE(split()->widget(0), source);
        start();
        drag(point(.5, .5));
        release(point(.5, .5));
        QTRY_VERIFY(grip->isEnabled() && split()->widget(0) == target);
        QVERIFY(shell->hasFocus());
        start();
        drag(point(.5, .1));
        release(point(.5, .1));
        QTRY_VERIFY(grip->isEnabled() && split()->orientation() == Qt::Vertical);
        QCOMPARE(split()->widget(0), source);
        QVERIFY(shell->hasFocus());
        start();
        drag(point(.5, .5));
        QVERIFY(marker() && marker()->isVisible());
        QProcess other;
        other.start(QCoreApplication::applicationDirPath() + "/gentrix", {"arrange", tabId(tab), "4", "rotate"});
        QVERIFY(other.waitForFinished(3000));
        QCOMPARE(other.exitCode(), 0);
        release(point(.5, .5));
        QTRY_VERIFY(grip->isEnabled() && split()->orientation() == Qt::Horizontal);
        QCOMPARE(split()->widget(0), target);
        QVERIFY(shell->hasFocus());
        QTest::keyClicks(shell, "intact > drop-result");
        QTest::keyClick(shell, Qt::Key_Return);
        QTRY_VERIFY(shell->toPlainText().count("gx-ready>") >= 2);
    }

    void rearrangeExisting()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1440, 920);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[2]));
        auto *a = desk->findChild<QWidget *>(panes[0]);
        auto *b = desk->findChild<QWidget *>(panes[1]);
        auto *c = desk->findChild<QWidget *>(panes[2]);
        auto *shell = c->findChild<QPlainTextEdit *>();
        auto *held = a->findChild<QPlainTextEdit *>();
        auto *rail = desk->findChild<QListWidget *>("spaceList");
        auto *tab = desk->findChild<QWidget *>("tabs")->findChild<QPushButton *>();
        auto *action = tab->findChild<QAction *>("arrangePanes");
        QVERIFY(a && b && c && held && shell && rail && action);
        QTRY_VERIFY(action->isEnabled() && held->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(shell->testAttribute(Qt::WA_InputMethodEnabled) && shell->toPlainText().contains("gx-ready>"));
        held->setFocus();
        QTest::keyClicks(held, "keep");
        QTRY_VERIFY(held->toPlainText().startsWith("keep"));
        QTest::keyClick(held, Qt::Key_S, Qt::ControlModifier | Qt::ShiftModifier);
        auto selection = held->textCursor();
        selection.setPosition(0);
        selection.setPosition(4, QTextCursor::KeepAnchor);
        held->setTextCursor(selection);
        shell->setFocus();
        QVERIFY(shell->hasFocus());
        QTest::keyClicks(shell, "echo $$ original-");
        QTRY_VERIFY2(shell->toPlainText().contains("original-"),
                     qPrintable(shell->accessibleDescription() + " · " + shell->toPlainText().left(80)));
        auto branch = [](QWidget *leaf) { return qobject_cast<QSplitter *>(leaf->parentWidget()); };
        auto share = [](QSplitter *split) {
            auto sizes = split->sizes();
            return double(sizes[0]) / (sizes[0] + sizes[1]);
        };
        auto map = [tab] { return tab->icon().pixmap(36, 24).toImage(); };
        auto leader = [shell](Qt::Key key) {
            QTest::keyClick(shell, Qt::Key_Space, Qt::ControlModifier);
            QTest::keyClick(shell, key);
        };
        auto *columns = branch(a), *rows = branch(b);
        QVERIFY(columns && rows);
        columns->setSizes({580, 420});
        rows->setSizes({410, 590});
        const double left = share(columns), top = share(rows);
        const auto original = columns->sizes();
        QTest::keyClick(shell, Qt::Key_F6);
        QTest::keyClick(tab, Qt::Key_A);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        QCOMPARE(dialog->objectName(), QString("arrangeDialog"));
        auto *apply = dialog->findChild<QPushButton *>("arrangeApply");
        QVERIFY(apply && dialog->findChild<QPushButton *>("arrangeCancel")->isDefault());
        QTRY_VERIFY(apply->isEnabled());
        auto *choice = dialog->findChild<QComboBox *>("arrangeChoice");
        choice->setCurrentIndex(choice->findData("undo"));
        QVERIFY(!apply->isEnabled());
        QTRY_VERIFY(dialog->findChild<QLabel *>("arrangeStatus")->text().contains("No shared arrangement to undo"));
        QVERIFY(!apply->isEnabled());
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(shell->hasFocus());
        QCOMPARE(columns->sizes(), original);
        QCOMPARE(branch(a), columns);

        leader(Qt::Key_R);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        apply = dialog->findChild<QPushButton *>("arrangeApply");
        QTRY_VERIFY(apply && apply->isEnabled());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".rotate.png", "PNG"));
        QTest::mouseClick(apply, Qt::LeftButton);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(branch(a)->orientation() == Qt::Vertical && action->isEnabled());
        QCOMPARE(branch(a)->widget(0), a);
        QCOMPARE(branch(c)->widget(0), c);
        QCOMPARE(branch(c)->widget(1), b);
        QTRY_VERIFY(shell->hasFocus());
        QVERIFY(qAbs(share(branch(a)) - left) < 0.015);
        QVERIFY2(qAbs(share(branch(c)) - (1.0 - top)) < 0.015,
                 qPrintable(QString("Expected %1, actual %2 of %3 px; child minima %4 and %5")
                     .arg(1.0 - top).arg(share(branch(c))).arg(branch(c)->width())
                     .arg(c->minimumSizeHint().width()).arg(b->minimumSizeHint().width())));
        QCOMPARE(map(), rail->currentItem()->icon().pixmap(36, 24).toImage());
        const auto rotated = map();

        action->trigger();
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        choice = dialog->findChild<QComboBox *>("arrangeChoice");
        auto *target = dialog->findChild<QComboBox *>("arrangeTarget");
        apply = dialog->findChild<QPushButton *>("arrangeApply");
        QVERIFY(choice && target && apply);
        QCOMPARE(target->findData(panes[2]), -1);
        choice->setCurrentIndex(choice->findData("swap"));
        target->setCurrentIndex(target->findData(panes[0]));
        QTRY_VERIFY(apply->isEnabled());
        QTest::mouseClick(apply, Qt::LeftButton);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(branch(c)->orientation() == Qt::Vertical && action->isEnabled());
        QCOMPARE(branch(c)->widget(0), c);
        QCOMPARE(branch(a)->widget(0), a);
        QCOMPARE(branch(a)->widget(1), b);
        QVERIFY(qAbs(share(branch(c)) - left) < 0.015);
        QVERIFY(qAbs(share(branch(a)) - (1.0 - top)) < 0.015);
        QVERIFY(rotated != map());
        QCOMPARE(map(), rail->currentItem()->icon().pixmap(36, 24).toImage());
        QVERIFY(shell->hasFocus());
        const auto geometry = [&] {
            QList<QRect> result;
            for (auto *leaf : {a, b, c})
                result.append(QRect(leaf->mapTo(desk.get(), QPoint()), leaf->size()));
            return result;
        };
        const auto swapped = geometry();

        action->trigger();
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        choice = dialog->findChild<QComboBox *>("arrangeChoice");
        target = dialog->findChild<QComboBox *>("arrangeTarget");
        auto *side = dialog->findChild<QComboBox *>("arrangeSide");
        apply = dialog->findChild<QPushButton *>("arrangeApply");
        choice->setCurrentIndex(choice->findData("place"));
        target->setCurrentIndex(target->findData(panes[1]));
        side->setCurrentIndex(side->findData("below"));
        QVERIFY(!apply->isEnabled());
        QTRY_VERIFY(apply->isEnabled());
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".place.png", "PNG"));
        QTest::mouseClick(apply, Qt::LeftButton);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(branch(c)->widget(1) == c && action->isEnabled());
        QCOMPARE(branch(c)->widget(0), b);
        QCOMPARE(branch(a)->widget(0), a);
        QVERIFY(qAbs(share(branch(a)) - (1.0 - top)) < 0.015);
        QVERIFY(shell->hasFocus());
        // Both the removed parent and the new nested fork have private,
        // deliberately unbalanced sizes that must survive the round trip.
        branch(c)->setSizes({370, 630});
        const auto placed = geometry();
        QString source;
        enum { CancelUndo, Undo, Redo, StaleUndo };
        for (auto step : {CancelUndo, Undo, Redo, StaleUndo}) {
            const bool redo = step == Redo;
            if (redo || step == StaleUndo) {
                leader(Qt::Key_Z);
                QVERIFY(!a->isVisible() && shell->isVisible());
            }
            QTest::keyClick(shell, Qt::Key_F6);
            QTest::keyClick(tab, Qt::Key_A);
            QTRY_VERIFY(QApplication::activeModalWidget());
            dialog = QApplication::activeModalWidget();
            choice = dialog->findChild<QComboBox *>("arrangeChoice");
            apply = dialog->findChild<QPushButton *>("arrangeApply");
            auto *status = dialog->findChild<QLabel *>("arrangeStatus");
            choice->setCurrentIndex(choice->findData(redo ? "redo" : "undo"));
            QVERIFY(!apply->isEnabled() && !apply->isDefault());
            QVERIFY(!dialog->findChild<QComboBox *>("arrangeTarget")->isEnabled());
            QVERIFY(!dialog->findChild<QComboBox *>("arrangeSide")->isEnabled());
            QTRY_VERIFY2(apply->isEnabled(), qPrintable(status->text()));
            QVERIFY(status->text().contains(redo ? "Undo: 2 · Redo: 1" : "Undo: 3 · Redo: 0"));
            const auto operation = status->text().section("Original operation: ", 1).section('\n', 0, 0);
            if (step == CancelUndo) {
                source = operation;
                QCOMPARE(source.size(), 32);
                if (!capture.isEmpty())
                    QVERIFY(dialog->grab().save(capture + ".arrange-undo.png", "PNG"));
                QTest::keyClick(dialog, Qt::Key_Return);
            } else {
                QCOMPARE(operation, source);
                if (step == StaleUndo) {
                    QProcess other;
                    other.start(QCoreApplication::applicationDirPath() + "/gentrix",
                                {"arrange", tabId(tab), "8", "rotate"});
                    QVERIFY(other.waitForFinished(3000));
                    QCOMPARE(other.exitCode(), 0);
                }
                QTest::mouseClick(apply, Qt::LeftButton);
            }
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            if (step == StaleUndo)
                QTRY_VERIFY(branch(c)->orientation() == Qt::Horizontal && action->isEnabled());
            else
                QTRY_VERIFY(branch(c)->widget(step == Undo ? 0 : 1) == c && action->isEnabled());
            QTRY_VERIFY(shell->hasFocus() && shell->testAttribute(Qt::WA_InputMethodEnabled));
            if (redo || step == StaleUndo) {
                QVERIFY(!a->isVisible());
                QTest::keyClick(shell, Qt::Key_Escape);
                QTRY_VERIFY(a->isVisible() && b->isVisible());
            }
            if (step != StaleUndo)
                QCOMPARE(geometry(), step == Undo ? swapped : placed);
        }
        QCOMPARE(held->textCursor().selectedText(), QString("keep"));
        QCOMPARE(c->findChild<QPlainTextEdit *>(), shell);
        QTest::keyClicks(shell, "draft > moved");
        QTest::keyClick(shell, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("moved"));
        QTRY_VERIFY(shell->toPlainText().count("gx-ready>") >= 2);
    }

    void terminalBindings()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1380, 760);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes.last()));
        auto terminal = [&](int i) { return desk->findChild<QWidget *>(panes[i])->findChild<QPlainTextEdit *>(); };
        auto *a = terminal(0), *right = terminal(1), *below = terminal(2), *second = terminal(3);
        auto *hint = desk->findChild<QLabel *>("keyboardHelp");
        QVERIFY(a && right && below && second && hint);
        QTRY_VERIFY(a->hasFocus() && a->testAttribute(Qt::WA_InputMethodEnabled) && a->toPlainText().contains("READY"));
        QTRY_VERIFY(right->testAttribute(Qt::WA_InputMethodEnabled) && below->testAttribute(Qt::WA_InputMethodEnabled));
        auto leader = [](QWidget *target) { QTest::keyClick(target, Qt::Key_B, Qt::ControlModifier); };
        auto chord = [leader](QWidget *target, Qt::Key key) {
            leader(target);
            QTest::keyClick(target, key);
        };
        const auto normal = hint->text();
        auto *guide = desk->findChild<QLabel *>("leaderGuide");
        QVERIFY(guide && !guide->isVisible());
        QTest::keyPress(a, Qt::Key_B, Qt::ControlModifier);
        QTest::keyClick(a, Qt::Key_Z);
        QVERIFY(guide->isVisible() && right->isVisible());
        QTest::keyRelease(a, Qt::Key_B, Qt::ControlModifier);
        QVERIFY(guide->text().contains("pane.next") && guide->text().contains("split.right"));
        QVERIFY(hint->text().contains("Leader Ctrl+B"));
        QVERIFY(hint->accessibleDescription().contains("split.right"));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".keys.png", "PNG"));
        leader(a);
        QTRY_VERIFY(a->toPlainText().contains("READY02"));
        QVERIFY(!guide->isVisible());
        QKeyEvent held(QEvent::KeyPress, Qt::Key_B, Qt::ControlModifier, {}, true);
        QApplication::sendEvent(a, &held);
        QVERIFY(!guide->isVisible());
        QCOMPARE(hint->text(), normal);
        chord(a, Qt::Key_Q);
        QVERIFY(hint->text().contains("Unbound"));
        chord(a, Qt::Key_F);
        auto *files = desk->findChild<QPushButton *>("files");
        auto *changes = desk->findChild<QPushButton *>("changes");
        auto *panel = desk->findChild<QWidget *>("changesPanel");
        QVERIFY(panel && files->isChecked() && panel->isAncestorOf(QApplication::focusWidget()));
        auto *hidden = panel->findChild<QCheckBox *>("filesHidden");
        QTRY_VERIFY(hidden->hasFocus());
        auto *reason = panel->findChild<QLabel *>("changesSource");
        QVERIFY(reason && reason->text().contains("No saved project"));
        QTRY_VERIFY(reason->width() > 100 && reason->height() >= reason->heightForWidth(reason->width()));
        leader(hidden);
        QVERIFY(guide->isVisible() && guide->text().contains("files.open") && guide->text().contains("review.open"));
        QVERIFY(!guide->text().contains("split.right"));
        if (!capture.isEmpty()) QVERIFY(desk->grab().save(capture + ".project-keys.png", "PNG"));
        QTest::keyClick(hidden, Qt::Key_Escape);
        QVERIFY(!guide->isVisible() && files->isChecked());
        chord(hidden, Qt::Key_C);
        QVERIFY(hint->text().contains("Not an inspector shortcut") && hidden->hasFocus());
        leader(hidden);
        QInputMethodEvent composing("に", {});
        QApplication::sendEvent(hidden, &composing);
        QVERIFY(!guide->isVisible());
        QTest::keyClick(hidden, Qt::Key_G, Qt::AltModifier);
        QInputMethodEvent finished;
        QApplication::sendEvent(hidden, &finished);
        QVERIFY(hidden->hasFocus() && files->isChecked());
        QTest::keyClick(hidden, Qt::Key_G, Qt::AltModifier);
        QTRY_VERIFY(changes->isChecked() && !files->isChecked());
        auto *section = panel->findChild<QComboBox *>("changesSection");
        QTRY_VERIFY(section->hasFocus());
        chord(section, Qt::Key_R);
        QTRY_VERIFY(!panel->isVisible() && a->hasFocus());
        chord(a, Qt::Key_9);
        QVERIFY(hint->text().contains("tab.9") && a->hasFocus());
        chord(a, Qt::Key_Escape);
        QCOMPARE(hint->text(), normal);
        leader(a);
        QTest::keyClick(a, Qt::Key_C, Qt::ControlModifier);
        QTest::keyClick(a, Qt::Key_D, Qt::ControlModifier);
        QTest::keyClick(a, Qt::Key_K, Qt::ControlModifier);
        QTRY_VERIFY(a->toPlainText().contains("0203040b"));
        leader(a);
        QInputMethodEvent preedit("に", {});
        QApplication::sendEvent(a, &preedit);
        QCOMPARE(hint->text(), normal);
        QTest::keyClick(a, Qt::Key_K, Qt::ControlModifier | Qt::ShiftModifier);
        QVERIFY(!QApplication::activeModalWidget());
        QInputMethodEvent commit;
        commit.setCommitString("日");
        QApplication::sendEvent(a, &commit);
        QKeyEvent altGr(QEvent::KeyPress, Qt::Key_E, Qt::ControlModifier | Qt::AltModifier, "€");
        QApplication::sendEvent(a, &altGr);
        QKeyEvent extended(QEvent::KeyPress, Qt::Key_E, Qt::ControlModifier | Qt::AltModifier, "𐐀");
        QApplication::sendEvent(a, &extended);
        QApplication::clipboard()->setText("paste");
        leader(a);
        QTest::keyClick(a, Qt::Key_V, Qt::ControlModifier | Qt::ShiftModifier);
        QTRY_VERIFY(a->toPlainText().contains("7061737465"));
        QTest::keyClick(a, Qt::Key_S, Qt::ControlModifier | Qt::ShiftModifier);
        leader(a);
        QCOMPARE(hint->text(), normal);
        QTest::keyClick(a, Qt::Key_Escape);

        leader(a);
        {
            auto observer = makeDesk({}, true);
            observer->show();
            observer->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(observer.get()));
            QTRY_COMPARE(hint->text(), normal);
            QTRY_VERIFY(observer->findChild<QWidget *>(panes[0]));
            auto *view = observer->findChild<QWidget *>(panes[0])->findChild<QPlainTextEdit *>();
            QTRY_VERIFY(view->toPlainText().contains("READY"));
            view->setFocus();
            leader(view);
            QVERIFY(observer->findChild<QLabel *>("leaderGuide")->isVisible());
            QVERIFY(!guide->isVisible());
            leader(view);
            QVERIFY(view->parentWidget()->findChild<QLabel *>("hint")->text().contains("Literal leader unavailable"));
            chord(view, Qt::Key_C);
            QVERIFY(observer->findChild<QLabel *>("keyboardHelp")->text().contains("tab.new"));
            chord(view, Qt::Key_W);
            auto *tabs = observer->findChild<QListWidget *>("moreTabsList");
            QVERIFY(tabs && tabs->hasFocus());
            QCOMPARE(tabs->count(), 2);
            QTest::keyClick(tabs, Qt::Key_Down);
            QTest::keyClick(tabs, Qt::Key_Escape);
            QTRY_VERIFY(view->hasFocus());
            QTest::keyClick(view, Qt::Key_Up, Qt::AltModifier | Qt::ShiftModifier);
            QVERIFY(!QApplication::activeModalWidget());
        }
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        a->setFocus();
        leader(a);
        QTest::mouseClick(a->viewport(), Qt::LeftButton);
        QCOMPARE(hint->text(), normal);
        QTest::keyClicks(a, "z");
        leader(a);
        right->setFocus();
        a->setFocus();
        QCOMPARE(hint->text(), normal);
        QTest::keyClicks(a, "z");
        leader(a);
        QTRY_COMPARE_WITH_TIMEOUT(hint->text(), normal, 3200);
        QTest::keyClicks(a, "z");
        QTRY_VERIFY(a->toPlainText().contains("7a7a7a"));
        QTest::keyClick(a, Qt::Key_Left, Qt::AltModifier | Qt::ShiftModifier);
        QVERIFY(!right->isVisible() && a->hasFocus());
        chord(a, Qt::Key_Escape);
        QVERIFY(!right->isVisible());
        chord(a, Qt::Key_L);
        QVERIFY(right->hasFocus() && !a->isVisible());
        chord(right, Qt::Key_H);
        QVERIFY(a->hasFocus() && !right->isVisible());
        chord(a, Qt::Key_Z);
        QTRY_VERIFY(right->isVisible());

        auto *columns = qobject_cast<QSplitter *>(a->parentWidget()->parentWidget());
        auto *rows = qobject_cast<QSplitter *>(right->parentWidget()->parentWidget());
        QVERIFY(columns && rows);
        const auto initial = columns->sizes();
        const auto mods = Qt::ControlModifier | Qt::ShiftModifier;
        QTest::keyPress(a, Qt::Key_Right, mods);
        const auto moved = columns->sizes();
        QVERIFY(moved[0] > initial[0]);
        QKeyEvent repeat(QEvent::KeyPress, Qt::Key_Right, mods, {}, true);
        QApplication::sendEvent(a, &repeat);
        QVERIFY(columns->sizes()[0] > moved[0]);
        const auto stopped = columns->sizes();
        QTest::mouseClick(a->viewport(), Qt::LeftButton);
        QApplication::sendEvent(a, &repeat);
        QCOMPARE(columns->sizes(), stopped);
        QTest::keyRelease(a, Qt::Key_Right, mods);
        chord(a, Qt::Key_L);
        QTRY_VERIFY(right->hasFocus());
        QTest::keyClicks(right, "r");
        const auto old = rows->sizes();
        leader(right);
        QTest::keyClick(right, Qt::Key_Equal, Qt::ShiftModifier);
        QVERIFY(rows->sizes()[0] > old[0]);
        chord(right, Qt::Key_J);
        QVERIFY(below->hasFocus());
        QTest::keyClicks(below, "b");
        // The upper pane is closer to the center of the tall left pane.
        // Immediate reversal must still take us back to the short lower pane.
        chord(below, Qt::Key_H);
        QVERIFY(a->hasFocus());
        chord(a, Qt::Key_L);
        QVERIFY(below->hasFocus());
        chord(below, Qt::Key_H);
        chord(a, Qt::Key_H);
        QVERIFY(a->hasFocus());
        chord(a, Qt::Key_L);
        QVERIFY(right->hasFocus());
        chord(right, Qt::Key_J);
        chord(below, Qt::Key_H);
        QVERIFY(a->hasFocus());
        rows->setSizes({700, 300});
        chord(a, Qt::Key_L);
        QVERIFY(right->hasFocus());
        chord(right, Qt::Key_J);
        chord(below, Qt::Key_H);
        chord(a, Qt::Key_2);
        QTRY_VERIFY(second->hasFocus());
        chord(second, Qt::Key_QuoteLeft);
        QVERIFY(a->hasFocus());
        chord(a, Qt::Key_L);
        QVERIFY(right->hasFocus());
        chord(right, Qt::Key_J);
        chord(below, Qt::Key_Z);
        QVERIFY(!right->isVisible() && below->hasFocus());
        chord(below, Qt::Key_H);
        QVERIFY(a->hasFocus() && !below->isVisible());
        chord(a, Qt::Key_L);
        QVERIFY(below->hasFocus() && !right->isVisible());
        chord(below, Qt::Key_Z);
        chord(below, Qt::Key_K);
        QVERIFY(right->hasFocus());
        chord(right, Qt::Key_H);
        QVERIFY(a->hasFocus());
        chord(a, Qt::Key_BracketRight);
        QVERIFY(right->hasFocus());
        chord(right, Qt::Key_BracketLeft);
        QVERIFY(a->hasFocus());
        chord(a, Qt::Key_2);
        QTRY_VERIFY(second->hasFocus() && second->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(second, "t");
        chord(second, Qt::Key_QuoteLeft);
        QVERIFY(a->hasFocus());
        chord(a, Qt::Key_W);
        auto *allTabs = desk->findChild<QListWidget *>("moreTabsList");
        QVERIFY(allTabs && allTabs->hasFocus());
        QCOMPARE(allTabs->currentRow(), 0);
        QTest::keyClick(allTabs, Qt::Key_Down);
        QTest::keyClick(allTabs, Qt::Key_Return);
        QTRY_VERIFY(second->hasFocus());
        chord(second, Qt::Key_QuoteLeft);
        QVERIFY(a->hasFocus());

        leader(a);
        QTest::keyClick(a, Qt::Key_5, Qt::ShiftModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *placement = dialog->findChild<QToolButton *>("right");
        QVERIFY(placement && placement->isChecked() && placement->text().contains("Ctrl+B"));
        QVERIFY(dialog->findChild<QToolButton *>("left")->text().contains("Unbound"));
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(a->hasFocus());
        QTest::keyClick(a, Qt::Key_Up, Qt::AltModifier | Qt::ShiftModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        QVERIFY(dialog->findChild<QToolButton *>("above")->isChecked());
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(a->hasFocus());
        QTest::keyClick(a, Qt::Key_K, mods);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        QCOMPARE(dialog->objectName(), QString("taskSearch"));
        auto *query = dialog->findChild<QLineEdit *>("searchQuery");
        QTest::keyClicks(query, "zk");
        QCOMPARE(query->text(), QString("zk"));
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        a->setFocus();
        chord(a, Qt::Key_C);
        QTRY_VERIFY(qobject_cast<QPlainTextEdit *>(QApplication::focusWidget()) &&
                    QApplication::focusWidget() != a);
        auto *fresh = qobject_cast<QPlainTextEdit *>(QApplication::focusWidget());
        QTRY_VERIFY(fresh->testAttribute(Qt::WA_InputMethodEnabled) && fresh->toPlainText().contains("gx-ready>"));
        QKeyEvent repeated(QEvent::KeyPress, Qt::Key_C, Qt::NoModifier, "c", true);
        QApplication::sendEvent(fresh, &repeated);
        QTest::keyClicks(fresh, "echo tab-draft");
        QTRY_VERIFY(fresh->toPlainText().contains("gx-ready> echo tab-draft"));
        chord(fresh, Qt::Key_W);
        auto *chooser = qobject_cast<QListWidget *>(QApplication::focusWidget());
        QVERIFY(chooser && chooser->count() == 3);
        QTest::keyClick(chooser, Qt::Key_Home);
        QTest::keyClick(chooser, Qt::Key_Return);
        QTRY_VERIFY(a->hasFocus());

        QFile profile(".config/gentrix/gentrix.toml");
        QVERIFY(profile.open(QIODevice::WriteOnly | QIODevice::Truncate));
        profile.write("schema=[");
        profile.close();
        auto *reload = desk->findChild<QPushButton *>("refreshDesk");
        auto *warning = desk->findChild<QLabel *>("workspaceProfileWarning");
        QVERIFY(reload && reload->isEnabled() && warning);
        QTest::mouseClick(reload, Qt::LeftButton);
        QTRY_VERIFY(reload->isEnabled() && warning->isVisible());
        a->setFocus();
        leader(a);
        QVERIFY(guide->isVisible() && hint->text().contains("Ctrl+B"));
        QTest::keyClick(a, Qt::Key_Escape);
        QVERIFY(profile.open(QIODevice::WriteOnly | QIODevice::Truncate));
        profile.write("schema=1\n");
        profile.close();
        QTest::mouseClick(reload, Qt::LeftButton);
        QTRY_VERIFY(reload->isEnabled() && hint->toolTip().contains("Ctrl+Space"));
        QVERIFY(!warning->isVisible());
        a->setFocus();
        leader(a);
        QTest::keyClick(a, Qt::Key_Space, Qt::ControlModifier);
        QTest::keyClick(a, Qt::Key_Space, Qt::ControlModifier);
        QTest::keyClicks(a, "!");
        QTRY_VERIFY(a->toPlainText().contains("020021"));
    }

    void heldReturn()
    {
        const auto mode = panes[1];
        auto desk = makeDesk({}, true);
        desk->resize(1190, 680);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[2]));
        auto *pane = desk->findChild<QWidget *>(panes[2]);
        auto *screen = pane->findChild<QPlainTextEdit *>();
        QTRY_COMPARE(screen->document()->firstBlock().text(), "EdgeMatch");
        screen->setFocus();
        QTest::keyClick(screen, Qt::Key_F, Qt::ControlModifier | Qt::ShiftModifier);
        auto *query = pane->findChild<QLineEdit *>("findQuery");
        QVERIFY(query);
        const bool archived = mode == "archived" || mode == "omitted";
        query->setText(mode == "omitted" ? "before 0" : mode == "mixed" || archived ? "界EdgeMatch" : "visible 17");
        QTRY_COMPARE(pane->findChild<QLabel *>("findCount")->text(), "1 / 1");
        QTest::keyClick(query, Qt::Key_Escape);
        if (mode == "large") {
            QTest::keyClick(screen, Qt::Key_A, Qt::ControlModifier);
            QTRY_COMPARE(screen->textCursor().selectionStart(), 0);
        }
        const auto selection = screen->textCursor().selectedText();
        QVERIFY(!selection.isEmpty());
        QApplication::clipboard()->setText("not shared");
        desk->findChild<QPushButton *>("searchTasks")->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *search = QApplication::activeModalWidget();
        auto *field = search->findChild<QLineEdit *>("searchQuery");
        field->setText(panes[3]);
        QTRY_VERIFY(search->findChild<QPushButton *>("searchJump")->isEnabled());
        QTest::keyClick(field, Qt::Key_Return);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *back = desk->findChild<QPushButton *>("navigateBack");
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[3]));
        QTRY_VERIFY(back->isEnabled() && desk->findChild<QWidget *>(panes[3])->isVisible());
        QProcess client;
        client.setProgram(QCoreApplication::applicationDirPath() + "/gentrix");
        if (mode == "changed" || archived) {
            QFile gate("advance");
            QVERIFY(gate.open(QIODevice::WriteOnly));
            gate.close();
            client.setArguments({"wait-output", panes[2], "3", "--screen", "new-cut"});
            client.start();
            QTRY_COMPARE(client.state(), QProcess::NotRunning);
            QCOMPARE(client.exitCode(), 0);
        }
        client.setArguments({"park", panes[4], "1", "unlimited"});
        client.start();
        QTRY_COMPARE(client.state(), QProcess::NotRunning);
        QCOMPARE(client.exitCode(), 0);
        QTRY_VERIFY(desk->findChild<QPushButton *>("parkedShelf")->isEnabled());
        if (mode == "mixed")
            explainUnavailableBack(desk.get(), panes[2], "Tab parked", "EdgeMatch");
        QTRY_VERIFY(back->isEnabled());
        back->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *text = dialog->findChild<QPlainTextEdit *>("retainedOutput");
        auto *saved = dialog->findChild<QPushButton *>("evidenceSaved");
        auto *details = dialog->findChild<QLabel *>("evidenceDetails");
        auto *position = dialog->findChild<QLabel *>("evidencePosition");
        QVERIFY(text && saved && text->isReadOnly());
        if (mode == "changed" || archived) {
            QTRY_VERIFY(details->text().contains("Saved position expired"));
            QVERIFY(text->toPlainText().contains("new-cut") && text->toPlainText().contains("visible 17"));
            QVERIFY(!saved->isVisible() && !text->textCursor().hasSelection());
            if (archived) {
                QTRY_VERIFY(QFile::exists("saved-later"));
                auto modal = [] { return QApplication::activeModalWidget(); };
                auto *open = dialog->findChild<QPushButton *>("evidenceOutput");
                QTest::keyClick(open, Qt::Key_Space);
                QTRY_VERIFY(modal() && modal()->objectName() == "savedOutput");
                auto *collection = modal();
                auto *records = collection->findChild<QTreeWidget *>("outputRows");
                QTRY_COMPARE(records->topLevelItemCount(), 2);
                QVERIFY(records->topLevelItem(1)->text(1).contains(mode == "omitted" ? "Row omitted" : "Same frame"));
                for (int i = 0; i < 2; ++i) {
                    records->setCurrentItem(records->topLevelItem(i));
                    collection->findChild<QPushButton *>("readOutput")->click();
                    QTRY_VERIFY(modal() && modal()->objectName() == "outputSnapshot");
                    auto *clip = modal();
                    auto *label = clip->findChild<QLabel *>("snapshotStatus");
                    auto *body = clip->findChild<QPlainTextEdit *>("snapshotScreen");
                    QTRY_VERIFY2(!body->toPlainText().isEmpty(), qPrintable(label->text()));
                    QVERIFY(body->isReadOnly() && !clip->findChild<QPushButton *>("snapshotApply")->isVisible());
                    if (!i || mode == "omitted") {
                        QVERIFY(label->text().contains(!i ? "Different frame" : "outside this snapshot"));
                        QVERIFY(!body->textCursor().hasSelection());
                        QCOMPARE(body->toPlainText().contains("new-cut"), !i);
                    } else {
                        QVERIFY(label->text().contains("Saved selection"));
                        QCOMPARE(body->textCursor().selectedText(), selection);
                        QVERIFY(body->toPlainText().contains("界\nEdgeMatch") && !body->toPlainText().contains("new-cut"));
                        QTRY_VERIFY(body->viewport()->rect().intersects(body->cursorRect()));
                        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
                        if (!capture.isEmpty())
                            QVERIFY(clip->grab().save(capture + ".archived-return.png", "PNG"));
                    }
                    QTest::keyClick(clip, Qt::Key_Escape);
                    QTRY_COMPARE(modal(), collection);
                }
                QTest::keyClick(collection, Qt::Key_Escape);
                QTRY_COMPARE(modal(), dialog);
                QVERIFY(!text->textCursor().hasSelection());
            }
        } else if (mode == "large") {
            QTRY_VERIFY(position->text().contains("Saved start only"));
            QVERIFY(text->toPlainText().startsWith("before 0\n") && !text->textCursor().hasSelection());
            QVERIFY(dialog->findChild<QPushButton *>("evidenceLater")->isEnabled());
        } else {
            QTRY_COMPARE(text->textCursor().selectedText(), selection);
            QVERIFY(saved->isVisible() && position->text().contains("Saved selection"));
            QCOMPARE(position->text().contains("+ screen"), mode == "mixed");
            if (mode == "mixed") {
                QVERIFY(text->toPlainText().contains("界\nEdgeMatch"));
                dialog->findChild<QPushButton *>("evidenceScreen")->click();
                QVERIFY(!text->toPlainText().contains("界") && !text->textCursor().hasSelection());
                saved->click();
                QTRY_COMPARE(text->textCursor().selectedText(), selection);
            }
        }
        QCOMPARE(QApplication::clipboard()->text(), "not shared");
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        QVERIFY(desk->findChild<QWidget *>(panes[3])->isVisible());
    }

    void historySwipes()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1250, 740);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *search = desk->findChild<QPushButton *>("searchTasks");
        auto *back = desk->findChild<QPushButton *>("navigateBack");
        auto *forward = desk->findChild<QPushButton *>("navigateForward");
        auto *rail = desk->findChild<QListWidget *>("spaceList");
        QTRY_VERIFY(search->isEnabled() && rail->count() == 3);
        auto *origin = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled));
        origin->setFocus();
        QTest::keyClicks(origin, "first");
        QVERIFY(back->accessibleDescription().contains("Alt+Left"));
        QVERIFY(forward->accessibleDescription().contains("Alt+Right"));
        QCOMPARE(forward->toolTip(), forward->accessibleDescription());
        for (int i : {2, 3}) {
            search->click();
            auto *dialog = QApplication::activeModalWidget();
            QVERIFY(dialog);
            auto *field = dialog->findChild<QLineEdit *>("searchQuery");
            field->setText(panes[i]);
            QTRY_VERIFY(dialog->findChild<QPushButton *>("searchJump")->isEnabled());
            QTest::keyClick(field, Qt::Key_Left, Qt::AltModifier);
            QCOMPARE(QApplication::activeModalWidget(), dialog);
            QCOMPARE(rail->currentRow(), i - 2);
            QTest::keyClick(field, Qt::Key_Return);
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            QTRY_VERIFY(rail->currentRow() == i - 1 && back->isEnabled());
        }
        auto *last = desk->findChild<QWidget *>(panes[3])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(last->hasFocus());
        const auto wheel = [](QWidget *target, Qt::ScrollPhase phase, QPoint delta = {}, Qt::KeyboardModifiers mods = {}) {
            const auto at = target->rect().center();
            QWheelEvent event(at, target->mapToGlobal(at), delta, {}, Qt::NoButton, mods, phase, false);
            QApplication::sendEvent(target, &event);
        };
        const auto begin = [&](QWidget *target, int amount) {
            wheel(target, Qt::ScrollBegin);
            wheel(target, Qt::ScrollUpdate, {amount, 0});
        };
        const auto end = [&](QWidget *target) {
            for (int i = 0; i < 3; ++i) wheel(target, Qt::ScrollEnd);
        };
        QSignalSpy previous(back, &QPushButton::clicked), next(forward, &QPushButton::clicked);
        auto *strip = desk->findChild<QScrollArea *>("tabStrip");
        auto *width = desk->findChild<QWidget *>("railWidth");
        QVERIFY(strip && width);
        for (auto *widget : {strip->viewport(), width, last->viewport()}) {
            begin(widget, 150);
            end(widget);
            QVERIFY(!back->isDown());
        }
        QTest::keyClick(last, Qt::Key_F6);
        auto *tab = QApplication::focusWidget();
        QVERIFY(tab && tab != last);
        QTest::keyClick(tab, Qt::Key_Left, Qt::AltModifier);
        width->setFocus();
        QTest::keyClick(width, Qt::Key_Left, Qt::AltModifier);
        last->setFocus();
        begin(back, 100);
        QVERIFY(back->isDown());
        QEvent cancel(QEvent::TouchCancel);
        QApplication::sendEvent(back, &cancel);
        QVERIFY(!back->isDown());
        end(back);
        begin(back, 79);
        wheel(back, Qt::ScrollMomentum, {100, 0});
        end(back);
        begin(back, 115);
        wheel(back, Qt::ScrollUpdate, {-55, 0});
        QVERIFY(!back->isDown());
        end(back);
        begin(back, 105);
        wheel(back, Qt::ScrollUpdate, {10, 45});
        end(back);
        begin(back, 110);
        wheel(back, Qt::ScrollUpdate, {12, 0}, Qt::ControlModifier);
        end(back);
        begin(back, 110);
        QEvent lost(QEvent::WindowDeactivate);
        QApplication::sendEvent(back, &lost);
        end(back);
        begin(back, -160);
        end(back);
        QCOMPARE(previous.count(), 0);
        QCOMPARE(next.count(), 0);
        QCOMPARE(rail->currentRow(), 2);
        begin(back, 42);
        QVERIFY(!back->isDown());
        wheel(back, Qt::ScrollUpdate, {38, 1});
        QVERIFY(back->isDown() && last->hasFocus());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) QVERIFY(desk->grab().save(capture + ".swipe.png", "PNG"));
        end(back);
        QTRY_VERIFY(rail->currentRow() == 1 && back->isEnabled() && forward->isEnabled());
        end(back);
        QCOMPARE(previous.count(), 1);
        begin(forward, 95);
        end(forward);
        QTRY_VERIFY(origin->hasFocus() && forward->isEnabled());
        QCOMPARE(previous.count(), 2);
        QVERIFY(!back->isEnabled());
        begin(forward, -100);
        QVERIFY(forward->isDown());
        QTest::keyClick(origin, Qt::Key_Escape);
        end(forward);
        QVERIFY(!forward->isDown());
        QInputMethodEvent ime("に", {}), finish;
        QApplication::sendEvent(origin, &ime);
        QTest::keyClick(origin, Qt::Key_Right, Qt::AltModifier);
        begin(forward, -90);
        end(forward);
        QApplication::sendEvent(origin, &finish);
        QCOMPARE(next.count(), 0);
        // A literal leader belongs to the writer, not to the history surface.
        QTest::keyClick(origin, Qt::Key_Space, Qt::ControlModifier);
        begin(forward, -95);
        end(forward);
        QTest::keyClick(origin, Qt::Key_Space, Qt::ControlModifier);
        QCOMPARE(next.count(), 0);
        desk->setLayoutDirection(Qt::RightToLeft);
        QVERIFY(forward->accessibleDescription().contains("Swipe right"));
        begin(forward, 105);
        QVERIFY(forward->isDown());
        end(forward);
        QTRY_VERIFY(rail->currentRow() == 1 && back->isEnabled());
        desk->unsetLayoutDirection();
        QTest::keyClick(QApplication::focusWidget(), Qt::Key_Space, Qt::ControlModifier);
        QVERIFY(desk->findChild<QLabel *>("keyboardHelp")->accessibleDescription().contains("navigation.forward"));
        QTest::keyClick(QApplication::focusWidget(), Qt::Key_B, Qt::ShiftModifier);
        QTRY_VERIFY(rail->currentRow() == 2 && last->hasFocus());
        QTest::keyClick(last, Qt::Key_Left, Qt::AltModifier);
        QTRY_VERIFY(rail->currentRow() == 1 && forward->isEnabled());
        QTest::keyClick(QApplication::focusWidget(), Qt::Key_Right, Qt::AltModifier);
        QTRY_VERIFY(last->hasFocus() && rail->currentRow() == 2);
        QCOMPARE(next.count(), 3);
        // New input beats the completed swipe's asynchronous lookup.
        begin(back, 92);
        end(back);
        QTest::keyClick(last, Qt::Key_Left);
        QTRY_VERIFY(back->isEnabled());
        QCOMPARE(rail->currentRow(), 2);
        for (int index : {1, 0}) {
            begin(back, 105);
            end(back);
            QTRY_VERIFY(rail->currentRow() == index && forward->isEnabled());
        }
        QTRY_VERIFY(origin->hasFocus());
        QTest::keyClicks(origin, "!");
        QTRY_VERIFY(origin->toPlainText().contains("history-done"));
    }

    void searchReturnPlace()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *search = desk->findChild<QPushButton *>("searchTasks");
        auto *back = desk->findChild<QPushButton *>("navigateBack");
        auto *forward = desk->findChild<QPushButton *>("navigateForward");
        auto *rail = desk->findChild<QListWidget *>("spaceList");
        QTRY_VERIFY(search->isEnabled());
        auto *origin = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled));
        origin->setFocus();
        QTest::keyClicks(origin, "echo held");
        QTRY_VERIFY(origin->toPlainText().contains("echo held"));
        QWidget *dialog = nullptr;
        QTreeWidget *rows = nullptr;
        QLineEdit *query = nullptr;
        QPlainTextEdit *preview = nullptr;
        QPushButton *go = nullptr;
        const auto show = [&] {
            QTRY_VERIFY(search->isEnabled());
            search->click();
            dialog = QApplication::activeModalWidget();
            QVERIFY(dialog && dialog->objectName() == "taskSearch");
            rows = dialog->findChild<QTreeWidget *>("searchResults");
            query = dialog->findChild<QLineEdit *>("searchQuery");
            preview = dialog->findChild<QPlainTextEdit *>("searchPreview");
            go = dialog->findChild<QPushButton *>("searchJump");
        };
        const auto resume = [&] {
            QTRY_VERIFY(!QApplication::activeModalWidget());
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        };
        const auto issue = [](const QStringList &args) {
            QProcess client;
            client.start(QCoreApplication::applicationDirPath() + "/gentrix", args);
            QVERIFY(client.waitForFinished(3000) && !client.exitCode());
        };
        show();
        query->setText("Bench");
        QTRY_VERIFY(go->isEnabled());
        dialog->findChild<QComboBox *>("searchKind")->setCurrentText("Empty spaces");
        rows->setCurrentItem(rows->topLevelItem(2));
        const auto choice = rows->currentItem()->text(1);
        rows->scrollToItem(rows->topLevelItem(10), QAbstractItemView::PositionAtTop);
        auto *bar = rows->verticalScrollBar();
        bar->setValue(bar->value() + 5);
        auto *top = rows->itemAt(1, 0);
        QVERIFY(top && rows->visualItemRect(top).top() == -5);
        const auto reading = top->text(1);
        QVERIFY(!rows->viewport()->rect().intersects(rows->visualItemRect(rows->currentItem())));
        go->click();
        resume();
        QTRY_VERIFY(back->isEnabled() && rail->currentItem()->text().contains(choice));
        const auto space = rail->currentItem()->data(Qt::UserRole).toString();
        back->click();
        QTRY_VERIFY(origin->hasFocus() && forward->isEnabled());
        show();
        QVERIFY(query->text().isEmpty());
        QTest::keyClick(dialog, Qt::Key_Escape);
        resume();
        // A new exact match outranks every prefix, shifting every old row.
        issue({"space-new", "Bench"});
        QTRY_COMPARE(rail->count(), 26);
        QTRY_VERIFY(forward->isEnabled());
        forward->click();
        QTRY_VERIFY(rail->currentItem()->text().contains(choice) && back->isEnabled());
        show();
        auto font = rows->font();
        font.setPixelSize(19);
        rows->setFont(font);
        QTRY_VERIFY(go->isEnabled());
        QCOMPARE(query->text(), "Bench");
        QCOMPARE(rows->topLevelItem(0)->text(1), "Bench");
        QCOMPARE(rows->currentItem()->text(1), choice);
        QVERIFY(preview->toPlainText().contains(space));
        QVERIFY(rows->itemAt(1, 0));
        QCOMPARE(rows->itemAt(1, 0)->text(1), reading);
        QCOMPARE(rows->visualItemRect(rows->itemAt(1, 0)).top(), -5);
        QVERIFY(!rows->viewport()->rect().intersects(rows->visualItemRect(rows->currentItem())));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) QVERIFY(dialog->grab().save(capture + ".search-return.png", "PNG"));
        QTest::keyClick(dialog, Qt::Key_Escape);
        resume();
        show();
        query->setText("Bench 1");
        query->setText("Bench"); // user input wins even before the model arrives
        QTRY_VERIFY(go->isEnabled());
        QCOMPARE(rows->currentItem()->text(1), "Bench");
        QTest::keyClick(dialog, Qt::Key_Escape);
        resume();
        issue({"open", "--space", space, "--purpose", "Incoming", "--", "/bin/cat"});
        show();
        QTRY_VERIFY(preview->toPlainText().contains("Previous destination"));
        QVERIFY(!rows->currentItem() && !go->isEnabled());
        QTest::keyClick(query, Qt::Key_Return);
        QCOMPARE(QApplication::activeModalWidget(), dialog);
        QTest::keyClick(query, Qt::Key_Down);
        QTRY_VERIFY(rows->hasFocus() && go->isEnabled());
        QCOMPARE(rows->currentItem()->text(1), "Bench");
        QTest::keyClick(dialog, Qt::Key_Escape);
        resume();
        QTRY_VERIFY(back->isEnabled());
        back->click();
        QTRY_VERIFY(origin->hasFocus());
        QTest::keyClicks(origin, "-draft > proof");
        QTest::keyClick(origin, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("proof"));
    }

    void taskNavigation()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1220, 640);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *search = desk->findChild<QPushButton *>("searchTasks");
        auto *back = desk->findChild<QPushButton *>("navigateBack");
        auto *forward = desk->findChild<QPushButton *>("navigateForward");
        auto *rail = desk->findChild<QListWidget *>("spaceList");
        QVERIFY(search && back && forward && rail);
        QTRY_VERIFY(search->isEnabled());
        QVERIFY(!back->isEnabled() && !forward->isEnabled());
        const auto originId = panes[0], rightId = panes[2], task = panes[3];
        auto *origin = desk->findChild<QWidget *>(originId)->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled));
        origin->setFocus();
        QTest::keyClicks(origin, "echo $$ original");
        QTRY_VERIFY(origin->toPlainText().contains("$$ original"));
        QTest::keyClick(origin, Qt::Key_S, Qt::ControlModifier | Qt::ShiftModifier);
        QTest::keyClick(origin, Qt::Key_Left, Qt::ShiftModifier);
        QCOMPARE(origin->textCursor().selectedText(), "l");
        search->click();
        auto *dialog = QApplication::activeModalWidget();
        QVERIFY(dialog);
        auto *query = dialog->findChild<QLineEdit *>("searchQuery");
        auto *results = dialog->findChild<QTreeWidget *>("searchResults");
        auto *preview = dialog->findChild<QPlainTextEdit *>("searchPreview");
        auto *jump = dialog->findChild<QPushButton *>("searchJump");
        auto *copy = dialog->findChild<QPushButton *>("searchCopy");
        auto *resources = dialog->findChild<QPushButton *>("searchResources");
        QVERIFY(query && results && preview && jump && copy && resources);
        QVERIFY(!jump->isEnabled() && !copy->isEnabled() && !resources->isEnabled());
        QTest::keyClick(query, Qt::Key_Return);
        QVERIFY(dialog->isVisible());
        QTRY_COMPARE(results->topLevelItemCount(), 4);
        auto *last = desk->findChild<QPushButton *>("lastTask");
        QVERIFY(last && !last->isEnabled());
        QTest::keyClicks(query, "Same");
        QCOMPARE(results->topLevelItem(0)->text(0), "Same");
        QCOMPARE(results->topLevelItem(1)->text(0), "Same");
        QCOMPARE(results->topLevelItem(2)->text(4), "Empty");
        QVERIFY(preview->toPlainText().contains(panes[1]));
        query->selectAll();
        QTest::keyClick(query, Qt::Key_C, Qt::ControlModifier);
        QCOMPARE(QApplication::clipboard()->text(), "Same");
        QTest::keyClick(query, Qt::Key_Right);
        QVERIFY(query->hasFocus());
        QInputMethodEvent composing("に", {});
        QApplication::sendEvent(query, &composing);
        QTest::keyClick(query, Qt::Key_Return);
        QVERIFY(dialog->isVisible() && query->hasFocus());
        QInputMethodEvent reset;
        QApplication::sendEvent(query, &reset);
        QTest::keyClick(query, Qt::Key_Down);
        QVERIFY(results->hasFocus() && results->currentItem() == results->topLevelItem(0));
        QVERIFY(results->selectionModel()->isRowSelected(0, {}));
        QTest::keyClick(results, Qt::Key_Up);
        QVERIFY(query->hasFocus());
        QTest::keyClick(query, Qt::Key_Down);
        QTest::keyClick(results, Qt::Key_Down);
        QVERIFY(results->currentItem() == results->topLevelItem(1));
        QVERIFY(preview->toPlainText().contains(rightId));
        // Same name on both splits. Even returning to the original before
        // release cannot revive the Enter gesture or create a Back ticket.
        QTest::mousePress(jump, Qt::LeftButton);
        results->setCurrentItem(results->topLevelItem(0));
        results->setCurrentItem(results->topLevelItem(1));
        QTest::mouseRelease(jump, Qt::LeftButton);
        QVERIFY(dialog->isVisible() && !back->isEnabled());
        results->setFocus();
        QTest::keyPress(results, Qt::Key_Return);
        QVERIFY(dialog->isVisible() && !back->isEnabled());
        QTest::keyClick(results, Qt::Key_Up);
        QVERIFY(preview->toPlainText().contains(panes[1]));
        QTest::keyClick(results, Qt::Key_Down);
        QTest::keyRelease(results, Qt::Key_Return);
        QVERIFY(dialog->isVisible() && !back->isEnabled() && preview->toPlainText().contains(rightId));
        QTest::keyPress(results, Qt::Key_Return);
        results->clearSelection();
        QVERIFY(!copy->isEnabled() && !jump->isEnabled() && !resources->isEnabled());
        QVERIFY(!dialog->findChild<QPushButton *>("searchObserver")->isEnabled());
        QVERIFY(!preview->toPlainText().contains(rightId));
        QTest::keyRelease(results, Qt::Key_Return);
        QVERIFY(dialog->isVisible() && !back->isEnabled());
        results->setCurrentItem(results->topLevelItem(1), 0, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
        QVERIFY(jump->isEnabled() && preview->toPlainText().contains(rightId));
        QTest::keyClick(results, Qt::Key_C, Qt::ControlModifier);
        QCOMPARE(QApplication::clipboard()->text(), "task:" + task);
        QVERIFY(copy->isEnabled() && copy->menu());
        auto copyField = [](QPushButton *button, const QString &name) {
            auto *menu = button->menu();
            menu->popup(button->mapToGlobal(QPoint(0, button->height())));
            QTRY_VERIFY(menu->isVisible());
            for (auto *action : menu->actions()) {
                if (action->text() == name) {
                    QVERIFY(action->isEnabled());
                    menu->setActiveAction(action);
                    QTest::keyClick(menu, Qt::Key_Return);
                    return;
                }
            }
            QFAIL("Missing address type");
        };
        copyField(copy, "Pane ID");
        QCOMPARE(QApplication::clipboard()->text(), rightId);
        copyField(copy, "Tab ID");
        const auto copiedTab = QApplication::clipboard()->text();
        copyField(copy, "Exact target (JSON)");
        const auto copied = QJsonDocument::fromJson(QApplication::clipboard()->text().toUtf8()).object();
        QCOMPARE(copied["pane"].toString(), rightId);
        QVERIFY(preview->toPlainText().contains("Other"));
        QVERIFY(!preview->toPlainText().contains("retained-on-right"));
        QVERIFY(origin->isVisible());
        QVERIFY(!desk->findChild<QWidget *>(rightId));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".search.png", "PNG"));
        auto sample = [&](bool parked) {
            auto *button = dialog->findChild<QPushButton *>("searchResources");
            QVERIFY(button && button->isEnabled());
            QTest::mouseClick(button, Qt::LeftButton);
            QTRY_VERIFY(QApplication::activeModalWidget() != dialog);
            auto *view = QApplication::activeModalWidget();
            QVERIFY(view && view->objectName() == "taskResources");
            auto *rows = view->findChild<QTreeWidget *>("resourceRows");
            auto *reload = view->findChild<QPushButton *>("refreshResources");
            auto *age = view->findChild<QLabel *>("sampleAge");
            QTRY_COMPARE(rows->topLevelItemCount(), 1);
            const auto pid = rows->topLevelItem(0)->text(1);
            QCOMPARE(rows->topLevelItem(0)->text(0), "cat");
            QVERIFY(rows->topLevelItem(0)->text(5).endsWith(" s"));
            QVERIFY(rows->topLevelItem(0)->text(6).endsWith(" MiB"));
            QVERIFY(age->text().contains("s ago"));
            QVERIFY(view->findChild<QLabel *>("resourceSummary")->text().contains("Leader PID " + pid));
            QTRY_VERIFY(reload->isEnabled());
            auto *retention = view->findChild<QLabel *>("resourceRetention");
            QVERIFY(retention && retention->text().contains("Terminal frame") && retention->text().contains("Viewport cache"));
            QVERIFY(!retention->text().contains("retained-on-right"));
            QTest::mouseClick(reload, Qt::LeftButton);
            QVERIFY(!reload->isEnabled() && rows->topLevelItemCount() == 0);
            QTRY_VERIFY(reload->isEnabled());
            QCOMPARE(rows->topLevelItemCount(), 1);
            QCOMPARE(rows->topLevelItem(0)->text(1), pid);
            if (!capture.isEmpty())
                QVERIFY(view->grab().save(capture + ".resources.png", "PNG"));
            if (parked) {
                auto *release = view->findChild<QPushButton *>("releaseViewport");
                auto *note = view->findChild<QLabel *>("releaseNote");
                QVERIFY2(release->isVisible() && release->isEnabled(), qPrintable(retention->text()));
                QVERIFY(note->text().contains("job, history and input are unchanged"));
                release->setFocus();
                QTest::keyClick(release, Qt::Key_Space);
                QVERIFY(!release->isEnabled() && !reload->isEnabled());
                QTRY_VERIFY2(reload->isEnabled() && note->text().startsWith("Released "), qPrintable(note->text()));
                QVERIFY(!release->isEnabled());
                if (!capture.isEmpty())
                    QVERIFY(view->grab().save(capture + ".released.png", "PNG"));
                reload->click();
                QTRY_VERIFY(reload->isEnabled());
                QVERIFY(!release->isVisible() && retention->text().contains("empty at sample"));
                QCOMPARE(rows->topLevelItem(0)->text(1), pid);
            }
            QTest::keyClick(view, Qt::Key_Escape);
            QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
            dialog->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(dialog));
            QVERIFY(preview->toPlainText().contains(rightId));
        };
        sample(false);
        QCOMPARE(origin->textCursor().selectedText(), "l");
        QVERIFY(!desk->findChild<QWidget *>(rightId));
        query->setFocus();
        query->setText("not in this desk");
        QVERIFY(!jump->isEnabled() && !copy->isEnabled() && !resources->isEnabled());
        QTest::keyClick(query, Qt::Key_Return);
        QVERIFY(dialog->isVisible());
        query->setText("task:" + task);
        QVERIFY(jump->isEnabled() && preview->toPlainText().contains(rightId));
        QKeyEvent held(QEvent::KeyPress, Qt::Key_Return, Qt::NoModifier, {}, true);
        QApplication::sendEvent(query, &held);
        QTest::keyRelease(query, Qt::Key_Return);
        QVERIFY(dialog->isVisible());
        QTest::keyPress(query, Qt::Key_Return);
        query->setText("Same");
        QVERIFY(preview->toPlainText().contains(panes[1]));
        query->setText("task:" + task);
        QTest::keyRelease(query, Qt::Key_Return);
        QVERIFY(dialog->isVisible() && !back->isEnabled() && preview->toPlainText().contains(rightId));
        QTest::keyPress(query, Qt::Key_Return);
        results->setFocus();
        query->setFocus();
        QTest::keyRelease(query, Qt::Key_Return);
        QVERIFY(dialog->isVisible());
        QTest::keyPress(query, Qt::Key_Return);
        QInputMethodEvent ime("に", {});
        QApplication::sendEvent(query, &ime);
        QInputMethodEvent finish;
        QApplication::sendEvent(query, &finish);
        QTest::keyRelease(query, Qt::Key_Return);
        QVERIFY(dialog->isVisible() && !back->isEnabled());
        QTest::keyPress(query, Qt::Key_Enter, Qt::KeypadModifier);
        QVERIFY(dialog->isVisible());
        QTest::keyRelease(query, Qt::Key_Enter, Qt::KeypadModifier);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(back->isEnabled());
        QCOMPARE(rail->currentRow(), 1);
        auto *right = desk->findChild<QWidget *>(rightId)->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(right->hasFocus());
        QTRY_VERIFY(right->toPlainText().contains("retained-on-right"));
        QVERIFY(!right->testAttribute(Qt::WA_InputMethodEnabled));
        auto *left = desk->findChild<QWidget *>(panes[1]);
        QVERIFY(left && left->isVisible());
        QVERIFY(last->isEnabled());
        QTest::mouseClick(last, Qt::LeftButton);
        QTRY_VERIFY(origin->hasFocus());
        QCOMPARE(origin->textCursor().selectedText(), "l");
        QTest::mouseClick(last, Qt::LeftButton);
        QTRY_VERIFY(right->hasFocus());
        QTest::keyClick(right, Qt::Key_F6);
        QTest::keyClick(desk->focusWidget(), Qt::Key_Z);
        QTRY_VERIFY(!left->isVisible() && right->hasFocus());

        // Supersede an in-flight Back before Qt can deliver its child reply.
        QTest::mouseClick(back, Qt::LeftButton);
        QTest::keyClick(right, Qt::Key_Left);
        QTRY_VERIFY(back->isEnabled());
        QVERIFY(right->isVisible() && !forward->isEnabled());
        QTest::mouseClick(back, Qt::LeftButton);
        QTRY_VERIFY(origin->hasFocus());
        QCOMPARE(origin->textCursor().selectedText(), "l");
        QTest::keyClick(origin, Qt::Key_Escape);
        QTest::keyClicks(origin, "-draft > ticket");
        QTest::keyClick(origin, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("ticket"));
        QTest::mouseClick(forward, Qt::LeftButton);
        QTRY_VERIFY(right->hasFocus());
        QVERIFY(!left->isVisible());
        QTest::keyClick(right, Qt::Key_Escape);
        QTRY_VERIFY(left->isVisible() && right->hasFocus());
        QTest::mouseClick(search, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        query = dialog->findChild<QLineEdit *>("searchQuery");
        QCOMPARE(query->text(), "task:" + task);
        query->setText("Same");
        preview = dialog->findChild<QPlainTextEdit *>("searchPreview");
        QTRY_VERIFY(preview->toPlainText().contains(rightId));
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTest::mouseClick(back, Qt::LeftButton);
        QTRY_VERIFY(origin->hasFocus() && forward->isEnabled() && last->isEnabled());
        QTest::keyClick(origin, Qt::Key_Space, Qt::ControlModifier);
        QVERIFY(desk->findChild<QLabel *>("leaderGuide")->isVisible());
        QTest::keyClick(origin, Qt::Key_T);
        QTRY_VERIFY(right->hasFocus());
        QTest::keyClick(right, Qt::Key_Space, Qt::ControlModifier);
        QTest::keyClick(right, Qt::Key_T);
        QTRY_VERIFY(origin->hasFocus());
        QTest::mouseClick(back, Qt::LeftButton);
        QTRY_VERIFY(right->hasFocus());
        QTest::mouseClick(back, Qt::LeftButton);
        QTRY_VERIFY(origin->isVisible() && forward->isEnabled());
        QProcess client;
        client.setProgram(QCoreApplication::applicationDirPath() + "/gentrix");
        client.setArguments({"address", rightId});
        client.start();
        QVERIFY(client.waitForFinished(3000));
        const auto dest = QJsonDocument::fromJson(client.readAllStandardOutput()).object();
        QCOMPARE(copied, dest["target"].toObject());
        QCOMPARE(copiedTab, dest["tab"].toString());
        client.setArguments({"park", dest["tab"].toString(), dest["tabRevision"].toString(), "unlimited"});
        client.start();
        QVERIFY(client.waitForFinished(3000));
        QCOMPARE(client.exitCode(), 0);
        QTRY_VERIFY(rail->item(1)->text().contains("Empty") && forward->isEnabled());
        QTest::mouseClick(forward, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *evidence = QApplication::activeModalWidget()->findChild<QPlainTextEdit *>("retainedOutput");
        QVERIFY(evidence && evidence->isReadOnly());
        QTRY_VERIFY(evidence->toPlainText().contains("retained-on-right"));
        QCOMPARE(rail->currentRow(), 0);
        QVERIFY(origin->isVisible());
        QTest::keyClick(QApplication::activeModalWidget(), Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTest::mouseClick(search, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        query = dialog->findChild<QLineEdit *>("searchQuery");
        query->setText("task:" + task);
        preview = dialog->findChild<QPlainTextEdit *>("searchPreview");
        QTRY_VERIFY(preview->toPlainText().contains("Recover this tab"));
        sample(true);
        QVERIFY(!dialog->findChild<QPushButton *>("searchObserver")->isEnabled());
        QTest::keyClick(query, Qt::Key_Return);
        QVERIFY(dialog->isVisible() && !dialog->findChild<QPushButton *>("searchJump")->isEnabled());
        copyField(dialog->findChild<QPushButton *>("searchCopy"), "Task address");
        QCOMPARE(QApplication::clipboard()->text(), "task:" + task);
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto emptyPreview = [&] {
            QTest::mouseClick(search, Qt::LeftButton);
            QTRY_VERIFY(QApplication::activeModalWidget());
            dialog = QApplication::activeModalWidget();
            dialog->findChild<QLineEdit *>("searchQuery")->setText("Same bench");
            jump = dialog->findChild<QPushButton *>("searchJump");
            QTRY_VERIFY(jump->isEnabled());
            preview = dialog->findChild<QPlainTextEdit *>("searchPreview");
            QVERIFY(preview->toPlainText().contains("No open or parked tabs"));
            QVERIFY(!dialog->findChild<QPushButton *>("searchResources")->isEnabled());
            QVERIFY(!dialog->findChild<QPushButton *>("searchObserver")->isEnabled());
            QVERIFY(!preview->toPlainText().contains("task:"));
            auto *addresses = dialog->findChild<QPushButton *>("searchCopy");
            for (auto *action : addresses->menu()->actions())
                QCOMPARE(action->isEnabled(), action->text() == "Space ID");
            copyField(addresses, "Space ID");
            QVERIFY(preview->toPlainText().contains("Space: " + QApplication::clipboard()->text()));
        };
        emptyPreview();
        QTest::mouseClick(jump, Qt::LeftButton);
        QTRY_COMPARE(rail->currentRow(), 2);
        QVERIFY(!origin->isVisible() && last->isEnabled());
        auto *notice = desk->findChild<QLabel *>("workspaceNotice");
        auto *name = desk->findChild<QLabel *>("launcherTitle");
        QVERIFY(name && name->isVisible() && name->text().contains("Same bench"));
        QVERIFY(!notice->isVisible());
        const auto space = rail->currentItem()->data(Qt::UserRole).toString();
        QTest::mouseClick(back, Qt::LeftButton);
        QTRY_VERIFY(origin->isVisible());
        emptyPreview();
        client.setArguments({"open", "--space", space, "--purpose", "Incoming", "--", "/bin/cat"});
        client.start();
        QVERIFY(client.waitForFinished(3000));
        QCOMPARE(client.exitCode(), 0);
        QTest::mouseClick(jump, Qt::LeftButton);
        QTRY_VERIFY(notice->isVisible() && notice->text().contains("no longer empty"));
        QCOMPARE(rail->currentRow(), 0);
        QVERIFY(origin->isVisible());
    }

    void scopedListNavigation()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        desk->resize(1260, 730);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *search = desk->findChild<QPushButton *>("searchTasks");
        QTRY_VERIFY(search->isEnabled());
        auto *screen = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled) && screen->toPlainText().contains("list-ready"));
        screen->setFocus();
        QTest::keyClicks(screen, "orig");
        desk->findChild<QPushButton *>("profileSettings")->click();
        auto *profile = QApplication::activeModalWidget();
        QVERIFY(profile);
        auto *edit = profile->findChild<QPushButton *>("editListKeys");
        auto *apply = profile->findChild<QPushButton *>("profileApply");
        auto *source = profile->findChild<QPlainTextEdit *>("profileSource");
        auto *tabs = profile->findChild<QTabWidget *>();
        QTRY_VERIFY(edit->isEnabled() && source->toPlainText().contains("split.right"));
        tabs->setCurrentIndex(2);
        QWidget *editor = nullptr;
        QPushButton *stage = nullptr;
        auto openEditor = [&] {
            edit->click();
            editor = QApplication::activeModalWidget();
            QVERIFY(editor && editor->objectName() == "listEditor");
            stage = editor->findChild<QPushButton *>("stageListKeys");
            QVERIFY(stage);
        };
        auto set = [&](const char *name, const char *value) {
            auto *combo = editor->findChild<QComboBox *>(name);
            QVERIFY(combo);
            QTRY_VERIFY(combo->isEnabled() && combo->findData(value) >= 0);
            combo->setCurrentIndex(combo->findData(value));
        };
        openEditor();
        set("search_next", "pageup");
        stage->click();
        QTRY_VERIFY(stage->isEnabled() && editor->findChild<QLabel *>("listEditorStatus")->text().contains("conflict"));
        QVERIFY(!apply->isEnabled() && !source->toPlainText().contains("search_next"));
        set("search_next", "ctrl+j");
        set("search_previous", "ctrl+k");
        set("search_last", "off");
        set("palette_next", "alt+down");
        set("palette_previous", "alt+up");
        set("activity_next", "ctrl+k");
        if (!capture.isEmpty())
            QVERIFY(editor->grab().save(capture + ".list-editor.png", "PNG"));
        stage->click();
        QTRY_VERIFY(QApplication::activeModalWidget() == profile && apply->isEnabled());
        QVERIFY(source->toPlainText().contains("search_next"));
        tabs->setCurrentIndex(2);
        auto *shortcutFilter = profile->findChild<QLineEdit *>("shortcutSearch");
        shortcutFilter->setText("list navigation");
        auto *shortcuts = profile->findChild<QTreeWidget *>("profileShortcuts");
        QVERIFY(shortcuts->currentItem() && shortcuts->currentItem()->text(1).startsWith("list_keys."));
        apply->click();
        QTRY_VERIFY(edit->isEnabled() && !apply->isEnabled());
        tabs->setCurrentIndex(2);
        openEditor();
        set("search_next", "off");
        source->appendPlainText("# newer draft");
        stage->click();
        QTRY_COMPARE(QApplication::activeModalWidget(), profile);
        QTRY_VERIFY(profile->findChild<QLabel *>("profileStatus")->text().contains("Draft changed"));
        QVERIFY(!apply->isEnabled() && source->toPlainText().endsWith("# newer draft"));
        source->setPlainText("schema = [");
        openEditor();
        QTRY_VERIFY(editor->findChild<QLabel *>("listEditorStatus")->text().contains("line"));
        QVERIFY(!stage->isEnabled());
        editor->findChild<QPushButton *>("cancelListKeys")->click();
        QTRY_COMPARE(QApplication::activeModalWidget(), profile);
        QCOMPARE(source->toPlainText(), "schema = [");
        profile->findChild<QPushButton *>("profileClose")->click();
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        screen->setFocus();
        QTest::keyClick(screen, Qt::Key_P, Qt::ControlModifier | Qt::ShiftModifier);
        auto *dialog = QApplication::activeModalWidget();
        QVERIFY(dialog && dialog->objectName() == "taskSearch");
        auto *query = dialog->findChild<QLineEdit *>("searchQuery");
        auto *results = dialog->findChild<QTreeWidget *>("searchResults");
        QTRY_COMPARE(results->topLevelItemCount(), 4);
        QTest::keyClicks(query, "zone");
        auto *first = results->currentItem();
        QVERIFY(first);
        // Ctrl+End is unbound here. Match the platform's single-line
        // editor, which need not implement document-level navigation.
        QLineEdit native(query->text());
        for (auto *field : {query, &native}) {
            QTest::keyClick(field, Qt::Key_Home);
            QTest::keyClick(field, Qt::Key_End, Qt::ControlModifier);
        }
        QCOMPARE(query->cursorPosition(), native.cursorPosition());
        QCOMPARE(results->currentItem(), first);
        QTest::keyClick(query, Qt::Key_End);
        QCOMPARE(query->cursorPosition(), 4);
        QTest::keyClick(query, Qt::Key_PageDown);
        QCOMPARE(results->currentItem(), results->topLevelItem(1));
        QVERIFY(query->hasFocus());
        QTest::keyClick(query, Qt::Key_PageUp);
        QCOMPARE(results->currentItem(), first);
        QInputMethodEvent start("に", {});
        QApplication::sendEvent(query, &start);
        QTest::keyClick(query, Qt::Key_J, Qt::ControlModifier);
        QCOMPARE(results->currentItem(), first);
        QInputMethodEvent stop;
        QApplication::sendEvent(query, &stop);
        QTest::keyClick(query, Qt::Key_J, Qt::ControlModifier);
        QCOMPARE(results->currentItem(), results->topLevelItem(1));
        QTest::keyClick(query, Qt::Key_K, Qt::ControlModifier);
        QCOMPARE(results->currentItem(), first);
        QVERIFY(query->hasFocus() && query->text() == "zone");
        query->clear();
        QTest::keyClick(query, Qt::Key_Greater);
        auto *palette = QApplication::activeModalWidget();
        QVERIFY(palette && palette->objectName() == "commandPalette");
        auto *field = palette->findChild<QLineEdit *>("paletteQuery");
        auto *rows = palette->findChild<QTreeWidget *>("paletteRows");
        auto *openAction = palette->findChild<QPushButton *>("paletteOpen");
        // No event loop has run since opening. A setting which arrives
        // under held Enter must not be opened by that release.
        field->setText("nav park sec");
        QVERIFY(!rows->currentItem() && !openAction->isEnabled());
        QTest::keyPress(field, Qt::Key_Return);
        QTRY_VERIFY(rows->currentItem() && rows->currentItem()->text(0) == "navigation.park_seconds");
        QTest::keyRelease(field, Qt::Key_Return);
        QCOMPARE(QApplication::activeModalWidget(), palette);
        field->clear();
        QTRY_VERIFY(field->hasFocus() && rows->currentItem());
        auto *initial = rows->currentItem();
        QTest::keyClick(field, Qt::Key_Down, Qt::AltModifier);
        QVERIFY(rows->currentItem() != initial && field->hasFocus());
        QTest::keyClick(field, Qt::Key_Up, Qt::AltModifier);
        QCOMPARE(rows->currentItem(), initial);
        QTest::keyClick(field, Qt::Key_End, Qt::ControlModifier);
        QCOMPARE(rows->currentItem(), rows->topLevelItem(rows->topLevelItemCount() - 1));
        QTest::keyClick(field, Qt::Key_Home, Qt::ControlModifier);
        QCOMPARE(rows->currentItem(), initial);
        QTest::keyClicks(field, "no such action");
        QVERIFY(!rows->currentItem() && !palette->findChild<QPushButton *>("paletteOpen")->isEnabled());
        QTest::keyClick(field, Qt::Key_Return);
        QCOMPARE(QApplication::activeModalWidget(), palette);
        field->setText("nav park sec");
        QTRY_VERIFY(rows->currentItem() && rows->currentItem()->text(0) == "navigation.park_seconds");
        QTest::keyPress(field, Qt::Key_Return);
        field->setText("split ri");
        field->setText("nav park sec");
        QTest::keyRelease(field, Qt::Key_Return);
        QCOMPARE(QApplication::activeModalWidget(), palette);
        QTest::keyClick(field, Qt::Key_Return);
        profile = QApplication::activeModalWidget();
        QVERIFY(profile && profile->objectName() == "profileDialog");
        QTRY_COMPARE(profile->findChild<QLineEdit *>("profileSearch")->text(), "navigation.park_seconds");
        QVERIFY(!profile->findChild<QPushButton *>("profileApply")->isEnabled());
        profile->findChild<QPushButton *>("profileClose")->click();
        QTRY_COMPARE(QApplication::activeModalWidget(), palette);
        QCOMPARE(field->text(), "nav park sec");
        QCOMPARE(rows->currentItem()->text(0), "navigation.park_seconds");
        field->setText("split ri");
        auto *right = rows->currentItem();
        QVERIFY(right && right->text(0) == "Split right");
        QCOMPARE(right->text(2), "Ctrl+G");
        palette->findChild<QPushButton *>("paletteEdit")->click();
        profile = QApplication::activeModalWidget();
        QVERIFY(profile && profile->objectName() == "profileDialog");
        QTRY_COMPARE(profile->findChild<QLineEdit *>("shortcutSearch")->text(), "split.right");
        profile->findChild<QPushButton *>("profileClose")->click();
        QTRY_COMPARE(QApplication::activeModalWidget(), palette);
        QCOMPARE(rows->currentItem(), right);
        palette->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(palette));
        field->setFocus();
        QTest::mousePress(openAction, Qt::LeftButton);
        field->setText("rename tab");
        field->setText("split ri");
        QTest::mouseRelease(openAction, Qt::LeftButton);
        QCOMPARE(QApplication::activeModalWidget(), palette);
        openAction->setFocus();
        field->setText("no match here");
        QVERIFY(field->hasFocus());
        QTest::keyClicks(QApplication::focusWidget(), "x");
        QCOMPARE(field->text(), "no match herex");
        field->setText("split ri");
        QTest::keyPress(field, Qt::Key_Return);
        rows->clearSelection();
        QVERIFY(!openAction->isEnabled() && !palette->findChild<QPushButton *>("paletteExplain")->isEnabled());
        QVERIFY(!palette->findChild<QPushButton *>("paletteEdit")->isEnabled());
        rows->setCurrentItem(right, 0, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
        QTest::keyRelease(field, Qt::Key_Return);
        QCOMPARE(QApplication::activeModalWidget(), palette);
        QTest::keyPress(field, Qt::Key_Return);
        QInputMethodEvent ime("に", {}), commit;
        QApplication::sendEvent(field, &ime);
        QApplication::sendEvent(field, &commit);
        QTest::keyRelease(field, Qt::Key_Return);
        QCOMPARE(QApplication::activeModalWidget(), palette);
        if (!capture.isEmpty())
            QVERIFY(palette->grab().save(capture + ".palette.png", "PNG"));
        QTest::keyClick(field, Qt::Key_Return);
        auto *review = QApplication::activeModalWidget();
        QVERIFY(review && review->objectName() == "splitPlacement");
        QVERIFY(review->findChild<QLabel *>("splitTarget")->text().contains(panes[1]));
        QVERIFY(review->findChild<QToolButton *>("right")->isChecked());
        QTest::keyClick(review, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        screen->setFocus();
        search->click();
        dialog = QApplication::activeModalWidget();
        QVERIFY(dialog);
        dialog->findChild<QPushButton *>("searchActions")->click();
        palette = QApplication::activeModalWidget();
        QVERIFY(palette && palette->objectName() == "commandPalette");
        rows = palette->findChild<QTreeWidget *>("paletteRows");
        QTRY_VERIFY(!rows->findItems("navigation.park_seconds", Qt::MatchExactly).isEmpty());
        QCOMPARE(rows->currentItem()->text(0), "Split right");
        // An accept callback can synchronously replace the outgoing palette
        // before Qt deletes it. The old Open must not close Search or split.
        auto *output = dialog->findChild<QPushButton *>("searchOutput");
        QTRY_VERIFY(output->isEnabled());
        auto *old = qobject_cast<QDialog *>(palette);
        connect(old, &QDialog::finished, output, &QPushButton::click, Qt::SingleShotConnection);
        palette->findChild<QPushButton *>("paletteOpen")->click();
        auto *winner = QApplication::activeModalWidget();
        QVERIFY(winner && winner->objectName() == "outputSearch");
        QVERIFY(dialog->isVisible() && !old->isVisible());
        old->findChild<QPushButton *>("paletteOpen")->click();
        old->reject();
        QTRY_VERIFY(winner->findChild<QLineEdit *>("outputQuery")->hasFocus());
        QTest::keyClicks(QApplication::focusWidget(), "p");
        QCOMPARE(winner->findChild<QLineEdit *>("outputQuery")->text(), "p");
        QTest::keyClick(QApplication::focusWidget(), Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
        QVERIFY(!desk->findChild<QDialog *>("splitPlacement") || !desk->findChild<QDialog *>("splitPlacement")->isVisible());
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(screen->hasFocus());
        QTest::keyClick(screen, Qt::Key_J, Qt::ControlModifier);
        QTest::keyClick(screen, Qt::Key_K, Qt::ControlModifier);
        QTest::keyClicks(screen, "!");
        QTRY_VERIFY(screen->toPlainText().contains("keys-returned"));
    }

    void watchActivityEvents()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        desk->resize(1320, 730);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *origin = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled));
        origin->setFocus();
        QTest::keyClicks(origin, "echo kept");
        QTRY_VERIFY(origin->toPlainText().contains("echo kept"));
        desk->findChild<QPushButton *>("openActivity")->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *open = QApplication::activeModalWidget()->findChild<QPushButton *>("activityWatchOpen");
        QTRY_VERIFY(open && open->isEnabled());
        auto stage = [](const char *name) { puts(name); fflush(stdout); };
        stage("activity-ready");
        QTRY_VERIFY(QFile::exists("before-watch"));
        open->click();
        QTRY_VERIFY(!QApplication::activeModalWidget());
        auto *watch = desk->findChild<QDialog *>("activityWatch");
        QVERIFY(watch && watch->isVisible() && !watch->isModal());
        auto *events = watch->findChild<QTreeWidget *>("watchRows");
        auto *detail = watch->findChild<QPlainTextEdit *>("watchDetails");
        auto *pause = watch->findChild<QPushButton *>("watchPause");
        auto *reset = watch->findChild<QPushButton *>("watchReset");
        auto *status = watch->findChild<QLabel *>("watchStatus");
        auto *copy = watch->findChild<QPushButton *>("watchCopy");
        auto *lookup = watch->findChild<QPushButton *>("watchLookup");
        QVERIFY(events && detail && pause && reset && status && copy && lookup);
        QTRY_COMPARE(events->topLevelItemCount(), 1);
        events->setCurrentItem(events->topLevelItem(0));
        QCOMPARE(events->currentItem()->text(1), "Program opened");
        QVERIFY(lookup->isEnabled() && detail->isReadOnly() && detail->toPlainText().contains("Undo:"));
        lookup->click();
        QVERIFY(QApplication::clipboard()->text().startsWith("gentrix inspect " + QString(32, '1') + " --instance "));
        copy->click();
        const auto cursor = QApplication::clipboard()->text();
        pause->click();
        stage("watch-paused");
        QTRY_VERIFY(QFile::exists("after-recovery"));
        QCOMPARE(events->topLevelItemCount(), 1);
        copy->click();
        QCOMPARE(QApplication::clipboard()->text(), cursor);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        origin->setFocus();
        pause->click();
        QTRY_COMPARE(events->topLevelItemCount(), 3);
        QVERIFY(origin->hasFocus());
        QCOMPARE(events->currentItem(), events->topLevelItem(0));
        events->setCurrentItem(events->topLevelItem(1));
        events->findChild<QAction *>("explainEvent")->trigger();
        QVERIFY(detail->toPlainText().contains("Event record") && detail->toPlainText().contains("Recover this exact tab"));
        QVERIFY(!detail->toPlainText().contains("private-name"));
        if (!capture.isEmpty())
            QVERIFY(watch->grab().save(capture + ".watch.png", "PNG"));
        pause->click();
        stage("watch-burst");
        QTRY_VERIFY(QFile::exists("catch-up"));
        const auto previous = events->topLevelItem(2)->text(0).toULongLong();
        pause->click();
        QTRY_COMPARE(events->topLevelItemCount(), 256);
        for (int i = 0; i < 256; ++i)
            QCOMPARE(events->topLevelItem(i)->text(0).toULongLong(), previous + i + 1);
        QVERIFY(!events->currentItem() && !lookup->isEnabled() && detail->toPlainText().isEmpty());
        QVERIFY(status->text().contains("Latest 256"));
        pause->click();
        stage("watch-compact");
        QTRY_VERIFY(QFile::exists("compacted"));
        pause->click();
        QTRY_VERIFY(reset->isVisible() && status->text().contains("Gap"));
        QVERIFY(!pause->isEnabled());
        QCOMPARE(events->topLevelItemCount(), 256);
        if (!capture.isEmpty())
            QVERIFY(watch->grab().save(capture + ".watch-gap.png", "PNG"));
        reset->click();
        QTRY_VERIFY(pause->isEnabled() && status->text().startsWith("New snapshot"));
        QCOMPARE(events->topLevelItemCount(), 0);
        pause->click();
        origin->setFocus();
        QTest::keyClicks(origin, "-draft > watch-proof");
        QTest::keyClick(origin, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("watch-proof"));
        stage("watch-restart");
        QTRY_VERIFY(QFile::exists("replacement"));
        pause->click();
        QTRY_VERIFY(status->text().contains("Keeper changed"));
        QVERIFY(!pause->isEnabled() && !reset->isVisible());
        QCOMPARE(events->topLevelItemCount(), 0);
        watch->close();
    }

    void programActivity()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        desk->resize(1320, 730);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *activity = desk->findChild<QPushButton *>("openActivity");
        QTRY_VERIFY(activity->isEnabled() && activity->isVisible());
        auto *origin = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled));
        origin->setFocus();
        QTest::keyClicks(origin, "echo activity");
        QTRY_VERIFY(origin->toPlainText().contains("echo activity"));
        QTest::mouseClick(activity, Qt::LeftButton);
        auto *dialog = QApplication::activeModalWidget();
        QVERIFY(dialog && dialog->objectName() == "taskActivity");
        auto *field = dialog->findChild<QLineEdit *>("activityQuery");
        auto *rows = dialog->findChild<QTreeWidget *>("activityRows");
        auto *jump = dialog->findChild<QPushButton *>("activityJump");
        auto *observer = dialog->findChild<QPushButton *>("activityObserver");
        auto *refresh = dialog->findChild<QPushButton *>("activityRefresh");
        auto *preview = dialog->findChild<QPlainTextEdit *>("activityPreview");
        QTRY_VERIFY(field->hasFocus() && rows->topLevelItemCount() == 5);
        const auto address = [&](int i) { return QJsonDocument::fromJson(panes[i].toUtf8()).object(); };
        const auto task = [&](int i) { return address(i)["task"].toString(); };
        const auto watched = address(2);
        const auto pane = watched["target"].toObject()["pane"].toString();
        auto *first = rows->currentItem();
        QTest::keyClick(field, Qt::Key_K, Qt::ControlModifier);
        QVERIFY(rows->currentItem() != first && field->hasFocus());
        QTest::keyClick(field, Qt::Key_J, Qt::ControlModifier);
        QCOMPARE(rows->currentItem(), first);
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".activity.png", "PNG"));
        auto select = [&](int i) {
            field->setText(task(i));
            QTRY_VERIFY(rows->currentItem() && rows->currentItem()->data(0, Qt::UserRole).toString() == task(i));
        };
        select(3);
        QCOMPARE(rows->currentItem()->text(0), "Exited (17)");
        QCOMPARE(rows->currentItem()->text(1), "Still open");
        select(5);
        QCOMPARE(rows->currentItem()->text(0), "Signal 15");
        QCOMPARE(rows->currentItem()->text(1), "Drained");
        select(4);
        QCOMPARE(rows->currentItem()->text(2), "Parked");
        QVERIFY(!jump->isEnabled() && !observer->isEnabled());
        auto *retained = dialog->findChild<QPushButton *>("activityOutput");
        QTest::keyPress(retained, Qt::Key_Space);
        field->setText("task:" + task(4));
        QTest::keyRelease(retained, Qt::Key_Space);
        QCOMPARE(QApplication::activeModalWidget(), dialog);
        select(2);
        QVERIFY(jump->isEnabled() && observer->isEnabled());
        QVERIFY(preview->toPlainText().contains(pane) && !preview->toPlainText().contains("private-screen"));
        auto *reports = dialog->findChild<QPushButton *>("activityReports");
        QVERIFY(!preview->toPlainText().contains("Continue?"));
        auto *linked = dialog->findChild<QPushButton *>("linkedHistory");
        QVERIFY(linked && linked->isEnabled());
        auto *copy = dialog->findChild<QPushButton *>("activityCopy");
        auto *emergency = dialog->findChild<QPushButton *>("emergencyStop");
        QApplication::clipboard()->setText("untouched");
        for (auto *button : {reports, linked, copy, jump, observer, emergency}) {
            QVERIFY(button->isEnabled());
            QTest::mousePress(button, Qt::LeftButton);
            select(button == emergency ? 4 : 3);
            QVERIFY(button->isEnabled());
            QTest::mouseRelease(button, Qt::LeftButton);
            QCOMPARE(QApplication::activeModalWidget(), dialog);
            QCOMPARE(QApplication::clipboard()->text(), "untouched");
            select(2);
        }
        field->setFocus();
        QTest::keyPress(field, Qt::Key_Return);
        QCOMPARE(QApplication::activeModalWidget(), dialog);
        select(3);
        select(2);
        QTest::keyRelease(field, Qt::Key_Return);
        QCOMPARE(QApplication::activeModalWidget(), dialog);
        QInputMethodEvent composing("み", {}), committed;
        QApplication::sendEvent(field, &composing);
        QTest::keyClick(field, Qt::Key_Return);
        QApplication::sendEvent(field, &committed);
        QCOMPARE(QApplication::activeModalWidget(), dialog);
        QKeyEvent repeat(QEvent::KeyPress, Qt::Key_Return, Qt::NoModifier, {}, true);
        QApplication::sendEvent(field, &repeat);
        QTest::keyRelease(field, Qt::Key_Return);
        QCOMPARE(QApplication::activeModalWidget(), dialog);
        rows->clearSelection();
        QVERIFY(rows->currentItem() && preview->toPlainText().contains("Select a program"));
        for (auto *button : {reports, linked, copy, jump, observer, emergency}) QVERIFY(!button->isEnabled());
        QTest::keyClick(rows, Qt::Key_C, Qt::ControlModifier);
        QCOMPARE(QApplication::clipboard()->text(), "untouched");
        refresh->click();
        QTRY_VERIFY(refresh->isEnabled());
        QVERIFY(!rows->currentItem() && !jump->isEnabled() && !reports->isEnabled());
        QTest::keyClick(field, Qt::Key_Down);
        QTRY_VERIFY(rows->hasFocus() && jump->isEnabled() && reports->isEnabled());
        QCOMPARE(rows->currentItem()->data(0, Qt::UserRole).toString(), task(2));
        QTest::keyPress(rows, Qt::Key_Enter);
        refresh->click();
        QTRY_VERIFY(refresh->isEnabled() && jump->isEnabled());
        QTest::keyRelease(rows, Qt::Key_Enter);
        QCOMPARE(QApplication::activeModalWidget(), dialog);
        QVERIFY(!preview->toPlainText().contains("Continue?"));
        linked->click();
        auto *missing = QApplication::activeModalWidget();
        QVERIFY(missing && missing->objectName() == "gentsLinked");
        QTRY_VERIFY(missing->findChild<QLabel *>("gentsLinkedStatus")->text().contains("No saved history link"));
        QCOMPARE(missing->findChild<QPlainTextEdit *>("gentsLinkedDetails")->toPlainText(), "task:" + task(2));
        QVERIFY(!missing->findChild<QPushButton *>("gentsCheckRequest")->isEnabled());
        QTest::keyClick(missing, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
        reports->click();
        auto *claims = QApplication::activeModalWidget();
        QVERIFY(claims && claims->objectName() == "programReports");
        auto *records = claims->findChild<QTreeWidget *>("reportRecords");
        auto *text = claims->findChild<QPlainTextEdit *>("reportText");
        QTRY_COMPARE(records->topLevelItemCount(), 2);
        QCOMPARE(records->currentItem()->text(0), "blocked");
        QCOMPARE(records->currentItem()->text(1), "permission");
        QCOMPARE(records->currentItem()->text(2), "30%");
        QCOMPARE(records->currentItem()->text(3), "/review/test");
        QCOMPARE(records->currentItem()->text(4), "builder");
        QVERIFY(text->isReadOnly() && text->toPlainText().contains("<b>Continue?</b>�"));
        QVERIFY(text->toPlainText().contains("inherited from /"));
        if (!capture.isEmpty())
            QVERIFY(claims->grab().save(capture + ".reports.png", "PNG"));
        QTest::keyClick(records, Qt::Key_Down);
        QCOMPARE(records->currentItem()->text(0), "idle");
        QVERIFY(!text->toPlainText().contains("Continue?"));
        claims->findChild<QPushButton *>("reportRefresh")->click();
        QTRY_VERIFY(records->currentItem() && records->currentItem()->text(3) == "/");
        QTest::keyClick(claims, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
        select(3);
        reports->click();
        claims = QApplication::activeModalWidget();
        auto *summary = claims->findChild<QLabel *>("reportSummary");
        QTRY_VERIFY(summary->text().contains("Program status unknown"));
        QVERIFY(summary->text().contains("Exited (17)") && summary->text().contains("Output open"));
        QTest::keyClick(claims, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
        select(2);
        dialog->findChild<QPushButton *>("activityCopy")->click();
        QCOMPARE(QApplication::clipboard()->text(), "task:" + task(2));
        refresh->click();
        QTRY_VERIFY(refresh->isEnabled() && jump->isEnabled());
        QCOMPARE(field->text(), task(2));
        QProcess cli;
        cli.start(QCoreApplication::applicationDirPath() + "/gentrix",
                  {"park", watched["tab"].toString(), watched["tabRevision"].toString(), "unlimited"});
        QVERIFY(cli.waitForFinished(3000) && !cli.exitCode());
        const auto parked = QJsonDocument::fromJson(cli.readAllStandardOutput()).object()["changed"].toObject();
        refresh->click();
        QTRY_VERIFY(refresh->isEnabled() && !jump->isEnabled() && !rows->currentItem());
        QCOMPARE(field->text(), task(2));
        QVERIFY(!reports->isEnabled());
        cli.start(QCoreApplication::applicationDirPath() + "/gentrix",
                  {"recover", watched["tab"].toString(), parked["revision"].toString(),
                   parked["hold"].toObject()["operation"].toString()});
        QVERIFY(cli.waitForFinished(3000) && !cli.exitCode());
        QTest::keyClick(field, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(origin->hasFocus());
        QVERIFY(!desk->findChild<QWidget *>(pane));
        QTRY_VERIFY(activity->isEnabled());
        activity->click();
        dialog = QApplication::activeModalWidget();
        QVERIFY(dialog && dialog->objectName() == "taskActivity");
        field = dialog->findChild<QLineEdit *>("activityQuery");
        rows = dialog->findChild<QTreeWidget *>("activityRows");
        QTRY_VERIFY(field->hasFocus() && rows->topLevelItemCount() == 5);
        select(2);
        QTest::keyClick(field, Qt::Key_Return);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *back = desk->findChild<QPushButton *>("navigateBack");
        QTRY_VERIFY(back->isEnabled() && desk->findChild<QWidget *>(pane));
        auto *view = desk->findChild<QWidget *>(pane)->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(view->hasFocus() && view->toPlainText().contains("private-screen"));
        QVERIFY(!view->testAttribute(Qt::WA_InputMethodEnabled));
        back->click();
        QTRY_VERIFY(origin->hasFocus());
        QTest::keyClicks(origin, "-draft > proof");
        QTest::keyClick(origin, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("proof"));
    }

    void separateObserver()
    {
        auto desk = makeDesk({}, false);
        QPointer<QWidget> source = desk.get();
        showDesk(std::move(desk));
        QVERIFY(QTest::qWaitForWindowActive(source));
        auto *search = source->findChild<QPushButton *>("searchTasks");
        QTRY_VERIFY(search->isEnabled());
        auto *origin = source->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled));
        origin->setFocus();
        QTest::keyClicks(origin, "echo kept");
        QTRY_VERIFY(origin->toPlainText().contains("echo kept"));
        auto reader = []() -> QWidget * {
            for (auto *window : QApplication::topLevelWidgets())
                if (window->objectName() == "taskObserver" && window->isVisible())
                    return window;
            return nullptr;
        };
        auto checkRefusal = [&] {
            QPointer<QWidget> view = reader();
            QVERIFY(view);
            QTRY_COMPARE(view->findChild<QLabel *>("status")->text(), "Unavailable");
            QVERIFY(view->findChild<QLabel *>("hint")->text().startsWith("View unavailable:"));
            QVERIFY(view->findChild<QPlainTextEdit *>()->toPlainText().isEmpty());
            QVERIFY(!view->findChild<QPushButton *>("resumeInput")->isVisible());
            view->close();
            QTRY_VERIFY(!view);
            source->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(source));
        };
        const auto location = QJsonDocument::fromJson(panes[2].toUtf8()).object();
        Ticket pin{location["space"].toString(), location["tab"].toString(), location["task"].toString(),
                   location["target"].toObject(), location["tabRevision"].toString()};
        for (const auto &key : {"run", "attempt", "occupant"}) {
            auto stale = pin;
            stale.target[key] = QString(key) == "occupant" ? QString("2") : QString(32, '1');
            openObserver(stale);
            checkRefusal();
        }
        auto missing = pin;
        missing.task = QString(32, '1');
        openObserver(missing);
        checkRefusal();

        search->click();
        auto *dialog = QApplication::activeModalWidget();
        QVERIFY(dialog);
        auto *button = dialog->findChild<QPushButton *>("searchObserver");
        QVERIFY(button && !button->isEnabled());
        dialog->findChild<QLineEdit *>("searchQuery")->setText("task:" + pin.task);
        QTRY_VERIFY(button->isEnabled());
        QProcess cli;
        cli.setProgram(QCoreApplication::applicationDirPath() + "/gentrix");
        cli.setArguments({"park", pin.tab, pin.revision, "unlimited"});
        cli.start();
        QVERIFY(cli.waitForFinished(3000) && cli.exitCode() == 0);
        const auto parked = QJsonDocument::fromJson(cli.readAllStandardOutput()).object()["changed"].toObject();
        button->click();
        checkRefusal();
        cli.setArguments({"recover", pin.tab, parked["revision"].toString(), parked["hold"].toObject()["operation"].toString()});
        cli.start();
        QVERIFY(cli.waitForFinished(3000) && cli.exitCode() == 0);
        openObserver(pin); // Same original job, changed tab revision.
        checkRefusal();

        QTRY_VERIFY(search->isEnabled());
        search->click();
        dialog = QApplication::activeModalWidget();
        QVERIFY(dialog);
        auto *kind = dialog->findChild<QComboBox *>("searchKind");
        QTRY_VERIFY(kind->isEnabled());
        kind->setCurrentText("Processes");
        dialog->findChild<QLineEdit *>("searchQuery")->setText(panes[3]);
        button = dialog->findChild<QPushButton *>("searchObserver");
        QTRY_VERIFY(button->isEnabled());
        QTest::mouseClick(button, Qt::LeftButton);
        QPointer<QWidget> window = reader();
        QVERIFY(window && window->windowTitle().contains(pin.pane()));
        auto *text = window->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(text->toPlainText().contains("observer-ready") ||
                    window->findChild<QLabel *>("status")->text() == "Unavailable");
        QVERIFY2(text->toPlainText().contains("observer-ready"), qPrintable(window->findChild<QLabel *>("hint")->text()));
        QVERIFY(!text->testAttribute(Qt::WA_InputMethodEnabled));
        QCOMPARE(window->findChild<QLabel *>("status")->text(), "Read-only");
        QVERIFY(!window->findChild<QPushButton *>("resumeInput")->isVisible());
        QTest::keyClicks(text, "must-not-send");
        QVERIFY(origin->isVisible() && !source->findChild<QWidget *>(pin.pane()));
        QVERIFY(!source->findChild<QPushButton *>("navigateBack")->isEnabled());
        source->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(source));
        origin->setFocus();
        QTest::keyClicks(origin, "-draft > proof");
        QTest::keyClick(origin, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("proof"));
        source->close();
        QTRY_VERIFY(!source);
        QVERIFY(window->isVisible());
        puts("source-closed");
        fflush(stdout);
        QTRY_VERIFY_WITH_TIMEOUT(text->toPlainText().contains("still-watching"), 10000);
        QVERIFY(!text->toPlainText().contains("must-not-send"));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(window->grab().save(capture + ".observer.png", "PNG"));
        window->close();
        QTRY_VERIFY(!window);
    }

    void memoryEvidence()
    {
        const QJsonObject owner{{"boot", "b"}, {"keeper", "k"}}, target{{"instance", owner}, {"pane", "p"}};
        MemoryStrip strip(owner, target);
        strip.show();
        const QJsonObject host{{"swapTotalBytes", "0"}, {"swapFreeBytes", "0"}};
        const QJsonObject child{{"currentBytes", "12"}, {"max", "max"}, {"swapMax", QJsonObject{{"bytes", "0"}}}};
        const QJsonObject parent{{"currentBytes", "100"}, {"max", QJsonObject{{"bytes", "108"}}}};
        QJsonObject sample{{"instance", owner}, {"target", target}, {"leaderExited", false}, {"startMs", "1"}, {"endMs", "2"},
            {"host", host}, {"scope", QJsonObject{{"keeperInLeaf", false}, {"groups", QJsonArray{child, parent}}}}};
        strip.display(sample);
        auto *summary = strip.findChild<QLabel *>("memorySummary");
        auto *details = strip.findChild<QPushButton *>("memoryDetails");
        QVERIFY(summary->text().contains("RAM available Unknown") && summary->text().contains("Swap disabled"));
        QVERIFY(summary->text().contains("108 B (Parent 1)") && summary->text().contains("Isolation unverified"));
        details->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *rows = dialog->findChild<QTreeWidget *>("memoryLevels");
        QCOMPARE(rows->topLevelItem(0)->text(2), "Unknown");
        QCOMPARE(rows->topLevelItem(0)->text(3), "No cap");
        QCOMPARE(rows->topLevelItem(0)->text(5), "0 B");
        QCOMPARE(rows->topLevelItem(0)->text(6), "Unknown");
        rows->setCurrentItem(rows->topLevelItem(1));
        QVERIFY(dialog->findChild<QLabel *>("memoryFacts")->text().contains("Room to max: 8 B"));
        dialog->close();
        sample["leaderExited"] = true;
        strip.display(sample);
        QVERIFY(!details->isEnabled());
        sample["scope"] = QJsonValue::Null;
        strip.display(sample);
        QVERIFY(summary->text().contains("Leader exited"));
        auto bound = target;
        bound["run"] = "caller";
        MemoryStrip charged(owner, bound);
        charged.show();
        sample["target"] = bound;
        const QJsonObject origin{{"device", "1"}, {"inode", "7"}, {"run", "caller"}, {"build", "one"}};
        QJsonObject first{{"origin", origin}, {"groups", QJsonValue::Null}};
        sample["builds"] = QJsonArray{first};
        charged.display(sample);
        QVERIFY(!charged.buildCharge("caller").bytes);
        auto *open = charged.findChild<QPushButton *>("memoryDetails");
        QVERIFY(open->isEnabled());
        open->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *cost = QApplication::activeModalWidget();
        cost->findChild<QComboBox *>("memorySubject")->setCurrentIndex(1);
        QVERIFY(cost->findChild<QLabel *>("memoryHeading")->text().contains("Group unavailable"));
        QVERIFY(!cost->findChild<QTreeWidget *>("memoryLevels")->isVisible());
        cost->close();
        auto second = origin;
        second["inode"] = "8";
        second["build"] = "two";
        const auto measured = [parent](const QJsonObject &id) {
            return QJsonObject{{"origin", id}, {"groups", QJsonArray{QJsonObject{
                {"device", "1"}, {"inode", id["inode"]}, {"currentBytes", "13"}}, parent}}};
        };
        sample["builds"] = QJsonArray{measured(origin), measured(second)};
        charged.display(sample);
        QCOMPARE(charged.buildCharge("caller").bytes.value_or(0), 26u);
        sample["builds"] = QJsonArray{measured(origin), first};
        charged.display(sample);
        QVERIFY(!open->isEnabled() && !charged.buildCharge("caller").bytes);
        second["run"] = "wrong";
        sample["builds"] = QJsonArray{measured(second)};
        charged.display(sample);
        QVERIFY(!open->isEnabled());
        sample["target"] = QJsonObject{{"pane", "other"}};
        strip.display(sample);
        QVERIFY(!details->isEnabled() && !summary->text().contains("Leader exited"));
    }

    void buildWarning()
    {
        const auto target = QJsonDocument::fromJson(panes[1].toUtf8()).object();
        auto desk = makeDesk({}, false);
        desk->resize(1200, 720);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *watch = desk->findChild<PressureNotice *>();
        QTRY_VERIFY(watch && watch->current());
        auto linked = [&]() -> QJsonObject {
            for (const auto &alert : watch->report()["alerts"].toArray()) {
                const auto group = alert.toObject()["group"].toObject();
                for (const auto &value : group["builds"].toArray()) {
                    const auto origin = value.toObject();
                    if (origin["build"] == panes[2] && group["inode"] == origin["inode"] && group["device"] == origin["device"])
                        return group;
                }
            }
            return {};
        };
        QTRY_VERIFY_WITH_TIMEOUT(!linked().isEmpty(), 13000);
        QVERIFY(linked()["runs"].toArray().isEmpty());
        QVERIFY(watch->isVisible() && !QApplication::activeModalWidget());
        watch->click();
        auto modal = [] { return QApplication::activeModalWidget(); };
        QTRY_VERIFY(modal() && modal()->objectName() == "pressureWarnings");
        auto *warning = modal();
        auto *rows = warning->findChild<QTreeWidget *>("pressureRows");
        const auto hit = rows->findItems("Build group " + linked()["inode"].toString(), Qt::MatchExactly);
        QCOMPARE(hit.size(), 1);
        rows->setCurrentItem(hit.first());
        QCOMPARE(hit.first()->text(5), "0");
        QCOMPARE(hit.first()->text(6), "1");
        auto *review = warning->findChild<QPushButton *>("pressureReviewStop");
        auto *inspect = warning->findChild<QPushButton *>("pressureInspect");
        QVERIFY(review->isVisible() && !review->isEnabled());
        QVERIFY(inspect->isEnabled() && inspect->text().contains("build"));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) QVERIFY(warning->grab().save(capture + ".build-warning.png", "PNG"));
        inspect->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "memoryBreakdown");
        const auto heading = modal()->findChild<QLabel *>("memoryHeading")->text();
        QVERIFY(heading.contains(panes[2]) && heading.contains(target["run"].toString()));
        QCOMPARE(modal()->findChild<QTreeWidget *>("memoryLevels")->currentItem()->text(2), "16.0 MiB");
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), warning);
        QVERIFY(!review->isEnabled());
        QTest::keyClick(warning, Qt::Key_Escape);
        QTRY_VERIFY(!modal());
    }

    void groupedRecovery()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        const auto addresses = QJsonDocument::fromJson(panes[2].toUtf8()).array();
        const auto writerPane = addresses[0].toObject()["target"].toObject()["pane"].toString();
        const auto parked = addresses[2].toObject();
        auto desk = makeDesk({}, false);
        desk->resize(1380, 745);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *badge = desk->findChild<QPushButton *>("interruptedTasks");
        auto modal = [] { return QApplication::activeModalWidget(); };
        QTRY_VERIFY(desk->findChild<QWidget *>(writerPane));
        auto *writer = desk->findChild<QWidget *>(writerPane)->findChild<QPlainTextEdit *>();
        const bool live = panes[1] == "live";
        if (live) {
            QTRY_VERIFY(writer->testAttribute(Qt::WA_InputMethodEnabled));
            writer->setFocus();
            QTest::keyClicks(writer, "draft-before");
            QTRY_VERIFY(writer->toPlainText().contains("draft-before"));
            QVERIFY(!badge->isVisible());
            puts("writer-ready");
            fflush(stdout);
            QTRY_VERIFY(badge->isVisible() && badge->isEnabled() && badge->text() == "Recovery · 2 new");
            QVERIFY(writer->hasFocus() && !modal());
        } else {
            QTRY_VERIFY(badge->isVisible() && badge->isEnabled() && badge->text() == "Recovery · 4 new");
            QVERIFY(!writer->testAttribute(Qt::WA_InputMethodEnabled));
        }
        badge->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "taskActivity");
        auto *group = modal();
        auto *rows = group->findChild<QTreeWidget *>("activityRows");
        auto *dismiss = group->findChild<QPushButton *>("dismissInterruptions");
        auto *query = group->findChild<QLineEdit *>("activityQuery");
        QTRY_COMPARE(rows->topLevelItemCount(), live ? 2 : 4);
        QVERIFY(!group->findChild<QPushButton *>("emergencyStop")->isVisible());
        QVERIFY(!group->findChild<QPushButton *>("activityObserver")->isVisible());
        QVERIFY(!group->findChild<QPushButton *>("activityReports")->isVisible());
        auto *history = group->findChild<QPushButton *>("linkedHistory");
        QVERIFY(history && history->isVisible() && history->isEnabled());
        QVERIFY(dismiss->isEnabled());
        query->setText(parked["task"].toString());
        QVERIFY(!dismiss->isEnabled());
        auto *row = rows->currentItem();
        QVERIFY(row && row->text(2) == "Parked" && row->text(3) == "Other");
        history->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsLinked");
        QTRY_VERIFY(modal()->findChild<QLabel *>("gentsLinkedStatus")->text().contains("No saved history link"));
        QCOMPARE(modal()->findChild<QPlainTextEdit *>("gentsLinkedDetails")->toPlainText(), "task:" + parked["task"].toString());
        modal()->close();
        QTRY_COMPARE(modal(), group);
        QCOMPARE(rows->currentItem(), row);
        QVERIFY(!group->findChild<QPushButton *>("activityJump")->isEnabled());
        QTest::keyPress(query, Qt::Key_Return);
        query->clear();
        query->setText(parked["task"].toString());
        QTest::keyRelease(query, Qt::Key_Return);
        QCOMPARE(modal(), group);
        QTest::keyClick(query, Qt::Key_Return);
        QTRY_VERIFY(modal() && modal()->objectName() == "ownerRecovery");
        const auto facts = modal()->findChild<QPlainTextEdit *>("ownerEvidence")->toPlainText();
        QVERIFY(facts.contains(parked["task"].toString()) && facts.contains(parked["tab"].toString()) &&
                facts.contains(parked["space"].toString()) && facts.contains("Cause · Unknown"));
        modal()->close();
        QTRY_COMPARE(modal(), group);
        query->clear();
        QVERIFY(dismiss->isEnabled());
        if (!live) {
            if (!capture.isEmpty()) QVERIFY(group->grab().save(capture + ".grouped-recovery.png", "PNG"));
            return;
        }
        puts("snapshot-ready");
        fflush(stdout);
        QTRY_VERIFY(QFile::exists("third-lost"));
        QCOMPARE(rows->topLevelItemCount(), 2);
        dismiss->click();
        QTRY_VERIFY(!modal() && badge->isVisible() && badge->isEnabled() && badge->text() == "Recovery · 1 new");
        badge->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "taskActivity");
        QTRY_COMPARE(modal()->findChild<QTreeWidget *>("activityRows")->topLevelItemCount(), 3);
        modal()->findChild<QPushButton *>("dismissInterruptions")->click();
        QTRY_VERIFY(!modal() && !badge->isVisible());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(writer->hasFocus() && writer->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(writer, "-after");
        QTest::keyClick(writer, Qt::Key_Return);
        QTRY_VERIFY(writer->toPlainText().contains("retfa-erofeb-tfard"));
        desk->findChild<QPushButton *>("openActivity")->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "taskActivity");
        auto *all = modal()->findChild<QTreeWidget *>("activityRows");
        QTRY_COMPARE(all->topLevelItemCount(), 5);
        QVERIFY(!modal()->findChild<QPushButton *>("dismissInterruptions"));
        QVERIFY(modal()->findChild<QPushButton *>("activityOutput")->isVisible());
    }

    void interruptedOwner()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        const auto location = QJsonDocument::fromJson(panes[1].toUtf8()).object();
        const auto task = location["task"].toString(), pane = location["target"].toObject()["pane"].toString();
        auto desk = makeDesk({}, false);
        desk->resize(1280, 690);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[2]));
        auto *writer = desk->findChild<QWidget *>(panes[2])->findChild<QPlainTextEdit *>();
        auto *leaf = desk->findChild<QWidget *>(pane);
        auto *output = leaf->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(output->toPlainText().contains("ready-to-interrupt"));
        QTRY_VERIFY(writer->testAttribute(Qt::WA_InputMethodEnabled));
        writer->setFocus();
        QTest::keyClicks(writer, "draft-before");
        QTRY_VERIFY(writer->toPlainText().contains("draft-before"));
        puts("owner-visible");
        fflush(stdout);
        auto *button = leaf->findChild<QPushButton *>("resumeInput");
        QTRY_VERIFY(button->isVisible() && button->text() == "Recovery details…");
        QVERIFY(writer->hasFocus() && writer->testAttribute(Qt::WA_InputMethodEnabled));
        QVERIFY(!output->testAttribute(Qt::WA_InputMethodEnabled));
        QVERIFY(output->toPlainText().contains("ready-to-interrupt"));
        QVERIFY(leaf->findChild<QLabel *>("hint")->text().contains("Process state unknown"));
        QTest::keyClicks(writer, "-after");
        QTest::keyClick(writer, Qt::Key_Return);
        QTRY_VERIFY(writer->toPlainText().contains("retfa-erofeb-tfard"));
        if (!capture.isEmpty()) QVERIFY(desk->grab().save(capture + ".interrupted-pane.png", "PNG"));
        button->click();
        auto modal = [] { return QApplication::activeModalWidget(); };
        QTRY_VERIFY(modal() && modal()->objectName() == "ownerRecovery");
        auto *card = modal();
        auto *evidence = card->findChild<QPlainTextEdit *>("ownerEvidence");
        QVERIFY(evidence->isReadOnly());
        const auto facts = evidence->toPlainText();
        QVERIFY(facts.contains(task) && facts.contains(pane) && facts.contains(location["target"].toObject()["run"].toString()));
        QVERIFY(facts.contains("No exit observed") && facts.contains("Cause · Unknown") && !facts.contains("ready-to-interrupt"));
        if (!capture.isEmpty()) QVERIFY(card->grab().save(capture + ".owner-evidence.png", "PNG"));
        card->findChild<QPushButton *>("linkedHistory")->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "gentsLinked");
        QTRY_VERIFY(modal()->findChild<QLabel *>("gentsLinkedStatus")->text().contains("No saved history link"));
        QVERIFY(!modal()->findChild<QPushButton *>("gentsCheckRequest")->isEnabled());
        QVERIFY(!modal()->findChild<QPushButton *>("gentsReadMessage")->isEnabled());
        modal()->close();
        QTRY_COMPARE(modal(), card);
        card->findChild<QPushButton *>("ownerSavedText")->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "savedOutput");
        modal()->close();
        QTRY_COMPARE(modal(), card);
        card->close();
        QTRY_VERIFY(!modal());
        desk->findChild<QPushButton *>("openActivity")->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "taskActivity");
        auto *activity = modal();
        auto *rows = activity->findChild<QTreeWidget *>("activityRows");
        QTRY_COMPARE(rows->topLevelItemCount(), 2);
        QCOMPARE(rows->topLevelItem(0)->data(0, Qt::UserRole).toString(), task);
        QCOMPARE(rows->topLevelItem(0)->text(1), "Unknown");
        QVERIFY(!activity->findChild<QPushButton *>("emergencyStop")->isEnabled());
        QVERIFY(!activity->findChild<QPushButton *>("activityReports")->isEnabled());
        activity->findChild<QPushButton *>("activityOutput")->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "ownerRecovery");
        QCOMPARE(modal()->findChild<QPlainTextEdit *>("ownerEvidence")->toPlainText(), facts);
        modal()->close();
        activity->close();
        auto reopened = makeDesk({}, true);
        reopened->show();
        QTRY_VERIFY(reopened->findChild<QWidget *>(pane));
        auto *view = reopened->findChild<QWidget *>(pane);
        QTRY_COMPARE(view->findChild<QPushButton *>("resumeInput")->text(), "Recovery details…");
        QVERIFY(!view->focusProxy()->testAttribute(Qt::WA_InputMethodEnabled));
    }

    void managedResources()
    {
        const auto lost = QJsonDocument::fromJson(panes[1].toUtf8()).object();
        const auto live = QJsonDocument::fromJson(panes[2].toUtf8()).object();
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        QWidget window;
        window.show();
        showResourceOverview(&window, live["instance"].toObject());
        auto modal = [] { return QApplication::activeModalWidget(); };
        QTRY_VERIFY(modal() && modal()->objectName() == "resourceOverview");
        auto *overview = modal();
        QTRY_VERIFY(overview->findChild<QPushButton *>("overviewRefresh")->isEnabled());
        auto *rows = overview->findChild<QTreeWidget *>("overviewRows");
        auto *details = overview->findChild<QPushButton *>("overviewDetails");
        QCOMPARE(rows->topLevelItemCount(), 2);
        rows->sortItems(2, Qt::DescendingOrder);
        auto *missing = rows->topLevelItem(1);
        QCOMPARE(missing->data(0, Qt::UserRole + 1).toJsonObject(), lost);
        rows->setCurrentItem(missing);
        QVERIFY(!details->isEnabled());
        QCOMPARE(missing->text(8), "Owner unavailable");
        for (int column : {2, 3, 4, 9, 10}) QCOMPARE(missing->text(column), "Unknown");
        if (!capture.isEmpty()) QVERIFY(overview->grab().save(capture + ".owner-loss.png", "PNG"));
        rows->setCurrentItem(rows->topLevelItem(0));
        QVERIFY(details->isEnabled());
        details->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "taskResources");
        auto *memory = modal()->findChild<QPushButton *>("memoryDetails");
        QTRY_VERIFY(memory && memory->isEnabled());
        memory->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "memoryBreakdown");
        const auto text = modal()->findChild<QLabel *>("memoryHeading")->text();
        QVERIFY(text.contains("Original group") && text.contains("Separate PTY owner at launch"));
        QVERIFY(text.contains("Shared parent limits") && text.contains("Max 96.0 MiB / 96.0 MiB"));
        if (!capture.isEmpty()) QVERIFY(modal()->grab().save(capture + ".managed.png", "PNG"));
        overview->close();
    }

    void buildResources()
    {
        const auto target = QJsonDocument::fromJson(panes[1].toUtf8()).object();
        const auto run = target["run"].toString();
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        QWidget window;
        window.show();
        showResourceOverview(&window, target["instance"].toObject());
        auto modal = [] { return QApplication::activeModalWidget(); };
        QTRY_VERIFY(modal() && modal()->objectName() == "resourceOverview");
        auto *overview = modal();
        QTRY_VERIFY(overview->findChild<QPushButton *>("overviewRefresh")->isEnabled());
        auto *rows = overview->findChild<QTreeWidget *>("overviewRows");
        QCOMPARE(rows->topLevelItemCount(), 2);
        rows->sortItems(5, Qt::DescendingOrder);
        auto *worker = rows->topLevelItem(0);
        QCOMPARE(worker->data(0, Qt::UserRole + 1).toJsonObject(), target);
        QVERIFY(worker->text(5).endsWith(" MiB") && worker->text(5) != "0.0 MiB");
        QCOMPARE(rows->topLevelItem(1)->text(5), "None");
        rows->setCurrentItem(worker);
        if (!capture.isEmpty()) QVERIFY(overview->grab().save(capture + ".build-charge.png", "PNG"));
        auto inspect = [&](QWidget *parent, const QString &label) {
            auto *details = parent->findChild<QPushButton *>("memoryDetails");
            QTRY_VERIFY(details && details->isEnabled());
            details->click();
            QTRY_VERIFY(modal() && modal()->objectName() == "memoryBreakdown");
            auto *selector = modal()->findChild<QComboBox *>("memorySubject");
            QVERIFY(selector && selector->isVisible());
            QCOMPARE(selector->count(), 2);
            QCOMPARE(selector->currentText(), label);
            QTest::keyClick(selector, Qt::Key_Down);
            auto *heading = modal()->findChild<QLabel *>("memoryHeading");
            QVERIFY(heading->text().contains(run) && heading->text().contains(panes[2]));
            QVERIFY(heading->text().contains("Max 96.0 MiB / 96.0 MiB"));
            auto *leaf = modal()->findChild<QTreeWidget *>("memoryLevels")->topLevelItem(0);
            QCOMPARE(leaf->text(2), "64.0 MiB");
            QCOMPARE(leaf->text(3), "96.0 MiB");
            QCOMPARE(leaf->text(5), "0 B");
            if (!capture.isEmpty()) QVERIFY(modal()->grab().save(capture + ".build-levels.png", "PNG"));
            QTest::keyClick(selector, Qt::Key_Up);
            QVERIFY(!heading->text().contains(panes[2]));
            QTest::keyClick(modal(), Qt::Key_Escape);
            QTRY_COMPARE(modal(), parent);
        };
        inspect(overview, "Keeper group");
        QCOMPARE(rows->currentItem(), worker);
        overview->findChild<QPushButton *>("overviewDetails")->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "taskResources");
        inspect(modal(), "Task leader group");
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), overview);
        QCOMPARE(rows->currentItem(), worker);
        overview->close();
    }

    void pressureEpisodes()
    {
        const auto target = QJsonDocument::fromJson(panes[2].toUtf8()).object()["target"].toObject();
        const auto owner = target["instance"].toObject();
        const auto run = target["run"].toString();
        QWidget window;
        auto *box = new QVBoxLayout(&window);
        auto *draft = new QLineEdit;
        auto *notice = new PressureNotice;
        box->addWidget(draft);
        box->addWidget(notice);
        window.show();
        QVERIFY(QTest::qWaitForWindowActive(&window));
        draft->setFocus();
        QTest::keyClicks(draft, "unsubmitted text");
        QJsonObject group{{"device", "8"}, {"inode", "104"}, {"keeper", true}, {"runs", QJsonArray{run}}};
        QJsonObject reason{{"signal", "max"}, {"phase", "warning"}, {"sinceMs", "2000"}};
        QJsonObject warning{{"openedMs", "8000"}, {"critical", false}};
        auto update = [&](int revision, bool active = true) {
            warning["group"] = group;
            warning["reasons"] = QJsonArray{reason};
            return notice->receive(owner, {{"instance", owner}, {"revision", QString::number(revision)},
                {"sampledMs", QString::number(8000 + revision * 2000)}, {"alerts", active ? QJsonArray{warning} : QJsonArray{}}});
        };
        QVERIFY(update(1));
        QVERIFY(notice->isVisible() && notice->text().contains("pressure"));
        QVERIFY(notice->accessibleName().contains("Near memory cap"));
        QVERIFY(!QApplication::activeModalWidget() && draft->hasFocus());
        notice->inspect(&window);
        auto modal = [] { return QApplication::activeModalWidget(); };
        QTRY_VERIFY(modal() && modal()->objectName() == "pressureWarnings");
        auto *dialog = modal();
        auto *rows = dialog->findChild<QTreeWidget *>("pressureRows");
        auto *inspect = dialog->findChild<QPushButton *>("pressureInspect");
        auto *runs = dialog->findChild<QComboBox *>("pressureRuns");
        QVERIFY(inspect && inspect->isEnabled() && runs->currentText() == run);
        QCOMPARE(rows->currentItem()->text(4), "8 s");
        const auto key = rows->currentItem()->data(0, Qt::UserRole);
        reason["phase"] = "critical";
        warning["critical"] = true;
        const QString other(32, '9');
        group["runs"] = QJsonArray{other, run};
        QVERIFY(update(2));
        QCOMPARE(modal(), dialog);
        QCOMPARE(rows->topLevelItemCount(), 1);
        QCOMPARE(rows->currentItem()->data(0, Qt::UserRole), key);
        QCOMPARE(rows->currentItem()->text(3), "Critical");
        QCOMPARE(runs->currentText(), run);
        QVERIFY(notice->text().contains("critical"));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".memory-warning.png", "PNG"));
        inspect->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "resourceOverview");
        auto *result = modal()->findChild<QTreeWidget *>("overviewRows");
        QTRY_VERIFY(modal()->findChild<QPushButton *>("overviewRefresh")->isEnabled());
        QVERIFY(result->currentItem());
        QCOMPARE(result->currentItem()->data(0, Qt::UserRole + 1).toJsonObject(), target);
        QCOMPARE(modal()->findChild<QLineEdit *>("overviewFilter")->text(), "run:" + run);
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), dialog);
        group["runs"] = QJsonArray{other};
        reason["phase"] = "unknown";
        QVERIFY(update(3));
        QVERIFY(notice->text().contains("uncertain"));
        QVERIFY(!inspect->isEnabled() && runs->currentIndex() < 0);
        reason["phase"] = "recovering";
        QVERIFY(update(4));
        QVERIFY(notice->text().contains("easing"));
        QVERIFY(update(5, false));
        QVERIFY(!notice->isVisible() && rows->topLevelItemCount() == 0);
        warning["openedMs"] = "18000";
        reason["phase"] = "warning";
        QVERIFY(update(6));
        QVERIFY(!rows->currentItem() && !inspect->isEnabled());
        group["keeper"] = false;
        group["runs"] = QJsonArray{};
        reason["phase"] = "unknown";
        QVERIFY(update(7));
        auto *uncertain = rows->topLevelItem(0);
        QCOMPARE(uncertain->text(0), "Unverified group 104");
        QCOMPARE(uncertain->text(4), "Unknown");
        QCOMPARE(uncertain->text(5), "Unknown");
        rows->setCurrentItem(uncertain);
        QVERIFY(!runs->isEnabled() && !inspect->isEnabled());
        // No fallback to the caller when the admitted group has gone.
        QJsonObject build{{"run", run}, {"build", other}, {"device", "8"}, {"inode", "104"}};
        group["builds"] = QJsonArray{build};
        reason["phase"] = "critical";
        QVERIFY(update(8));
        runs->setCurrentIndex(0);
        QVERIFY(inspect->isEnabled());
        inspect->click();
        QTRY_VERIFY(dialog->findChild<QLabel *>("pressureState")->text().contains("could not be verified"));
        QCOMPARE(modal(), dialog);
        build["inode"] = "105";
        group["builds"] = QJsonArray{build};
        QVERIFY(update(9));
        QVERIFY(runs->currentIndex() < 0 && !inspect->isEnabled());
        QVERIFY(!notice->receive(owner, {{"instance", QJsonObject{}}, {"revision", "8"}}));
        QVERIFY(!notice->current() && notice->text().contains("paused"));
        QVERIFY(!inspect->isEnabled() && rows->topLevelItemCount() == 1);
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(!modal());
        QCOMPARE(draft->text(), "unsubmitted text");
    }

    void resourceComparison()
    {
        const auto modal = [] { return QApplication::activeModalWidget(); };
        const auto target = QJsonDocument::fromJson(panes[2].toUtf8()).object();
        const auto task = target["task"].toString();
        const auto worker = target["target"].toObject()["pane"].toString();
        auto desk = makeDesk({}, false);
        desk->resize(1240, 730);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *origin = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled));
        origin->setFocus();
        QTest::keyClicks(origin, "echo kept");
        QTRY_VERIFY(origin->toPlainText().contains("echo kept"));
        auto *watch = desk->findChild<PressureNotice *>();
        QTRY_VERIFY(watch && watch->current());
        QCOMPARE(watch->report()["instance"], target["target"].toObject()["instance"]);
        auto open = [&] {
            // Parking the other task may still be reconciling in this window.
            auto *search = desk->findChild<QPushButton *>("searchTasks");
            QTRY_VERIFY(search && search->isEnabled());
            search->click();
            QTRY_VERIFY(modal() && modal()->findChild<QPushButton *>("searchActions"));
            modal()->findChild<QPushButton *>("searchActions")->click();
            auto *field = modal()->findChild<QLineEdit *>("paletteQuery");
            field->setText("compare task resources");
            QTest::keyClick(field, Qt::Key_Return);
            QTRY_VERIFY(modal() && modal()->objectName() == "resourceOverview");
            QTRY_VERIFY(modal()->findChild<QPushButton *>("overviewRefresh")->isEnabled());
        };
        open();
        auto *dialog = modal();
        auto *table = dialog->findChild<QTreeWidget *>("overviewRows");
        auto *filter = dialog->findChild<QLineEdit *>("overviewFilter");
        auto *details = dialog->findChild<QPushButton *>("overviewDetails");
        auto *refresh = dialog->findChild<QPushButton *>("overviewRefresh");
        auto *status = dialog->findChild<QLabel *>("overviewStatus");
        QVERIFY2(table && table->topLevelItemCount() == 4, qPrintable(status->text()));
        auto *warnings = dialog->findChild<QPushButton *>("overviewWarnings");
        QVERIFY(warnings && warnings->isEnabled());
        warnings->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "pressureWarnings");
        QCOMPARE(modal()->findChild<QTreeWidget *>("pressureRows")->topLevelItemCount(), watch->report()["alerts"].toArray().size());
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), dialog);
        auto *host = dialog->findChild<QLabel *>("memorySummary");
        auto *memory = dialog->findChild<QPushButton *>("memoryDetails");
        QVERIFY2(host && host->text().contains("RAM available") && host->text().contains("Host stalls"), qPrintable(host->text()));
        QVERIFY(memory && memory->isEnabled());
        memory->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "memoryBreakdown");
        auto *levels = modal()->findChild<QTreeWidget *>("memoryLevels");
        auto *heading = modal()->findChild<QLabel *>("memoryHeading");
        QVERIFY(heading->text().contains("Keeper group"));
        const auto count = levels->topLevelItemCount();
        if (count) {
            QCOMPARE(levels->topLevelItem(0)->text(0), "Leaf");
            if (count > 1) {
                QTest::keyClick(levels, Qt::Key_Down);
                QVERIFY(modal()->findChild<QLabel *>("memoryFacts")->text().contains("Parent 1"));
            }
        } else {
            QVERIFY(heading->text().contains("unavailable"));
        }
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), dialog);
        const auto id = [](QTreeWidgetItem *row) { return row->data(0, Qt::UserRole).toString(); };
        auto *first = table->topLevelItem(0);
        QCOMPARE(id(first), task);
        QVERIFY(table->selectionModel()->isRowSelected(0));
        table->clearSelection();
        filter->setText(task);
        filter->clear();
        QVERIFY(!details->isEnabled() && table->selectedItems().isEmpty());
        table->setCurrentItem(first);
        QCOMPARE(first->data(0, Qt::UserRole + 1).toJsonObject(), target["target"].toObject());
        QCOMPARE(first->text(4), "11");
        table->sortItems(4, Qt::AscendingOrder);
        QCOMPARE(id(table->topLevelItem(0)), panes[5]);
        QCOMPARE(table->topLevelItem(2)->text(4), "2");
        QCOMPARE(id(table->topLevelItem(3)), task);
        table->sortItems(2, Qt::DescendingOrder);
        table->setCurrentItem(first);
        filter->setText(panes[4]);
        QVERIFY(!details->isEnabled());
        QTreeWidgetItem *parked = nullptr;
        for (int i = 0; i < 4; ++i) {
            auto *row = table->topLevelItem(i);
            for (int col = 0; col < table->columnCount(); ++col)
                QVERIFY(!row->text(col).contains("private-"));
            if (!row->isHidden()) {
                QVERIFY(!parked);
                parked = row;
            }
        }
        QVERIFY(parked && id(parked) == panes[4] && parked->text(1).contains("parked", Qt::CaseInsensitive));
        filter->clear();
        table->setCurrentItem(first);
        QVERIFY(details->isEnabled());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".compare-tasks.png", "PNG"));
        dialog->resize(575, 465);
        QTRY_VERIFY(details->isVisible() && refresh->isVisible());
        QProcess park;
        park.start(QCoreApplication::applicationDirPath() + "/gentrix",
                   {"park", target["tab"].toString(), target["tabRevision"].toString(), "unlimited"});
        QTRY_COMPARE(park.state(), QProcess::NotRunning);
        QCOMPARE(park.exitCode(), 0);
        table->horizontalScrollBar()->setValue(84);
        const int left = table->horizontalScrollBar()->value();
        QVERIFY(left > 0);
        refresh->click();
        QVERIFY(!memory->isEnabled() && !details->isEnabled());
        QTRY_VERIFY(refresh->isEnabled());
        QVERIFY(table->currentItem() && id(table->currentItem()) == task);
        QVERIFY(table->currentItem()->text(1).contains("parked", Qt::CaseInsensitive));
        QTRY_COMPARE(table->horizontalScrollBar()->value(), left);
        QVERIFY(memory->isEnabled());
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".compare-tasks-narrow.png", "PNG"));
        details->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "taskResources");
        auto *summary = modal()->findChild<QLabel *>("resourceSummary");
        QTRY_VERIFY2(summary->text().contains("Leader PID " + panes[3]), qPrintable(summary->text()));
        auto *rows = modal()->findChild<QTreeWidget *>("resourceRows");
        QCOMPARE(rows->topLevelItemCount(), 11);
        auto *resources = modal();
        auto *inspect = resources->findChild<QPushButton *>("memoryDetails");
        QTRY_VERIFY(inspect->isEnabled());
        inspect->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "memoryBreakdown");
        heading = modal()->findChild<QLabel *>("memoryHeading");
        QVERIFY2(heading->text().contains(count ? "Leader shares the keeper group" : "Leader group unavailable"), qPrintable(heading->text()));
        QCOMPARE(modal()->findChild<QTreeWidget *>("memoryLevels")->topLevelItemCount(), count);
        if (!capture.isEmpty())
            QVERIFY(modal()->grab().save(capture + ".memory-leader.png", "PNG"));
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), resources);
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), dialog);
        QVERIFY(origin->isVisible() && !desk->findChild<QWidget *>(worker));
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(!modal());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(origin->hasFocus());
        QTest::keyClicks(origin, "-draft > resource-proof");
        QTest::keyClick(origin, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("resource-proof"));
        open();
        dialog = modal();
        puts("resources-ready");
        fflush(stdout);
        QTRY_VERIFY(QFile::exists("replacement"));
        QTRY_VERIFY(!watch->current() && watch->text().contains("paused"));
        refresh = dialog->findChild<QPushButton *>("overviewRefresh");
        refresh->click();
        QTRY_VERIFY(refresh->isEnabled());
        QVERIFY(!dialog->findChild<QPushButton *>("overviewDetails")->isEnabled());
        QVERIFY(!dialog->findChild<QPushButton *>("memoryDetails")->isEnabled());
        QVERIFY(!dialog->findChild<QLabel *>("memorySummary")->text().contains("available "));
        QCOMPARE(dialog->findChild<QTreeWidget *>("overviewRows")->topLevelItemCount(), 0);
        QVERIFY(dialog->findChild<QLabel *>("overviewStatus")->text().contains("keeper", Qt::CaseInsensitive));
        QTest::keyClick(dialog, Qt::Key_Escape);
    }

    void outputSearch()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *search = desk->findChild<QPushButton *>("searchTasks");
        auto modal = [] { return QApplication::activeModalWidget(); };
        QTRY_VERIFY(search->isEnabled());
        auto *origin = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled));
        origin->setFocus();
        QTest::keyClicks(origin, "echo kept");
        QTRY_VERIFY(origin->toPlainText().contains("echo kept"));
        search->click();
        auto *parent = modal();
        auto *open = parent->findChild<QPushButton *>("searchOutput");
        QTRY_VERIFY(open->isEnabled());
        auto *place = parent->findChild<QComboBox *>("searchSpace");
        place->setCurrentText("Group");
        parent->findChild<QLineEdit *>("searchQuery")->setText("build");
        parent->findChild<QComboBox *>("searchState")->setCurrentText("Parked");
        QTest::keyClick(open, Qt::Key_Space);
        auto *dialog = modal();
        QVERIFY(dialog && dialog->objectName() == "outputSearch");
        auto *query = dialog->findChild<QLineEdit *>("outputQuery");
        auto *rows = dialog->findChild<QTreeWidget *>("outputMatches");
        auto *scan = dialog->findChild<QPushButton *>("outputScan");
        auto *read = dialog->findChild<QPushButton *>("outputRead");
        auto *jump = dialog->findChild<QPushButton *>("outputJump");
        auto *status = dialog->findChild<QLabel *>("outputCoverage");
        auto *details = dialog->findChild<QLabel *>("outputMatchDetails");
        auto *state = dialog->findChild<QComboBox *>("outputState");
        auto *history = dialog->findChild<QCheckBox *>("outputRecent");
        QCOMPARE(state->currentText(), "Parked");
        QCOMPARE(dialog->findChild<QComboBox *>("outputSpace")->currentText(), "Group");
        QVERIFY(query->text().isEmpty() && !scan->isEnabled() && !history->isChecked());
        QTest::keyClicks(query, "ABcd-quiet");
        QVERIFY(scan->isEnabled() && !read->isEnabled() && status->text().contains("Choose Scan"));
        QTRY_VERIFY(query->hasFocus());
        QTest::keyPress(query, Qt::Key_Return);
        QVERIFY(scan->isEnabled());
        history->click();
        history->click();
        QTest::keyRelease(query, Qt::Key_Return);
        QInputMethodEvent compose("に", {}), end;
        QApplication::sendEvent(query, &compose);
        QTest::keyClick(query, Qt::Key_Return);
        QApplication::sendEvent(query, &end);
        QKeyEvent repeat(QEvent::KeyPress, Qt::Key_Return, Qt::NoModifier, {}, true);
        QApplication::sendEvent(query, &repeat);
        QTest::keyClick(query, Qt::Key_Return, Qt::AltModifier);
        QVERIFY(scan->isEnabled() && status->text().contains("Choose Scan"));
        QTest::mousePress(scan, Qt::LeftButton);
        query->setText("new scope");
        query->setText("ABcd-quiet");
        QTest::mouseRelease(scan, Qt::LeftButton);
        QVERIFY(scan->isEnabled() && status->text().contains("Choose Scan"));
        QTest::keyClick(query, Qt::Key_Return);
        QTRY_VERIFY(status->text().contains("0 matched · 1 of 1 scanned"));
        history->click();
        scan->click();
        QVERIFY(!scan->isEnabled());
        state->setCurrentText("Open");
        QTRY_VERIFY(scan->isEnabled());
        QVERIFY(!rows->currentItem() && !read->isEnabled() && !jump->isEnabled());
        state->setCurrentText("Parked");
        scan->click();
        QTRY_VERIFY(read->isEnabled());
        QVERIFY(!jump->isEnabled() && details->text().contains(panes[3]));
        QCOMPARE(rows->currentItem()->text(0), "Old build");
        QCOMPARE(rows->currentItem()->text(3), "History -1");
        QVERIFY(!details->text().contains("quiet"));
        rows->setFocus();
        QTest::keyPress(rows, Qt::Key_Return);
        rows->clearSelection();
        QVERIFY(!read->isEnabled() && !jump->isEnabled() && details->text().isEmpty());
        rows->setCurrentItem(rows->topLevelItem(0), 0, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
        QTest::keyRelease(rows, Qt::Key_Return);
        QCOMPARE(modal(), dialog);
        QTest::keyPress(rows, Qt::Key_Return);
        QCOMPARE(modal(), dialog);
        QTest::keyRelease(rows, Qt::Key_Return);
        auto *evidence = modal();
        QVERIFY(evidence && evidence != dialog);
        read->click();
        scan->click();
        parent->findChild<QPushButton *>("searchActions")->click();
        QCOMPARE(modal(), evidence);
        QVERIFY(scan->isEnabled());
        auto *text = evidence->findChild<QPlainTextEdit *>("retainedOutput");
        QVERIFY(text && text->isReadOnly());
        QTRY_COMPARE(text->textCursor().selectedText(), QString("AB\u2029cd-quiet"));
        QTest::keyClick(evidence, Qt::Key_Escape);
        QTRY_COMPARE(modal(), dialog);
        state->setCurrentIndex(0);
        scan->click();
        QTRY_COMPARE(rows->topLevelItemCount(), 2);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".output-search.png", "PNG"));
        dialog->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(dialog));
        query->setFocus();
        QTest::mousePress(read, Qt::LeftButton);
        rows->setCurrentItem(rows->topLevelItem(1));
        QTest::mouseRelease(read, Qt::LeftButton);
        QCOMPARE(modal(), dialog);
        QVERIFY(jump->isEnabled() && details->text().contains(panes[2]));
        jump->setFocus();
        rows->clearSelection();
        QVERIFY(!read->isEnabled() && !jump->isEnabled() && query->hasFocus());
        QTest::keyClicks(QApplication::focusWidget(), "z");
        QCOMPARE(query->text(), "ABcd-quietz");
        QVERIFY(!jump->isEnabled() && !read->isEnabled() && !rows->currentItem());
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_COMPARE(modal(), parent);
        QCOMPARE(parent->findChild<QLineEdit *>("searchQuery")->text(), "build");
        QTest::keyClick(parent, Qt::Key_Escape);
        QTRY_VERIFY(!modal());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(origin->hasFocus());
        QTest::keyClicks(origin, "-draft > output-proof");
        QTest::keyClick(origin, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("output-proof"));
        QTRY_VERIFY(search->isEnabled());
        search->click();
        parent = modal();
        open = parent->findChild<QPushButton *>("searchOutput");
        QTRY_VERIFY(open->isEnabled());
        parent->findChild<QLineEdit *>("searchQuery")->setText("Active build");
        open->click();
        dialog = modal();
        query = dialog->findChild<QLineEdit *>("outputQuery");
        QVERIFY(query->text().isEmpty());
        query->setText("cd-quiet");
        dialog->findChild<QComboBox *>("outputState")->setCurrentText("Open");
        dialog->findChild<QPushButton *>("outputScan")->click();
        jump = dialog->findChild<QPushButton *>("outputJump");
        QTRY_VERIFY(jump->isEnabled());
        jump->click();
        QTRY_VERIFY(!modal() && desk->findChild<QWidget *>(panes[2]));
        QTRY_VERIFY(search->isEnabled());
        search->click();
        parent = modal();
        QCOMPARE(parent->findChild<QLineEdit *>("searchQuery")->text(), "Active build");
        open = parent->findChild<QPushButton *>("searchOutput");
        QTRY_VERIFY(open->isEnabled());
        open->click();
        dialog = modal();
        QProcess cli;
        cli.start(QCoreApplication::applicationDirPath() + "/gentrix", {"space-new", "Later"});
        QVERIFY(cli.waitForFinished(3000) && cli.exitCode() == 0);
        dialog->findChild<QLineEdit *>("outputQuery")->setText("cd-quiet");
        dialog->findChild<QPushButton *>("outputScan")->click();
        QTRY_VERIFY(dialog->findChild<QLabel *>("outputCoverage")->text().contains("Layout changed"));
        QVERIFY(!dialog->findChild<QPushButton *>("outputRead")->isEnabled());
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTest::keyClick(parent, Qt::Key_Escape);
    }

    void processSearch()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *search = desk->findChild<QPushButton *>("searchTasks");
        QTRY_VERIFY(search->isEnabled());
        auto *origin = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled));
        origin->setFocus();
        QTest::keyClicks(origin, "echo kept");
        QTRY_VERIFY(origin->toPlainText().contains("echo kept"));
        search->click();
        auto *dialog = QApplication::activeModalWidget();
        QVERIFY(dialog);
        auto *query = dialog->findChild<QLineEdit *>("searchQuery");
        auto *kind = dialog->findChild<QComboBox *>("searchKind");
        auto *place = dialog->findChild<QComboBox *>("searchSpace");
        auto *state = dialog->findChild<QComboBox *>("searchState");
        auto *preview = dialog->findChild<QPlainTextEdit *>("searchPreview");
        auto *results = dialog->findChild<QTreeWidget *>("searchResults");
        auto *jump = dialog->findChild<QPushButton *>("searchJump");
        auto *scan = dialog->findChild<QPushButton *>("searchScan");
        auto *coverage = dialog->findChild<QLabel *>("searchCoverage");
        QTRY_VERIFY(kind->isEnabled());
        kind->setCurrentText("Empty spaces");
        QVERIFY(preview->toPlainText().contains("Vacant"));
        kind->setCurrentText("Tasks");
        query->setText("cat");
        QVERIFY(preview->toPlainText().contains(panes[1]));
        kind->setCurrentText("Processes");
        QVERIFY(!jump->isEnabled() && !scan->isEnabled());
        kind->setCurrentText("Tasks");
        QTRY_VERIFY(scan->isEnabled());
        QVERIFY(!coverage->isVisible() && preview->toPlainText().contains(panes[1]));
        kind->setCurrentText("Processes");
        QVERIFY(coverage->isVisible() && coverage->text().contains("observed"));
        place->setCurrentText("Home");
        QVERIFY(!jump->isEnabled() && !results->currentItem());
        place->setCurrentText("Group");
        state->setCurrentText("Parked");
        QVERIFY(!jump->isEnabled() && preview->toPlainText().contains(panes[3]));
        state->setCurrentText("Open");
        QVERIFY(jump->isEnabled() && preview->toPlainText().contains(panes[2]));
        query->setText(panes[5]);
        QVERIFY(preview->toPlainText().contains("Foreground: cat · PID " + panes[4]));
        QVERIFY(preview->toPlainText().contains("Matched: head · PID " + panes[5]));
        QVERIFY(!preview->toPlainText().contains("120 <"));
        query->setText("HEAD");
        query->setFocus();
        QTest::keyPress(query, Qt::Key_Return);
        QVERIFY(dialog->isVisible());
        scan->click();
        QVERIFY(!jump->isEnabled());
        QTRY_VERIFY(jump->isEnabled() && preview->toPlainText().contains(panes[2]));
        QTest::keyRelease(query, Qt::Key_Return);
        QVERIFY(dialog->isVisible() && !desk->findChild<QWidget *>(panes[2]));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".process-search.png", "PNG"));
        QVERIFY(origin->isVisible() && !desk->findChild<QWidget *>(panes[2]));
        QTest::mouseClick(jump, Qt::LeftButton);
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[2]));
        auto *observer = desk->findChild<QWidget *>(panes[2])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(observer->isVisible());
        QVERIFY(!observer->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(search->isEnabled());
        search->click();
        dialog = QApplication::activeModalWidget();
        QVERIFY(dialog);
        kind = dialog->findChild<QComboBox *>("searchKind");
        QTRY_VERIFY(kind->isEnabled());
        QCOMPARE(kind->currentText(), "Processes");
        QCOMPARE(dialog->findChild<QComboBox *>("searchSpace")->currentText(), "Group");
        QCOMPARE(dialog->findChild<QComboBox *>("searchState")->currentText(), "Open");
        QCOMPARE(dialog->findChild<QLineEdit *>("searchQuery")->text(), "HEAD");
        QVERIFY(!dialog->findChild<QPushButton *>("searchJump")->isEnabled());
        scan = dialog->findChild<QPushButton *>("searchScan");
        QVERIFY(scan->isEnabled() && scan->text() == "Read processes");
        QProcess cli;
        cli.start(QCoreApplication::applicationDirPath() + "/gentrix", {"space-new", "Later"});
        QVERIFY(cli.waitForFinished(3000) && cli.exitCode() == 0);
        QTest::mouseClick(scan, Qt::LeftButton);
        coverage = dialog->findChild<QLabel *>("searchCoverage");
        QTRY_VERIFY(coverage->text().contains("No verified process list"));
        QVERIFY(!dialog->findChild<QPushButton *>("searchJump")->isEnabled());
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *back = desk->findChild<QPushButton *>("navigateBack");
        QTRY_VERIFY(back->isEnabled());
        back->click();
        QTRY_VERIFY(origin->hasFocus());
        QTest::keyClicks(origin, "-draft > proof");
        QTest::keyClick(origin, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("proof"));
    }

    static void checkFileTrail(QTreeWidget *tree)
    {
        auto *desk = tree->window();
        auto *trail = desk->findChild<QComboBox *>("filesTrail");
        auto *up = desk->findChild<QPushButton *>("filesUp");
        auto *copy = desk->findChild<QPushButton *>("filesCopy");
        auto *width = desk->findChild<QSlider *>("changesWidth");
        auto *clip = QApplication::clipboard();
        auto *target = tree->currentItem();
        QVERIFY(trail && up && copy && width && target && target->parent());
        const auto chooseCopy = [copy](int index) {
            auto *menu = copy->menu();
            QVERIFY(copy->isEnabled() && menu->actions().at(index)->isEnabled());
            menu->popup(copy->mapToGlobal(QPoint(0, copy->height())));
            QTRY_VERIFY(menu->isVisible());
            menu->setActiveAction(menu->actions().at(index));
            QTest::keyClick(menu, Qt::Key_Return);
            QTRY_VERIFY(!menu->isVisible());
        };
        const int preferred = width->value();
        width->setValue(width->minimum());
        QTRY_VERIFY(copy->isVisible() && trail->isVisible() && trail->width() > 0);
        QCOMPARE(trail->count(), 4);
        QCOMPARE(trail->itemText(0), "Project root");
        QCOMPARE(trail->itemText(1), "notes");
        QCOMPARE(trail->itemText(2), ".more");
        QCOMPARE(trail->currentText(), "target.txt");
        clip->setText("untouched");
        chooseCopy(0);
        QCOMPARE(clip->text(), QDir::current().absoluteFilePath("Tree A/work/notes/.more/target.txt"));
        QVERIFY(!clip->mimeData()->hasUrls() && !clip->mimeData()->hasHtml());
        chooseCopy(1);
        QCOMPARE(clip->text(), "notes/.more/target.txt");
        tree->setFocus();
        QTest::keyClick(tree, Qt::Key_Up, Qt::AltModifier);
        QCOMPARE(tree->currentItem(), target->parent());
        QCOMPARE(trail->currentText(), ".more");
        QVERIFY(desk->findChild<QLabel *>("filesState")->text().contains("Hidden names included"));
        QTest::mouseClick(up, Qt::LeftButton);
        QCOMPARE(tree->currentItem(), target->parent()->parent());
        QVERIFY(tree->hasFocus());
        tree->setCurrentItem(target);
        trail->showPopup();
        auto *view = trail->view();
        QTRY_VERIFY(view->isVisible());
        QTest::mouseClick(view->viewport(), Qt::LeftButton, {}, view->visualRect(trail->model()->index(1, 0)).center());
        QTRY_VERIFY(!view->isVisible() && tree->currentItem() == target->parent()->parent());
        QVERIFY(target->parent()->isExpanded() && tree->currentItem()->isExpanded());
        QTest::keyClick(tree, Qt::Key_Up, Qt::AltModifier);
        QVERIFY(!tree->currentItem() && !copy->isEnabled() && !up->isEnabled());
        QCOMPARE(trail->currentText(), "Project root");
        QCOMPARE(clip->text(), "notes/.more/target.txt");
        const auto special = tree->findItems(".copy-", Qt::MatchStartsWith);
        QCOMPARE(special.size(), 4);
        for (auto *item : special) {
            if (item->text(0).contains("literal")) continue;
            tree->setCurrentItem(item);
            QVERIFY(!copy->isEnabled() && copy->toolTip().contains("Cannot copy"));
        }
        QCOMPARE(clip->text(), "notes/.more/target.txt");
        tree->setCurrentItem(tree->findItems(".copy-literal", Qt::MatchStartsWith).value(0));
        QVERIFY(copy->isEnabled());
        chooseCopy(1);
        QCOMPARE(clip->text(), ".copy-literal\\path & note");
        tree->setCurrentItem(target);
        tree->scrollToItem(target);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) QVERIFY(desk->grab().save(capture + ".file-trail.png", "PNG"));
        width->setValue(preferred);
    }

    static void checkChangeTree(QWidget *panel)
    {
        auto *rows = panel->findChild<QTreeWidget *>("workingRows");
        auto *grouped = panel->findChild<QCheckBox *>("changeTree");
        auto *query = panel->findChild<QLineEdit *>("changeFilter");
        auto *reveal = panel->findChild<QPushButton *>("revealFile");
        auto *chosen = rows->findItems("replaced/one/deep/child.py", Qt::MatchExactly, 3).value(0);
        QVERIFY(grouped && !grouped->isChecked() && chosen);
        rows->setCurrentItem(chosen);
        const auto revision = reveal->property("selection").toJsonObject();
        QVERIFY(revision["version"].isString());
        QTest::keyClick(grouped, Qt::Key_Space);
        QVERIFY(rows->currentItem() == chosen && chosen->parent() && chosen->parent()->parent());
        QCOMPARE(chosen->text(3), "child.py");
        QCOMPARE(chosen->parent()->text(3), "one/deep/ · 1/1");
        auto *folder = chosen->parent()->parent();
        QCOMPARE(folder->text(3), "replaced/ · 2/2");
        auto *deleted = rows->findItems("replaced", Qt::MatchExactly, 3).value(0);
        QVERIFY(deleted && deleted != folder && deleted->text(0) == "deleted" && deleted->childCount() == 0);
        QCOMPARE(reveal->property("selection").toJsonObject(), revision);
        auto *detail = panel->findChild<QPlainTextEdit *>("workingDetails");
        QVERIFY(detail->toPlainText().contains("Path: replaced/one/deep/child.py"));
        auto *count = panel->findChild<QLabel *>("changeMatches");
        QTRY_VERIFY(count->width() >= count->sizeHint().width());
        QTRY_COMPARE(rows->horizontalScrollBar()->value(), 0);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) QVERIFY(panel->window()->grab().save(capture + ".change-tree.png", "PNG"));
        folder->setExpanded(false);
        QCOMPARE(rows->currentItem(), folder);
        QVERIFY(!reveal->isEnabled() && !panel->findChild<QPushButton *>("workingRead")->isEnabled());
        QVERIFY(!panel->findChild<QPushButton *>("workingCompare")->isEnabled() && detail->toPlainText().isEmpty());
        panel->findChild<QPushButton *>("changesRefresh")->click();
        QTRY_VERIFY(panel->findChild<QTreeWidget *>("workingRows") && panel->findChild<QTreeWidget *>("workingRows")->currentItem());
        rows = panel->findChild<QTreeWidget *>("workingRows");
        grouped = panel->findChild<QCheckBox *>("changeTree");
        query = panel->findChild<QLineEdit *>("changeFilter");
        folder = rows->currentItem();
        QVERIFY(grouped->isChecked() && !folder->isExpanded());
        QCOMPARE(folder->text(3), "replaced/ · 2/2");
        query->setText("replaced/one child.py");
        QVERIFY(folder->isExpanded() && rows->currentItem()->parent()->parent() == folder);
        QCOMPARE(folder->text(3), "replaced/ · 1/2");
        QCOMPARE(reveal->property("selection").toJsonObject(), revision);
        query->setText("child.py");
        QTest::keyClick(query, Qt::Key_F3);
        QCOMPARE(rows->currentItem()->parent()->text(3), "two/ · 1/1");
        QVERIFY(reveal->isEnabled() && reveal->property("selection").toJsonObject() != revision);
        QTest::keyClick(query, Qt::Key_Escape);
        QVERIFY(!folder->isExpanded() && rows->currentItem() == folder);
        QVERIFY(!reveal->isEnabled());
        QTest::keyClick(rows, Qt::Key_Right);
        QTRY_VERIFY(folder->isExpanded());
        query->setText("replaced/one");
        QTest::keyClick(grouped, Qt::Key_Space);
        QCOMPARE(rows->currentItem()->text(3), "replaced/one/deep/child.py");
        QCOMPARE(reveal->property("selection").toJsonObject(), revision);
        query->clear();
    }

    static void searchPreview(QPlainTextEdit *raw, QTextEdit *view, QComboBox *format)
    {
        auto *dialog = raw->window();
        auto *query = dialog->findChild<QLineEdit *>("previewQuery");
        auto *count = dialog->findChild<QLabel *>("previewMatches");
        QVERIFY(query && !query->isVisible() && count);
        QTest::keyClick(raw, Qt::Key_F, Qt::ControlModifier);
        QTRY_VERIFY(query->hasFocus());
        QTest::keyClicks(query, "PRIVATE-target");
        QCOMPARE(count->text(), "1 / 1");
        QCOMPARE(raw->textCursor().selectedText(), "private-target");
        format->setCurrentIndex(1);
        QTRY_VERIFY(view->hasFocus() && !query->isVisible());
        QTest::keyClick(view, Qt::Key_F, Qt::ControlModifier);
        QTRY_VERIFY(query->hasFocus() && query->text().isEmpty());
        query->setText("private-target");
        QCOMPARE(count->text(), "No matches");
        query->setText("[image omitted]");
        QCOMPARE(count->text(), "1 / 2");
        QCOMPARE(view->textCursor().selectedText(), "[image omitted]");
        const int first = view->textCursor().selectionStart();
        QTest::keyClick(query, Qt::Key_Return);
        QCOMPARE(count->text(), "2 / 2");
        QVERIFY(view->textCursor().selectionStart() > first);
        QTest::keyClick(query, Qt::Key_Return, Qt::ShiftModifier);
        QCOMPARE(view->textCursor().selectionStart(), first);
        query->setText("paragraph with");
        QCOMPARE(count->text(), "1 / 55");
        QInputMethodEvent partial("に", {});
        QApplication::sendEvent(query, &partial);
        QTest::keyClick(query, Qt::Key_F3);
        QTest::keyClick(query, Qt::Key_Escape);
        QVERIFY(query->hasFocus() && count->text() == "1 / 55");
        QInputMethodEvent cancel;
        QApplication::sendEvent(query, &cancel);
        QTest::keyClick(query, Qt::Key_F3, Qt::ShiftModifier);
        QCOMPARE(count->text(), "55 / 55 · Wrapped");
        QTRY_VERIFY(view->verticalScrollBar()->value() > 0);
        QTRY_VERIFY(count->width() >= count->sizeHint().width());
        QVERIFY(view->viewport()->rect().intersects(view->cursorRect()));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) QVERIFY(dialog->grab().save(capture + ".preview-find.png", "PNG"));
        QTest::keyClick(query, Qt::Key_F3);
        QCOMPARE(count->text(), "1 / 55 · Wrapped");
        query->setText("U+202E");
        QCOMPARE(view->textCursor().selectedText(), "U+202E");
        QTest::keyClick(query, Qt::Key_Escape);
        QTRY_VERIFY(!query->isVisible() && view->hasFocus() && QApplication::activeModalWidget() == dialog);
        QCOMPARE(view->textCursor().selectedText(), "U+202E");
        format->setCurrentIndex(0);
        QCOMPARE(raw->textCursor().selectedText(), "private-target");
    }

    static void previewJson(QTreeWidget *tree)
    {
        for (const QString bad : {"", "[0,]", "{\"k\":true,}", "[null false]", "[+1]", "{a:0}", "01", "-", "-0.",
                                  "1e+", "{\"a\" 0}", "true false", "[}", "{", "\"raw\nline\"", "\"\\q\"", "\"\\uD00x\"", "\"unfinished"})
            QVERIFY2(JsonLayout(bad).format().contains("complete"), qPrintable(bad));
        const auto deep = [](int n, const QString &values) { return QString(n, '[') + values + QString(n, ']'); };
        QVERIFY(JsonLayout(deep(64, "-0.01E-08")).format().isEmpty());
        QVERIFY(JsonLayout(deep(65, "1")).format().contains("limit"));
        QVERIFY(JsonLayout(deep(1, QString("1,").repeated(4093) + "0")).format().isEmpty());
        QVERIFY(JsonLayout(deep(1, QString("1,").repeated(4094) + "0")).format().contains("limit"));
        QVERIFY(JsonLayout(deep(64, QString("1,").repeated(2200) + "0")).format().contains("limit"));
        tree->setFocus();
        QTest::keyClick(tree, Qt::Key_Return);
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "filePreview");
        auto *dialog = QApplication::activeModalWidget();
        auto *raw = dialog->findChild<QPlainTextEdit *>("fileText");
        auto *format = dialog->findChild<QComboBox *>("previewFormat");
        QTRY_VERIFY(format->isVisible() && raw->hasFocus());
        QVERIFY(!dialog->findChild<QTextEdit *>("privateJson"));
        QVERIFY(raw->find("1.23000e+99999"));
        const auto source = raw->toPlainText();
        QVERIFY(source.contains("⟨U+000D⟩"));
        QFile watch;
        const int fd = inotify_init1(IN_CLOEXEC | IN_NONBLOCK);
        QVERIFY(fd >= 0 && watch.open(fd, QIODevice::ReadOnly, QFileDevice::AutoCloseHandle));
        for (const auto *file : {"Tree A/work/other/beside.txt", "reference.ppm"})
            QVERIFY(inotify_add_watch(fd, file, IN_OPEN | IN_ACCESS) >= 0);
        format->setFocus();
        QTest::keyClick(format, Qt::Key_End);
        auto *json = dialog->findChild<QTextEdit *>("privateJson");
        QTRY_VERIFY(json && json->isVisible() && json->hasFocus() && json->isReadOnly());
        QVERIFY(!dialog->findChild<QTextEdit *>("privateMarkdown"));
        const QString expected =
            "{\n  \"z\": 900719925474099312345,\n  \"a\": 1.23000e+99999,\n"
            "  \"z\": [\n    true,\n    false,\n    null,\n    {},\n    [],\n    -0\n  ],\n"
            "  \"escaped\": \"\\u202E \\\" \\/\",\n"
            "  \"label\": \"sibling A ⟨U+202E⟩ <img src=reference.ppm>\"\n}";
        QCOMPARE(json->toPlainText(), expected);
        QVERIFY(json->document()->find("\"z\"").charFormat().fontWeight() >= QFont::Bold);
        json->selectAll();
        QTest::keyClick(json, Qt::Key_C, Qt::ControlModifier);
        auto *mime = QApplication::clipboard()->mimeData();
        QVERIFY(!mime->hasHtml() && !mime->hasUrls() && !mime->hasImage());
        QCOMPARE(mime->text(), expected);
        QTest::keyClick(json, Qt::Key_F, Qt::ControlModifier);
        auto *query = dialog->findChild<QLineEdit *>("previewQuery");
        QTRY_VERIFY(query->hasFocus());
        query->setText("\"z\"");
        auto *matches = dialog->findChild<QLabel *>("previewMatches");
        QCOMPARE(matches->text(), "1 / 2");
        QTest::keyClick(query, Qt::Key_Return);
        QCOMPARE(matches->text(), "2 / 2");
        QTRY_VERIFY(matches->width() >= matches->sizeHint().width());
        const int offset = expected.lastIndexOf("\"z\"");
        QCOMPARE(json->textCursor().selectionStart(), offset);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) QVERIFY(dialog->grab().save(capture + ".json.png", "PNG"));
        format->setCurrentText("Markdown");
        auto *markdown = dialog->findChild<QTextEdit *>("privateMarkdown");
        QTRY_VERIFY(markdown && markdown->hasFocus() && !query->isVisible());
        format->setCurrentText("Raw text");
        QCOMPARE(raw->textCursor().selectedText(), "1.23000e+99999");
        QCOMPARE(raw->toPlainText(), source);
        format->setCurrentText("JSON");
        QVERIFY(json->hasFocus() && json->textCursor().selectionStart() == offset);
        inotify_event event{};
        QCOMPARE(::read(fd, &event, sizeof(event)), -1);
        QCOMPARE(errno, EAGAIN);
        QTest::keyClick(json, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
    }

    static void previewMarkdown(QPlainTextEdit *raw, const QString &expected, bool rich = false)
    {
        auto *dialog = raw->window();
        auto *format = dialog->findChild<QComboBox *>("previewFormat");
        QVERIFY(format && format->isVisible() && format->currentIndex() == 0);
        QVERIFY(!dialog->findChild<QTextEdit *>("privateMarkdown"));
        const auto source = raw->toPlainText();
        if (rich) {
            QVERIFY(source.contains("**read on request A**") && source.contains("private-target"));
            QVERIFY(raw->find("read on request A"));
            QTRY_VERIFY(raw->verticalScrollBar()->maximum() > 5);
            raw->verticalScrollBar()->setValue(5);
        }
        const auto offset = raw->verticalScrollBar()->value();
        const auto selection = raw->textCursor().selectedText();
        QFile watch;
        if (rich) {
            const int fd = inotify_init1(IN_CLOEXEC | IN_NONBLOCK);
            QVERIFY(fd >= 0 && watch.open(fd, QIODevice::ReadOnly, QFileDevice::AutoCloseHandle));
            QVERIFY(inotify_add_watch(fd, "reference.ppm", IN_OPEN) >= 0);
        }
        format->setFocus();
        QTest::keyClick(format, Qt::Key_End);
        QTRY_VERIFY(raw->hasFocus() && format->currentIndex() == 0);
        QVERIFY(dialog->findChild<QLabel *>("previewNote")->text().contains("Not a complete JSON value"));
        QVERIFY(!dialog->findChild<QTextEdit *>("privateJson"));
        QCOMPARE(raw->toPlainText(), source);
        format->setFocus();
        QTest::keyClick(format, Qt::Key_Down);
        auto *view = dialog->findChild<QTextEdit *>("privateMarkdown");
        QTRY_VERIFY(view && view->isVisible() && view->hasFocus() && view->isReadOnly() && !raw->isVisible());
        QVERIFY(view->toPlainText().contains(expected));
        if (rich) {
            const auto plain = view->toPlainText();
            QVERIFY(plain.startsWith("Review notes\nread on request A"));
            QVERIFY(plain.contains("destination") && !plain.contains("private-target") && !plain.contains("hidden tooltip"));
            QVERIFY(plain.count("[image omitted]") == 2 && !plain.contains("remote.png"));
            QVERIFY(plain.contains("⟨U+202E⟩") && !plain.contains(QChar(0x202e)));
            QCOMPARE(view->document()->begin().blockFormat().headingLevel(), 1);
            QVERIFY(view->document()->find("read on request A").charFormat().fontWeight() >= QFont::Bold);
            for (auto block = view->document()->begin(); block.isValid(); block = block.next()) {
                for (auto it = block.begin(); !it.atEnd(); ++it) {
                    const auto style = it.fragment().charFormat();
                    QVERIFY(!style.isAnchor() && !style.isImageFormat() && style.anchorHref().isEmpty());
                }
            }
            const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
            if (!capture.isEmpty()) QVERIFY(dialog->grab().save(capture + ".markdown.png", "PNG"));
            view->selectAll();
            QTest::keyClick(view, Qt::Key_C, Qt::ControlModifier);
            const auto *copied = QApplication::clipboard()->mimeData();
            QVERIFY(copied->hasText() && !copied->hasHtml() && !copied->hasUrls());
            QCOMPARE(copied->text(), plain);
            QTest::keyClick(view, Qt::Key_End, Qt::ControlModifier);
            QTRY_VERIFY(view->verticalScrollBar()->value() > 0);
        }
        const int formattedOffset = view->verticalScrollBar()->value();
        format->setFocus();
        QTest::keyClick(format, Qt::Key_Home);
        QTRY_VERIFY(raw->hasFocus());
        QCOMPARE(raw->textCursor().selectedText(), selection);
        QCOMPARE(raw->verticalScrollBar()->value(), offset);
        QCOMPARE(raw->toPlainText(), source);
        if (rich) {
            format->setCurrentIndex(1);
            QCOMPARE(view->verticalScrollBar()->value(), formattedOffset);
            format->setCurrentIndex(0);
            searchPreview(raw, view, format);
            inotify_event event{};
            QCOMPARE(::read(watch.handle(), &event, sizeof(event)), -1);
            QCOMPARE(errno, EAGAIN);
        } else {
            auto *find = dialog->findChild<QPushButton *>("previewFind");
            QVERIFY(find && find->isEnabled());
            QTest::keyClick(find, Qt::Key_Space);
            auto *query = dialog->findChild<QLineEdit *>("previewQuery");
            QTRY_VERIFY(query->hasFocus());
            query->setText(expected.toUpper());
            QCOMPARE(raw->textCursor().selectedText(), expected);
            QTest::keyClick(query, Qt::Key_Escape);
            QTRY_VERIFY(raw->hasFocus() && !query->isVisible());
        }
    }

    static void compareKept(QWidget *kept)
    {
        const auto modal = [] { return QApplication::activeModalWidget(); };
        auto *compare = kept->findChild<QPushButton *>("compareKept");
        QVERIFY(compare && compare->isVisible() && compare->isEnabled());
        auto *body = kept->findChild<QPlainTextEdit *>("fileText");
        const auto raw = body->toPlainText(), selection = body->textCursor().selectedText();
        QFile watch;
        const int fd = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
        QVERIFY(fd >= 0 && watch.open(fd, QIODevice::ReadOnly, QFileDevice::AutoCloseHandle));
        QVERIFY(inotify_add_watch(fd, "Tree A/work/notes/first.txt", IN_OPEN | IN_ACCESS) >= 0);
        for (bool replace : {true, false}) {
            compare->click();
            QTRY_VERIFY(modal() && modal()->objectName() == "fileComparison");
            auto *read = modal()->findChild<QPushButton *>("readForComparison");
            auto *status = modal()->findChild<QLabel *>("comparisonStatus");
            QTRY_VERIFY(read->isEnabled());
            QVERIFY(status->text().contains("a different file"));
            inotify_event event;
            QCOMPARE(::read(fd, &event, sizeof(event)), -1);
            QCOMPARE(errno, EAGAIN);
            if (replace) {
                QSaveFile drift("Tree A/work/notes/first.txt");
                QVERIFY(drift.open(QIODevice::WriteOnly) && drift.write("new snapshot") > 0 && drift.commit());
            }
            read->click();
            QTRY_VERIFY(modal() && modal()->objectName() == "fileDiff");
            auto *patch = modal()->findChild<QPlainTextEdit *>("filePatch");
            if (replace) {
                QTRY_VERIFY(modal()->findChild<QLabel *>("fileDiffState")->text().contains("changed"));
                QVERIFY(patch->toPlainText().isEmpty());
                QVERIFY(inotify_add_watch(fd, "Tree A/work/notes/first.txt", IN_OPEN | IN_ACCESS) >= 0);
                // The old inode's watch has been removed (IN_IGNORED).
                while (::read(fd, &event, sizeof(event)) > 0) QVERIFY(!(event.mask & (IN_OPEN | IN_ACCESS)));
            } else {
                QTRY_VERIFY(patch->toPlainText().contains("+new snapshot"));
                QVERIFY(patch->toPlainText().contains("-# Review notes") && patch->toPlainText().contains("⟨U+202E⟩"));
                QVERIFY(::read(fd, &event, sizeof(event)) > 0 && (event.mask & IN_OPEN));
                modal()->findChild<QComboBox *>("diffLayout")->setCurrentIndex(1);
                QVERIFY(modal()->findChild<QPlainTextEdit *>("diffBefore")->toPlainText().contains("read on request A"));
                QVERIFY(modal()->findChild<QPlainTextEdit *>("diffAfter")->toPlainText().contains("new snapshot"));
                const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
                if (!capture.isEmpty()) QVERIFY(modal()->grab().save(capture + ".kept-diff.png", "PNG"));
            }
            QTest::keyClick(modal(), Qt::Key_Escape);
            QTRY_VERIFY(!modal());
            QCOMPARE(body->toPlainText(), raw);
            QCOMPARE(body->textCursor().selectedText(), selection);
        }
    }

    static void keepSnapshots(QWidget *desk, QPlainTextEdit *origin, QTreeWidget *&tree, QPlainTextEdit *body)
    {
        QPointer<QWidget> first = body->window();
        auto *menu = desk->findChild<QToolButton *>("keptFiles");
        auto *keep = first->findChild<QPushButton *>("keepFile");
        QVERIFY(keep && keep->isEnabled() && menu && !menu->isVisible());
        const auto raw = body->toPlainText();
        const auto selection = body->textCursor().selectedText();
        QTest::keyClick(keep, Qt::Key_Space);
        QTRY_VERIFY(!QApplication::activeModalWidget() && menu->isVisible());
        QVERIFY(first && first->isVisible() && !first->isModal() && first->parentWidget() == desk);
        auto *observed = first->findChild<QLabel *>("filePreviewState");
        auto *check = first->findChild<QPushButton *>("checkFileVersion");
        QVERIFY(check && check->isEnabled() && observed->text().contains("Not live"));
        QTest::keyClick(check, Qt::Key_Space);
        QVERIFY(!check->isEnabled() && observed->text().contains("Checking metadata"));
        QTRY_VERIFY(check->isEnabled() && observed->text().contains("Metadata matched"));
        QCOMPARE(body->textCursor().selectedText(), selection);
        QCOMPARE(menu->menu()->actions().size(), 1);
        auto *files = desk->findChild<QPushButton *>("files");
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk));
        QTest::keyClick(files, Qt::Key_Space);
        QTRY_VERIFY(origin->hasFocus() && !files->isChecked());
        QTest::keyClicks(origin, "x");
        QTRY_VERIFY(origin->toPlainText().contains("echo source-draftx"));
        QTest::keyClick(origin, Qt::Key_Backspace);
        QTRY_VERIFY(!origin->toPlainText().contains("echo source-draftx"));
        QVERIFY(first && first->isVisible() && body->toPlainText() == raw);
        QTest::keyClick(files, Qt::Key_Space);
        const auto firstItem = [desk] {
            auto *rows = desk->findChild<QTreeWidget *>("filesTree");
            return rows && rows->isEnabled() ? rows->findItems("first.txt", Qt::MatchRecursive | Qt::MatchExactly).value(0) : nullptr;
        };
        QTRY_VERIFY(firstItem());
        tree = firstItem()->treeWidget();
        QCOMPARE(tree->currentItem(), firstItem());
        QTest::keyClick(tree, Qt::Key_Return);
        QTRY_VERIFY(QApplication::activeModalWidget());
        keep = QApplication::activeModalWidget()->findChild<QPushButton *>("keepFile");
        QTRY_VERIFY(keep->isVisible() && keep->text() == "Show kept snapshot");
        QTest::keyClick(keep, Qt::Key_Space);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        QCOMPARE(menu->menu()->actions().size(), 1);
        QCOMPARE(body->textCursor().selectedText(), selection);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk));
        QSaveFile replacement("Tree A/work/notes/first.txt");
        QVERIFY(replacement.open(QIODevice::WriteOnly) && replacement.write("new snapshot") > 0 && replacement.commit());
        tree->setFocus();
        check->click();
        QVERIFY(!observed->text().contains("Metadata matched"));
        QTRY_VERIFY(check->isEnabled() && observed->text().contains("changed or unavailable"));
        QVERIFY(tree->hasFocus() && observed->text().contains("Not live"));
        QCOMPARE(body->toPlainText(), raw);
        QCOMPARE(body->textCursor().selectedText(), selection);
        compareKept(first);
        if (QTest::currentTestFailed()) return;
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk));
        tree->setFocus();
        QTest::keyClick(tree, Qt::Key_Return);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *refused = QApplication::activeModalWidget();
        QTRY_VERIFY(refused->findChild<QLabel *>("filePreviewState")->text().contains("changed"));
        QVERIFY(!refused->findChild<QPushButton *>("keepFile")->isVisible());
        QTest::keyClick(refused, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->findChild<QPushButton *>("changesRefresh")->click();
        QTRY_VERIFY(firstItem());
        tree = firstItem()->treeWidget();
        QVERIFY(!tree->currentItem());
        for (int i = 0; i < 4; ++i) {
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk));
            auto *item = i ? tree->findItems(QString("zz-0%1-").arg(i), Qt::MatchStartsWith).value(0) : firstItem();
            QVERIFY(item);
            tree->setCurrentItem(item);
            QTest::keyClick(tree, Qt::Key_Return);
            QTRY_VERIFY(QApplication::activeModalWidget());
            auto *preview = QApplication::activeModalWidget();
            keep = preview->findChild<QPushButton *>("keepFile");
            QTRY_VERIFY(keep->isVisible());
            if (i == 0) QCOMPARE(preview->findChild<QPlainTextEdit *>("fileText")->toPlainText(), "new snapshot");
            if (i == 3) {
                QVERIFY(!keep->isEnabled() && preview->findChild<QLabel *>("filePreviewState")->text().contains("Close one"));
                QTest::keyClick(preview, Qt::Key_Escape);
            } else {
                QVERIFY(keep->isEnabled() && keep->text() == "Keep snapshot");
                QTest::keyClick(keep, Qt::Key_Space);
            }
            QTRY_VERIFY(!QApplication::activeModalWidget());
        }
        QCOMPARE(menu->menu()->actions().size(), 4);
        QCOMPARE(body->toPlainText(), raw);
        QCOMPARE(body->textCursor().selectedText(), selection);
        first->showMinimized();
        QTRY_VERIFY(first->isMinimized());
        menu->menu()->actions().first()->trigger();
        QTRY_VERIFY(!first->isMinimized() && first->isActiveWindow());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) QVERIFY(first->grab().save(capture + ".kept.png", "PNG"));
        QTest::keyClick(body, Qt::Key_Escape);
        QTRY_VERIFY(!first && menu->menu()->actions().size() == 3);
        for (auto *view : desk->findChildren<QDialog *>("keptFilePreview", Qt::FindDirectChildrenOnly)) view->close();
        QTRY_VERIFY(menu->menu()->actions().isEmpty() && !menu->isVisible());
        QTRY_VERIFY(!desk->findChild<QPlainTextEdit *>("fileText"));
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk));
        tree->setCurrentItem(firstItem());
    }

    static void selectionPreview(QWidget *desk, QTreeWidget *&tree)
    {
        auto *toggle = desk->findChild<QCheckBox *>("previewSelection");
        auto *excerpt = desk->findChild<QPlainTextEdit *>("selectionText");
        auto *retain = desk->findChild<QPushButton *>("keepSelection");
        auto *first = tree->currentItem();
        auto *selected = tree->findItems("selected-A", Qt::MatchExactly).value(0);
        auto *binary = tree->findItems("contest.ts", Qt::MatchExactly).value(0);
        QVERIFY(first && selected && binary && !toggle->isChecked() && !excerpt->isVisible());
        QFile watch;
        const int fd = inotify_init1(IN_CLOEXEC | IN_NONBLOCK);
        QVERIFY(fd >= 0 && watch.open(fd, QIODevice::ReadOnly, QFileDevice::AutoCloseHandle));
        QVERIFY(inotify_add_watch(fd, "Tree A/work/notes/first.txt", IN_OPEN) >= 0);
        tree->setCurrentItem(first->parent());
        QTest::keyClick(toggle, Qt::Key_Space);
        QTRY_VERIFY(excerpt->isVisible() && excerpt->isReadOnly() && !retain->isEnabled());
        tree->setFocus();
        auto *port = tree->viewport();
        const auto point = [tree](QTreeWidgetItem *row) {
            tree->scrollToItem(row, QAbstractItemView::PositionAtCenter);
            const auto cell = tree->visualRect(tree->indexFromItem(row));
            return cell.intersected(tree->viewport()->rect()).center();
        };
        const auto send = [port](QEvent::Type type, QPoint at, Qt::MouseButton button, Qt::MouseButtons buttons) {
            QMouseEvent event(type, at, port->mapToGlobal(at), button, buttons, Qt::NoModifier);
            QApplication::sendEvent(port, &event);
        };
        const auto start = point(first);
        send(QEvent::MouseButtonPress, start, Qt::LeftButton, Qt::LeftButton);
        send(QEvent::MouseMove, start + QPoint(QApplication::startDragDistance() + 4, 0), Qt::NoButton, Qt::LeftButton);
        send(QEvent::MouseButtonRelease, start, Qt::LeftButton, Qt::NoButton);
        QVERIFY(!excerpt->placeholderText().contains("Checking") && !retain->isEnabled());
        const auto click = point(selected);
        QCOMPARE(tree->itemAt(click), selected);
        QTest::mouseClick(port, Qt::LeftButton, {}, click);
        QCOMPARE(tree->currentItem(), selected);
        QVERIFY2(excerpt->placeholderText().contains("Checking") || retain->isEnabled(), qPrintable(excerpt->placeholderText()));
        QTRY_COMPARE(excerpt->toPlainText(), "working bytes A\n");
        QVERIFY(tree->hasFocus() && retain->isEnabled() && !QApplication::activeModalWidget());
        inotify_event event{};
        QCOMPARE(::read(fd, &event, sizeof(event)), -1);
        QCOMPARE(errno, EAGAIN);
        QTest::mouseClick(port, Qt::LeftButton, {}, point(first));
        QVERIFY(excerpt->toPlainText().isEmpty() && !retain->isEnabled());
        QTest::mouseClick(port, Qt::LeftButton, {}, point(binary));
        QTRY_VERIFY(excerpt->placeholderText().contains("Binary"));
        QVERIFY(!retain->isEnabled() && excerpt->toPlainText().isEmpty());
        QCOMPARE(::read(fd, &event, sizeof(event)), -1);
        QCOMPARE(errno, EAGAIN);
        tree->setCurrentItem(first->parent());
        QTest::keyClick(tree, Qt::Key_Down);
        QTRY_VERIFY(excerpt->toPlainText().contains("read on request A"));
        QVERIFY(tree->hasFocus() && tree->currentItem() == first);
        QCOMPARE(::read(fd, &event, sizeof(event)), qint64(sizeof(event)));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) QVERIFY(desk->grab().save(capture + ".selection-preview.png", "PNG"));
        QTest::keyClick(retain, Qt::Key_Space);
        QTRY_VERIFY(desk->findChild<QDialog *>("keptFilePreview"));
        QPointer<QDialog> kept = desk->findChild<QDialog *>("keptFilePreview");
        QCOMPARE(kept->findChild<QPlainTextEdit *>("fileText")->toPlainText(), excerpt->toPlainText());
        QCOMPARE(::read(fd, &event, sizeof(event)), -1);
        QCOMPARE(errno, EAGAIN);
        kept->close();
        QTRY_VERIFY(!kept);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk));
        QTest::keyClick(toggle, Qt::Key_Space);
        QVERIFY(!toggle->isChecked() && !excerpt->isVisible());
        tree->setFocus();
        const auto firstPress = point(first);
        send(QEvent::MouseButtonPress, firstPress, Qt::LeftButton, Qt::LeftButton);
        send(QEvent::MouseButtonRelease, firstPress, Qt::LeftButton, Qt::NoButton);
        const auto at = point(selected);
        send(QEvent::MouseButtonDblClick, at, Qt::LeftButton, Qt::LeftButton);
        send(QEvent::MouseButtonRelease, at, Qt::LeftButton, Qt::NoButton);
        QVERIFY(!excerpt->isVisible() && tree->currentItem() == first);
        send(QEvent::MouseButtonPress, at, Qt::LeftButton, Qt::LeftButton);
        send(QEvent::MouseButtonRelease, at, Qt::LeftButton, Qt::NoButton);
        send(QEvent::MouseButtonDblClick, at, Qt::LeftButton, Qt::LeftButton);
        send(QEvent::MouseButtonRelease, at, Qt::LeftButton, Qt::NoButton);
        QTRY_VERIFY(desk->findChild<QDialog *>("keptFilePreview"));
        kept = desk->findChild<QDialog *>("keptFilePreview");
        QCOMPARE(kept->findChild<QPlainTextEdit *>("fileText")->toPlainText(), "working bytes A\n");
        QVERIFY(!QApplication::activeModalWidget() && !excerpt->isVisible());
        kept->close();
        QTRY_VERIFY(!kept);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk));
        tree->setCurrentItem(first->parent());
        QTest::keyClick(toggle, Qt::Key_Space);
        tree->setFocus();
        QTest::mouseClick(port, Qt::LeftButton, {}, point(first));
        QVERIFY(excerpt->placeholderText().contains("Checking"));
        desk->findChild<QPushButton *>("changesRefresh")->click();
        tree = desk->findChild<QTreeWidget *>("filesTree");
        QTRY_VERIFY(tree->currentItem() && tree->currentItem()->text(0) == "first.txt");
        QVERIFY(!desk->findChild<QCheckBox *>("previewSelection")->isChecked());
        QVERIFY(!desk->findChild<QPlainTextEdit *>("selectionText")->isVisible());
        QCOMPARE(::read(fd, &event, sizeof(event)), -1);
        QCOMPARE(errno, EAGAIN);
        tree->setFocus();
    }

    static void leaveFileDraft(QWidget *desk)
    {
        auto *tree = desk->findChild<QTreeWidget *>("filesTree");
        QTRY_VERIFY(tree->isEnabled() && !tree->findItems("notes", Qt::MatchExactly).isEmpty());
        tree->setCurrentItem(tree->findItems("notes", Qt::MatchExactly).first());
        auto *add = desk->findChild<QPushButton *>("filesNew");
        QTRY_VERIFY(add && add->isEnabled());
        QTest::keyClick(add, Qt::Key_Space);
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "fileCreate");
        auto *draft = QApplication::activeModalWidget();
        draft->findChild<QLineEdit *>("newFileName")->setText("proposal.txt");
        auto *body = draft->findChild<QPlainTextEdit *>("newFileText");
        body->setPlainText("from the original");
        auto cursor = body->textCursor();
        cursor.setPosition(9);
        cursor.movePosition(QTextCursor::End, QTextCursor::KeepAnchor);
        body->setTextCursor(cursor);
        draft->findChild<QPushButton *>("newFileReview")->click();
        QTRY_VERIFY(draft->findChild<QPushButton *>("newFileCreate")->isEnabled());
        QTest::keyClick(body, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        auto *menu = desk->findChild<QToolButton *>("fileDrafts");
        QVERIFY(menu->isVisible());
        QCOMPARE(menu->menu()->actions().size(), 1);
        QVERIFY(!QFile::exists("Tree A/work/notes/proposal.txt"));
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk));
    }

    static void visitDraftOnAnotherProject(QWidget *desk)
    {
        auto *menu = desk->findChild<QToolButton *>("fileDrafts");
        menu->menu()->actions().first()->trigger();
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "fileCreate");
        auto *draft = QApplication::activeModalWidget();
        QVERIFY(draft->findChild<QPlainTextEdit *>("newFileDestination")->toPlainText().contains("Tree A/work"));
        auto *body = draft->findChild<QPlainTextEdit *>("newFileText");
        QVERIFY(body->isReadOnly());
        QCOMPARE(body->toPlainText(), "from the original");
        QVERIFY(!draft->findChild<QPushButton *>("newFileReview")->isEnabled());
        QVERIFY(!draft->findChild<QPushButton *>("newFileCreate")->isEnabled());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) QVERIFY(draft->grab().save(capture + ".retained.png", "PNG"));
        draft->close();
        QTRY_VERIFY(!QApplication::activeModalWidget());
        QVERIFY(!QFile::exists("Tree B/work/notes/proposal.txt"));
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk));
    }

    static void lostFileReply(QWidget *desk, QToolButton *shelf)
    {
        auto *tree = desk->findChild<QTreeWidget *>("filesTree");
        tree->setCurrentItem(nullptr);
        desk->findChild<QPushButton *>("filesNew")->click();
        const auto modal = [] { return QApplication::activeModalWidget(); };
        QTRY_VERIFY(modal() && modal()->objectName() == "fileCreate");
        auto *dialog = modal();
        auto *draft = dialog->findChild<QPlainTextEdit *>("newFileText");
        auto *review = dialog->findChild<QPushButton *>("newFileReview");
        auto *create = dialog->findChild<QPushButton *>("newFileCreate");
        auto *state = dialog->findChild<QLabel *>("newFileState");
        dialog->findChild<QLineEdit *>("newFileName")->setText("lost reply");
        draft->setPlainText("only original\n");
        review->click();
        QTRY_VERIFY(create->isEnabled());
        create->click();
        const auto operation = state->text().section("Operation: ", 1);
        QCOMPARE(operation.size(), 32);
        // Drop only the requesting viewer's stdout, synchronously before
        // the event loop can deliver it. The real client and node still run.
        bool dropped = false;
        for (auto *client : qApp->findChildren<QProcess *>(QString(), Qt::FindDirectChildrenOnly)) {
            if (client->arguments().value(0) != "files-create" || client->arguments().value(2) != operation) continue;
            client->closeReadChannel(QProcess::StandardOutput);
            dropped = true;
        }
        QVERIFY(dropped);
        QTRY_VERIFY(state->text().contains("Do not submit again") && state->text().contains(operation));
        QVERIFY(!create->isEnabled() && draft->isReadOnly());
        QCOMPARE(review->text(), "Check receipt");
        QFile file("Tree A/work/lost reply");
        QVERIFY(file.open(QIODevice::ReadOnly));
        QCOMPARE(file.readAll(), "only original\n");
        QVERIFY(file.remove());
        review->click();
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(!modal());
        QCOMPARE(shelf->menu()->actions().size(), 1);
        shelf->menu()->actions().first()->trigger();
        QTRY_COMPARE(modal(), dialog);
        QVERIFY(!create->isEnabled() && draft->isReadOnly() && review->isEnabled());
        review->click();
        QTRY_VERIFY(state->text().contains("Creation recorded for this exact draft"));
        QVERIFY(state->text().contains(operation) && state->text().contains("sha256:"));
        QVERIFY(!review->isEnabled() && !create->isEnabled());
        QCOMPARE(draft->toPlainText(), "only original\n");
        QVERIFY(!file.exists());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) QVERIFY(dialog->grab().save(capture + ".creation-receipt.png", "PNG"));
        dialog->findChild<QPushButton *>("discardFileDraft")->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "discardFileReview");
        modal()->findChild<QPushButton *>("discardFileConfirm")->click();
        QTRY_VERIFY(!modal());
        QVERIFY(!shelf->isVisible() && !file.exists());
    }

    static void fileCreation(QWidget *desk, QPlainTextEdit *origin)
    {
        const auto modal = [] { return QApplication::activeModalWidget(); };
        auto *files = desk->findChild<QPushButton *>("files");
        files->click();
        auto *tree = desk->findChild<QTreeWidget *>("filesTree");
        QTRY_VERIFY(tree && tree->isEnabled() && !tree->findItems("notes", Qt::MatchExactly).isEmpty());
        auto *shelf = desk->findChild<QToolButton *>("fileDrafts");
        QCOMPARE(shelf->menu()->actions().size(), 1);
        shelf->menu()->actions().first()->trigger();
        QTRY_VERIFY(modal() && modal()->objectName() == "fileCreate");
        auto *dialog = modal();
        auto *name = dialog->findChild<QLineEdit *>("newFileName");
        auto *draft = dialog->findChild<QPlainTextEdit *>("newFileText");
        auto *review = dialog->findChild<QPushButton *>("newFileReview");
        auto *create = dialog->findChild<QPushButton *>("newFileCreate");
        auto *state = dialog->findChild<QLabel *>("newFileState");
        const auto destination = dialog->findChild<QPlainTextEdit *>("newFileDestination")->toPlainText();
        QVERIFY(destination.contains("Tree A/work") && destination.contains("Folder: notes"));
        QCOMPARE(name->text(), "proposal.txt");
        QCOMPARE(draft->textCursor().selectedText(), "original");
        QVERIFY(!draft->isReadOnly() && review->isEnabled() && !create->isEnabled());
        name->setText("../unsafe");
        QVERIFY(!review->isEnabled());
        name->setText("shared.txt");
        draft->setPlainText(QString(32769, QChar(0xe9)));
        QVERIFY(!review->isEnabled());
        const QString text = "first line\nprivate\u00a0draft\n";
        draft->setPlainText(text);
        QTest::keyClick(review, Qt::Key_Space);
        QTRY_VERIFY(create->isEnabled());
        QTest::keyClick(name, Qt::Key_Return);
        QVERIFY(create->isEnabled() && !QFile::exists("Tree A/work/notes/shared.txt"));
        draft->insertPlainText("new");
        QVERIFY(!create->isEnabled() && review->isEnabled());
        draft->undo();
        QVERIFY(!create->isEnabled());
        QTest::keyClick(review, Qt::Key_Space);
        QTRY_VERIFY(create->isEnabled());
        QFile racing("Tree A/work/notes/shared.txt");
        QVERIFY(racing.open(QIODevice::WriteOnly | QIODevice::NewOnly));
        QCOMPARE(racing.write("other writer"), 12);
        racing.close();
        QTest::keyClick(create, Qt::Key_Space);
        QTRY_VERIFY(state->text().contains("already exists"));
        QVERIFY(review->isEnabled() && !create->isEnabled() && !draft->isReadOnly());
        QVERIFY(racing.open(QIODevice::ReadOnly));
        QCOMPARE(racing.readAll(), "other writer");
        QCOMPARE(name->text(), "shared.txt");
        name->setText(".my notes.txt");
        QTest::keyClick(review, Qt::Key_Space);
        QTRY_VERIFY(create->isEnabled());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) QVERIFY(dialog->grab().save(capture + ".create.png", "PNG"));
        QTest::keyClick(create, Qt::Key_Space);
        const auto operation = state->text().section("Operation: ", 1);
        QCOMPARE(operation.size(), 32);
        QVERIFY(!create->isEnabled() && draft->isReadOnly());
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(!modal());
        auto *panel = desk->findChild<QWidget *>("changesPanel");
        QTRY_VERIFY(panel->findChild<QLabel *>("filesState")->text().contains("Created ·"));
        QVERIFY(shelf->menu()->actions().isEmpty() && !shelf->isVisible());
        tree = panel->findChild<QTreeWidget *>("filesTree");
        QVERIFY(tree->currentItem() && tree->currentItem()->parent());
        QCOMPARE(tree->currentItem()->text(0), ".my notes.txt");
        QCOMPARE(tree->currentItem()->parent()->text(0), "notes");
        QVERIFY(tree->visualItemRect(tree->currentItem()).left() >= 0);
        QVERIFY(panel->findChild<QCheckBox *>("filesHidden")->isChecked());
        QVERIFY(!panel->findChild<QPlainTextEdit *>("selectionText")->isVisible());
        QFile result("Tree A/work/notes/.my notes.txt");
        QVERIFY(result.open(QIODevice::ReadOnly));
        QCOMPARE(result.readAll(), text.toUtf8());
        QVERIFY(!QFile::exists("Tree B/work/notes/.my notes.txt"));
        if (!capture.isEmpty()) QVERIFY(desk->grab().save(capture + ".created.png", "PNG"));
        tree->setFocus();
        QTest::keyClick(tree, Qt::Key_Up, Qt::AltModifier);
        QTest::keyClick(tree, Qt::Key_Up, Qt::AltModifier);
        QVERIFY(!tree->currentItem());
        panel->findChild<QPushButton *>("filesNew")->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "fileCreate");
        dialog = modal();
        QVERIFY(dialog->findChild<QPlainTextEdit *>("newFileDestination")->toPlainText().contains("Project root"));
        dialog->findChild<QLineEdit *>("newFileName")->setText("untouched");
        draft = dialog->findChild<QPlainTextEdit *>("newFileText");
        draft->setPlainText("retain me");
        dialog->findChild<QPushButton *>("newFileReview")->click();
        QTRY_VERIFY(dialog->findChild<QPushButton *>("newFileCreate")->isEnabled());
        panel->findChild<QPushButton *>("changesRefresh")->click();
        QTRY_VERIFY(!dialog->findChild<QPushButton *>("newFileCreate")->isEnabled());
        QVERIFY(!dialog->findChild<QPushButton *>("newFileReview")->isEnabled());
        QCOMPARE(draft->toPlainText(), "retain me");
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(!modal());
        QVERIFY(!QFile::exists("Tree A/work/untouched"));
        files->click();
        QVERIFY(!desk->close());
        QTRY_VERIFY(modal() && modal()->objectName() == "fileDraftClose");
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_VERIFY(!modal() && desk->isVisible());
        QVERIFY(!desk->close());
        QTRY_VERIFY(modal() && modal()->objectName() == "fileDraftClose");
        modal()->findChild<QPushButton *>("reviewFileDraft")->click();
        QTRY_VERIFY(modal() == dialog);
        QVERIFY(draft->isReadOnly() && draft->toPlainText() == "retain me");
        dialog->findChild<QPushButton *>("keepFileDraft")->click();
        QTRY_VERIFY(!modal());
        files->click();
        QTRY_VERIFY(panel->findChild<QPushButton *>("filesNew") && panel->findChild<QPushButton *>("filesNew")->isEnabled());
        for (int i = 2; i <= 4; ++i) {
            panel->findChild<QPushButton *>("filesNew")->click();
            QTRY_VERIFY(modal() && modal()->objectName() == "fileCreate");
            modal()->findChild<QLineEdit *>("newFileName")->setText(QString("separate %1").arg(i));
            QTest::keyClick(modal(), Qt::Key_Escape);
            QTRY_VERIFY(!modal());
            QCOMPARE(shelf->menu()->actions().size(), i);
        }
        panel->findChild<QPushButton *>("filesNew")->click();
        QTRY_VERIFY(modal() && modal()->windowTitle() == "Four drafts kept");
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_VERIFY(!modal());
        for (int i = 0; i < 4; ++i) {
            shelf->menu()->actions().first()->trigger();
            QTRY_VERIFY(modal() && modal()->objectName() == "fileCreate");
            auto *editor = modal();
            if (!i) {
                QCOMPARE(editor, dialog);
                QVERIFY(!draft->isReadOnly() && draft->toPlainText() == "retain me");
                QVERIFY(!editor->findChild<QPushButton *>("newFileCreate")->isEnabled());
                editor->findChild<QPushButton *>("discardFileDraft")->click();
                QTRY_VERIFY(modal() && modal()->objectName() == "discardFileReview");
                QTest::keyClick(modal(), Qt::Key_Escape);
                QTRY_COMPARE(modal(), editor);
                QCOMPARE(draft->toPlainText(), "retain me");
            }
            editor->findChild<QPushButton *>("discardFileDraft")->click();
            QTRY_VERIFY(modal() && modal()->objectName() == "discardFileReview");
            modal()->findChild<QPushButton *>("discardFileConfirm")->click();
            QTRY_VERIFY(!modal());
            QCOMPARE(shelf->menu()->actions().size(), 3 - i);
        }
        QVERIFY(!shelf->isVisible() && !QFile::exists("Tree A/work/untouched"));
        lostFileReply(desk, shelf);
        if (QTest::currentTestFailed()) return;
        files->click();
        desk->findChild<QPushButton *>("operations")->click();
        QTRY_VERIFY(modal() && modal()->objectName() == "operationsDialog");
        auto *id = modal()->findChild<QLineEdit *>("operationId");
        QTRY_VERIFY(id->isEnabled());
        id->setText(operation);
        modal()->findChild<QPushButton *>("inspectOperation")->click();
        auto *details = modal()->findChild<QPlainTextEdit *>("operationDetails");
        QTRY_VERIFY(details->toPlainText().contains("File creation recorded"));
        QVERIFY(!details->toPlainText().contains(".my notes.txt"));
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_VERIFY(!modal());
        desk->activateWindow();
        QTRY_VERIFY(origin->hasFocus() && origin->toPlainText().contains("echo source-draft"));
    }

    void projectOriginals()
    {
        const bool move = panes[5] == "move";
        auto desk = makeDesk({}, false);
        desk->resize(1280, 770);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *origin = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled));
        origin->setFocus();
        QTest::keyClicks(origin, "echo source-draft");
        QTRY_VERIFY(origin->toPlainText().contains("echo source-draft"));
        auto *changes = desk->findChild<QPushButton *>("changes");
        QVERIFY(changes && changes->isEnabled());
        QVERIFY(!desk->findChild<QWidget *>("changesPanel"));
        auto *files = desk->findChild<QPushButton *>("files");
        QVERIFY(files && files->isEnabled());
        QTest::keyClick(origin, Qt::Key_Space, Qt::ControlModifier);
        QTest::keyClick(origin, Qt::Key_F);
        auto *tree = desk->findChild<QTreeWidget *>("filesTree");
        QVERIFY(tree && files->isChecked() && !changes->isChecked());
        QTRY_VERIFY(tree->topLevelItemCount() >= 3);
        QCOMPARE(tree->topLevelItem(0)->text(0), "notes");
        QVERIFY(!tree->topLevelItem(0)->childCount());
        QVERIFY(tree->findItems(".hidden", Qt::MatchExactly).isEmpty());
        QVERIFY(tree->isEnabled());
        tree->setFocus();
        QTest::keyClick(tree, Qt::Key_Slash);
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "fileLookup");
        auto *lookup = QApplication::activeModalWidget();
        auto *term = lookup->findChild<QLineEdit *>("fileQuery");
        auto *hits = lookup->findChild<QTreeWidget *>("fileMatches");
        auto *lookupState = lookup->findChild<QLabel *>("fileLookupState");
        auto *locate = lookup->findChild<QPushButton *>("locateFile");
        QTRY_VERIFY(term->hasFocus());
        QTest::keyClicks(term, "target");
        QTest::keyClick(term, Qt::Key_Return);
        QTRY_VERIFY(lookupState->text().contains("No matching"));
        QVERIFY(!hits->currentItem() && !locate->isEnabled());
        term->setText("zz-");
        QTest::keyClick(term, Qt::Key_Return);
        QTRY_VERIFY(hits->hasFocus() && hits->topLevelItemCount() == 32);
        QVERIFY(lookupState->text().contains("Partial") && locate->isEnabled());
        QTest::keyClick(hits, Qt::Key_Up);
        QVERIFY(term->hasFocus());
        term->setText("notes/first");
        QVERIFY(!hits->currentItem() && !locate->isEnabled());
        QTest::keyClick(term, Qt::Key_Return);
        term->setText("OTHER/BESIDE");
        QTest::keyClick(term, Qt::Key_Return);
        QTRY_VERIFY(hits->currentItem() && hits->currentItem()->text(0) == "other/beside.txt");
        QCOMPARE(hits->topLevelItemCount(), 1);
        QTest::keyClick(hits, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QVERIFY(files->isChecked() && tree->currentItem() == tree->topLevelItem(0) && !tree->currentItem()->childCount());
        tree->setFocus();
        QTest::keyClick(tree, Qt::Key_Right);
        QTRY_VERIFY(tree->topLevelItem(0)->childCount() > 0);
        QTRY_COMPARE(tree->topLevelItem(0)->child(0)->text(0), QString("first.txt"));
        QTest::keyClick(tree, Qt::Key_Down);
        QCOMPARE(tree->currentItem()->text(0), "first.txt");
        auto *location = desk->findChild<QPlainTextEdit *>("filesLocation");
        QVERIFY(location->toPlainText().contains("notes/first.txt") && !location->toPlainText().contains("read on request"));
        const auto filesCapture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!filesCapture.isEmpty())
            QVERIFY(desk->grab().save(filesCapture + ".files.png", "PNG"));
        selectionPreview(desk.get(), tree);
        if (QTest::currentTestFailed()) return;
        QTest::keyClick(tree, Qt::Key_Return);
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "filePreview");
        auto *fileText = QApplication::activeModalWidget()->findChild<QPlainTextEdit *>("fileText");
        QVERIFY(fileText && fileText->isReadOnly());
        QTRY_VERIFY(fileText->toPlainText().contains("read on request A"));
        previewMarkdown(fileText, "read on request A", true);
        if (QTest::currentTestFailed()) return;
        if (move) QTest::keyClick(fileText, Qt::Key_Escape);
        else keepSnapshots(desk.get(), origin, tree, fileText);
        if (QTest::currentTestFailed()) return;
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QCOMPARE(tree->currentItem()->text(0), "first.txt");
        QTest::keyClick(desk->findChild<QCheckBox *>("filesHidden"), Qt::Key_Space);
        tree = desk->findChild<QTreeWidget *>("filesTree");
        QTRY_COMPARE(tree->findItems(".hidden", Qt::MatchExactly).size(), 1);
        QVERIFY(tree->findItems(".git", Qt::MatchExactly).isEmpty());
        tree->setFocus();
        QTest::keyClick(tree, Qt::Key_F, Qt::ControlModifier);
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "fileLookup");
        lookup = QApplication::activeModalWidget();
        term = lookup->findChild<QLineEdit *>("fileQuery");
        hits = lookup->findChild<QTreeWidget *>("fileMatches");
        QTRY_VERIFY(term->hasFocus());
        QTest::keyClicks(term, "target");
        QTest::keyClick(term, Qt::Key_Return);
        QTRY_VERIFY(hits->hasFocus() && hits->currentItem() && hits->currentItem()->text(0) == "notes/.more/target.txt");
        if (!filesCapture.isEmpty()) QVERIFY(lookup->grab().save(filesCapture + ".lookup.png", "PNG"));
        QTest::keyClick(hits, Qt::Key_Return);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(tree->currentItem() && tree->currentItem()->text(0) == "target.txt");
        QVERIFY(tree->hasFocus() && tree->currentItem()->parent()->child(0)->text(0).startsWith("Load earlier"));
        QVERIFY(!desk->findChild<QPlainTextEdit *>("fileText"));
        checkFileTrail(tree);
        if (QTest::currentTestFailed()) return;
        desk->findChild<QPushButton *>("findFile")->click();
        lookup = QApplication::activeModalWidget();
        QVERIFY(lookup && lookup->objectName() == "fileLookup");
        term = lookup->findChild<QLineEdit *>("fileQuery");
        term->setText("entry-111");
        QTest::keyClick(term, Qt::Key_Return);
        hits = lookup->findChild<QTreeWidget *>("fileMatches");
        QTRY_VERIFY(hits->currentItem() && hits->currentItem()->text(0) == "notes/.more/entry-111");
        QFile replacement("Tree A/work/notes/.more/entry-111");
        QVERIFY(replacement.open(QIODevice::WriteOnly) && replacement.write("new version") > 0);
        replacement.close();
        lookup->findChild<QPushButton *>("locateFile")->click();
        QTRY_VERIFY(desk->findChild<QLabel *>("filesState")->text().contains("No replacement selected"));
        QVERIFY(!tree->currentItem() && !desk->findChild<QPushButton *>("filesOpen")->isEnabled());
        QVERIFY(!desk->findChild<QPushButton *>("filesCopy")->isEnabled() && !desk->findChild<QComboBox *>("filesTrail")->isEnabled());
        desk->findChild<QPushButton *>("changesRefresh")->click();
        tree = desk->findChild<QTreeWidget *>("filesTree");
        QTRY_VERIFY(tree->isEnabled() && tree->currentItem() && tree->currentItem()->text(0) == "target.txt");
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *trail = desk->findChild<QComboBox *>("filesTrail");
        trail->setFocus();
        QTest::keyClick(trail, Qt::Key_Home);
        QVERIFY(!tree->currentItem() && tree->hasFocus());
        desk->findChild<QPushButton *>("changesRefresh")->click();
        tree = desk->findChild<QTreeWidget *>("filesTree");
        QTRY_VERIFY(tree->isEnabled() && !tree->currentItem());
        QVERIFY(!desk->findChild<QPushButton *>("filesCopy")->isEnabled());
        tree->setCurrentItem(tree->findItems("link", Qt::MatchExactly).value(0));
        QVERIFY(!desk->findChild<QPushButton *>("filesOpen")->isEnabled());
        QVERIFY(!desk->findChild<QPushButton *>("filesCopy")->isEnabled());
        auto *fileWidth = desk->findChild<QSlider *>("changesWidth");
        const int fileSize = fileWidth->value();
        tree->setFocus();
        QTest::keyClick(tree, Qt::Key_Space, Qt::ControlModifier);
        QTest::keyClick(tree, Qt::Key_R);
        QTRY_VERIFY(changes->isChecked());
        auto *panel = desk->findChild<QWidget *>("changesPanel");
        QVERIFY(panel && panel->isVisible());
        QVERIFY(!files->isChecked() && changes->isChecked() && !desk->findChild<QTreeWidget *>("filesTree"));
        QVERIFY(fileWidth->value() != fileSize);
        auto *section = panel->findChild<QComboBox *>("changesSection");
        auto *resizePanel = panel->findChild<QSlider *>("changesWidth");
        auto *refresh = panel->findChild<QPushButton *>("changesRefresh");
        const auto selected = [panel](const QString &tree, int column) {
            auto *rows = panel->findChild<QTreeWidget *>(tree);
            return rows && rows->currentItem() ? rows->currentItem()->text(column) : QString();
        };
        QTRY_VERIFY(!selected("workingRows", 3).isEmpty());
        checkChangeTree(panel);
        if (QTest::currentTestFailed()) return;
        auto *workingRows = panel->findChild<QTreeWidget *>("workingRows");
        workingRows->setCurrentItem(workingRows->findItems("selected-A", Qt::MatchExactly, 3).value(0));
        QCOMPARE(selected("workingRows", 3), "selected-A");
        QVERIFY(!QApplication::activeModalWidget());
        auto *inspect = panel->findChild<QPushButton *>("workingCompare");
        QVERIFY(inspect->isEnabled());
        const auto filter = [panel] { return panel->findChild<QLineEdit *>("changeFilter"); };
        auto *matches = panel->findChild<QLabel *>("changeMatches");
        QVERIFY(filter() && matches);
        auto *hideTests = panel->findChild<QCheckBox *>("hideTests");
        auto *hideGenerated = panel->findChild<QCheckBox *>("hideGenerated");
        auto *showKinds = panel->findChild<QToolButton *>("resetChangeKinds");
        QVERIFY(hideTests && hideGenerated && showKinds && !showKinds->isEnabled());
        filter()->setText("measure");
        QVERIFY(matches->text().startsWith("3/"));
        QTest::keyClick(hideTests, Qt::Key_Space);
        QCOMPARE(showKinds->text(), "Show 2");
        QCOMPARE(selected("workingRows", 3), "measure.min.js");
        QTest::keyClick(hideGenerated, Qt::Key_Space);
        QCOMPARE(showKinds->text(), "Show 3");
        QCOMPARE(matches->text(), "All hidden");
        QVERIFY(!workingRows->currentItem() && !inspect->isEnabled());
        QVERIFY(!panel->findChild<QPushButton *>("revealFile")->isEnabled());
        refresh->click();
        QTRY_VERIFY(filter() && filter()->isVisible() && filter()->text() == "measure");
        hideTests = panel->findChild<QCheckBox *>("hideTests");
        hideGenerated = panel->findChild<QCheckBox *>("hideGenerated");
        showKinds = panel->findChild<QToolButton *>("resetChangeKinds");
        matches = panel->findChild<QLabel *>("changeMatches");
        workingRows = panel->findChild<QTreeWidget *>("workingRows");
        inspect = panel->findChild<QPushButton *>("workingCompare");
        QVERIFY(hideTests->isChecked() && hideGenerated->isChecked() && !workingRows->currentItem());
        QCOMPARE(matches->text(), "All hidden");
        const auto kindCapture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!kindCapture.isEmpty()) QVERIFY(desk->grab().save(kindCapture + ".change-kinds.png", "PNG"));
        filter()->setText("contest");
        QCOMPARE(selected("workingRows", 3), "contest.ts");
        filter()->setText("review-conflict");
        QCOMPARE(selected("workingRows", 3), "tests/review-conflict.ts");
        filter()->setText("measure");
        QTest::keyClick(showKinds, Qt::Key_Space);
        QVERIFY(!hideTests->isChecked() && !hideGenerated->isChecked() && matches->text().startsWith("3/"));
        QCOMPARE(filter()->text(), "measure");
        QVERIFY(filter()->hasFocus() && inspect->isEnabled());
        QTest::keyClick(hideTests, Qt::Key_Space);
        filter()->clear();
        workingRows->setFocus();
        QTest::keyClick(workingRows, Qt::Key_Slash);
        QTRY_VERIFY(filter()->hasFocus());
        QTest::keyClicks(filter(), "No Such Path");
        QCOMPARE(matches->text(), "No matches");
        QVERIFY(!inspect->isEnabled() && !panel->findChild<QPushButton *>("workingRead")->isEnabled());
        QVERIFY(!panel->findChild<QPushButton *>("revealFile")->isEnabled() && !workingRows->currentItem());
        QVERIFY(panel->findChild<QPlainTextEdit *>("workingDetails")->toPlainText().isEmpty());
        QInputMethodEvent partial("に", {});
        QApplication::sendEvent(filter(), &partial);
        QTest::keyClick(filter(), Qt::Key_Escape);
        QVERIFY(panel->isVisible() && !filter()->text().isEmpty());
        QInputMethodEvent committed;
        QApplication::sendEvent(filter(), &committed);
        QTest::keyClick(filter(), Qt::Key_Escape);
        QTRY_VERIFY(workingRows->hasFocus() && filter()->text().isEmpty() && panel->isVisible());
        QTest::keyClick(workingRows, Qt::Key_F, Qt::ControlModifier);
        QTRY_VERIFY(filter()->hasFocus());
        QTest::keyClicks(filter(), "NOTES/ untracked");
        QVERIFY(matches->text().startsWith("2/"));
        QCOMPARE(selected("workingRows", 3), "notes/.more/target.txt");
        QTest::keyClick(filter(), Qt::Key_F3);
        QCOMPARE(selected("workingRows", 3), "notes/first.txt");
        QTest::keyClick(filter(), Qt::Key_F3);
        QCOMPARE(selected("workingRows", 3), "notes/.more/target.txt");
        QTest::keyClick(filter(), Qt::Key_F3, Qt::ShiftModifier);
        QCOMPARE(selected("workingRows", 3), "notes/first.txt");
        QTest::keyClick(filter(), Qt::Key_Down);
        QTRY_VERIFY(workingRows->hasFocus());
        QTest::keyClick(workingRows, Qt::Key_Escape);
        QVERIFY(filter()->text().isEmpty() && panel->isVisible());
        filter()->setText("selected-A");
        QCOMPARE(selected("workingRows", 3), "selected-A");
        QVERIFY(inspect->isEnabled());
        inspect->setFocus();
        QTest::keyClick(inspect, Qt::Key_Space);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *diff = QApplication::activeModalWidget()->findChild<QPlainTextEdit *>("workingPatch");
        QVERIFY(diff);
        QTRY_VERIFY(diff->toPlainText().contains("-index A\n+working bytes A"));
        QTest::keyClick(diff, Qt::Key_Period, Qt::ControlModifier);
        QTRY_VERIFY(diff->toPlainText().contains("[folded]") && !diff->toPlainText().contains("working bytes"));
        QTest::keyClick(diff, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget() && panel->isVisible());
        refresh->click();
        QTRY_COMPARE(selected("workingRows", 3), "selected-A");
        panel->findChild<QPushButton *>("workingCompare")->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        diff = QApplication::activeModalWidget()->findChild<QPlainTextEdit *>("workingPatch");
        QTRY_VERIFY(diff->toPlainText().contains("[folded]") && !diff->toPlainText().contains("working bytes"));
        QTest::keyClick(diff, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget() && panel->isVisible());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        const int initialWidth = panel->width();
        resizePanel->setFocus();
        QTest::keyClick(resizePanel, Qt::Key_Left);
        QTRY_COMPARE(panel->width(), initialWidth + 12);
        section->setFocus();
        QTest::keyClick(section, Qt::Key_End);
        QTRY_COMPARE(selected("stagedRows", 1), "selected-A");
        QVERIFY(!panel->findChild<QTreeWidget *>("workingRows"));
        const auto screenshot = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        QVERIFY(filter() && filter()->text().isEmpty());
        hideTests = panel->findChild<QCheckBox *>("hideTests");
        QVERIFY(hideTests && !hideTests->isChecked());
        QTest::keyClick(hideTests, Qt::Key_Space);
        filter()->setText("tests/");
        auto *filteredStage = panel->findChild<QTreeWidget *>("stagedRows");
        QCOMPARE(panel->findChild<QToolButton *>("resetChangeKinds")->text(), "Show 1");
        QCOMPARE(selected("stagedRows", 1), "tests/kept.py");
        QCOMPARE(filteredStage->currentItem()->text(2), "zz-cross");
        auto *asTree = panel->findChild<QCheckBox *>("changeTree");
        QTest::keyClick(asTree, Qt::Key_Space);
        QCOMPARE(selected("stagedRows", 1), "kept.py");
        QCOMPARE(filteredStage->currentItem()->parent()->text(1), "tests/ · 2/3");
        QVERIFY(panel->findChild<QPlainTextEdit *>("stagedDetails")->toPlainText().contains("Path: tests/kept.py"));
        QTest::keyClick(filter(), Qt::Key_F3);
        QCOMPARE(selected("stagedRows", 1), "review-conflict.ts");
        auto *conflictSide = panel->findChild<QComboBox *>("stagedSide");
        QCOMPARE(conflictSide->count(), 3);
        conflictSide->setCurrentIndex(2);
        const auto originalSide = conflictSide->currentData();
        QTest::keyClick(asTree, Qt::Key_Space);
        QCOMPARE(selected("stagedRows", 1), "tests/review-conflict.ts");
        QCOMPARE(conflictSide->currentData(), originalSide);
        filter()->setText("previous-A RENAMED");
        QCOMPARE(selected("stagedRows", 1), "zz-current-A");
        QVERIFY(panel->findChild<QPlainTextEdit *>("stagedDetails")->toPlainText().contains("Previous path: previous-A"));
        if (!screenshot.isEmpty())
            QVERIFY(desk->grab().save(screenshot + ".rename-filter.png", "PNG"));
        filter()->setText("no such rename");
        QVERIFY(!panel->findChild<QPushButton *>("stagedRead")->isEnabled() &&
                !panel->findChild<QPushButton *>("stagedCompare")->isEnabled());
        QVERIFY(!panel->findChild<QComboBox *>("stagedSide")->count());
        filter()->clear();
        if (!screenshot.isEmpty())
            QVERIFY(desk->grab().save(screenshot + ".changes.png", "PNG"));
        desk->resize(650, 640);
        QTRY_COMPARE(desk->width(), 650);
        QVERIFY(origin->isVisible() && panel->isVisible());
        auto *compareStaged = panel->findChild<QPushButton *>("stagedCompare");
        if (!screenshot.isEmpty())
            QVERIFY(desk->grab().save(screenshot + ".changes-narrow.png", "PNG"));
        QTRY_VERIFY(compareStaged->visibleRegion().boundingRect().contains(compareStaged->rect()));
        QTRY_VERIFY(!panel->findChild<QScrollArea *>("changesScroll")->horizontalScrollBar()->isVisible());
        QVERIFY(hideTests->visibleRegion().boundingRect().contains(hideTests->rect()));
        desk->resize(1280, 770);
        refresh->click();
        QTest::keyClick(section, Qt::Key_Home);
        origin->setFocus();
        QTRY_COMPARE(selected("workingRows", 3), "selected-A");
        QVERIFY(origin->hasFocus() && !panel->findChild<QTreeWidget *>("stagedRows"));
        QCOMPARE(filter()->text(), "selected-A");
        QVERIFY(panel->findChild<QCheckBox *>("hideTests")->isChecked());
        QVERIFY(!panel->findChild<QCheckBox *>("hideGenerated")->isChecked());
        filter()->clear();
        auto *pin = panel->findChild<QCheckBox *>("inspectorPin");
        auto *context = panel->findChild<QLabel *>("inspectorContext");
        QVERIFY(pin->isEnabled() && !pin->isChecked());
        QTest::keyClick(pin, Qt::Key_Space);
        QVERIFY(pin->isChecked() && context->text().contains("Pinned") && context->text().contains("Home"));
        QVERIFY(context->text().contains("Tree A/work"));
        auto *reveal = panel->findChild<QPushButton *>("revealFile");
        QVERIFY(reveal && reveal->isEnabled());
        workingRows = panel->findChild<QTreeWidget *>("workingRows");
        const auto nested = QString("notes/.more/target.txt");
        workingRows->setCurrentItem(workingRows->findItems(nested, Qt::MatchExactly, 3).value(0));
        QVERIFY(reveal->isEnabled() && reveal->text().contains("hidden"));
        QTest::keyClick(reveal, Qt::Key_Space);
        QTRY_VERIFY(files->isChecked() && !changes->isChecked());
        tree = panel->findChild<QTreeWidget *>("filesTree");
        QTRY_VERIFY_WITH_TIMEOUT(tree->currentItem() && tree->currentItem()->text(0) == "target.txt", 6000);
        QVERIFY(panel->findChild<QPlainTextEdit *>("filesLocation")->toPlainText().contains(nested));
        QVERIFY(!QApplication::activeModalWidget() && pin->isChecked());
        auto *children = tree->currentItem()->parent();
        QVERIFY(children && children->childCount() > 0);
        QCOMPARE(children->text(0), ".more");
        QVERIFY(children->child(0)->text(0).startsWith("Load earlier"));
        auto *otherFolder = tree->findItems("other", Qt::MatchExactly).value(0);
        QVERIFY(otherFolder);
        otherFolder->setExpanded(true);
        QTRY_VERIFY(otherFolder->childCount() && otherFolder->child(0)->text(0) == "beside.txt");
        QTest::keyClick(files, Qt::Key_Space);
        QTRY_VERIFY(!panel->isVisible() && origin->hasFocus());
        QTest::keyClick(files, Qt::Key_Space);
        tree = panel->findChild<QTreeWidget *>("filesTree");
        QTRY_COMPARE(selected("filesTree", 0), "target.txt");
        QVERIFY(panel->findChild<QCheckBox *>("filesHidden")->isChecked());
        children = tree->currentItem()->parent();
        QVERIFY(children && children->isExpanded() && children->parent()->isExpanded());
        QCOMPARE(children->childCount(), 3);
        QVERIFY(children->child(0)->text(0).startsWith("Load earlier"));
        otherFolder = tree->findItems("other", Qt::MatchExactly).value(0);
        QVERIFY(otherFolder && otherFolder->isExpanded() && otherFolder->child(0)->text(0) == "beside.txt");
        QVERIFY(!QApplication::activeModalWidget());
        if (!screenshot.isEmpty())
            QVERIFY(desk->grab().save(screenshot + ".revealed.png", "PNG"));
        tree->setCurrentItem(children->child(0));
        QCOMPARE(panel->findChild<QComboBox *>("filesTrail")->currentText(), ".more");
        QVERIFY(!panel->findChild<QPushButton *>("filesCopy")->isEnabled());
        QTest::keyClick(tree, Qt::Key_Return);
        QTRY_COMPARE(children->childCount(), 130);
        QCOMPARE(children->child(0)->text(0), "entry-000");
        QCOMPARE(children->child(129)->text(0), "target.txt");
        tree->setCurrentItem(children->child(129));
        tree->scrollToItem(children->child(120), QAbstractItemView::PositionAtTop);
        QTRY_VERIFY(tree->itemAt(1, 1));
        const auto oldTop = tree->itemAt(1, 1)->text(0);
        refresh->click();
        tree = panel->findChild<QTreeWidget *>("filesTree");
        QTRY_COMPARE(selected("filesTree", 0), "target.txt");
        QCOMPARE(tree->currentItem()->parent()->childCount(), 130);
        QTRY_VERIFY(tree->itemAt(1, 1) && tree->itemAt(1, 1)->text(0) == oldTop);
        if (!screenshot.isEmpty()) QVERIFY(desk->grab().save(screenshot + ".file-position.png", "PNG"));
        QFile changed("Tree A/work/notes/.more/target.txt");
        QVERIFY(changed.open(QIODevice::WriteOnly));
        QVERIFY(changed.write("different file bytes") > 0);
        changed.close();
        refresh->click();
        tree = panel->findChild<QTreeWidget *>("filesTree");
        QTRY_VERIFY(panel->findChild<QLabel *>("filesState")->text().contains("Previous selection changed"));
        QVERIFY(tree->isEnabled() && !tree->currentItem() && !panel->findChild<QPushButton *>("filesOpen")->isEnabled());
        otherFolder = tree->findItems("other", Qt::MatchExactly).value(0);
        QVERIFY(otherFolder && otherFolder->isExpanded());
        tree->setCurrentItem(otherFolder->child(0));
        previewJson(tree);
        if (QTest::currentTestFailed()) return;
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QCOMPARE(tree->currentItem(), otherFolder->child(0));
        QDir fixtureFolder;
        QVERIFY(fixtureFolder.rename("Tree A/work/other", "Tree A/work/moved-other"));
        QVERIFY(fixtureFolder.mkdir("Tree A/work/other"));
        QFile decoy("Tree A/work/other/beside.txt");
        QVERIFY(decoy.open(QIODevice::WriteOnly));
        decoy.close();
        refresh->click();
        tree = panel->findChild<QTreeWidget *>("filesTree");
        QTRY_VERIFY(panel->findChild<QLabel *>("filesState")->text().contains("Previous selection changed"));
        otherFolder = tree->findItems("other", Qt::MatchExactly).value(0);
        QVERIFY(otherFolder && !otherFolder->isExpanded() && !otherFolder->childCount());
        QVERIFY(tree->isEnabled() && !tree->currentItem());
        tree->setCurrentItem(tree->findItems("first.txt", Qt::MatchExactly | Qt::MatchRecursive).value(0));
        QCOMPARE(selected("filesTree", 0), "first.txt");
        QTest::keyClick(changes, Qt::Key_Space);
        QTRY_VERIFY(panel->findChild<QLabel *>("workingState") &&
                    panel->findChild<QLabel *>("workingState")->text().contains("Previous selection changed"));
        QVERIFY(selected("workingRows", 3).isEmpty());
        workingRows = panel->findChild<QTreeWidget *>("workingRows");
        auto *anchor = workingRows->findItems("zz-12-", Qt::MatchStartsWith, 3).value(0);
        auto *chosen = workingRows->findItems("zz-16-", Qt::MatchStartsWith, 3).value(0);
        QVERIFY(anchor && chosen);
        workingRows->setCurrentItem(chosen);
        workingRows->scrollToItem(anchor, QAbstractItemView::PositionAtTop);
        QTRY_COMPARE(workingRows->itemAt(1, 1), anchor);
        QTRY_VERIFY(workingRows->horizontalScrollBar()->maximum() >= 41);
        workingRows->horizontalScrollBar()->setValue(41);
        const auto scrollSelection = chosen->text(3);
        const auto scrollTop = anchor->text(3);
        QTest::keyClick(changes, Qt::Key_Space);
        QTRY_VERIFY(origin->hasFocus());
        QTest::keyClick(changes, Qt::Key_Space);
        QTRY_COMPARE(selected("workingRows", 3), scrollSelection);
        workingRows = panel->findChild<QTreeWidget *>("workingRows");
        QTRY_VERIFY(workingRows->itemAt(1, 1) && workingRows->itemAt(1, 1)->text(3) == scrollTop);
        matches = panel->findChild<QLabel *>("changeMatches");
        QTRY_VERIFY(matches->width() >= matches->sizeHint().width());
        QCOMPARE(workingRows->horizontalScrollBar()->value(), 41);
        QCOMPARE(workingRows->itemAt(1, 1)->text(3), scrollTop);
        if (!screenshot.isEmpty())
            QVERIFY(desk->grab().save(screenshot + ".review-position.png", "PNG"));
        workingRows->setCurrentItem(workingRows->findItems("selected-A", Qt::MatchExactly, 3).value(0));
        QFile modified("Tree A/work/selected-A");
        QVERIFY(modified.open(QIODevice::WriteOnly));
        QVERIFY(modified.write("changed after listing\n") > 0);
        modified.close();
        QTest::keyClick(reveal, Qt::Key_Space);
        QTRY_VERIFY(panel->findChild<QLabel *>("filesState")->text().contains("No replacement selected"));
        QVERIFY(!panel->findChild<QTreeWidget *>("filesTree")->currentItem());
        QTest::keyClick(changes, Qt::Key_Space);
        QTest::keyClick(section, Qt::Key_End);
        QTRY_COMPARE(selected("stagedRows", 1), "selected-A");
        QTest::keyClick(reveal, Qt::Key_Space);
        QTRY_COMPARE(selected("filesTree", 0), "selected-A");
        QVERIFY(panel->findChild<QLabel *>("filesState")->text().contains("may differ"));
        QTest::keyClick(changes, Qt::Key_Space);
        QTest::keyClick(section, Qt::Key_Home);
        const auto drifted = [panel](const QString &state) {
            auto *status = panel->findChild<QLabel *>(state);
            return status && status->text().contains("Previous selection changed or missing");
        };
        QTRY_VERIFY(drifted("workingState"));
        QVERIFY(!panel->findChild<QPushButton *>("workingCompare")->isEnabled());
        QVERIFY(selected("workingRows", 3).isEmpty() && !reveal->isVisible());
        refresh->click();
        QTRY_VERIFY(drifted("workingState"));
        workingRows = panel->findChild<QTreeWidget *>("workingRows");
        QVERIFY(!workingRows->currentItem());
        workingRows->setCurrentItem(workingRows->findItems("selected-A", Qt::MatchExactly, 3).value(0));
        QVERIFY(!drifted("workingState") && reveal->isEnabled());
        panel->findChild<QPushButton *>("workingCompare")->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        diff = QApplication::activeModalWidget()->findChild<QPlainTextEdit *>("workingPatch");
        QTRY_VERIFY(diff->toPlainText().contains("+changed after listing") && !diff->toPlainText().contains("[folded]"));
        QTest::keyClick(diff, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        filter()->setText("absent selection");
        refresh->click();
        QTRY_VERIFY(filter() && filter()->isVisible());
        QCOMPARE(filter()->text(), "absent selection");
        QCOMPARE(panel->findChild<QLabel *>("changeMatches")->text(), "No matches");
        QVERIFY(!drifted("workingState") && selected("workingRows", 3).isEmpty());
        filter()->setText("selected-A");
        if (move) filter()->clear();
        origin->setFocus();
        desk->findChild<QPushButton *>("projects")->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *roots = dialog->findChild<QTreeWidget *>("projectList");
        auto *rows = dialog->findChild<QTreeWidget *>("projectPanes");
        auto *detail = dialog->findChild<QPlainTextEdit *>("projectOriginal");
        auto *query = dialog->findChild<QLineEdit *>("projectFilter");
        auto *all = dialog->findChild<QPushButton *>("projectAll");
        auto *none = dialog->findChild<QPushButton *>("projectUnbound");
        auto *go = dialog->findChild<QPushButton *>("projectVisit");
        auto *launch = dialog->findChild<QPushButton *>("projectOpen");
        auto *coverage = dialog->findChild<QLabel *>("projectCoverage");
        QTRY_VERIFY(query->isEnabled() && rows->topLevelItemCount() == 5);
        QCOMPARE(roots->topLevelItemCount(), 2);
        QVERIFY(roots->currentItem());
        QCOMPARE(roots->currentItem()->text(3), panes[3]);
        QCOMPARE(roots->topLevelItem(0)->text(0), roots->topLevelItem(1)->text(0));
        QVERIFY(detail->toPlainText().contains(panes[1]));
        QVERIFY(!detail->toPlainText().contains("source-draft"));
        QVERIFY(go->isEnabled() && launch->isEnabled());
        all->click();
        QVERIFY(!launch->isEnabled());
        QVERIFY(coverage->text().contains("4 tabs · 5 panes"));
        none->click();
        QVERIFY(!launch->isEnabled() && detail->toPlainText().contains("No project"));
        QTest::keyClick(rows, Qt::Key_Slash);
        QTRY_VERIFY(query->hasFocus());
        QTest::keyClicks(query, "absent text");
        QVERIFY(!go->isEnabled() && !launch->isEnabled());
        QTest::keyClick(query, Qt::Key_Escape);
        QVERIFY(dialog->isVisible() && query->text().isEmpty());
        query->setText("parked");
        QVERIFY(!go->isEnabled() && detail->toPlainText().contains("Recover"));
        query->clear();
        auto *target = roots->findItems(panes[4], Qt::MatchExactly, 3).value(0);
        QVERIFY(target);
        roots->setCurrentItem(target);
        QCOMPARE(target->text(4), "2");
        QCOMPARE(target->text(5), "3");
        query->setText("work studio linux");
        QCOMPARE(target->text(4), "1");
        QCOMPARE(target->text(5), "1");
        QVERIFY(go->isEnabled() && detail->toPlainText().contains(panes[2]));
        QVERIFY(detail->toPlainText().contains("Tree B/work"));
        QVERIFY(!dialog->findChild<QLabel *>("projectMap")->pixmap().isNull());
        QInputMethodEvent ime("に", {});
        QApplication::sendEvent(query, &ime);
        QTest::keyClick(query, Qt::Key_Return);
        QVERIFY(query->hasFocus());
        QInputMethodEvent end;
        QApplication::sendEvent(query, &end);
        QTest::keyClick(query, Qt::Key_Down);
        QTRY_VERIFY(rows->hasFocus());
        if (move) {
            QProcess command;
            command.start(QCoreApplication::applicationDirPath() + "/gentrix", panes.mid(6));
            QVERIFY(command.waitForFinished(4000));
            QCOMPARE(command.exitCode(), 0);
        } else {
            query->clear();
            QVERIFY(detail->toPlainText().contains(panes[2]));
            const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
            if (!capture.isEmpty())
                QVERIFY(dialog->grab().save(capture + ".originals.png", "PNG"));
        }
        QTest::keyClick(rows, Qt::Key_Return);
        if (move) {
            QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "routeEvidence");
            QVERIFY(origin->isVisible());
            QTest::keyClick(QApplication::activeModalWidget(), Qt::Key_Escape);
        }
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        if (!move) {
            QTRY_VERIFY(desk->findChild<QWidget *>(panes[2]));
            auto *destination = desk->findChild<QWidget *>(panes[2])->findChild<QPlainTextEdit *>();
            QTRY_VERIFY(destination->hasFocus() && !origin->isVisible());
            QVERIFY(!destination->testAttribute(Qt::WA_InputMethodEnabled));
            QTRY_VERIFY(context->text().contains("different project binding"));
            QCOMPARE(selected("workingRows", 3), "selected-A");
            QVERIFY(destination->hasFocus());
            const auto modal = [] { return QApplication::activeModalWidget(); };
            desk->findChild<QPushButton *>("searchTasks")->click();
            QTRY_VERIFY(modal() && modal()->objectName() == "taskSearch");
            modal()->findChild<QPushButton *>("searchActions")->click();
            QTRY_VERIFY(modal() && modal()->objectName() == "commandPalette");
            auto *palette = modal();
            auto *action = palette->findChild<QLineEdit *>("paletteQuery");
            action->setText("review.open");
            auto *commands = palette->findChild<QTreeWidget *>("paletteRows");
            QTRY_VERIFY(commands->currentItem() && commands->currentItem()->text(0) == "Changes");
            QVERIFY(commands->currentItem()->text(2).contains("Ctrl+Space") && palette->findChild<QPushButton *>("paletteEdit")->isEnabled());
            QTest::keyClick(action, Qt::Key_F1);
            QTRY_VERIFY(modal() && modal()->objectName() == "actionExplanation");
            QTRY_VERIFY(modal()->findChild<QPlainTextEdit *>("explainDetails")->toPlainText().contains("Pinned project " + panes[3]));
            QTest::keyClick(modal(), Qt::Key_Escape);
            QTRY_COMPARE(modal(), palette);
            QTest::keyClick(palette, Qt::Key_Escape);
            QTRY_VERIFY(modal() && modal()->objectName() == "taskSearch");
            QTest::keyClick(modal(), Qt::Key_Escape);
            QTRY_VERIFY(!modal());
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            QTest::keyClick(files, Qt::Key_Space);
            QTRY_VERIFY(panel->findChild<QTreeWidget *>("filesTree")->findItems("selected-A", Qt::MatchExactly).size() == 1);
            QVERIFY(context->text().contains("Tree A/work") && !context->text().contains("Tree B/work"));
            if (!screenshot.isEmpty())
                QVERIFY(desk->grab().save(screenshot + ".pinned-files.png", "PNG"));
            leaveFileDraft(desk.get());
            if (QTest::currentTestFailed()) return;
            QTest::keyClick(panel->findChild<QCheckBox *>("filesHidden"), Qt::Key_Escape);
            QTRY_VERIFY(!panel->isVisible());
            QTest::keyClick(changes, Qt::Key_Space);
            QVERIFY(panel->isVisible() && pin->isChecked());
            QTRY_COMPARE(selected("workingRows", 3), "selected-A");
            QCOMPARE(filter()->text(), "selected-A");
            QDir fixture;
            QVERIFY(fixture.rename("Tree A/work", "Tree A/missing"));
            refresh->click();
            QTRY_VERIFY(panel->findChild<QLabel *>("changesSource")->text().contains("could not be verified"));
            QVERIFY(pin->isChecked() && context->text().contains("Tree A/work") && !panel->findChild<QTreeWidget *>("workingRows"));
            QVERIFY(fixture.mkdir("Tree A/work"));
            QTest::keyClick(files, Qt::Key_Space);
            QTRY_VERIFY(panel->findChild<QLabel *>("filesState")->text().contains("changed or unavailable"));
            QVERIFY(pin->isChecked() && !panel->findChild<QTreeWidget *>("filesTree")->isEnabled());
            QVERIFY(fixture.rename("Tree A/work", "Tree A/substitute"));
            QVERIFY(fixture.rename("Tree A/missing", "Tree A/work"));
            refresh->click();
            QTest::keyClick(pin, Qt::Key_Space);
            QTRY_VERIFY(panel->findChild<QTreeWidget *>("filesTree")->findItems("selected-B", Qt::MatchExactly).size() == 1);
            QVERIFY(!pin->isChecked() && context->text().contains("Studio"));
            visitDraftOnAnotherProject(desk.get());
            if (QTest::currentTestFailed()) return;
            QVERIFY(!panel->findChild<QCheckBox *>("filesHidden")->isChecked());
            QVERIFY(panel->findChild<QTreeWidget *>("filesTree")->findItems(".hidden", Qt::MatchExactly).isEmpty());
            QTest::keyClick(changes, Qt::Key_Space);
            destination->setFocus();
            QTRY_COMPARE(selected("workingRows", 3), "selected-B");
            QVERIFY(destination->hasFocus());
            QVERIFY(filter()->text().isEmpty());
            files->click();
            destination->setFocus();
            refresh->click();
            desk->findChild<QPushButton *>("navigateBack")->click();
        }
        QTRY_VERIFY(origin->isVisible() && origin->toPlainText().contains("echo source-draft"));
        if (!move) QTRY_VERIFY(origin->hasFocus());
        QVERIFY(changes->isChecked() && !files->isChecked());
        QTRY_COMPARE(selected("workingRows", 3), "selected-A");
        section->setFocus();
        if (!move) {
            QCOMPARE(filter()->text(), "selected-A");
            QTest::keyClick(section, Qt::Key_Escape);
            QVERIFY(panel->isVisible() && filter()->text().isEmpty());
            section->setFocus();
        }
        QTest::keyClick(section, Qt::Key_End);
        QTRY_COMPARE(selected("stagedRows", 1), "selected-A");
        auto *stagedRows = panel->findChild<QTreeWidget *>("stagedRows");
        stagedRows->setCurrentItem(stagedRows->findItems("zy-conflict", Qt::MatchExactly, 1).value(0));
        auto *side = panel->findChild<QComboBox *>("stagedSide");
        auto *pair = panel->findChild<QComboBox *>("stagedPair");
        QCOMPARE(side->count(), 3);
        QCOMPARE(pair->count(), 3);
        side->setCurrentIndex(2);
        pair->setCurrentIndex(1);
        const auto theirs = side->currentData().toJsonObject();
        const auto compareBase = pair->currentData().toJsonObject();
        refresh->click();
        QTRY_COMPARE(selected("stagedRows", 1), "zy-conflict");
        QCOMPARE(panel->findChild<QComboBox *>("stagedSide")->currentData().toJsonObject(), theirs);
        QCOMPARE(panel->findChild<QComboBox *>("stagedPair")->currentData().toJsonObject(), compareBase);
        if (!move) {
            auto observer = makeDesk({}, true);
            observer->show();
            QTRY_VERIFY(observer->findChild<QWidget *>(panes[1]));
            observer->findChild<QPushButton *>("changes")->click();
            observer->findChild<QComboBox *>("changesSection")->setCurrentIndex(1);
            auto *other = observer->findChild<QWidget *>("changesPanel");
            QTRY_VERIFY(other->findChild<QTreeWidget *>("stagedRows") && other->findChild<QTreeWidget *>("stagedRows")->currentItem());
            QCOMPARE(other->findChild<QTreeWidget *>("stagedRows")->currentItem()->text(1), "selected-A");
            QVERIFY(!other->findChild<QCheckBox *>("hideTests")->isChecked());
            observer->findChild<QPushButton *>("files")->click();
            QTRY_VERIFY(other->findChild<QTreeWidget *>("filesTree") && other->findChild<QTreeWidget *>("filesTree")->currentItem());
            QVERIFY(!other->findChild<QPushButton *>("filesNew"));
            QVERIFY(!other->findChild<QToolButton *>("fileDrafts"));
            QVERIFY(panel->findChild<QCheckBox *>("hideTests")->isChecked());
            QCOMPARE(selected("stagedRows", 1), "zy-conflict");
        }
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QProcess remove;
        remove.setWorkingDirectory("Tree A/work");
        remove.start("/usr/bin/git", {"update-index", "--force-remove", "--", "zy-conflict"});
        QVERIFY(remove.waitForFinished(3000));
        QCOMPARE(remove.exitCode(), 0);
        refresh->click();
        QTRY_VERIFY(drifted("stagedStatus"));
        QVERIFY(selected("stagedRows", 1).isEmpty());
        QVERIFY(!panel->findChild<QPushButton *>("stagedRead")->isEnabled());
        QVERIFY(!panel->findChild<QPushButton *>("stagedCompare")->isEnabled());
        section->setFocus();
        QTest::keyClick(section, Qt::Key_Escape);
        QTRY_VERIFY(!panel->isVisible() && !changes->isChecked());
        QVERIFY(!panel->findChild<QTreeWidget *>("stagedRows"));
        QTRY_VERIFY(origin->hasFocus());
        if (!move) fileCreation(desk.get(), origin);
    }

    static void compareLayouts(QWidget *dialog, QPlainTextEdit *unified, const QString &capture)
    {
        auto *mode = dialog->findChild<QComboBox *>("diffLayout");
        auto *ranges = dialog->findChild<QComboBox *>("diffRange");
        auto *totals = dialog->findChild<QLabel *>("diffTotals");
        QVERIFY(mode && ranges && totals && totals->isVisible());
        QCOMPARE(totals->text(), "+37 added · −2 removed");
        QCOMPARE(ranges->count(), 2);
        QCOMPARE(ranges->itemText(0), "-1,4 +1,39");
        QVERIFY(!dialog->findChild<QPlainTextEdit *>("diffBefore"));
        QTRY_VERIFY(unified->horizontalScrollBar()->maximum() >= 40);
        unified->horizontalScrollBar()->setValue(40);
        ranges->setFocus();
        QTest::keyClick(ranges, Qt::Key_End);
        QTRY_VERIFY(unified->hasFocus() && unified->textCursor().block().text().startsWith("@@ -11,4 +46,4 @@"));
        QCOMPARE(unified->horizontalScrollBar()->value(), 40);
        mode->setFocus();
        QTest::keyClick(mode, Qt::Key_End);
        auto *left = dialog->findChild<QPlainTextEdit *>("diffBefore");
        auto *right = dialog->findChild<QPlainTextEdit *>("diffAfter");
        QVERIFY(left && right && left->isReadOnly() && right->isReadOnly());
        QTRY_VERIFY(left->isVisible() && right->isVisible() && !unified->isVisible());
        QCOMPARE(left->blockCount(), right->blockCount());
        QCOMPARE(left->textCursor().blockNumber(), right->textCursor().blockNumber());
        QVERIFY(left->textCursor().block().text().startsWith("@@ -11,4 +46,4 @@"));
        QVERIFY(left->toPlainText().contains("\n-first\n\n") && !left->toPlainText().contains("extra"));
        QVERIFY(right->toPlainText().contains("\n+changed\n+wide "));
        QCOMPARE(left->document()->findBlockByNumber(37).text(), " stable");
        QCOMPARE(right->document()->findBlockByNumber(37).text(), " stable");
        QVERIFY(!left->toPlainText().contains("No newline"));
        QVERIFY(right->toPlainText().endsWith("+@@ -not-a-hunk⟨U+001B⟩\n\\ No newline at end of file\n"));
        QTRY_VERIFY(left->verticalScrollBar()->maximum() > 4 && right->horizontalScrollBar()->maximum() > 60);
        left->verticalScrollBar()->setValue(2);
        QCOMPARE(right->verticalScrollBar()->value(), 2);
        right->verticalScrollBar()->setValue(4);
        QCOMPARE(left->verticalScrollBar()->value(), 4);
        right->horizontalScrollBar()->setValue(60);
        right->setFocus();
        QTest::keyClick(right, Qt::Key_F3, Qt::ShiftModifier);
        QTRY_COMPARE(ranges->currentIndex(), 0);
        QVERIFY(right->hasFocus() && left->textCursor().blockNumber() == 0 && right->textCursor().blockNumber() == 0);
        QCOMPARE(right->horizontalScrollBar()->value(), 60);
        right->horizontalScrollBar()->setValue(0);
        QTest::keyClick(right, Qt::Key_F3);
        QTRY_COMPARE(ranges->currentIndex(), 1);
        if (!capture.isEmpty()) QVERIFY(dialog->grab().save(capture + "." + dialog->objectName() + "-split.png", "PNG"));
        mode->setCurrentIndex(0);
        QTRY_VERIFY(unified->hasFocus() && unified->textCursor().block().text().startsWith("@@ -11,4 +46,4 @@"));
        QCOMPARE(unified->horizontalScrollBar()->value(), 40);
        mode->setCurrentIndex(1);
        QCOMPARE(dialog->findChild<QPlainTextEdit *>("diffAfter"), right);
        mode->setCurrentIndex(0);
        unified->horizontalScrollBar()->setValue(0);
        QTest::keyClick(unified, Qt::Key_F3, Qt::ShiftModifier);
        QTRY_COMPARE(ranges->currentIndex(), 0);
        auto *fold = dialog->findChild<QPushButton *>("foldHunk");
        auto *expand = dialog->findChild<QPushButton *>("expandHunks");
        QVERIFY(fold && fold->isEnabled() && expand && !expand->isEnabled());
        const auto full = unified->toPlainText();
        QTest::keyClick(unified, Qt::Key_Period, Qt::ControlModifier);
        QTRY_VERIFY(expand->isEnabled() && unified->toPlainText().startsWith("@@ -1,4 +1,39 @@  [folded]\n@@ -11,4"));
        QVERIFY(!unified->toPlainText().contains("extra"));
        if (dialog->objectName() == "workingDiff") {
            unified->selectAll();
            unified->copy();
            const auto copied = QApplication::clipboard()->text();
            QVERIFY(copied.contains("[folded]") && copied.contains("-last") && !copied.contains("extra"));
        }
        mode->setCurrentIndex(1);
        QVERIFY(!left->toPlainText().contains("-first") && !right->toPlainText().contains("+changed"));
        QTest::keyClick(left, Qt::Key_F3);
        QTRY_COMPARE(ranges->currentIndex(), 1);
        QCOMPARE(left->textCursor().blockNumber(), 1);
        QCOMPARE(right->textCursor().blockNumber(), 1);
        QVERIFY(right->toPlainText().contains("No newline"));
        if (!capture.isEmpty()) QVERIFY(dialog->grab().save(capture + ".folded.png", "PNG"));
        QTest::mouseClick(fold, Qt::LeftButton);
        QVERIFY(!right->toPlainText().contains("No newline") && !left->toPlainText().contains("-last"));
        QCOMPARE(right->toPlainText().count("[folded]"), 2);
        QTest::keyClick(left, Qt::Key_F3, Qt::ShiftModifier);
        QCOMPARE(fold->text(), "Expand hunk");
        QTest::keyClick(left, Qt::Key_Period, Qt::ControlModifier);
        QVERIFY(left->toPlainText().contains("-first") && !left->toPlainText().contains("-last"));
        QCOMPARE(totals->text(), "+37 added · −2 removed");
        QTest::keyClick(expand, Qt::Key_Space);
        QVERIFY(!expand->isEnabled());
        mode->setCurrentIndex(0);
        QCOMPARE(unified->toPlainText(), full);
    }

    void registeredWorktrees()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *origin = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled));
        origin->setFocus();
        QTest::keyClicks(origin, "private draft");
        QTRY_VERIFY(origin->toPlainText().contains("private draft"));
        const auto modal = [] { return QApplication::activeModalWidget(); };
        auto *open = desk->findChild<QPushButton *>("projects");
        QTRY_VERIFY(open->isEnabled());
        QTest::keyClick(open, Qt::Key_Space);
        QTRY_VERIFY(modal() && modal()->objectName() == "projectsDialog");
        auto *dialog = modal();
        auto *projects = dialog->findChild<QTreeWidget *>("projectList");
        QTRY_COMPARE(projects->topLevelItemCount(), 1);
        QTest::keyClick(projects, Qt::Key_Home);
        QTRY_VERIFY(projects->currentItem() && projects->currentItem()->text(3) == panes[2]);
        auto *worktrees = dialog->findChild<QPushButton *>("projectWorktrees");
        QVERIFY(worktrees->isEnabled());
        QTest::keyClick(worktrees, Qt::Key_Space);
        QTRY_VERIFY(modal() && modal()->objectName() == "worktreesDialog");
        auto *picker = modal();
        auto *rows = picker->findChild<QTreeWidget *>("worktreeRows");
        auto *review = picker->findChild<QPushButton *>("worktreeReview");
        auto *detail = picker->findChild<QPlainTextEdit *>("worktreeDetails");
        auto *state = picker->findChild<QLabel *>("worktreeState");
        QTRY_VERIFY_WITH_TIMEOUT(!state->text().startsWith("Reading"), 7000);
        QVERIFY2(rows->topLevelItemCount() == 4, qPrintable(state->text()));
        QVERIFY(rows->selectedItems().isEmpty() && !review->isEnabled());
        QTest::keyClick(rows, Qt::Key_Home);
        QVERIFY(!review->isEnabled() && detail->toPlainText().contains(panes[2]));
        for (int i = 1; i < 4; ++i) {
            QTest::keyClick(rows, Qt::Key_Down);
            if (rows->currentItem()->text(4) == panes[3])
                break;
            QVERIFY(!review->isEnabled());
        }
        QCOMPARE(rows->currentItem()->text(4), panes[3]);
        QCOMPARE(rows->currentItem()->text(2), "Locked");
        QVERIFY(review->isEnabled() && detail->isReadOnly());
        QVERIFY(detail->toPlainText().contains("refs/heads/topic"));
        QVERIFY(!detail->toPlainText().contains("private"));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(picker->grab().save(capture + ".worktrees.png", "PNG"));
        QTest::keyClick(review, Qt::Key_Space);
        QVERIFY(!review->isEnabled());
        QTRY_COMPARE_WITH_TIMEOUT(modal(), dialog, 7000);
        auto *save = dialog->findChild<QPushButton *>("projectSave");
        QVERIFY(save->isVisible() && save->isEnabled());
        QCOMPARE(dialog->findChild<QLineEdit *>("projectPath")->text(), panes[3]);
        QVERIFY(dialog->findChild<QPlainTextEdit *>("projectPreview")->toPlainText().contains(panes[3]));
        QCOMPARE(projects->topLevelItemCount(), 1);
        QTest::keyClick(save, Qt::Key_Space);
        QTRY_COMPARE(projects->topLevelItemCount(), 2);
        QTRY_VERIFY(projects->currentItem() && projects->currentItem()->text(1) == panes[3]);
        QTest::keyClick(dialog->findChild<QPushButton *>("projectCheckout"), Qt::Key_Space);
        QTRY_VERIFY(modal() && modal()->objectName() == "projectCheckoutDialog");
        auto *checkout = modal();
        auto *staged = checkout->findChild<QPushButton *>("checkoutStaged");
        QTRY_VERIFY(staged->isEnabled());
        auto *working = checkout->findChild<QPushButton *>("checkoutWorking");
        QVERIFY(working->isEnabled());
        QTest::keyClick(working, Qt::Key_Space);
        QTRY_VERIFY(modal() && modal()->objectName() == "projectWorking");
        auto *workingState = modal()->findChild<QLabel *>("workingState");
        QTRY_VERIFY_WITH_TIMEOUT(!workingState->text().startsWith("Reading"), 7000);
        QVERIFY2(workingState->text().contains("Unmerged: 3 · Untracked: 2"), qPrintable(workingState->text()));
        auto *paths = modal()->findChild<QTreeWidget *>("workingRows");
        QTest::keyClick(modal()->findChild<QCheckBox *>("hideTests"), Qt::Key_Space);
        QCOMPARE(modal()->findChild<QLabel *>("changeMatches")->text(), "6/7");
        QTest::keyClick(modal()->findChild<QCheckBox *>("changeTree"), Qt::Key_Space);
        QTest::keyClick(paths, Qt::Key_End);
        auto *workingDetail = modal()->findChild<QPlainTextEdit *>("workingDetails");
        QVERIFY(workingDetail && workingDetail->isReadOnly());
        QVERIFY(workingDetail->toPlainText().contains("untracked note") && !workingDetail->toPlainText().contains("private untracked bytes"));
        if (!capture.isEmpty())
            QVERIFY(modal()->grab().save(capture + ".working.png", "PNG"));
        auto *workingList = modal();
        auto *workingRead = workingList->findChild<QPushButton *>("workingRead");
        QVERIFY(workingRead && workingRead->isEnabled());
        QTest::keyClick(paths, Qt::Key_Slash);
        auto *terms = workingList->findChild<QLineEdit *>("changeFilter");
        QTRY_VERIFY(terms && terms->hasFocus());
        QTest::keyClicks(terms, "private untracked bytes");
        QVERIFY(!paths->currentItem() && !workingRead->isEnabled());
        terms->setText("untracked note");
        QTest::keyClick(terms, Qt::Key_Escape);
        QTRY_VERIFY(paths->hasFocus() && workingRead->isEnabled());
        QCOMPARE(paths->currentItem()->text(3), "untracked note");
        QTest::keyClick(workingRead, Qt::Key_Space);
        QTRY_VERIFY(modal() && modal()->objectName() == "workingPreview");
        auto *workingText = modal()->findChild<QPlainTextEdit *>("workingText");
        QVERIFY(workingText && workingText->isReadOnly());
        QTRY_COMPARE(workingText->toPlainText(), QString("private untracked bytes"));
        previewMarkdown(workingText, "private untracked bytes");
        if (QTest::currentTestFailed()) return;
        if (!capture.isEmpty())
            QVERIFY(modal()->grab().save(capture + ".working-preview.png", "PNG"));
        QTest::keyClick(workingText, Qt::Key_Escape);
        QTRY_COMPARE(modal(), workingList);
        auto *workingCompare = workingList->findChild<QPushButton *>("workingCompare");
        QVERIFY(workingCompare && workingCompare->isEnabled());
        QTest::keyClick(workingCompare, Qt::Key_Space);
        QTRY_VERIFY(modal() && modal()->objectName() == "workingDiff");
        QTRY_COMPARE(modal()->findChild<QLabel *>("diffTotals")->text(), "+1 added · −0 removed");
        modal()->findChild<QComboBox *>("diffLayout")->setCurrentIndex(1);
        auto *missingSide = modal()->findChild<QPlainTextEdit *>("diffBefore");
        auto *newSide = modal()->findChild<QPlainTextEdit *>("diffAfter");
        QCOMPARE(missingSide->toPlainText(), "@@ -0,0 +1 @@\n\n\n");
        QVERIFY(!modal()->findChild<QCheckBox *>("diffIgnoreSpacing")->isVisible());
        QCOMPARE(newSide->toPlainText(), "@@ -0,0 +1 @@\n+private untracked bytes\n\\ No newline at end of file\n");
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), workingList);
        paths->setCurrentItem(paths->findItems("zzz.generated.js", Qt::MatchExactly, 3).value(0));
        QTest::keyClick(workingCompare, Qt::Key_Space);
        QTRY_VERIFY(modal() && modal()->objectName() == "workingDiff");
        auto *spacing = modal()->findChild<QCheckBox *>("diffIgnoreSpacing");
        auto *spaced = modal()->findChild<QPlainTextEdit *>("workingPatch");
        auto *spaceStatus = modal()->findChild<QLabel *>("workingDiffState");
        auto *layout = modal()->findChild<QComboBox *>("diffLayout");
        QTRY_VERIFY(spacing->isVisible() && spaced->toPlainText().contains("+generated   output"));
        layout->setCurrentIndex(1);
        QTest::keyClick(spacing, Qt::Key_Space);
        QVERIFY(spaced->toPlainText().isEmpty() && !spacing->isEnabled());
        QVERIFY(!modal()->findChild<QPlainTextEdit *>("diffAfter"));
        QTRY_VERIFY(spaceStatus->text().contains("original bytes differ"));
        QVERIFY(spacing->isEnabled() && spacing->isChecked() && !layout->isVisible());
        QVERIFY(modal()->findChild<QLabel *>("diffTotals")->text().isEmpty());
        if (!capture.isEmpty()) QVERIFY(modal()->grab().save(capture + ".spacing.png", "PNG"));
        QTest::keyClick(spacing, Qt::Key_Space);
        QTRY_VERIFY(layout->isVisible() && layout->currentIndex() == 1);
        QVERIFY(modal()->findChild<QPlainTextEdit *>("diffAfter")->toPlainText().contains("+generated   output"));
        QFile modified(QDir(panes[3]).filePath("zzz.generated.js"));
        QVERIFY(modified.open(QIODevice::WriteOnly) && modified.write("replacement text") > 0);
        modified.close();
        QTest::keyClick(spacing, Qt::Key_Space);
        QTRY_VERIFY(spaceStatus->text().contains("index changed"));
        QVERIFY(spaced->toPlainText().isEmpty() && !modal()->findChild<QPlainTextEdit *>("diffAfter"));
        QVERIFY(!spacing->isEnabled() && !modal()->findChild<QPushButton *>("nextHunk")->isEnabled());
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), workingList);
        QTest::keyClick(paths, Qt::Key_Home);
        while (paths->currentItem()->text(3) != "conflict" && paths->indexOfTopLevelItem(paths->currentItem()) < 4)
            QTest::keyClick(paths, Qt::Key_Down);
        QVERIFY(!workingRead->isEnabled() && !workingCompare->isEnabled());
        QVERIFY(workingDetail->toPlainText().contains("No preview"));
        QTest::keyClick(paths, Qt::Key_Home);
        while (paths->currentItem()->text(3) != "working edits" && paths->indexOfTopLevelItem(paths->currentItem()) < 4)
            QTest::keyClick(paths, Qt::Key_Down);
        QCOMPARE(paths->currentItem()->text(3), "working edits");
        QVERIFY(workingCompare->isEnabled());
        QTest::keyClick(workingCompare, Qt::Key_Space);
        QTRY_VERIFY(modal() && modal()->objectName() == "workingDiff");
        auto *rawPatch = modal()->findChild<QPlainTextEdit *>("workingPatch");
        auto *rawStatus = modal()->findChild<QLabel *>("workingDiffState");
        QVERIFY(rawPatch && rawPatch->isReadOnly());
        QTRY_COMPARE_WITH_TIMEOUT(rawStatus->text(), QString("Hunk 1 of 2"), 7000);
        QVERIFY(rawPatch->toPlainText().contains("-first\n+changed\n"));
        compareLayouts(modal(), rawPatch, capture);
        if (QTest::currentTestFailed()) return;
        QTest::keyClick(rawPatch, Qt::Key_F3);
        QTRY_COMPARE(rawStatus->text(), QString("Hunk 2 of 2"));
        if (!capture.isEmpty())
            QVERIFY(modal()->grab().save(capture + ".working-diff.png", "PNG"));
        QTest::keyClick(rawPatch, Qt::Key_F3, Qt::ShiftModifier);
        QTRY_COMPARE(rawStatus->text(), QString("Hunk 1 of 2"));
        QTest::keyClick(rawPatch, Qt::Key_Escape);
        QTRY_COMPARE(modal(), workingList);
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), checkout);
        QTest::keyClick(staged, Qt::Key_Space);
        QTRY_VERIFY(modal() && modal()->objectName() == "projectStaged");
        auto *summary = modal()->findChild<QLabel *>("stagedStatus");
        QTRY_VERIFY_WITH_TIMEOUT(!summary->text().startsWith("Checking"), 7000);
        QVERIFY2(summary->text().contains("Unmerged paths: 3"), qPrintable(summary->text()));
        auto *changes = modal()->findChild<QTreeWidget *>("stagedRows");
        auto *objects = modal()->findChild<QPlainTextEdit *>("stagedDetails");
        QVERIFY(objects && objects->isReadOnly());
        QTest::keyClick(modal()->findChild<QCheckBox *>("hideGenerated"), Qt::Key_Space);
        QCOMPARE(modal()->findChild<QLabel *>("changeMatches")->text(), "4/5");
        QCOMPARE(changes->currentItem()->text(1), "conflict");
        QVERIFY(objects->toPlainText().contains("Stage 3 · theirs: File"));
        auto *comparison = modal();
        auto *side = comparison->findChild<QComboBox *>("stagedSide");
        auto *read = comparison->findChild<QPushButton *>("stagedRead");
        QCOMPARE(side->count(), 3);
        QTest::keyClick(side, Qt::Key_End);
        QVERIFY(side->currentText().contains("theirs"));
        QVERIFY(read->isEnabled() && !comparison->findChild<QPlainTextEdit *>("stagedText"));
        const auto clipboard = QApplication::clipboard()->text();
        QTest::keyClick(read, Qt::Key_Space);
        QTRY_VERIFY(modal() && modal()->objectName() == "stagedPreview");
        auto *body = modal()->findChild<QPlainTextEdit *>("stagedText");
        QVERIFY(body && body->isReadOnly());
        QTRY_COMPARE_WITH_TIMEOUT(body->toPlainText(), "their secret", 7000);
        auto *accessible = QAccessible::queryAccessibleInterface(body);
        QVERIFY(accessible && accessible->textInterface());
        QCOMPARE(accessible->textInterface()->text(0, body->toPlainText().size()), "their secret");
        previewMarkdown(body, "their secret");
        if (QTest::currentTestFailed()) return;
        if (!capture.isEmpty())
            QVERIFY(modal()->grab().save(capture + ".staged-preview.png", "PNG"));
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_VERIFY(modal() == comparison && !comparison->findChild<QPlainTextEdit *>("stagedText"));
        QCOMPARE(QApplication::clipboard()->text(), clipboard);
        QVERIFY(side->currentText().contains("theirs"));
        QTest::keyClick(changes, Qt::Key_Down);
        QCOMPARE(side->count(), 1);
        QVERIFY(side->currentText().contains("ours"));
        auto *view = QAccessible::queryAccessibleInterface(objects);
        QVERIFY(view && view->textInterface());
        const auto text = view->textInterface()->text(0, objects->toPlainText().size());
        QVERIFY(text.contains("Stage 1 · base: Absent") && text.contains("Stage 2 · ours: File") && text.contains("Stage 3 · theirs: Absent"));
        if (!capture.isEmpty())
            QVERIFY(modal()->grab().save(capture + ".staged.png", "PNG"));
        auto *pair = comparison->findChild<QComboBox *>("stagedPair");
        auto *compare = comparison->findChild<QPushButton *>("stagedCompare");
        QCOMPARE(pair->count(), 2);
        QTest::keyClick(changes, Qt::Key_Down);
        QCOMPARE(changes->currentItem()->text(1), "versions");
        QCOMPARE(pair->count(), 3);
        QVERIFY(pair->currentText().contains("Ours") && pair->currentText().contains("Theirs"));
        QVERIFY(compare->isEnabled() && !comparison->findChild<QPlainTextEdit *>("stagedPatch"));
        QTest::keyClick(compare, Qt::Key_Space);
        QTRY_VERIFY(modal() && modal()->objectName() == "stagedDiff");
        auto *diff = modal();
        auto *position = diff->findChild<QLabel *>("stagedDiffState");
        auto *patch = diff->findChild<QPlainTextEdit *>("stagedPatch");
        auto *next = diff->findChild<QPushButton *>("nextHunk");
        auto *previous = diff->findChild<QPushButton *>("previousHunk");
        QTRY_VERIFY_WITH_TIMEOUT(!position->text().startsWith("Checking"), 7000);
        QCOMPARE(position->text(), "Hunk 1 of 2");
        QVERIFY(patch->isReadOnly() && next->isEnabled() && !previous->isEnabled());
        QVERIFY(patch->toPlainText().contains("-first\n+changed"));
        QVERIFY(patch->toPlainText().contains("+@@ -not-a-hunk⟨U+001B⟩"));
        compareLayouts(diff, patch, capture);
        if (QTest::currentTestFailed()) return;
        const auto start = patch->textCursor().position();
        QTest::keyClick(patch, Qt::Key_F3);
        QTRY_COMPARE(position->text(), "Hunk 2 of 2");
        QVERIFY(patch->textCursor().position() > start && previous->isEnabled() && !next->isEnabled());
        if (!capture.isEmpty())
            QVERIFY(diff->grab().save(capture + ".staged-diff.png", "PNG"));
        QTest::keyClick(patch, Qt::Key_F3, Qt::ShiftModifier);
        QTRY_COMPARE(patch->textCursor().position(), start);
        spacing = diff->findChild<QCheckBox *>("diffIgnoreSpacing");
        QTest::keyClick(patch, Qt::Key_Period, Qt::ControlModifier);
        QVERIFY(patch->toPlainText().contains("[folded]"));
        QTest::keyClick(spacing, Qt::Key_Space);
        QTRY_VERIFY(spacing->isChecked() && spacing->isEnabled() && position->text() == "Hunk 1 of 2");
        QVERIFY(patch->toPlainText().contains("+@@ -not-a-hunk⟨U+001B⟩") && patch->toPlainText().contains("-first"));
        QTest::keyClick(spacing, Qt::Key_Space);
        QTRY_VERIFY(position->text().contains("1 folded") && !patch->toPlainText().contains("-first"));
        QTest::keyClick(diff, Qt::Key_Escape);
        QTRY_VERIFY(modal() == comparison && !comparison->findChild<QPlainTextEdit *>("stagedPatch"));
        QCOMPARE(QApplication::clipboard()->text(), clipboard);
        QCOMPARE(changes->currentItem()->text(1), "versions");
        QTest::keyClick(changes, Qt::Key_Up);
        QProcess git;
        git.setWorkingDirectory(panes[3]);
        git.start("/usr/bin/git", {"update-index", "--force-remove", "--", "conflict"});
        QVERIFY(git.waitForFinished(3000));
        QCOMPARE(git.exitCode(), 0);
        QTest::keyClick(read, Qt::Key_Space);
        QTRY_VERIFY(modal() && modal()->objectName() == "stagedPreview");
        auto *result = modal()->findChild<QLabel *>("stagedPreviewState");
        QTRY_VERIFY_WITH_TIMEOUT(result->text().contains("index changed"), 7000);
        QVERIFY(modal()->findChild<QPlainTextEdit *>("stagedText")->toPlainText().isEmpty());
        QVERIFY(!modal()->findChild<QComboBox *>("previewFormat")->isVisible() && !modal()->findChild<QTextEdit *>("privateMarkdown"));
        QVERIFY(!modal()->findChild<QPushButton *>("previewFind")->isEnabled());
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), comparison);
        QTest::keyClick(modal(), Qt::Key_Escape);
        QTRY_COMPARE(modal(), checkout);
        QTest::keyClick(checkout, Qt::Key_Escape);
        QTRY_COMPARE(modal(), dialog);
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(!modal());
        QVERIFY(origin->isVisible() && origin->toPlainText().contains("private draft"));
    }

    void projectAdoption()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *projects = desk->findChild<QPushButton *>("projects");
        QVERIFY(projects);
        QTRY_VERIFY(projects->isEnabled());
        auto *origin = desk->findChild<QWidget *>(panes.last())->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled));
        origin->setFocus();
        QTest::keyClicks(origin, "private draft");
        QTRY_VERIFY(origin->toPlainText().contains("private draft"));
        QTest::mouseClick(projects, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        QCOMPARE(dialog->objectName(), "projectsDialog");
        auto *add = dialog->findChild<QPushButton *>("projectAdd");
        auto *path = dialog->findChild<QLineEdit *>("projectPath");
        auto *review = dialog->findChild<QPushButton *>("projectReview");
        auto *preview = dialog->findChild<QPlainTextEdit *>("projectPreview");
        auto *save = dialog->findChild<QPushButton *>("projectSave");
        auto *list = dialog->findChild<QTreeWidget *>("projectList");
        auto *launch = dialog->findChild<QPushButton *>("projectOpen");
        auto *inspect = dialog->findChild<QPushButton *>("projectCheckout");
        QVERIFY(add && path && review && preview && save && list && launch && inspect);
        QTRY_VERIFY(add->isEnabled());
        QVERIFY(!inspect->isEnabled());
        QTest::mouseClick(add, Qt::LeftButton);
        path->setText("alias");
        QTest::mouseClick(review, Qt::LeftButton);
        QTRY_VERIFY(save->isEnabled());
        QVERIFY(preview->toPlainText().contains("/alias"));
        QVERIFY(preview->toPlainText().contains("/Tree A/work"));
        path->setText("Tree B/work");
        QVERIFY(!save->isEnabled() && preview->toPlainText().isEmpty());
        QTest::mouseClick(review, Qt::LeftButton);
        QTRY_VERIFY(save->isEnabled());
        QVERIFY(preview->toPlainText().contains("/Tree B/work"));
        QTest::mouseClick(save, Qt::LeftButton);
        QTRY_COMPARE(list->topLevelItemCount(), 1);
        QTRY_VERIFY(launch->isEnabled());
        QCOMPARE(list->currentItem()->text(2), "available");
        QVERIFY(inspect->isEnabled());
        QTest::keyClick(inspect, Qt::Key_Space);
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "projectCheckoutDialog");
        auto *folder = QApplication::activeModalWidget();
        QTRY_VERIFY(folder->findChild<QLabel *>("checkoutState")->text().contains("Folder only"));
        QVERIFY(!folder->findChild<QPushButton *>("checkoutStaged")->isEnabled());
        QVERIFY(!folder->findChild<QPushButton *>("checkoutWorking")->isEnabled());
        QTest::keyClick(folder, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
        QTest::mouseClick(add, Qt::LeftButton);
        path->setText("alias");
        QTest::mouseClick(review, Qt::LeftButton);
        QTRY_VERIFY(save->isEnabled());
        QTest::mouseClick(save, Qt::LeftButton);
        QTRY_COMPARE(list->topLevelItemCount(), 2);
        QTRY_VERIFY(launch->isEnabled());
        QVERIFY(list->currentItem()->text(1).endsWith("/Tree A/work"));
        QCOMPARE(list->topLevelItem(0)->text(0), list->topLevelItem(1)->text(0));
        QVERIFY(list->topLevelItem(0)->text(3) != list->topLevelItem(1)->text(3));
        QVERIFY(origin->isVisible());
        QProcess client;
        client.start(QCoreApplication::applicationDirPath() + "/gentrix", {"list"});
        QVERIFY(client.waitForFinished(3000));
        QCOMPARE(QJsonDocument::fromJson(client.readAllStandardOutput()).array().size(), 1);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".projects.png", "PNG"));
        const auto selected = list->currentItem()->text(3);
        QTest::keyClick(inspect, Qt::Key_Space);
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "projectCheckoutDialog");
        auto *checkout = QApplication::activeModalWidget();
        auto *state = checkout->findChild<QLabel *>("checkoutState");
        QTRY_VERIFY_WITH_TIMEOUT(!state->text().startsWith("Checking"), 7000);
        QVERIFY2(state->text().contains("Main worktree"), qPrintable(state->text()));
        auto *evidence = checkout->findChild<QPlainTextEdit *>("checkoutEvidence");
        QVERIFY(evidence && evidence->isReadOnly());
        auto *accessible = QAccessible::queryAccessibleInterface(evidence);
        QVERIFY(accessible && accessible->textInterface());
        const auto contents = accessible->textInterface()->text(0, evidence->toPlainText().size());
        QVERIFY(contents.contains(selected) && contents.contains("Tree A/work/.git"));
        QVERIFY(contents.contains("refs/heads/review/local") && contents.contains("Unborn branch"));
        if (!capture.isEmpty())
            QVERIFY(checkout->grab().save(capture + ".checkout.png", "PNG"));
        auto *staged = checkout->findChild<QPushButton *>("checkoutStaged");
        QVERIFY(staged->isEnabled());
        QTest::keyClick(staged, Qt::Key_Space);
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "projectStaged");
        auto *index = QApplication::activeModalWidget();
        QTRY_VERIFY(index->findChild<QLabel *>("stagedStatus")->text().contains("No staged changes or conflicts observed"));
        QCOMPARE(index->findChild<QTreeWidget *>("stagedRows")->topLevelItemCount(), 0);
        QVERIFY(!index->findChild<QPushButton *>("stagedRead")->isEnabled());
        QTest::keyClick(index, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), checkout);
        QTest::keyClick(checkout, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
        QCOMPARE(list->currentItem()->text(3), selected);
        QVERIFY(origin->toPlainText().contains("private draft"));
        QTest::mouseClick(launch, Qt::LeftButton);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(!origin->isVisible());
        auto *shell = qobject_cast<QPlainTextEdit *>(QApplication::focusWidget());
        QVERIFY(shell && shell != origin);
        QTRY_VERIFY(shell->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(shell, "pwd -P > here");
        QTest::keyClick(shell, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("Tree A/work/here"));
    }

    void spaceLauncher()
    {
        const bool cold = panes.size() == 1;
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        desk->resize(cold ? 780 : 1160, 640);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *rail = desk->findChild<QListWidget *>("spaceList");
        auto *pages = desk->findChild<QStackedWidget *>();
        if (!cold) {
            QTRY_COMPARE(rail->count(), 2);
            QTRY_VERIFY(pages->currentWidget());
            auto *origin = pages->currentWidget()->findChild<QPlainTextEdit *>();
            QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled));
            origin->setFocus();
            QTest::keyClicks(origin, "echo $$ before");
            QTRY_VERIFY(origin->toPlainText().contains("$$ before"));
            QTest::mouseClick(rail->viewport(), Qt::LeftButton, {}, rail->visualItemRect(rail->item(1)).center());
        }
        QTRY_VERIFY(desk->findChild<QWidget *>("spaceLauncher"));
        auto *launcher = desk->findChild<QScrollArea *>("spaceLauncher");
        QTRY_VERIFY(launcher->isVisible());
        QTRY_VERIFY(!launcher->horizontalScrollBar()->isVisible() && !launcher->verticalScrollBar()->isVisible());
        QCOMPARE(pages->count(), 0);
        auto *shell = launcher->findChild<QPushButton *>("launcherShell");
        auto *folder = launcher->findChild<QPushButton *>("launcherFolder");
        auto *projects = launcher->findChild<QPushButton *>("launcherProjects");
        auto *look = launcher->findChild<QPushButton *>("launcherSearch");
        QVERIFY(shell && folder && projects && look && look->isVisible());
        QVERIFY(!shell->hasFocus() && !launcher->findChild<QPushButton *>("launcherParked")->isVisible());
        auto *title = launcher->findChild<QLabel *>("launcherTitle");
        QVERIFY(title && title->text().contains(cold ? "Home" : "Fresh"));
        if (cold) {
            auto *notice = desk->findChild<QLabel *>("workspaceNotice");
            QVERIFY(notice->isVisible() && notice->text().contains("Nothing started"));
            QVERIFY(!shell->isVisible() && !folder->isVisible() && !projects->isVisible());
            auto *header = desk->findChild<QPushButton *>("newTab");
            auto *repair = launcher->findChild<QPushButton *>("launcherSettings");
            QVERIFY(!header->isEnabled() && repair->isVisible());
            if (!capture.isEmpty())
                QVERIFY(desk->grab().save(capture + ".launcher-blocked.png", "PNG"));
            QTest::keyClick(repair, Qt::Key_Space);
            QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "profileDialog");
            QTest::keyClick(QApplication::activeModalWidget(), Qt::Key_Escape);
            QTRY_VERIFY(!QApplication::activeModalWidget());
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            auto publish = [](const QByteArray &text) {
                QSaveFile profile(".config/gentrix/gentrix.toml");
                QVERIFY(profile.open(QIODevice::WriteOnly));
                QCOMPARE(profile.write(text), text.size());
                QVERIFY(profile.commit());
            };
            publish("schema=1\n[workspace]\nauto_start=true\n");
            QTRY_VERIFY(shell->isVisible() && shell->isEnabled() && header->isEnabled() && !repair->isVisible());
            publish("schema=2\n");
            QTRY_VERIFY(!shell->isVisible() && !folder->isVisible() && !projects->isVisible());
            publish("schema=1\n[workspace]\nstartup='Browser'\n");
            QTRY_VERIFY(shell->isVisible() && shell->isEnabled());
            QCOMPARE(pages->count(), 0);
            shell->setFocus();
            QTest::keyClick(shell, Qt::Key_Space);
        } else {
            QVERIFY(shell->isVisible() && folder->isVisible() && projects->isVisible());
            if (!capture.isEmpty())
                QVERIFY(desk->grab().save(capture + ".launcher.png", "PNG"));
            for (auto *action : {look, projects, folder}) {
                action->setFocus();
                QTest::keyClick(action, Qt::Key_Space);
                QTRY_VERIFY(QApplication::activeModalWidget());
                auto *dialog = QApplication::activeModalWidget();
                if (action == look) {
                    QVERIFY(dialog->findChild<QLineEdit *>("searchQuery"));
                } else if (action == projects) {
                    QVERIFY(dialog->findChild<QLabel *>("projectsSpace")->text().contains(panes[1]));
                } else {
                    QVERIFY(!dialog->findChild<QRadioButton *>("folderCurrent")->isEnabled());
                    auto *path = dialog->findChild<QLineEdit *>("newFolderPath");
                    QTRY_VERIFY(path->hasFocus());
                    path->setText(panes[2]);
                    QTest::keyClick(path, Qt::Key_Return);
                    auto *create = dialog->findChild<QPushButton *>("newFolderCreate");
                    QTRY_VERIFY(create->isEnabled());
                    QTest::keyClick(create, Qt::Key_Space);
                    break;
                }
                QTest::keyClick(dialog, Qt::Key_Escape);
                QTRY_VERIFY(!QApplication::activeModalWidget());
                desk->activateWindow();
                QVERIFY(QTest::qWaitForWindowActive(desk.get()));
                QCOMPARE(pages->count(), 0);
            }
        }
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_COMPARE(pages->count(), 1);
        QVERIFY(!launcher->isVisible());
        auto *terminal = pages->currentWidget()->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(terminal && terminal->hasFocus() && terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(terminal->toPlainText().contains("gx-ready>"));
        QTest::keyClicks(terminal, "pwd -P > here");
        QTest::keyClick(terminal, Qt::Key_Return);
        QTRY_VERIFY(terminal->toPlainText().count("gx-ready>") >= 2);
        if (!cold) {
            QTest::mouseClick(rail->viewport(), Qt::LeftButton, {}, rail->visualItemRect(rail->item(0)).center());
            QTRY_COMPARE(rail->currentRow(), 0);
            auto *origin = pages->currentWidget()->findChild<QPlainTextEdit *>();
            QTRY_VERIFY(origin->hasFocus());
            QTest::keyClicks(origin, "after > kept");
            QTest::keyClick(origin, Qt::Key_Return);
            QTRY_VERIFY(QFile::exists("kept"));
        }
    }

    void spaceStartup()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *create = desk->findChild<QPushButton *>("newSpace");
        auto *rail = desk->findChild<QListWidget *>("spaceList");
        QTRY_VERIFY(create->isEnabled());
        auto writePolicy = [](const QByteArray &environment) {
            QFile file(".config/gentrix/gentrix.toml");
            QVERIFY(file.open(QIODevice::WriteOnly | QIODevice::Truncate));
            const auto data = "schema=1\n[workspace]\nauto_start=true\nenvironment=\"" + environment + "\"\n";
            QCOMPARE(file.write(data), data.size());
        };
        auto open = [create](const QString &name, const QString &summary) {
            QTest::mouseClick(create, Qt::LeftButton);
            QTRY_VERIFY(QApplication::activeModalWidget());
            auto *dialog = QApplication::activeModalWidget();
            QTest::keyClicks(dialog->findChild<QLineEdit *>("spaceName"), name);
            QTRY_VERIFY(dialog->findChild<QPushButton *>("newSpaceConfirm")->isEnabled());
            QVERIFY(dialog->findChild<QLabel *>("spaceStartup")->text().contains(summary));
        };
        open("Not created", "Plain shell on Host");
        auto *dialog = QApplication::activeModalWidget();
        writePolicy("Bay");
        QTest::mouseClick(dialog->findChild<QPushButton *>("newSpaceConfirm"), Qt::LeftButton);
        QTRY_VERIFY(dialog->findChild<QLabel *>("newSpaceStatus")->text().contains("settings changed"));
        QTest::keyClick(dialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QCOMPARE(rail->count(), 1);
        writePolicy("Host");
        open("Build", "Program: /bin/sh");
        dialog = QApplication::activeModalWidget();
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".startup.png", "PNG"));
        QTest::mouseClick(dialog->findChild<QPushButton *>("newSpaceConfirm"), Qt::LeftButton);
        QTRY_COMPARE(rail->currentRow(), 1);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *stack = desk->findChild<QStackedWidget *>();
        QTRY_VERIFY(stack->currentWidget());
        auto *shell = stack->currentWidget()->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(shell && shell->hasFocus() && shell->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(shell->toPlainText().contains("gx-ready>"));
        QTest::keyClicks(shell, "echo $$ pre");
        QTRY_VERIFY(shell->toPlainText().contains("$$ pre"));
        writePolicy("Bay");
        open("Isolated", "Bay unavailable");
        QTest::mouseClick(QApplication::activeModalWidget()->findChild<QPushButton *>("newSpaceConfirm"), Qt::LeftButton);
        QTRY_COMPARE(rail->currentRow(), 2);
        QVERIFY(rail->currentItem()->text().contains("Empty"));
        writePolicy("Host");
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        for (int row : {0, 2, 1})
            QTest::mouseClick(rail->viewport(), Qt::LeftButton, {}, rail->visualItemRect(rail->item(row)).center());
        QTRY_VERIFY(shell->hasFocus());
        QTest::keyClicks(shell, "served > new-space");
        QTest::keyClick(shell, Qt::Key_Return);
        QTRY_VERIFY(shell->toPlainText().count("gx-ready>") >= 2);
    }

    void dragTabToSpace()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1340, 780);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *rail = desk->findChild<QListWidget *>("spaceList");
        auto *drop = rail->findChild<QLabel *>("spaceDrop");
        QVERIFY(drop && !drop->isVisible());
        QTRY_COMPARE(rail->count(), 3);
        auto *strip = desk->findChild<QWidget *>("tabs");
        const auto buttons = strip->findChildren<QPushButton *>();
        QCOMPARE(buttons.size(), 2);
        auto *tab = tabId(buttons[0]) == panes[0] ? buttons[0] : buttons[1];
        auto *other = tab == buttons[0] ? buttons[1] : buttons[0];
        QCOMPARE(tabId(tab), panes[0]);
        auto *pane = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        other->click();
        QTRY_VERIFY(!pane->isVisible() && other->isChecked());
        auto point = [tab, rail](int row) {
            return tab->mapFromGlobal(rail->viewport()->mapToGlobal(rail->visualItemRect(rail->item(row)).center()));
        };
        auto start = [tab] { QTest::mousePress(tab, Qt::LeftButton); };
        auto hover = [tab, point](int row) { QTest::mouseMove(tab, point(row)); };
        auto release = [tab, point](int row) { QTest::mouseRelease(tab, Qt::LeftButton, {}, point(row)); };
        start();
        hover(0);
        QVERIFY(!drop->isVisible());
        hover(1);
        QVERIFY(drop->isVisible() && drop->text().startsWith("Hold here"));
        release(1);
        QVERIFY(!drop->isVisible() && !QApplication::activeModalWidget());
        start();
        hover(2);
        QTRY_VERIFY(drop->text().startsWith("Release to review"));
        hover(1);
        QVERIFY(drop->text().startsWith("Hold here"));
        QTest::keyClick(tab, Qt::Key_Escape);
        release(1);
        QVERIFY(!drop->isVisible() && !QApplication::activeModalWidget());
        start();
        hover(1);
        QTRY_VERIFY(drop->isVisible() && drop->text().startsWith("Release to review"));
        release(2);
        QVERIFY(!drop->isVisible() && !QApplication::activeModalWidget());
        start();
        hover(2);
        QEvent cancel(QEvent::UngrabMouse);
        QApplication::sendEvent(tab, &cancel);
        release(2);
        QVERIFY(!drop->isVisible() && !QApplication::activeModalWidget());
        start();
        hover(2);
        QTRY_VERIFY(drop->isVisible() && drop->text().startsWith("Release to review"));
        QCOMPARE(drop->geometry(), rail->visualItemRect(rail->item(2)));
        QVERIFY(other->isChecked() && !pane->isVisible());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".transfer.png", "PNG"));
        release(2);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        QCOMPARE(dialog->findChild<QComboBox *>("moveDestination")->currentData().toString(),
                 rail->item(2)->data(Qt::UserRole).toString());
        auto *confirm = dialog->findChild<QPushButton *>("moveConfirm");
        QTRY_VERIFY(confirm->isEnabled());
        const auto text = dialog->findChild<QPlainTextEdit *>("moveReview")->toPlainText();
        QVERIFY(text.contains("To: Studio") && text.contains(panes[0]) && text.contains(panes[1]));
        QVERIFY(!text.contains(tabId(other)));
        QVERIFY(dialog->findChild<QLabel *>("moveStatus")->text().contains("Other tabs stay"));
        QVERIFY(other->isChecked() && !pane->isVisible());
        QTest::mouseClick(confirm, Qt::LeftButton);
        QTRY_COMPARE(rail->currentRow(), 2);
        QTRY_VERIFY(pane->isVisible());
        QVERIFY(rail->item(0)->text().contains("· 1"));
        QVERIFY(rail->item(1)->text().contains("Empty"));
        QCOMPARE(desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>(), pane);
    }

    void moveSelectedTabs()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1560, 780);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *rail = desk->findChild<QListWidget *>("spaceList");
        auto *row = desk->findChild<QWidget *>("tabs")->layout();
        QTRY_COMPARE(rail->count(), 2);
        QTRY_COMPARE(row->count(), 3);
        const auto tab = [row](int index) { return static_cast<QPushButton *>(row->itemAt(index)->widget()); };
        auto *first = tab(0);
        auto *last = tab(2);
        const auto original = tabId(first), pinned = tabId(last);
        const auto untouched = tabId(tab(1));
        last->findChild<QAction *>("pinTab")->trigger();
        QCOMPARE(tab(0), last);
        first->click();
        auto *right = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(right->isVisible() && right->testAttribute(Qt::WA_InputMethodEnabled));
        right->setFocus();
        QTest::keyClicks(right, "echo $$ move-");
        QTRY_VERIFY(right->toPlainText().contains("$$ move-"));
        QTest::keyClick(right, Qt::Key_F6);
        QTRY_VERIFY(first->hasFocus());
        QTest::keyClick(first, Qt::Key_M, Qt::ShiftModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *list = dialog->findChild<QListWidget *>("tabSelection");
        QVERIFY(list && list->count() == 3);
        QCOMPARE(list->currentRow(), 1);
        QCOMPARE(list->item(0)->data(Qt::UserRole).toString(), pinned);
        QCOMPARE(list->item(1)->data(Qt::UserRole).toString(), original);
        QTest::keyClick(list, Qt::Key_Home);
        QTest::keyClick(list, Qt::Key_End, Qt::ShiftModifier);
        QCOMPARE(list->selectedItems().size(), 3);
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        QVERIFY(first->isChecked() && right->isVisible());

        // Anchor a noncurrent tab; Ctrl-click skips the middle row.
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        last->setFocus();
        QTest::keyClick(last, Qt::Key_M, Qt::ShiftModifier);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        list = dialog->findChild<QListWidget *>("tabSelection");
        QCOMPARE(list->currentRow(), 0);
        auto *review = dialog->findChild<QPushButton *>("reviewSelectedMove");
        const auto toggle = [list](int index) {
            QTest::mouseClick(list->viewport(), Qt::LeftButton, Qt::ControlModifier,
                              list->visualItemRect(list->item(index)).center());
        };
        toggle(0);
        QVERIFY(!review->isEnabled());
        toggle(0);
        toggle(2);
        QCOMPARE(list->selectedItems().size(), 2);
        QTest::mouseClick(review, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        auto *confirm = dialog->findChild<QPushButton *>("moveConfirm");
        QTRY_VERIFY(confirm && confirm->isEnabled());
        auto text = dialog->findChild<QPlainTextEdit *>("moveReview")->toPlainText();
        QVERIFY(text.contains(pinned) && text.contains(untouched) && !text.contains(original));
        QVERIFY(!text.contains(panes[1]));
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        QCOMPARE(rail->currentRow(), 0);
        QCOMPARE(row->count(), 3);
        QVERIFY(right->isVisible() && first->isChecked());

        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        first->findChild<QAction *>("selectTabs")->trigger();
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        list = dialog->findChild<QListWidget *>("tabSelection");
        QTest::keyClick(list, Qt::Key_Up, Qt::ShiftModifier);
        QCOMPARE(list->selectedItems().size(), 2);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".select-tabs.png", "PNG"));
        QTest::mouseClick(dialog->findChild<QPushButton *>("reviewSelectedMove"), Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        confirm = dialog->findChild<QPushButton *>("moveConfirm");
        QTRY_VERIFY(confirm && confirm->isEnabled());
        text = dialog->findChild<QPlainTextEdit *>("moveReview")->toPlainText();
        QVERIFY(text.contains("To: Studio") && text.contains(pinned) && text.contains(original));
        QVERIFY(text.indexOf(pinned) < text.indexOf(original) && !text.contains(untouched));
        QVERIFY(text.contains(panes[0]) && text.contains(panes[1]) && text.contains(panes[2]));
        QVERIFY(dialog->findChild<QLabel *>("moveStatus")->text().contains("Other tabs stay"));
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".move-tabs.png", "PNG"));
        QTest::mouseClick(confirm, Qt::LeftButton);
        QTRY_COMPARE(rail->currentRow(), 1);
        QTRY_COMPARE(row->count(), 2);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(right->isVisible() && right->hasFocus());
        QCOMPARE(tabId(tab(0)), pinned);
        QVERIFY(tab(0)->accessibleDescription().contains("Pinned"));
        QCOMPARE(tabId(tab(1)), original);
        QVERIFY(tab(1)->isChecked());
        QTest::keyClicks(right, "preserved > receipt");
        QTest::keyClick(right, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("receipt"));

        QProcess events;
        events.start(QCoreApplication::applicationDirPath() + "/gentrix", {"events", "--after", panes[3]});
        QVERIFY(events.waitForFinished(5000));
        QCOMPARE(events.exitCode(), 0);
        QString operation;
        for (const auto &event : QJsonDocument::fromJson(events.readAllStandardOutput()).object()["events"].toArray()) {
            const auto moved = event.toObject()["activity"].toObject()["moved"].toObject();
            if (!moved.isEmpty())
                operation = moved["operation"].toString();
        }
        QCOMPARE(operation.size(), 32);
        QTest::mouseClick(desk->findChild<QPushButton *>("operations"), Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        auto *id = dialog->findChild<QLineEdit *>("operationId");
        QTRY_VERIFY(id && id->isEnabled());
        QTest::keyClicks(id, operation);
        auto *lookup = dialog->findChild<QPushButton *>("inspectOperation");
        QTRY_VERIFY(lookup->isEnabled());
        QTest::mouseClick(lookup, Qt::LeftButton);
        auto *details = dialog->findChild<QPlainTextEdit *>("operationDetails");
        QTRY_VERIFY(details->toPlainText().contains("Move recorded for 2 tabs"));
        text = details->toPlainText();
        QVERIFY(text.contains(pinned) && text.contains(original) && !text.contains(untouched));
        QVERIFY(text.contains("Revision: 2") && text.contains("Revision: 3"));
        QVERIFY(text.contains(rail->currentItem()->data(Qt::UserRole).toString()));
        QTest::keyClick(dialog, Qt::Key_Escape);
    }

    void spaceNavigation()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1220, 680);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *rail = desk->findChild<QListWidget *>("spaceList");
        auto *create = desk->findChild<QPushButton *>("newSpace");
        auto *move = desk->findChild<QPushButton *>("moveTab");
        QVERIFY(rail && create && move);
        QTRY_VERIFY(create->isEnabled() && rail->count() == 1);
        QVERIFY(!move->isEnabled());
        auto *pane = desk->findChild<QWidget *>(panes.last())->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(pane->testAttribute(Qt::WA_InputMethodEnabled));
        pane->setFocus();
        QTest::keyClicks(pane, "echo $$ pre");
        QTRY_VERIFY(pane->toPlainText().contains("$$ pre"));
        desk->findChild<QAction *>("pinTab")->trigger();
        QVERIFY(!desk->findChild<QPushButton *>("parkTab")->isEnabled());
        auto *split = desk->findChild<QSplitter *>();
        QVERIFY(split);
        split->setSizes({570, 350});
        const auto sizes = split->sizes();
        QTest::mouseClick(create, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *name = dialog->findChild<QLineEdit *>("spaceName");
        auto *save = dialog->findChild<QPushButton *>("newSpaceConfirm");
        QVERIFY(name && save && !save->isEnabled());
        QTest::keyClicks(name, "Home");
        QTRY_VERIFY(save->isEnabled());
        QVERIFY(dialog->findChild<QLabel *>("spaceStartup")->text().contains("empty space"));
        QTest::mouseClick(save, Qt::LeftButton);
        QTRY_VERIFY(name->isEnabled());
        QCOMPARE(name->text(), "Home");
        name->selectAll();
        QTest::keyClicks(name, "Studio");
        QTest::mouseClick(save, Qt::LeftButton);
        QTRY_COMPARE(rail->count(), 2);
        QTRY_COMPARE(rail->currentRow(), 1);
        QVERIFY(rail->currentItem()->text().contains("Empty"));
        QVERIFY(!move->isEnabled() && !pane->isVisible());
        QVERIFY(!rail->item(0)->icon().isNull() && rail->item(1)->icon().isNull());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto choose = [rail](int index) {
            QTest::mouseClick(rail->viewport(), Qt::LeftButton, Qt::NoModifier,
                              rail->visualItemRect(rail->item(index)).center());
        };
        choose(0);
        QTRY_VERIFY(pane->hasFocus());
        QVERIFY(move->isEnabled());
        QTest::mouseClick(move, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        auto *approve = dialog->findChild<QPushButton *>("moveConfirm");
        QVERIFY(approve);
        QTRY_VERIFY(approve->isEnabled());
        auto *review = dialog->findChild<QPlainTextEdit *>("moveReview");
        QVERIFY(review && review->toPlainText().contains("To: Studio"));
        for (const auto &id : panes)
            QVERIFY(review->toPlainText().contains(id));
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        QCOMPARE(rail->currentRow(), 0);
        QVERIFY(pane->isVisible());
        QTest::mouseClick(move, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        dialog = QApplication::activeModalWidget();
        approve = dialog->findChild<QPushButton *>("moveConfirm");
        QTRY_VERIFY(approve->isEnabled());
        QProcess external;
        external.start(QCoreApplication::applicationDirPath() + "/gentrix", {"space-new", "Other"});
        QVERIFY(external.waitForFinished(3000));
        QCOMPARE(external.exitCode(), 0);
        QTest::mouseClick(approve, Qt::LeftButton);
        QTRY_VERIFY(dialog->findChild<QLabel *>("moveStatus")->text().contains("Move refused"));
        QVERIFY(!approve->isEnabled());
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_COMPARE(rail->count(), 3);
        QCOMPARE(rail->currentRow(), 0);
        QVERIFY(pane->isVisible());
        QTest::mouseClick(move, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        approve = QApplication::activeModalWidget()->findChild<QPushButton *>("moveConfirm");
        QTRY_VERIFY(approve->isEnabled());
        QTest::mouseClick(approve, Qt::LeftButton);
        QTRY_COMPARE(rail->currentRow(), 1);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(pane->hasFocus());
        QVERIFY(rail->item(0)->text().contains("Empty"));
        QCOMPARE(desk->findChild<QSplitter *>(), split);
        QCOMPARE(split->sizes(), sizes);
        choose(0);
        QVERIFY(!pane->isVisible());
        choose(1);
        QTRY_VERIFY(pane->hasFocus());
        QVERIFY(pane->testAttribute(Qt::WA_InputMethodEnabled));
        QCOMPARE(split->sizes(), sizes);
        auto *returned = desk->findChild<QWidget *>("tabs")->layout()->itemAt(0)->widget();
        QVERIFY(returned->accessibleDescription().contains("Pinned"));
        QVERIFY(!desk->findChild<QPushButton *>("parkTab")->isEnabled());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".spaces.png", "PNG"));
        QTest::keyClicks(pane, "served >> receipt");
        QTest::keyClick(pane, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("receipt"));
        for (auto *button : desk->findChildren<QPushButton *>())
            if (button->accessibleName() == "New tab")
                QTest::mouseClick(button, Qt::LeftButton);
        QTRY_VERIFY(rail->item(1)->text().contains("· 2"));
        QTRY_VERIFY(!pane->isVisible());
    }

    void liveMembership()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        const auto original = panes.last();
        QTRY_VERIFY(desk->findChild<QWidget *>(original));
        auto *left = desk->findChild<QWidget *>(original)->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(left->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(left->hasFocus());
        QTest::keyClicks(left, "draft ");
        QInputMethodEvent compose("にほん", {});
        QApplication::sendEvent(left, &compose);
        QProcess client;
        client.setProgram(QCoreApplication::applicationDirPath() + "/gentrix");
        client.setArguments({"split", original, "right", "1", "--", "/bin/cat"});
        client.start();
        QVERIFY(client.waitForFinished(3000));
        QCOMPARE(client.exitCode(), 0);
        const auto split = QString::fromUtf8(client.readAllStandardOutput().trimmed());
        // The incoming branch must not reparent the active IME target.
        QTest::qWait(150);
        QVERIFY(!desk->findChild<QWidget *>(split));
        QVERIFY(left->hasFocus());
        QInputMethodEvent commit;
        commit.setCommitString("日本");
        QApplication::sendEvent(left, &commit);
        QTRY_VERIFY(desk->findChild<QWidget *>(split));
        QTRY_VERIFY(left->toPlainText().contains("draft 日本"));
        QVERIFY(left->hasFocus());
        auto *right = desk->findChild<QWidget *>(split)->findChild<QPlainTextEdit *>();
        auto *request = right->parentWidget()->findChild<QPushButton *>("resumeInput");
        // In compact layout the imported sibling can start behind the
        // composing pane. It must open idle even before both panes fit.
        QTRY_VERIFY(!request->isHidden());
        QVERIFY(!right->testAttribute(Qt::WA_InputMethodEnabled));
        desk->resize(1560, 790);
        QTRY_VERIFY(request->isVisible());
        QVERIFY(left->hasFocus() && !right->testAttribute(Qt::WA_InputMethodEnabled));
        client.setArguments({"send", split});
        client.start();
        client.write("external");
        client.closeWriteChannel();
        QVERIFY(client.waitForFinished(3000));
        QCOMPARE(client.exitCode(), 0);
        QTRY_VERIFY(right->toPlainText().contains("external"));

        client.setArguments({"open", "--", "/bin/cat"});
        client.start();
        QVERIFY(client.waitForFinished(3000));
        QCOMPARE(client.exitCode(), 0);
        const auto added = QString::fromUtf8(client.readAllStandardOutput().trimmed());
        QTRY_VERIFY(desk->findChild<QWidget *>(added));
        QVERIFY(!desk->findChild<QWidget *>(added)->isVisible());
        QVERIFY(left->hasFocus());
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".events.png", "PNG"));
        QTest::mouseClick(request, Qt::LeftButton);
        QTRY_VERIFY(right->testAttribute(Qt::WA_InputMethodEnabled));
        QVERIFY(right->hasFocus());
        QTest::keyClicks(right, "-local");
        QTRY_VERIFY(right->toPlainText().contains("external-local"));
        QTest::keyClick(right, Qt::Key_F6);
        QTest::keyClick(desk->focusWidget(), Qt::Key_Z);
        QTRY_VERIFY(!left->isVisible() && right->hasFocus());
        QTest::keyClick(right, Qt::Key_Escape);
        QVERIFY(left->isVisible());
        QKeyEvent repeat(QEvent::KeyPress, Qt::Key_Escape, Qt::NoModifier, {}, true);
        QApplication::sendEvent(right, &repeat);
        QTest::keyClick(right, Qt::Key_Escape);
        QTest::keyClicks(right, "-after");
        QTRY_VERIFY(right->toPlainText().contains("external-local^[-after"));
        QCOMPARE(left->document()->firstBlock().text(), "draft 日本");
    }

    void allocationReminder()
    {
        const bool review = panes[0].startsWith("review");
        const bool project = panes[0].endsWith("project");
        const bool startup = panes[0].endsWith("startup");
        auto desk = makeDesk({}, review);
        desk->resize(1560, 790);
        desk->show();
        if (panes[0] == "initial") {
            // The real desktop startup client is running. Do not service its
            // completion signal before the harness terminates this window.
            puts("awaiting-reply");
            fflush(stdout);
            getchar();
            QFAIL("Expected client termination during first launch");
        }
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *show = desk->findChild<QPushButton *>("operations");
        QTRY_VERIFY(show && show->isVisible() && show->isEnabled());
        auto *anchor = desk->findChild<QWidget *>(panes[1]);
        QVERIFY(anchor);
        auto *terminal = anchor->findChild<QPlainTextEdit *>();
        QVERIFY(terminal);
        terminal->setFocus();
        auto *notice = desk->findChild<QLabel *>("launchReminders");
        QVERIFY(notice);
        if (review) {
            QTRY_VERIFY(notice->isVisible() && notice->text().contains("1 saved launch reminder"));
            QVERIFY(!notice->text().contains(panes[2]) && terminal->hasFocus());
            auto peer = makeDesk({}, true);
            peer->show();
            auto *peerNotice = peer->findChild<QLabel *>("launchReminders");
            QTRY_VERIFY(peerNotice->isVisible() && peerNotice->text() == notice->text());
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            auto *reviewButton = desk->findChild<QToolButton *>("reviewReminders");
            if (startup) {
                desk->resize(610, 640);
                auto *machine = desk->findChild<QLabel *>("compactPlace");
                QTRY_VERIFY(machine->isVisible() && machine->text().startsWith("Local · "));
                QVERIFY(notice->isVisible() && reviewButton->isVisible() && reviewButton->isEnabled());
                QCOMPARE(desk->width(), 610);
                const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
                if (!capture.isEmpty())
                    QVERIFY(desk->grab().save(capture + ".narrow-reminder.png", "PNG"));
                QTest::mouseClick(reviewButton, Qt::LeftButton);
            } else {
                QTest::mouseClick(show, Qt::LeftButton);
            }
            QTRY_VERIFY(QApplication::activeModalWidget());
            auto *dialog = QApplication::activeModalWidget();
            auto *rows = dialog->findChild<QListWidget *>("pendingOperations");
            QTRY_COMPARE(rows->count(), 1);
            auto *details = dialog->findChild<QPlainTextEdit *>("operationDetails");
            auto *dismiss = dialog->findChild<QPushButton *>("dismissReminder");
            auto *inspect = dialog->findChild<QPushButton *>("inspectOperation");
            const auto original = project ? "Project: " + panes[2] :
                                  startup ? "Original space: " + panes[2] : "Anchor: " + panes[1];
            QVERIFY(rows->item(0)->text().contains(project || startup ? "New tab reminder" : "Split reminder"));
            QVERIFY(details->toPlainText().contains(project || startup ? "New tab" : "Split below"));
            QVERIFY(details->toPlainText().contains(original));
            QVERIFY(details->toPlainText().contains(panes[2]));
            QVERIFY(!details->toPlainText().contains("private project"));
            QTest::mouseClick(inspect, Qt::LeftButton);
            QTRY_VERIFY(details->toPlainText().contains("Pane: " + panes[3]));
            QVERIFY(details->toPlainText().contains(original));
            QVERIFY(details->toPlainText().contains(panes[4]));
            const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
            if (!capture.isEmpty())
                QVERIFY(dialog->grab().save(capture + (project ? ".project-reminder.png" :
                                                       startup ? ".startup-reminder.png" : ".reminder.png"), "PNG"));
            QTest::mouseClick(dismiss, Qt::LeftButton);
            QTRY_VERIFY(QApplication::activeModalWidget() != dialog);
            QTest::keyClick(QApplication::activeModalWidget(), Qt::Key_Return);
            QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
            QCOMPARE(rows->count(), 1);
            QTest::mouseClick(dismiss, Qt::LeftButton);
            QTRY_VERIFY(QApplication::activeModalWidget() != dialog);
            QTest::mouseClick(QApplication::activeModalWidget()->findChild<QPushButton *>("dismissConfirm"), Qt::LeftButton);
            QTRY_COMPARE(rows->count(), 0);
            QVERIFY(!dismiss->isEnabled());
            QTRY_VERIFY(!notice->isVisible() && !peerNotice->isVisible());
            QVERIFY(!reviewButton->isVisible());
            QTest::keyClick(dialog, Qt::Key_Escape);
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            QTRY_VERIFY(terminal->hasFocus());
            return;
        }
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::keyClicks(terminal, "echo retained");
        QTRY_VERIFY(terminal->toPlainText().contains("echo retained"));
        if (panes[0] == "newer") {
            auto other = makeDesk({}, true);
            other->resize(610, 640);
            other->show();
            QVERIFY(QTest::qWaitForWindowActive(other.get()));
            auto *remote = other->findChild<QLabel *>("launchReminders");
            QTRY_VERIFY(other->findChild<QPushButton *>("operations")->isEnabled());
            QVERIFY(remote && !remote->isVisible());
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            QPushButton *create = nullptr;
            for (auto *button : desk->findChildren<QPushButton *>())
                if (button->accessibleName() == "New tab")
                    create = button;
            QVERIFY(create && create->isEnabled());
            QTest::mouseClick(create, Qt::LeftButton);
            terminal->setFocus();
            QTest::keyClicks(terminal, "-here >> proof");
            QTRY_VERIFY(show->isEnabled());
            QTRY_VERIFY(notice->isVisible() && notice->text().contains("1 saved launch reminder"));
            QTRY_VERIFY(remote->isVisible() && remote->text() == notice->text());
            QVERIFY(other->findChild<QToolButton *>("workspaceActions")->isVisible());
            const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
            if (!capture.isEmpty())
                QVERIFY(other->grab().save(capture + ".reminder-count.png", "PNG"));
            QVERIFY(terminal->hasFocus() && terminal->isVisible());
            QTest::keyClick(terminal, Qt::Key_Return);
            QTRY_VERIFY(QFile::exists("proof"));
            QFile book("state/gentrix-desktop/reminders");
            QVERIFY(book.open(QIODevice::ReadWrite));
            const auto bytes = book.readAll();
            QVERIFY(book.seek(0));
            QCOMPARE(book.write("torn", 4), 4);
            QVERIFY(book.flush());
            QTRY_VERIFY(remote->text().contains("unavailable") && notice->text().contains("unavailable"));
            QVERIFY(book.seek(0));
            QCOMPARE(book.write(bytes), bytes.size());
            book.close();
            QTRY_VERIFY(remote->text().contains("1 saved") && remote->text() == notice->text());
            QVERIFY(terminal->hasFocus());
            return;
        }
        const auto action = startup ? "newSpace" : project ? "projects" : "splitPane";
        QTest::mouseClick(desk->findChild<QPushButton *>(action), Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        if (startup) {
            QTest::keyClicks(dialog->findChild<QLineEdit *>("spaceName"), "Private studio");
            auto *confirm = dialog->findChild<QPushButton *>("newSpaceConfirm");
            QTRY_VERIFY(confirm->isEnabled());
            QVERIFY(dialog->findChild<QLabel *>("spaceStartup")->text().contains("Plain shell on Host"));
            QTest::mouseClick(confirm, Qt::LeftButton);
        } else if (project) {
            auto *list = dialog->findChild<QTreeWidget *>("projectList");
            QTRY_COMPARE(list->topLevelItemCount(), 1);
            list->setCurrentItem(list->topLevelItem(0));
            QCOMPARE(list->currentItem()->text(3), panes[2]);
            QTest::mouseClick(dialog->findChild<QPushButton *>("projectOpen"), Qt::LeftButton);
        } else {
            QTest::mouseClick(dialog->findChild<QToolButton *>("below"), Qt::LeftButton);
            QTest::mouseClick(dialog->findChild<QPushButton *>("splitOpen"), Qt::LeftButton);
        }
        // Stop consuming Qt events before the adjacent process can deliver
        // its reply. The driver kills this window once the guest proves exec.
        puts("awaiting-reply");
        fflush(stdout);
        getchar();
        QFAIL("Expected client termination before consuming the reply");
    }

    void newFolder()
    {
        const bool split = panes[0] == "--split-folder";
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        desk->resize(1260, 760);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
        auto *origin = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled));
        origin->setFocus();
        QTest::keyClicks(origin, "echo original-draft");
        QTRY_VERIFY(origin->toPlainText().contains("echo original-draft"));
        for (bool cancel : {true, false}) {
            if (split) {
                desk->findChild<QPushButton *>("splitPane")->click();
                QTRY_VERIFY(QApplication::activeModalWidget());
                auto *stage = QApplication::activeModalWidget();
                auto *folder = stage->findChild<QPushButton *>("splitFolder");
                QVERIFY(folder && !folder->isEnabled());
                stage->findChild<QToolButton *>("right")->click();
                stage->findChild<QSpinBox *>("splitShare")->setValue(37);
                QVERIFY(folder->isEnabled());
                QTest::keyClick(folder, Qt::Key_Space);
            } else {
                QTest::keyClick(origin, Qt::Key_P, Qt::ControlModifier | Qt::ShiftModifier);
                QTRY_VERIFY(QApplication::activeModalWidget());
                QApplication::activeModalWidget()->findChild<QPushButton *>("searchActions")->click();
                auto *query = QApplication::activeModalWidget()->findChild<QLineEdit *>("paletteQuery");
                query->setText("new tab in folder");
                QTest::keyClick(query, Qt::Key_Return);
            }
            QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "newFolder");
            auto *dialog = QApplication::activeModalWidget();
            auto *review = dialog->findChild<QPushButton *>("newFolderReview");
            auto *create = dialog->findChild<QPushButton *>("newFolderCreate");
            auto *details = dialog->findChild<QPlainTextEdit *>("newFolderDetails");
            auto *path = dialog->findChild<QLineEdit *>("newFolderPath");
            if (split) {
                QCOMPARE(dialog->windowTitle(), QString("Split pane in folder"));
                auto *destination = dialog->findChild<QLabel *>("folderDestination");
                QVERIFY(destination && destination->text().contains(panes[1]) &&
                        destination->text().contains("right") && destination->text().contains("37%"));
            }
            QVERIFY(!create->isEnabled() && review->isEnabled() && !path->isEnabled());
            if (cancel || panes[3] == "choose") {
                QTest::keyClick(dialog->findChild<QRadioButton *>("folderChoose"), Qt::Key_Space);
                QVERIFY(!create->isEnabled() && !review->isEnabled() && path->isEnabled());
                path->setText("missing");
                QTest::keyClick(path, Qt::Key_Return);
                QTRY_VERIFY(details->toPlainText().contains("Nothing started"));
                QVERIFY(!create->isEnabled());
                path->setText(panes[2]);
            }
            QTest::keyClick(review, Qt::Key_Space);
            QTRY_VERIFY(create->isEnabled());
            QVERIFY(details->isReadOnly() && details->toPlainText().contains(panes[2]));
            if (cancel) {
                path->clear();
                QVERIFY(!create->isEnabled() && !details->toPlainText().contains(panes[2]));
                QTest::keyClick(dialog, Qt::Key_Escape);
            } else {
                if (panes[3] == "inherit") {
                    QVERIFY(details->toPlainText().contains(panes[1]));
                    if (!capture.isEmpty())
                        QVERIFY(dialog->grab().save(capture + (split ? ".split-folder.png" : ".new-folder.png"), "PNG"));
                }
                create->setFocus();
                QTest::keyClick(create, Qt::Key_Space);
            }
            QTRY_VERIFY(!QApplication::activeModalWidget());
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            if (cancel) QTRY_VERIFY(origin->hasFocus());
        }
        QTRY_VERIFY(desk->focusWidget() != origin && qobject_cast<QPlainTextEdit *>(desk->focusWidget()) &&
                    desk->focusWidget()->testAttribute(Qt::WA_InputMethodEnabled));
        if (split) {
            auto *branch = desk->findChild<QSplitter *>();
            QVERIFY(branch && branch->count() == 2);
            QCOMPARE(branch->widget(0), desk->findChild<QWidget *>(panes[1]));
            auto verifyShare = [branch] {
                const auto sizes = branch->sizes();
                int minimum, maximum;
                branch->getRange(1, &minimum, &maximum);
                const int available = sizes[0] + sizes[1];
                const int desired = qRound(0.63 * available);
                QVERIFY(sizes[1] > 0 && sizes[0] > 0);
                QCOMPARE(sizes[0], qBound(minimum, desired, maximum));
            };
            verifyShare();
            // A cancelled drag must restore the preferred weights, not
            // store the temporarily constrained pixels as the next ratio.
            auto *handle = branch->handle(1);
            const auto before = branch->saveState();
            const auto original = branch->sizes();
            const auto preview = [handle] {
                QTest::mousePress(handle, Qt::LeftButton);
                QTest::mouseMove(handle, handle->rect().center() - QPoint(88, 0));
            };
            preview();
            QVERIFY(branch->sizes() != original);
            QTest::keyClick(handle, Qt::Key_Escape);
            QTest::mouseRelease(handle, Qt::LeftButton);
            QCOMPARE(branch->sizes(), original);
            QCOMPARE(branch->saveState(), before);
            preview();
            desk->resize(1840, 760);
            QTRY_VERIFY(branch->width() > 1400);
            QTest::mouseRelease(handle, Qt::LeftButton);
            QCOMPARE(branch->saveState(), before);
            QTest::keyClick(handle, Qt::Key_Escape);
            verifyShare();
            const auto sizes = branch->sizes();
            QCOMPARE(qRound(100.0 * sizes[1] / (sizes[0] + sizes[1])), 37);
        }
        QTest::keyClicks(desk->focusWidget(), "pwd > new-tab");
        QTest::keyClick(desk->focusWidget(), Qt::Key_Return);
        QTRY_VERIFY(QFile::exists(panes[2] + "/new-tab"));
        QVERIFY(origin->toPlainText().contains("echo original-draft"));
    }

    void startingFolder()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        const auto path = panes[1];
        auto desk = makeDesk({}, false, path);
        desk->resize(1280, 740);
        desk->show();
        if (panes[2] == "initial") {
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            QTRY_VERIFY(desk->findChild<QPlainTextEdit *>());
            auto *screen = desk->findChild<QPlainTextEdit *>();
            QTRY_VERIFY(screen->hasFocus() && screen->testAttribute(Qt::WA_InputMethodEnabled));
            QVERIFY(!QApplication::activeModalWidget());
            QTest::keyClicks(screen, "pwd > initial");
            QTest::keyClick(screen, Qt::Key_Return);
            QTRY_VERIFY(QFile::exists(path + "/initial"));
            return;
        }
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        QVERIFY(dialog->objectName() == "startingFolder");
        QVERIFY(dialog->findChild<QLabel *>("folderPath")->text().contains(path));
        auto *matches = dialog->findChild<QTreeWidget *>("folderMatches");
        auto *jump = dialog->findChild<QPushButton *>("viewFolderMatch");
        auto *start = dialog->findChild<QPushButton *>("openFolderShell");
        QCOMPARE(matches->topLevelItemCount(), 3);
        QVERIFY(start->isEnabled());
        for (int i = 0; i < matches->topLevelItemCount(); ++i) {
            auto *match = matches->topLevelItem(i);
            if (match->text(3) == "Parked") {
                matches->setCurrentItem(match);
                QVERIFY(!jump->isEnabled());
            }
        }
        for (int i = 0; i < matches->topLevelItemCount(); ++i)
            if (matches->topLevelItem(i)->data(0, Qt::UserRole).toString() == panes[3])
                matches->setCurrentItem(matches->topLevelItem(i));
        QVERIFY(jump->isEnabled() && dialog->findChild<QLabel *>("folderSelection")->text().contains(panes[3]));
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".starting-folder.png", "PNG"));
        if (panes[2] == "view") {
            jump->setFocus();
            QTest::keyClick(jump, Qt::Key_Space);
        } else if (panes[2] == "cancel") {
            QTest::keyClick(dialog, Qt::Key_Escape);
            QTRY_VERIFY(!QApplication::activeModalWidget());
            return;
        } else {
            start->click();
        }
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        if (panes[2] == "view") {
            QTRY_VERIFY(desk->findChild<QWidget *>(panes[3]));
            auto *screen = desk->findChild<QWidget *>(panes[3])->findChild<QPlainTextEdit *>();
            QTRY_VERIFY(screen->isVisible() && screen->hasFocus());
            QVERIFY(!screen->testAttribute(Qt::WA_InputMethodEnabled));
            QTest::keyClicks(screen, "wrong");
        } else {
            QTRY_VERIFY(qobject_cast<QPlainTextEdit *>(desk->focusWidget()) && desk->focusWidget()->testAttribute(Qt::WA_InputMethodEnabled));
            QTest::keyClicks(desk->focusWidget(), "pwd > second");
            QTest::keyClick(desk->focusWidget(), Qt::Key_Return);
            QTRY_VERIFY(QFile::exists(path + "/second"));
        }
    }

    void finishRequest()
    {
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        for (bool readOnly : {true, false}) {
            auto desk = makeDesk({}, readOnly);
            desk->resize(1410, 690);
            desk->show();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            auto *show = desk->findChild<QPushButton *>("operations");
            QTRY_VERIFY(show->isEnabled() && desk->findChild<QWidget *>(panes[1]));
            auto *origin = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
            if (!readOnly) {
                QTRY_VERIFY(origin->testAttribute(Qt::WA_InputMethodEnabled));
                origin->setFocus();
                QTest::keyClicks(origin, "echo before");
                QTRY_VERIFY(origin->toPlainText().contains("echo before"));
            }
            show->click();
            auto *dialog = QApplication::activeModalWidget();
            QVERIFY(dialog);
            auto *id = dialog->findChild<QLineEdit *>("operationId");
            auto *details = dialog->findChild<QPlainTextEdit *>("operationDetails");
            auto *inspect = dialog->findChild<QPushButton *>("inspectOperation");
            auto *finish = dialog->findChild<QPushButton *>("finishRequest");
            QTRY_VERIFY(id->text() == panes[2] && inspect->isEnabled());
            QVERIFY(!finish->isVisible());
            const bool folder = panes.size() == 4;
            const auto verify = [&](const QString &directory) {
                inspect->click();
                if (!folder || readOnly)
                    return;
                QTRY_VERIFY(QApplication::activeModalWidget() != dialog);
                auto *prompt = QApplication::activeModalWidget();
                QVERIFY(prompt && prompt->objectName() == "originalDirectory");
                auto *path = prompt->findChild<QLineEdit *>();
                QVERIFY(path);
                path->setText(directory);
                QTest::keyClick(path, Qt::Key_Return);
                QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
            };
            if (folder && !readOnly) {
                verify("/");
                QTRY_VERIFY(inspect->isEnabled() && details->toPlainText().contains("could not be verified"));
                QVERIFY(!finish->isVisible());
            }
            verify(panes.value(3));
            QTRY_VERIFY(inspect->isEnabled());
            if (readOnly) {
                QVERIFY(!finish->isVisible() && details->toPlainText().contains("No reservation found"));
                QTest::keyClick(dialog, Qt::Key_Escape);
                continue;
            }
            QVERIFY(finish->isVisible() && details->toPlainText().contains(folder ? "Starting folder not saved" : "Split right"));
            id->selectAll();
            QTest::keyClicks(id, "a");
            QVERIFY(!finish->isVisible());
            id->setText(panes[2]);
            verify(panes.value(3));
            QTRY_VERIFY(finish->isVisible());
            finish->click();
            auto *confirm = QApplication::activeModalWidget();
            QVERIFY(confirm && confirm->objectName() == "finishReview");
            QTest::keyClick(confirm, Qt::Key_Return);
            QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
            QVERIFY(finish->isVisible());
            finish->click();
            confirm = QApplication::activeModalWidget();
            QVERIFY(confirm && confirm->objectName() == "finishReview");
            QVERIFY(QTest::qWaitForWindowExposed(confirm));
            if (!capture.isEmpty())
                QVERIFY(confirm->grab().save(capture + ".finish.png", "PNG"));
            QTest::mouseClick(confirm->findChild<QPushButton *>("finishConfirm"), Qt::LeftButton);
            QTRY_VERIFY(details->toPlainText().contains("Launch recorded"));
            QVERIFY(!finish->isVisible());
            inspect->click();
            QTRY_VERIFY(inspect->isEnabled() && details->toPlainText().contains("Launch recorded"));
            QVERIFY(!finish->isVisible());
            QTest::keyClick(dialog, Qt::Key_Escape);
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            QTRY_VERIFY(origin->hasFocus());
            QTest::keyClicks(origin, "-after > proof");
            QTest::keyClick(origin, Qt::Key_Return);
            QTRY_VERIFY(QFile::exists("proof"));
            QTRY_COMPARE(desk->findChildren<QPlainTextEdit *>().size(), 2);
            QVERIFY(origin->hasFocus());
        }
    }

    void inspectOperations()
    {
        const bool cold = panes[0] == "cold", offline = panes[0] == "offline";
        auto desk = makeDesk({}, false);
        desk->resize(1560, 790);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *show = desk->findChild<QPushButton *>("operations");
        QTRY_VERIFY(show && show->isEnabled() && show->isVisible());
        QPlainTextEdit *terminal = nullptr;
        if (!cold) {
            QTRY_VERIFY(desk->findChild<QWidget *>(panes[1]));
            terminal = desk->findChild<QWidget *>(panes[1])->findChild<QPlainTextEdit *>();
            QTRY_VERIFY(terminal && terminal->testAttribute(Qt::WA_InputMethodEnabled));
            terminal->setFocus();
            QTest::keyClicks(terminal, "echo before");
            QTRY_VERIFY(terminal->toPlainText().contains("echo before"));
        }
        QTest::mouseClick(show, Qt::LeftButton);
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *rows = dialog->findChild<QListWidget *>("pendingOperations");
        auto *id = dialog->findChild<QLineEdit *>("operationId");
        auto *details = dialog->findChild<QPlainTextEdit *>("operationDetails");
        auto *inspect = dialog->findChild<QPushButton *>("inspectOperation");
        auto *reload = dialog->findChild<QPushButton *>("refreshOperations");
        QTRY_COMPARE(rows->count(), 1);
        QCOMPARE(id->text(), panes[2]);
        QVERIFY(details->toPlainText().contains(panes[4]));
        QVERIFY(!details->toPlainText().contains("private purpose"));
        QCOMPARE(inspect->isEnabled(), !cold);
        QTest::mouseClick(dialog->findChild<QPushButton *>("copyOperation"), Qt::LeftButton);
        QCOMPARE(QApplication::clipboard()->text(), panes[2]);
        puts("list-ready");
        fflush(stdout);
        QTRY_VERIFY_WITH_TIMEOUT(QFile::exists("inspect-ready"), 10000);
        if (cold) {
            QVERIFY(details->toPlainText().contains("Earlier keeper"));
            QVERIFY(!inspect->isEnabled());
        } else {
            QTest::mouseClick(inspect, Qt::LeftButton);
            QTRY_VERIFY(inspect->isEnabled());
            if (offline) {
                QVERIFY(details->toPlainText().contains("No confirmed result"));
                QTest::mouseClick(reload, Qt::LeftButton);
                QTRY_VERIFY(reload->isEnabled());
                QCOMPARE(rows->count(), 1);
                QVERIFY(dialog->findChild<QLabel *>("operationSummary")->text().contains("unavailable"));
            } else {
                QVERIFY(details->toPlainText().contains("Launch recorded"));
                QVERIFY(details->toPlainText().contains(panes[3]));
                QVERIFY(!details->toPlainText().contains("private purpose"));
                const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
                if (!capture.isEmpty())
                    QVERIFY(dialog->grab().save(capture + ".operations.png", "PNG"));
                QTest::mouseClick(reload, Qt::LeftButton);
                QTRY_COMPARE(rows->count(), 0);
                QCOMPARE(id->text(), panes[2]);
                id->selectAll();
                QTest::keyClicks(id, QString(32, '0'));
                QVERIFY(!inspect->isEnabled());
                id->selectAll();
                QTest::keyClicks(id, QString(32, 'a'));
                QTest::mouseClick(inspect, Qt::LeftButton);
                QTRY_VERIFY(details->toPlainText().contains("No reservation found"));
                id->selectAll();
                QTest::keyClicks(id, panes[2]);
                QTest::mouseClick(inspect, Qt::LeftButton);
                QTRY_VERIFY(details->toPlainText().contains(panes[3]));
            }
        }
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        if (!cold && !offline) {
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
            QTRY_VERIFY(terminal->hasFocus());
            QTest::keyClicks(terminal, "-after >> proof");
            QTest::keyClick(terminal, Qt::Key_Return);
            QTRY_VERIFY(QFile::exists("proof"));
        }
    }

    void dataHealth()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1240, 745);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(panes[0]));
        auto *terminal = desk->findChild<QWidget *>(panes[0])->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        terminal->setFocus();
        QTest::keyClicks(terminal, "echo private-before");
        QTRY_VERIFY(terminal->toPlainText().contains("private-before"));
        auto *files = desk->findChild<QPushButton *>("files");
        files->click();
        QVERIFY(files->isChecked());
        terminal->setFocus();
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        QApplication::clipboard()->setText("unchanged");
        desk->findChild<QPushButton *>("profileSettings")->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *profile = QApplication::activeModalWidget();
        auto *open = profile->findChild<QPushButton *>("dataHealth");
        QVERIFY(open && open->isVisible() && open->isEnabled());
        open->click();
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget() != profile);
        auto *dialog = QApplication::activeModalWidget();
        auto *tabs = dialog->findChild<QTabWidget *>("healthPages");
        auto *status = dialog->findChild<QLabel *>("healthStatus");
        auto *saved = dialog->findChild<QLabel *>("healthSaved");
        auto *storage = dialog->findChild<QLabel *>("healthAdmission");
        auto *live = dialog->findChild<QLabel *>("healthLive");
        auto *preview = dialog->findChild<QPlainTextEdit *>("healthReport");
        auto *refresh = dialog->findChild<QPushButton *>("healthRefresh");
        auto *copy = dialog->findChild<QPushButton *>("healthCopy");
        auto *save = dialog->findChild<QPushButton *>("healthSave");
        QVERIFY(tabs && status && saved && storage && live && preview && refresh && copy && save);
        QTRY_VERIFY2_WITH_TIMEOUT(copy->isEnabled(), qPrintable(status->text()), 3000);
        QVERIFY(saved->text().contains("matches") && saved->text().contains("Saved through"));
        QVERIFY(live->text().contains("Programs: 1") && storage->text().contains("Remaining slots overlap"));
        QVERIFY(preview->isReadOnly() && !copy->isVisible());
        QCOMPARE(QApplication::clipboard()->text(), "unchanged");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".health.png", "PNG"));
        tabs->setCurrentIndex(1);
        QTRY_VERIFY(copy->isVisible());
        const auto json = preview->toPlainText();
        QCOMPARE(QJsonDocument::fromJson(json.toUtf8()), QJsonDocument::fromJson(panes[1].toUtf8()));
        QVERIFY(!json.contains(panes[0]) && !json.contains("secret-label") && !json.contains("private-before"));
        QCOMPARE(QApplication::clipboard()->text(), "unchanged");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".diagnostics.png", "PNG"));
        const auto report = QDir::home().absoluteFilePath("gentrix-diagnostics.json");
        auto local = [&] {
            QVERIFY(save->isVisible() && save->isEnabled());
            save->click();
            QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "diagnosticExport");
        };
        local();
        auto *exporter = QApplication::activeModalWidget();
        auto *destination = exporter->findChild<QLineEdit *>("exportFolder");
        auto *publish = exporter->findChild<QPushButton *>("exportSave");
        auto *progress = exporter->findChild<QLabel *>("exportStatus");
        QVERIFY(destination && !publish->isEnabled() && !QFile::exists(report));
        QTest::keyClick(destination, Qt::Key_Return);
        QTRY_VERIFY2(publish->isEnabled(), qPrintable(progress->text()));
        QVERIFY(progress->text().contains(report));
        QTRY_VERIFY(exporter->findChild<QPushButton *>("exportCancel")->hasFocus());
        QTest::keyClick(exporter, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
        QVERIFY(!QFile::exists(report));
        QCOMPARE(QApplication::clipboard()->text(), "unchanged");
        copy->click();
        QCOMPARE(QApplication::clipboard()->text(), json);
        tabs->setCurrentIndex(2);
        auto *measure = dialog->findChild<QPushButton *>("healthMeasure");
        auto *sizes = dialog->findChild<QLabel *>("healthDisk");
        QVERIFY(measure && measure->isVisible() && measure->isEnabled() && sizes->text().contains("Not measured"));
        measure->click();
        QTRY_VERIFY(refresh->isEnabled());
        QVERIFY(sizes->text().contains("Private catalog") && sizes->text().contains("Layout checkpoints"));
        QVERIFY(sizes->text().contains("bytes allocated") && !sizes->text().contains(panes[0]));
        QCOMPARE(preview->toPlainText(), json);
        QCOMPARE(QApplication::clipboard()->text(), json);
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".disk.png", "PNG"));
        tabs->setCurrentIndex(3);
        auto *sample = dialog->findChild<QPushButton *>("healthSample");
        auto *cache = dialog->findChild<QLabel *>("healthCache");
        QVERIFY(sample && sample->isVisible() && sample->isEnabled() && cache && cache->text().contains("Not measured"));
        sample->click();
        QTRY_VERIFY(refresh->isEnabled());
        QVERIFY(cache->text().contains("Encoded rows and images:") && cache->text().contains("bypasses since keeper start:"));
        QVERIFY(!cache->text().contains(panes[0]) && !cache->text().contains("private-before"));
        QCOMPARE(preview->toPlainText(), json);
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".cache.png", "PNG"));
        QVERIFY(QFile::setPermissions("state/gentrix/layouts", QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner | QFile::ExeGroup));
        refresh->click();
        QVERIFY(!copy->isEnabled() && !save->isEnabled() && preview->toPlainText().isEmpty());
        QTRY_VERIFY2_WITH_TIMEOUT(copy->isEnabled(), qPrintable(status->text()), 3000);
        QCOMPARE(QApplication::clipboard()->text(), json);
        QVERIFY(preview->toPlainText().contains("unavailable"));
        QVERIFY(!measure->isEnabled() && sizes->text().contains("unknown") && !sizes->text().contains("bytes allocated"));
        QVERIFY(cache->text().contains("Not measured") && sample->isEnabled());
        sample->click();
        QTRY_VERIFY(refresh->isEnabled());
        QVERIFY(cache->text().contains("Encoded rows and images:") && !measure->isEnabled());
        auto *resources = dialog->findChild<QPushButton *>("healthResources");
        QVERIFY(resources && resources->isVisible() && resources->isEnabled());
        resources->click();
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget()->objectName() == "resourceOverview");
        auto *overview = QApplication::activeModalWidget();
        auto *rows = overview->findChild<QTreeWidget *>("overviewRows");
        QTRY_COMPARE(rows->topLevelItemCount(), 1);
        QCOMPARE(rows->topLevelItem(0)->data(0, Qt::UserRole + 1).toJsonObject()["pane"].toString(), panes[0]);
        QTest::keyClick(overview, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
        QCOMPARE(QApplication::clipboard()->text(), json);
        tabs->setCurrentIndex(1);
        local();
        exporter = QApplication::activeModalWidget();
        destination = exporter->findChild<QLineEdit *>("exportFolder");
        publish = exporter->findChild<QPushButton *>("exportSave");
        progress = exporter->findChild<QLabel *>("exportStatus");
        auto *review = exporter->findChild<QPushButton *>("exportReview");
        auto *summary = exporter->findChild<QPlainTextEdit *>("exportReport");
        QVERIFY(summary->isReadOnly() && summary->toPlainText() == preview->toPlainText());
        QVERIFY(summary->toPlainText().contains("unavailable"));
        review->click();
        QTRY_VERIFY2(publish->isEnabled(), qPrintable(progress->text()));
        destination->setText("relative");
        QVERIFY(!publish->isEnabled() && !review->isEnabled());
        destination->setText(QDir::homePath());
        QVERIFY(!publish->isEnabled());
        review->click();
        QTRY_VERIFY(publish->isEnabled());
        exporter->resize(530, 460);
        if (!capture.isEmpty())
            QVERIFY(exporter->grab().save(capture + ".diagnostic-save.png", "PNG"));
        publish->click();
        QTRY_VERIFY2(progress->text().contains("Saved locally"), qPrintable(progress->text()));
        QVERIFY(!publish->isEnabled() && !review->isEnabled());
        QFile file(report);
        QVERIFY(file.open(QIODevice::ReadOnly));
        QCOMPARE(file.readAll(), summary->toPlainText().toUtf8());
        QTest::keyClick(exporter, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
        local();
        exporter = QApplication::activeModalWidget();
        exporter->findChild<QPushButton *>("exportReview")->click();
        QTRY_VERIFY(exporter->findChild<QLabel *>("exportStatus")->text().contains("already exists"));
        QVERIFY(!exporter->findChild<QPushButton *>("exportSave")->isEnabled());
        QTest::keyClick(exporter, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
        QCOMPARE(QApplication::clipboard()->text(), json);
        tabs->setCurrentIndex(0);
        QVERIFY(saved->text().contains("unknown") && !saved->text().contains("Saved through"));
        QVERIFY(storage->text().contains("Storage blocked: access") && storage->text().contains("Emergency stop"));
        QVERIFY(live->text().contains("Programs: 1"));
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".health-blocked.png", "PNG"));
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), profile);
        QTest::keyClick(profile, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        terminal->setFocus();
        desk->findChild<QPushButton *>("refreshDesk")->click();
        QTRY_VERIFY_WITH_TIMEOUT(desk->findChild<QLabel *>("workspaceNotice")->text().contains("Private storage blocked"), 4000);
        QVERIFY(desk->findChild<QLabel *>("changesSource")->text().contains("Project binding unavailable"));
        desk->findChild<QPushButton *>("changesRefresh")->click();
        QVERIFY(desk->findChild<QLabel *>("changesSource")->text().contains("Project binding unavailable"));
        QVERIFY(!desk->findChild<QTreeWidget *>("filesTree"));
        QVERIFY(files->isEnabled() && files->isChecked());
        QVERIFY(!desk->findChild<QPushButton *>("changes")->isEnabled());
        files->click();
        QTRY_VERIFY(!files->isEnabled() && !files->isChecked() && terminal->hasFocus());
        QTest::keyClicks(terminal, "-after > proof");
        QTest::keyClick(terminal, Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("proof"));
    }

    void managedOom()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1320, 760);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *open = desk->findChild<QPushButton *>("interruptedLayout");
        QTRY_VERIFY(open && open->isVisible());
        open->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *rows = dialog->findChild<QTreeWidget *>("recoveryTree");
        auto *details = dialog->findChild<QPlainTextEdit *>("recoveryDetails");
        const auto text = details->toPlainText();
        const bool oomd = panes.first() == "--oomd-report";
        QVERIFY2(text.contains("Victim PID unverified") && text.contains(panes[1]), qPrintable(text));
        QCOMPARE(text.contains("Kernel OOM kills: "), !oomd);
        QCOMPARE(text.contains("Targeted by systemd-oomd (memory pressure)"), oomd);
        dialog->findChild<QPushButton *>("checkRecovery")->click();
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget() != dialog);
        auto *card = QApplication::activeModalWidget();
        auto *facts = card->findChild<QPlainTextEdit *>("recoveryEvidence");
        QTRY_VERIFY2(facts->toPlainText().contains(panes[1]), qPrintable(facts->toPlainText()));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) QVERIFY(card->grab().save(capture + (oomd ? ".oomd.png" : ".kernel-oom.png"), "PNG"));
        card->close();
        rows->setCurrentItem(rows->topLevelItem(0)->child(1)->child(0));
        QVERIFY(details->toPlainText().contains("Signal source unknown") && !details->toPlainText().contains("OOM") && !details->toPlainText().contains("oomd"));
        if (!oomd) return;
        rows->setCurrentItem(rows->topLevelItem(0)->child(2)->child(0));
        const auto owner = details->toPlainText();
        QVERIFY2(owner.contains("Terminal owner unavailable") && owner.contains("Leader exit and final output: unknown.") &&
                 owner.contains("Terminal owner scope · Targeted by systemd-oomd (memory and swap use)") &&
                 owner.contains(panes[2]) && !owner.contains(panes[1]) && !owner.contains("Signal source"), qPrintable(owner));
        QVERIFY(!dialog->findChild<QPushButton *>("reviewFreshShell")->isEnabled());
        dialog->findChild<QPushButton *>("checkRecovery")->click();
        QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget() != dialog);
        card = QApplication::activeModalWidget();
        facts = card->findChild<QPlainTextEdit *>("recoveryEvidence");
        QTRY_VERIFY2(facts->toPlainText().contains(panes[2]), qPrintable(facts->toPlainText()));
        QVERIFY(facts->toPlainText().contains("Process · Unknown after owner loss") && !facts->toPlainText().contains("Leader ended"));
        if (!capture.isEmpty()) QVERIFY(card->grab().save(capture + ".cold-owner.png", "PNG"));
    }

    void recordedExit()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1280, 740);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *open = desk->findChild<QPushButton *>("interruptedLayout");
        QTRY_VERIFY(open && open->isVisible());
        open->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *rows = dialog->findChild<QTreeWidget *>("recoveryTree");
        auto *fresh = dialog->findChild<QPushButton *>("reviewFreshShell");
        auto *preview = dialog->findChild<QPlainTextEdit *>("recoveryDetails");
        auto *tab = rows->topLevelItem(0)->child(0);
        QVERIFY(tab && tab->childCount() == 3);
        const QStringList expected{"Leader exited (0) · Output drained", "Leader ended by signal 9 · Output drained"};
        for (int i = 0; i < 2; ++i) {
            rows->setCurrentItem(tab->child(i));
            QVERIFY(preview->toPlainText().contains(expected[i]) && preview->toPlainText().contains(panes[i + 1]));
            QVERIFY(!fresh->isEnabled());
            dialog->findChild<QPushButton *>("checkRecovery")->click();
            QTRY_VERIFY(QApplication::activeModalWidget() != dialog);
            auto *card = QApplication::activeModalWidget();
            auto *details = card->findChild<QPlainTextEdit *>("recoveryEvidence");
            QTRY_VERIFY2(details->toPlainText().contains(expected[i]), qPrintable(details->toPlainText()));
            const auto text = details->toPlainText();
            QVERIFY(text.contains("Process · Exit observed") && !text.contains("Process · Interrupted"));
            QVERIFY(!text.contains("OOM") && !text.contains("private-output"));
            if (i) QVERIFY(text.contains("Signal source unknown"));
            card->close();
            QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
        }
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty()) QVERIFY(dialog->grab().save(capture + ".observed-exit.png", "PNG"));
        rows->setCurrentItem(tab->child(2));
        QVERIFY(fresh->isEnabled() && preview->toPlainText().contains("Leader exit and final output: unknown"));
    }

    void recoveryFolder()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1350, 780);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        const auto modal = [] { return QApplication::activeModalWidget(); };
        if (panes[1] == "cold") {
            auto *open = desk->findChild<QPushButton *>("interruptedLayout");
            QTRY_VERIFY(open && open->isVisible());
            open->click();
            QTRY_VERIFY(modal() && modal()->objectName() == "recoveryDialog");
            modal()->findChild<QPushButton *>("checkRecovery")->click();
            QTRY_VERIFY(modal() && modal()->objectName() == "recoveryCard");
            QTRY_VERIFY(modal()->findChild<QPushButton *>("inspectRecoveryFolder")->isEnabled());
            QVERIFY(!modal()->findChild<QPushButton *>("linkedHistory")->isEnabled());
            QVERIFY(modal()->findChild<QPlainTextEdit *>("recoveryEvidence")->toPlainText().contains("No Gents reference saved"));
            modal()->findChild<QPushButton *>("inspectRecoveryFolder")->click();
            QTRY_VERIFY(modal() && modal()->objectName() == "recoveryFolder");
            auto *view = modal();
            auto *status = view->findChild<QLabel *>("folderObservation");
            QTRY_VERIFY2(status->text().contains("not checked"), qPrintable(status->text()));
            QVERIFY(!view->findChild<QPushButton *>("reviewFolderNow")->isVisible());
            QVERIFY(!view->findChild<QPushButton *>("saveRecoveryFolder")->isVisible());
            auto *check = view->findChild<QPushButton *>("checkFolderNow");
            check->click();
            QTRY_VERIFY2(status->text().contains("Folder missing"), qPrintable(status->text()));
            if (!capture.isEmpty()) QVERIFY(view->grab().save(capture + ".missing-folder.png", "PNG"));
            QVERIFY(QDir().rename("unmounted", "earlier folder"));
            check->click();
            QTRY_VERIFY2(status->text().contains("Matches the saved"), qPrintable(status->text()));
            return;
        }
        QTRY_VERIFY(desk->findChild<QAction *>("reviewRecoveryFolder"));
        auto *action = desk->findChild<QAction *>("reviewRecoveryFolder");
        for (int pass = 0; pass < 2; ++pass) {
            action->trigger();
            QTRY_VERIFY(modal() && modal()->objectName() == "recoveryFolder");
            auto *view = modal();
            auto *status = view->findChild<QLabel *>("folderObservation");
            auto *review = view->findChild<QPushButton *>("reviewFolderNow");
            QTRY_VERIFY2(review->isVisible(), qPrintable(status->text()));
            review->click();
            auto *save = view->findChild<QPushButton *>("saveRecoveryFolder");
            QTRY_VERIFY2(save->isVisible(), qPrintable(status->text()));
            const auto facts = view->findChild<QPlainTextEdit *>("folderEvidence")->toPlainText();
            QVERIFY(facts.contains(panes[2]) && facts.contains("earlier folder") && !facts.contains("private-output"));
            QVERIFY(!save->isDefault());
            if (!pass) {
                if (!capture.isEmpty()) QVERIFY(view->grab().save(capture + ".review-folder.png", "PNG"));
                QTest::keyClick(view, Qt::Key_Return);
                QTRY_VERIFY(!modal());
            } else {
                save->click();
                QTRY_VERIFY2(status->text().contains("folder saved"), qPrintable(status->text()));
            }
        }
    }

    void independentShell()
    {
        auto desk = makeDesk({}, false);
        desk->resize(1250, 760);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *open = desk->findChild<QPushButton *>("interruptedLayout");
        QTRY_VERIFY(open->isVisible());
        open->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *review = dialog->findChild<QPushButton *>("reviewFreshShell");
        QVERIFY(review && review->isVisible() && review->isEnabled());
        for (int pass = 0; pass < 2; ++pass) {
            review->click();
            QTRY_VERIFY(QApplication::activeModalWidget() && QApplication::activeModalWidget() != dialog);
            auto *proposal = QApplication::activeModalWidget();
            auto *confirm = proposal->findChild<QPushButton *>("confirmFreshShell");
            auto *details = proposal->findChild<QPlainTextEdit *>("freshShellDetails");
            QTRY_VERIFY2(confirm->isEnabled(), qPrintable(details->toPlainText()));
            const auto text = details->toPlainText();
            QVERIFY(text.contains(panes[1]) && text.contains("fallback") && text.contains("Host / Plain shell"));
            QVERIFY(text.contains("Program: /bin/sh") && text.contains("Arguments: none") && text.contains(QDir::homePath()));
            QVERIFY(!text.contains("private-output") && !text.contains("previous working directory"));
            QVERIFY(!desk->findChild<QWidget *>(panes[2]));
            if (!pass) {
                const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
                if (!capture.isEmpty())
                    QVERIFY(proposal->grab().save(capture + ".independent.png", "PNG"));
                QVERIFY(!confirm->isDefault());
                QTest::keyClick(proposal, Qt::Key_Return);
                QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
                QVERIFY(dialog->findChild<QPlainTextEdit *>("recoveryDetails")->toPlainText().contains(panes[1]));
            } else {
                confirm->click();
            }
        }
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *notice = desk->findChild<QLabel *>("workspaceNotice");
        QTRY_VERIFY2(!notice->isVisible(), qPrintable(notice->text()));
        const auto live = [&] { return qobject_cast<QPlainTextEdit *>(QApplication::focusWidget()); };
        QTRY_VERIFY(live() && live()->testAttribute(Qt::WA_InputMethodEnabled));
        QTRY_VERIFY(live()->toPlainText().contains("gx-ready>"));
        QVERIFY(!live()->toPlainText().contains("private-output"));
        QTest::keyClicks(live(), "pwd -P > proof");
        QTest::keyClick(live(), Qt::Key_Return);
        QTRY_VERIFY(QFile::exists("proof"));
        open->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *frozen = QApplication::activeModalWidget();
        QVERIFY(!frozen->findChild<QPushButton *>("reviewFreshShell")->isVisible());
        QVERIFY(frozen->findChild<QPlainTextEdit *>("recoveryDetails")->toPlainText().contains(panes[1]));
    }

    void recoveryFocus()
    {
        const auto mode = panes[1], pane = panes[2], task = panes[3];
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, false);
        desk->resize(1540, 780);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *notice = desk->findChild<QLabel *>("workspaceNotice");
        if (mode == "parked") {
            QTRY_VERIFY(notice->isVisible() && notice->text().contains("Saved focus is parked"));
            QVERIFY(!desk->findChild<QWidget *>(pane));
            auto *other = desk->findChild<QPlainTextEdit *>();
            QVERIFY(other && !other->testAttribute(Qt::WA_InputMethodEnabled));
            QTRY_VERIFY(other->parentWidget()->findChild<QPushButton *>("resumeInput")->isVisible());
            return;
        }
        if (mode == "cold") {
            auto *recovery = desk->findChild<QPushButton *>("interruptedLayout");
            QTRY_VERIFY(recovery->isVisible());
            recovery->click();
            QTRY_VERIFY(QApplication::activeModalWidget());
            auto *dialog = QApplication::activeModalWidget();
            auto *rows = dialog->findChild<QTreeWidget *>("recoveryTree");
            QVERIFY(rows->currentItem() && rows->currentItem()->text(0).contains("Saved focus"));
            auto *detail = dialog->findChild<QPlainTextEdit *>("recoveryDetails");
            QVERIFY(detail->toPlainText().contains(pane) && detail->toPlainText().contains(task));
            QVERIFY(detail->toPlainText().contains("Parked") && !detail->toPlainText().contains("same-draft"));
            if (!capture.isEmpty())
                QVERIFY(dialog->grab().save(capture + ".focus-cold.png", "PNG"));
            QTest::keyClick(rows, Qt::Key_Escape);
            QTRY_VERIFY(!QApplication::activeModalWidget());
            desk->findChild<QPushButton *>("profileSettings")->click();
            QTRY_VERIFY(QApplication::activeModalWidget());
            QApplication::activeModalWidget()->findChild<QPushButton *>("dataHealth")->click();
            QTRY_VERIFY(QApplication::activeModalWidget()->objectName() == "healthDialog");
            QApplication::activeModalWidget()->findChild<QPushButton *>("reviewRecoveryFocus")->click();
            QTRY_VERIFY(QApplication::activeModalWidget()->objectName() == "focusReview");
            auto *review = QApplication::activeModalWidget();
            auto *forget = review->findChild<QPushButton *>("forgetFocus");
            QTRY_VERIFY(forget->isEnabled());
            QVERIFY(review->findChild<QLabel *>("savedFocus")->text().contains(task));
            forget->click();
            QTRY_VERIFY(review->findChild<QLabel *>("focusStatus")->text().contains("forgotten"));
            return;
        }
        QTRY_VERIFY(desk->findChild<QWidget *>(pane));
        auto *leaf = desk->findChild<QWidget *>(pane);
        auto *terminal = leaf->findChild<QPlainTextEdit *>();
        if (mode == "warm") {
            QTRY_VERIFY(terminal->hasFocus() && terminal->toPlainText().contains("same-draft"));
            QVERIFY(notice->text().contains("Viewing only"));
            QVERIFY(!terminal->testAttribute(Qt::WA_InputMethodEnabled));
            QVERIFY(leaf->findChild<QPushButton *>("resumeInput")->isVisible());
            QTest::keyClicks(terminal, "ignored");
            if (!capture.isEmpty())
                QVERIFY(desk->grab().save(capture + ".focus-warm.png", "PNG"));
            return;
        }
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        terminal->setFocus();
        QTest::keyClicks(terminal, "same-draft");
        QTRY_VERIFY(terminal->toPlainText().contains("same-draft"));
        auto *action = desk->findChild<QAction *>("recoveryFocus");
        QVERIFY(action && action->isEnabled());
        action->trigger();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *save = dialog->findChild<QPushButton *>("saveFocus");
        QTRY_VERIFY(save->isEnabled());
        QVERIFY(!dialog->findChild<QPushButton *>("forgetFocus")->isEnabled());
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".focus-review.png", "PNG"));
        save->click();
        QTRY_VERIFY(dialog->findChild<QLabel *>("focusStatus")->text().contains("saved"));
        QVERIFY(dialog->findChild<QLabel *>("savedFocus")->text().contains(task));
        QVERIFY(!save->isEnabled());
    }

    void savedOutput()
    {
        const auto mode = panes[1], pane = panes[2], task = panes[3];
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        const bool observer = mode == "observer";
        auto desk = makeDesk({}, observer);
        desk->resize(1210, 745);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QApplication::clipboard()->setText("untouched");
        auto modal = [] { return QApplication::activeModalWidget(); };
        auto button = [](QWidget *owner, const QString &name) { return owner->findChild<QPushButton *>(name); };
        if (mode == "save") {
            QTRY_VERIFY(desk->findChild<QWidget *>(pane));
            auto *leaf = desk->findChild<QWidget *>(pane);
            auto *terminal = leaf->findChild<QPlainTextEdit *>();
            QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled) && terminal->toPlainText().contains("private-screen"));
            auto *save = desk->findChild<QAction *>("saveTerminalText");
            QVERIFY(save && save->isEnabled());
            for (int pass = 0; pass < 2; ++pass) {
                save->trigger();
                QTRY_VERIFY(modal() && modal()->objectName() == "outputSnapshot");
                auto *dialog = modal();
                auto *apply = button(dialog, "snapshotApply");
                auto *status = dialog->findChild<QLabel *>("snapshotStatus");
                QTRY_VERIFY2(apply->isEnabled(), qPrintable(status->text()));
                auto *screen = dialog->findChild<QPlainTextEdit *>("snapshotScreen");
                auto *history = dialog->findChild<QPlainTextEdit *>("snapshotHistory");
                QVERIFY(screen->isReadOnly() && screen->toPlainText().contains("private-screen"));
                QVERIFY(history->isReadOnly() && history->toPlainText().contains("17955"));
                QVERIFY(dialog->findChild<QLabel *>("snapshotRange")->text().contains("Earlier history lost"));
                QVERIFY(dialog->findChild<QLabel *>("snapshotScope")->text().contains(task));
                QVERIFY(button(dialog, "snapshotClose")->isDefault() && !apply->isDefault());
                if (!pass) {
                    QTest::keyClick(dialog, Qt::Key_Return);
                    QTRY_VERIFY(!modal());
                    QVERIFY(!QFile::exists(QDir::home().filePath("state/gentrix-output/vault")));
                    continue;
                }
                dialog->resize(670, 485);
                QVERIFY(screen->find("private-screen"));
                if (!capture.isEmpty())
                    QVERIFY(dialog->grab().save(capture + ".output-save.png", "PNG"));
                apply->setFocus();
                QTest::keyClick(apply, Qt::Key_Space);
                QTRY_VERIFY2(status->text().contains("Saved locally"), qPrintable(status->text()));
                QVERIFY(!apply->isVisible());
                QTest::keyClick(dialog, Qt::Key_Escape);
                QTRY_VERIFY(!modal());
            }
            QVERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
            QCOMPARE(QApplication::clipboard()->text(), "untouched");
            return;
        }
        if (observer) {
            QVERIFY(!desk->findChild<QAction *>("saveTerminalText"));
            auto *open = button(desk.get(), "interruptedLayout");
            QTRY_VERIFY(open->isVisible());
            open->click();
            QTRY_VERIFY(modal());
            auto *tree = modal()->findChild<QTreeWidget *>("recoveryTree");
            auto *detail = modal()->findChild<QPlainTextEdit *>("recoveryDetails");
            QTreeWidgetItemIterator iterator(tree);
            while (*iterator && !detail->toPlainText().contains(task)) {
                tree->setCurrentItem(*iterator);
                ++iterator;
            }
            QVERIFY(detail->toPlainText().contains(task) && !detail->toPlainText().contains("private-screen"));
            auto *openText = button(modal(), "interruptedOutput");
            QVERIFY(openText->isVisible() && openText->isEnabled());
            QTest::keyClick(openText, Qt::Key_Space);
        } else {
            QTRY_VERIFY(button(desk.get(), "interruptedLayout")->isVisible());
            button(desk.get(), "profileSettings")->click();
            QTRY_VERIFY(modal());
            QVERIFY(button(modal(), "dataHealth")->isEnabled());
            button(modal(), "dataHealth")->click();
            QTRY_VERIFY(modal() && modal()->objectName() == "healthDialog");
            button(modal(), "manageSavedOutput")->click();
        }
        QTRY_VERIFY(modal() && modal()->objectName() == "savedOutput");
        auto *collection = modal();
        auto *rows = collection->findChild<QTreeWidget *>("outputRows");
        auto *read = button(collection, "readOutput");
        QTRY_COMPARE(rows->topLevelItemCount(), observer ? 1 : 2);
        QVERIFY(!collection->findChild<QPlainTextEdit *>("snapshotScreen"));
        if (!observer && rows->currentItem()->text(3) != task)
            rows->setCurrentItem(rows->topLevelItem(1));
        QCOMPARE(rows->currentItem()->text(3), task);
        if (!capture.isEmpty() && !observer)
            QVERIFY(collection->grab().save(capture + ".output-list.png", "PNG"));
        for (int pass = 0; pass < 2; ++pass) {
            QTest::keyClick(read, Qt::Key_Space);
            QTRY_VERIFY(modal() && modal()->objectName() == "outputSnapshot");
            auto *dialog = modal();
            auto *screen = dialog->findChild<QPlainTextEdit *>("snapshotScreen");
            auto *apply = button(dialog, "snapshotApply");
            auto *status = dialog->findChild<QLabel *>("snapshotStatus");
            QTRY_VERIFY2(screen->toPlainText().contains("private-screen"), qPrintable(status->text()));
            QVERIFY(screen->isReadOnly() && !screen->toPlainText().contains("other-task-private"));
            QCOMPARE(QApplication::clipboard()->text(), "untouched");
            if (observer) {
                QVERIFY(!apply->isVisible());
                return;
            }
            apply->click();
            QTRY_VERIFY(apply->isEnabled() && status->text().contains("No undo"));
            QVERIFY(button(dialog, "snapshotClose")->isDefault());
            if (!pass) {
                if (!capture.isEmpty())
                    QVERIFY(dialog->grab().save(capture + ".output-discard.png", "PNG"));
                QTest::keyClick(dialog, Qt::Key_Return);
                QTRY_COMPARE(modal(), collection);
                QCOMPARE(rows->topLevelItemCount(), 2);
            } else {
                apply->setFocus();
                QTest::keyClick(apply, Qt::Key_Space);
                QTRY_COMPARE(modal(), collection);
                QTRY_COMPARE(rows->topLevelItemCount(), 1);
                QVERIFY(rows->currentItem()->text(3) != task);
            }
        }
    }

    void recoveryFile()
    {
        auto desk = makeDesk({}, true);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *open = desk->findChild<QPushButton *>("interruptedLayout");
        QTRY_VERIFY(open->isVisible());
        open->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *tree = QApplication::activeModalWidget();
        QVERIFY(!tree->findChild<QPushButton *>("reviewFreshShell")->isVisible());
        auto *check = tree->findChild<QPushButton *>("checkRecovery");
        QTest::keyClick(check, Qt::Key_Space);
        auto *card = QApplication::activeModalWidget();
        QVERIFY(card && card->objectName() == "recoveryCard");
        auto *file = card->findChild<QPushButton *>("checkRecoveryFile");
        QTRY_VERIFY(file->isVisible());
        file->setFocus();
        QTest::keyClick(file, Qt::Key_Space);
        auto *dialog = QApplication::activeModalWidget();
        QVERIFY(dialog && dialog->objectName() == "recoveryFile");
        auto *path = dialog->findChild<QLineEdit *>("recoveryFilePath");
        auto *expected = dialog->findChild<QLineEdit *>("recoveryFileExpected");
        auto *read = dialog->findChild<QPushButton *>("recoveryFileCheck");
        auto *result = dialog->findChild<QPlainTextEdit *>("recoveryFileResult");
        QTRY_VERIFY(path->hasFocus());
        QVERIFY(!read->isEnabled());
        QTest::keyClicks(path, "file.bin");
        QTest::keyClick(path, Qt::Key_Tab);
        QVERIFY(expected->hasFocus());
        QTest::keyClicks(expected, panes[1]);
        QVERIFY(result->toPlainText().isEmpty());
        auto run = [&](const QString &message) {
            read->setFocus();
            QTest::keyClick(read, Qt::Key_Space);
            QVERIFY(!read->isEnabled() && path->isReadOnly() && expected->isReadOnly());
            QTRY_VERIFY2(read->isEnabled() && result->toPlainText().contains(message), qPrintable(result->toPlainText()));
            QVERIFY(!result->toPlainText().contains("private bytes"));
        };
        run("File matches");
        QVERIFY(result->toPlainText().contains(panes[1]));
        dialog->resize(530, 455);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".file-recovery.png", "PNG"));
        expected->setText(QString(64, '0'));
        QVERIFY(result->toPlainText().isEmpty());
        run("File differs");
        expected->clear();
        run("No reference digest");
        path->setText("missing");
        QVERIFY(result->toPlainText().isEmpty());
        run("File not found");
        path->setText("file.bin");
        QVERIFY(QDir().rename("recorded root", "original"));
        QVERIFY(QDir().mkdir("recorded root"));
        run("checkpoint changed");
        QVERIFY(!result->toPlainText().contains(panes[1]));
        QTest::keyClick(dialog, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), card);
        card->findChild<QPushButton *>("refreshEvidence")->click();
        QTRY_VERIFY(card->findChild<QPlainTextEdit *>("recoveryEvidence")->toPlainText().contains("Directory changed"));
        QVERIFY(!file->isVisible());
        QTest::keyClick(card, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), tree);
        QTest::keyClick(tree, Qt::Key_Escape);
    }

    void coldRemoval()
    {
        auto desk = makeDesk({}, true);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *open = desk->findChild<QPushButton *>("interruptedLayout");
        QTRY_VERIFY(open->isVisible());
        open->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *dialog = QApplication::activeModalWidget();
        auto *rows = dialog->findChild<QTreeWidget *>("recoveryTree");
        auto *details = dialog->findChild<QPlainTextEdit *>("recoveryDetails");
        auto *map = dialog->findChild<QLabel *>("recoveryMap");
        auto *copy = dialog->findChild<QPushButton *>("copySavedTask");
        QCOMPARE(rows->topLevelItemCount(), 3);
        auto *space = rows->topLevelItem(0);
        QCOMPARE(space->childCount(), 1);
        QCOMPARE(space->child(0)->childCount(), 2);
        QVERIFY(details->toPlainText().contains("final output: unknown") && !map->pixmap().isNull());
        auto *removed = rows->topLevelItem(1), *retired = rows->topLevelItem(2);
        QCOMPARE(removed->childCount(), 1);
        QCOMPARE(retired->childCount(), 1);
        rows->setCurrentItem(removed->child(0));
        QVERIFY(copy->isEnabled() && map->pixmap().isNull() && map->text().contains("Removed"));
        const auto evidence = details->toPlainText();
        QVERIFY(evidence.contains("exit: 18") && evidence.contains("Output drained"));
        QVERIFY(!evidence.contains("Same name") && !evidence.contains("retained"));
        for (int i = 1; i <= 4; ++i)
            QVERIFY(evidence.contains(panes[i]));
        copy->click();
        QCOMPARE(QApplication::clipboard()->text(), "task:" + panes[3]);
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(dialog->grab().save(capture + ".cold-removal.png", "PNG"));
        auto *check = dialog->findChild<QPushButton *>("checkRecovery");
        QVERIFY(check->isEnabled() && check->isVisible());
        check->click();
        auto *card = QApplication::activeModalWidget();
        QVERIFY(card && card->objectName() == "recoveryCard");
        auto *facts = card->findChild<QPlainTextEdit *>("recoveryEvidence");
        QTRY_VERIFY2(facts->toPlainText().contains("Leader exit: 18 · Output drained"), qPrintable(facts->toPlainText()));
        QVERIFY(facts->toPlainText().contains(panes[4]) && facts->toPlainText().contains("Launch recorded"));
        QVERIFY(!facts->toPlainText().contains("retained"));
        QTest::keyClick(card, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
        rows->setCurrentItem(retired->child(0));
        QVERIFY(!check->isEnabled());
        QVERIFY(!copy->isEnabled() && map->pixmap().isNull());
        QVERIFY(details->toPlainText().contains(panes[1]) && details->toPlainText().contains("Final revision 4"));
        QVERIFY(!details->toPlainText().contains(panes[3]));
        QTest::keyClick(rows, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        QVERIFY(!desk->findChild<QWidget *>(panes[2]));
    }

    void interruptedLayout()
    {
        const bool earlier = panes[0].startsWith("earlier-");
        const bool ended = panes[0].endsWith("ended");
        const bool fallback = panes[0].endsWith("fallback") || ended;
        auto desk = makeDesk({}, earlier || (fallback && !ended));
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *recovery = desk->findChild<QPushButton *>(earlier ? "earlierLayouts" : "interruptedLayout");
        QTRY_VERIFY(recovery && recovery->isVisible());
        auto *refresh = desk->findChild<QPushButton *>("refreshDesk");
        QTest::mouseClick(refresh, Qt::LeftButton);
        QTRY_VERIFY(refresh->isEnabled());
        QVERIFY(recovery->isVisible());
        auto *live = desk->findChild<QListWidget *>("spaceList");
        QCOMPARE(live->count(), earlier ? 2 : 1);
        if (earlier) {
            // The live terminal owns its editor. No historical pane or
            // recovery details should be opened just by listing the cuts.
            QVERIFY(!desk->findChild<QWidget *>(panes[1]));
            QVERIFY(!desk->findChild<QPlainTextEdit *>("recoveryDetails"));
            QVERIFY(!desk->findChild<QPlainTextEdit *>("recoveryEvidence"));
        } else {
            QVERIFY(!desk->findChild<QPlainTextEdit *>());
        }
        desk->findChild<QPushButton *>("searchTasks")->click();
        auto *search = QApplication::activeModalWidget();
        QVERIFY(search && search->objectName() == "taskSearch");
        auto *query = search->findChild<QLineEdit *>("searchQuery");
        auto *history = search->findChild<QPushButton *>("searchHistory");
        auto *preview = search->findChild<QPlainTextEdit *>("searchPreview");
        auto *jump = search->findChild<QPushButton *>("searchJump");
        auto *kind = search->findChild<QComboBox *>("searchKind");
        const auto address = "task:" + panes[2];
        query->setText(" " + address.toUpper() + " ");
        QTRY_VERIFY(history->isVisible());
        QVERIFY(!jump->isEnabled() && !search->findChild<QTreeWidget *>("searchResults")->currentItem());
        QTest::keyClick(query, Qt::Key_Return);
        QCOMPARE(history->text(), "Find saved task");
        QVERIFY(!search->findChild<QTreeWidget *>("recoveryTree"));
        // Editing back to the same query, changing scope, or opening Actions
        // before delivery must each retire the outstanding search.
        history->click();
        QVERIFY(!history->isEnabled());
        query->clear();
        query->setText(address);
        QVERIFY(history->isEnabled());
        history->click();
        kind->setCurrentText("Empty spaces");
        QVERIFY(!history->isVisible() && !jump->isEnabled());
        kind->setCurrentText("All destinations");
        QVERIFY(history->isVisible() && history->isEnabled());
        history->click();
        search->findChild<QPushButton *>("searchActions")->click();
        auto *actions = QApplication::activeModalWidget();
        QVERIFY(actions && actions->objectName() == "commandPalette");
        QTRY_VERIFY(actions->findChild<QLineEdit *>("paletteQuery")->hasFocus());
        QTest::keyClick(actions, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), search);
        search->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(search));
        QCOMPARE(history->text(), "Find saved task");
        history->setFocus();
        query->setText("task:abc");
        QVERIFY(!history->isVisible() && query->hasFocus());
        QTest::keyClicks(QApplication::focusWidget(), "d");
        QCOMPARE(query->text(), "task:abcd");
        query->setText("task:" + QString(32, '0'));
        QVERIFY(!history->isVisible() && preview->toPlainText().contains("Invalid task"));
        query->setText("task:" + QString(32, 'a'));
        history->click();
        QTRY_VERIFY2(preview->toPlainText().contains("No match in the available"), qPrintable(preview->toPlainText()));
        query->setText(address);
        QTest::keyPress(query, Qt::Key_Return);
        history->click();
        QTRY_VERIFY2(history->isEnabled(), qPrintable(preview->toPlainText()));
        QTest::keyRelease(query, Qt::Key_Return);
        QCOMPARE(QApplication::activeModalWidget(), search);
        QVERIFY2(preview->toPlainText().contains(panes[3]) && preview->toPlainText().contains(panes[1]), qPrintable(preview->toPlainText()));
        QVERIFY(query->hasFocus() && !jump->isEnabled() && !jump->isVisible());
        QVERIFY(!search->findChild<QTreeWidget *>("searchResults")->isVisible());
        const auto capturePath = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (earlier && ended && !capturePath.isEmpty()) QVERIFY(search->grab().save(capturePath + ".search-retained.png", "PNG"));
        QTest::mouseClick(history, Qt::LeftButton);
        auto *match = QApplication::activeModalWidget();
        QVERIFY(match && match->objectName() == "recoveryDialog");
        QVERIFY(match->findChild<QTreeWidget *>("recoveryTree")->currentItem()->text(0).contains("Search match"));
        QVERIFY(match->findChild<QPlainTextEdit *>("recoveryDetails")->toPlainText().contains(address));
        QVERIFY(!match->findChild<QPushButton *>("reviewFreshShell")->isVisible());
        if (earlier && ended && !capturePath.isEmpty()) QVERIFY(match->grab().save(capturePath + ".search-match.png", "PNG"));
        match->findChild<QPushButton *>("checkRecovery")->click();
        auto *proof = QApplication::activeModalWidget();
        QVERIFY(proof && proof->objectName() == "recoveryCard");
        QTRY_VERIFY(proof->findChild<QPlainTextEdit *>("recoveryEvidence")->toPlainText().contains("Launch recorded · Operation " + QString(32, '1')));
        QTest::keyClick(proof, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), match);
        QTest::keyClick(match, Qt::Key_Escape);
        QTRY_COMPARE(QApplication::activeModalWidget(), search);
        QCOMPARE(query->text(), address);
        query->clear();
        QVERIFY(!history->isVisible() && jump->isVisible() && search->findChild<QTreeWidget *>("searchResults")->isVisible());
        QTest::keyClick(search, Qt::Key_Escape);
        QTRY_VERIFY(!QApplication::activeModalWidget());
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        for (int pass = 0; pass < 2; ++pass) {
            QTest::mouseClick(recovery, Qt::LeftButton);
            QTRY_VERIFY(QApplication::activeModalWidget());
            auto *picker = QApplication::activeModalWidget();
            if (earlier) {
                QCOMPARE(picker->objectName(), "earlierDialog");
                auto *versions = picker->findChild<QTreeWidget *>("earlierRows");
                QCOMPARE(versions->topLevelItemCount(), 1);
                QCOMPARE(versions->currentItem()->text(0), panes[4]);
                QCOMPARE(versions->currentItem()->text(5), panes[3]);
                auto *inspect = picker->findChild<QPushButton *>("inspectEarlier");
                QVERIFY(inspect->isEnabled());
                QTest::keyPress(versions, Qt::Key_Return);
                versions->clearSelection();
                QVERIFY(!inspect->isEnabled());
                versions->setCurrentItem(versions->topLevelItem(0), 0, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
                QTest::keyRelease(versions, Qt::Key_Return);
                QVERIFY(inspect->isEnabled());
                const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
                if (!capture.isEmpty() && ended) QVERIFY(picker->grab().save(capture + ".earlier-list.png", "PNG"));
                QTest::keyPress(versions, Qt::Key_Return);
                QCOMPARE(QApplication::activeModalWidget(), picker);
                QVERIFY(inspect->isEnabled());
                QTest::keyRelease(versions, Qt::Key_Return);
                QVERIFY(!inspect->isEnabled());
                QTRY_VERIFY_WITH_TIMEOUT(QApplication::activeModalWidget() && QApplication::activeModalWidget() != picker, 3000);
            }
            auto *dialog = QApplication::activeModalWidget();
            QCOMPARE(dialog->objectName(), "recoveryDialog");
            const auto stamp = dialog->findChild<QLabel *>("recoveryTime")->text();
            QVERIFY2(stamp.startsWith("Saved through " + panes[5]), qPrintable(stamp));
            QVERIFY2(stamp.endsWith(" · Generation " + panes[4]), qPrintable(stamp));
            QCOMPARE(stamp.contains("Fallback"), fallback);
            auto *fresh = dialog->findChild<QPushButton *>("reviewFreshShell");
            QCOMPARE(fresh->isVisible(), !earlier && (!fallback || ended) && !pass);
            const auto facts = dialog->findChild<QLabel *>("recoveryFacts")->text();
            QVERIFY(facts.contains(panes[3]) && facts.contains("unverified"));
            auto *rows = dialog->findChild<QTreeWidget *>("recoveryTree");
            QCOMPARE(rows->topLevelItemCount(), 3);
            QCOMPARE(rows->topLevelItem(0)->text(0), "Home");
            QCOMPARE(rows->topLevelItem(1)->text(0), "Équipe A");
            auto *empty = rows->topLevelItem(2);
            QCOMPARE(empty->text(0), "Empty");
            QCOMPARE(empty->childCount(), 0);
            auto *tab = rows->topLevelItem(1)->child(0);
            QVERIFY(tab && tab->text(0).contains("Parked"));
            QCOMPARE(tab->childCount(), 2);
            auto *preview = dialog->findChild<QPlainTextEdit *>("recoveryDetails");
            auto *copy = dialog->findChild<QPushButton *>("copySavedTask");
            auto *map = dialog->findChild<QLabel *>("recoveryMap");
            QVERIFY(preview->isReadOnly());
            auto *check = dialog->findChild<QPushButton *>("checkRecovery");
            QCOMPARE(check->isVisible(), !pass);
            rows->setCurrentItem(empty);
            QVERIFY(!check->isEnabled() && !copy->isEnabled() && map->text().contains("Empty space"));
            rows->setCurrentItem(tab->child(0));
            QVERIFY(preview->toPlainText().contains("Unlimited"));
            QCOMPARE(fresh->isEnabled(), !ended);
            const auto root = map->pixmap().toImage();
            QVERIFY(!root.isNull());
            QTest::keyClick(rows, Qt::Key_Down);
            QCOMPARE(rows->currentItem(), tab->child(1));
            QVERIFY(root != map->pixmap().toImage());
            const auto text = preview->toPlainText();
            QVERIFY(text.contains("Split: right") && text.contains(panes[1]) && text.contains("task:" + panes[2]));
            QVERIFY(!text.contains("private-purpose"));
            QTest::mouseClick(copy, Qt::LeftButton);
            QCOMPARE(QApplication::clipboard()->text(), "task:" + panes[2]);
            const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
            if (ended) {
                QVERIFY(tab->text(0).contains("at save time"));
                for (int i = 0; i < 2; ++i)
                    QVERIFY(tab->child(i)->text(0).startsWith("End recorded"));
                QVERIFY(text.contains("After this snapshot: End recorded") && text.contains(QString(32, '2')));
                QVERIFY(!fresh->isEnabled());
            }
            if (!capture.isEmpty() && earlier && ended)
                QVERIFY(dialog->grab().save(capture + ".earlier-end.png", "PNG"));
            else if (!capture.isEmpty() && fallback && !pass)
                QVERIFY(dialog->grab().save(capture + (ended ? ".prior-end.png" : ".recovery.png"), "PNG"));
            if (!pass) {
                QVERIFY(check->isEnabled());
                QTest::mouseClick(check, Qt::LeftButton);
                auto *card = QApplication::activeModalWidget();
                QVERIFY(card && card->objectName() == "recoveryCard");
                auto *details = card->findChild<QPlainTextEdit *>("recoveryEvidence");
                auto *again = card->findChild<QPushButton *>("refreshEvidence");
                QTRY_VERIFY2(again->isEnabled(), qPrintable(details->toPlainText()));
                const auto receipt = details->toPlainText();
                QVERIFY2(receipt.contains("Launch recorded · Operation " + QString(32, '1')), qPrintable(receipt));
                QVERIFY(receipt.contains("Parked at save time"));
                QVERIFY(receipt.contains(ended ? "Leader ended by signal 15 · Output drained" : "Leader exit and final output: unknown"));
                if (ended) {
                    QVERIFY(receipt.contains("Process · End recorded") && receipt.contains(QString(32, '2')));
                    QVERIFY(!receipt.contains("Process · Interrupted"));
                }
                QVERIFY(receipt.contains("Backup freshness") && !receipt.contains("private-purpose"));
                QVERIFY(receipt.contains("No Gents reference saved") && receipt.contains("No folder saved"));
                QVERIFY(!card->findChild<QPushButton *>("linkedHistory")->isEnabled() && !card->findChild<QPushButton *>("inspectRecoveryFolder")->isEnabled());
                QVERIFY(details->isReadOnly());
                card->resize(540, 550);
                if (!capture.isEmpty() && fallback)
                    QVERIFY(card->grab().save(capture + (ended ? ".prior-end-card.png" : ".recovery-card.png"), "PNG"));
                again->click();
                QTRY_VERIFY(again->isEnabled());
                QCOMPARE(details->toPlainText(), receipt);
                QTest::keyClick(card, Qt::Key_Escape);
                QTRY_COMPARE(QApplication::activeModalWidget(), dialog);
                QCOMPARE(rows->currentItem(), tab->child(1));
                QCOMPARE(QApplication::clipboard()->text(), "task:" + panes[2]);
            }
            QTest::keyClick(rows, Qt::Key_Escape);
            if (earlier) {
                QTRY_COMPARE(QApplication::activeModalWidget(), picker);
                QTest::keyClick(picker, Qt::Key_Escape);
            }
            QTRY_VERIFY(!QApplication::activeModalWidget());
            if (earlier || pass || fallback)
                break;
            // An unrelated live edit advances storage. The old layout stays
            // inspectable in this window without entering the current tree.
            QProcess external;
            external.start(QCoreApplication::applicationDirPath() + "/gentrix", {"space-new", "New live space"});
            QVERIFY(external.waitForFinished(4000));
            QCOMPARE(external.exitCode(), 0);
            QTRY_COMPARE(live->count(), 2);
            QVERIFY(recovery->isVisible());
        }
    }

    void temporaryShell()
    {
        const bool observer = panes.size() == 2;
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        auto desk = makeDesk({}, observer);
        desk->resize(1220, 650);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        auto *open = desk->findChild<QPushButton *>("temporaryShells");
        QTRY_VERIFY(open && open->isVisible() && open->isEnabled());
        const auto window = []() -> QWidget * {
            for (auto *w : QApplication::topLevelWidgets())
                if (w->objectName() == "temporaryDesk" && w->isVisible())
                    return w;
            return nullptr;
        };
        if (observer) {
            const auto session = QJsonDocument::fromJson(panes[1].toUtf8()).object();
            for (const auto key : {QString("operation"), QString("run")}) {
                auto stale = session;
                if (key == "operation")
                    stale[key] = QString(32, '1');
                else {
                    auto target = stale["target"].toObject();
                    target[key] = QString(32, '1');
                    stale["target"] = target;
                }
                showTemporary(stale, false);
                QPointer<QWidget> view = window();
                QVERIFY(view);
                QTRY_COMPARE(view->findChild<QLabel *>("status")->text(), "Unavailable");
                QVERIFY(view->findChild<QPlainTextEdit *>()->toPlainText().isEmpty());
                view->close();
                QTRY_VERIFY(!view);
            }
            desk->activateWindow();
            QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        }
        open->click();
        auto *review = QApplication::activeModalWidget();
        QVERIFY(review && review->objectName() == "temporaryReview");
        auto *name = review->findChild<QLineEdit *>("temporaryName");
        auto *rows = review->findChild<QTreeWidget *>("temporaryRows");
        auto *start = review->findChild<QPushButton *>("temporaryStart");
        auto *join = review->findChild<QPushButton *>("temporaryJoin");
        QVERIFY(!start->isEnabled() && !join->isEnabled());
        if (observer) {
            QTRY_COMPARE(rows->topLevelItemCount(), 1);
            QVERIFY(!name->isEnabled() && !start->isEnabled() && !join->isEnabled());
            rows->setCurrentItem(rows->topLevelItem(0));
            QTRY_VERIFY(join->isEnabled());
            join->click();
        } else {
            QTRY_VERIFY(name->isEnabled());
            QTest::keyClicks(name, "Local repair");
            QTRY_VERIFY(start->isEnabled());
            QTest::keyClick(name, Qt::Key_Return);
            QCOMPARE(QApplication::activeModalWidget(), review);
            QVERIFY(start->isEnabled());
            if (!capture.isEmpty())
                QVERIFY(review->grab().save(capture + ".temporary-review.png", "PNG"));
            QTest::mouseClick(start, Qt::LeftButton);
            QVERIFY(!start->isEnabled());
        }
        QTRY_VERIFY(window());
        QPointer<QWidget> view = window();
        auto *warning = view->findChild<QLabel *>("temporaryWarning");
        QVERIFY(warning && warning->isVisible() && warning->text().contains("Local repair"));
        auto *screen = view->findChild<QPlainTextEdit *>();
        QTRY_VERIFY(screen->toPlainText().contains("gx-ready>"));
        if (observer) {
            QVERIFY(warning->text().contains("Read-only"));
            QTRY_VERIFY(screen->toPlainText().contains("echo retained"));
            QVERIFY(!screen->testAttribute(Qt::WA_InputMethodEnabled));
            QVERIFY(!view->findChild<QPushButton *>("resumeInput")->isVisible());
            QTest::keyClicks(screen, "wrong");
        } else {
            QTRY_VERIFY(screen->testAttribute(Qt::WA_InputMethodEnabled));
            QTest::keyClicks(screen, "echo retained");
            QTRY_VERIFY(screen->toPlainText().contains("echo retained"));
        }
        desk.reset();
        QVERIFY(view && view->isVisible());
        if (!capture.isEmpty())
            QVERIFY(view->grab().save(capture + (observer ? ".temporary-reader.png" : ".temporary.png"), "PNG"));
        view->close();
        QTRY_VERIFY(!view);
    }

    void blockedStorage()
    {
        auto desk = makeDesk({}, false);
        desk->show();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        QTRY_VERIFY(desk->findChild<QWidget *>(sibling));
        QStringList disabled;
        for (auto *button : desk->findChildren<QPushButton *>())
            if (!button->isEnabled())
                disabled.append(button->accessibleName());
        QVERIFY(disabled.contains("New tab") && disabled.contains("Split") && disabled.contains("Park tab"));
        auto *operations = desk->findChild<QPushButton *>("operations");
        QVERIFY(operations && operations->isEnabled());
        operations->click();
        QTRY_VERIFY(QApplication::activeModalWidget());
        auto *operationsDialog = QApplication::activeModalWidget();
        QTRY_VERIFY(operationsDialog->findChild<QLabel *>("operationSummary")->text().contains("Storage blocked"));
        QTest::keyClicks(operationsDialog->findChild<QLineEdit *>("operationId"), QString(32, '1'));
        QVERIFY(!operationsDialog->findChild<QPushButton *>("inspectOperation")->isEnabled());
        QTest::keyClick(operationsDialog, Qt::Key_Escape);
        desk->activateWindow();
        QVERIFY(QTest::qWaitForWindowActive(desk.get()));
        bool warning = false;
        for (auto *label : desk->findChildren<QLabel *>())
            warning |= label->isVisible() && label->text().contains("Private storage blocked (access)");
        QVERIFY(warning);
        auto *terminal = desk->findChild<QWidget *>(sibling)->findChild<QPlainTextEdit *>();
        QVERIFY(terminal);
        // The storage warning can leave three stacked rows without enough
        // room. Use the visible pager rather than typing into a hidden pane.
        if (!terminal->isVisible()) {
            auto *next = desk->findChild<QToolButton *>("pane.next");
            QVERIFY(next && next->isVisible());
            const int count = desk->findChildren<QSplitter *>().size() + 1;
            for (int i = 0; i < count && !terminal->isVisible(); ++i)
                QTest::mouseClick(next, Qt::LeftButton);
        }
        QTRY_VERIFY(terminal->isVisible() && terminal->testAttribute(Qt::WA_InputMethodEnabled));
        QTest::mouseClick(terminal->viewport(), Qt::LeftButton);
        QTRY_VERIFY(terminal->hasFocus());
        QTest::keyClicks(terminal, "-live");
        QTRY_VERIFY(terminal->toPlainText().contains("right-side-live"));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".storage.png", "PNG"));
    }
};

int main(int argc, char **argv)
{
    QCoreApplication::setAttribute(Qt::AA_UseStyleSheetPropagationInWidgetStyles);
    QApplication app(argc, argv);
    LiveTest test;
    test.panes = app.arguments().mid(1);
    if (test.panes.size() == 6 && test.panes.first() == "--reminder") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "allocationReminder"});
    }
    if (test.panes.size() == 4 && (test.panes.first() == "--new-folder" || test.panes.first() == "--split-folder"))
        return QTest::qExec(&test, QStringList{app.applicationName(), "newFolder"});
    if (test.panes.size() == 4 && test.panes.first() == "--starting-folder")
        return QTest::qExec(&test, QStringList{app.applicationName(), "startingFolder"});
    if ((test.panes.size() == 3 || test.panes.size() == 4) && test.panes.first() == "--finish")
        return QTest::qExec(&test, QStringList{app.applicationName(), "finishRequest"});
    if (test.panes.size() == 6 && test.panes.first() == "--operations") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "inspectOperations"});
    }
    if (test.panes.size() == 3 && test.panes.first() == "--health") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "dataHealth"});
    }
    if ((test.panes.size() == 2 && test.panes.first() == "--managed-oom") ||
        (test.panes.size() == 3 && test.panes.first() == "--oomd-report"))
        return QTest::qExec(&test, QStringList{app.applicationName(), "managedOom"});
    if (test.panes.size() == 3 && test.panes.first() == "--recorded-exit")
        return QTest::qExec(&test, QStringList{app.applicationName(), "recordedExit"});
    if (test.panes.size() == 3 && test.panes.first() == "--recovery-folder")
        return QTest::qExec(&test, QStringList{app.applicationName(), "recoveryFolder"});
    if (test.panes.size() == 3 && test.panes.first() == "--independent")
        return QTest::qExec(&test, QStringList{app.applicationName(), "independentShell"});
    if (test.panes.size() == 4 && test.panes.first() == "--recovery-focus")
        return QTest::qExec(&test, QStringList{app.applicationName(), "recoveryFocus"});
    if (test.panes.size() == 4 && test.panes.first() == "--saved-output")
        return QTest::qExec(&test, QStringList{app.applicationName(), "savedOutput"});
    if (test.panes.size() == 2 && test.panes.first() == "--recovery-file")
        return QTest::qExec(&test, QStringList{app.applicationName(), "recoveryFile"});
    if (test.panes.size() == 5 && test.panes.first() == "--cold-removal")
        return QTest::qExec(&test, QStringList{app.applicationName(), "coldRemoval"});
    if (test.panes.size() == 7 && test.panes.first() == "--interrupted") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "interruptedLayout"});
    }
    if (test.panes.size() == 3 && test.panes.first() == "--sizing") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "independentSizing"});
    }
    if (test.panes.size() == 3 && test.panes.first() == "--reconnect") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "reconnectOriginal"});
    }
    if (test.panes.size() == 4 && test.panes.first() == "--external-transfer") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "externalTransfer"});
    }
    if (test.panes.size() == 4 && test.panes.first() == "--transfer") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "transferPane"});
    }
    if (test.panes.size() == 2 && test.panes.first() == "--float")
        return QTest::qExec(&test, QStringList{app.applicationName(), "soleFloat"});
    if (test.panes.size() == 4 && test.panes.first() == "--float") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "floatingPanes"});
    }
    if ((test.panes.size() == 2 || test.panes.size() == 4) && test.panes.first() == "--minimize") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "minimizedPanes"});
    }
    if (test.panes.size() == 4 && test.panes.first() == "--stacked") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "stackedPanes"});
    }
    if (test.panes.size() == 3 && test.panes.first() == "--space-visits")
        return QTest::qExec(&test, QStringList{app.applicationName(), "spaceVisits"});
    if (test.panes.size() == 2 && test.panes.first() == "--rail")
        return QTest::qExec(&test, QStringList{app.applicationName(), "privateRail"});
    if (test.panes.size() == 4 && test.panes.first() == "--titles") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "tabTitles"});
    }
    if (test.panes.size() == 7 && test.panes.first() == "--group-park") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "groupPark"});
    }
    if (test.panes.size() == 4 && test.panes.first() == "--background-park")
        return QTest::qExec(&test, QStringList{app.applicationName(), "backgroundPark"});
    if (test.panes.size() == 2 && test.panes.first() == "--tab-edges")
        return QTest::qExec(&test, QStringList{app.applicationName(), "tabEdges"});
    if (test.panes.size() == 2 && test.panes.first() == "--cursor-motion")
        return QTest::qExec(&test, QStringList{app.applicationName(), "cursorMotion"});
    if (test.panes.size() == 2 && test.panes.first() == "--workspace-settings")
        return QTest::qExec(&test, QStringList{app.applicationName(), "workspaceSettings"});
    if (test.panes.size() == 2 && test.panes.first() == "--recovery-editor")
        return QTest::qExec(&test, QStringList{app.applicationName(), "recoveryEditor"});
    if (test.panes.size() == 2 && test.panes.first() == "--quiet-chrome")
        return QTest::qExec(&test, QStringList{app.applicationName(), "quietChrome"});
    if (test.panes.size() == 2 && test.panes.first() == "--tab-editor")
        return QTest::qExec(&test, QStringList{app.applicationName(), "tabEditor"});
    if (test.panes.size() == 2 && test.panes.first() == "--tab-pins")
        return QTest::qExec(&test, QStringList{app.applicationName(), "tabPins"});
    if (test.panes.size() == 4 && test.panes.first() == "--tab-positions")
        return QTest::qExec(&test, QStringList{app.applicationName(), "tabPositions"});
    if (test.panes.size() == 3 && test.panes.first() == "--changing-drag") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "changingDrag"});
    }
    if (test.panes.size() == 3 && test.panes.first() == "--more") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "moreTabs"});
    }
    if (test.panes.size() == 2 && test.panes.first() == "--overflow") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "tabOverflow"});
    }
    if (test.panes.size() == 2 && test.panes.first() == "--guide")
        return QTest::qExec(&test, QStringList{app.applicationName(), "firstUse"});
    if (test.panes.size() == 2 && test.panes.first() == "--safe-keys")
        return QTest::qExec(&test, QStringList{app.applicationName(), "safeKeys"});
    if (test.panes.size() == 3 && test.panes.first() == "--reset-key")
        return QTest::qExec(&test, QStringList{app.applicationName(), "resetShortcut"});
    if (test.panes.size() == 2 && test.panes.first() == "--shortcuts")
        return QTest::qExec(&test, QStringList{app.applicationName(), "shortcutImport"});
    if (test.panes.size() == 2 && test.panes.first() == "--import-settings")
        return QTest::qExec(&test, QStringList{app.applicationName(), "importSettings"});
    if (test.panes.size() == 2 && test.panes.first() == "--customize")
        return QTest::qExec(&test, QStringList{app.applicationName(), "customize"});
    if (test.panes.size() == 2 && test.panes.first() == "--appearance")
        return QTest::qExec(&test, QStringList{app.applicationName(), "appearance"});
    if (test.panes == QStringList{"--scenes"})
        return QTest::qExec(&test, QStringList{app.applicationName(), "paletteContrast", "scenes"});
    if (test.panes.size() == 2 && test.panes.first() == "--setups")
        return QTest::qExec(&test, QStringList{app.applicationName(), "compareSetups"});
    if (test.panes.size() == 2 && test.panes.first() == "--profile-conflict")
        return QTest::qExec(&test, QStringList{app.applicationName(), "profileConflict"});
    if (test.panes.size() == 2 && test.panes.first() == "--reload")
        return QTest::qExec(&test, QStringList{app.applicationName(), "profileReload"});
    if ((test.panes.size() == 1 || test.panes.size() == 2) && test.panes.first() == "--temporary")
        return QTest::qExec(&test, QStringList{app.applicationName(), "temporaryShell"});
    if (test.panes.size() == 6 && test.panes.first() == "--split-existing") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "splitExisting"});
    }
    if (test.panes.size() == 3 && test.panes.first() == "--split-window")
        return QTest::qExec(&test, QStringList{app.applicationName(), "splitWindow"});
    if (test.panes.size() == 2 && test.panes.first() == "--split-shares")
        return QTest::qExec(&test, QStringList{app.applicationName(), "splitShares"});
    if (test.panes.size() == 2 && test.panes.first() == "--lists")
        return QTest::qExec(&test, QStringList{app.applicationName(), "scopedListNavigation"});
    if (test.panes.size() == 2 && test.panes.first() == "--watch-activity")
        return QTest::qExec(&test, QStringList{app.applicationName(), "watchActivityEvents"});
    if (test.panes.size() == 4 && test.panes.first() == "--linked-activity")
        return QTest::qExec(&test, QStringList{app.applicationName(), "linkedActivity"});
    if (test.panes.size() == 6 && test.panes.first() == "--activity")
        return QTest::qExec(&test, QStringList{app.applicationName(), "programActivity"});
    if (test.panes.size() == 4 && test.panes.first() == "--observer")
        return QTest::qExec(&test, QStringList{app.applicationName(), "separateObserver"});
    if (test.panes.size() == 3 && test.panes.first() == "--build-warning")
        return QTest::qExec(&test, QStringList{app.applicationName(), "buildWarning"});
    if (test.panes.size() == 3 && test.panes.first() == "--grouped-recovery")
        return QTest::qExec(&test, QStringList{app.applicationName(), "groupedRecovery"});
    if (test.panes.size() == 3 && test.panes.first() == "--owner-loss")
        return QTest::qExec(&test, QStringList{app.applicationName(), "interruptedOwner"});
    if (test.panes.size() == 3 && test.panes.first() == "--managed-resources")
        return QTest::qExec(&test, QStringList{app.applicationName(), "managedResources"});
    if (test.panes.size() == 3 && test.panes.first() == "--build-resources")
        return QTest::qExec(&test, QStringList{app.applicationName(), "buildResources"});
    if (test.panes.size() == 6 && test.panes.first() == "--resource-overview")
        return QTest::qExec(&test, QStringList{app.applicationName(), "memoryEvidence", "pressureEpisodes", "resourceComparison"});
    if (test.panes.size() == 4 && test.panes.first() == "--output-search")
        return QTest::qExec(&test, QStringList{app.applicationName(), "outputSearch"});
    if (test.panes.size() == 6 && test.panes.first() == "--processes")
        return QTest::qExec(&test, QStringList{app.applicationName(), "processSearch"});
    if (test.panes.size() == 2 && test.panes.first() == "--plain-history")
        return QTest::qExec(&test, QStringList{app.applicationName(), "plainHistory"});
    if ((test.panes.size() == 3 && test.panes.first() == "--map-size") ||
        ((test.panes.size() == 3 || test.panes.size() == 4) && test.panes.first() == "--map"))
        return QTest::qExec(&test, QStringList{app.applicationName(), "sessionMap"});
    if (test.panes.size() == 4 && test.panes.first() == "--gents-reply")
        return QTest::qExec(&test, QStringList{app.applicationName(), "gentsReply"});
    if (test.panes.size() == 8 && test.panes.first() == "--gents-origin")
        return QTest::qExec(&test, QStringList{app.applicationName(), "questionTasks"});
    if (test.panes.size() == 4 && test.panes.first() == "--gents-oldest")
        return QTest::qExec(&test, QStringList{app.applicationName(), "gentsOldest"});
    if (test.panes.size() == 6 && test.panes.first() == "--gents-inbox")
        return QTest::qExec(&test, QStringList{app.applicationName(), "gentsInbox"});
    if ((test.panes.size() == 6 && test.panes.first() == "--gents-questions") ||
        (test.panes.size() == 4 && test.panes.first() == "--gents-answered"))
        return QTest::qExec(&test, QStringList{app.applicationName(), "gentsQuestions"});
    if (test.panes.size() == 7 && test.panes.first() == "--linked-recovery")
        return QTest::qExec(&test, QStringList{app.applicationName(), "linkedRecovery"});
    if (test.panes.size() == 5 && test.panes.first() == "--gents-updates")
        return QTest::qExec(&test, QStringList{app.applicationName(), "gentsUpdates"});
    if (test.panes.size() == 5 && test.panes.first() == "--gents-reading")
        return QTest::qExec(&test, QStringList{app.applicationName(), "gentsReading"});
    if (test.panes.size() == 7 && test.panes.first() == "--gents-queue")
        return QTest::qExec(&test, QStringList{app.applicationName(), "gentsQueue"});
    if (test.panes.size() == 3 && test.panes.first() == "--gents-move")
        return QTest::qExec(&test, QStringList{app.applicationName(), "gentsMove"});
    if ((test.panes.size() == 2 || test.panes.size() == 3) && test.panes.first() == "--gents")
        return QTest::qExec(&test, QStringList{app.applicationName(), "gentsSessions"});
    if (test.panes.size() == 3 && (test.panes.first() == "--explain-action" || test.panes.first() == "--explain-empty"))
        return QTest::qExec(&test, QStringList{app.applicationName(), "explainAction"});
    if (test.panes.size() == 3 && test.panes.first() == "--methods")
        return QTest::qExec(&test, QStringList{app.applicationName(), "showMethods"});
    if (test.panes.size() == 3 && test.panes.first() == "--older-keeper")
        return QTest::qExec(&test, QStringList{app.applicationName(), "olderKeeper"});
    if (test.panes.size() == 2 && test.panes.first() == "--images")
        return QTest::qExec(&test, QStringList{app.applicationName(), "inlineImages"});
    if (test.panes.size() == 2 && test.panes.first() == "--maintain")
        return QTest::qExec(&test, QStringList{app.applicationName(), "terminalMaintenance"});
    if (test.panes.size() == 2 && test.panes.first() == "--mouse")
        return QTest::qExec(&test, QStringList{app.applicationName(), "mouseReporting"});
    if (test.panes.size() == 2 && test.panes.first() == "--protocol-keys")
        return QTest::qExec(&test, QStringList{app.applicationName(), "negotiatedKeys"});
    if (test.panes.size() == 2 && test.panes.first() == "--rectangle")
        return QTest::qExec(&test, QStringList{app.applicationName(), "cellRectangles"});
    if (test.panes.size() == 2 && test.panes.first() == "--capture")
        return QTest::qExec(&test, QStringList{app.applicationName(), "captureScopes"});
    if (test.panes.size() == 2 && test.panes.first() == "--links")
        return QTest::qExec(&test, QStringList{app.applicationName(), "inspectLinks"});
    if (test.panes.size() == 2 && test.panes.first() == "--motions")
        return QTest::qExec(&test, QStringList{app.applicationName(), "keyboardCopy"});
    if (test.panes.size() == 2 && test.panes.first() == "--selection")
        return QTest::qExec(&test, QStringList{app.applicationName(), "logicalSelection"});
    if (test.panes.size() == 2 && test.panes.first() == "--find")
        return QTest::qExec(&test, QStringList{app.applicationName(), "terminalFind"});
    if (test.panes.size() == 3 && test.panes.first() == "--due")
        return QTest::qExec(&test, QStringList{app.applicationName(), "reviewThreshold"});
    if (test.panes.size() == 4 && test.panes.first() == "--shelf") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "shelfRecovery"});
    }
    if (test.panes.size() == 4 && test.panes.first() == "--emergency") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "emergencyStop"});
    }
    if (test.panes.size() == 4 && test.panes.first() == "--remove") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "removeSplit"});
    }
    if (test.panes.size() == 2 && test.panes.first() == "--build-gate")
        return QTest::qExec(&test, QStringList{app.applicationName(), "buildAdmission"});
    if (test.panes.size() == 4 && test.panes.first() == "--pressure-stop")
        return QTest::qExec(&test, QStringList{app.applicationName(), "pressureStop"});
    if (test.panes.size() == 5 && test.panes.first() == "--stop") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "stopJob"});
    }
    if (test.panes.size() == 6 && test.panes.first() == "--end") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "shelfEnd"});
    }
    if (test.panes.size() == 3 && test.panes.first() == "--grip") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "directPlacement"});
    }
    if (test.panes.size() == 4 && test.panes.first() == "--arrange") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "rearrangeExisting"});
    }
    if (test.panes.size() == 5 && test.panes.first() == "--bindings") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "terminalBindings"});
    }
    if (test.panes.size() == 5 && test.panes.first() == "--held-return")
        return QTest::qExec(&test, QStringList{app.applicationName(), "heldReturn"});
    if (test.panes.size() == 4 && test.panes.first() == "--history-swipes")
        return QTest::qExec(&test, QStringList{app.applicationName(), "historySwipes"});
    if (test.panes.size() == 2 && test.panes.first() == "--search-place")
        return QTest::qExec(&test, QStringList{app.applicationName(), "searchReturnPlace"});
    if (test.panes.size() == 5 && test.panes.first() == "--search") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "taskNavigation"});
    }
    if (test.panes.size() >= 6 && test.panes.first() == "--originals")
        return QTest::qExec(&test, QStringList{app.applicationName(), "projectOriginals"});
    if (test.panes.size() == 4 && test.panes.first() == "--worktrees")
        return QTest::qExec(&test, QStringList{app.applicationName(), "registeredWorktrees"});
    if (test.panes.size() == 2 && test.panes.first() == "--projects")
        return QTest::qExec(&test, QStringList{app.applicationName(), "projectAdoption"});
    if ((test.panes.size() == 1 || test.panes.size() == 3) && test.panes.first() == "--space-launcher")
        return QTest::qExec(&test, QStringList{app.applicationName(), "spaceLauncher"});
    if (test.panes.size() == 2 && test.panes.first() == "--startup")
        return QTest::qExec(&test, QStringList{app.applicationName(), "spaceStartup"});
    if (test.panes.size() == 3 && test.panes.first() == "--transfer") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "dragTabToSpace"});
    }
    if (test.panes.size() == 5 && test.panes.first() == "--move-selected") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "moveSelectedTabs"});
    }
    if (test.panes.size() == 3 && test.panes.first() == "--spaces") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "spaceNavigation"});
    }
    if (test.panes.size() == 2 && test.panes.first() == "--watch")
        return QTest::qExec(&test, QStringList{app.applicationName(), "liveMembership"});
    if (test.panes.size() == 3 && test.panes.first() == "--shelf-motion") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "shelfMotion"});
    }
    if (test.panes.size() == 3 && test.panes.first() == "--park") {
        test.panes.removeFirst();
        return QTest::qExec(&test, QStringList{app.applicationName(), "parkAndRecover"});
    }
    if (test.panes == QStringList{"--profile"} && !qEnvironmentVariableIsEmpty("XDG_CONFIG_HOME"))
        return QTest::qExec(&test, QStringList{app.applicationName(), "profileReview"});
    if (test.panes.size() == 2 && test.panes.first() == "--storage") {
        test.sibling = test.panes.last();
        return QTest::qExec(&test, QStringList{app.applicationName(), "blockedStorage"});
    }
    if (test.panes.size() != 5 || QSet<QString>(test.panes.cbegin(), test.panes.cend()).size() != 5) {
        qCritical("Usage: gentrix-qt-test PANE_A PANE_B RIGHT_OF_A MODE_PROBE BASH");
        return 2;
    }
    test.shell = test.panes.takeLast();
    test.probe = test.panes.takeLast();
    test.sibling = test.panes.takeLast();
    return QTest::qExec(&test, QStringList{app.applicationName(), "nativePath", "styleAndModePath", "readlinePaste", "workspacePath"});
}

#include "live_test.moc"
