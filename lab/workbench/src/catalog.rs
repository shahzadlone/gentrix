//! Single-owner workspace head in the pinned DefraDB.rs v0.20.0 lean store.

use serde::{Deserialize, Serialize};
use std::ffi::{CStr, CString};
use std::fs::DirBuilder;
use std::num::NonZeroU64;
use std::os::unix::fs::DirBuilderExt;
use std::path::Path;

pub struct Catalog(defra::Node);

#[derive(Deserialize)]
struct Collection {
    #[serde(rename = "Name")]
    name: String,
}

#[derive(Deserialize)]
struct Head {
    #[serde(rename = "_docID")]
    id: String,
    revision: NonZeroU64,
    // The compare-and-save query doesn't fetch the old payload.
    payload: Option<String>,
}

#[derive(Deserialize)]
struct Rows {
    #[serde(
        rename = "Workspace",
        alias = "add_Workspace",
        alias = "update_Workspace"
    )]
    rows: Vec<Head>,
}

#[derive(Deserialize)]
struct Response {
    data: Option<Rows>,
    errors: Option<Vec<serde_json::Value>>,
}

#[derive(Serialize)]
struct Edit<'a> {
    #[serde(skip_serializing_if = "Option::is_none")]
    id: Option<&'a str>,
    revision: u64,
    payload: &'a str,
}

impl Catalog {
    pub fn open(path: &Path) -> Result<Self, String> {
        let name = CString::new(path.to_str().ok_or("DefraDB requires a UTF-8 path")?)
            .map_err(|e| e.to_string())?;
        if let Err(e) = DirBuilder::new().mode(0o700).create(path)
            && (e.kind() != std::io::ErrorKind::AlreadyExists
                || !path.symlink_metadata().is_ok_and(|m| m.is_dir()))
        {
            return Err(format!("catalog directory {}: {e}", path.display()));
        }
        let node = defra::Node::open(&name)?;
        match node.collections::<Vec<Collection>>()?.as_slice() {
            [] => node.add_schema(c"type Workspace { revision: Int payload: String }")?,
            [collection] if collection.name == "Workspace" => {}
            _ => return Err("not a workbench catalog".into()),
        }
        Ok(Self(node))
    }

    pub fn load(&self) -> Result<Option<(u64, String)>, String> {
        let tx = self.0.begin(true)?;
        let head = tx.head(c"{ Workspace(limit: 2) { _docID revision payload } }", None)?;
        tx.rollback()?;
        match head {
            None => Ok(None),
            Some(row) => Ok(Some((
                row.revision.get(),
                row.payload.ok_or("missing workspace payload")?,
            ))),
        }
    }

    pub fn save(&mut self, base: u64, payload: &str) -> Result<u64, String> {
        let tx = self.0.begin(false)?;
        let revision = tx.replace(base, payload)?;
        tx.commit()?;
        Ok(revision)
    }
}

impl defra::Transaction<'_> {
    fn head(&self, query: &CStr, variables: Option<&CStr>) -> Result<Option<Head>, String> {
        let response: Response = self.request(query, variables)?;
        if let Some(errors) = response.errors.filter(|errors| !errors.is_empty()) {
            return Err(format!("DefraDB request: {}", errors[0]));
        }
        let mut rows = response.data.ok_or("missing DefraDB response data")?.rows;
        // Never pick an arbitrary winner if an invalid catalog contains two heads.
        if rows.len() > 1 {
            return Err("multiple workspace heads".into());
        }
        Ok(rows.pop())
    }

    fn replace(&self, base: u64, payload: &str) -> Result<u64, String> {
        let old = self.head(c"{ Workspace(limit: 2) { _docID revision } }", None)?;
        let current = old.as_ref().map_or(0, |row| row.revision.get());
        if base != current {
            return Err(format!(
                "stale workspace revision {base}; current is {current}"
            ));
        }
        // The pinned store represents Int as a signed 64-bit value.
        if current >= i64::MAX as u64 {
            return Err("workspace revision exhausted".into());
        }
        let revision = current + 1;
        let id = old.as_ref().map(|row| row.id.as_str());
        let query = if id.is_some() {
            c"mutation($id: String!, $revision: Int!, $payload: String!) {
                update_Workspace(docID: $id, input: {revision: $revision, payload: $payload}) {
                    _docID revision
                }
            }"
        } else {
            c"mutation($revision: Int!, $payload: String!) {
                add_Workspace(input: {revision: $revision, payload: $payload}) { _docID revision }
            }"
        };
        // JSON variables escape embedded NULs and keep payloads out of GraphQL text.
        let json = serde_json::to_vec(&Edit {
            id,
            revision,
            payload,
        })
        .map_err(|e| e.to_string())?;
        let vars = CString::new(json).map_err(|e| e.to_string())?;
        let row = self
            .head(query, Some(&vars))?
            .ok_or("no workspace written")?;
        if row.revision.get() != revision || id.is_some_and(|expected| expected != row.id) {
            return Err("unexpected workspace mutation result".into());
        }
        Ok(revision)
    }
}

