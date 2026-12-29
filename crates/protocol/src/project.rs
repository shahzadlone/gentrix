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

#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ProjectReview {
    pub source: String,
    pub root: String,
    pub name: String,
    pub review: String,
    pub existing: Option<ProjectId>,
}
