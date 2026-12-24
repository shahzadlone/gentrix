"""Original, disposable field survey: no checkout, photo or account from the host."""

import csv
import json
import os
import random
import subprocess

from PIL import Image, ImageDraw

COUNT = 150_000
PRIVATE = "WITHHELD-SURVEY-42"
PREVIEW = (320, 400)


def git(root, *args):
    env = {
        "PATH": os.environ["PATH"],
        "HOME": os.environ["HOME"],
        "LC_ALL": "C",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_DATE": "2025-03-06T12:00:00Z",
        "GIT_COMMITTER_DATE": "2025-03-06T12:00:00Z",
    }
    return subprocess.check_output(
        [
            "git",
            "-c",
            "user.name=Survey",
            "-c",
            "user.email=lab@example.invalid",
            *args,
        ],
        cwd=root,
        env=env,
    )


def picture(path):
    # Draw upright, then store sideways. The EXIF tag, not the pixels, says up.
    card = Image.new("RGB", (960, 1200))
    draw = ImageDraw.Draw(card)
    for y in range(1200):
        t = min(y / 560, 1)
        draw.line(
            (0, y, 960, y), (int(69 + t * 185), int(112 + t * 87), int(162 - t * 30))
        )
    draw.ellipse((580, 145, 820, 385), "#fff3b8")
    draw.polygon(
        [
            (0, 420),
            (175, 304),
            (386, 440),
            (620, 330),
            (960, 470),
            (960, 815),
            (0, 815),
        ],
        "#a78495",
    )
    draw.polygon(
        [(0, 501), (354, 177), (755, 621), (960, 490), (960, 810), (0, 810)], "#47607a"
    )
    draw.polygon([(354, 177), (755, 621), (459, 487)], "#32475f")
    draw.polygon(
        [
            (142, 372),
            (354, 177),
            (539, 381),
            (408, 310),
            (379, 350),
            (350, 275),
            (281, 370),
            (280, 324),
        ],
        "#f9ddc2",
    )
    draw.polygon(
        [
            (0, 546),
            (148, 625),
            (219, 601),
            (488, 727),
            (960, 463),
            (960, 820),
            (0, 820),
        ],
        "#25535a",
    )
    draw.rectangle((0, 775, 960, 1200), "#44868e")
    rng = random.Random(44)
    for _ in range(480):
        x, y = rng.randrange(960), rng.randrange(776, 1200)
        ink = "#f7cb9d" if abs(x - 699) < (y - 655) / 3 else "#72b1a7"
        draw.line((x, y, x + rng.randrange(12, 98), y), ink, rng.randrange(1, 6))
    for x in range(10, 960, 25):
        base = 784 if x < 430 else 762
        height = rng.randrange(28, 120)
        draw.polygon([(x - 25, base), (x, base - height), (x + 25, base)], "#163d45")
    draw.polygon(
        [(0, 838), (393, 1005), (727, 1105), (960, 1080), (960, 1200), (0, 1200)],
        "#102e37",
    )
    for x, h in [(54, 592), (166, 370), (220, 230), (92, 425)]:
        for i in range(4):
            tip = 980 - h + i * h // 6
            r = h * (5 + i) // 40
            draw.polygon(
                [(x, tip), (x - r, tip + h // 2), (x + r, tip + h // 2)], "#102e37"
            )
    draw.polygon(
        [(208, 1084), (397, 860), (608, 930), (744, 1102), (486, 1130)], "#ea6c41"
    )
    draw.polygon([(208, 1084), (397, 860), (486, 1130)], "#ffa450")
    draw.polygon([(279, 1092), (395, 922), (438, 1121)], "#ffec8a")
    exif = Image.Exif()
    exif.update({274: 6, 271: "Survey Lab", 272: "Ridge 4", 315: PRIVATE})
    card.transpose(Image.Transpose.ROTATE_90).save(path, quality=92, exif=exif)


def create(directory):
    root = directory / "survey"
    root.mkdir()
    git(root, "init", "-q", "--initial-branch=field")
    plan = root / "workplan.txt"
    for mode, status in [("base", "closed"), ("index", "scout"), ("working", "open")]:
        plan.write_text(
            f"Ridge traverse\nGate: {status}\nCheck weather before departure\n{PRIVATE}\n"
        )
        if mode != "working":
            git(root, "add", "workplan.txt")
        if mode == "base":
            git(root, "commit", "-qm", "Record gate status")
    (root / "brief.txt").write_text(f"Inspect the ridge before sunrise.\n{PRIVATE}\n")
    (directory / "outside.txt").write_text(PRIVATE)
    (root / "external.note").symlink_to("../outside.txt")
    data = {
        "route": "Ridge traverse",
        "legs": [
            {"station": "Basin", "gate": "scout", "height/m": 1760},
            {"station": "Lookout", "gate": "open", "height/m": 2140, "ice~risk": False},
        ],
        "return": None,
        "operator": PRIVATE,
    }
    (root / "survey.json").write_text(json.dumps(data, indent=2))
    with (root / "routes.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("id", "station", "elevation", "status", "operator"))
        writer.writerows(
            (
                i,
                f"Summit, {i}" if i != COUNT - 1 else 'Pass, "East"\nRidge',
                1800 + i % 400,
                "Hold" if i % 5 == 0 else "Open",
                PRIVATE,
            )
            for i in range(1, COUNT + 1)
        )
    picture(root / "ridge.jpg")
    return root
