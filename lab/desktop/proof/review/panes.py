"""Paired arrival-order and guarded projections of the same provider traffic."""

from time import monotonic, sleep

from PIL import Image, ImageChops, ImageDraw, ImageFont
from provider import LOG

INK, DIM, MINT, ROSE = "#edf6f0", "#92aaa7", "#7ae9b9", "#ffab90"
BODY = ImageFont.truetype("DejaVuSansMono.ttf", 15)
TITLE = ImageFont.truetype("DejaVuSans-Bold.ttf", 19)


def render(policy, view, selected, status, recipient):
    image = Image.new("RGBA", (560, 448), "#101b1e")
    pen = ImageDraw.Draw(image)
    color = MINT if policy == "Guarded" else ROSE
    pen.rectangle((21, 21, 25, 44), fill=color)
    pen.text((37, 20), policy, INK, font=TITLE)
    pen.text((408, 24), "To  /  " + recipient, DIM, font=BODY)
    pen.text((22, 64), status, color, font=BODY)
    if view:
        files = view["path"] == LOG
        source = "Files" if files else "Changes"
        pen.text((22, 102), f"{source}   /   {view['path']}", INK, font=TITLE)
        prefix = "Page" if files else "Index " + view["base"][:8] + "  >  work"
        pen.text((22, 137), prefix + "   " + view["rev"][:12], DIM, font=BODY)
        if files:
            rows = [(i, line.rstrip(), INK) for i, line in enumerate(view["lines"])]
        else:
            rows = []
            for i, hunk in enumerate(view["hunks"]):
                rows.append(
                    (
                        i,
                        f"@@ -{hunk['old']},{hunk['removed']} +{hunk['new']},{hunk['added']} @@",
                        DIM,
                    )
                )
                rows.extend(
                    (i, line, MINT if line.startswith("+") else ROSE)
                    for line in hunk["text"].splitlines()
                )
        for n, (idx, text, fill) in enumerate(rows):
            y = 177 + n * 25
            if idx in selected:
                pen.rectangle((18, y - 4, 542, y + 20), fill="#23433e")
                pen.rectangle((18, y - 4, 21, y + 20), fill=MINT)
            pen.text((31, y), text, fill, font=BODY)
    else:
        pen.text((22, 210), "No active preview", DIM, font=TITLE)
    return image


def publish(host, out, record, label, views, selected, statuses, recipient):
    record["stage"] = label
    images = [
        render(policy, view, selected, status, recipient)
        for policy, view, status in zip(("Arrival order", "Guarded"), views, statuses)
    ]
    model = [
        "560",
        "Ridge    /    West checkout",
        "Remote review   /   80 ms RTT",
        "  Files",
        "  Changes",
        "  Robin",
        "  Jules",
        *([""] * 22),
        "Review    /    keyboard",
        "F  First page      M  Middle      E  End      C  Changes      Down  Move cursor",
        "S  Select range    1  Robin       2  Jules    Enter  Send to local review inbox",
        "Synthetic survey    /    1,000,000 fixed-width readings    /    Index vs worktree",
        *([""] * 11),
    ]
    start = monotonic()
    host.paint(model, [image.tobytes() for image in images])
    header = monotonic()
    expected = [image.crop((5, 5, 555, 443)).convert("RGB") for image in images]
    while True:
        frame = host.screen.grab(224, 60, 1120, 448)
        peaks = []
        for x, ref in zip((5, 565), expected):
            diff = ImageChops.difference(frame.crop((x, 5, x + 550, 443)), ref)
            peaks.append(max(high for _, high in diff.getextrema()))
        now = monotonic()
        if max(peaks) <= 3 or now - header >= 0.65:
            break
        sleep(0.004)
    record["frames"][label] = {"peak": peaks, "ms": round((now - start) * 1000, 2)}
    if (
        max(peaks) > 3
        or record["client"] == "qt"
        and label in ("late first", "offline", "wrong recipient", "stale", "delivered")
    ):
        frame.save(
            out / f"{record['client']}-{label.replace(' ', '-')}.webp", lossless=True
        )
