//! Read-only task picker. No connection used by this surface ever attaches.
mod input;
use super::{Client, Screen, project, resize, wait};
use crate::search;
use gentrix_protocol::{Instance, Location, Selector, Size};
pub(super) use input::Keys;
use input::{Filter, Key};
use std::{
    fmt::Write,
    io::{self, Read},
};
use zeroize::Zeroizing;

const HELP: &str = "Arrows Choose | / Filter | Enter View | r Refresh | q Quit";

// Only local chrome supplies terminal controls. In particular a name must
// not be able to reverse the order of the status, address or selection mark.
fn label(text: &str) -> impl Iterator<Item = char> + '_ {
    text.chars().map(|c| match c {
        '\u{061c}'
        | '\u{200e}'
        | '\u{200f}'
        | '\u{2028}'..='\u{202e}'
        | '\u{2066}'..='\u{2069}' => '�',
        _ if c.is_control() => '�',
        _ => c,
    })
}

#[derive(Default)]
struct Picker {
    rows: Vec<(Location, String)>,
    selected: Option<usize>,
    top: usize,
    message: &'static str,
    buffer: Zeroizing<String>,
    filter: Option<Filter>,
}

impl Picker {
    fn current(&self) -> Option<&Location> {
        self.selected.map(|i| &self.rows[i].0)
    }

    fn refresh(&mut self, client: &mut Client, query: &str) -> io::Result<()> {
        let rows = search::choices(client, query)?;
        let previous = self.current();
        let selected = previous.and_then(|old| {
            rows.iter()
                .position(|(row, _)| row.task == old.task && row.target == old.target)
        });
        if previous.is_some() && selected.is_none() {
            self.message = "Original no longer listed. Choose again.";
        }
        self.selected = selected;
        self.rows = rows;
        Ok(())
    }

    fn draw(&mut self, screen: &Screen, query: &str, size: Size) -> io::Result<usize> {
        let cols = if size.cols == 0 {
            80
        } else {
            usize::from(size.cols)
        };
        let height = if size.rows == 0 {
            24
        } else {
            usize::from(size.rows)
        };
        let out = &mut self.buffer;
        out.clear();
        out.push_str("\x1b[?25l\x1b[0m\x1b[H\x1b[2J");
        if cols < 40 || height < 5 {
            out.push_str(if self.filter.is_some() {
                "Ctrl+G Cancel | Enlarge to 40 x 5"
            } else {
                "q Quit | Enlarge to 40 x 5 to choose"
            });
            screen.paint(out.as_bytes())?;
            return Ok(0);
        }
        let page = height - 3;
        if let Some(filter) = &self.filter {
            filter.draw(out, cols);
            screen.paint(out.as_bytes())?;
            return Ok(page);
        }
        let total = self.rows.len();
        self.top = self.top.min(total.saturating_sub(page));
        if let Some(i) = self.selected {
            self.top = self.top.clamp((i + 1).saturating_sub(page), i);
        }
        write!(out, "\x1b[1mGentrix | Read only | {total} pane").unwrap();
        if total != 1 {
            out.push('s');
        }
        if !query.is_empty() {
            out.push_str(" | ");
            out.extend(label(query).take(cols.saturating_sub(34)));
        }
        out.push_str("\x1b[0m");
        if self.rows.is_empty() {
            out.push_str("\r\nNo matching panes. r to check again.");
        }
        for (i, (row, space)) in self.rows.iter().enumerate().skip(self.top).take(page) {
            out.push_str(if Some(i) == self.selected {
                "\r\n\x1b[7m> "
            } else {
                "\r\n  "
            });
            let state = if row.ended {
                "ended"
            } else if row.parked {
                "parked"
            } else {
                "open"
            };
            write!(out, "{state:6}  {:.8}  ", row.task.to_string()).unwrap();
            let room = cols - 23;
            let space_cols = (room / 3).min(space.chars().count());
            out.extend(label(row.purpose.as_deref().unwrap_or("Terminal")).take(room - space_cols));
            out.push_str(" | ");
            out.extend(label(space).take(space_cols));
            out.push_str("\x1b[0m");
        }
        write!(out, "\x1b[{};1H", height - 1).unwrap();
        if let Some(i) = self.selected {
            write!(out, "task:{}", self.rows[i].0.task).unwrap();
            if cols >= 80 {
                write!(out, " | tab:{}", self.rows[i].0.tab).unwrap();
            }
        } else {
            out.push_str("Choose a pane to inspect its screen.");
        }
        write!(out, "\x1b[{height};1H").unwrap();
        let help = if cols < HELP.len() {
            "j/k | / Find | Enter View | r | q Quit"
        } else {
            HELP
        };
        out.extend(
            if self.message.is_empty() {
                help
            } else {
                self.message
            }
            .chars()
            .take(cols),
        );
        screen.paint(out.as_bytes())?;
        Ok(page)
    }

