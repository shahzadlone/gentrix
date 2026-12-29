//! Portable Session Map data only. Even a valid target is not a local approval.
use serde::de::{IntoDeserializer, MapAccess, Visitor, value::MapAccessDeserializer};
use serde::{Deserialize, Deserializer, Serialize};
use std::collections::{HashMap, HashSet};
use std::{fmt, io};

#[derive(Serialize, Deserialize, PartialEq, Eq, Debug)]
#[serde(deny_unknown_fields)]
pub(super) struct Tree {
    pub version: u8,
    #[serde(deserialize_with = "entries")]
    pub entries: Vec<Entry>,
}

#[derive(Serialize, Deserialize, PartialEq, Eq, Debug)]
#[serde(deny_unknown_fields)]
pub(super) struct Entry {
    pub id: String,
    pub name: String,
    #[serde(deserialize_with = "kind")]
    pub kind: Kind,
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    pub parent: Option<String>,
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    pub bay_id: Option<String>,
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    pub order: Option<u16>,
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    pub repo: Option<String>,
    #[serde(
        default,
        deserialize_with = "present",
        skip_serializing_if = "Option::is_none"
    )]
    pub recipe_sha256: Option<String>,
}

#[derive(Serialize, Deserialize, PartialEq, Eq, Debug)]
#[serde(rename_all = "lowercase")]
pub(super) enum Kind {
    Group,
    Bay,
    Container,
    Local,
}

// Optional means omitted, not null. Also exclude serde's positional struct
// representation and externally tagged enum objects from the JSON format.
fn present<'de, D: Deserializer<'de>, T: Deserialize<'de>>(d: D) -> Result<Option<T>, D::Error> {
    T::deserialize(d).map(Some)
}

fn kind<'de, D: Deserializer<'de>>(d: D) -> Result<Kind, D::Error> {
    struct Tag;
    impl Visitor<'_> for Tag {
        type Value = Kind;

        fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
            f.write_str("a Session Map kind string")
        }

        fn visit_str<E: serde::de::Error>(self, s: &str) -> Result<Kind, E> {
            Kind::deserialize(s.into_deserializer())
        }
    }
    d.deserialize_str(Tag)
}

fn entries<'de, D: Deserializer<'de>>(d: D) -> Result<Vec<Entry>, D::Error> {
    #[derive(Deserialize)]
    struct Row(#[serde(deserialize_with = "object")] Entry);

    fn object<'de, D: Deserializer<'de>>(d: D) -> Result<Entry, D::Error> {
        struct Fields;
        impl<'de> Visitor<'de> for Fields {
            type Value = Entry;

            fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
                f.write_str("a Session Map entry object")
            }

            fn visit_map<A: MapAccess<'de>>(self, map: A) -> Result<Entry, A::Error> {
                Entry::deserialize(MapAccessDeserializer::new(map))
            }
        }
        d.deserialize_map(Fields)
    }

    Ok(Vec::<Row>::deserialize(d)?
        .into_iter()
        .map(|r| r.0)
        .collect())
}

fn lower_hex(s: &str, len: usize) -> bool {
    s.len() == len && s.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
}

fn project(id: &str) -> bool {
    id.len() <= 64
        && id.as_bytes().first().is_some_and(u8::is_ascii_alphanumeric)
        && id
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.'))
}

// Check syntax, never reachability or public access. In particular, credentials,
// queries, fragments and IP literals do not belong in this shared field.
fn repository(url: &str) -> bool {
    let Some((authority, path)) = url.strip_prefix("https://").and_then(|s| s.split_once('/'))
    else {
        return false;
    };
    let host = match authority.split_once(':') {
        Some((host, port))
            if port.parse::<u16>().is_ok_and(|n| n > 0) && !port.starts_with('+') =>
        {
            host
        }
        Some(_) => return false,
        None => authority,
    };
    if host.len() > 253
        || !host
            .rsplit_once('.')
            .is_some_and(|(_, tld)| tld.bytes().any(|b| b.is_ascii_alphabetic()))
        || !host.split('.').all(|label| {
            (1..=63).contains(&label.len())
                && !label.starts_with('-')
                && !label.ends_with('-')
                && label
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b == b'-')
        })
        || path.trim_matches('/').is_empty()
    {
        return false;
    }
    let mut bytes = path.bytes();
    while let Some(b) = bytes.next() {
        if b == b'%' {
            if !bytes.next().is_some_and(|c| c.is_ascii_hexdigit())
                || !bytes.next().is_some_and(|c| c.is_ascii_hexdigit())
            {
                return false;
            }
        } else if !b.is_ascii_alphanumeric() && !b"-._~!$&'()*+,;=:@/".contains(&b) {
            return false;
        }
    }
    true
}

