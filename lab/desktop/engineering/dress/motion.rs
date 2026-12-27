//! Logical-time interaction contract; no renderer or platform messages in the keeper.
use std::io::{self, BufRead, Write};

#[derive(Default)]
struct Motion {
    position: (i32, i32),
    drag: bool,
    dock: i32,
    target: bool,
    progress: i32,
    reduced: bool,
}

impl Motion {
    fn action(&mut self, event: &str) -> io::Result<()> {
        let mut parts = event.split_ascii_whitespace();
        let command = parts.next();
        let invalid = || io::ErrorKind::InvalidInput;
        let mut number = || {
            parts
                .next()
                .and_then(|s| s.parse::<i32>().ok())
                .ok_or_else(invalid)
        };
        match command {
            Some("grab" | "drag" | "move") => {
                self.position = (number()?, number()?);
                if event.starts_with("grab ") && self.progress == 0 && !self.target {
                    self.drag = true;
                }
                let (x, y) = self.position;
                self.dock = if !self.drag || !(212..1332).contains(&x) || !(138..884).contains(&y) {
                    0
                } else if x < 748 || (self.dock == -1 && x < 796) {
                    -1
                } else if x >= 796 || self.dock == 1 {
                    1
                } else {
                    0
                };
            }
            Some("drop" | "cancel" | "park") => {
                self.drag = false;
                self.dock = 0;
                if event == "park" {
                    self.target = !self.target;
                }
            }
            Some("reduce") => self.reduced = number()? != 0,
            Some("tick") => {
                let delta = number()?.clamp(0, 1000);
                self.progress =
                    (self.progress + if self.target { delta } else { -delta }).clamp(0, 1000);
            }
            _ => return Err(invalid().into()),
        }
        if self.reduced {
            self.progress = if self.target { 1000 } else { 0 };
        }
        Ok(())
    }
}

fn main() -> io::Result<()> {
    let mut state = Motion::default();
    let mut input = io::stdin().lock();
    let mut output = io::stdout().lock();
    let mut line = String::new();
    let mut frame = 0;
    loop {
        line.clear();
        if input.read_line(&mut line)? == 0 {
            return Ok(());
        }
        state.action(line.trim_end())?;
        frame = frame % 250 + 1;
        let (x, y) = state.position;
        writeln!(
            output,
            "frame {frame} {x} {y} {} {} {}",
            state.dock,
            state.progress,
            u8::from(!state.reduced)
        )?;
        output.flush()?;
    }
}
