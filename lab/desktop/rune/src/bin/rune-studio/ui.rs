use super::{HEIGHT, PAGES, Studio, TERMINAL, WIDTH, emit};
use rune::{Color, Cursor, Cx, Drag, El, GridRow, Key, Phase, Span, TextStyle, Tx, el, grid, text, text_static};
use std::{rc::Rc, time::Duration};

pub const MINT: u32 = 0x41e58c;
const BLUE: u32 = 0x76b7ff;
const BG: u32 = 0x090e0b;
const SIDE: u32 = 0x0e1512;
const PANEL: u32 = 0x141d18;
const LINE: u32 = 0x26332c;
const FG: u32 = 0xe3eee7;
const MUTED: u32 = 0x99ada2;
const NAMES: [&str; 2] = ["Shell", "Codex"];
const ACCENTS: [u32; 2] = [MINT, BLUE];
const ACTIVE: [u32; 2] = [0x173426, 0x182c40];

pub fn rect(x: f32, y: f32, w: f32, h: f32, color: u32) -> El {
    el().absolute(x, y).size(w, h).fill(Color::srgb(color))
}

fn label(value: &'static str, size: f32, weight: f32, color: u32) -> El {
    text_static(value).font(TextStyle::new(size, weight).lh(size + 5.0)).color(Color::srgb(color))
}

fn button(key: &'static str, name: &'static str) -> El {
    el().key(key).role("button").label_static(name).focusable(true).cursor(Cursor::Pointer)
        .radius(7.0).hover(Color::srgb(0x23352c)).press(Color::srgb(0x294635))
}

fn dot(x: f32, y: f32, color: u32) -> El {
    rect(x, y, 7.0, 7.0, color).radius(4.0)
}

fn map(s: &Studio, w: f32, h: f32) -> El {
    let x = (w * s.guests.left as f32 / WIDTH as f32).round();
    let y = (h * 0.58).round();
    let colors = if s.parked { [LINE; 3] } else {
        [0x40815e, 0x426483, ACCENTS[s.selected]]
    };
    el().size(w, h).children([
        rect(0.0, 0.0, x - 1.0, y - 1.0, colors[0]).radius(2.0),
        rect(x + 1.0, 0.0, w - x - 1.0, y - 1.0, colors[1]).radius(2.0),
        rect(0.0, y + 1.0, w, h - y - 1.0, colors[2]).radius(2.0),
    ])
}

// A single terminal-grid element for the whole rain field. The shaped rows
// survive other view commits, including high-rate guest paints and split drags.
pub struct Matrix {
    enabled: bool,
    tick: Option<u64>,
    rows: Vec<Rc<GridRow>>,
}

impl Matrix {
    pub fn new() -> Self {
        Self { enabled: true, tick: None, rows: Vec::with_capacity(21) }
    }

    pub fn tick(&mut self, now: f64, tx: &mut Tx) -> bool {
        if !self.enabled {
            return false;
        }
        let tick = (now * 12.0) as u64;
        tx.wake_after(Duration::from_secs_f64(((tick + 1) as f64 / 12.0 - now).max(0.0)));
        if self.tick == Some(tick) {
            return false;
        }
        self.tick = Some(tick);
        let font = TextStyle::new(12.0, 400.0).mono().lh(15.0);
        const GLYPHS: &[u8] = b"0123456789ABCDEF<>/+=*#";
        const TRAIL: [u32; 8] = [0x57b682, 0x377750, 0x2c6444, 0x245539, 0x204830, 0x1b3d2a, 0x183326, 0x142b20];
        self.rows.clear();
        for row in 0..21 {
            let mut line = [b' '; 27];
            let mut spans = Vec::new();
            for col in (0..27).step_by(2) {
                let position = tick as usize / (1 + col % 3) + col * 17;
                let distance = (position + 29 - row) % 29;
                if let Some(&ink) = TRAIL.get(distance) {
                    line[col] = GLYPHS[(row * 13 + col * 7 + position / 5) % GLYPHS.len()];
                    spans.push(Span::new(col, col + 1).color(Color::srgb(ink)));
                }
            }
            self.rows.push(Rc::new(GridRow::new(std::str::from_utf8(&line).unwrap(), spans, font)));
        }
        true
    }

