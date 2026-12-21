use super::{Studio, TERMINAL, ui};
use rune::{Color, Cursor, El, GridRow, Key, KeyEvent, TextStyle, Tx, el, grid, text};
use std::{io::{self, Write}, rc::Rc};

const COLS: u16 = 114;
const LINE: f32 = 21.0;

pub struct Snapshot {
    pub index: usize,
    cursor: (u16, u16),
    text: String,
}

impl Snapshot {
    pub fn parse(line: String) -> Option<Self> {
        let mut fields = line.strip_prefix("grid ")?.splitn(4, ' ');
        let index = match fields.next()? {
            "0" => 0,
            "1" => 1,
            _ => return None,
        };
        let cursor = (fields.next()?.parse().ok()?, fields.next()?.parse().ok()?);
        let len = fields.next()?.len();
        if len % 2 != 0 {
            return None;
        }
        // Decode in the input buffer on the reader thread, before the UI job.
        let mut bytes = line.into_bytes();
        let start = bytes.len() - len;
        for i in 0..len / 2 {
            let j = start + i * 2;
            let hi = (bytes[j] as char).to_digit(16)?;
            let lo = (bytes[j + 1] as char).to_digit(16)?;
            bytes[i] = ((hi << 4) | lo) as u8;
        }
        bytes.truncate(len / 2);
        Some(Self { index, cursor, text: String::from_utf8(bytes).ok()? })
    }
}

#[derive(Default)]
pub struct Terminal {
    rows: Vec<Rc<GridRow>>,
    cursor: (u16, u16),
}

fn font() -> TextStyle {
    TextStyle::new(15.0, 400.0).mono().lh(LINE)
}

impl Terminal {
    pub fn update(&mut self, snapshot: Snapshot) -> bool {
        let mut changed = self.cursor != snapshot.cursor;
        self.cursor = snapshot.cursor;
        let mut count = 0;
        for (i, row) in snapshot.text.split('\n').enumerate() {
            count += 1;
            if self.rows.get(i).is_some_and(|old| old.text() == row) {
                continue;
            }
            // Rune caches shaped runs by GridRow identity.
            let next = Rc::new(GridRow::new(row, vec![], font()).color(Color::srgb(0xd5e6dc)));
            if i == self.rows.len() {
                self.rows.push(next);
            } else {
                self.rows[i] = next;
            }
            changed = true;
        }
        changed |= self.rows.len() != count;
        self.rows.truncate(count);
        changed
    }

    pub fn body(&self, s: &Studio) -> El {
        let focused = s.focused == Some(TERMINAL);
        let cell = rune::text::advance("M", font());
        let (col, row) = self.cursor;
        let mut screen = grid(COLS, cell, LINE, self.rows.clone())
            .absolute(19.0, 17.0)
            .grid_caret(col, row);
        if focused {
            screen = screen.ime_cursor().grid_caret_color(Color::srgb(ui::MINT).alpha(0.42));
        }
        let mut body = el().absolute(0.0, 46.0).size(1100.0, 292.0)
            .key(TERMINAL).role("group").label_static(["Shell terminal", "Codex terminal"][s.selected])
            .focusable(true).cursor(Cursor::Text).hit()
            .on_focus_change(|s: &mut Studio, active, _| s.focus(TERMINAL, active))
            .on_key(Studio::key)
            .on_press(|_: &mut Studio, tx: &mut Tx| tx.focus(TERMINAL, false))
            .child(screen);
        if focused {
            let x = 19.0 + f32::from(col) * cell;
            let y = 17.0 + f32::from(row) * LINE;
            body = body.child(ui::rect(x, y + LINE - 2.0, cell, 2.0, ui::MINT));
            if !s.preedit.is_empty() {
                body = body.child(text(&s.preedit).font(font()).absolute(x, y)
                    .fill(Color::srgb(0x183f31)).color(Color::srgb(ui::MINT)));
            }
        }
        body
    }
}

pub fn send(index: usize, bytes: &[u8]) {
    if bytes.is_empty() {
        return;
    }
    let mut out = io::stdout().lock();
    write!(out, "key {index} ").unwrap();
    for byte in bytes {
        write!(out, "{byte:02x}").unwrap();
    }
    writeln!(out).and_then(|_| out.flush()).unwrap();
}

pub fn key(index: usize, event: &KeyEvent) -> bool {
    let control;
    let bytes: &[u8] = match &event.key {
        Key::Text(text) if !event.is_command_chord() => text.as_bytes(),
        Key::Command(c) if c.is_ascii_alphabetic() && !event.mods.alt => {
            control = [*c as u8 & 0x1f];
            &control
        }
        Key::Enter => b"\r",
        Key::Escape => b"\x1b",
        Key::Backspace => b"\x7f",
        Key::Tab => b"\t",
        Key::Up => b"\x1b[A",
        Key::Down => b"\x1b[B",
        Key::Right => b"\x1b[C",
        Key::Left => b"\x1b[D",
        Key::Home => b"\x1b[H",
        Key::End => b"\x1b[F",
        Key::Insert => b"\x1b[2~",
        Key::Delete => b"\x1b[3~",
        Key::PageUp => b"\x1b[5~",
        Key::PageDown => b"\x1b[6~",
        _ => return false,
    };
    send(index, bytes);
    true
}
