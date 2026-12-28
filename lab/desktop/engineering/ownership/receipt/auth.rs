//! The controller enrolls test public keys. Only the client holds each private key.
use libc::{c_char, c_int, c_void};
use std::ptr::{null, null_mut};

// OpenSSL 3+ one-shot Ed25519. The default provider is built into libcrypto.
#[link(name = "crypto")]
unsafe extern "C" {
    fn EVP_PKEY_new_raw_public_key_ex(
        ctx: *mut c_void, name: *const c_char, prop: *const c_char,
        bytes: *const u8, len: usize,
    ) -> *mut c_void;
    fn EVP_PKEY_free(key: *mut c_void);
    fn EVP_MD_CTX_new() -> *mut c_void;
    fn EVP_MD_CTX_free(ctx: *mut c_void);
    fn EVP_DigestVerifyInit(
        ctx: *mut c_void, pctx: *mut *mut c_void, md: *const c_void,
        engine: *mut c_void, key: *mut c_void,
    ) -> c_int;
    fn EVP_DigestVerify(
        ctx: *mut c_void, sig: *const u8, slen: usize, msg: *const u8, len: usize,
    ) -> c_int;
}

pub fn verify(public: &[u8; 32], message: &[u8], signature: &str) -> bool {
    let mut sig = [0u8; 64];
    if hex::decode_to_slice(signature, &mut sig).is_err() {
        return false;
    }
    // All slices and the key live until verification returns. OpenSSL accepts
    // null on both free paths; no context is shared between calls.
    unsafe {
        let key = EVP_PKEY_new_raw_public_key_ex(
            null_mut(), c"ED25519".as_ptr(), null(), public.as_ptr(), public.len(),
        );
        let ctx = EVP_MD_CTX_new();
        let ok = !key.is_null() && !ctx.is_null()
            && EVP_DigestVerifyInit(ctx, null_mut(), null(), null_mut(), key) == 1
            && EVP_DigestVerify(ctx, sig.as_ptr(), sig.len(), message.as_ptr(), message.len()) == 1;
        EVP_MD_CTX_free(ctx);
        EVP_PKEY_free(key);
        ok
    }
}
