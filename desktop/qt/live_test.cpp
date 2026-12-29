#include "desk.h"

#include <QAccessible>
#include <QClipboard>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTextBlock>
#include <QtTest>

// Two fresh, echoing /bin/cat PTYs on disposable private services. A newline
// makes cat itself return the composed line, not just the line discipline.
class LiveTest final : public QObject {
    Q_OBJECT
public:
    QStringList panes;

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
};

int main(int argc, char **argv)
{
    QApplication app(argc, argv);
    LiveTest test;
    test.panes = app.arguments().mid(1);
    if (test.panes.size() != 2 || test.panes[0] == test.panes[1]) {
        qCritical("Usage: gentrix-qt-test PANE_A PANE_B (two fresh disposable /bin/cat jobs)");
        return 2;
    }
    return QTest::qExec(&test, 1, argv);
}

#include "live_test.moc"
