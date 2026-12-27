//! A controller-side terminal projection. The keeper owns the PTY and VT parser;
//! native widgets own selection and composition. No shell command runs here.
use std::collections::VecDeque;
use std::io::{self, BufRead, Write};

const HEIGHT: usize = 10;
const MAX_LINES: usize = 4096;

#[derive(Default)]
struct View {
    lines: VecDeque<String>,
    anchor: Option<usize>,
    hit: Option<usize>,
    query: String,
    tick: u8,
}

impl View {
    fn last(&self) -> usize {
        self.lines.len().saturating_sub(HEIGHT)
    }

    fn top(&self) -> usize {
        self.anchor.unwrap_or_else(|| self.last())
    }

    fn update(&mut self, command: &str, value: &str, input: &mut impl BufRead) -> io::Result<()> {
        match command {
            "load" => {
                let n: usize = value.parse().unwrap();
                assert!(n <= MAX_LINES);
                self.lines.clear();
                for _ in 0..n {
                    let mut line = String::new();
                    if input.read_line(&mut line)? == 0 {
                        return Err(io::ErrorKind::UnexpectedEof.into());
                    }
                    line.truncate(line.trim_end_matches(['\r', '\n']).len());
                    self.lines.push_back(line);
                }
                self.anchor = None;
                self.hit = None;
                self.query.clear();
            }
            "append" => {
                if self.lines.len() == MAX_LINES {
                    self.lines.pop_front();
                    self.anchor = self.anchor.map(|line| line.saturating_sub(1));
                    self.hit = self.hit.and_then(|line| line.checked_sub(1));
                }
                self.lines.push_back(value.to_owned());
            }
            "page" => {
                let direction: isize = value.parse().unwrap();
                assert!(matches!(direction, -1 | 1));
                let top = self
                    .top()
                    .saturating_add_signed(direction * HEIGHT as isize);
                self.anchor = (top < self.last()).then_some(top);
                self.hit = None;
                self.query.clear();
            }
            "find" if value.is_empty() => {
                self.query.clear();
                self.hit = None;
                self.anchor = None;
            }
            "find" => {
                // Repeating Enter walks earlier matches then wraps. A miss must
                // neither jump to the bottom nor move the peer's viewport.
                let end = self.lines.len();
                let start = if self.query == value {
                    self.hit.unwrap_or(end)
                } else {
                    end
                };
                self.hit = (0..start)
                    .rev()
                    .chain((start..end).rev())
                    .find(|&i| self.lines[i].contains(value));
                self.query.clear();
                self.query.push_str(value);
                if let Some(i) = self.hit {
                    self.anchor = Some(i.saturating_sub(HEIGHT / 2).min(self.last()));
                }
            }
            _ => return Err(io::ErrorKind::InvalidInput.into()),
        }
        self.tick = self.tick.wrapping_add(1);
        Ok(())
    }

    fn render(&self, side: usize, out: &mut impl Write) -> io::Result<()> {
        // Position advances every redraw. Two other channels disambiguate wrap.
        let t = self.tick;
        write!(
            out,
            "view {side} {} {} {} ",
            t.wrapping_mul(8),
            222 - t / 2,
            72 + t / 2
        )?;
        if let Some(hit) = self.hit {
            writeln!(out, "Match · line {}", hit + 1)?;
        } else if !self.query.is_empty() {
            writeln!(out, "No match")?;
        } else if self.anchor.is_some() {
            writeln!(out, "History · line {}", self.top() + 1)?;
        } else {
            writeln!(out, "Live · {} lines", self.lines.len())?;
        }
        for i in self.top()..self.top() + HEIGHT {
            writeln!(out, "{}", self.lines.get(i).map_or("", String::as_str))?;
        }
        out.flush()
    }
}

fn main() -> io::Result<()> {
    let mut views = [View::default(), View::default()];
    let mut input = io::stdin().lock();
    let mut output = io::BufWriter::new(io::stdout().lock());
    let mut line = String::new();
    while input.read_line(&mut line)? != 0 {
        let mut parts = line.trim_end_matches(['\r', '\n']).splitn(3, ' ');
        let command = parts.next().unwrap();
        let side = match parts.next() {
            Some("0") => 0,
            Some("1") => 1,
            _ => return Err(io::ErrorKind::InvalidInput.into()),
        };
        let view = &mut views[side];
        view.update(command, parts.next().unwrap_or(""), &mut input)?;
        view.render(side, &mut output)?;
        line.clear();
    }
    Ok(())
}
