use serde::de::{self, Deserialize, Deserializer, MapAccess, SeqAccess, Visitor};
use std::collections::HashSet;
use std::fmt;
use std::io::{self, Error, ErrorKind};

pub(super) fn validate(text: &str) -> io::Result<()> {
    validate_object(text, super::MAX_PAYLOAD)
}

pub(super) fn validate_object(text: &str, max: usize) -> io::Result<()> {
    if text.len() > max || gentrix_protocol::decode::<Payload>(text.as_bytes()).is_err() {
        return Err(Error::new(ErrorKind::InvalidInput, "invalid catalog JSON"));
    }
    Ok(())
}

// Validate without changing the bytes used for exact retry comparisons. Reject
// duplicate fields even in nested objects; Value would silently keep the last.
struct Payload;

impl<'de> Deserialize<'de> for Payload {
    fn deserialize<D: Deserializer<'de>>(de: D) -> Result<Self, D::Error> {
        de.deserialize_any(Self)
    }
}

impl<'de> Visitor<'de> for Payload {
    type Value = Self;

    fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("redacted catalog JSON")
    }

    fn visit_map<M: MapAccess<'de>>(self, mut map: M) -> Result<Self, M::Error> {
        let mut keys = HashSet::new();
        while let Some(key) = map.next_key::<String>()? {
            // The node owns the closed persistence schema. Also refuse common
            // launch/credential fields here if a request reaches us by mistake.
            const PRIVATE: &[&str] = &[
                "args",
                "argv",
                "program",
                "command",
                "commands",
                "commandline",
                "command_line",
                "cmd",
                "cwd",
                "env",
                "environment",
                "text",
                "input",
                "output",
                "history",
                "scrollback",
                "terminal_text",
                "terminaltext",
                "stdin",
                "stdout",
                "stderr",
                "paste",
                "draft",
                "clipboard",
                "secret",
                "token",
                "accesstoken",
                "access_token",
                "password",
            ];
            if PRIVATE.iter().any(|field| key.eq_ignore_ascii_case(field)) || !keys.insert(key) {
                return Err(de::Error::custom("forbidden or duplicate field"));
            }
            map.next_value::<Self>()?;
        }
        Ok(Self)
    }

    fn visit_seq<S: SeqAccess<'de>>(self, mut seq: S) -> Result<Self, S::Error> {
        while seq.next_element::<Self>()?.is_some() {}
        Ok(Self)
    }

    fn visit_bool<E>(self, _: bool) -> Result<Self, E> {
        Ok(Self)
    }
    fn visit_i64<E>(self, _: i64) -> Result<Self, E> {
        Ok(Self)
    }
    fn visit_u64<E>(self, _: u64) -> Result<Self, E> {
        Ok(Self)
    }
    fn visit_f64<E>(self, _: f64) -> Result<Self, E> {
        Ok(Self)
    }
    fn visit_str<E>(self, _: &str) -> Result<Self, E> {
        Ok(Self)
    }
    fn visit_unit<E>(self) -> Result<Self, E> {
        Ok(Self)
    }
}
