//! A capture is a projection of one committed display, not a byte log.
use super::*;
use crate::cells::{Color, Line};
use gentrix_client::Grid;

// Only bare/marked reads use the older snapshot and command APIs. No
// viewport reader should receive title, mouse state or image bodies.
pub(super) fn needs_grid(rest: &[String]) -> bool {
    match rest {
        [_, flag, value, ..] if flag == "--format" => value != "text",
        [_, flag, ..] => matches!(
            flag.as_str(),
            "--recent" | "--before-cursor" | "--logical" | "--trim-tail" | "--no-final-newline"
        ),
        _ => false,
    }
}

// The renderer reports a cluster boundary in UTF-16, not a byte or column
// offset. Include padding before the cursor but never its own cell.
fn before_cursor(grid: &Grid) -> io::Result<(usize, &str)> {
    let caret = grid
        .cursor
        .ok_or_else(|| io::Error::other("Program cursor hidden; no text captured"))?;
    let row = usize::from(caret.row);
    let text = &grid.rows[row].text;
    let mut units = caret.utf16;
    for (i, c) in text.char_indices() {
        if units == 0 {
            return Ok((row, &text[..i]));
        }
        units = units
            .checked_sub(c.len_utf16() as u32)
            .ok_or_else(invalid)?;
    }
    if units != 0 {
        return Err(invalid());
    }
    Ok((row, text))
}

pub(super) fn run(client: &mut Client, target: Target, options: &[String]) -> io::Result<()> {
    let args = pinned(target, options)?;
    let (args, frame) = match args {
        [rest @ .., flag, value] if flag == "--frame" => {
            if args.len() == options.len() {
                return Err(io::Error::other("--frame requires --target JSON"));
            }
            (rest, Some(revision(value)?))
        }
        _ => (args, None),
    };
    let (args, color) = match args {
        [rest @ .., flag, value] if flag == "--format" => (
            rest,
            match value.as_str() {
                "text" => None,
                "ansi" => Some(Color::Rgb),
                "html" => Some(Color::Html),
                _ => return Err(invalid()),
            },
        ),
        _ => (args, None),
    };
    if args.is_empty() && color.is_none() {
        let snapshot = client.snapshot(target, None)?.ok_or_else(invalid)?;
        if frame.is_some_and(|f| f != snapshot.frame) {
            return Err(io::Error::other(gentrix_client::Refused(Refusal::Gap)));
        }
        return writeln!(io::stdout().lock(), "{}", snapshot.text);
    }
    if let [option] = args
        && matches!(option.as_str(), "--command" | "--output")
    {
        let scope = if option == "--command" {
            MarkedScope::Command
        } else {
            MarkedScope::Output
        };
        // The host only resolves colors for a pinned range. A status read
        // samples the frame without fetching the screen or a writer grant.
        if color.is_some() && !client.supports("pane.styled") {
            return Err(io::Error::other(gentrix_client::Refused(
                Refusal::Unsupported,
            )));
        }
        let frame = if color.is_some() && frame.is_none() {
            let status = client.wait(target, 0)?;
            if status.target != target {
                return Err(invalid());
            }
            Some(status.frame)
        } else {
            frame
        };
        let cut = client
            .marked(target, frame, scope, color.is_some())?
            .map_err(|reason| {
                io::Error::other(format!("Marked display range unavailable: {reason:?}"))
            })?;
        if color.is_some() && cut.rows.iter().any(|row| row.paint.is_none()) {
            return Err(io::Error::other(
                "Marked range exceeds style budget; choose --format text for plain text",
            ));
        }
        let rows = cut
            .rows
            .iter()
            .enumerate()
            .map(|(i, row)| (Line::retained(row), !row.wrapped && i + 1 < cut.rows.len()));
        return write_rows(rows, color, false, false);
    }
    let (args, count, before) = match args {
        [flag, n, rest @ ..] if flag == "--recent" => (rest, output::history_count(n)?, false),
        [flag, rest @ ..] if flag == "--before-cursor" => (rest, 0, true),
        _ => (args, 0, false),
    };
    let (mut logical, mut trim, mut omit_final) = (false, false, false);
    for flag in args {
        match flag.as_str() {
            "--logical" if !logical => logical = true,
            "--trim-tail" if !trim => trim = true,
            "--no-final-newline" if !before && !omit_final => omit_final = true,
            _ => return Err(invalid()),
        }
    }
    let grid = client.viewport(target, None)?.ok_or_else(invalid)?;
    if frame.is_some_and(|f| f != grid.frame) {
        return Err(io::Error::other(gentrix_client::Refused(Refusal::Gap)));
    }
    if count != 0 && grid.modes.alternate {
        return Err(io::Error::other(
            "No primary history on the alternate screen; omit --recent for screen only",
        ));
    }
    let cursor = before.then(|| before_cursor(&grid)).transpose()?;
    let history = output::recent(client, &grid, count, color.is_some())
        .map_err(|reason| io::Error::other(gentrix_client::Refused(reason)))?;
    if history.gap == Some(true) {
        eprintln!(
            "History gap: older output was lost or cleared; showing only retained rows and screen"
        );
    }
    if history.omitted != 0 {
        eprintln!(
            "Earlier retained rows outside --recent: {}",
            history.omitted
        );
    }
    let rows = history
        .rows
        .iter()
        .map(|r| (Line::retained(r), !logical || !r.wrapped))
        .chain(
            grid.rows
                .iter()
                .zip(output::screen_rows(&grid))
                .take(cursor.map_or(grid.rows.len(), |(row, _)| row))
                .map(|(row, (text, wrapped))| (Line::screen(row, text), !logical || !wrapped)),
        )
        .chain(cursor.map(|(i, text)| (Line::screen(&grid.rows[i], text), false)));
    write_rows(rows, color, trim, omit_final)
}

// Finish every fallible read before emitting private text. Reuse a single
// row buffer and delay only line breaks, including on a blank screen.
fn write_rows<'a>(
    rows: impl Iterator<Item = (Line<'a>, bool)>,
    color: Option<Color>,
    trim: bool,
    omit_final: bool,
) -> io::Result<()> {
    let mut out = io::BufWriter::new(io::stdout().lock());
    let mut buf = String::new();
    if color == Some(Color::Html) {
        cells::html_start(&mut buf);
        out.write_all(buf.as_bytes())?;
    }
    let mut breaks = 0usize;
    let mut any = false;
    for (line, newline) in rows {
        if !line.text.is_empty() {
            for _ in 0..breaks {
                out.write_all(b"\n")?;
            }
            breaks = 0;
            if let Some(color) = color {
                buf.clear();
                line.render(&mut buf, 0, u16::MAX, color);
                out.write_all(buf.as_bytes())?;
            } else {
                out.write_all(line.text.as_bytes())?;
            }
            any = true;
        }
        breaks += usize::from(newline);
    }
    if trim {
        breaks = usize::from(any && breaks > 0);
    }
    for _ in usize::from(omit_final)..breaks {
        out.write_all(b"\n")?;
    }
    if color == Some(Color::Html) {
        out.write_all(b"</span></pre>")?;
    }
    out.flush()
}
