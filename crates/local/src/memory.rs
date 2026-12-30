//! Linux cgroup v2 samples. Never expose a path or unrelated member PID.
use crate::open_at;
use gentrix_protocol::*;
use std::{
    collections::BTreeMap,
    ffi::{CStr, CString},
    fs::File,
    io::Read,
    os::{
        fd::AsRawFd,
        unix::fs::{FileExt, MetadataExt},
    },
    sync::Arc,
};

const MAX_DEPTH: usize = 24;

fn text(file: File, buf: &mut String, limit: u64) -> Option<&str> {
    buf.clear();
    file.take(limit + 1).read_to_string(buf).ok()?;
    (buf.len() as u64 <= limit).then_some(buf)
}

fn entry<'a>(source: &'a str, key: &str) -> Option<&'a str> {
    let mut rows = source.lines().filter_map(|line| {
        let (name, value) = line.split_once(char::is_whitespace)?;
        (name == key).then_some(value.trim())
    });
    let value = rows.next()?;
    rows.next().is_none().then_some(value)
}

fn number(value: &str) -> Option<u64> {
    value.as_bytes().first()?.is_ascii_digit().then_some(())?;
    value.parse().ok()
}

fn stall(line: &str) -> Option<Stall> {
    let field = |key: &str| {
        let mut fields = line
            .split_ascii_whitespace()
            .filter_map(|v| v.strip_prefix(key));
        let value = fields.next()?;
        fields.next().is_none().then_some(value)
    };
    let (whole, fraction) = field("avg10=")?.split_once('.')?;
    if fraction.len() != 2 {
        return None;
    }
    let points = number(whole)?
        .checked_mul(100)?
        .checked_add(number(fraction)?)?;
    (points <= 10_000).then_some(Stall {
        avg10_basis_points: points as u16,
        total_us: Revision(number(field("total=")?)?),
    })
}

fn stalls(source: &str) -> MemoryStalls {
    MemoryStalls {
        some: entry(source, "some").and_then(stall),
        full: entry(source, "full").and_then(stall),
    }
}

fn host(info: &str, pressure: &str) -> HostMemory {
    let bytes = |key| {
        let mut fields = entry(info, key)?.split_ascii_whitespace();
        let n = number(fields.next()?)?.checked_mul(1024)?;
        (fields.next()? == "kB" && fields.next().is_none()).then_some(Revision(n))
    };
    let total_bytes = bytes("MemTotal:").filter(|v| v.0 > 0);
    let swap_total_bytes = bytes("SwapTotal:");
    HostMemory {
        total_bytes,
        available_bytes: bytes("MemAvailable:").filter(|v| total_bytes.is_none_or(|n| *v <= n)),
        swap_total_bytes,
        swap_free_bytes: bytes("SwapFree:").filter(|v| swap_total_bytes.is_none_or(|n| *v <= n)),
        stalls: stalls(pressure),
    }
}

fn limit(value: &str) -> Option<MemoryLimit> {
    match value.trim() {
        "max" => Some(MemoryLimit::Max),
        raw => Some(MemoryLimit::Bytes(Revision(number(raw)?))),
    }
}

fn read<'a>(dir: &File, name: &CStr, buf: &'a mut String, max: u64) -> Option<&'a str> {
    text(open_at(dir, name, libc::O_RDONLY, 0).ok()?, buf, max)
}

fn group(dir: &File, buf: &mut String, (device, inode): GroupId) -> MemoryGroup {
    let events = read(dir, c"memory.events", buf, 4096).unwrap_or_default();
    let event = |key| number(entry(events, key)?).map(Revision);
    let high_events = event("high");
    let oom_events = event("oom");
    let oom_kills = event("oom_kill");
    let mut counter = |name| {
        read(dir, name, buf, 64)
            .and_then(|v| number(v.trim()))
            .map(Revision)
    };
    MemoryGroup {
        device,
        inode,
        current_bytes: counter(c"memory.current"),
        swap_current_bytes: counter(c"memory.swap.current"),
        high: read(dir, c"memory.high", buf, 64).and_then(limit),
        max: read(dir, c"memory.max", buf, 64).and_then(limit),
        swap_max: read(dir, c"memory.swap.max", buf, 64).and_then(limit),
        stalls: stalls(read(dir, c"memory.pressure", buf, 4096).unwrap_or_default()),
        high_events,
        oom_events,
        oom_kills,
    }
}

