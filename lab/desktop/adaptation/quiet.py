"""Native compositor evidence, including transitions without a new app packet."""

from matrix.report import NAMES

from .scale import report as scale


def score(state, frame):
    factor = state["percent"] / 100
    return (
        frame["matched"]
        and state["surfaces"][frame["surface"]]["density"] == [factor, factor]
        and frame["announced_120"] == state["percent"] * 1.2
    )


def scores(routes):
    idle = active = setup = 0
    for row in routes.values():
        first, *steps = row["states"]
        setup += sum(score(first, f) for f in first["frames"])
        for state in steps:
            for f in state["frames"]:
                if f["phase"] == "settled":
                    idle += score(state, f)
                else:
                    active += score(state, f)
    return setup, idle, active


def metric(data, name):
    routes = data["quiet"]["clients"][name]
    if not any(r["commits"] for r in routes.values()):
        return "No frame", "No native Wayland content to resize", True
    setup, idle, active = scores(routes)
    return (
        f"{idle}/6",
        f"Idle transitions · {active}/6 first writes",
        (setup, idle, active) != (4, 6, 6),
    )


def cells(routes):
    if not any(row["commits"] for row in routes.values()):
        return ["—"] * 3
    return list(scores(routes))


def section(data, table):
    rows = []
    for n, label in NAMES.items():
        v = data["quiet"]["clients"][n]
        rows.append([label, *cells(v)])
    return (
        "<p><strong>Seven of 15 packaged clients passed both directions without a new packet.</strong> Dear ImGui showed the correct colors but carried forward the preceding scale until another message arrived. Floem initially redrew the unchanged panes, then missed later images even when the old scale returned.</p>"
        + table(["Client", "Setup /4", "Idle /6", "First change /6"], rows)
        + "<p>Two new processes per client. Visit 100 → 125 → 150 → 100%, then 100 → 150 → 125 → 100%. For each process verify structured text and a 448 px left image. After every change wait 250 ms, confirm the output, wait another 400 ms and capture without writing. Require the current scale preference, client density and the same content. Then send exactly one packet switching the split between 448 and 672. Require the new colors at the seam, not just a sharp old image. Setup counts two packets per process. No frame means no presentation on this native route.</p>"
        + "<p>The idle snapshot precedes the next packet even when the later capture succeeds. This is why an active test alone can miss a blurry tab, a quiet terminal or a review that has stopped refreshing. These are isolated compositor output changes, not unplugging hardware.</p>"
    )


def variants(data, table, bullets):
    alt = data["alternatives"]
    opt = data["optimized"]
    quiet = data["quiet"]

    def row(label, name, batch, tag, source):
        runs = batch["clients"][name]
        hits = [
            sum(scale.hits(s) for s in runs[k]["states"])
            for k in ("cold", "live", "hold")
        ]
        return [label, *hits, *cells(quiet[tag]["clients"][source])]

    rows = []
    for n in ("egui", "iced", "slint", "vizia"):
        rows.extend(
            [
                row(NAMES[n] + " · dev", n, alt, "quiet-alt", n),
                row(NAMES[n] + " · opt", n, opt, "optquiet", n),
            ]
        )
    rows.append(row("Electron · auto", "electron", alt, "quiet-alt", "electron"))
    for k, label, tag, n in [
        ("stock", "Floem · stock", "quiet", "floem"),
        ("slots", "Floem · slots", "quiet-slots", "floem"),
        ("passive", "ImGui · packets", "passive", "imgui"),
        ("redraw", "ImGui · resize", "redraw", "imgui"),
    ]:
        entry = row(label, k, alt, tag, n)
        if k == "stock":
            entry[-3:] = ["—"] * 3
        rows.append(entry)
    repeats = data["repeat"]
    for key, label in [
        ("passive", "ImGui · packets again"),
        ("redraw", "ImGui · resize again"),
    ]:
        imgui = repeats[key + "-again"]["clients"]["imgui"]
        rows.append(
            [
                label,
                *[
                    sum(scale.hits(s) for s in imgui[k]["states"])
                    for k in ("cold", "live", "hold")
                ],
                *cells(repeats[key + "-still"]["clients"]["imgui"]),
            ]
        )
    rows.append(
        [
            "Electron · auto again",
            "—",
            "—",
            "—",
            *cells(repeats["delayed"]["clients"]["electron"]),
        ]
    )
    for n in ("slint", "iced"):
        for k in ("dev", "opt"):
            batch = repeats[k + "-repeat"]["clients"][n]
            rows.append(
                [
                    NAMES[n] + " · " + k + " again",
                    *[
                        sum(scale.hits(s) for s in batch[j]["states"])
                        for j in ("cold", "live", "hold")
                    ],
                    "—",
                    "—",
                    "—",
                ]
            )
    return (
        table(
            [
                "Separate build",
                "Cold /5",
                "Live /16",
                "Fixed /16",
                "Setup /4",
                "Idle /6",
                "First /6",
            ],
            rows,
        )
        + "<p>No release results replaced. Development builds used the existing backend experiment with Wayland enabled. Optimized builds used the same source and resolved dependencies with release opt-level 2 and 16 codegen units. Both differ from the original packages. Vizia used its matching prebuilt Skia archive. Electron dropped the forced scale setting. The first Electron auto-scale setup capture in one quiet run was black before a top-level buffer arrived. Its following image and transitions passed. The blank capture counts as a miss.</p>"
        + bullets(
            [
                "Slint demonstrated a working Wayland configuration. Do not infer that the original X11 package can already run natively. The optimized Iced variant also completed a full pass after its development build missed changes. Timing and build settings both differed; these are not reliability rates.",
                "Both runs of the framebuffer-triggered Dear ImGui control passed all six idle transitions. Both packet-only controls missed all six despite passing every first change. This is a redraw problem we can solve in the adapter, not grounds for discarding the toolkit.",
                "The egui development build missed the cold 125% layout despite passing live transitions. In the Iced development run, a moved split at 150% still had the previous pulse and pane areas. Its quiet sequence used different spacing and fewer updates. In Vizia’s 125% and 150% image states, the far-right probe was white even with a correctly scaled surface.",
                "Floem: the stock instrumented build logged ten allocation misses per live and fixed route. The private renderer uses two reusable image slots, one per guest. It passed all 37 active checks and both quiet directions. No quiet run was measured on the instrumented stock build; the original package is in the preceding table. Repeated delivery is not proof of buffer safety under concurrent GPU readers.",
                "Dear ImGui: compile the current GLFW adapter twice. The first draws only on incoming data. The second remembers the actual framebuffer size at draw time and, on event wakeup, redraws the last complete workspace if that size changed. Neither adds a timer or sends a duplicate packet. The cold test samples the first matching logical frame separately from a later settled frame.",
            ]
        )
    )
