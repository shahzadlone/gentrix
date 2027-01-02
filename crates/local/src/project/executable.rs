//! Local program tabs bind the selected name and the file behind it. Neither
//! PATH resolution nor the user's shell participates in dispatch.
use super::*;
use std::os::unix::fs::FileExt;

pub struct Executable {
    pub file: File,
    pub path: String,
    pub format: &'static str,
    pub version: String,
}

pub fn pin(program: &str) -> Result<Executable, Refusal> {
    if !valid(program) || program.chars().any(files::display_control) {
        return Err(Refusal::Invalid);
    }
    // Inspect the file type before opening for reading: even a resolver
    // pointed at a FIFO or device must not block or operate that device.
    let file = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_PATH)
        .open(program)
        .map_err(refusal)?;
    let meta = file.metadata().map_err(refusal)?;
    if !meta.is_file() {
        return Err(Refusal::Invalid);
    }
    let path = resolved(&file)?;
    if path.chars().any(files::display_control) {
        return Err(Refusal::Invalid);
    }
    // SAFETY: the descriptor outlives the access check. Linux AT_EMPTY_PATH
    // uses the file itself, including mount flags and access control lists.
    if unsafe {
        libc::faccessat(
            file.as_raw_fd(),
            c"".as_ptr(),
            libc::X_OK,
            libc::AT_EMPTY_PATH,
        )
    } != 0
    {
        return Err(Refusal::Denied);
    }
    let mut header = [0; 4];
    let read = File::open(descriptor(&file))
        .and_then(|f| f.read_at(&mut header, 0))
        .map_err(refusal)?;
    let format = match &header[..read] {
        b"\x7fELF" => "native",
        [b'#', b'!', ..] => "script",
        _ => return Err(Refusal::Unsupported),
    };
    let stamp = files::version(&meta);
    if files::version(&file.metadata().map_err(refusal)?) != stamp {
        return Err(Refusal::Stale);
    }
    let version = files::hash(("gentrix.program.file.v1", program, &path, format, stamp))?;
    Ok(Executable {
        file,
        path,
        format,
        version,
    })
}