fn placement(record: &str) -> Option<&str> {
    let path = record.strip_prefix("0::/")?.strip_suffix('\n')?;
    if !path.is_empty()
        && (path.split('/').count() > MAX_DEPTH
            || path
                .split('/')
                .any(|name| matches!(name, "" | "." | "..") || name.contains('\n')))
    {
        return None;
    }
    Some(path)
}

pub type GroupId = (Revision, Revision);
pub type Levels = Arc<[GroupId]>;
pub const MAX_GROUPS: usize = 256;

struct Leaf {
    members: Vec<u32>,
    levels: Levels,
}

pub fn build_unit(run: RunId, build: OperationId) -> String {
    format!("gentrix-build-{run}-{build}.scope")
}

// Never follow a unit name onto a new invocation. Keep one directory
// descriptor per admitted build, not one per member or hierarchy level.
pub struct BuildGroup {
    dir: File,
    path: String,
    id: GroupId,
}

fn pin_unit(path: &str, id: GroupId) -> Option<File> {
    let root = File::open("/sys/fs/cgroup").ok()?;
    let dir = open_at(
        &root,
        &CString::new(path).ok()?,
        libc::O_PATH | libc::O_DIRECTORY,
        0,
    )
    .ok()?;
    let meta = dir.metadata().ok()?;
    if id != (Revision(meta.dev()), Revision(meta.ino()))
        || read(&dir, c"memory.oom.group", &mut String::new(), 16)?.trim() != "1"
    {
        return None;
    }
    Some(dir)
}

/// A cgroup pathname may be reused by a later unit. Read the local kernel
/// counters only through the directory pinned before guest exec.
pub struct OomWatch {
    events: File,
    path: String,
    invocation: InvocationId,
    id: GroupId,
    since_ms: Revision,
    baseline: u64,
}

impl OomWatch {
    pub fn pin(
        pid: u32,
        unit: &str,
        id: GroupId,
        invocation: Option<InvocationId>,
        since_ms: Revision,
    ) -> Option<Self> {
        let invocation = invocation?;
        let proc = File::open(format!("/proc/{pid}")).ok()?;
        let mut record = String::new();
        let path = placement(read(&proc, c"cgroup", &mut record, 8192)?)?;
        if path.rsplit('/').next()? != unit {
            return None;
        }
        let dir = pin_unit(path, id)?;
        let mut buf = String::new();
        if read(&dir, c"cgroup.procs", &mut buf, 64)?
            .trim()
            .parse::<u32>()
            .ok()?
            != pid
            || placement(read(&proc, c"cgroup", &mut buf, 8192)?)? != path
        {
            return None;
        }
        let events = open_at(&dir, c"memory.events.local", libc::O_RDONLY, 0).ok()?;
        let baseline = Self::kills(&events)?;
        Some(Self {
            events,
            path: path.to_owned(),
            invocation,
            id,
            since_ms,
            baseline,
        })
    }

    fn kills(events: &File) -> Option<u64> {
        let mut buf = [0; 4096];
        let n = events.read_at(&mut buf, 0).ok()?;
        if n == buf.len() || !buf[..n].ends_with(b"\n") {
            return None;
        }
        number(entry(std::str::from_utf8(&buf[..n]).ok()?, "oom_kill")?)
    }

    pub fn named(&self, absolute: &str) -> bool {
        absolute.strip_prefix('/') == Some(self.path.as_str())
    }

    pub fn still_pinned(&self) -> bool {
        pin_unit(&self.path, self.id).is_some()
    }

    pub fn kernel_delta(&self) -> Option<Revision> {
        let kills = Self::kills(&self.events)?.checked_sub(self.baseline)?;
        (kills != 0).then_some(Revision(kills))
    }

    pub fn finish(
        &self,
        observed_ms: Revision,
        kills: Option<Revision>,
        report: Option<OomdReport>,
    ) -> Option<ScopeOom> {
        let event = ScopeOom {
            invocation: self.invocation,
            device: self.id.0,
            inode: self.id.1,
            since_ms: self.since_ms,
            observed_ms,
            kills,
            oomd: report.filter(|r| r.recent(self.since_ms, observed_ms)),
        };
        event.valid().then_some(event)
    }
}

