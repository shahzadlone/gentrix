use super::{Pane, wire::Motion};
use eframe::egui::{
    self, Align, Align2, Color32, FontId, Painter, Rect, RichText, StrokeKind, Ui, pos2, vec2,
};

pub const CANVAS: Color32 = Color32::from_gray(11);
pub const PANEL: Color32 = Color32::from_gray(20);
pub const RULE: Color32 = Color32::from_gray(50);
pub const INK: Color32 = Color32::from_rgb(239, 242, 240);
pub const MUTED: Color32 = Color32::from_rgb(162, 172, 166);
pub const MINT: Color32 = Color32::from_rgb(60, 228, 135);
const SELECTED: Color32 = Color32::from_rgb(18, 42, 30);
const GREEN: Color32 = Color32::from_rgb(41, 98, 67);
const AMBER: Color32 = Color32::from_rgb(243, 191, 97);

pub fn rect(x: f32, y: f32, w: f32, h: f32) -> Rect {
    Rect::from_min_size(pos2(x, y), vec2(w, h))
}

pub fn panel(p: &Painter, bounds: Rect, radius: u8, fill: Color32, border: Color32) {
    p.rect(bounds, radius, fill, (1., border), StrokeKind::Inside);
}

pub fn label(ui: &mut Ui, x: f32, y: f32, width: f32, text: &str, size: f32, color: Color32) {
    let mut line = ui.new_child(egui::UiBuilder::new()
        .max_rect(rect(x, y - 12., width, 24.))
        .layout(egui::Layout::left_to_right(Align::Center)));
    let text = RichText::new(text).size(size).color(color);
    line.add(egui::Label::new(text).truncate().selectable(false));
}

fn rain(p: &Painter, phase: u8) {
    let glyphs = ["0", "カ", "1", "ハ", ":", "チ", "7", "ナ", "ア", "4", "シ"];
    for col in 0..11 {
        let head = (col * 367 + col * col * 11 + usize::from(phase) * (2 + col % 4)) % 1050;
        for row in 0..15 {
            let y = head as f32 - row as f32 * 16.;
            if (8.0..893.).contains(&y) {
                let glyph = glyphs[(col * 7 + row * row + row) % glyphs.len()];
                let color = MINT.linear_multiply((0.24 - 0.015 * row as f32) * if y < 530. { 0.48 } else { 1. });
                p.text(pos2(10. + col as f32 * 18., y), Align2::CENTER_CENTER,
                    glyph, FontId::monospace(11.), color);
            }
        }
    }
}

fn weave(p: &Painter) {
    // The three interlocking strands of the design/marks/weave.svg mark.
    let point = |x, y| pos2(14. + x * 0.32, 11. + y * 0.32);
    let strand = |path: &[(f32, f32)]| {
        for pair in path.windows(2) {
            let [(x, y), (u, v)] = [pair[0], pair[1]];
            p.line_segment([point(x, y), point(u, v)], (2., MINT));
        }
    };
    strand(&[(83.,21.), (58.,7.), (51.,5.), (44.,7.), (27.,17.), (17.,27.),
        (13.,41.), (13.,73.), (44.,91.), (69.,77.), (79.,67.), (83.,53.), (83.,37.), (55.,53.)]);
    strand(&[(27.,81.), (27.,53.), (31.,39.), (41.,29.), (69.,13.)]);
    strand(&[(83.,21.), (48.,41.), (43.,46.), (41.,53.), (41.,73.), (62.,61.), (68.,55.), (69.,45.)]);
}

