//! Explicit Linux Host folder checks. Never create a path, search recent
//! directories or use the shell's reported PWD. Store only scoped hashes
//! of kernel filesystem and OS installation identifiers.
use super::*;

pub fn binding(link: &FolderLink) -> [u8; 32] {
    let mut hash = Sha256::new();
    hash.update(b"gentrix.v1.recovery.folder\0");
    serde_json::to_writer(&mut hash, link).unwrap();
    hash.finalize().into()
}

pub fn valid(folder: &RecoveryFolder) -> bool {
    let digest = |s: &str| {
        s.strip_prefix("sha256:").is_some_and(|s| {
            s.len() == 64
                && s.bytes()
                    .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
        })
    };
    project::valid_directory(&folder.path, folder.identity)
        && digest(&folder.machine)
        && digest(&folder.filesystem)
        && folder.checkout.as_deref().is_none_or(digest)
}

pub fn machine() -> Result<String, Refusal> {
    let mut bytes = Vec::with_capacity(34);
    File::open("/etc/machine-id")
        .and_then(|f| f.take(34).read_to_end(&mut bytes))
        .map_err(|_| Refusal::Unsupported)?;
    let id = bytes.strip_suffix(b"\n").unwrap_or(&bytes);
    if id.len() != 32 || id.iter().all(|b| *b == b'0') || !id.iter().all(u8::is_ascii_hexdigit) {
        return Err(Refusal::Unsupported);
    }
    let mut hash = Sha256::new();
    hash.update(b"gentrix.v1.local.host\0");
    hash.update(id);
    Ok(format!("sha256:{:x}", hash.finalize()))
}

fn filesystem(dir: &File) -> Result<String, Refusal> {
    let mut raw = std::mem::MaybeUninit::<libc::statfs>::uninit();
    // SAFETY: dir stays open; Linux fills statfs on success. Linux fsid_t is
    // two opaque 32-bit words; no pointer, alignment or UTF-8 assumptions.
    let (kind, id) = unsafe {
        if libc::fstatfs(dir.as_raw_fd(), raw.as_mut_ptr()) != 0 {
            return Err(Refusal::Offline);
        }
        let stat = raw.assume_init();
        (
            stat.f_type,
            std::mem::transmute::<libc::fsid_t, [u32; 2]>(stat.f_fsid),
        )
    };
    if id == [0; 2] {
        return Err(Refusal::Unsupported);
    }
    project::files::hash(("gentrix.v1.linux.filesystem", kind, id))
}

pub fn observe(path: String, machine: String) -> Result<RecoveryFolder, Refusal> {
    let (review, identity) = project::review(path)?;
    let dir = project::pin_directory(&review.root, identity)?;
    Ok(RecoveryFolder {
        path: review.root,
        machine,
        filesystem: filesystem(&dir)?,
        identity,
        checkout: None,
    })
}

pub fn leader(pid: u32) -> Result<RecoveryFolder, Refusal> {
    observe(format!("/proc/{pid}/cwd"), machine()?)
}
