//! Guest serial controller. Only JSON lines cross the runtime's desktop socket.
//! Inventory reads the kernel and user's file independently of runtime replies.
use std::fs;
use std::io::{self, BufRead, BufReader, Write};
use std::os::unix::{fs::MetadataExt, net::UnixStream};
use std::path::Path;
use std::process::{Command, Stdio};

fn inventory() -> io::Result<()> {
    let mut shells = Vec::new();
    let mut owners = 0;
    for entry in fs::read_dir("/proc")? {
        let entry = entry?;
        let Ok(pid) = entry.file_name().to_string_lossy().parse::<u32>() else {
            continue;
        };
        let dir = entry.path();
        let Ok(exe) = fs::read_link(dir.join("exe")) else {
            continue; // Kernel threads have no executable.
        };
        if exe == Path::new("/bin/bash") {
            assert!(fs::read_link(dir.join("fd/0"))?.starts_with("/dev/pts"));
            shells.push(pid);
        } else if exe == Path::new("/stage/owner-candidate") {
            assert!(fs::read_to_string(dir.join("maps"))?.contains("libghostty-vt.so.1"));
            owners += 1; // Includes admission nodes running the same executable.
        }
    }
    let mut ptys = 0;
    for entry in fs::read_dir("/dev/pts")? {
        if entry?.file_name().to_string_lossy().parse::<u32>().is_ok() {
            ptys += 1;
        }
    }
    let file = fs::read("beta/notes.txt")?;
    println!("GX:{{\"shells\":{shells:?},\"owners\":{owners},\"ptys\":{ptys},\"file\":{file:?}}}");
    Ok(())
}

fn main() -> io::Result<()> {
    let mut runtime = Command::new("/stage/runtime")
        .arg(std::env::args_os().nth(1).unwrap())
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .spawn()?;
    let mut output = BufReader::new(runtime.stdout.take().unwrap());
    let mut line = String::new();
    output.read_line(&mut line)?;
    assert_eq!(line.trim(), "ready");
    assert!(
        fs::read_to_string(format!("/proc/{}/maps", runtime.id()))?.contains("libdefra_ffi.so")
    );
    assert_eq!(fs::metadata("desktop.sock")?.mode() & 0o077, 0);
    println!("GX:ready");
    for message in io::stdin().lock().lines() {
        let request = message?;
        match request.as_str() {
            "!inventory" => inventory()?,
            "!sync" => {
                assert!(Command::new("/bin/busybox").arg("sync").status()?.success());
                println!("GX:synced");
            }
            _ => {
                let mut link = UnixStream::connect("desktop.sock")?;
                writeln!(link, "{request}")?;
                line.clear();
                BufReader::new(link).read_line(&mut line)?;
                assert!(line.ends_with('\n'));
                print!("GX:{line}");
            }
        }
    }
    Ok(())
}
