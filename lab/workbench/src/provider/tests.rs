use super::*;
use std::os::unix::fs::{DirBuilderExt, symlink};
use std::os::unix::net::UnixListener;
use std::sync::atomic::{AtomicU64, Ordering};

struct Study(PathBuf);

impl Study {
    fn new() -> Result<(Self, Provider)> {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        let path = std::env::temp_dir().join(format!("gentrix-panes-{}-{}", std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed)));
        fs::DirBuilder::new().mode(0o700).create(&path)?;
        let study = Self(path);
        fs::create_dir(study.0.join("home"))?;
        fs::create_dir(study.0.join("peer"))?;
        let root = directory(&study.0)?;
        Ok((study, Provider { root, index: None }))
    }
}

impl Drop for Study {
    fn drop(&mut self) {
        fs::remove_dir_all(&self.0).unwrap();
    }
}

fn render(tool: &str, path: &str) -> Request {
    Request { op: "render".into(), tool: tool.into(), host: "home".into(), path: path.into(), ..Request::default() }
}

fn checked(op: &str, pane: &Value) -> Request {
    let mut req: Request = serde_json::from_value(pane.clone()).unwrap();
    req.op = op.into();
    req.source = None;
    req
}

#[test]
fn navigate_filter_and_refuse_reordered_selection() -> Result<()> {
    let (study, mut provider) = Study::new()?;
    let dir = study.0.join("home/cities");
    fs::create_dir(&dir)?;
    fs::write(dir.join("b.txt"), "B")?;
    fs::write(dir.join("c.txt"), "C")?;
    let root = provider.handle(render("files", ""))?;
    assert_eq!(root["directory"], true);
    let open = provider.handle(checked("check", &root))?;
    let mut enter = render("files", "cities");
    enter.source = Some(open["source"].as_str().unwrap().into());
    let page = provider.handle(enter)?;
    assert_eq!(page["target"], "cities/b.txt");
    assert!(page["actions"].as_array().unwrap().contains(&json!("up")));
    let select = || Request {
        source: Some(page["source"].as_str().unwrap().into()), selected: 1, ..render("files", "cities")
    };
    let c = provider.handle(select())?;
    assert_eq!(c["target"], "cities/c.txt");
    fs::write(dir.join("a.txt"), "A")?;
    assert!(provider.handle(select()).is_err());
    assert!(provider.handle(checked("check", &c)).is_err());
    let filtered = provider.handle(Request { query: "C.TXT".into(), ..render("files", "cities") })?;
    assert_eq!(filtered["rows"], json!([["c.txt", "File", "1"]]));
    let empty = provider.handle(Request { query: "missing".into(), ..render("files", "cities") })?;
    assert_eq!(empty["selected"], -1);
    assert_eq!(empty["pin"], "");
    assert!(provider.handle(checked("copy", &empty)).is_err());
    Ok(())
}

#[test]
fn changed_bytes_invalidate_checks_open_and_copy_even_outside_selected_row() -> Result<()> {
    let (study, mut provider) = Study::new()?;
    let path = study.0.join("home/notes.txt");
    fs::write(&path, "alpha\nbeta")?;
    let browser = provider.handle(render("files", ""))?;
    let opened = provider.handle(checked("check", &browser))?;
    let data = || Request {
        source: Some(opened["source"].as_str().unwrap().into()), ..render("data", "notes.txt")
    };
    let view = provider.handle(data())?;
    assert_eq!(view["rows"][0], json!(["1", "alpha"]));
    assert!(provider.handle(checked("copy", &view)).is_err());
    fs::write(&path, "alpha\nBETA")?;
    assert!(provider.handle(data()).is_err());
    assert!(provider.handle(checked("check", &view)).is_err());
    assert!(provider.handle(checked("check", &browser)).is_err());
    assert!(provider.handle(checked("copy", &browser)).is_err());
    assert!(!study.0.join("peer/notes.txt").exists());
    Ok(())
}

#[test]
fn staged_copy_preserves_bytes_and_never_replaces_or_follows_destination() -> Result<()> {
    let (study, mut provider) = Study::new()?;
    let dir = study.0.join("home/group");
    fs::create_dir(&dir)?;
    let bytes = [0, 1, 27, 255, 10];
    fs::write(dir.join("a β.bin"), bytes)?;
    let files = provider.handle(render("files", "group"))?;
    let dest = study.0.join("peer/a β.bin");
    let private = study.0.join("private");
    fs::write(&private, "keep")?;
    symlink(&private, &dest)?;
    assert!(provider.handle(checked("copy", &files)).is_err());
    assert!(dest.is_symlink());
    assert_eq!(fs::read(&private)?, b"keep");
    fs::remove_file(&dest)?;
    let receipt = provider.handle(checked("copy", &files))?;
    assert_eq!(receipt, json!({"name":"a β.bin", "bytes":5}));
    assert_eq!(fs::read(&dest)?, bytes);
    fs::write(&dest, "existing")?;
    assert!(provider.handle(checked("copy", &files)).is_err());
    assert_eq!(fs::read(&dest)?, b"existing");
    assert_eq!(fs::read_dir(study.0.join("peer"))?.count(), 1);
    let peer = provider.handle(Request { host: "peer".into(), ..render("files", "") })?;
    provider.handle(checked("copy", &peer))?;
    assert_eq!(fs::read(study.0.join("home/a β.bin"))?, b"existing");
    Ok(())
}