    fn control(&self) -> El {
        button("matrix", "Matrix animation").role("switch").checked(self.enabled)
            .absolute(14.0, 815.0).size(203.0, 50.0).fill(Color::srgb(PANEL))
            .on_press(|s: &mut Studio, tx: &mut Tx| {
                tx.instant();
                s.matrix.enabled = !s.matrix.enabled;
                s.matrix.tick = None;
                emit(format_args!("event matrix {}", s.matrix.enabled as u8));
            })
            .child(label("Matrix", 14.0, 500.0, FG).absolute(16.0, 15.0))
            .child(rect(149.0, 14.0, 38.0, 22.0, if self.enabled { MINT } else { LINE }).radius(11.0)
                .child(rect(if self.enabled { 19.0 } else { 3.0 }, 3.0, 16.0, 16.0,
                    if self.enabled { BG } else { MUTED }).radius(8.0)))
    }
}

pub fn weave() -> rune::LiveShape {
    const SVG: &str = include_str!("../../../../../../design/marks/weave.svg");
    let path = SVG.split_once(" d=\"").unwrap().1.split_once('"').unwrap().0;
    rune::LiveShape::new(rune::Shape::new().view_box(96.0, 96.0)
        .stroke_svg(path, 5.5 / 3.0, rune::LineCap::Round, Color::srgb(0x06b250)))
}

fn sidebar(s: &Studio) -> El {
    let mut side = rect(0.0, 0.0, 232.0, 900.0, SIDE).role("navigation").label_static("Workspace")
        .child(rect(231.0, 0.0, 1.0, 900.0, LINE))
        .child(rune::canvas_live(&s.weave).absolute(18.0, 15.0).size(32.0, 32.0))
        .child(label("Gentrix", 21.0, 600.0, FG).absolute(58.0, 18.0))
        .child(rect(14.0, 68.0, 203.0, 78.0, PANEL).radius(10.0).border(1.0, Color::srgb(LINE))
            .child(map(s, 52.0, 38.0).absolute(15.0, 20.0))
            .child(label("Laptop /", 12.0, 500.0, MUTED).absolute(83.0, 17.0))
            .child(label("Gentrix", 16.0, 600.0, FG).absolute(83.0, 37.0)))
        .child(label("Agents", 15.0, 600.0, FG).absolute(19.0, 171.0))
        .child(rect(185.0, 171.0, 27.0, 20.0, LINE).radius(7.0).center()
            .child(label("2", 12.0, 600.0, MUTED)))
        .child(rect(13.0, 202.0, 205.0, 40.0, BG).radius(9.0));
    for (i, name) in ["Nested", "Inbox"].into_iter().enumerate() {
        let active = s.inbox == (i == 1);
        side = side.child(button(name, name).role("tab").a11y_selected(active)
            .absolute(16.0 + i as f32 * 101.0, 205.0).size(98.0, 34.0).center()
            .fill(Color::srgb(if active { ACTIVE[0] } else { BG }))
            .on_press(move |s: &mut Studio, tx: &mut Tx| {
                tx.instant();
                s.inbox = i == 1;
                emit(format_args!("event inbox {i}"));
            })
            .child(label(name, 13.0, 600.0, if active { MINT } else { MUTED })));
    }
    if !s.inbox {
        side = side.child(rect(20.0, 264.0, 1.0, 87.0, LINE));
    }
    for i in 0..2 {
        let y = 265.0 + i as f32 * 60.0;
        let active = s.selected == i;
        let x = if s.inbox { 14.0 } else { 31.0 };
        let name = ["Shell · editor", "Codex · CLI"][i];
        let detail = if !s.inbox {
            ["Editor", "CLI"][i]
        } else if s.parked {
            "Parked"
        } else if active && s.focused == Some(TERMINAL) {
            "Keyboard focus"
        } else if active {
            "In view"
        } else {
            "In background"
        };
        let mut session = button(["session-shell", "session-codex"][i], name)
            .absolute(x, y).size(217.0 - x, 50.0)
            .fill(Color::srgb(if active { ACTIVE[i] } else { SIDE }))
            .child(dot(13.0, 21.0, ACCENTS[i]))
            .child(label(if s.inbox { name } else { NAMES[i] }, 14.0, 600.0,
                if active { ACCENTS[i] } else { FG }).absolute(31.0, 5.0))
            .child(label(detail, 12.0, 400.0, MUTED).absolute(31.0, 26.0));
        if s.parked {
            session = session.disabled(true);
        } else {
            session = session.on_press(move |s: &mut Studio, tx: &mut Tx| s.select(i, tx));
        }
        if !s.inbox {
            side = side.child(rect(20.0, y + 25.0, 10.0, 1.0, LINE));
        }
        side = side.child(session);
    }
    if s.matrix.enabled {
        side = side.child(grid(27, 7.5, 15.0, s.matrix.rows.clone()).key("rain").absolute(17.0, 435.0));
    }
    side.child(rect(18.0, 402.0, 195.0, 1.0, LINE)).child(s.matrix.control())
}

