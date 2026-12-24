use super::{Scene, Studio};
use gpui::{
    Context, Div, ElementInputHandler, MouseButton, MouseDownEvent, MouseMoveEvent, MouseUpEvent,
    ObjectFit, Role, Window, canvas, div, img, prelude::*, px, rgb,
};
const MINT: u32 = 0x41e58c;
const PAPER: u32 = 0x0d1210;
const TEXT: u32 = 0xe1ece5;
const DIM: u32 = 0x9bb3a7;
fn rect(x: f32, y: f32, w: f32, h: f32) -> Div {
    div().absolute().left(px(x)).top(px(y)).w(px(w)).h(px(h))
}
fn label(x: f32, y: f32, w: f32, s: &'static str, color: u32) -> Div {
    rect(x, y, w, 24.).text_color(rgb(color)).child(s)
}
fn tab(x: f32, y: f32, w: f32, s: &'static str, on: bool) -> impl IntoElement {
    rect(x, y, w, 34.)
        .id(s)
        .role(Role::Button)
        .aria_label(s)
        .flex()
        .items_center()
        .justify_center()
        .rounded_md()
        .bg(rgb(if on { 0x143724 } else { 0x161e1a }))
        .text_color(rgb(if on { MINT } else { TEXT }))
        .child(s)
}
impl Studio {
    fn chrome(&self) -> Div {
        let mut rail = rect(0., 0., 1344., 900.)
            .bg(rgb(0x0b100e))
            .child(
                rect(0., 0., 240., 900.)
                    .border_r_1()
                    .border_color(rgb(0x233129)),
            )
            .child(label(22., 22., 202., "Gentrix", TEXT).text_size(px(25.)))
            .child(
                rect(16., 87., 204., 70.)
                    .rounded_lg()
                    .bg(rgb(0x12251d))
                    .child(label(14., 9., 150., "Laptop  /  Gentrix", MINT))
                    .child(label(14., 34., 180., "Studio    ·    3 panes", DIM)),
            )
            .child(label(22., 170., 150., "AGENTS", DIM).text_size(px(12.)))
            .child(tab(16., 205., 100., "Nested", !self.inbox))
            .child(tab(122., 205., 98., "Inbox", self.inbox))
            .child(
                label(
                    20.,
                    249.,
                    202.,
                    if self.inbox {
                        "EDITOR INPUT"
                    } else {
                        "GENTRIX"
                    },
                    DIM,
                )
                .text_size(px(11.)),
            )
            .child(tab(16., 274., 204., "Shell   /   Vim", self.selected == 0))
            .child(tab(
                if self.inbox { 16. } else { 32. },
                334.,
                if self.inbox { 204. } else { 188. },
                "Codex   /   CLI",
                self.selected == 1,
            ))
            .child(tab(
                16.,
                823.,
                204.,
                if self.matrix {
                    "Matrix   ·   On"
                } else {
                    "Matrix   ·   Off"
                },
                self.matrix,
            ))
            .child(label(262., 20., 270., "Studio", TEXT).text_size(px(21.)))
            .child(label(
                362.,
                23.,
                460.,
                if self.parked {
                    "Parked"
                } else {
                    "Two browsers   /   Terminal"
                },
                DIM,
            ))
            .child(tab(
                1195.,
                15.,
                124.,
                if self.parked { "Recover" } else { "Park" },
                self.parked,
            ));
        if self.inbox {
            rail = rail.child(label(20., 310., 192., "CLI INPUT", DIM).text_size(px(11.)));
        }
        if self.matrix {
            let mut rain = rect(16., 412., 202., 366.)
                .overflow_hidden()
                .font_family("DejaVu Sans Mono")
                .text_size(px(12.));
            for i in 0..11 {
                let offset = (self.tick * (i % 4 + 2) + i * 83) % 440;
                for j in 0..6 {
                    rain = rain.child(label(
                        (i * 19) as f32,
                        offset as f32 - 15. * j as f32,
                        14.,
                        if (i + j + self.tick / 6).is_multiple_of(3) {
                            "1"
                        } else {
                            "0"
                        },
                        [0x4ecd91, 0x259e64, 0x186138, 0x13482e, 0x123723, 0x102a1a][j],
                    ));
                }
            }
            rail = rail.child(rain);
        }
        if self.parked {
            return rail.child(
                rect(550., 355., 500., 150.)
                    .bg(rgb(0x11241b))
                    .rounded_xl()
                    .child(label(28., 32., 420., "Studio is parked", MINT).text_size(px(26.)))
                    .child(label(
                        28.,
                        82.,
                        458.,
                        "Both terminals and browser drafts remain live.",
                        TEXT,
                    )),
            );
        }
        rail.child(tab(254., 558., 132., "Shell", self.selected == 0))
            .child(tab(392., 558., 132., "Codex", self.selected == 1))
            .child(label(
                1062.,
                564.,
                240.,
                if self.page.is_some() {
                    "Browser input"
                } else {
                    "Terminal input"
                },
                DIM,
            ))
    }
}
impl Render for Studio {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let studio = self.scene == Scene::Studio;
        let mut root = div()
            .id("gentrix")
            .role(Role::Application)
            .aria_label("Gentrix")
            .size_full()
            .overflow_hidden()
            .bg(rgb(PAPER))
            .font_family("DejaVu Sans")
            .text_size(px(14.))
            .text_color(rgb(TEXT))
            .track_focus(&self.focus)
            .on_mouse_down(
                MouseButton::Left,
                cx.listener(|s, e: &MouseDownEvent, w, cx| s.pointer("down", e.position, w, cx)),
            )
            .on_mouse_move(
                cx.listener(|s, e: &MouseMoveEvent, w, cx| s.pointer("move", e.position, w, cx)),
            )
            .on_mouse_up(
                MouseButton::Left,
                cx.listener(|s, e: &MouseUpEvent, w, cx| s.pointer("up", e.position, w, cx)),
            )
            .on_key_down(cx.listener(Self::key));
        if studio {
            root = root.child(self.chrome());
        }
        let (x, y) = if studio { (240., 68.) } else { (0., 0.) };
        if let Some(b) = &self.browser
            && !self.parked
        {
            let width = if b.preview { b.target } else { b.shown };
            for i in 0..if self.scene == Scene::Workspace { 1 } else { 2 } {
                let w = if i == 0 { width } else { 1100 - width };
                let panel = rect(
                    if i == 0 { x } else { x + width as f32 },
                    y,
                    w as f32,
                    if self.scene == Scene::Workspace {
                        960.
                    } else {
                        480.
                    },
                )
                .overflow_hidden();
                if b.lost[i] {
                    root = root.child(panel.bg(rgb(0x231d12)).child(label(
                        32.,
                        180.,
                        258.,
                        "Page stopped · draft unavailable",
                        0xffb454,
                    )));
                } else if let Some(frame) = &b.images[i] {
                    root = root.child(
                        panel.child(img(frame.clone()).size_full().object_fit(ObjectFit::Fill)),
                    );
                }
            }
            if studio {
                root = root.child(
                    rect(x + width as f32 - 2., y + 215., 4., 44.)
                        .rounded_md()
                        .bg(rgb(MINT)),
                );
            }
        }
        if self.stopped {
            root = root.child(label(
                x + 40.,
                y + 200.,
                760.,
                "Browser stopped. Page drafts may be lost. Shell still connected.",
                0xffb454,
            ));
        }
        if self.overlay {
            root = root.child(rect(400., 175., 300., 80.).bg(rgb(MINT)).child(label(
                57.,
                28.,
                242.,
                "Search across panes",
                PAPER,
            )));
        }
        if !self.parked && self.scene != Scene::Workspace {
            let g = &self.grids[self.selected];
            let mut grid = rect(
                if studio { 259. } else { 10. },
                if studio { 616. } else { 492. },
                1080.,
                if studio { 270. } else { 185. },
            )
            .id("grid")
            .role(Role::Group)
            .aria_label(if self.selected == 0 {
                "Shell terminal"
            } else {
                "Codex terminal"
            })
            .font_family("DejaVu Sans Mono")
            .text_size(px(if studio { 15. } else { 16. }))
            .text_color(rgb(if studio { TEXT } else { MINT }));
            let line = if studio { 21. } else { 22. };
            for (i, row) in g.rows.iter().enumerate() {
                grid = grid.child(
                    rect(0., i as f32 * line, 1080., line)
                        .id(("row", i))
                        .role(Role::Label)
                        .aria_label(row.clone())
                        .line_height(px(line))
                        .whitespace_nowrap()
                        .child(row.clone()),
                );
            }
            root = root.child(grid);
            if studio && self.page.is_none() && self.focus.is_focused(window) {
                let (x, y) = g.caret();
                root = root.child(rect(x, y + 19., 9., 2.).bg(rgb(MINT)));
            }
        }
        if !self.parked && !self.overlay {
            let entity = cx.entity();
            let handle = self.focus.clone();
            root = root.child(
                canvas(
                    |_, _, _| (),
                    move |bounds, _, window, cx| {
                        window.handle_input(&handle, ElementInputHandler::new(bounds, entity), cx)
                    },
                )
                .absolute()
                .size_full(),
            );
            if !self.preedit.is_empty() {
                let (x, y) = if self.page.is_some() {
                    (f32::from(self.spot.x), f32::from(self.spot.y))
                } else {
                    self.grids[self.selected].caret()
                };
                root = root.child(
                    rect(x, y, 170., 25.)
                        .bg(rgb(0x123d27))
                        .child(self.preedit.clone()),
                );
            }
        }
        root
    }
}
