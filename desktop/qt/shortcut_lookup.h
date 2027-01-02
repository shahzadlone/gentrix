#pragma once
#include "keys.h"
#include <QJsonArray>

// Index the physical winners of one displayed keyboard, not displaced
// defaults. A source identifies the editable rule even if the user searched
// for its alternate prefix. An unavailable rule is inspectable, not callable.
struct ShortcutMatch {
    QString action, label, source;
    bool sequence = false;
};

class ShortcutLookup {
public:
    ShortcutLookup() = default;
    explicit ShortcutLookup(const QJsonObject &keyboard)
        : primary(keyboard["leader"].toString())
    {
        for (const auto &item : keyboard["rules"].toArray()) {
            const auto rule = item.toObject();
            const auto chord = rule["chord"].toString();
            const bool leaf = rule["afterLeader"].toBool();
            const ShortcutMatch trigger{rule["available"].toBool() ? rule["action"].toString() : QString(),
                                        shortcutLegend(chord), rule["source"].toString(), leaf};
            auto &table = leaf ? leaves : direct;
            table.insert(chord, trigger);
            const auto label = trigger.label.toLower();
            if (!label.isEmpty() && label != chord) table.insert(label, trigger);
        }
    }

    ShortcutMatch find(QString text) const
    {
        // An explicit arrow is a sequence even if it is unbound. With a
        // space, preserve ordinary multi-word filters such as “ctrl+a tab.rename”.
        text = text.simplified().toLower();
        const auto arrow = text.indexOf(QChar(0x2192));
        const auto at = arrow >= 0 ? arrow : text.indexOf(' ');
        if (at < 0) return direct.value(text);
        const ShortcutMatch unbound{{}, {}, {}, true};
        const auto prefix = text.left(at).trimmed();
        const auto key = text.mid(at + 1).trimmed();
        const bool portable = prefix == "leader";
        const auto first = direct.value(portable ? primary : prefix);
        if (first.action != "leader" && first.action != "leader.alternate")
            return arrow >= 0 ? unbound : ShortcutMatch{};
        const auto second = direct.value(key);
        const bool repeat = (portable && key == "leader") || first.source == second.source;
        if (!repeat && (second.action == "leader" || second.action == "leader.alternate"))
            return unbound;
        auto match = leaves.value(repeat ? primary : key);
        if (match.source.isEmpty()) {
            const bool chord = key.size() == 1 || (key.contains('+') && !key.contains(' '));
            return arrow >= 0 || repeat || chord ? unbound : ShortcutMatch{};
        }
        match.label = (portable ? QString("Leader") : first.label) + " → " + (repeat ? first.label : match.label);
        return match;
    }

private:
    QString primary;
    QHash<QString, ShortcutMatch> direct, leaves;
};
