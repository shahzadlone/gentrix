//! Pin the selected file and every interpreter named by a shebang. The
//! final native program may do its own lookup (notably /usr/bin/env).
use super::*;
use std::os::unix::fs::FileExt;

pub struct Executable {
    pub binary: File,
    pub path: String,
    pub format: &'static str,
    pub version: String,
    pub interpreters: Vec<Interpreter>,
}

#[derive(Serialize)]
pub struct Interpreter {
    // The script consumed by this interpreter, not the interpreter itself.
    #[serde(skip)]
    pub script: File,
    pub program: String,
    pub executable: String,
    pub argument: Option<String>,
}

struct Image {
    file: File,
    path: String,
    version: String,
    shebang: Option<(String, Option<String>)>,
}

pub fn pin(program: &str) -> Result<Executable, Refusal> {
    let Image {
        mut file,
        path,
        mut version,
        mut shebang,
    } = image(program)?;
    let mut interpreters = Vec::new();
    while let Some((program, argument)) = shebang {
        // Limit recursion even when a cycle crosses names or hard links.
        if interpreters.len() == 4 {
            return Err(Refusal::Unsupported);
        }
        let next = image(&program)?;
        let step = Interpreter {
            script: file,
            program,
            executable: next.path,
            argument,
        };
        version = files::hash(("gentrix.program.script.v1", version, &step, next.version))?;
        interpreters.push(step);
        file = next.file;
        shebang = next.shebang;
    }
    Ok(Executable {
        binary: file,
        path,
        format: if interpreters.is_empty() {
            "native"
        } else {
            "script"
        },
        version,
        interpreters,
    })
}

// Linux accepts one optional argument, not shell words. Refuse truncated
// headers rather than approving a partial path or truncated option string.
const HEADER: usize = 256;
fn parse(line: &[u8]) -> Result<(String, Option<String>), Refusal> {
    let end = match line.iter().position(|&byte| byte == b'\n') {
        Some(end) => end,
        None if line.len() < HEADER => line.len(),
        None => return Err(Refusal::Unsupported),
    };
    let text = std::str::from_utf8(&line[2..end]).map_err(|_| Refusal::Invalid)?;
    if text.chars().any(|c| c != '\t' && files::display_control(c)) {
        return Err(Refusal::Invalid);
    }
    let blanks = [' ', '\t'];
    let mut parts = text.trim_matches(blanks).splitn(2, blanks);
    let program = parts.next().unwrap_or_default();
    let argument = parts
        .next()
        .map(|s| s.trim_start_matches(blanks).to_owned());
    Ok((program.to_owned(), argument))
}

fn image(program: &str) -> Result<Image, Refusal> {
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
    let mut buffer = [0; HEADER];
    let header = &mut buffer[..meta.len().min(HEADER as u64) as usize];
    File::open(descriptor(&file))
        .and_then(|f| f.read_exact_at(header, 0))
        .map_err(refusal)?;
    let (format, shebang) = if header.starts_with(b"\x7fELF") {
        ("native", None)
    } else if header.starts_with(b"#!") {
        ("script", Some(parse(header)?))
    } else {
        return Err(Refusal::Unsupported);
    };
    let stamp = files::version(&meta);
    if files::version(&file.metadata().map_err(refusal)?) != stamp {
        return Err(Refusal::Stale);
    }
    let version = files::hash(("gentrix.program.file.v1", program, &path, format, stamp))?;
    Ok(Image {
        file,
        path,
        version,
        shebang,
    })
}
