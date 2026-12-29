//! One-shot accounting outside the catalog transaction queue. Never open a
//! regular file or turn a failed walk into a partial or zero-byte estimate.
use gentrix_protocol::{DiskUse, Revision};
use std::{
    fs::{self, File, OpenOptions},
    io::{self, ErrorKind},
    os::{
        fd::AsRawFd,
        unix::fs::{MetadataExt, OpenOptionsExt},
    },
    path::Path,
};

fn directory(path: &Path, expected: (u64, u64)) -> io::Result<File> {
    let file = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW)
        .open(path)?;
    let meta = file.metadata()?;
    // SAFETY: geteuid has no preconditions.
    if (meta.dev(), meta.ino()) != expected || meta.uid() != unsafe { libc::geteuid() } {
        return Err(ErrorKind::InvalidData.into());
    }
    Ok(file)
}

pub fn measure(path: &Path, expected: (u64, u64)) -> io::Result<DiskUse> {
    let file = directory(path, expected)?;
    let mut usage = DiskUse {
        files: 0,
        logical_bytes: Revision(0),
        allocated_bytes: Revision(0),
    };
    let mut remaining = 4096;
    scan(&file, expected.0, 8, &mut remaining, &mut usage)?;
    Ok(usage)
}

fn scan(
    dir: &File,
    dev: u64,
    depth: u8,
    remaining: &mut usize,
    usage: &mut DiskUse,
) -> io::Result<()> {
    let root = format!("/proc/self/fd/{}", dir.as_raw_fd());
    for entry in fs::read_dir(root)? {
        *remaining = remaining.checked_sub(1).ok_or(ErrorKind::InvalidData)?;
        let entry = entry?;
        let meta = entry.metadata()?; // DirEntry::metadata never follows symlinks.
        // SAFETY: geteuid has no preconditions.
        if meta.dev() != dev || meta.uid() != unsafe { libc::geteuid() } {
            return Err(ErrorKind::InvalidData.into());
        }
        if meta.is_dir() && depth != 0 {
            let child = directory(&entry.path(), (dev, meta.ino()))?;
            scan(&child, dev, depth - 1, remaining, usage)?;
        } else if meta.is_file() && meta.nlink() == 1 {
            usage.files += 1;
            let allocated = meta
                .blocks()
                .checked_mul(512)
                .ok_or(ErrorKind::InvalidData)?;
            for (sum, n) in [
                (&mut usage.logical_bytes, meta.len()),
                (&mut usage.allocated_bytes, allocated),
            ] {
                sum.0 = sum.0.checked_add(n).ok_or(ErrorKind::InvalidData)?;
            }
        } else {
            return Err(ErrorKind::InvalidData.into());
        }
    }
    Ok(())
}
