//! Only this client talks to the user's desktop Secret Service. No key on
//! argv, in the environment, on the Gentrix socket or in a device record.
use super::*;
use base64::{Engine, engine::general_purpose::STANDARD};
use chacha20poly1305::{AeadInOut, KeyInit, XChaCha20Poly1305};
use serde::{Deserialize, Serialize};
use std::{
    fs::File,
    process::{Command, Stdio},
};
use zeroize::Zeroizing;

#[derive(Clone, Copy)]
pub(super) enum Purpose {
    Output,
    Programs,
}

impl Purpose {
    fn domain(self) -> &'static str {
        match self {
            Self::Output => "gentrix.output.v1",
            Self::Programs => "gentrix.programs.v1",
        }
    }

    fn label(self) -> &'static str {
        match self {
            Self::Output => "--label=Gentrix · saved terminal text",
            Self::Programs => "--label=Gentrix · saved programs",
        }
    }
}

#[derive(Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub(super) struct Envelope {
    vault: OperationId,
    nonce: [u8; 24],
    ciphertext: String,
}

pub(super) struct Protection {
    pub id: OperationId,
    purpose: Purpose,
    cipher: XChaCha20Poly1305,
}

fn service(
    purpose: Purpose,
    id: OperationId,
    store: Option<&[u8]>,
) -> Result<Zeroizing<Vec<u8>>, Refusal> {
    let bus = env::var_os("DBUS_SESSION_BUS_ADDRESS")
        .filter(|s| !s.is_empty())
        .ok_or(Refusal::Offline)?;
    // libsecret's CLI reads a piped password to EOF and writes a lookup
    // without a newline on a pipe. Do not allow an inherited backend override.
    let mut cmd = Command::new("/usr/bin/timeout");
    cmd.env_clear()
        .env("DBUS_SESSION_BUS_ADDRESS", bus)
        .env("LANG", "C.UTF-8")
        .args(["--kill-after=1", "5", "/usr/bin/secret-tool"])
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    if let Some(dir) = env::var_os("XDG_RUNTIME_DIR") {
        cmd.env("XDG_RUNTIME_DIR", dir);
    }
    if store.is_some() {
        cmd.args(["store", purpose.label()]).stdin(Stdio::piped());
    } else {
        cmd.arg("lookup").stdin(Stdio::null());
    }
    let mut job = cmd
        .args([purpose.domain(), &id.to_string()])
        .spawn()
        .map_err(|_| Refusal::Unsupported)?;
    let written = match store {
        Some(bytes) => job.stdin.take().unwrap().write_all(bytes),
        None => Ok(()),
    };
    let mut result = Zeroizing::new(Vec::with_capacity(45));
    let read = job.stdout.take().unwrap().take(45).read_to_end(&mut result);
    let status = job.wait().map_err(|_| Refusal::Offline)?;
    if matches!(status.code(), Some(126 | 127)) {
        return Err(Refusal::Unsupported);
    }
    if !status.success()
        || written.is_err()
        || read.is_err()
        || result.len() != if store.is_some() { 0 } else { 44 }
    {
        return Err(Refusal::Denied);
    }
    Ok(result)
}

fn random<const N: usize>(out: &mut [u8; N]) -> Result<(), Refusal> {
    File::open("/dev/urandom")
        .and_then(|mut f| f.read_exact(out))
        .map_err(|_| Refusal::Offline)
}

impl Protection {
    pub fn create(purpose: Purpose) -> Result<Self, Refusal> {
        // Never store under a lookup that failed. Only a proven empty area
        // gets a fresh, random key reference, after an approved save.
        let id = Client::operation_id().map_err(|_| Refusal::Offline)?;
        let mut key = Zeroizing::new([0u8; 32]);
        random(&mut key)?;
        let encoded = Zeroizing::new(STANDARD.encode(key.as_slice()));
        service(purpose, id, Some(encoded.as_bytes()))?;
        if service(purpose, id, None)?.as_slice() != encoded.as_bytes() {
            return Err(Refusal::Denied);
        }
        Ok(Self {
            id,
            purpose,
            cipher: XChaCha20Poly1305::new((&*key).into()),
        })
    }

    pub fn unlock(header: &Envelope) -> Result<Self, Refusal> {
        let protection = Self::lookup(Purpose::Output, header)?;
        if protection.open::<OperationId>("vault", header)? != protection.id {
            return Err(Refusal::StorageBlocked);
        }
        Ok(protection)
    }

    pub fn programs<T: serde::de::DeserializeOwned>(
        record: &Envelope,
    ) -> Result<(Self, T), Refusal> {
        let protection = Self::lookup(Purpose::Programs, record)?;
        let entries = protection.open("presets", record)?;
        Ok((protection, entries))
    }

    fn lookup(purpose: Purpose, header: &Envelope) -> Result<Self, Refusal> {
        let id = header.vault;
        let encoded = service(purpose, id, None)?;
        let mut key = Zeroizing::new([0u8; 32]);
        if STANDARD.decode_slice(&*encoded, &mut *key) != Ok(key.len()) {
            return Err(Refusal::Denied);
        }
        let protection = Self {
            id,
            purpose,
            cipher: XChaCha20Poly1305::new((&*key).into()),
        };
        Ok(protection)
    }

    fn context(&self, slot: &str) -> String {
        format!("{}:{}:{slot}", self.purpose.domain(), self.id)
    }

    pub fn seal(&self, slot: &str, value: &impl Serialize) -> Result<Envelope, Refusal> {
        let mut nonce = [0; 24];
        random(&mut nonce)?;
        let mut bytes = Zeroizing::new(serde_json::to_vec(value).map_err(|_| Refusal::Invalid)?);
        self.cipher
            .encrypt_in_place((&nonce).into(), self.context(slot).as_bytes(), &mut *bytes)
            .map_err(|_| Refusal::StorageBlocked)?;
        Ok(Envelope {
            vault: self.id,
            nonce,
            ciphertext: STANDARD.encode(&*bytes),
        })
    }

    pub fn open<T: serde::de::DeserializeOwned>(
        &self,
        slot: &str,
        data: &Envelope,
    ) -> Result<T, Refusal> {
        if data.vault != self.id {
            return Err(Refusal::StorageBlocked);
        }
        let mut bytes = Zeroizing::new(
            STANDARD
                .decode(&data.ciphertext)
                .map_err(|_| Refusal::StorageBlocked)?,
        );
        self.cipher
            .decrypt_in_place(
                (&data.nonce).into(),
                self.context(slot).as_bytes(),
                &mut *bytes,
            )
            .map_err(|_| Refusal::StorageBlocked)?;
        serde_json::from_slice(&bytes).map_err(|_| Refusal::StorageBlocked)
    }
}