// Only this module touches the C ABI. The kit's defra.h and libdefra_ffi.so must
// match: NodeInitOptions is passed by value, including all unused P2P fields.
mod defra {
    use serde::de::DeserializeOwned;
    use std::ffi::{CStr, c_char, c_int};
    use std::ptr::null;
    use std::sync::Once;

    #[repr(C)]
    #[derive(Default)]
    struct NodeInitOptions {
        db_path: *const c_char,
        in_memory: c_int,
        datastore_backend: *const c_char,
        enable_signing: c_int,
        signing_key_type: *const c_char,
        signing_private_key: *const u8,
        signing_private_key_len: usize,
        sourcehub_grpc_address: *const c_char,
        sourcehub_comet_rpc_address: *const c_char,
        sourcehub_chain_id: *const c_char,
        sourcehub_signer_key: *const u8,
        sourcehub_signer_key_len: usize,
        p2p_transport: *const c_char,
        iroh_relay_url: *const c_char,
        iroh_relay_mode: *const c_char,
        iroh_relay_urls_json: *const c_char,
        iroh_bind_addr: *const c_char,
        iroh_bind_port: u16,
        iroh_discovery: c_int,
        iroh_discovery_origin_domain: *const c_char,
        iroh_pkarr_relay_url: *const c_char,
        iroh_key_path: *const c_char,
        max_concurrent_dag_fetches: usize,
        max_concurrent_push_tasks: usize,
        max_doc_sync_request_doc_ids: usize,
        rate_limit_burst: u32,
        rate_limit_rate: f64,
    }

    #[repr(transparent)]
    struct Text(*mut c_char);

    #[repr(C)]
    struct NewNodeResult {
        status: c_int,
        error: Text,
        node_ptr: usize,
    }

    // FfiResult and NewTxnResult have identical layouts and string ownership.
    #[repr(C)]
    struct Reply {
        status: c_int,
        error: Text,
        value: Text,
    }

    unsafe extern "C" {
        fn defra_init();
        fn defra_free_string(ptr: *mut c_char);
        fn new_node(options: NodeInitOptions) -> NewNodeResult;
        fn node_close(node: usize) -> Reply;
        fn get_collections(node: usize, identity: *const c_char) -> Reply;
        fn add_schema(node: usize, identity: *const c_char, schema: *const c_char) -> Reply;
        fn begin_txn(node: usize, readonly: i32) -> Reply;
        fn commit_txn(node: usize, id: *const c_char) -> Reply;
        fn rollback_txn(node: usize, id: *const c_char) -> Reply;
        fn exec_request_in_txn(
            node: usize,
            id: *const c_char,
            identity: *const c_char,
            query: *const c_char,
            operation: *const c_char,
            variables: *const c_char,
            batch: *const c_char,
        ) -> Reply;
    }

    impl Drop for Text {
        fn drop(&mut self) {
            if !self.0.is_null() {
                // Only constructed from owned return fields, never borrowed arguments.
                unsafe { defra_free_string(self.0) };
            }
        }
    }

    impl Text {
        fn get(&self) -> Result<&CStr, String> {
            if self.0.is_null() {
                return Err("missing DefraDB result".into());
            }
            // The ABI guarantees NUL termination and validity until defra_free_string.
            Ok(unsafe { CStr::from_ptr(self.0) })
        }

        fn check(&self, status: c_int) -> Result<(), String> {
            if status == 0 {
                return Ok(());
            }
            Err(format!("DefraDB: {}", self.get()?.to_string_lossy()))
        }
    }

    impl Reply {
        fn check(&self) -> Result<(), String> {
            self.error.check(self.status)
        }

        fn json<T: DeserializeOwned>(self) -> Result<T, String> {
            self.check()?;
            serde_json::from_slice(self.value.get()?.to_bytes())
                .map_err(|e| format!("invalid DefraDB response: {e}"))
        }
    }

    pub(super) struct Node(usize);

    impl Node {
        pub(super) fn open(path: &CStr) -> Result<Self, String> {
            static INIT: Once = Once::new();
            INIT.call_once(|| unsafe { defra_init() });
            let options = NodeInitOptions {
                db_path: path.as_ptr(),
                ..Default::default()
            };
            // new_node consumes the options synchronously and does not start P2P.
            let reply = unsafe { new_node(options) };
            reply.error.check(reply.status)?;
            Ok(Self(reply.node_ptr))
        }

        pub(super) fn collections<T: DeserializeOwned>(&self) -> Result<T, String> {
            unsafe { get_collections(self.0, c"".as_ptr()) }.json()
        }