    fn navigate(&mut self, key: u8, page: usize) {
        if self.rows.is_empty() {
            return;
        }
        let last = self.rows.len() - 1;
        self.selected = Some(match key {
            b'g' => 0,
            b'G' => last,
            b'j' | b'f' => self
                .selected
                .map_or(0, |i| (i + if key == b'f' { page } else { 1 }).min(last)),
            b'k' | b'b' => self.selected.map_or(last, |i| {
                i.saturating_sub(if key == b'b' { page } else { 1 })
            }),
            _ => return,
        });
    }
}

fn pinned(client: Client, original: Instance) -> io::Result<Client> {
    if client.instance() != original {
        return Err(io::Error::other("original keeper changed"));
    }
    Ok(client)
}

fn preview(screen: &Screen, row: &Location, keys: &mut Keys) -> io::Result<&'static str> {
    let mut reader = pinned(Client::text_view()?, row.target.instance)?;
    if reader.resolve(Selector::Task(row.task))? != *row {
        return Ok("Placement changed. Check before Enter.");
    }
    let task = format!("task:{}", row.task);
    screen.paint(b"\x1b[0m\x1b[H\x1b[2JReading screen... Ctrl+] Back")?;
    project(screen, reader, row.target, None, Some((&task, keys)))?;
    Ok("")
}

pub(crate) fn browse(mut client: Client, initial: &str) -> io::Result<()> {
    let original = client.instance();
    let screen = Screen::enter(true)?;
    let mut resize = resize::Resize::watch()?;
    let mut picker = Picker::default();
    let mut keys = Keys::default();
    let mut input = Zeroizing::new([0; 1024]);
    let mut applied = None;
    picker.refresh(&mut client, initial)?;
    loop {
        let query = applied.as_deref().map_or(initial, String::as_str);
        let page = picker.draw(&screen, query, resize::dimensions()?)?;
        let ready = wait(&mut resize, None)?;
        if !ready.keys {
            continue;
        }
        let n = io::stdin().read(&mut input[..])?;
        if n == 0 {
            return Ok(());
        }
        let mut moved = false;
        let mut bytes = input[..n].iter();
        while let Some(&b) = bytes.next() {
            let Some(key) = keys.feed(b) else {
                continue;
            };
            if let Some(filter) = &mut picker.filter {
                match key {
                    Key::Byte(3) => return Ok(()),
                    Key::Byte(7 | 0x1d) => picker.filter = None,
                    Key::Byte(b'\r' | b'\n') => {
                        if page > 0
                            && !ready.resized
                            && let Some(text) = filter.take()
                        {
                            picker.filter = None;
                            picker.selected = None;
                            picker.top = 0;
                            picker.refresh(&mut client, &text)?;
                            applied = Some(text);
                        }
                    }
                    _ => {
                        filter.edit(key);
                        continue;
                    }
                }
                break;
            }
            let Some(key) = key.command() else { continue };
            picker.message = "";
            match key {
                b'q' | 3 | 0x1d => return Ok(()),
                b'r' => {
                    picker.refresh(&mut client, query)?;
                    break;
                }
                _ if page == 0 || ready.resized => (),
                b'/' => picker.filter = Some(Filter::default()),
                b'\r' | b'\n' => {
                    if let Some(row) = picker.current()
                        && !moved
                    {
                        // A single connection at a time, including on a busy host.
                        drop(client);
                        keys.consume(std::mem::take(&mut bytes).as_slice());
                        picker.message = preview(&screen, row, &mut keys)
                            .unwrap_or("Screen unavailable. r to check again.");
                        client = pinned(Client::connect()?, original)?;
                        picker.refresh(&mut client, query)?;
                    } else {
                        picker.message = "Check the selection before Enter.";
                    }
                    break;
                }
                _ => {
                    let old = picker.selected;
                    picker.navigate(key, page);
                    moved |= old != picker.selected;
                }
            }
        }
        keys.consume(bytes.as_slice());
    }
}
