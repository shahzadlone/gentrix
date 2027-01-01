#pragma once

#include "desk.h"
#include "scene.h"

#include <QComboBox>

#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QProcess>
#include <QPushButton>
#include <QRadioButton>
#include <QScrollArea>
#include <QScrollBar>
#include <QSysInfo>
#include <QtTest>

inline void powerTest(const QString &pane)
{
    const auto query = [](const QStringList &args) {
        QProcess client;
        client.start(QCoreApplication::applicationDirPath() + "/gentrix", args);
        if (!client.waitForFinished(3000) || client.exitCode()) return QJsonObject{};
        return QJsonDocument::fromJson(client.readAllStandardOutput()).object();
    };
    const auto address = query({"address", pane});
    const auto target = address["target"].toObject(), owner = target["instance"].toObject();
    const auto run = target["run"].toString();
    QCOMPARE(target["pane"].toString(), pane);
    QVERIFY(!run.isEmpty() && !owner.isEmpty());
    const auto power = [&] { return query({"power", "--instance", owner["boot"].toString(), owner["keeper"].toString()}); };
    const auto modal = [] { return QApplication::activeModalWidget(); };
    auto desk = makeDesk({}, false);
    desk->show();
    QVERIFY(QTest::qWaitForWindowActive(desk.get()));
    QTRY_VERIFY(desk->findChild<QWidget *>(pane));
    auto *settings = desk->findChild<QPushButton *>("profileSettings");
    QVERIFY(settings && settings->isEnabled());
    settings->click();
    QTRY_VERIFY(modal() && modal()->objectName() == "profileDialog");
    auto *profile = modal();
    auto *open = profile->findChild<QPushButton *>("profilePower");
    QVERIFY(open && open->isVisible());
    QTest::mouseClick(open, Qt::LeftButton);
    QTRY_VERIFY(modal() && modal()->objectName() == "powerDialog");
    auto *dialog = modal();
    auto *active = dialog->findChild<QRadioButton *>("powerActive");
    auto *state = dialog->findChild<QLabel *>("powerState");
    QTRY_VERIFY(active && active->isEnabled());
    QVERIFY(dialog->findChild<QRadioButton *>("powerNever")->isChecked());
    QVERIFY(state->text().contains("Never") && state->text().contains("Default") && state->text().contains("Revision 0"));
    QVERIFY(!dialog->findChild<QPushButton *>("powerApply")->isEnabled());
    auto *rendering = dialog->findChild<QComboBox *>("powerRendering");
    auto *effect = dialog->findChild<QLabel *>("powerRenderingEffect");
    auto *scene = desk->findChild<DeskScene *>("deskScene", Qt::FindDirectChildrenOnly);
    QVERIFY(rendering && effect && scene);
    QCOMPARE(rendering->currentText(), "Balanced");
    QVERIFY(effect->text().contains("4 updates/s"));
    QTest::keyClick(rendering, Qt::Key_Up);
    QCOMPARE(rendering->currentText(), "Battery");
    QCOMPARE(scene->effectiveMotion(), "Still");
    QVERIFY(!scene->pointerShadow() && !scene->caretEcho());
    QCOMPARE(scene->hiddenInterval(), 1000);
    QVERIFY(!dialog->findChild<QPushButton *>("powerApply")->isEnabled());
    QTest::keyClick(active, Qt::Key_Space);
    QVERIFY(dialog->findChild<QPushButton *>("powerApply")->isEnabled());
    QTest::keyClick(dialog, Qt::Key_Escape);
    QTRY_COMPARE(modal(), profile);
    QCOMPARE(power()["power"].toObject()["revision"].toString(), "0");

    QTest::mouseClick(open, Qt::LeftButton);
    QTRY_VERIFY(modal() && modal()->objectName() == "powerDialog");
    dialog = modal();
    active = dialog->findChild<QRadioButton *>("powerActive");
    auto *continuous = dialog->findChild<QRadioButton *>("powerContinuous");
    auto *never = dialog->findChild<QRadioButton *>("powerNever");
    auto *apply = dialog->findChild<QPushButton *>("powerApply");
    auto *refresh = dialog->findChild<QPushButton *>("powerRefresh");
    state = dialog->findChild<QLabel *>("powerState");
    QTRY_VERIFY(active->isEnabled());
    rendering = dialog->findChild<QComboBox *>("powerRendering");
    effect = dialog->findChild<QLabel *>("powerRenderingEffect");
    QCOMPARE(rendering->currentText(), "Battery");
    QTest::keyClick(rendering, Qt::Key_End);
    QCOMPARE(rendering->currentText(), "Performance");
    QVERIFY(effect->text().contains("8 updates/s"));
    QCOMPARE(scene->hiddenInterval(), 125);
    scene->setMemoryPressure(true);
    QVERIFY(effect->text().contains("Memory pressure"));
    QCOMPARE(scene->hiddenInterval(), 1000);
    QCOMPARE(rendering->currentText(), "Performance");
    scene->setMemoryPressure(false);
    QCOMPARE(scene->hiddenInterval(), 125);
    QVERIFY(effect->text().contains("8 updates/s"));
    QVERIFY(!apply->isEnabled());
    const auto identity = dialog->findChild<QLabel *>("powerOwner")->text();
    QVERIFY(identity.contains(QSysInfo::machineHostName()) && identity.contains(owner["keeper"].toString()) &&
            identity.contains(owner["boot"].toString()));
    const auto task = dialog->findChild<QLabel *>("powerTask")->text();
    QVERIFY(task.contains(run) && task.contains(address["task"].toString()));
    const auto normal = dialog->size();
    dialog->resize(400, 380);
    auto *scroll = dialog->findChild<QScrollArea *>();
    QTRY_VERIFY(dialog->width() <= 400 && scroll->verticalScrollBar()->maximum() > 0);
    QVERIFY(dialog->rect().contains(apply->mapTo(dialog, apply->rect().bottomRight())));
    dialog->resize(normal);
    QTest::keyClick(active, Qt::Key_Space);
    // Both choices permit Apply. A held press cannot approve a round trip.
    QTest::mousePress(apply, Qt::LeftButton);
    continuous->click();
    active->click();
    QTest::mouseRelease(apply, Qt::LeftButton);
    QVERIFY(apply->isEnabled() && active->isChecked());
    QTest::mouseClick(apply, Qt::LeftButton);
    QTRY_VERIFY(refresh->isEnabled() && state->text().contains("Revision 1"));
    QVERIFY(state->text().contains("During active work") && state->text().contains(run));
    const auto held = power();
    QCOMPARE(held["instance"].toObject(), owner);
    QCOMPARE(held["power"].toObject()["mode"].toObject()["active"].toObject(), target);
    const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
    if (!capture.isEmpty()) QVERIFY(dialog->grab().save(capture + ".power.png", "PNG"));
    QTest::keyClick(continuous, Qt::Key_Space);
    QTest::keyClick(apply, Qt::Key_Space);
    QTRY_VERIFY(refresh->isEnabled() && state->text().contains("Revision 2"));
    QCOMPARE(power()["power"].toObject()["mode"].toString(), "continuous");
    QTest::keyClick(never, Qt::Key_Space);
    QTest::keyClick(apply, Qt::Key_Space);
    QTRY_VERIFY(refresh->isEnabled() && state->text().contains("Revision 3"));
    QVERIFY(never->isChecked() && !apply->isEnabled());
    QTest::keyClick(dialog, Qt::Key_Escape);
    QTRY_COMPARE(modal(), profile);
    QTest::keyClick(profile, Qt::Key_Escape);
    QTRY_VERIFY(!modal());

    auto observer = makeDesk({}, true);
    observer->show();
    QVERIFY(QTest::qWaitForWindowActive(observer.get()));
    auto *inspect = observer->findChild<QPushButton *>("observePower");
    QTRY_VERIFY(inspect && inspect->isEnabled());
    QVERIFY(!observer->findChild<QPushButton *>("profileSettings"));
    inspect->click();
    QTRY_VERIFY(modal() && modal()->objectName() == "powerDialog");
    dialog = modal();
    state = dialog->findChild<QLabel *>("powerState");
    QTRY_VERIFY(state->text().contains("Revision 3"));
    QVERIFY(state->text().contains("Never") && state->text().contains("Selected"));
    QVERIFY(dialog->findChild<QLabel *>("powerOwner")->text().contains("Read-only"));
    QVERIFY(!dialog->findChild<QPushButton *>("powerApply") && !dialog->findChild<QRadioButton *>());
    rendering = dialog->findChild<QComboBox *>("powerRendering");
    QCOMPARE(rendering->currentText(), "Balanced");
    QTest::keyClick(rendering, Qt::Key_Up);
    QCOMPARE(observer->findChild<DeskScene *>("deskScene")->hiddenInterval(), 1000);
    QCOMPARE(scene->hiddenInterval(), 125);
    QCOMPARE(power()["power"].toObject()["revision"].toString(), "3");
    QTest::keyClick(dialog, Qt::Key_Escape);
    QTRY_VERIFY(!modal());
}