fn sidebar(ui: &mut Ui, m: &Motion) {
    let p = ui.painter();
    p.rect_filled(rect(0., 0., 199., 900.), 0, Color32::from_gray(16));
    p.rect_filled(rect(199., 0., 1., 900.), 0, RULE);
    rain(p, if m.animate { m.clock } else { 0 });
    weave(p);
    for y in [52., 283., 840.] {
        p.rect_filled(rect(16., y, 167., 1.), 0, RULE);
    }
    for (y, h) in [(119., 64.), (227., 28.), (357., 96.)] {
        p.rect_filled(rect(26., y, 1., h), 0, RULE);
    }
    for y in [148., 182., 252., 393., 453.] {
        p.rect_filled(rect(26., y, 13., 1.), 0, RULE);
    }
    panel(p, rect(36., 132., 151., 32.), 6, SELECTED, GREEN);
    for y in [112., 218.] {
        p.rect_stroke(rect(18., y - 6., 16., 11.), 2, (1., MUTED), StrokeKind::Inside);
        p.rect_filled(rect(16., y + 7., 20., 1.), 0, MUTED);
    }
    p.circle_filled(pos2(26., 352.), 6., GREEN);
    p.circle_filled(pos2(26., 352.), 3., MINT);
    p.circle_filled(pos2(50., 393.), 3., MINT);
    p.circle_filled(pos2(50., 453.), 3., AMBER);
    p.circle_filled(pos2(175., 148.), 3., MINT);
    for (x, y, text, size, color) in [
        (53., 26., "Gentrix", 22., INK),
        (18., 79., "S P A C E S", 11., MUTED),
        (46., 112., "Laptop", 16., INK),
        (49., 148., "Ridgeline", 15., MINT),
        (49., 182., "Notes", 15., MUTED),
        (46., 218., "Studio", 16., INK),
        (49., 252., "Gentrix", 15., MUTED),
        (18., 314., "A G E N T S", 11., MUTED),
        (46., 352., "Gents", 16., INK),
        (62., 393., "Codex", 15., INK),
        (62., 414., "Working", 13., MINT),
        (62., 453., "Pi", 15., INK),
        (62., 474., "Needs attention", 13., AMBER),
        (18., 869., "F8", 14., INK),
        (47., 869., "Park / restore tab", 14., MUTED),
    ] {
        label(ui, x, y, 190. - x, text, size, color);
    }
}

fn split_map(p: &Painter, x: f32, y: f32, dock: i8) {
    panel(p, rect(x, y, 54., 38.), 5, CANVAS, GREEN);
    for col in 0..2 {
        let active = dock == [-1, 1][col];
        for row in 0..2 {
            let color = if active { MINT } else if dock != 0 { RULE } else { [GREEN, Color32::from_gray(92)][row] };
            p.rect_filled(rect(x + 4. + col as f32 * 24., y + 4. + row as f32 * 16., 22., 14.), 2, color);
        }
    }
}

pub fn surround(ui: &mut Ui, m: &Motion) {
    ui.painter().rect_filled(ui.max_rect(), 0, CANVAS);
    sidebar(ui, m);
    let p = ui.painter();
    p.rect_filled(rect(200., 52., 1144., 1.), 0, RULE);
    p.rect_filled(rect(200., 125., 1144., 1.), 0, RULE);
    p.rect_filled(rect(1194., 19., 1., 14.), 0, RULE);
    let visible = m.parking == 0;
    if visible {
        panel(p, rect(212., 60., 218., 57.), 8, SELECTED, GREEN);
        split_map(p, 224., 69., m.dock);
    }
    let next = if visible { 438. } else { 212. };
    panel(p, rect(next, 60., 180., 57.), 8, PANEL, RULE);
    for (dx, w) in [(13., 15.), (30., 24.)] {
        p.rect_filled(rect(next + dx, 72., w, 32.), 3, Color32::from_gray(62));
    }
    let parked = m.parking == 1000;
    panel(p, rect(1132., 69., 156., 38.), 8, PANEL, if parked { GREEN } else { RULE });
    p.rect_stroke(rect(1148., 82., 14., 13.), 2, (1., MUTED), StrokeKind::Inside);
    p.rect_filled(rect(1146., 81., 18., 3.), 1, MUTED);
    p.rect_filled(rect(1152., 87., 6., 1.), 0, MUTED);
    p.circle_filled(pos2(1265., 88.), 11., if parked { GREEN } else { RULE });
    for (x, y, text, size, color) in [
        (220., 26., "Laptop", 17., MUTED), (290., 26., "/", 16., MUTED),
        (311., 26., "Ridgeline", 19., INK), (1140., 26., "Files", 15., MUTED),
        (1214., 26., "Changes", 15., MUTED), (next + 70., 88., "Review", 16., MUTED),
        (1173., 88., "Parked", 15., INK), (1261., 88., if parked { "1" } else { "0" }, 13., INK),
    ] {
        label(ui, x, y, 118., text, size, color);
    }
    if visible {
        label(ui, 292., 79., 120., "Design", 16., INK);
        label(ui, 292., 99., 120., "4 panes", 12., MUTED);
    }
}

