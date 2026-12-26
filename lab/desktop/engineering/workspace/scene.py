"""Controller-rendered Gentrix workspace. No browser or desktop screenshots as input."""

from functools import lru_cache
from io import BytesIO
from unicodedata import east_asian_width
import subprocess as sp
from PIL import Image, ImageColor, ImageDraw, ImageFont
from session import HERE, TOOLS

DESIGN = HERE.parents[3] / "design"
SIZE = (1344, 900)
PALETTES = {
    "Source": (
        "#0b0b0b",
        "#141414",
        "#eaf0ee",
        "#a3ada9",
        "#3ce487",
        "#ffc677",
        "#ff9297",
    ),
    "Iris": (
        "#0c0c16",
        "#171725",
        "#eeedfa",
        "#afaec7",
        "#b8a5ff",
        "#73e7e1",
        "#ff98a6",
    ),
    "Lotus": (
        "#f1e7ed",
        "#fffbfd",
        "#321c2a",
        "#675563",
        "#98225d",
        "#6b4596",
        "#b0353a",
    ),
}
ICONS = {
    "box": "M4 7l8-5 8 5v10l-8 5-8-5V7m0 0 8 5 8-5m-8 5v10",
    "pc": "M3 4h18v13H3z M8 21h8 M12 17v4",
    "host": "M3 4h18v6H3z M3 14h18v6H3z M6 7h1m-1 10h1",
    "folder": "M2 5h8l2 3h10v12H2z M2 11h20",
    "file": "M5 2h9l5 5v15H5z M13 3v5h6M9 13h6m-6 4h4",
    "merge": "M7 4v14m0-5c7 0 10-2 10-7 M15 4a2 2 0 1 0 4 0 2 2 0 1 0-4 0 M5 20a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
    "park": "M3 14l3-9h12l3 9v5H3zM3 14h6l1 2h4l1-2h6",
    "grid": "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
    "nested": "M3 3h6v6H3z M15 8h6v5h-6zM15 17h6v5h-6z M6 9v10h9M6 11h9",
    "focus": "M3 8V3h5 M16 3h5v5M3 16v5h5m8 0h5v-5M8 12a4 4 0 1 0 8 0 4 4 0 1 0-8 0",
    "palette": "M2 12a10 10 0 1 1 20 0c0 6-9 0-8 6s-12 4-12-6M7 10v1m5-5v1m5 2v1",
    "links": "M9 3h6v5H9zM3 16h6v5H3zM15 16h6v5h-6zM12 8v4M6 16v-4h12v4",
    "arrow": "M9 5l7 7-7 7",
    "down": "M5 9l7 7 7-7",
    "grip": "M8 5v1m0 6v1m0 5v1M16 5v1m0 6v1m0 5v1",
    "shell": "M4 5l7 7-7 7M12 19h8",
}


@lru_cache(maxsize=128)
def glyph(key, size, color):
    if key == "gents":
        return (
            Image.open(DESIGN / "harnesses/gents.png")
            .convert("RGBA")
            .resize((size, size), Image.Resampling.LANCZOS)
        )
    if key in ICONS:
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-linejoin="round" stroke-linecap="round" stroke-width="1.8"><path d="{ICONS[key]}"/></svg>'
    else:
        src = DESIGN / (
            "marks/weave.svg" if key == "weave" else "harnesses/" + key + ".svg"
        )
        svg = src.read_text().replace("#06B250", color).replace("currentColor", color)
    raw = sp.check_output(
        ["rsvg-convert", "-w", str(size), "-h", str(size)], input=svg.encode()
    )
    return Image.open(BytesIO(raw)).convert("RGBA")


@lru_cache(maxsize=64)
def font(size, weight, face):
    f = ImageFont.truetype(DESIGN / f"fonts/{face}.woff2", size=size)
    f.set_variation_by_axes([weight, 0] if face == "commit-mono" else [weight])
    return f


