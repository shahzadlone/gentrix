# Gentrix · research and product specification

**Make the work persistent, not the arrangement of windows.** A build, agent conversation, preview and review can all belong to the same task. Close the interface and the host keeps working. Come back on a phone without shrinking the editor. A new machine can inherit the same setup without inheriting permission to run anything.

Gentrix was called Keel in the original research, plans and example profile. This is a research dossier, implementation plan and interactive design study, **not a functioning multiplexer**.

## Start here

1. **[Open Gentrix](design/studio.html)** alongside its local assets. The lab starts with a single study terminal. No build, account or network needed.
   - **[Guided design review](design/presentation.html)** — open a temporary browser beside the discussion. Press Play tour or step manually. Interrupt with Discuss, type or dictate a note, then review the recap and return to Work. This is a scripted guide; speech needs compatible on-device voices and dictation.
   - **[Three Source-family studies](design/marks.html)** — shortlist and compare candidates at different sizes. No product mark is selected.
   - **[Visual handbook](design/handbook.html)** — illustrated walkthroughs and direct demos for panes, agents, browsers, keyboard shortcuts, appearance, navigation and guided reviews.
   - **[Mixed workspace](design/mixed.html)** — try Gents beside two independent browser panes. Type a draft, press Ctrl+C to return to that pane’s study shell, then Resume. Select a browser and choose Split → Float to move it without navigating away.
   - **[New tab](design/new-tab.html)** — + or Alt T opens the chooser. Choose Terminal → Plain shell or a [harness](design/sessions.html), or search directly. [All tabs](design/all-tabs.html) (Alt O) searches by name or target ID. Reload clears study tabs and notes.
   - **[Split & arrange](design/splits.html)** — hover a position to preview it, then select it and choose a tool there. Alt Shift + arrow or W skips straight to the new pane or floating window. Imported shortcuts appear on the cards. Drag edges to resize or double-click to balance. [Workspace](design/workspace.html) sets the opening tab, optional layouts and pinned tools.
   - **[Linked agents and apps](design/targets.html)** — follow a Gents → Codex handoff, delegate another note or share one design selection. These are local notebooks, not running agents or external apps.
   - **[One prompt, four harnesses](design/delegates.html)** — send the editable example once. Open any child, write a report or tile the group. The local study parses a bulleted roster; real model interpretation and dispatch are [production requirements](design/feature-map.html#C14).
   - **[Import shortcuts](design/bindings.html)** — translate tmux, Rex, T3, Orca or Herdr directly or ask your own signed-in agent for a draft. Review each section before applying. Download a [TOML profile](design/profiles.md) with shortcuts, appearance and opening tab. No imported command runs.
   - **[Themes](design/themes.html)** — hover or focus to preview 34 palettes, or edit four swatches. Colors preserve the [background](design/background.html), speed and intensity. [Panels](design/panels.html) controls surfaces, density and motion. [Logos](design/logos.html) includes earlier studies and three workspace designs.
   - **[Guides & demos](design/guides.html)** — hover a section’s question mark and follow a topic link, click the mark to open its FAQ directly, or press F1 on a focused control. Browse all 83 proposed workflows. The choices are illustrative; no host operation runs.
   - **[Browser walkthrough](design/browser.html)** — choose + → Browser to try navigation, a temporary profile, scripted agent control and element measurements on a local sample. Appearance and the remembered trail, viewport and units use browser storage when available. Extra browser tabs start fresh. No external browser or agent is connected.
2. **[Product and interaction design](design/product.md)** — everyday workflow, alternatives, visual system, keyboard, mobile, review and uncommon cases.
3. **[Feature map](design/feature-map.html)** — search by control, surface, inspiration, delivery stage or ID. Each of 83 groups has a landing surface, interaction, prerequisites and acceptance scenarios. Each research record has a specific design decision: 325 Include, 224 Adapt, 138 Gate, 19 Avoid. These counts are evidence decisions, not distinct features. **Export plan CSV** includes all group-to-decision links, so a record can appear under more than one group. [Read the landing ledger](design/landing.md) or [master requirements](FEATURES.md). The [source CSV](inventory.csv) includes reference URLs and version limits.
4. **[Implementation and acceptance plan](PLAN.md)** — staged build, 49 release scenarios and proposed performance gates. [Architecture](design/architecture.md) describes PTY authority, replication, identity, failure recovery and operation semantics. [Portable profile](design/profiles.md) explains the [example dotfile](examples/keel.toml).

For example, [R79](design/feature-map.html#R79) takes a remote localhost click into a visible Services route instead of changing the meaning of Copy. [H123](design/feature-map.html#H123) rejects implicitly staging the entire repository from one selected diff. [K04](design/feature-map.html#K04) separates profile equality from permission to launch. The plan is a design target, not an implementation claim.

To update the offline map, edit `design/landing.md` or the corresponding `design/decisions/*.json`, then run `python3 lab/build_map.py`. `python3 lab/build_map.py --check` verifies coverage, dependency order, scenario IDs and generated data freshness.

## Research ledger

| Evidence | Numbered feature / constraint records | YouTube reviews | What to read first |
|---|---:|---:|---|
| [T3 Code](research/t3.md) | 198 | 10 | T189–T198 [full video crosswalk](research/comparisons.md#tv03--full-walkthrough-crosswalk); T43–T62 turn control and handoffs; T91–T101 review; T120–T152 remote and durable work |
| [Orca](research/orca.md) | 210 | 10 | O01–O27 workspace boundaries; O86–O117 agent interaction; O118–O147 orchestration and bots |
| [Herdr](research/herdr.md) | 158 | 17 | H27–H39 status; H65–H88 core; H89–H139 desktop; do not merge TUI and core claims |
| [Rex](research/rex.md) | 140 | 13 | R06–R12 mirroring and parking; R32–R38 live undo; R56–R62 restore; R73–R83 host-aware conveniences; R84–R109 control |
| [Additional comparisons](research/comparisons.md) | — | 2 | Runtime vs worktree vs chat; compositing vs mirroring. TV04 and TV09 in the T3 dossier also compare products and are counted only there. |

**Method and limits.** The 52 distinct reviewed videos were examined through time-distributed decoded frames and available captions/transcripts, chapters and selected detail frames. Not 52 uninterrupted audiovisual watches. OV08, OV10 and HV15 lacked usable captions. RV14 is a separate inaccessible livestream, not counted. [Rex RV01–RV06](research/rex.md#video-evidence) are six Mitchell Hashimoto uploads, including the earlier Superlogical name; RV07 is an interview featuring him, not a seventh upload by him. Each dossier has video IDs, evidence levels, links and observations. Public docs, changelogs, releases, published protocols and available code anchor the claims. No commercial product was installed or independently benchmarked here. Source revisions can be ahead of releases; comparisons can lag current features. This is a broad, dated inventory, not proof that every undocumented option or future behavior has been discovered.

## The Source decision

[Source stack review](research/source.md) covers the existing Bay plan, Session Map, Gents, DefraDB.rs, Regolith, PINC, Vera, Orbis, Backbone, Lens, Afterburner and related projects. Keep a small Rust node and versioned operations like Gents. Defra owns durable catalog documents, **not** terminal byte transport or distributed keyboard ownership. Bay owns isolation and transfers, Gents owns its agent lifecycle. Portable profiles describe intent, not credentials or host trust. Do not bundle Afterburner without resolving the license for the intended distribution.

## Reproduce the small experiments

```sh
python3 lab/probes.py
python3 lab/interleavings.py
```

Six checks cover actual Linux PTY descriptor lifetime, Git worktree file/registry behavior, loopback port collision and profile comparison/validation. The finite model covers 12 competing decision orderings and 1,024 snapshot cut/chunk split pairs. The ID-only model accepted conflicting or stale effects in all 12 cases; the serialized revision check admitted none of those invalid outcomes. The replay model preserved the original bytes and refused a gap. These are bounded design results, not measurements of a production terminal, real peer consensus or two physical machines. See [experiment limits](PLAN.md#experiments-supplied-in-this-project).
