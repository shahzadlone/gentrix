//! The only DefraDB.rs ABI boundary. No P2P, callbacks or borrowed result storage.

use libloading::Library;
use serde::{Deserialize, de::DeserializeOwned, de::IgnoredAny};
use sha2::{Digest, Sha256};
use std::ffi::{CStr, c_char, c_int};
use std::fs::File;
use std::io::{self, Error, ErrorKind, Read};
use std::os::fd::AsRawFd;
use std::os::unix::fs::OpenOptionsExt;
use std::ptr::null;
use std::sync::LazyLock;

// NodeInitOptions is passed by value, including unused fields. Layout from the
// Linux amd64 v0.20.0 lean defra.h pinned in tools/bootstrap-defra.sh.
#[repr(C)]
#[derive(Default)]
struct Options {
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

#[repr(C)]
struct Opened {
    status: c_int,
    error: *mut c_char,
    node: usize,
}

// FfiResult and NewTxnResult have the same layout and ownership rules.
#[repr(C)]
struct Reply {
    status: c_int,
    error: *mut c_char,
    value: *mut c_char,
}

const _: () = {
    assert!(size_of::<Options>() == 208);
    assert!(size_of::<Opened>() == 24);
    assert!(size_of::<Reply>() == 24);
};

type Input = *const c_char;
type Finish = unsafe extern "C" fn(usize, Input) -> Reply;
struct Api {
    _library: Library,
    free: unsafe extern "C" fn(*mut c_char),
    open: unsafe extern "C" fn(Options) -> Opened,
    close: unsafe extern "C" fn(usize) -> Reply,
    schema: unsafe extern "C" fn(usize, Input, Input) -> Reply,
    begin: unsafe extern "C" fn(usize, i32) -> Reply,
    commit: Finish,
    rollback: Finish,
    request: unsafe extern "C" fn(usize, Input, Input, Input, Input, Input, Input) -> Reply,
}

/// Verify and load the pinned kit without opening or creating private storage.
/// A failed load is final for this process, just like a successful one.
pub fn prepare_runtime() -> io::Result<()> {
    Api::get().map(|_| ())
}

impl Api {
    fn get() -> io::Result<&'static Self> {
        static API: LazyLock<io::Result<Api>> = LazyLock::new(Api::load);
        API.as_ref()
            .map_err(|e| Error::new(e.kind(), e.to_string()))
    }

    fn load() -> io::Result<Self> {
        // Both target/{debug,release} and the installed bin directory sit
        // beside native/. Cargo test harnesses can be several levels deeper.
        let exe = std::env::current_exe()?;
        let bin = exe.parent().ok_or(ErrorKind::InvalidInput)?;
        let root = if exe.file_name().is_some_and(|s| s == "gentrix-node") {
            bin.parent()
        } else {
            bin.ancestors().find(|dir| dir.ends_with("target"))
        }
        .ok_or(ErrorKind::InvalidInput)?;
        let kit = root.join("native/defra/libdefra_ffi.so");
        const SHA256: &str = "64ee011709b74e688352456a0ebf6f2ac28b0f6b110ca9e101fb7393ea1cd934";
        const KIT_BYTES: u64 = 38_275_104;
        let mut file = File::options()
            .read(true)
            .custom_flags(libc::O_NONBLOCK)
            .open(kit)
            .map_err(|e| {
                Error::new(
                    e.kind(),
                    "DefraDB unavailable; run tools/bootstrap-defra.sh",
                )
            })?;
        // Don't spend the rescue deadline hashing an unrelated file. Cap the
        // read too: a growing file must not keep a blocked node doing I/O.
        let meta = file.metadata()?;
        if !meta.is_file() || meta.len() != KIT_BYTES {
            return Err(Error::new(
                ErrorKind::InvalidData,
                "Unexpected DefraDB kit size or type",
            ));
        }
        let mut hash = Sha256::new();
        let bytes = io::copy(&mut file.by_ref().take(KIT_BYTES + 1), &mut hash)?;
        if bytes != KIT_BYTES || format!("{:x}", hash.finalize()) != SHA256 {
            return Err(Error::new(
                ErrorKind::InvalidData,
                "DefraDB v0.20.0 lean kit mismatch",
            ));
        }
        // Load exactly the verified inode, not a library found on a search path.
        // The matching header fixes these signatures. Keep code and the native
        // runtime loaded for process lifetime, including during node destruction.
        unsafe {
            let library = Library::new(format!("/proc/self/fd/{}", file.as_raw_fd()))
                .map_err(Error::other)?;
            let init: unsafe extern "C" fn() = *library.get(b"defra_init").map_err(Error::other)?;
            let api = Self {
                free: *library.get(b"defra_free_string").map_err(Error::other)?,
                open: *library.get(b"new_node").map_err(Error::other)?,
                close: *library.get(b"node_close").map_err(Error::other)?,
                schema: *library.get(b"add_schema").map_err(Error::other)?,
                begin: *library.get(b"begin_txn").map_err(Error::other)?,
                commit: *library.get(b"commit_txn").map_err(Error::other)?,
                rollback: *library.get(b"rollback_txn").map_err(Error::other)?,
                request: *library.get(b"exec_request_in_txn").map_err(Error::other)?,
                _library: library,
            };
            init();
            Ok(api)
        }
    }

