use super::{ConnectionId, Instance, Refusal};
use serde::{Deserialize, Serialize, de::DeserializeOwned};

pub const CONTROL_MAX: usize = 1 << 20;
pub const INPUT_MAX: usize = 16 << 10;
pub const VERSION: u16 = 1;

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Role {
    Client,
    Node,
}
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Limits {
    pub control: u32,
    pub input: u32,
    pub outstanding: u16,
}
impl Limits {
    // v1 deliberately starts with a single synchronous exchange per stream.
    pub const LOCAL: Self = Self {
        control: CONTROL_MAX as u32,
        input: INPUT_MAX as u32,
        outstanding: 1,
    };
}
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Hello {
    pub min: u16,
    pub max: u16,
    pub platform: String,
    pub role: Role,
    pub required: Vec<String>,
    pub optional: Vec<String>,
    pub limits: Limits,
}
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Welcome {
    pub version: u16,
    pub connection: ConnectionId,
    pub instance: Instance,
    pub capabilities: Vec<String>,
    pub limits: Limits,
}
#[derive(Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Greeting {
    Welcome(Welcome),
    Refused(Refusal),
}
impl Hello {
    pub fn negotiate(
        self,
        role: Role,
        allowed: &[&str],
        instance: Instance,
        connection: ConnectionId,
    ) -> Result<Welcome, Refusal> {
        if self.role != role {
            return Err(Refusal::Denied);
        }
        if !(self.min..=self.max).contains(&VERSION)
            || self.required.iter().any(|c| !allowed.contains(&c.as_str()))
        {
            return Err(Refusal::Unsupported);
        }
        if self.platform.is_empty()
            || self.limits.control < 1024
            || self.limits.input == 0
            || self.limits.outstanding == 0
        {
            return Err(Refusal::Invalid);
        }
        let mut capabilities = self.required;
        capabilities.extend(
            self.optional
                .into_iter()
                .filter(|c| allowed.contains(&c.as_str())),
        );
        capabilities.sort_unstable();
        capabilities.dedup();
        let limits = Limits {
            control: self.limits.control.min(Limits::LOCAL.control),
            input: self.limits.input.min(Limits::LOCAL.input),
            outstanding: 1,
        };
        Ok(Welcome {
            version: VERSION,
            connection,
            instance,
            capabilities,
            limits,
        })
    }
}

/// Validate a header before the transport reserves a payload buffer.
pub fn length(header: [u8; 4], limit: usize) -> Result<usize, Refusal> {
    let len = u32::from_be_bytes(header) as usize;
    if len == 0 || len > limit.min(CONTROL_MAX) {
        return Err(Refusal::Invalid);
    }
    Ok(len)
}

/// Decode directly into closed schema types. Decoding via Value would discard
/// duplicate field names before the schema could reject them.
pub fn decode<T: DeserializeOwned>(bytes: &[u8]) -> Result<T, Refusal> {
    if bytes.len() > CONTROL_MAX || bytes.iter().find(|c| !c.is_ascii_whitespace()) != Some(&b'{') {
        return Err(Refusal::Invalid);
    }
    let (mut depth, mut string, mut escape) = (0u8, false, false);
    for &b in bytes {
        if escape {
            escape = false;
            continue;
        }
        match b {
            b'\\' if string => escape = true,
            b'"' => string = !string,
            b'{' | b'[' if !string => {
                depth += 1;
                if depth > 32 {
                    return Err(Refusal::Invalid);
                }
            }
            b'}' | b']' if !string => depth = depth.checked_sub(1).ok_or(Refusal::Invalid)?,
            _ => (),
        }
    }
    serde_json::from_slice(bytes).map_err(|_| Refusal::Invalid)
}