impl BuildGroup {
    pub fn pin(pid: u32, origin: BuildOrigin) -> Option<Self> {
        let proc = File::open(format!("/proc/{pid}")).ok()?;
        let mut record = String::new();
        let path = placement(read(&proc, c"cgroup", &mut record, 8192)?)?;
        if path.rsplit('/').next()? != build_unit(origin.run, origin.build) {
            return None;
        }
        let id = (origin.device, origin.inode);
        let dir = pin_unit(path, id)?;
        let mut buf = String::new();
        let actual = group(&dir, &mut buf, id);
        let requested = origin.requested;
        let bytes = |v| Some(MemoryLimit::Bytes(v));
        if actual.high != bytes(requested.high)
            || actual.max != bytes(requested.max)
            || actual.swap_max != bytes(requested.swap)
            || requested.validate().is_err()
            || read(&dir, c"cgroup.procs", &mut buf, 64)?
                .trim()
                .parse::<u32>()
                .ok()?
                != pid
            || placement(read(&proc, c"cgroup", &mut buf, 8192)?)? != path
        {
            return None;
        }
        Some(Self {
            dir,
            path: path.into(),
            id,
        })
    }

    // cgroup.events covers the entire subtree, even if the verifier's
    // direct successor has exited or descendants have been reparented.
    pub fn populated(&self, buf: &mut String) -> Option<bool> {
        // kernfs directories can still report links after removal. A
        // deleted directory descriptor cannot name a later invocation.
        let Some(events) = read(&self.dir, c"cgroup.events", buf, 4096) else {
            let path =
                std::fs::read_link(format!("/proc/self/fd/{}", self.dir.as_raw_fd())).ok()?;
            return path
                .as_os_str()
                .as_encoded_bytes()
                .ends_with(b" (deleted)")
                .then_some(false);
        };
        match entry(events, "populated")? {
            "1" => Some(true),
            "0" => Some(false),
            _ => None,
        }
    }
}

// A sampling pass reads each hierarchy level and member list once, even
// when every job shares a scope. No paths or unrelated PIDs on the wire.
#[derive(Default)]
pub struct Scan {
    pub groups: BTreeMap<GroupId, MemoryGroup>,
    paths: BTreeMap<String, Leaf>,
    buf: String,
    record: String,
}

fn leaf(path: &str, buf: &mut String, groups: &mut BTreeMap<GroupId, MemoryGroup>) -> Option<Leaf> {
    let root = File::open("/sys/fs/cgroup").ok()?;
    let mut stat = std::mem::MaybeUninit::<libc::statfs>::uninit();
    // SAFETY: fstatfs initializes stat on success, while root remains open.
    if unsafe {
        libc::fstatfs(root.as_raw_fd(), stat.as_mut_ptr()) != 0
            || stat.assume_init().f_type != libc::CGROUP2_SUPER_MAGIC
    } {
        return None;
    }
    let mut dirs = vec![root];
    for name in path.split('/').filter(|s| !s.is_empty()) {
        let child = open_at(
            dirs.last()?,
            &CString::new(name).ok()?,
            libc::O_PATH | libc::O_DIRECTORY,
            0,
        )
        .ok()?;
        dirs.push(child);
    }
    let leaf = dirs.last()?;
    let members = read(leaf, c"cgroup.procs", buf, 64 << 10)?
        .lines()
        .map(str::parse)
        .collect::<Result<Vec<u32>, _>>()
        .ok()?;
    let mut levels = Vec::with_capacity(dirs.len());
    for dir in dirs.iter().rev() {
        let meta = dir.metadata().ok()?;
        let key = (Revision(meta.dev()), Revision(meta.ino()));
        if groups.len() == MAX_GROUPS && !groups.contains_key(&key) {
            return None;
        }
        groups.entry(key).or_insert_with(|| group(dir, buf, key));
        levels.push(key);
    }
    Some(Leaf {
        members,
        levels: levels.into(),
    })
}

impl Scan {
    fn location(&mut self, pid: u32) -> Option<&Leaf> {
        // Pin the PID object. Require positive membership: a cgroup namespace
        // and the visible mount need not have the same root.
        let proc = File::open(format!("/proc/{pid}")).ok()?;
        let path = placement(read(&proc, c"cgroup", &mut self.record, 8192)?)?;
        if !self.paths.contains_key(path) {
            let data = leaf(path, &mut self.buf, &mut self.groups)?;
            self.paths.insert(path.to_owned(), data);
        }
        let data = self.paths.get(path)?;
        if !data.members.contains(&pid)
            || placement(read(&proc, c"cgroup", &mut self.buf, 8192)?)? != path
        {
            return None;
        }
        Some(data)
    }

    pub fn build_levels(&mut self, unit: &BuildGroup) -> Option<Levels> {
        let path = &unit.path;
        let levels = if let Some(data) = self.paths.get(path) {
            data.levels.clone()
        } else {
            leaf(path, &mut self.buf, &mut self.groups)?.levels
        };
        (levels.first()? == &unit.id && unit.populated(&mut self.buf)?).then_some(levels)
    }

