//! An explicit, unbound starting directory. No adoption, shell command,
//! project discovery or storage of paths in launch reminders.
use super::*;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{collections::HashMap, fs, os::unix::fs::MetadataExt};

pub(super) struct Folder {
    source: String,
    root: String,
    pub identity: DirectoryIdentity,
}

impl Folder {
    pub fn resolve(client: &Client, path: &str) -> io::Result<Self> {
        if !client.supports("shell.directory") || !client.supports("operation.finish") {
            return Err(io::Error::other(
                "Unsupported: keeper cannot pin the starting folder",
            ));
        }
        let source = std::path::absolute(path)?
            .into_os_string()
            .into_string()
            .map_err(|_| invalid())?;
        let (folder, identity) = gentrix_local::project::review(source).map_err(|reason| {
            io::Error::other(format!(
                "Starting folder unavailable ({reason:?}). No shell requested."
            ))
        })?;
        Ok(Self {
            source: folder.source,
            root: folder.root,
            identity,
        })
    }

    pub fn apply(&self, launch: &mut Launch) {
        launch.cwd.clone_from(&self.root);
    }

    fn token(&self, layout: &Layout, program: &str) -> io::Result<String> {
        let intent = (
            "gentrix.v1.shell.directory",
            layout.instance,
            layout.space,
            layout.revision,
            program,
            &self.source,
            &self.root,
            self.identity,
        );
        Ok(format!(
            "{:x}",
            Sha256::digest(serde_json::to_vec(&intent)?)
        ))
    }

    pub fn verify(
        &self,
        layout: &Layout,
        space: SpaceId,
        program: &str,
        token: &str,
    ) -> io::Result<()> {
        if space != layout.space || self.token(layout, program)? != token {
            return Err(io::Error::other(
                "Starting folder, program or desk changed. Review again.",
            ));
        }
        Ok(())
    }

    pub fn offer(&self, client: &mut Client, layout: &Layout, writable: bool) -> io::Result<Value> {
        let program = shell();
        let mut matches = Vec::new();
        let mut unknown = 0;
        if !layout.tabs.is_empty() {
            // Inspect only the leader's directory identity, not argv, directory
            // names or descendants. The keeper records exit before PID reuse;
            // bracket the observations so a reused PID can never be a match.
            let before = client.list()?;
            let observations: HashMap<_, _> = before
                .iter()
                .filter(|s| s.exit.is_none())
                .map(|s| {
                    let same = fs::metadata(format!("/proc/{}/cwd", s.pid)).ok().map(|m| {
                        m.dev() == self.identity.device.0 && m.ino() == self.identity.inode.0
                    });
                    (s.target.pane, (s.target, s.pid, same))
                })
                .collect();
            for status in client.list()? {
                if status.exit.is_some() {
                    continue;
                }
                match observations.get(&status.target.pane) {
                    Some(&(target, pid, Some(same)))
                        if target == status.target && pid == status.pid =>
                    {
                        if same {
                            matches.push(target);
                        }
                    }
                    _ => unknown += 1,
                }
            }
        }
        let available = writable && config::check_host(false).is_ok();
        Ok(json!({
            "source":self.source, "cwd":self.root, "program":program,
            "matches":matches, "unknown":unknown,
            "review":available.then(|| self.token(layout, &program)).transpose()?,
        }))
    }
}