fn header(s: &Studio) -> El {
    let action = if s.parked { "Recover" } else { "Park" };
    rect(232.0, 0.0, 1112.0, 60.0, SIDE)
        .child(rect(0.0, 59.0, 1112.0, 1.0, LINE))
        .child(rect(12.0, 7.0, 234.0, 46.0, PANEL).radius(8.0)
            .child(map(s, 37.0, 26.0).absolute(13.0, 10.0))
            .child(label("Studio", 15.0, 600.0, FG).absolute(65.0, 13.0))
            .child(label("/", 14.0, 400.0, MUTED).absolute(129.0, 14.0))
            .child(label(if s.parked { "Parked" } else { NAMES[s.selected] },
                14.0, 500.0, MUTED).absolute(147.0, 14.0)))
        .child(button("park", action).absolute(953.0, 12.0).size(130.0, 36.0).center()
            .fill(Color::srgb(if s.parked { ACTIVE[0] } else { PANEL }))
            .border(1.0, Color::srgb(if s.parked { 0x326548 } else { LINE }))
            .on_press(Studio::park)
            .child(label(action, 14.0, 500.0, if s.parked { MINT } else { FG })))
}

fn split(s: &mut Studio, width: f32) {
    let left = width.round().clamp(300.0, 800.0) as u32;
    s.guests.resize(left);
    emit(format_args!("event split {left}"));
}

