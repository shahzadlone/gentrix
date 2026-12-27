use super::*;
use gpui::rgba;

fn panel(x: f32, y: f32, w: f32, h: f32, fill: u32, edge: u32) -> Div {
    rect(x, y, w, h, fill).rounded(px(8.)).border_1().border_color(rgb(edge))
}

fn dot(x: f32, y: f32, d: f32, color: u32) -> Div {
    rect(x, y, d, d, color).rounded(px(d / 2.))
}

impl Motion {
    fn rail(self) -> Div {
        let phase = if self.animate { self.n } else { 0 };
        let mut rail = rect(0., 0., 200., 900., 0x101211).overflow_hidden()
            .child(rect(199., 0., 1., 900., EDGE));
        for col in 0..12 {
            let head = (col * 383 + phase * (2 + col % 3)) % 1080;
            for row in 0..10 {
                let y = head - row * 17;
                if !(-20..900).contains(&y) { continue; }
                let glyph = ["0", "1", "ア", "7", "ネ", "3", "+"][((row * 5 + col) % 7) as usize];
                rail = rail.child(caption(6. + col as f32 * 16., y as f32, glyph, 11.,
                    if row == 0 { 0x27503a } else if row < 5 { 0x193224 } else { 0x15241b }));
            }
        }
        rail = rail.child(caption(56., 16., "Gentrix", 21., INK).font_weight(FontWeight::BOLD))
            .child(caption(20., 77., "S P A C E S", 11., MUTED))
            .child(rect(30., 136., 1., 64., EDGE))
            .child(rect(30., 244., 1., 25., EDGE))
            .child(panel(40., 139., 148., 33., 0x153023, 0x235538))
            .child(caption(20., 325., "A G E N T S", 11., MUTED))
            .child(rect(30., 383., 1., 89., EDGE));
        for (x, y, w, h) in [(19., 14., 6., 21.), (29., 19., 6., 21.), (39., 14., 6., 21.),
                              (19., 14., 16., 5.), (29., 35., 16., 5.)] {
            rail = rail.child(rect(x, y, w, h, MINT).rounded(px(2.)));
        }
        for (x, y, title, ink) in [(20., 109., "⌄   Laptop", INK), (52., 144., "◇   Ridgeline", MINT),
                (52., 180., "◇   Notes", MUTED), (20., 217., "⌄   Studio", INK),
                (52., 253., "◇   Gentrix", MUTED), (20., 359., "⌄   Gents", INK),
                (66., 396., "Codex", INK), (66., 453., "Pi", INK)] {
            rail = rail.child(caption(x, y, title, 14., ink).font_weight(FontWeight::MEDIUM));
        }
        rail.child(dot(49., 404., 7., MINT)).child(caption(66., 416., "Working", 12., MUTED))
            .child(dot(49., 461., 7., 0xf1bc67)).child(caption(66., 473., "Needs attention", 12., 0xf1bc67))
            .child(rect(20., 831., 160., 1., EDGE)).child(dot(20., 855., 8., MINT))
            .child(caption(40., 848., "Laptop", 14., INK)).child(caption(40., 868., "Local session", 12., MUTED))
    }

    pub(super) fn shell(self) -> Div {
        let mut base = div().size_full().child(self.rail())
            .child(caption(215., 15., "Laptop   /", 15., MUTED))
            .child(caption(300., 15., "Ridgeline", 16., INK).font_weight(FontWeight::SEMIBOLD))
            .child(caption(1149., 15., "Files", 14., MUTED))
            .child(rect(1203., 19., 1., 15., EDGE)).child(caption(1223., 15., "Changes", 14., MUTED))
            .child(rect(212., 51., 1120., 1., EDGE));
        if self.park == 0 {
            let mut tab = panel(212., 59., 218., 59., 0x14261d, 0x33754e)
                .child(caption(88., 9., "Design", 15., INK).font_weight(FontWeight::SEMIBOLD))
                .child(caption(88., 29., "4 panes", 12., MUTED));
            for i in 0..4 {
                let col = i % 2;
                let fill = if self.zone == 2 * col - 1 { MINT } else if i < 2 { 0x46805f } else { 0x2d513e };
                tab = tab.child(rect(13. + col as f32 * 30., if i < 2 { 10. } else { 26. }, 27.,
                    if i < 2 { 13. } else { 21. }, fill).rounded(px(2.)));
            }
            base = base.child(tab);
        }
        let review = if self.park == 1000 { 212. } else { 440. };
        base.child(panel(review, 59., 180., 59., PANEL, EDGE)
                .child(rect(13., 12., 24., 33., EDGE).rounded(px(2.)))
                .child(rect(40., 12., 17., 33., 0x4d534f).rounded(px(2.)))
                .child(caption(73., 9., "Review", 14., INK)).child(caption(73., 29., "2 panes", 12., MUTED)))
            .child(panel(1140., 69., 140., 38., PANEL, EDGE)
                .child(caption(20., 7., "Parked", 14., MUTED))
                .child(dot(96., 7., 22., 0x20382a))
                .child(caption(103., 7., if self.park == 1000 { "1" } else { "0" }, 13., MINT)))
    }

    pub(super) fn preview(self) -> Div {
        let left = self.zone < 0;
        rect(if left { LEFT } else { LEFT + 560. }, 138., 560., 746., BASE)
            .bg(rgba(0x3ce48724)).border_2().border_color(rgb(MINT)).rounded(px(7.))
            .child(rect(213., 350., 130., 42., MINT).rounded(px(21.))
                .child(caption(25., 10., if left { "← Dock left" } else { "Dock right →" }, 15., BASE)
                    .font_weight(FontWeight::BOLD)))
    }

    pub(super) fn trail(self) -> Div {
        div().absolute().inset_0().children((1..=7).map(|i| {
            let d = i as f32 * 1.55;
            dot(self.x as f32 - (7 - i) as f32 * 11. - d / 2., self.y as f32 - d / 2., d, MINT)
                .opacity(i as f32 / 7.)
        }))
    }

    pub(super) fn parking(self) -> Div {
        if self.park == 1000 {
            return div().absolute().inset_0().child(caption(708., 462., "Tab parked", 24., INK)
                .font_weight(FontWeight::SEMIBOLD)).child(caption(703., 501., "Press F8 to restore", 15., MUTED));
        }
        let t = self.park as f32 / 1000.;
        let scale = 1. - 0.94 * t;
        let x = 772. + 438. * t * t - 560. * scale;
        let y = 511. - 423. * t * t - 373. * scale;
        let mut card = panel(x, y, 1120. * scale, 746. * scale, BASE, MINT).opacity(1. - t * 0.48);
        for i in 0..4 {
            let col = (i % 2) as f32;
            let top = i < 2;
            let mut pane = panel((6. + col * 558.) * scale, if top { 6. } else { 267. } * scale,
                550. * scale, if top { 254. } else { 471. } * scale, PANEL, EDGE)
                .child(dot(16. * scale, 16. * scale, 10. * scale, MINT))
                .child(rect(38. * scale, 16. * scale, 88. * scale, 9. * scale, MUTED));
            for r in 0..if top { 10 } else { 14 } {
                let len = 150. + ((r * 113 + i * 63) % 340) as f32;
                pane = pane.child(rect(18. * scale, (46. + r as f32 * if top { 19. } else { 29. }) * scale,
                    len * scale, if top { 6. } else { 14. } * scale,
                    if r % 5 == 0 { 0x31644a } else { 0x353a37 }).rounded(px(2.)));
            }
            card = card.child(pane);
        }
        card
    }
}