        pub(super) fn add_schema(&self, schema: &CStr) -> Result<(), String> {
            unsafe { add_schema(self.0, null(), schema.as_ptr()) }.check()
        }

        pub(super) fn begin(&self, readonly: bool) -> Result<Transaction<'_>, String> {
            let reply = unsafe { begin_txn(self.0, readonly.into()) };
            reply.check()?;
            reply.value.get()?;
            Ok(Transaction {
                node: self,
                id: reply.value,
                finished: false,
            })
        }
    }

    impl Drop for Node {
        fn drop(&mut self) {
            unsafe { node_close(self.0) };
        }
    }

    // The borrow keeps the node alive; the owned ID stays valid through the last call.
    pub(super) struct Transaction<'a> {
        node: &'a Node,
        id: Text,
        finished: bool,
    }

    impl Transaction<'_> {
        pub(super) fn request<T: DeserializeOwned>(
            &self,
            query: &CStr,
            variables: Option<&CStr>,
        ) -> Result<T, String> {
            unsafe {
                exec_request_in_txn(
                    self.node.0,
                    self.id.0,
                    null(),
                    query.as_ptr(),
                    null(),
                    variables.map_or(null(), CStr::as_ptr),
                    null(),
                )
            }
            .json()
        }

        pub(super) fn commit(mut self) -> Result<(), String> {
            // Both terminal operations invalidate the transaction even on error.
            self.finished = true;
            unsafe { commit_txn(self.node.0, self.id.0) }.check()
        }

        pub(super) fn rollback(mut self) -> Result<(), String> {
            self.finished = true;
            unsafe { rollback_txn(self.node.0, self.id.0) }.check()
        }
    }

    impl Drop for Transaction<'_> {
        fn drop(&mut self) {
            if !self.finished {
                unsafe { rollback_txn(self.node.0, self.id.0) };
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;
    use std::sync::atomic::{AtomicUsize, Ordering};

    struct Store(PathBuf);

    impl Store {
        fn new() -> Self {
            static NEXT: AtomicUsize = AtomicUsize::new(0);
            let path = std::env::temp_dir().join(format!(
                "gentrix-catalog-{}-{}",
                std::process::id(),
                NEXT.fetch_add(1, Ordering::Relaxed)
            ));
            DirBuilder::new().mode(0o700).create(&path).unwrap();
            Self(path)
        }

        fn open(&self) -> Catalog {
            Catalog::open(&self.0.join("目録")).unwrap()
        }
    }

    impl Drop for Store {
        fn drop(&mut self) {
            std::fs::remove_dir_all(&self.0).unwrap();
        }
    }

    #[test]
    fn reopen_preserves_opaque_payload_and_rejects_stale_writer() {
        let store = Store::new();
        let mut catalog = store.open();
        assert_eq!(catalog.load().unwrap(), None);
        let payload = "λ 界 e\u{301} 𐐀\0\r\n\"}) { _docID } } \\";
        assert_eq!(catalog.save(0, payload).unwrap(), 1);
        drop(catalog);

        let mut catalog = store.open();
        assert!(catalog.save(0, "obsolete").is_err());
        assert_eq!(catalog.load().unwrap(), Some((1, payload.into())));
        let full = "𐐀".repeat(128 * 1024 / 4);
        assert_eq!(catalog.save(1, &full).unwrap(), 2);
        drop(catalog);
        assert_eq!(store.open().load().unwrap(), Some((2, full)));
    }

    #[test]
    fn ambiguous_catalog_cannot_be_loaded_or_overwritten() {
        let store = Store::new();
        let mut catalog = store.open();
        catalog.save(0, "one").unwrap();
        let tx = catalog.0.begin(false).unwrap();
        tx.head(
            c"mutation {
                add_Workspace(input: {revision: 1, payload: \"two\"}) { _docID revision }
            }",
            None,
        )
        .unwrap();
        tx.commit().unwrap();
        drop(catalog);

        let mut catalog = store.open();
        assert!(catalog.load().is_err());
        assert!(catalog.save(1, "replace either").is_err());
    }

    #[test]
    fn error_after_staging_rolls_back_the_whole_transaction() {
        let store = Store::new();
        let mut catalog = store.open();
        catalog.save(0, "committed").unwrap();
        {
            let tx = catalog.0.begin(false).unwrap();
            assert_eq!(tx.replace(1, "uncommitted").unwrap(), 2);
            assert!(tx.head(c"{ Workspace { unknownField } }", None).is_err());
        }
        assert_eq!(catalog.load().unwrap(), Some((1, "committed".into())));
        assert_eq!(catalog.save(1, "").unwrap(), 2);
        drop(catalog);
        assert_eq!(store.open().load().unwrap(), Some((2, "".into())));
    }
}
