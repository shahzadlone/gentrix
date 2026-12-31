use super::*;

// Device and inode alone can be reused after unlink. Keep the observed
// creation timestamp too; do not substitute mutable mtime or ctime.
record!(DirectoryIdentity {
    device: Revision,
    inode: Revision,
    created_secs: Revision,
    created_nanos: u32,
});

#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Project {
    pub id: ProjectId,
    pub root: String,
    pub identity: DirectoryIdentity,
}

/// The last catalog decision fences a move away and back to the same path.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct ProjectRelocation {
    pub instance: Instance,
    pub operation: OperationId,
    pub previous: OperationId,
    pub project: Project,
    pub root: String,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ProjectReview {
    pub source: String,
    pub root: String,
    pub name: String,
    pub review: String,
    pub existing: Option<ProjectId>,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct FileKey {
    pub path: String,
    pub version: String,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct FileDraft {
    // Only explicit null means the project root. An omitted parent must
    // never turn a nested creation into a top-level one.
    #[serde(deserialize_with = "Option::deserialize")]
    pub folder: Option<FileKey>,
    pub name: String,
    pub text: String,
}

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct CreateFile {
    pub instance: Instance,
    pub operation: OperationId,
    pub project: ProjectId,
    pub draft: FileDraft,
}

// Do not store a filename or file contents in the operation journal.
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct FileCreated {
    pub instance: Instance,
    pub operation: OperationId,
    pub project: ProjectId,
    pub binding: [u8; 32],
    pub version: String,
}

impl FileCreated {
    pub fn valid(
        &self,
        instance: Instance,
        operation: OperationId,
        project: ProjectId,
        binding: [u8; 32],
    ) -> bool {
        self.instance == instance
            && self.operation == operation
            && self.project == project
            && self.binding == binding
            && self.version.strip_prefix("sha256:").is_some_and(|s| {
                s.len() == 64
                    && s.bytes()
                        .all(|c| c.is_ascii_digit() || matches!(c, b'a'..=b'f'))
            })
    }
}