#[test]
fn symlinks_special_files_and_parent_paths_are_not_resources() -> Result<()> {
    let (study, mut provider) = Study::new()?;
    fs::write(study.0.join("peer/x.txt"), "private")?;
    symlink("../peer", study.0.join("home/link"))?;
    symlink("../peer/x.txt", study.0.join("home/x.txt"))?;
    let _socket = UnixListener::bind(study.0.join("home/socket"))?;
    for path in ["../peer/x.txt", "/etc/passwd", "link/x.txt", "x.txt", "socket", "./x.txt", "link//x.txt"] {
        assert!(provider.handle(render("data", path)).is_err(), "{path}");
    }
    assert!(provider.handle(render("files", "link")).is_err());
    let page = provider.handle(render("files", ""))?;
    assert_eq!(page["actions"], json!(["filter"]));
    assert_eq!(page["pin"], "");
    assert!(provider.handle(checked("copy", &page)).is_err());
    fs::rename(study.0.join("home"), study.0.join("original"))?;
    symlink("peer", study.0.join("home"))?;
    assert!(provider.handle(render("files", "")).is_err());
    Ok(())
}

#[test]
fn logical_record_paging_and_sparse_filter_work_beyond_first_buffer() -> Result<()> {
    let (study, mut provider) = Study::new()?;
    let path = study.0.join("home/rows.csv");
    let mut file = io::BufWriter::new(File::create(&path)?);
    file.write_all(b"number,name\r\n")?;
    let last = PAGE * 200;
    for i in 0..=last {
        let tag = if i % 100 == 0 { "Match" } else { "Other" };
        write!(file, "{i},\"{tag},\"\"quoted\"\"\n{i}\"\r\n")?;
    }
    file.flush()?;
    let table = |offset, query: &str| Request { offset, query: query.into(), ..render("data", "rows.csv") };
    let first = provider.handle(table(0, ""))?;
    assert_eq!(first["columns"], json!(["number", "name"]));
    assert_eq!(first["total"], last + 1);
    assert_eq!(first["more"], true);
    let tail = provider.handle(table(last, ""))?;
    assert_eq!(tail["rows"], json!([["4800", "Match,\"quoted\"\\n4800"]]));
    assert_eq!(tail["more"], false);
    let filtered = provider.handle(table(PAGE, "MATCH"))?;
    assert_eq!(filtered["total"], 49);
    assert_eq!(filtered["rows"][0][0], "2400");
    assert_eq!(filtered["rows"][PAGE - 1][0], "4700");
    assert_eq!(provider.handle(checked("check", &filtered))?["pin"], filtered["pin"]);
    fs::write(&path, "number,name\n1,changed\n")?;
    assert!(provider.handle(checked("check", &filtered)).is_err());
    assert_eq!(provider.handle(table(0, ""))?["rows"], json!([["1", "changed"]]));
    Ok(())
}

#[test]
fn tsv_quotes_and_record_limits() -> Result<()> {
    let (study, mut provider) = Study::new()?;
    let path = study.0.join("home/table.tsv");
    fs::write(&path, "id\tcity\n1\t\"San\tJose\"\n")?;
    let data = || render("data", "table.tsv");
    let table = provider.handle(data())?;
    assert_eq!(table["mime"], "text/tab-separated-values");
    assert_eq!(table["rows"], json!([["1", "San\\tJose"]]));
    fs::write(&path, format!("id\tcity\n1\t\"{}\"\n", "x".repeat(70_000)))?;
    assert!(provider.handle(data()).is_err());
    fs::write(&path, "a\tb\nc\n")?;
    assert!(provider.handle(data()).is_err());
    fs::write(&path, "a\t".repeat(32))?;
    assert!(provider.handle(data()).is_err());
    Ok(())
}

#[test]
fn nested_pointers_controls_and_binary_pages_are_inert() -> Result<()> {
    let (study, mut provider) = Study::new()?;
    fs::write(study.0.join("home/data.json"), br#"{"a/~":[true,null,{},[],{"name":"\u001b[2J\n"}]}"#)?;
    let tree = provider.handle(render("data", "data.json"))?;
    assert_eq!(tree["rows"], json!([
        ["/a~1~0/0", "boolean", "true"], ["/a~1~0/1", "null", "null"],
        ["/a~1~0/2", "object", "{}"], ["/a~1~0/3", "array", "[]"],
        ["/a~1~0/4/name", "string", "\\x1b[2J\\n"]
    ]));
    let name = "\x1b]title\x07.txt";
    fs::write(study.0.join("home").join(name), "\x1b]52;c;YQ==\x07\u{009b}\u{202e}\n")?;
    let text = provider.handle(render("data", name))?;
    assert_eq!(text["title"], "Data · \\x1b]title\\x07.txt");
    assert_eq!(text["rows"][0][1], "\\x1b]52;c;YQ==\\x07\\u{9b}\\u{202e}");
    let mut bytes = vec![0; PAGE * 16];
    bytes.extend_from_slice(&[255, 0, 27, b'X']);
    fs::write(study.0.join("home/unknown.bin"), bytes)?;
    let tail = provider.handle(Request { offset: PAGE, ..render("data", "unknown.bin") })?;
    assert_eq!(tail["mime"], "application/octet-stream");
    assert_eq!(tail["rows"], json!([["00000180", "ff001b58", "...X"]]));
    assert_eq!(tail["more"], false);
    Ok(())
}
