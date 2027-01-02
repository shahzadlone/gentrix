//! One-shot accounting outside the catalog transaction queue. Never open a
//! regular file or turn a failed walk into a partial or zero-byte estimate.
use gentrix_protocol::{DiskCapacity, DiskUse, Revision};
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

// Use the checked handle, not a second lookup by path. No directory walk,
// probe file or reservation is needed, even if durable writes have failed.
pub fn capacity(path: &Path, expected: (u64, u64)) -> io::Result<DiskCapacity> {
    available(&directory(path, expected)?)
}

/// Check a directory the caller already opened and verified. Filesystem
/// counters require neither a store lock nor access to the files inside.
pub fn available(file: &File) -> io::Result<DiskCapacity> {
    let mut raw = std::mem::MaybeUninit::uninit();
    // SAFETY: file is live and raw has space for the complete statvfs.
    if unsafe { libc::fstatvfs(file.as_raw_fd(), raw.as_mut_ptr()) } != 0 {
        return Err(io::Error::last_os_error());
    }
    // SAFETY: the successful call initialized the structure.
    Ok(reported(unsafe { raw.assume_init() }))
}

fn reported(raw: libc::statvfs) -> DiskCapacity {
    // Zero or sentinel totals do not establish exhaustion. Do not turn
    // wrapped negative counts or an unsupported unit into plausible numbers.
    let available = |count: u64, total: u64| {
        (total != 0 && total != u64::MAX && count <= total).then_some(count)
    };
    DiskCapacity {
        available_bytes: available(raw.f_bavail, raw.f_blocks)
            .filter(|_| raw.f_frsize != 0 && raw.f_frsize != u64::MAX)
            .and_then(|n| n.checked_mul(raw.f_frsize))
            .map(Revision),
        available_inodes: available(raw.f_favail, raw.f_files).map(Revision),
        read_only: raw.f_flag & libc::ST_RDONLY != 0,
    }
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

#[cfg(test)]
#[test]
fn capacity_distinguishes_reserved_blocks_missing_counts_and_exhaustion() {
    // SAFETY: statvfs is an integer-only C record, all zeroes are valid.
    let mut fs: libc::statvfs = unsafe { std::mem::zeroed() };
    fs.f_flag = libc::ST_RDONLY;
    fs.f_bsize = 65536;
    fs.f_frsize = 4096;
    fs.f_blocks = 500;
    fs.f_bfree = 9;
    fs.f_bavail = 2;
    assert_eq!(
        reported(fs),
        DiskCapacity {
            available_bytes: Some(Revision(8192)),
            available_inodes: None,
            read_only: true,
        }
    );
    fs.f_flag = 0;
    fs.f_files = 512;
    fs.f_bavail = 0;
    assert_eq!(
        reported(fs),
        DiskCapacity {
            available_bytes: Some(Revision(0)),
            available_inodes: Some(Revision(0)),
            read_only: false,
        }
    );
    fs.f_bavail = u64::MAX;
    fs.f_favail = u64::MAX;
    assert_eq!(reported(fs).available_bytes, None);
    assert_eq!(reported(fs).available_inodes, None);
    fs.f_bavail = 1 << 60;
    fs.f_blocks = 1 << 61;
    fs.f_favail = 15;
    assert_eq!(reported(fs).available_bytes, None);
    assert_eq!(reported(fs).available_inodes, Some(Revision(15)));
    fs.f_frsize = 0;
    assert_eq!(reported(fs).available_bytes, None);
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
