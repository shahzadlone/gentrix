//! Sample only published record names. Never initialize an absent area,
//! wait behind keyring access or read a payload just to measure its size.
use super::*;
use crate::{archive::SLOTS, print_private};
use gentrix_protocol::{DiskCapacity, Revision};
use std::fs::TryLockError;

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Report {
    desktop: Area,
    saved_text: Area,
}

#[derive(Serialize)]
#[serde(tag = "state", rename_all = "snake_case")]
enum Area {
    Absent,
    Unavailable,
    Busy,
    Measured {
        records: Vec<Sample>,
    },
    Capacity {
        #[serde(flatten)]
        counters: DiskCapacity,
    },
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Sample {
    name: &'static str,
    limit_bytes: Revision,
    #[serde(flatten)]
    observation: Observation,
}

#[derive(Serialize)]
#[serde(
    tag = "state",
    rename_all = "snake_case",
    rename_all_fields = "camelCase"
)]
enum Observation {
    Absent,
    Unavailable,
    Measured {
        logical_bytes: Revision,
        allocated_bytes: Revision,
        over_limit: bool,
    },
}

fn measure(dir: &File, root: &fs::Metadata, kind: Kind) -> Observation {
    let path = format!("/proc/self/fd/{}/{}", dir.as_raw_fd(), kind.name);
    let meta = match fs::symlink_metadata(path) {
        Err(e) if e.kind() == ErrorKind::NotFound => return Observation::Absent,
        Err(_) => return Observation::Unavailable,
        Ok(meta) => meta,
    };
    if !meta.is_file()
        || meta.uid() != root.uid()
        || meta.dev() != root.dev()
        || meta.mode() & 0o077 != 0
        || meta.nlink() != 1
    {
        return Observation::Unavailable;
    }
    let Some(bytes) = meta.blocks().checked_mul(512) else {
        return Observation::Unavailable;
    };
    Observation::Measured {
        logical_bytes: Revision(meta.len()),
        allocated_bytes: Revision(bytes),
        over_limit: meta.len() > kind.limit,
    }
}

fn inspect(area: &str, read: impl FnOnce(&File, &fs::Metadata) -> Area) -> Area {
    match inspect_area(area, |dir, root| read(&dir, root)) {
        Ok(Some(sample)) => sample,
        Ok(None) => Area::Absent,
        Err(_) => Area::Unavailable,
    }
}

fn sample(area: &str, kinds: impl IntoIterator<Item = Kind>) -> Area {
    inspect(area, |dir, root| {
        match dir.try_lock_shared() {
            Ok(()) => (),
            Err(TryLockError::WouldBlock) => return Area::Busy,
            Err(_) => return Area::Unavailable,
        }
        let records = kinds
            .into_iter()
            .map(|kind| Sample {
                name: kind.name,
                limit_bytes: Revision(kind.limit),
                observation: measure(dir, root, kind),
            })
            .collect();
        Area::Measured { records }
    })
}

pub(crate) fn capacity() -> io::Result<()> {
    let check = |dir: &File, _: &fs::Metadata| match gentrix_local::footprint::available(dir) {
        Ok(counters) => Area::Capacity { counters },
        Err(_) => Area::Unavailable,
    };
    print_private(&Report {
        desktop: inspect(DESKTOP, check),
        saved_text: inspect(OUTPUT, check),
    })
}

pub(crate) fn show() -> io::Result<()> {
    let desktop = sample(
        DESKTOP,
        [
            REMINDERS,
            SPACE_DRAFTS,
            FOCUS,
            STARTING_FOLDER,
            ROUTES,
            GUIDE,
            MAP,
            READS,
            TURN_READS,
            SNOOZES,
            CLONES,
            PROJECT_INITS,
            PROJECT_FOLDERS,
            PROGRAMS,
            OMP_LINKS,
            SCRATCH,
            ORGANIZATION,
            DISPOSITION,
        ],
    );
    let encrypted = std::iter::once("vault").chain(SLOTS).map(|name| Kind {
        name,
        limit: OUTPUT_LIMIT,
    });
    print_private(&Report {
        desktop,
        saved_text: sample(OUTPUT, encrypted),
    })
}