    pub fn levels(&mut self, pid: u32) -> Option<Levels> {
        Some(self.location(pid)?.levels.clone())
    }

    /// Verify this process is alone in a freshly placed, named unit. A
    /// successful manager reply alone does not prove kernel membership.
    pub fn own_unit(&mut self, name: &str) -> Option<Levels> {
        let pid = std::process::id();
        let leaf = self.location(pid)?;
        if leaf.members != [pid] {
            return None;
        }
        let levels = leaf.levels.clone();
        let path = placement(&self.record)?;
        if path.rsplit('/').next()? != name {
            return None;
        }
        pin_unit(path, levels[0])?;
        Some(levels)
    }

    pub fn scope(&mut self, pid: u32) -> Option<MemoryScope> {
        let leaf = self.location(pid)?;
        let levels = leaf.levels.clone();
        let keeper_in_leaf = leaf.members.contains(&std::process::id());
        Some(MemoryScope {
            groups: levels.iter().map(|id| self.groups[id]).collect(),
            keeper_in_leaf,
        })
    }

    pub fn machine(&mut self) -> HostMemory {
        host(
            File::open("/proc/meminfo")
                .ok()
                .and_then(|f| text(f, &mut self.buf, 32 << 10))
                .unwrap_or_default(),
            File::open("/proc/pressure/memory")
                .ok()
                .and_then(|f| text(f, &mut self.record, 4096))
                .unwrap_or_default(),
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn absent_swap_is_not_depletion_or_missing_evidence() {
        let n = host(
            "MemTotal: 128 kB\nMemAvailable: 12 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n",
            "",
        );
        assert_eq!(n.available_bytes, Some(Revision(12 * 1024)));
        assert_eq!(n.swap_total_bytes, Some(Revision(0)));
        assert_eq!(n.stalls.some, None);
        let depleted = host("SwapTotal: 1 kB\nSwapFree: 0 kB\nMemFree: 13 kB", "");
        assert_eq!(depleted.swap_total_bytes, Some(Revision(1024)));
        assert_eq!(depleted.swap_free_bytes, Some(Revision(0)));
        assert_eq!(depleted.available_bytes, None);
        let partial = host(
            "MemTotal: 5 kB\nMemAvailable: 6 kB\nSwapTotal: 18446744073709551615 kB\nSwapFree: 1 B",
            "",
        );
        assert_eq!(partial.total_bytes, Some(Revision(5120)));
        assert_eq!(partial.available_bytes, None);
        assert_eq!(partial.swap_total_bytes, None);
        assert_eq!(partial.swap_free_bytes, None);
    }

    #[test]
    fn pressure_preserves_independent_stalls_and_exact_counters() {
        let psi = stalls(
            "full avg10=0.01 avg60=9.00 total=300\nsome avg10=100.00 avg300=5.00 total=9007199254740993\n",
        );
        assert_eq!(psi.full.unwrap().avg10_basis_points, 1);
        assert_eq!(psi.some.unwrap().avg10_basis_points, 10000);
        assert_eq!(psi.some.unwrap().total_us.0, 9007199254740993);
        for bad in [
            "100.01",
            "0.0",
            "-1.00",
            "0.+2",
            "nan",
            "184467440737095517.00",
        ] {
            let psi = stalls(&format!(
                "some avg10={bad} total=12\nfull avg10=0.00 total=0"
            ));
            assert_eq!(psi.some, None);
            assert_eq!(psi.full.unwrap().total_us, Revision(0));
        }
        assert_eq!(stall("avg10=1.00 total=2 total=4"), None);
        assert_eq!(limit("max\n"), Some(MemoryLimit::Max));
        assert_eq!(limit("0\n"), Some(MemoryLimit::Bytes(Revision(0))));
        assert_eq!(limit(""), None);
    }

    #[test]
    fn ambiguous_or_escaping_placements_are_unavailable() {
        assert_eq!(placement("0::/\n"), Some(""));
        assert_eq!(placement("0::/unit:one/leaf\n"), Some("unit:one/leaf"));
        for bad in [
            "0::/../hidden\n",
            "0:://other\n",
            "0::/extra\n0::/target\n",
            "2:memory:/name\n",
            "0::/cut",
        ] {
            assert_eq!(placement(bad), None);
        }
        assert!(placement(&format!("0::/{}leaf\n", "a/".repeat(MAX_DEPTH))).is_none());
    }
}
