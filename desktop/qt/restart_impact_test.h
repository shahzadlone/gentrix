#pragma once

#include "desk.h"

#include <QClipboard>
#include <QFile>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QProcess>
#include <QPushButton>
#include <QScrollBar>
#include <QTabWidget>
#include <QTreeWidget>
#include <QtTest>

inline void restartImpactTest(const QStringList &panes)
{
    const auto modal = [] { return QApplication::activeModalWidget(); };
    const auto address = [&](int i) { return QJsonDocument::fromJson(panes[i].toUtf8()).object(); };
    const auto home = address(1)["target"].toObject();
    const auto pane = home["pane"].toString();
    auto desk = makeDesk({}, false);
    desk->show();
    QVERIFY(QTest::qWaitForWindowActive(desk.get()));
    QTRY_VERIFY(desk->findChild<QWidget *>(pane));
    auto *terminal = desk->findChild<QWidget *>(pane)->findChild<QPlainTextEdit *>();
    QTRY_VERIFY(terminal && terminal->testAttribute(Qt::WA_InputMethodEnabled));
    terminal->setFocus();
    QTest::keyClicks(terminal, "echo impact-secret-draft");
    QTRY_VERIFY(terminal->toPlainText().contains("impact-secret-draft"));
    QApplication::clipboard()->setText("untouched");

    desk->findChild<QPushButton *>("profileSettings")->click();
    QTRY_VERIFY(modal() && modal()->objectName() == "profileDialog");
    auto *profile = modal();
    profile->findChild<QPushButton *>("dataHealth")->click();
    QTRY_VERIFY(modal() && modal()->objectName() == "healthDialog");
    auto *health = modal();
    auto *tabs = health->findChild<QTabWidget *>("healthPages");
    auto *report = health->findChild<QPlainTextEdit *>("healthReport");
    auto *open = health->findChild<QPushButton *>("healthImpact");
    QVERIFY(tabs && report && open);
    QTRY_VERIFY(!report->toPlainText().isEmpty());
    const auto redacted = report->toPlainText();
    for (int i = 0; i < tabs->count(); ++i)
        if (tabs->tabText(i) == "Runtime") tabs->setCurrentIndex(i);
    QCOMPARE(tabs->tabText(tabs->currentIndex()), "Runtime");
    QTRY_VERIFY(open->isVisible() && open->isEnabled());
    QTest::mouseClick(open, Qt::LeftButton);
    QTRY_VERIFY(modal() && modal()->objectName() == "restartImpact");
    auto *dialog = modal();
    auto *rows = dialog->findChild<QTreeWidget *>("impactRows");
    auto *filter = dialog->findChild<QLineEdit *>("impactFilter");
    auto *detail = dialog->findChild<QPlainTextEdit *>("impactDetail");
    auto *summary = dialog->findChild<QLabel *>("impactSummary");
    auto *status = dialog->findChild<QLabel *>("impactStatus");
    auto *refresh = dialog->findChild<QPushButton *>("impactRefresh");
    auto *close = dialog->findChild<QPushButton *>("impactClose");
    QVERIFY(rows && filter && detail && detail->isReadOnly() && summary && status && refresh && close);
    QTRY_VERIFY2(refresh->isEnabled() && rows->topLevelItemCount() == panes.size() - 1, qPrintable(status->text()));
    const auto target = [](QTreeWidgetItem *row) { return row ? row->data(0, Qt::UserRole).toJsonObject() : QJsonObject{}; };
    const auto selected = [&] { return target(rows->currentItem()); };
    QCOMPARE(rows->currentItem(), rows->topLevelItem(0));
    QVERIFY(rows->currentItem()->isSelected());
    QVERIFY(detail->toPlainText().contains(selected()["run"].toString()));

    if (panes.size() == 2) {
        QCOMPARE(selected(), home);
        puts("impact-ready");
        fflush(stdout);
        QTRY_VERIFY(QFile::exists("replacement"));
        refresh->click();
        QTRY_VERIFY(refresh->isEnabled());
        QVERIFY2(status->text().contains("Keeper changed") || status->text().contains("unavailable"), qPrintable(status->text()));
        QCOMPARE(rows->topLevelItemCount(), 0);
        QVERIFY(summary->text().isEmpty() && detail->toPlainText().isEmpty());
        QTest::keyClick(close, Qt::Key_Space);
        QTRY_COMPARE(modal(), health);
        return;
    }

    const auto worker = address(2), held = address(3);
    const auto other = worker["target"].toObject(), parked = held["target"].toObject();
    const auto rowFor = [&](const QJsonObject &id) -> QTreeWidgetItem * {
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = rows->topLevelItem(i);
            if (!row->isHidden() && target(row) == id) return row;
        }
        return nullptr;
    };
    QVERIFY(rowFor(home) && rowFor(other) && rowFor(parked));
    QVERIFY(summary->text().contains("3 of 3") && summary->text().contains("Parked: 1"));
    for (auto *label : dialog->findChildren<QLabel *>()) QVERIFY(!label->text().contains("impact-secret"));
    for (int i = 0; i < rows->topLevelItemCount(); ++i) {
        auto *row = rows->topLevelItem(i);
        rows->setCurrentItem(row);
        const auto text = detail->toPlainText();
        QVERIFY(text.contains(selected()["pane"].toString()) && text.contains(selected()["run"].toString()));
        QVERIFY(!text.contains("impact-secret") && !redacted.contains(selected()["run"].toString()));
        for (int col = 0; col < rows->columnCount(); ++col) {
            QVERIFY(!row->text(col).contains("impact-secret") && !row->toolTip(col).contains("impact-secret"));
            QVERIFY(!row->data(col, Qt::AccessibleDescriptionRole).toString().contains("impact-secret"));
        }
    }
    rows->setCurrentItem(rowFor(parked));
    QVERIFY(detail->toPlainText().contains("State: parked"));
    for (const auto *key : {"task", "tab", "space"}) QVERIFY(detail->toPlainText().contains(held[key].toString()));
    const auto capture = qEnvironmentVariable("GENTRIX_QT_CAPTURE");
    if (!capture.isEmpty()) QVERIFY(dialog->grab().save(capture + ".restart-impact.png", "PNG"));

    filter->setFocus();
    QTRY_VERIFY(filter->hasFocus());
    filter->setText("impact-secret");
    QVERIFY(!rowFor(home) && !rowFor(other) && !rowFor(parked) && detail->toPlainText().isEmpty());
    filter->setText("PaRkEd");
    QVERIFY(rowFor(parked) && !rowFor(home) && !rowFor(other));
    QCOMPARE(selected(), parked);
    // Change the query after dispatch. The incoming snapshot must use the
    // user's current text, not the filter that started the request.
    refresh->click();
    QVERIFY(!refresh->isEnabled());
    const auto fragment = other["run"].toString().mid(5, 18).toUpper();
    filter->setText(fragment);
    QTRY_VERIFY(refresh->isEnabled());
    QCOMPARE(filter->text(), fragment);
    QVERIFY(filter->hasFocus() && rowFor(other) && !rowFor(home) && !rowFor(parked));
    QCOMPARE(selected(), other);
    QVERIFY(detail->toPlainText().contains(other["run"].toString()));
    filter->setText(worker["space"].toString());
    QVERIFY(rowFor(other) && rowFor(parked) && !rowFor(home));
    filter->setText("OPEN");
    QVERIFY(rowFor(other) && rowFor(home) && !rowFor(parked));
    filter->clear();

    // Keep a non-first selection while reading a different, non-first row.
    rows->setCurrentItem(rows->topLevelItem(1));
    const auto reading = selected();
    oneVisibleRow(rows);
    rows->verticalScrollBar()->setValue(rows->verticalScrollBar()->maximum());
    const auto top = [&] { return target(rows->itemAt(1, 0)); };
    const auto anchor = top();
    QVERIFY(!anchor.isEmpty() && anchor != reading && anchor != target(rows->topLevelItem(0)));
    QTest::keyClick(filter, Qt::Key_F5);
    QVERIFY(!refresh->isEnabled());
    QTRY_VERIFY(refresh->isEnabled());
    QCOMPARE(selected(), reading);
    QCOMPARE(top(), anchor);
    QVERIFY(filter->hasFocus());

    rows->setCurrentItem(rowFor(parked));
    QCOMPARE(selected(), parked);
    QFile gate("release");
    QVERIFY(gate.open(QIODevice::WriteOnly));
    QCOMPARE(gate.write("finish\n"), 7);
    gate.close();
    QProcess wait;
    wait.start(QCoreApplication::applicationDirPath() + "/gentrix", {"wait", parked["pane"].toString(), "3"});
    QTRY_COMPARE(wait.state(), QProcess::NotRunning);
    QCOMPARE(wait.exitCode(), 0);
    const auto done = QJsonDocument::fromJson(wait.readAllStandardOutput()).object();
    QCOMPARE(done["target"].toObject(), parked);
    QCOMPARE(done["exit"].toInt(), 23);
    QVERIFY(done["eof"].toBool());
    QCOMPARE(selected(), parked);
    refresh->click();
    QTRY_VERIFY2(refresh->isEnabled() && rows->topLevelItemCount() == 2, qPrintable(status->text()));
    QVERIFY(rowFor(home) && rowFor(other) && !rowFor(parked));
    QVERIFY(summary->text().contains("2 of 3") && summary->text().contains("Parked: 0"));
    QVERIFY(!rows->currentItem() && rows->selectedItems().isEmpty() && detail->toPlainText().isEmpty());
    QTest::keyClick(filter, Qt::Key_Escape);
    QTRY_COMPARE(modal(), health);
    QCOMPARE(report->toPlainText(), redacted);
    QCOMPARE(QApplication::clipboard()->text(), "untouched");
    QTest::keyClick(health, Qt::Key_Escape);
    QTRY_COMPARE(modal(), profile);
    QTest::keyClick(profile, Qt::Key_Escape);
    QTRY_VERIFY(!modal());
    desk->activateWindow();
    QVERIFY(QTest::qWaitForWindowActive(desk.get()));
    terminal->setFocus();
    QTRY_VERIFY(terminal->hasFocus() && terminal->testAttribute(Qt::WA_InputMethodEnabled));
    QTest::keyClicks(terminal, "-kept > impact-proof");
    QTest::keyClick(terminal, Qt::Key_Return);
    QTRY_VERIFY(QFile::exists("impact-proof"));
}
