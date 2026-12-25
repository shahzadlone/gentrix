"""Two synthetic instrument views. Commands and image packets cross separate pipes."""

import sys
from functools import lru_cache
from math import sin
from struct import Struct

from PIL import Image, ImageDraw, ImageFont

HEIGHT = 448
COMMAND = Struct("!BBHHB")  # pane, generation, width, tick, request key
HEADER = Struct(
    "!BBHHHHB"
)  # pane, generation, width, height, tick, base (0=key), count
RECT = Struct("!HHHH")  # half-open box
FACES = {n: ImageFont.truetype("DejaVuSansMono.ttf", n) for n in (13, 16, 23)}
INK = "#e4f1f7"
DIM = "#91acbc"
ACCENTS = ("#62e4bd", "#ffbd72")


def track(side, x, generation):
    p = generation * 3 + side * 42
    return 232 + round(60 * sin((x + p) / 43) + 21 * sin(x / 13 + p) + 7 * sin(x / 4))


@lru_cache(maxsize=8)
def chart(side, generation, width, alternate):
    ink = ACCENTS[side]
    img = Image.new("RGBA", (width, HEIGHT), "#201c35" if alternate else "#101b29")
    draw = ImageDraw.Draw(img)
    title = ("RIDGE  /  ALTITUDE", "PASS  /  GUSTS")[side]
    draw.text((25, 23), title, fill=ink, font=FACES[16])
    draw.text(
        (25, 52), f"SOURCE {generation:02}    {width} px", fill=DIM, font=FACES[13]
    )
    for x in range(26, width - 25, 32):
        draw.line((x, 106, x, 355), fill="#2f3b50")
    for y in range(106, 356, 25):
        draw.line((26, y, width - 26, y), fill="#34455a")
    points = [(x, track(side, x, generation)) for x in range(26, width - 25)]
    draw.line(points, fill=ink, width=2)
    draw.text(
        (25, 387),
        "01  /  SURVEY" if not alternate else "02  /  TRAVERSE",
        fill=INK,
        font=FACES[16],
    )
    draw.text((width - 160, 390), "SAMPLED   1 px", fill=DIM, font=FACES[13])
    return img


def cursor(side, width, tick):
    pos = 44 + ((tick - 1) * (53 if side else 37)) % (width - 88)
    return width - pos if side else pos


def render(side, generation, width, tick):
    img = chart(side, generation, width, tick >= 9).copy()
    draw = ImageDraw.Draw(img)
    x = cursor(side, width, tick)
    y = track(side, x, generation)
    draw.line((x, 100, x, 359), fill=INK)
    draw.ellipse((x - 8, y - 8, x + 8, y + 8), fill=INK, outline="#101b29", width=2)
    draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill=ACCENTS[side])
    draw.text((width - 180, 20), f"TICK  {tick:03}", fill=INK, font=FACES[23])
    unit = f"{2400 - y} m" if not side else f"{y / 4:.1f} km/h"
    draw.text((width - 180, 52), unit, fill=ACCENTS[side], font=FACES[16])
    # A bit-flipping comb exercises single-pixel contrast near the text.
    for i in range(24):
        xx = width - 55 + i
        if (i + tick) % 2:
            draw.line((xx, 22, xx, 42), fill=ACCENTS[side])
    return img


def produce(src, dst):
    while msg := src.read(COMMAND.size):
        side, gen, w, tick, key = COMMAND.unpack(msg)
        frame = render(side, gen, w, tick)
        if key or tick in (1, 9):  # initial or full theme change
            dst.write(HEADER.pack(side, gen, w, HEIGHT, tick, 0, 0))
            dst.write(frame.tobytes())
        else:
            boxes = [(w - 184, 16, w - 25, 78)]
            for t in (tick - 1, tick):
                x = cursor(side, w, t)
                boxes.append((x - 8, 100, x + 9, 360))
            dst.write(HEADER.pack(side, gen, w, HEIGHT, tick, tick - 1, len(boxes)))
            for box in boxes:
                dst.write(RECT.pack(*box))
                dst.write(frame.crop(box).tobytes())
        dst.flush()


def receive(stream):
    header = stream.read(HEADER.size)
    side, gen, width, height, tick, base, count = HEADER.unpack(header)
    assert side < 2 and 432 <= width <= 688 and height == HEIGHT and tick > 0
    assert (not base and not count) or (base == tick - 1 and 1 <= count <= 3)
    size = HEADER.size
    boxes = []
    for _ in range(count or 1):
        if count:
            box = RECT.unpack(stream.read(RECT.size))
            size += RECT.size
        else:
            box = (0, 0, width, height)
        l, t, r, b = box
        assert 0 <= l < r <= width and 0 <= t < b <= height
        pixels = bytearray(4 * (r - l) * (b - t))
        n = stream.readinto(pixels)
        assert n == len(pixels)
        size += n
        boxes.append((box, pixels))
    return size, (side, gen, width, tick, base, boxes)


class Plane:
    def __init__(self, gen, width):
        self.gen, self.width = gen, width
        self.tick = 0
        self.need_key = True
        self.rgba = None

    def apply(self, packet):
        _, gen, width, tick, base, boxes = packet
        if gen != self.gen or width != self.width:
            return "obsolete"
        if tick <= self.tick:
            return "stale"
        if not base:
            self.rgba = boxes[0][1]
            self.need_key = False
        elif self.need_key:
            return "await key"
        elif base != self.tick:
            self.need_key = True
            return "gap"
        else:
            dest = memoryview(self.rgba)
            for (l, t, r, b), pixels in boxes:
                src = memoryview(pixels)
                stride = (r - l) * 4
                offset = (t * width + l) * 4
                for i in range(0, (b - t) * stride, stride):
                    dest[offset : offset + stride] = src[i : i + stride]
                    offset += width * 4
        self.tick = tick
        return "patch" if base else "key"


if __name__ == "__main__":
    produce(sys.stdin.buffer, sys.stdout.buffer)
