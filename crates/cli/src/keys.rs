//! One physical guest key, independent of Gentrix bindings and keyboard focus.
use crate::{Client, Revision, Right, Target};
use std::io;

pub(crate) const BASES: &str = "`1234567890-=[]\\;',./";
pub(crate) const SHIFTED: &str = "~!@#$%^&*()_+{}|:\"<>?";

// A fixed US layout for printable chords. Keep both the physical key and
// the layout character: Ctrl and Kitty must see the key before translation.
fn stroke(name: &str) -> Option<([u8; 5], usize)> {
    let mut mods = 0;
    let mut parts = name.split('+');
    let key = parts.next_back()?;
    for part in parts {
        let flag = match part {
            "shift" => 1,
            "alt" => 2,
            "ctrl" => 4,
            _ => return None,
        };
        if mods & flag != 0 {
            return None;
        }
        mods |= flag;
    }
    let mut text = None;
    let code: u16 = match key {
        "tab" => 9,
        "enter" | "return" => 13,
        "escape" | "esc" => 27,
        "backspace" => 127,
        "insert" => 57348,
        "delete" => 57349,
        "left" => 57350,
        "right" => 57351,
        "up" => 57352,
        "down" => 57353,
        "pageup" => 57354,
        "pagedown" => 57355,
        "home" => 57356,
        "end" => 57357,
        "space" => {
            text = Some(b' ');
            32
        }
        "kpdecimal" => 57409,
        "kpdivide" => 57410,
        "kpmultiply" => 57411,
        "kpsubtract" => 57412,
        "kpadd" => 57413,
        "kpenter" => 57414,
        "kpequal" => 57415,
        "kpseparator" => 57416,
        _ => match key.as_bytes() {
            [b'k', b'p', digit @ b'0'..=b'9'] => 57399 + u16::from(digit - b'0'),
            [b'f', b'1'..=b'9', ..] => 57363 + key[1..].parse::<u16>().ok().filter(|n| *n <= 25)?,
            [base] if mods != 0 => {
                let shifted = if base.is_ascii_lowercase() {
                    base.to_ascii_uppercase()
                } else {
                    SHIFTED.as_bytes()[BASES.find(char::from(*base))?]
                };
                text = Some(if mods & 1 != 0 { shifted } else { *base });
                u16::from(*base)
            }
            _ => return None,
        },
    };
    let [hi, lo] = code.to_be_bytes();
    Some((
        [1, mods, hi, lo, text.unwrap_or_default()],
        4 + usize::from(text.is_some()),
    ))
}

pub(super) fn send(
    client: Client,
    target: Target,
    args: &[String],
    generation: Option<Revision>,
) -> io::Result<()> {
    let invalid = || {
        io::Error::new(
            io::ErrorKind::InvalidInput,
            "expected one key, e.g. Enter, Up, Shift+Tab or Ctrl+C; use send for literal stdin",
        )
    };
    let [name] = args else { return Err(invalid()) };
    if name.len() > 32 || !name.is_ascii() {
        return Err(invalid());
    }
    let (mut record, len) = stroke(&name.to_ascii_lowercase()).ok_or_else(invalid)?;
    if !client.supports("terminal.key") || !client.supports("terminal.input") {
        return Err(io::Error::other(
            "Key input unavailable on this host; nothing sent",
        ));
    }
    let mut view = client.attach_idle(target, Right::Write, generation)?;
    view.grant(Right::Write)?;
    let pressed = view
        .key(&record[..len])
        .map_err(|e| io::Error::other(format!("Key press: {e}; not retried")))?;
    // View only submits a release if the keeper requested one for this press.
    record[0] = 3;
    let released = view.key(&record[..4]).map_err(|e| {
        io::Error::other(format!(
            "Key press accepted; release unconfirmed: {e}; not retried"
        ))
    })?;
    view.detach().map_err(|e| {
        io::Error::other(format!(
            "Key accepted; detach unconfirmed: {e}; not retried"
        ))
    })?;
    if pressed == 0 {
        return Err(io::Error::other(
            "No key press encoded in the current terminal mode",
        ));
    }
    println!("{}", pressed + released);
    Ok(())
}
