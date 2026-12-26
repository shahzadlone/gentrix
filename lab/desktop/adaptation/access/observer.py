"""Independent AT-SPI signal connection and uncached reads by sender/object path."""

import os
import re
from collections import Counter
from dataclasses import dataclass

import dbus
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib
from input.probe import AT, REGISTRY, Atspi


class Signals:
    """Drain the bus before each action and before walking the resulting tree."""

    def __init__(self):
        self.events = []
        self.bus = dbus.bus.BusConnection(
            os.environ["AT_SPI_BUS_ADDRESS"], mainloop=DBusGMainLoop()
        )
        self.bus.add_signal_receiver(
            self.record,
            dbus_interface=AT + "Event.Object",
            sender_keyword="sender",
            path_keyword="path",
            member_keyword="member",
        )
        obj = self.bus.get_object(REGISTRY[0], "/org/a11y/atspi/registry")
        registry = dbus.Interface(obj, REGISTRY[0])
        for name in (
            "property-change",
            "text-changed",
            "text-selection-changed",
            "text-caret-moved",
            "state-changed",
            "selection-changed",
            "active-descendant-changed",
            "children-changed",
        ):
            registry.RegisterEvent("object:" + name, [], "", timeout=2)
        assert (
            sum(
                sender == self.bus.get_unique_name()
                for sender, event in registry.GetRegisteredEvents(timeout=2)
            )
            == 8
        )

    def record(self, detail, first, *args, sender, path, member):
        kind = {
            "PropertyChange": "name" if detail == "accessible-name" else None,
            "StateChanged": str(detail)
            if first and detail in ("focused", "selected", "active")
            else None,
            "TextChanged": "text",
            "TextSelectionChanged": "range",
            "TextCaretMoved": "caret",
            "SelectionChanged": "selection",
            "ActiveDescendantChanged": "descendant",
            "ChildrenChanged": "children",
        }.get(member)
        if kind:
            self.events.append(((sender, path), kind))

    def drain(self):
        context = GLib.MainContext.default()
        while context.pending():
            context.iteration(False)
        events, self.events = self.events, []
        return events


def tally(events, ids=None):
    return Counter(kind for address, kind in events if ids is None or address in ids)


def prop(obj, interface, name):
    return obj.Get(
        AT + interface, name, dbus_interface=dbus.PROPERTIES_IFACE, timeout=1
    )


@dataclass
class Node:
    obj: object
    role: str
    focused: bool
    selected: bool
    defunct: bool
    showing: bool
    editable: bool
    name: str
    text: str | None

    def contains(self, phrase):
        pattern = r"\b" + re.escape(phrase) + r"\b"
        return any(
            re.search(pattern, " ".join(s.split()))
            for s in (self.name, self.text or "")
        )

    @property
    def reader(self):
        return dbus.Interface(self.obj, AT + "Text")

    def selection(self):
        if self.reader.GetNSelections(timeout=1):
            return list(map(int, self.reader.GetSelection(0, timeout=1)))
        return []

    def select(self, token, start, end):
        offset = self.text.index(token)
        lo, hi = offset + start, offset + end
        result = {"role": self.role, "editable": self.editable, "verified": False}
        try:
            if self.selection():
                reply = self.reader.SetSelection(0, lo, hi, timeout=1)
            else:
                reply = self.reader.AddSelection(lo, hi, timeout=1)
            result["accepted"] = bool(reply)
            result["verified"] = (
                self.selection() == [lo, hi]
                and self.reader.GetText(lo, hi, timeout=1) == token[start:end]
            )
        except dbus.DBusException as exc:
            result["error"] = exc.get_dbus_name().split(".")[-1]
        return result


def read_node(bus, address, pending=None):
    obj = bus.get_object(*address, introspect=False)
    access = dbus.Interface(obj, AT + "Accessible")
    if pending is not None:
        pending.extend(tuple(child) for child in access.GetChildren(timeout=1))
    flags = access.GetState(timeout=1)[0]
    interfaces = access.GetInterfaces(timeout=1)
    name = str(prop(obj, "Accessible", "Name"))
    text = (
        str(obj.GetText(0, -1, dbus_interface=AT + "Text", timeout=1))
        if AT + "Text" in interfaces
        else None
    )
    return Node(
        obj,
        Atspi.Role(int(access.GetRole(timeout=1))).value_nick,
        bool(flags & 1 << int(Atspi.StateType.FOCUSED)),
        bool(flags & 1 << int(Atspi.StateType.SELECTED)),
        bool(flags & 1 << int(Atspi.StateType.DEFUNCT)),
        bool(flags & 1 << int(Atspi.StateType.SHOWING)),
        AT + "EditableText" in interfaces,
        name,
        text,
    )


def scan(bus):
    pending = [REGISTRY]
    seen = set()
    nodes = {}
    missing = 0
    while pending:
        address = pending.pop()
        if address in seen:
            continue
        seen.add(address)
        try:
            node = read_node(bus, address, pending)
        except dbus.DBusException:
            if address == REGISTRY:
                raise
            missing += 1
        else:
            if address != REGISTRY:
                nodes[address] = node
    return nodes, missing


def retained(bus, addresses, tokens):
    counts = Counter()
    for address in addresses:
        try:
            node = read_node(bus, address)
        except dbus.DBusException:
            counts["unavailable"] += 1
        else:
            if any(node.contains(t) for t in tokens):
                counts["old"] += 1
                counts["defunct"] += int(node.defunct)
                counts["showing"] += int(node.showing)
                counts["role_" + node.role] += 1
            else:
                counts["changed"] += 1
    return counts
