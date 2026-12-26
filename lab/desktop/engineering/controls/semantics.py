"""Can the assistive API find and operate native controls without pointer input?"""

from time import sleep

import dbus
from PIL import ImageChops, ImageStat

from adaptation.access.observer import scan
from input.probe import AT


def actions(nodes, term):
    found = []
    for n in nodes.values():
        if n.defunct or term not in n.name.casefold():
            continue
        control = dbus.Interface(n.obj, AT + "Action")
        try:
            count = n.obj.Get(
                AT + "Action",
                "NActions",
                dbus_interface=dbus.PROPERTIES_IFACE,
                timeout=1,
            )
            for i in range(count):
                which = str(control.GetName(i, timeout=1)).casefold()
                if (
                    which in ("press", "click", "activate", "push", "default", "toggle")
                    or count == 1
                ):
                    found.append((control, i))
                    break
        except dbus.DBusException:
            continue
    return found


def activate(nodes, label):
    candidates = actions(nodes, label)
    if len(candidates) != 1:
        return "multiple" if candidates else "unavailable"
    target, index = candidates[0]
    try:
        return "accepted" if target.DoAction(index, timeout=2) else "declined"
    except dbus.DBusException:
        return "error"


def difference(a, b):
    return round(
        max(
            ImageStat.Stat(ImageChops.difference(a, b).crop((220, 72, 1000, 540))).mean
        ),
        4,
    )


def inspect_controls(bus, host):
    # Discover both states afresh: retaining an obsolete object across park
    # can turn a valid recovery into an unrelated second activation.
    sleep(0.55)
    nodes, missing = scan(bus)
    row = {"nodes": len(nodes), "missing": missing, "actions": [], "labels": []}
    for label in ("inbox", "resize", "park"):
        if any(label in n.name.casefold() for n in nodes.values()):
            row["labels"].append(label)
        if actions(nodes, label):
            row["actions"].append(label)
    initial = host.capture()
    row["park"] = activate(nodes, "park")
    if row["park"] == "accepted":
        sleep(0.35)
        row["changed"] = difference(initial, host.capture())
        current, miss = scan(bus)
        row["missing"] += miss
        row["recover"] = activate(current, "recover")
        if row["recover"] == "accepted":
            sleep(0.35)
            row["return"] = difference(initial, host.capture())
    return row
