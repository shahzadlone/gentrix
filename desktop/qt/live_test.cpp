#include "desk.h"

#include <QAccessible>
#include <QClipboard>
#include <QDialog>
#include <QDialogButtonBox>
#include <QFile>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QMenu>
#include <QSplitter>
#include <QTextBlock>
#include <QtTest>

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
        QCOMPARE(first->accessibleName(), panes[0]);
        QTest::keyClick(first, Qt::Key_End);
        auto *other = qobject_cast<QPushButton *>(QApplication::focusWidget());
        QVERIFY(other && !other->isChecked());
        QCOMPARE(other->accessibleName(), panes[1]);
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

    void workspacePath()
    {
        auto desk = makeDesk({}, false);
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
        auto *menu = [&]() -> QMenu * {
            for (auto *b : desk->findChildren<QPushButton *>())
                if (b->accessibleName() == "Split")
                    return b->menu();
            return nullptr;
        }();
        QVERIFY(menu);
        menu->popup(desk->mapToGlobal(QPoint(25, 25)));
        QTRY_COMPARE(menu->actions().size(), 4);
        auto *below = menu->actions().last();
        QCOMPARE(below->text(), QString("Host shell · below"));
        QTest::mouseClick(menu, Qt::LeftButton, Qt::NoModifier, menu->actionGeometry(below).center());
        QTRY_VERIFY(!menu->isVisible());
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
        // Offscreen has no window manager to reactivate the parent of a popup.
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
        QTest::keyClicks(child, "echo hello $GENTRIX_TASK");
        QTest::keyClick(child, Qt::Key_Return);
        QTRY_VERIFY(child->toPlainText().contains("\nhello " + ref + "\n"));
        QTest::keyClick(child, Qt::Key_W, Qt::ControlModifier | Qt::ShiftModifier);
        QVERIFY(!desk->isVisible());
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
        QVERIFY(disabled.contains("New tab") && disabled.contains("Split"));
        bool warning = false;
        for (auto *label : desk->findChildren<QLabel *>())
            warning |= label->isVisible() && label->text().contains("Private storage blocked (access)");
        QVERIFY(warning);
        auto *terminal = desk->findChild<QWidget *>(sibling)->findChild<QPlainTextEdit *>();
        QVERIFY(terminal);
        QTRY_VERIFY(terminal->testAttribute(Qt::WA_InputMethodEnabled));
        terminal->setFocus();
        QTest::keyClicks(terminal, "-live");
        QTRY_VERIFY(terminal->toPlainText().contains("right-side-live"));
        const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
        if (!capture.isEmpty())
            QVERIFY(desk->grab().save(capture + ".storage.png", "PNG"));
    }
};

int main(int argc, char **argv)
{
    QApplication app(argc, argv);
    LiveTest test;
    test.panes = app.arguments().mid(1);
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