pub fn parking(ui: &mut Ui, m: &Motion, panes: &[Pane; 2]) {
    if m.parking == 1000 {
        split_map(ui.painter(), 745., 434., 0);
        label(ui, 717., 503., 180., "Tab parked", 22., INK);
        label(ui, 696., 535., 220., "Press F8 to restore Design", 14., MUTED);
        return;
    }
    // Reuse guest textures; derive the miniature's terminal rows from the
    // current read-only views, without re-instantiating hidden input widgets.
    let p = ui.painter();
    let t = (f32::from(m.parking) / 1000.).powi(2);
    let s = 1. - 0.965 * t;
    let origin = pos2(772. + 438. * t, 511. - 423. * t) - vec2(560., 373.) * s;
    let tile = |x, y, w, h| Rect::from_min_size(origin + vec2(x, y) * s, vec2(w, h) * s);
    panel(p, tile(0., 0., 1120., 746.), 6, CANVAS, MINT);
    for (side, pane) in panes.iter().enumerate() {
        let x = 560. * side as f32;
        panel(p, tile(x + 4., 4., 552., 256.), 5, PANEL, RULE);
        p.rect_filled(tile(x + 15., 13., 58., 8.), 2, MINT);
        p.rect_filled(tile(x + 408., 10., 16., 16.), 0, pane.view.marker);
        for (i, line) in pane.view.transcript.lines().enumerate() {
            let width = (line.len() as f32 * 7.).min(514.);
            if width > 0. {
                p.rect_filled(tile(x + 16., 44. + i as f32 * 17., width, 6.), 2, MUTED);
            }
        }
        panel(p, tile(x + 12., 218., 536., 32.), 4, CANVAS, RULE);
        p.rect_filled(tile(x + 4., 264., 552., 32.), 4, PANEL);
        p.rect_filled(tile(x + 16., 276., 68., 8.), 2, MINT);
        let bounds = tile(x + 4., 298., 552., 444.);
        if let Some(texture) = &pane.texture {
            p.image(texture.id(), bounds, rect(0., 0., 1., 1.), Color32::from_gray(220));
        } else {
            p.rect_filled(bounds, 4, PANEL);
        }
    }
}

pub fn effects(ui: &mut Ui, m: &Motion) {
    if m.dock != 0 && m.parking == 0 {
        let left = m.dock < 0;
        let x = if left { 212. } else { 772. };
        let p = ui.painter();
        let bounds = rect(x, 138., 560., 746.);
        p.rect(bounds, 8, MINT.linear_multiply(0.16), (3., MINT), StrokeKind::Inside);
        panel(p, rect(x + 218., 487., 124., 42.), 9, SELECTED, MINT);
        label(ui, x + 240., 508., 98., if left { "Dock left" } else { "Dock right" }, 17., MINT);
    }
    let p = ui.painter();
    if m.animate {
        for i in 0..8 {
            let k = i as f32;
            p.circle_filled(m.pointer - vec2(k * 10., 0.), 5. - 0.58 * k, MINT.linear_multiply(1. - 0.12 * k));
        }
    }
    p.rect_filled(rect(1315., 20., 10., 10.), 0, Color32::from_rgb(60 + 12 * (m.clock % 16), 220, 100));
}
