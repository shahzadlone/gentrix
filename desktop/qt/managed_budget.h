#pragma once

#include <QCheckBox>
#include <QGridLayout>
#include <QJsonObject>
#include <QLabel>
#include <QLineEdit>
#include <QPushButton>
#include <QVBoxLayout>
#include <limits>

// Editing limits always revokes the previous review. No limits are selected
// implicitly, including when the previous task ran in a managed scope.
class ManagedBudgetEditor final : public QWidget {
public:
    template<class Changed> ManagedBudgetEditor(QPushButton *review, Changed changed)
    {
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(0, 0, 0, 0);
        managed->setObjectName("folderManaged");
        box->addWidget(managed);
        auto *limits = new QWidget;
        auto *grid = new QGridLayout(limits);
        grid->setContentsMargins(0, 0, 0, 0);
        int column = 0;
        const auto field = [&](QLineEdit *entry, const QString &name, const QString &label) {
            entry->setObjectName(name);
            entry->setAccessibleName(label);
            auto *title = new QLabel(label);
            title->setBuddy(entry);
            grid->addWidget(title, 0, column);
            grid->addWidget(entry, 1, column++);
            connect(entry, &QLineEdit::textChanged, this, changed);
            connect(entry, &QLineEdit::returnPressed, review, &QPushButton::click);
        };
        field(high, "folderHigh", "Reclaim at (MiB)");
        field(maximum, "folderMax", "Memory limit (MiB)");
        field(swap, "folderSwap", "Swap limit (MiB)");
        auto *warning = new QLabel("The shell and its children share the limits. Hitting the cap can end work. "
                                   "Zero disables swap. Requires user systemd and cgroup v2. No uncapped fallback.");
        warning->setObjectName("folderBudgetWarning");
        warning->setWordWrap(true);
        grid->addWidget(warning, 2, 0, 1, 3);
        limits->hide();
        box->addWidget(limits);
        connect(managed, &QCheckBox::toggled, limits, &QWidget::setVisible);
        connect(managed, &QCheckBox::toggled, this, changed);
    }

    void requireLimits()
    {
        managed->setChecked(true);
        managed->hide();
        high->setFocus();
    }
    bool limited() const { return managed->isChecked(); }
    bool valid() const { return !limited() || !requested().isEmpty(); }
    static QString guidance()
    {
        return "Use whole MiB without leading zeros. Reclaim must be positive and below the memory limit. Swap may be zero.";
    }
    QStringList options() const
    {
        if (!limited()) return {};
        return {"--managed", high->text(), maximum->text(), swap->text()};
    }
    bool matches(const QJsonObject &plan) const
    {
        return limited() ? plan["budget"] == requested() : !plan.contains("budget");
    }
private:
    QJsonObject requested() const
    {
        const auto mib = [](QLineEdit *entry) -> qint64 {
            bool ok = false;
            const auto value = entry->text().toLongLong(&ok);
            if (!ok || value < 0 || value > (std::numeric_limits<qint64>::max() >> 20) ||
                QString::number(value) != entry->text()) return -1;
            return value << 20;
        };
        const auto start = mib(high), cap = mib(maximum), swapCap = mib(swap);
        if (start <= 0 || start >= cap || swapCap < 0) return {};
        return {{"high", QString::number(start)}, {"max", QString::number(cap)}, {"swap", QString::number(swapCap)}};
    }
    QCheckBox *managed = new QCheckBox("Limit memory for this shell and its children");
    QLineEdit *high = new QLineEdit("512"), *maximum = new QLineEdit("768"), *swap = new QLineEdit("64");
};

// The CLI returns exact byte counts as decimal strings, including zero swap.
inline QString managedBudgetText(const QJsonObject &budget)
{
    const auto mib = [&budget](const char *key) {
        return QString::number(budget[key].toString().toULongLong() >> 20);
    };
    return QString("Managed shell · Reclaim %1 MiB · Limit %2 MiB · Swap limit %3 MiB\n"
                   "Separate terminal owner. No uncapped fallback.")
        .arg(mib("high"), mib("max"), mib("swap"));
}
