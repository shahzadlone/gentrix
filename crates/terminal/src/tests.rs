use super::*;

#[test]
fn split_utf8_and_queries_stay_with_their_owner() -> io::Result<()> {
    let mut vt = Terminal::new(12, 2)?;
    let mut other = Terminal::new(12, 2)?;
    vt.feed(b"a\xe7\x95")?;
    assert_eq!(vt.capture()?, "a\n");
    vt.feed(b"\x8c\x1b[?2026h\x1b[6")?;
    other.feed(b"\x1b[6n")?;
    assert_eq!(other.take_replies(), b"\x1b[1;1R");
    assert!(vt.take_replies().is_empty());
    vt.feed(b"n\x1b[?2026l\x1b[5n")?;
    assert_eq!(vt.capture()?, "a界\n");
    assert_eq!(vt.take_replies(), b"\x1b[1;4R\x1b[0n");
    assert!(vt.take_replies().is_empty());
    Ok(())
}

#[test]
fn resize_between_query_bytes_reports_committed_geometry() -> io::Result<()> {
    let mut vt = Terminal::new(12, 3)?;
    vt.feed(b"abcdef\x1b[18")?;
    vt.resize(4, 3)?;
    vt.feed(b"t\x1b[6n")?;
    assert_eq!(vt.take_replies(), b"\x1b[8;3;4t\x1b[2;3R");
    assert_eq!(vt.capture()?, "abcd\nef\n");
    assert!(vt.row(0)?.wrapped);
    vt.feed(b"\x1b[?2048h")?;
    vt.resize(10, 2)?;
    assert_eq!(vt.take_replies(), b"\x1b[48;3;4;0;0t\x1b[48;2;10;0;0t");
    assert_eq!(vt.capture()?, "abcdef\n");
    Ok(())
}

#[test]
fn geometry_refusal_leaves_parser_and_grid_unchanged() -> io::Result<()> {
    let mut vt = Terminal::new(4, 2)?;
    vt.feed(b"abcd\x1b[?25l\x1b[")?;
    for (cols, rows) in [(0, 2), (4, 0), (513, 2), (1, 257), (240, 201)] {
        assert_eq!(
            vt.resize(cols, rows).unwrap_err().kind(),
            io::ErrorKind::InvalidInput
        );
        assert!(Terminal::new(cols, rows).is_err());
    }
    assert_eq!(
        vt.cursor()?,
        Cursor {
            x: 3,
            y: 0,
            visible: false,
            pending_wrap: true
        }
    );
    vt.feed(b"6n!")?;
    assert_eq!(vt.take_replies(), b"\x1b[1;4R");
    assert_eq!(vt.capture()?, "abcd\n!");
    assert_eq!(vt.row(2).unwrap_err().kind(), io::ErrorKind::InvalidInput);
    Ok(())
}

#[test]
fn visible_rows_exclude_history_and_keep_whole_clusters() -> io::Result<()> {
    let mut vt = Terminal::new(6, 2)?;
    let cluster = format!("e{}", "\u{301}".repeat(12));
    vt.feed(format!("past\r\nabcde文{cluster}  x").as_bytes())?;
    assert_eq!(vt.capture()?, format!("abcde\n文{cluster}  x"));
    let first = vt.row(0)?;
    assert!(first.wrapped);
    assert_eq!(first.text, "abcde");
    let last = vt.row(1)?;
    vt.feed(b"\x1b[2J")?;
    assert_eq!(vt.capture()?, "\n");
    assert_eq!(last.cells[0].width, 2);
    assert_eq!(last.cells[1].column, 2);
    assert_eq!(&last.text[last.cells[1].bytes.clone()], cluster);
    Ok(())
}

#[test]
fn native_cursor_tracks_clusters_and_trailing_blanks() -> io::Result<()> {
    let mut vt = Terminal::new(16, 2)?;
    vt.feed("界e\u{301}x".as_bytes())?;
    vt.feed(b"\x1b[1;2H")?;
    assert_eq!(vt.projection()?.2, Some(0));
    vt.feed(b"\x1b[1;3H")?;
    assert_eq!(vt.projection()?.2, Some(1));
    vt.feed(b"\x1b[1;4H")?;
    assert_eq!(vt.projection()?.2, Some(3));
    vt.feed(b"\x1b[1;10H")?;
    assert_eq!(vt.projection()?.2, Some(9));
    vt.feed(b"\x1b[?25l")?;
    assert_eq!(vt.projection()?.2, None);
    Ok(())
}

#[test]
fn reply_limit_reports_loss_instead_of_silently_truncating() -> io::Result<()> {
    let mut vt = Terminal::new(8, 2)?;
    let full = b"\x1b[5n".repeat(16_384);
    vt.feed(&full)?;
    let error = vt.feed(b"\x1b[5n!").unwrap_err();
    assert_eq!(error.kind(), io::ErrorKind::StorageFull);
    assert_eq!(vt.take_replies(), b"\x1b[0n".repeat(16_384));
    assert_eq!(vt.capture()?, "!\n");
    Ok(())
}

// Characterization of stock 1.1.0, not a desired behavior. A fixed engine
// must instead restore the insertion point at (0, 1) and retain all of ABCD.
#[test]
fn stock_alt_screen_resize_loses_saved_insertion_point() -> io::Result<()> {
    let mut vt = Terminal::new(8, 5)?;
    vt.feed(b"ABCD\x1b[?1049h")?;
    vt.resize(4, 5)?;
    vt.feed(b"\x1b[?1049l!")?;
    assert_eq!(vt.capture()?, "ABC!\n\n\n\n");
    Ok(())
}

// The stock unwrapping formatter introduces hard breaks inside this gap.
// Physical rows must still preserve the exact blanks and their soft wraps.
#[test]
fn reflowed_gap_preserves_physical_distance() -> io::Result<()> {
    let mut vt = Terminal::new(120, 18)?;
    vt.feed(b"gap\x1b[85G")?;
    vt.resize(20, 18)?;
    vt.feed(b"!")?;
    assert!(vt.capture()?.starts_with("gap\n\n\n\n    !\n"));
    let mut line = String::new();
    for y in 0..=4 {
        let row = vt.row(y)?;
        assert_eq!(row.wrapped, y != 4);
        line.push_str(&row.text);
    }
    assert_eq!(line.trim_end(), format!("gap{}!", " ".repeat(81)));
    Ok(())
}
