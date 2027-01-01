use super::label;
use zeroize::{Zeroize, Zeroizing};

pub(super) enum Key {
    Byte(u8),
    Motion(u8),
    Pasted(u8),
}

impl Key {
    pub(super) fn command(self) -> Option<u8> {
        match self {
            Self::Byte(key) | Self::Motion(key) => Some(key),
            Self::Pasted(_) => None,
        }
    }
}

#[derive(Default)]
pub(in crate::screen) struct Keys {
    escape: bool,
    parameter: Option<u16>,
    paste: bool,
    ending: usize,
}

impl Keys {
    pub(in crate::screen) fn command(&mut self, byte: u8) -> Option<u8> {
        self.feed(byte)?.command()
    }

    // Don't execute typeahead across a change of surface. Still recognize
    // a partial paste delimiter, even when it straddles the transition.
    pub(in crate::screen) fn consume(&mut self, bytes: &[u8]) {
        for &byte in bytes {
            self.feed(byte);
        }
    }

    pub(super) fn feed(&mut self, b: u8) -> Option<Key> {
        if self.paste {
            const END: &[u8] = b"\x1b[201~";
            if b == END[self.ending] {
                self.ending += 1;
                if self.ending == END.len() {
                    self.paste = false;
                    self.ending = 0;
                }
                return None;
            }
            if self.ending != 0 {
                // A literal escape inside a paste invalidates the selector.
                self.ending = usize::from(b == END[0]);
                return Some(Key::Pasted(0x1b));
            }
            return Some(Key::Pasted(b));
        }
        if b == 0x1b {
            self.escape = true;
            self.parameter = None;
            return None;
        }
        if self.escape {
            self.escape = false;
            if matches!(b, b'[' | b'O') {
                self.parameter = Some(0);
            }
            return None;
        }
        if let Some(p) = self.parameter.take() {
            if b.is_ascii_digit() {
                self.parameter = Some(p.saturating_mul(10).saturating_add((b - b'0').into()));
                return None;
            }
            if (0x20..=0x3f).contains(&b) {
                // Consume unsupported modifiers through the final byte.
                self.parameter = Some(u16::MAX);
                return None;
            }
            return Some(Key::Motion(match (p, b) {
                (200, b'~') => {
                    self.paste = true;
                    return None;
                }
                (0, b'A') => b'k',
                (0, b'B') => b'j',
                (0, b'C') => b'l',
                (0, b'D') => b'h',
                (0, b'H') | (1, b'~') => b'g',
                (0, b'F') | (4, b'~') => b'G',
                (5, b'~') => b'b',
                (6, b'~') => b'f',
                _ => return None,
            }));
        }
        Some(Key::Byte(b))
    }
}

const LIMIT: usize = 4096;

#[derive(Default)]
pub(super) struct Filter {
    bytes: Zeroizing<Vec<u8>>,
    invalid: bool,
}

impl Filter {
    pub(super) fn edit(&mut self, key: Key) {
        match key {
            Key::Motion(_) => (),
            Key::Byte(21) => {
                self.bytes.zeroize();
                self.invalid = false;
            }
            _ if self.invalid => (),
            Key::Byte(8 | 127) => while self.bytes.pop().is_some_and(|b| b & 0xc0 == 0x80) {},
            Key::Byte(b) | Key::Pasted(b) => {
                if b.is_ascii_control() || self.bytes.len() == LIMIT {
                    self.invalid = true;
                } else {
                    self.bytes.push(b);
                }
            }
        }
    }

    pub(super) fn take(&mut self) -> Option<Zeroizing<String>> {
        if self.invalid {
            return None;
        }
        let bytes = std::mem::take(&mut *self.bytes);
        match String::from_utf8(bytes) {
            Ok(text) if !text.chars().any(char::is_control) => return Some(Zeroizing::new(text)),
            Ok(mut text) => text.zeroize(),
            Err(error) => error.into_bytes().zeroize(),
        }
        self.invalid = true;
        None
    }

    pub(super) fn draw(&self, out: &mut String, cols: usize) {
        out.push_str("Gentrix | Read only | New filter\r\n");
        if self.invalid {
            out.push_str("Invalid UTF-8, control or >4096 bytes\r\nCtrl+U Clear | Ctrl+G Cancel");
            return;
        }
        out.push_str("/ ");
        // Keep the end visible. Budget two cells for non-ASCII scalars;
        // the terminal can be narrower than the address being pasted.
        if let Ok(text) = str::from_utf8(&self.bytes) {
            let mut room = cols - 6;
            let mut start = 0;
            for (index, c) in text.char_indices().rev() {
                let width = if c.is_ascii() { 1 } else { 2 };
                if room < width {
                    start = index + c.len_utf8();
                    out.push_str("...");
                    break;
                }
                room -= width;
            }
            out.extend(label(&text[start..]));
        } else {
            out.push_str("[incomplete or invalid UTF-8]");
        }
        out.push_str("_\r\nEnter Apply | ^U Clear | Ctrl+G Cancel");
    }
}