impl Entry {
    fn validate(&self) -> io::Result<()> {
        if !lower_hex(&self.id, 32) {
            return Err(io::Error::other("Invalid Session Map entry ID"));
        }
        if self.name.trim().is_empty()
            || self.name.chars().any(|c| {
                c.is_control() || matches!(c, '\u{2028}'..='\u{202e}' | '\u{2066}'..='\u{2069}')
            })
        {
            return Err(io::Error::other("Invalid Session Map label"));
        }
        match (&self.kind, self.bay_id.as_deref()) {
            (Kind::Bay, Some(id)) if project(id) => (),
            (Kind::Group | Kind::Local | Kind::Container, None) => (),
            _ => return Err(io::Error::other("Invalid or misplaced Bay project ID")),
        }
        match (&self.repo, &self.recipe_sha256) {
            (None, None) => Ok(()),
            (Some(url), Some(pin))
                if self.kind == Kind::Bay && repository(url) && lower_hex(pin, 64) =>
            {
                Ok(())
            }
            _ => Err(io::Error::other(
                "Invalid or misplaced Bay recipe reference",
            )),
        }
    }
}

impl Tree {
    pub fn validate(&self) -> io::Result<()> {
        if self.version != 1 {
            return Err(io::Error::other("Expected Session Map version 1"));
        }
        if self.entries.len() > 10_000 {
            return Err(io::Error::other("Session Map exceeds 10,000 entries"));
        }
        let mut by_id = HashMap::with_capacity(self.entries.len());
        let mut projects = HashSet::new();
        for entry in &self.entries {
            entry.validate()?;
            if by_id.insert(entry.id.as_str(), entry).is_some() {
                return Err(io::Error::other("Duplicate or conflicting Session Map ID"));
            }
            if let Some(id) = &entry.bay_id
                && !projects.insert(id)
            {
                return Err(io::Error::other("Duplicate Bay project target"));
            }
        }
        // Parents may occur later. A bounded walk also rejects cycles without
        // recursion; a leaf below the 64th group is not itself a group level.
        for entry in &self.entries {
            let mut groups = usize::from(entry.kind == Kind::Group);
            let mut parent = entry.parent.as_deref();
            while let Some(id) = parent {
                let Some(group) = by_id.get(id).filter(|e| e.kind == Kind::Group) else {
                    return Err(io::Error::other("Missing or non-group Session Map parent"));
                };
                groups += 1;
                if groups > 64 {
                    return Err(io::Error::other(
                        "Session Map cycle or more than 64 groups deep",
                    ));
                }
                parent = group.parent.as_deref();
            }
        }
        Ok(())
    }

    // Both trees have passed validation independently. Keep the source order
    // for review, including exact matches; only new rows go into the suffix.
    pub fn merge(&mut self, mut candidate: Self) -> io::Result<Vec<usize>> {
        let prior = self.entries.len();
        if prior == 0 {
            self.entries = candidate.entries;
            return Ok((0..self.entries.len()).collect());
        }
        let current: HashMap<_, _> = self
            .entries
            .iter()
            .enumerate()
            .map(|(i, e)| (e.id.as_str(), i))
            .collect();
        let mut indices = Vec::with_capacity(candidate.entries.len());
        let mut next = prior;
        candidate.entries.retain(|entry| {
            if let Some(&i) = current.get(entry.id.as_str())
                && self.entries[i] == *entry
            {
                indices.push(i);
                return false;
            }
            // A conflicting row is still a duplicate ID in the combined tree.
            indices.push(next);
            next += 1;
            true
        });
        if !candidate.entries.is_empty() {
            self.entries.extend(candidate.entries);
            if let Err(err) = self.validate() {
                self.entries.truncate(prior);
                return Err(err);
            }
        }
        Ok(indices)
    }
}
