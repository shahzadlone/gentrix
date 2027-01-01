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

const HELP: &str = "Arrows Choose | / Filter | i IDs | Enter View | r Refresh | q Quit";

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

fn state(row: &Location) -> &'static str {
    if row.ended {
        "ended"
    } else if row.parked {
        "parked"
    } else {
        "open"
    }
}

// A page of the existing list snapshot, not a Resolve or a terminal
// read. All lines fit the minimum width, including the full attempt ID.
struct Address {
    text: String,
    top: usize,
}

impl Address {
    fn new(choice: &search::Choice) -> Self {
        let row = &choice.location;
        let target = row.target;
        let mut text = String::with_capacity(512);
        writeln!(text, "task:{}", row.task).unwrap();
        writeln!(text, "Tab state: {}", state(row)).unwrap();
        if choice.owner_unavailable {
            writeln!(text, "Terminal owner unavailable").unwrap();
        }
        if let Some(count) = choice.purpose_matches {
            writeln!(text, "Same label: {count} (incl. removed)").unwrap();
        }
        writeln!(text, "space:{}", row.space).unwrap();
        writeln!(text, "tab:{}", row.tab).unwrap();
        writeln!(text, "Tab revision: {}", row.tab_revision.0).unwrap();
        writeln!(text, "pane:{}", target.pane).unwrap();
        writeln!(text, "Occupant: {}", target.occupant.0).unwrap();
        writeln!(text, "run:{}", target.run).unwrap();
        writeln!(text, "attempt:{}", target.attempt).unwrap();
        if let Some(project) = row.project {
            writeln!(text, "project:{project}").unwrap();
        }
        writeln!(text, "Layout revision: {}", choice.layout_revision.0).unwrap();
        writeln!(text, "boot:{}", target.instance.boot).unwrap();
        writeln!(text, "keeper:{}", target.instance.keeper).unwrap();
        Self { text, top: 0 }
    }

    fn draw(&mut self, out: &mut String, height: usize) {
        let lines = self.text.lines().count();
        let page = height - 2;
        self.top = self.top.min(lines.saturating_sub(page));
        write!(
            out,
            "Local | Address at listing | {}-{}/{lines}",
            self.top + 1,
            (self.top + page).min(lines)
        )
        .unwrap();
        for line in self.text.lines().skip(self.top).take(page) {
            out.push_str("\r\n");
            out.push_str(line);
        }
        write!(out, "\x1b[{height};1Hj/k Scroll | i Back | q Quit").unwrap();
    }
}

#[derive(Default)]
struct Picker {
    rows: Vec<search::Choice>,
    address: Option<Address>,
    selected: Option<usize>,
    top: usize,
    message: &'static str,
    buffer: Zeroizing<String>,
    filter: Option<Filter>,
}

impl Picker {
    fn current(&self) -> Option<&Location> {
        self.selected.map(|i| &self.rows[i].location)
    }

    fn refresh(&mut self, client: &mut Client, query: &str) -> io::Result<()> {
        let rows = search::choices(client, query)?;
        let previous = self.current();
        let selected = previous.and_then(|old| {
            rows.iter()
                .position(|row| row.location.task == old.task && row.location.target == old.target)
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
        if let Some(address) = &mut self.address {
            address.draw(out, height);
            screen.paint(out.as_bytes())?;
            return Ok(height - 2);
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
        for (i, choice) in self.rows.iter().enumerate().skip(self.top).take(page) {
            let row = &choice.location;
            let space = &choice.space_name;
            out.push_str(if Some(i) == self.selected {
                "\r\n\x1b[7m> "
            } else {
                "\r\n  "
            });
            let status = if choice.owner_unavailable {
                "lost"
            } else {
                state(row)
            };
            write!(out, "{status:6}  {:.8}  ", row.task.to_string()).unwrap();
            let room = cols - 23;
            let space_cols = (room / 3).min(space.chars().count());
            out.extend(label(row.purpose.as_deref().unwrap_or("Terminal")).take(room - space_cols));
            out.push_str(" | ");
            out.extend(label(space).take(space_cols));
            out.push_str("\x1b[0m");
        }
        write!(out, "\x1b[{};1H", height - 1).unwrap();
        if let Some(i) = self.selected {
            write!(out, "task:{}", self.rows[i].location.task).unwrap();
            if cols >= 80 {
                write!(out, " | tab:{}", self.rows[i].location.tab).unwrap();
            }
        } else {
            out.push_str("Choose a pane to inspect its screen.");
        }
        write!(out, "\x1b[{height};1H").unwrap();
        let help = if cols < HELP.len() {
            "j/k | / Find | i IDs | Enter | q Quit"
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
            if let Some(address) = &mut picker.address {
                match key {
                    b'q' | 3 => return Ok(()),
                    b'i' | 0x1d => {
                        picker.address = None;
                        break;
                    }
                    _ if page == 0 || ready.resized => (),
                    b'g' => address.top = 0,
                    b'G' => address.top = usize::MAX,
                    b'j' | b'f' => {
                        address.top = address
                            .top
                            .saturating_add(if key == b'f' { page } else { 1 })
                    }
                    b'k' | b'b' => {
                        address.top = address
                            .top
                            .saturating_sub(if key == b'b' { page } else { 1 })
                    }
                    _ => (),
                }
                continue;
            }
            match key {
                b'q' | 3 | 0x1d => return Ok(()),
                b'r' => {
                    picker.refresh(&mut client, query)?;
                    break;
                }
                _ if page == 0 || ready.resized => (),
                b'/' => picker.filter = Some(Filter::default()),
                b'i' => {
                    if let Some(index) = picker.selected
                        && !moved
                    {
                        picker.address = Some(Address::new(&picker.rows[index]));
                    } else {
                        picker.message = "Check the selection before i.";
                    }
                    break;
                }
                b'\r' | b'\n' => {
                    if let Some(index) = picker.selected
                        && !moved
                    {
                        let choice = &picker.rows[index];
                        if choice.owner_unavailable {
                            picker.message = "Terminal owner unavailable. i for IDs.";
                            break;
                        }
                        let row = &choice.location;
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