@lru_cache(maxsize=16)
def wide_face(size):
    path = sp.check_output(["fc-match", ":charset=754c", "-f", "%{file}"], text=True)
    return ImageFont.truetype(path, size=size)


@lru_cache(maxsize=512)
def mix(a, b, t):
    return "#%02x%02x%02x" % tuple(
        round(x + (y - x) * t)
        for x, y in zip(ImageColor.getrgb(a), ImageColor.getrgb(b))
    )


@lru_cache(maxsize=6)
def rain(base, ink):
    strip = Image.new("RGB", (255, 1800), base)
    d = ImageDraw.Draw(strip)
    for j in range(14):
        for i in range(60):
            ramp = (i + j * 7) % 15
            if ramp > 8:
                continue
            c = mix(base, ink, 0.033 + 0.122 * (1 - ramp / 9) ** 2)
            s = "10SF078B34GZ"[(i * 7 + j * 5) % 12]
            for k in (0, 900):
                d.text(
                    (5 + j * 19, i * 15 + k),
                    s,
                    font=font(11, 500, "commit-mono"),
                    fill=c,
                )
    return strip


class Scene:
    def __init__(self, model):
        self.m = model
        self.frame = 0

    def box(self, x, y, w, h, c, r=8, line=None):
        self.draw.rounded_rectangle(
            (x, y, x + w - 1, y + h - 1), radius=r, fill=c, outline=line
        )

    def line(self, x, y, a, b, c=None, w=1):
        self.draw.line((x, y, a, b), fill=c or self.linecolor, width=w)

    def t(self, x, y, s, c=None, n=13, b=500, face="inter", align="l"):
        self.draw.text(
            (x, y), s, font=font(n, b, face), fill=c or self.ink, anchor=align + "m"
        )

    def title(self, x, y, text, n=22):
        self.t(x, y, text, self.ink, n, 520, "funnel-display")

    def mono(self, x, y, s, c=None, n=12):
        c = c or self.muted
        if s.isascii() or not any(east_asian_width(ch) in "FW" for ch in s):
            self.t(x, y, s, c, n, 450, "commit-mono")
            return
        face = font(n, 450, "commit-mono")
        cell = face.getlength("0")
        offset = 0
        for i, ch in enumerate(s):
            if east_asian_width(ch) not in "FW":
                continue
            run = s[offset:i]
            if run:
                self.t(x, y, run, c, n, 450, "commit-mono")
                x += face.getlength(run)
            self.draw.text((x + cell, y), ch, font=wide_face(n), fill=c, anchor="mm")
            x += cell * 2
            offset = i + 1
        self.t(x, y, s[offset:], c, n, 450, "commit-mono")

    def icon(self, key, x, y, n=16, c=None):
        img = glyph(key, n, c or self.ink)
        self.im.paste(img, (x, y - n // 2), img)

    def dot(self, x, y, c, r=3):
        self.draw.ellipse((x - r, y - r, x + r, y + r), fill=c)

    def button(self, x, y, w, text, key, on=False):
        self.box(
            x,
            y,
            w,
            33,
            self.tint if on else self.bar,
            8,
            self.edge if on else self.linecolor,
        )
        c = self.accent if on else self.ink
        self.icon(key, x + 11, y + 16, 16, c)
        self.t(x + 34, y + 16, text, c, 12, 570)

    def minimap(self, x, y, width, active, colors):
        focus = round(width / 1070 * 21)
        c = colors
        for i, (l, r) in enumerate(((0, focus), (focus + 2, 23))):
            self.box(x + l, y, r - l, 16, c if active == i else None, 2, c)

    def sidebar(self):
        m = self.m
        a = self.accent
        d = self.muted
        self.line(251, 0, 251, 900)
        self.icon("weave", 17, 30, 32, a)
        self.title(57, 30, "Gentrix", 25)
        self.button(15, 63, 219, "Machines", "links", m.overlay == "Machines")
        self.icon("arrow", 203, 79, 14, d)
        self.mono(17, 122, "SPACES")
        self.line(83, 122, 231, 122)
        self.icon("down", 16, 153, 13, d)
        self.icon("pc", 36, 153, 15)
        self.t(59, 153, "This computer", n=13, b=600)
        self.dot(222, 153, a)
        self.line(24, 165, 24, 259)
        self.line(24, 191, 37, 191)
        self.line(24, 258, 37, 258)
        self.box(37, 173, 200, 42, self.tint, 8, self.edge)
        self.minimap(48, 186, m.width, m.slots.index(m.active), a)
        self.t(82, 194, m.project.name[:18], a, 13, 630)
        self.mono(214, 194, str((3 if m.guest else 1) - int(m.parked)), a)
        self.mono(48, 238, "LOCAL CHECKPOINT")
        self.icon("host", 48, 260, 15, d)
        self.t(71, 261, "Receiver", d)
        self.t(224, 261, "Lab", d, 11, align="r")
        if m.transfer:
            self.box(47, 287, 176, 4, self.linecolor, 2)
            if m.transfer.percent:
                self.box(47, 287, max(2, int(176 * m.transfer.percent / 100)), 4, a, 2)
            self.t(48, 310, m.transfer.phase, a if m.transfer.percent else d, 12)
            self.mono(192, 310, f"{m.transfer.percent}%")
        self.line(16, 348, 233, 348)
        self.box(106, 346, 38, 4, self.linecolor, 2)
        self.mono(17, 381, "AGENTS")
        self.t(93, 381, "Lab", d, 11)
        for i, ico in enumerate(("nested", "park")):
            x = 161 + i * 39
            on = bool(i) == m.inbox
            self.box(
                x,
                365,
                35,
                31,
                self.tint if on else self.bar,
                7,
                self.edge if on else self.linecolor,
            )
            self.icon(ico, x + 9, 381, 17, a if on else d)
        # Explicitly labelled roster: identities and statuses are study fixtures, not live model calls.
        roles = [
            ("gents", "Trail review", "Parent", "Working"),
            ("pi", "Settings check", "Pi Roam", "Needs you"),
            ("codex", "Mobile contrast", "Codex", "Ready"),
            ("omp", "Check Linux", "OMP", "Working"),
        ]
        if m.inbox:
            self.mono(17, 423, "NEEDS YOU   1", self.warn)
            self.mono(17, 512, "IN PROGRESS   2")
            self.mono(17, 658, "READY   1")
            rows = [(1, 457), (0, 547), (3, 606), (2, 696)]
        else:
            self.line(26, 456, 26, 571)
            self.line(26, 512, 42, 512)
            self.line(26, 571, 42, 571)
            self.mono(46, 473, "2 sub-agents", d, 11)
            rows = [(0, 435), (1, 511), (2, 570), (3, 637)]
        for idx, y in rows:
            ico, name, sub, state = roles[idx]
            child = idx in (1, 2)
            x = 44 if child and not m.inbox else 16
            self.icon(ico, x, y, 19)
            self.t(x + 27, y - 8, name, n=13, b=580)
            self.t(x + 27, y + 12, sub, d, 11)
            if m.inbox and child:
                self.box(154, y - 17, 77, 20, self.tint, 5)
                self.t(162, y - 7, "Sub-agent", a, 11)
            tone = self.warn if idx == 1 else d if idx == 2 else a
            self.t(229, y + 12, state, tone, 11, align="r")
        self.button(15, 783, 220, m.theme + "   /   Matrix", "palette")
        self.icon("arrow", 203, 799, 14, d)
        self.button(
            15,
            832,
            220,
            "Recover tab" if m.parked else "Park terminal tab",
            "park",
            m.parked,
        )
        self.mono(203, 848, "F9" if m.parked else "F8")

    def top(self):
        m = self.m
        self.t(272, 27, "Local", self.muted)
        self.icon("arrow", 315, 27, 14, self.muted)
        self.title(342, 27, m.project.name[:27], 20)
        for x, w, label, ico in [
            (889, 83, "Focus", "focus"),
            (978, 98, "Gather", "grid"),
            (1082, 88, "Files", "folder"),
            (1176, 152, "Changes", "merge"),
        ]:
            self.button(x, 11, w, label, ico, m.overlay == label)
        for i, name in enumerate(TOOLS):
            if i and not m.guest:
                continue
            x = 267 + i * 175
            on = m.view == name and not m.overlay
            self.box(
                x,
                61,
                168,
                35,
                self.tint if on else self.base,
                8,
                self.edge if on else self.linecolor,
            )
            c = self.accent if on else self.muted
            self.minimap(
                x + 12,
                70,
                m.width if not i else 535,
                m.slots.index(m.active) if not i else m.side,
                c,
            )
            self.t(x + 45, 79, name, c, 13, 600)
            if i == 0 and m.parked:
                self.icon("park", x + 141, 79, 16, c)
            else:
                self.mono(x + 144, 79, "2", c, 11)
        self.button(
            1154,
            62,
            174,
            "Leave desktop",
            "arrow",
        )
        self.line(251, 865, 1344, 865)
        self.icon("merge", 269, 883, 15, self.accent)
        self.mono(292, 883, m.branch[:28], self.accent)
        self.mono(
            556,
            883,
            "Read only"
            if m.overlay
            else "Keeper  /  "
            + ("Parked" if m.parked and m.view == "Terminal" else "Attached"),
        )
        self.t(1307, 883, "Local engineering session", self.muted, 11, align="r")

    def terminal(self, x, y, w, h, i, readonly=False):
        m = self.m
        active = i == m.active and not readonly and i not in m.closed
        self.box(x, y, w, h, self.panel, 11, self.edge if active else self.linecolor)
        self.icon("grip", x + 10, y + 22, 15, self.muted)
        self.icon("weave", x + 35, y + 22, 20, self.accent)
        self.t(x + 63, y + 22, TOOLS["Terminal"][i], b=620)
        self.dot(x + w - 99, y + 22, self.accent if active else self.muted)
        self.t(
            x + w - 18,
            y + 22,
            "Exited"
            if i in m.closed
            else "Read only"
            if readonly
            else "Shell  /  " + str(i + 1),
            self.muted,
            11,
            align="r",
        )
        self.line(x + 1, y + 44, x + w - 2, y + 44)
        stop = (h - 124) // 20
        for j, line in enumerate(m.lines[i].splitlines()[:stop]):
            text = line.rstrip()[: (w - 34) // 8]
            c = self.accent if "OK" in text or "passed" in text else self.ink
            self.mono(x + 17, y + 72 + j * 20, text, c, 13)
        self.line(x + 16, y + h - 53, x + w - 16, y + h - 53)
        self.icon(
            "shell", x + 17, y + h - 27, 17, self.accent if active else self.muted
        )
        self.t(
            x + 43,
            y + h - 26,
            "Final screen"
            if i in m.closed
            else "Jump to original"
            if readonly
            else "Keyboard here"
            if active
            else "Click to type",
            self.accent if active else self.muted,
            12,
        )
        self.mono(x + w - 105, y + h - 26, "PTY 0" + str(i + 1))

    def deck(self):
        m = self.m
        if m.parked:
            self.icon("park", 760, 340, 55, self.accent)
            self.title(602, 424, "Your two shells are parked.", 30)
            self.t(
                582,
                468,
                "The keeper still owns both sessions. Nothing was closed.",
                self.muted,
                15,
            )
            self.t(666, 520, "F9   /   Recover terminal tab", self.accent, 15)
            return
        for j, (x, w) in enumerate(
            [(264, m.width - 5), (269 + m.width, 1065 - m.width)]
        ):
            self.terminal(x, 111, w, 742, m.slots[j])
            if m.highlight == j and m.slots[j] != m.active:
                self.box(x + 4, 115, w - 8, 734, None, 9, self.accent)
                self.button(
                    x + (w - 180) // 2, 461, 180, "Release to swap", "grid", True
                )
        self.box(
            262 + m.width, 443, 4, 63, self.accent if m.drag else self.linecolor, 2
        )

    def guests(self):
        m = self.m
        for i, title in enumerate(TOOLS[m.view]):
            x = 270 + i * 538
            c = self.accent if m.side == i else self.muted
            self.box(
                x - 4,
                111,
                526,
                742,
                self.panel,
                11,
                self.edge if m.side == i else self.linecolor,
            )
            self.icon(
                ("gents", "pi")[i] if m.view == "Review" else "grid", x + 16, 141, 23, c
            )
            self.title(x + 52, 141, title, 21)
            self.t(
                x + 16,
                184,
                "Cooperative surface"
                if m.view == "Review"
                else "Private loopback  /  separate storage partition",
                self.muted,
            )
            image = Image.frombytes("RGBA", (560, 448), m.guest.pixels[i])
            self.im.paste(image.resize((518, 414), Image.Resampling.BILINEAR), (x, 216))
            self.dot(x + 21, 683, c)
            self.t(
                x + 35, 683, "Keyboard here" if i == m.side else "Select this pane", c
            )
            self.t(
                x + 15,
                725,
                "Test identity   /   No model request"
                if m.view == "Review"
                else "Isolated profile   /   No public network",
                self.muted,
            )

    def files(self):
        m = self.m
        self.box(265, 110, 1064, 743, self.panel, 11, self.linecolor)
        self.title(288, 148, m.overlay)
        self.line(543, 110, 543, 852)
        self.mono(569, 148, m.file or "No files", self.accent)
        for i, f in enumerate(m.files):
            y = 186 + i * 32
            on = m.file == f
            if on:
                self.box(277, y, 254, 31, self.tint, 6)
            c = self.accent if on else self.ink
            self.icon("file", 288, y + 16, 16, c)
            self.t(315, y + 16, f[:29], c)
        self.line(544, 173, 1328, 173)
        for i, s in enumerate(m.buffer.splitlines()[:30]):
            y = 199 + i * 21
            add = s.startswith("+")
            drop = s.startswith("-")
            c = self.accent if add else self.error if drop else self.ink
            if add or drop:
                self.box(545, y - 10, 780, 21, mix(self.panel, c, 0.09), 0)
            self.mono(565, y, str(i + 1), self.muted, 11)
            self.mono(607, y, s[:86], c, 13)

    def machines(self):
        m = self.m
        t = m.transfer
        self.box(265, 110, 1064, 743, self.panel, 11, self.linecolor)
        self.title(300, 153, "Machines", 26)
        self.t(
            301,
            194,
            "Transfer rehearsal   /   Two directories on this computer. No running session moves.",
            self.muted,
        )
        for j in range(28):
            for k in range(10):
                self.dot(311 + 36 * j, 278 + 36 * k, self.linecolor, 1)
        for i, (label, badge) in enumerate(
            (("This computer", "Original kept"), ("Receiver", "Local destination"))
        ):
            x = 352 + i * 598
            self.box(
                x, 393, 280, 103, self.base, 13, self.edge if not i else self.linecolor
            )
            self.icon("host" if i else "pc", x + 20, 444, 30, self.accent)
            self.title(x + 65, 429, label)
            self.t(x + 65, 462, badge, self.muted)
        self.line(633, 444, 950, 444, self.linecolor, 3)
        if t:
            self.line(633, 444, 633 + int(t.percent * 3.16), 444, self.accent, 3)
            if t.phase not in ("Failed", "Mismatch", "Verified"):
                for j in range(3):
                    self.dot(
                        633 + (self.frame * 5 + j * 104) % 316, 444, self.accent, 4
                    )
            self.t(
                790,
                406,
                t.phase + "  ·  " + str(t.percent) + "%",
                self.accent,
                14,
                600,
                align="m",
            )
            self.button(
                611, 695, 371, "Copy checkpoint and verify SHA-256", "links", True
            )
        else:
            self.t(
                795,
                705,
                "No rehearsal checkpoint in this workspace",
                self.muted,
                align="m",
            )

    def view(self):
        m = self.m
        if m.overlay in ("Files", "Changes"):
            self.files()
        elif m.overlay == "Machines":
            self.machines()
        elif m.overlay and not m.parked:
            self.title(282, 152, m.overlay, 28)
            self.t(
                282,
                192,
                "Read only   /   Select a view to return to its original shell.",
                self.muted,
                14,
            )
            for j, i in enumerate(m.slots):
                if m.overlay == "Focus":
                    self.terminal(266 + j * 538, 230, 523, 620, i, True)
                else:
                    self.terminal(276 + j * 532, 283 + j * 38, 500, 444, i, True)
        elif m.view == "Terminal":
            self.deck()
        else:
            self.guests()

    def paint(self, transition=None, prior=None, step=1.0, reduced=False):
        self.frame += 1
        m = self.m
        (
            self.base,
            self.panel,
            self.ink,
            self.muted,
            self.accent,
            self.warn,
            self.error,
        ) = PALETTES[m.theme]
        self.bar = mix(self.base, self.ink, 0.055)
        self.linecolor = mix(self.panel, self.ink, 0.15)
        self.tint = mix(self.panel, self.accent, 0.095)
        self.edge = mix(self.base, self.accent, 0.55)
        self.im = Image.new("RGB", SIZE, self.base)
        self.draw = ImageDraw.Draw(self.im)
        matrix = rain(self.base, self.accent)
        dy = 900 if reduced else 900 - self.frame * 3 % 900
        self.im.paste(matrix, (0, -dy))
        self.im.paste(matrix, (626, -dy))
        self.sidebar()
        self.top()
        self.view()
        if prior and step < 1:
            if transition in ("park", "recover"):
                p = step if transition == "park" else 1 - step
                tile = (prior if transition == "park" else self.im).crop(
                    (264, 110, 1330, 855)
                )
                if transition == "recover":
                    self.im = prior.copy()
                    self.draw = ImageDraw.Draw(self.im)
                # The leading corner follows the dock; trailing columns lag it.
                x = 264
                for i in range(82):
                    q = min(1, max(0, p * 1.42 - i / 81 * 0.42))
                    q = q * q * (3 - 2 * q)
                    if not i:
                        x = round(264 - 222 * q)
                    r = min(1, max(0, p * 1.42 - (i + 1) / 81 * 0.42))
                    r = r * r * (3 - 2 * r)
                    end = round(
                        (264 + 13 * (i + 1)) * (1 - r) + (42 + 1.6 * (i + 1)) * r
                    )
                    h = round(745 - 728 * q)
                    y = round(110 + 729 * q)
                    self.im.paste(
                        tile.crop((13 * i, 0, 13 * i + 13, 745)).resize(
                            (end - x, h), Image.Resampling.BILINEAR
                        ),
                        (x, y),
                    )
                    x = end
            else:
                self.im = Image.blend(prior, self.im, step)
                self.draw = ImageDraw.Draw(self.im)
        for j, (x, y) in enumerate(() if reduced else m.trail):
            self.dot(x, y, mix(self.panel, self.accent, 0.2 + j * 0.12), 1 + j // 2)
        if not getattr(self, "measure", False):
            return self.im
        # Small frame witness, excluded from the separate content check.
        self.box(
            1316,
            878,
            10,
            10,
            "#%02x%02x%02x" % ((self.frame * 91) % 256, (self.frame * 173) % 256, 90),
            3,
        )
        return self.im