fn browsers(s: &Studio) -> El {
    let mut area = el().key("browsers").absolute(240.0, 66.0).size(WIDTH as f32, HEIGHT as f32);
    // Stretch the two existing textures as a pair. Do not send preview coordinates
    // to a browser until the real viewports have caught up with the divider.
    let left = if s.guests.preview { s.guests.left } else { s.guests.displayed };
    for (i, width) in [left, WIDTH - left].into_iter().enumerate() {
        let x = if i == 0 { 0.0 } else { left as f32 };
        let key = PAGES[i];
        let image = &s.guests.pixels[i];
        let mut pane = rect(x, 0.0, width as f32, HEIGHT as f32, PANEL).key(key);
        if s.guests.lost[i] {
            pane = pane.center().child(label("Page stopped · Draft unavailable", 14.0, 500.0, 0xffbc79));
        } else if image.size().1 != HEIGHT {
            pane = pane.center().child(label("Opening page…", 14.0, 400.0, MUTED));
        } else {
            pane = pane.pixels(image).role("group").label_static(["Work browser", "Review browser"][i])
                .focusable(true).on_key(Studio::key)
                .on_focus_change(move |s: &mut Studio, active, _| s.focus(key, active))
                .on_press(move |s: &mut Studio, tx: &mut Tx| {
                    if let Some(p) = tx.press_point()
                        && s.guests.click(i, p.x as u32, p.y as u32) {
                        tx.focus(key, false);
                    }
                });
            if s.focused == Some(key) {
                pane = pane.ime_cursor();
            }
        }
        area = area.child(pane);
    }
    let handle = el().key("split").role("slider").label_static("Browser split")
        .absolute(s.guests.left as f32 - 5.0, 0.0).size(11.0, HEIGHT as f32)
        .cursor(Cursor::ResizeColumn).hit().focusable(true)
        .on_drag(|s: &mut Studio, drag: &mut Drag, tx| {
            tx.instant();
            s.guests.dragging = s.guests.preview && drag.phase != Phase::Up && !drag.cancelled();
            if drag.phase == Phase::Down {
                tx.focus("split", false);
                drag.data = s.guests.left as f32;
            } else {
                split(s, if drag.cancelled() { drag.data } else { drag.data + drag.dx });
            }
        })
        .on_key(|s: &mut Studio, event, tx| {
            let current = s.guests.left as f32;
            let left = match event.key {
                Key::Left => current - 10.0,
                Key::Right => current + 10.0,
                Key::Home => 300.0,
                Key::End => 800.0,
                _ => return false,
            };
            tx.instant();
            split(s, left);
            true
        })
        .child(rect(5.0, 0.0, 1.0, HEIGHT as f32, 0x496253));
    area.child(handle)
}

fn terminal(s: &Studio) -> El {
    let mut panel = rect(240.0, 554.0, 1100.0, 338.0, 0x0b110e).key("console").radius(9.0)
        .border(1.0, Color::srgb(LINE))
        .child(rect(0.0, 0.0, 1100.0, 45.0, PANEL).radius(8.0))
        .child(rect(0.0, 45.0, 1100.0, 1.0, LINE));
    for i in 0..2 {
        let active = s.selected == i;
        let color = if active { ACCENTS[i] } else { MUTED };
        panel = panel.child(button(["shell-tab", "codex-tab"][i], NAMES[i])
            .role("tab").a11y_selected(active).absolute(23.0 + 140.0 * i as f32, 5.0).size(134.0, 35.0)
            .fill(Color::srgb(if active { ACTIVE[i] } else { PANEL }))
            .on_press(move |s: &mut Studio, tx: &mut Tx| s.select(i, tx))
            .child(dot(26.0, 14.0, color))
            .child(label(NAMES[i], 14.0, 600.0, color).absolute(46.0, 8.0)));
    }
    let input = match s.focused {
        Some(TERMINAL) => ["Input · Shell", "Input · Codex"][s.selected],
        Some("work") => "Input · Work",
        Some("review") => "Input · Review",
        _ => "Select a pane",
    };
    panel = panel.child(label(input, 13.0, 500.0, MUTED).absolute(970.0, 13.0));
    if !s.preedit.is_empty() && s.focused != Some(TERMINAL) {
        panel = panel.child(text(&s.preedit).font(TextStyle::new(14.0, 500.0))
            .color(Color::srgb(MINT)).absolute(335.0, 13.0));
    }
    panel.child(s.terminals[s.selected].body(s))
}

pub fn view(s: &Studio, _: &mut Cx<Studio>) -> El {
    let root = el().w_full().h_full().fill(Color::srgb(BG)).child(sidebar(s)).child(header(s));
    if s.parked {
        root.child(rect(575.0, 374.0, 430.0, 190.0, PANEL).radius(14.0).border(1.0, Color::srgb(LINE))
            .key("parked").role("status")
            .child(map(s, 66.0, 43.0).absolute(182.0, 29.0))
            .child(label("Studio is parked", 20.0, 600.0, FG).absolute(135.0, 89.0))
            .child(label("Recover to return to your pages and terminals.", 14.0, 400.0, MUTED)
                .absolute(61.0, 127.0)))
    } else {
        root.child(browsers(s)).child(terminal(s))
    }
}