    fn check(&self, status: c_int, error: *mut c_char, action: &'static str) -> io::Result<()> {
        // Native diagnostics can include query values. Never propagate them.
        if !error.is_null() {
            unsafe { (self.free)(error) };
        }
        if status != 0 {
            return Err(Error::other(action));
        }
        Ok(())
    }

    fn take(&'static self, reply: Reply, action: &'static str) -> io::Result<Text> {
        let value = Text {
            api: self,
            ptr: reply.value,
        };
        self.check(reply.status, reply.error, action)?;
        Ok(value)
    }
}

struct Text {
    api: &'static Api,
    ptr: *mut c_char,
}

impl Text {
    fn get(&self) -> io::Result<&CStr> {
        if self.ptr.is_null() {
            return Err(Error::new(
                ErrorKind::InvalidData,
                "missing DefraDB response",
            ));
        }
        // Result strings are NUL-terminated and owned until defra_free_string.
        Ok(unsafe { CStr::from_ptr(self.ptr) })
    }
}

impl Drop for Text {
    fn drop(&mut self) {
        if !self.ptr.is_null() {
            unsafe { (self.api.free)(self.ptr) };
        }
    }
}

pub(super) struct Node {
    api: &'static Api,
    handle: usize,
    uncertain: bool,
}

impl Node {
    pub(super) fn open(path: &CStr) -> io::Result<Self> {
        let api = Api::get()?;
        let options = Options {
            db_path: path.as_ptr(),
            datastore_backend: c"regolith".as_ptr(),
            ..Default::default()
        };
        // new_node reads the options synchronously; unlike new_node_with_p2p
        // it opens only local storage. v0.20.0 uses Regolith Immediate durability.
        let opened = unsafe { (api.open)(options) };
        api.check(
            opened.status,
            opened.error,
            "DefraDB persistent open failed",
        )?;
        if opened.node == 0 {
            return Err(Error::new(ErrorKind::InvalidData, "invalid DefraDB handle"));
        }
        Ok(Self {
            api,
            handle: opened.node,
            uncertain: false,
        })
    }

    pub(super) fn schema(&mut self, schema: &CStr) -> io::Result<()> {
        let reply = unsafe { (self.api.schema)(self.handle, null(), schema.as_ptr()) };
        self.api.take(reply, "DefraDB schema creation failed")?;
        Ok(())
    }

    pub(super) fn begin(&mut self, read_only: bool) -> io::Result<Transaction<'_>> {
        if self.uncertain {
            return Err(Error::other(
                "DefraDB transaction outcome unknown; reopen catalog",
            ));
        }
        let reply = unsafe { (self.api.begin)(self.handle, read_only.into()) };
        let id = self.api.take(reply, "DefraDB begin failed")?;
        id.get()?;
        Ok(Transaction {
            node: self,
            id,
            finished: false,
        })
    }
}

impl Drop for Node {
    fn drop(&mut self) {
        let reply = unsafe { (self.api.close)(self.handle) };
        let _ = self.api.take(reply, "DefraDB close failed");
    }
}

pub(super) struct Transaction<'a> {
    node: &'a mut Node,
    id: Text,
    finished: bool,
}

impl Transaction<'_> {
    pub(super) fn request<T: DeserializeOwned>(
        &self,
        query: &CStr,
        vars: Option<&CStr>,
    ) -> io::Result<T> {
        #[derive(Deserialize)]
        struct Response<T> {
            data: Option<T>,
            errors: Option<Vec<IgnoredAny>>,
        }
        let api = self.node.api;
        // The borrowed node, transaction ID and argument strings outlive the
        // synchronous call. No identity, operation selector or batch is supplied.
        let reply = unsafe {
            (api.request)(
                self.node.handle,
                self.id.ptr,
                null(),
                query.as_ptr(),
                null(),
                vars.map_or(null(), CStr::as_ptr),
                null(),
            )
        };
        let response = api.take(reply, "DefraDB request failed")?;
        let raw = response.get()?.to_bytes();
        if raw.len() > 72 << 20 {
            return Err(Error::new(
                ErrorKind::InvalidData,
                "oversized DefraDB response",
            ));
        }
        let response: Response<T> = serde_json::from_slice(raw)
            .map_err(|_| Error::new(ErrorKind::InvalidData, "invalid DefraDB response"))?;
        if response.errors.is_some_and(|errors| !errors.is_empty()) {
            return Err(Error::other("DefraDB rejected request"));
        }
        response
            .data
            .ok_or_else(|| Error::new(ErrorKind::InvalidData, "missing DefraDB data"))
    }

    fn finish(&mut self, function: Finish, action: &'static str) -> io::Result<()> {
        // Either finalizer invalidates the ID even on failure. Do not admit
        // another operation with an uncertain commit or failed rollback.
        self.finished = true;
        let reply = unsafe { function(self.node.handle, self.id.ptr) };
        let result = self.node.api.take(reply, action).map(drop);
        self.node.uncertain = result.is_err();
        result
    }

    pub(super) fn commit(mut self) -> io::Result<()> {
        self.finish(
            self.node.api.commit,
            "DefraDB commit outcome unknown; reopen catalog",
        )
    }

    pub(super) fn rollback(mut self) -> io::Result<()> {
        self.finish(
            self.node.api.rollback,
            "DefraDB rollback failed; reopen catalog",
        )
    }
}

impl Drop for Transaction<'_> {
    fn drop(&mut self) {
        if !self.finished {
            let _ = self.finish(self.node.api.rollback, "DefraDB rollback failed");
        }
    }
}
