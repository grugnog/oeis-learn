//! Logical read sources for the active publication. These are fixed SELECTs,
//! never SQL taken from a checkpoint. Ordinary SQLite can still copy, inspect
//! and repack the physical schema without any of the reader functions.
use super::codec;
use rusqlite::{functions::FunctionFlags, Connection, Error, Result};
use serde::Deserialize;
use serde_json::{value::RawValue, Value};
use sha2::{Digest, Sha256};
use std::cell::{Cell, RefCell};
use std::collections::{HashMap, HashSet};
use std::sync::{Arc, Mutex};

pub(super) const LIMIT: usize = 8 << 20;
pub(super) const INVALID: &str = "invalid active publication reference";

// Leave predicates and identity joins on the original tables. Resolve only
// the columns a consumer actually selects. Missing references must fail a
// read, never silently remove the row from a seal or a training projection.
const BINDINGS: &str = "(SELECT e.rowid AS rowid,e.id,e.revision,e.policy,e.rules,
        oeis_binding(e.binding,w.digest,w.payload) AS binding,
        e.target,e.structure,e.assignment FROM fitted_evaluations e
        LEFT JOIN evidence_objects w ON w.id=json_extract(e.binding,'$.executable.wasm')
            AND w.kind='wasm')";
const OFFERS: &str = "(SELECT p.rowid AS rowid,p.id,p.evaluation,
        oeis_offer(p.data,p.id,oeis_binding(b.binding,w.digest,w.payload),o.digest,o.payload) AS data
        FROM fitted_proposals p LEFT JOIN fitted_evaluations b ON b.id=p.evaluation
        LEFT JOIN evidence_objects w ON w.id=json_extract(b.binding,'$.executable.wasm') AND w.kind='wasm'
        LEFT JOIN evidence_objects o ON o.id=json_extract(p.data,'$.body') AND o.kind='offer')";
const VERDICTS: &str = "(SELECT v.rowid AS rowid,v.id,v.evaluation,v.entry,v.proposal,
        CASE WHEN json_type(v.result,'$.coverage')='integer'
             THEN oeis_result(v.result,o.digest,o.payload) ELSE v.result END AS result,
        v.digest FROM recipient_verdicts v
        LEFT JOIN evidence_objects o ON o.id=json_extract(v.result,'$.coverage') AND o.kind='proof')";

pub(crate) type Tables = (&'static str, &'static str, &'static str);

pub(super) fn enabled(db: &Connection) -> Result<bool> {
    if !db.table_exists(Some("main"), "active_publication")? {
        return Ok(false);
    }
    let version: i64 = db
        .prepare_cached("SELECT version FROM main.active_publication WHERE singleton=1")?
        .query_row([], |r| r.get(0))?;
    if !matches!(version, 1 | 2)
        || (version == 2) != db.table_exists(Some("main"), "proposal_keys")?
    {
        return Err(invalid());
    }
    Ok(true)
}

pub(crate) fn tables(db: &Connection) -> Result<Tables> {
    if enabled(db)? {
        Ok((BINDINGS, OFFERS, VERDICTS))
    } else {
        Ok((
            "fitted_evaluations",
            "fitted_proposals",
            "recipient_verdicts",
        ))
    }
}

fn invalid() -> Error {
    Error::UserFunctionError(INVALID.into())
}

pub(super) fn unpack(digest: &[u8], packed: &[u8]) -> Result<Vec<u8>> {
    if packed.len() > LIMIT + 1 || Sha256::digest(packed)[..] != *digest {
        return Err(invalid());
    }
    match packed.split_first() {
        Some((b'r', data)) => Ok(data.to_vec()),
        Some((b'z', data)) => codec::decompress(data, LIMIT).map_err(|_| invalid()),
        _ => Err(invalid()),
    }
}

fn parse<'a, T: Deserialize<'a>>(data: &'a str) -> Result<T> {
    serde_json::from_str(data).map_err(|_| invalid())
}

// Splice only a borrowed token from this very document. A JSON parse and
// re-encode of the whole document would change escapes or decimal spelling.
fn replace(raw: &str, token: &RawValue, value: &str) -> Result<String> {
    let token = token.get();
    let start = token.as_ptr() as usize - raw.as_ptr() as usize;
    let len = raw.len() - token.len() + value.len();
    if len > LIMIT {
        return Err(invalid());
    }
    let mut out = String::with_capacity(len);
    out.push_str(&raw[..start]);
    out.push_str(value);
    out.push_str(&raw[start + token.len()..]);
    Ok(out)
}

#[derive(Deserialize)]
struct Binding<'a> {
    #[serde(borrow)]
    executable: Module<'a>,
}

#[derive(Deserialize)]
struct Module<'a> {
    #[serde(borrow)]
    wasm: &'a RawValue,
}

#[derive(Deserialize)]
struct Covered<'a> {
    #[serde(borrow)]
    coverage: &'a RawValue,
}

fn coverage(raw: &str) -> Result<&RawValue> {
    Ok(parse::<Covered>(raw)?.coverage)
}

pub(super) fn project_result(db: &Connection, result: &str, proof: i64) -> Result<String> {
    let raw = db
        .prepare_cached("SELECT digest,payload FROM evidence_objects WHERE id=? AND kind='proof'")?
        .query_row([proof], |r| {
            unpack(r.get_ref(0)?.as_blob()?, r.get_ref(1)?.as_blob()?)
        })?;
    let token = coverage(result)?;
    if token.get() != coverage(std::str::from_utf8(&raw).map_err(|_| invalid())?)?.get() {
        return Err(invalid());
    }
    replace(result, token, &proof.to_string())
}

// Skip the programs inside the rewrite when checking the SQL selectors.
#[derive(Deserialize)]
struct Offer {
    id: String,
    solver: String,
    #[serde(default)]
    rng_ref: Value,
    rewrite: Rewrite,
}

#[derive(Deserialize)]
struct Rewrite {
    version: String,
    #[serde(default)]
    trace: Value,
    original: Option<serde::de::IgnoredAny>,
}

// Raw control bytes cannot occur in canonical JSON. An inserted token is
// never interpreted again, even if a digest occurs inside another field.
pub(super) fn offer(data: &str, id: &str, binding: &str, body: &[u8]) -> Result<String> {
    expand_offer(data, id, binding, body, None)
}

// Each part grows on demand. At the old 1,835,008-receipt boundary
// the next allocation doubles one 2 MiB table, not the entire set.
// Saturation in one part never suppresses verification or blocks another.
const PARTS: usize = 32;
const PART_LIMIT: usize = 7 * (1 << 14); // 7/8 load for 2^17 buckets

#[derive(Default)]
pub(super) struct OfferChecks {
    verified: [HashSet<[u8; 32]>; PARTS],
    counts: Option<[u64; 2]>,
}

impl OfferChecks {
    pub fn capacity(&self) -> (usize, usize) {
        (
            self.verified.iter().map(HashSet::len).sum(),
            PART_LIMIT * PARTS,
        )
    }

    fn contains(&self, key: &[u8; 32]) -> bool {
        self.verified[key[0] as usize % PARTS].contains(key)
    }

    fn remember(&mut self, key: [u8; 32]) {
        let part = &mut self.verified[key[0] as usize % PARTS];
        if part.len() < PART_LIMIT {
            part.insert(key);
        }
    }

    pub fn begin(&mut self) {
        self.counts = Some([0; 2]);
    }

    pub fn finish(&mut self) -> [u64; 2] {
        self.counts.take().unwrap()
    }

    fn lookup(&mut self, data: &str, id: &str, text: &str) -> Option<[u8; 32]> {
        let mut hash = Sha256::new();
        for value in [data, id, text] {
            hash.update((value.len() as u64).to_le_bytes());
            hash.update(value.as_bytes());
        }
        let key = hash.finalize().into();
        let miss = !self.contains(&key);
        self.counts.as_mut().unwrap()[usize::from(miss)] += 1;
        miss.then_some(key)
    }
}

fn expand_offer(
    data: &str,
    id: &str,
    binding: &str,
    body: &[u8],
    checks: Option<&mut OfferChecks>,
) -> Result<String> {
    if id.len() != 64 || !id.bytes().all(|c| c.is_ascii_hexdigit()) {
        return Err(invalid());
    }
    let projection: Value = parse(data)?;
    let rng = projection["rng_ref"].as_str().unwrap_or_default();
    // Copy the literal runs between placeholder bytes in bulk. Only
    // inspect the template, even when substitutions also contain escapes.
    let mut out = Vec::with_capacity(body.len().min(LIMIT));
    for chunk in body.split_inclusive(|&byte| byte <= 2) {
        let (literal, part) = match chunk.last().unwrap() {
            0 => (&chunk[..chunk.len() - 1], binding.as_bytes()),
            1 => (&chunk[..chunk.len() - 1], id.as_bytes()),
            2 if rng.len() == 64 && rng.bytes().all(|c| c.is_ascii_hexdigit()) => {
                (&chunk[..chunk.len() - 1], rng.as_bytes())
            }
            2 => return Err(invalid()),
            _ => (chunk, &[][..]),
        };
        if literal.len() + part.len() > LIMIT - out.len() {
            return Err(invalid());
        }
        out.extend_from_slice(literal);
        out.extend_from_slice(part);
    }
    let text = String::from_utf8(out).map_err(|_| invalid())?;
    // Hash the actual reconstructed bytes, even for an unchanged ID. All
    // payload, substitution, size and UTF-8 checks still precede this point.
    let mut remember = None;
    if let Some(cache) = checks.filter(|c| c.counts.is_some()) {
        let Some(key) = cache.lookup(data, id, &text) else {
            return Ok(text);
        };
        remember = Some((cache, key));
    }
    let original: Offer = parse(&text)?;
    let history = original.rewrite;
    let saved = &projection["rewrite"];
    if original.id != id
        || original.solver != projection["solver"]
        || original.rng_ref != projection["rng_ref"]
        || history.version != saved["version"]
        || history.trace != saved["trace"]
        || saved["original"]
            != if history.original.is_some() {
                Value::Bool(true)
            } else {
                Value::Null
            }
    {
        return Err(invalid());
    }
    if let Some((verified, key)) = remember {
        verified.remember(key);
    }
    Ok(text)
}

fn text<'a>(c: &'a rusqlite::functions::Context<'_>, index: usize) -> Result<&'a str> {
    c.get_raw(index).as_str().map_err(|_| invalid())
}

// Disabled in normal use. Count physical object decodes, including
// payload bytes before any JSON expansion, on the calling thread.
thread_local! {
    static DECODES: Cell<Option<[u64;4]>> = const { Cell::new(None) };
}

#[pyo3::pyfunction]
pub fn active_decodes(enabled: bool) -> (u64, u64, u64, u64) {
    let [wasm, offer, proof, bytes] = DECODES
        .with(|c| c.replace(enabled.then_some([0; 4])))
        .unwrap_or_default();
    (wasm, offer, proof, bytes)
}

fn object(c: &rusqlite::functions::Context<'_>, index: usize, kind: usize) -> Result<Vec<u8>> {
    let decoded = unpack(
        c.get_raw(index).as_blob().map_err(|_| invalid())?,
        c.get_raw(index + 1).as_blob().map_err(|_| invalid())?,
    )?;
    DECODES.with(|c| {
        if let Some(mut counts) = c.get() {
            counts[kind] += 1;
            counts[3] += decoded.len() as u64;
            c.set(Some(counts));
        }
    });
    Ok(decoded)
}

// Evidence seals have a fixed id order, which interleaves offers for several
// bindings. Retain up to 1 MiB per scalar on this connection. Check the
// actual input bytes even on a hit. We can reuse the decoded offer *body*
// but its substitution and projection checks are specific to each proposal.
#[derive(Default)]
struct Expansions {
    entries: HashMap<Box<[u8]>, Expansion>,
    bytes: usize,
}

struct Expansion {
    digest: [u8; 32],
    payload: Box<[u8]>,
    decoded: Box<[u8]>,
}

impl Expansions {
    fn get(&self, key: &[u8], digest: &[u8], payload: &[u8]) -> Option<&[u8]> {
        let entry = self.entries.get(key)?;
        (entry.digest == digest && entry.payload.as_ref() == payload)
            .then_some(entry.decoded.as_ref())
    }

    fn remember(&mut self, key: &[u8], digest: &[u8], payload: &[u8], decoded: &[u8]) {
        let size = key.len() + payload.len() + decoded.len();
        if size > 1 << 20 {
            return;
        }
        // Only object()'s validated 32-byte digest can reach the cache.
        let Ok(digest) = <[u8; 32]>::try_from(digest) else {
            return;
        };
        if self.entries.len() >= 128 || self.bytes + size > 1 << 20 {
            self.entries.clear();
            self.bytes = 0;
        }
        if let Some(old) = self.entries.insert(
            key.into(),
            Expansion {
                digest,
                payload: payload.into(),
                decoded: decoded.into(),
            },
        ) {
            self.bytes -= key.len() + old.payload.len() + old.decoded.len();
        }
        self.bytes += size;
    }
}

pub(super) fn register(db: &Connection, checks: Arc<Mutex<OfferChecks>>) -> Result<()> {
    super::continuation::register(db)?;
    let flags = FunctionFlags::SQLITE_UTF8
        | FunctionFlags::SQLITE_DETERMINISTIC
        | FunctionFlags::SQLITE_DIRECTONLY;
    let bindings = RefCell::new(Expansions::default());
    db.create_scalar_function("oeis_binding", 3, flags, move |c| {
        let raw = text(c, 0)?;
        let digest = c.get_raw(1).as_blob().map_err(|_| invalid())?;
        let payload = c.get_raw(2).as_blob().map_err(|_| invalid())?;
        if let Some(expanded) = bindings.borrow().get(raw.as_bytes(), digest, payload) {
            return String::from_utf8(expanded.to_vec()).map_err(|_| invalid());
        }
        let module = object(c, 1, 0)?;
        let token = parse::<Binding>(raw)?.executable.wasm;
        let wasm = serde_json::to_string(&module).map_err(|_| invalid())?;
        let expanded = replace(raw, token, &wasm)?;
        bindings
            .borrow_mut()
            .remember(raw.as_bytes(), digest, payload, expanded.as_bytes());
        Ok(expanded)
    })?;
    let offers = RefCell::new(Expansions::default());
    db.create_scalar_function("oeis_offer", 5, flags, move |c| {
        let digest = c.get_raw(3).as_blob().map_err(|_| invalid())?;
        let payload = c.get_raw(4).as_blob().map_err(|_| invalid())?;
        let expand = |body: &[u8]| {
            expand_offer(
                text(c, 0)?,
                text(c, 1)?,
                text(c, 2)?,
                body,
                Some(&mut checks.lock().unwrap()),
            )
        };
        if let Some(body) = offers.borrow().get(digest, digest, payload) {
            return expand(body);
        }
        let body = object(c, 3, 1)?;
        let expanded = expand(&body)?;
        offers.borrow_mut().remember(digest, digest, payload, &body);
        Ok(expanded)
    })?;
    db.create_scalar_function("oeis_result", 3, flags, |c| {
        let raw = text(c, 0)?;
        let proof = object(c, 1, 2)?;
        replace(
            raw,
            coverage(raw)?,
            coverage(std::str::from_utf8(&proof).map_err(|_| invalid())?)?.get(),
        )
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn selector_receipts_grow_independently_and_stop_caching_without_skipping_checks() {
        let mut checks = OfferChecks::default();
        let (used, limit) = checks.capacity();
        assert_eq!(used, 0);
        assert!(limit > 1_835_008);
        let mut key = [0; 32];
        for i in 0..=PART_LIMIT {
            key[1..9].copy_from_slice(&(i as u64).to_le_bytes());
            checks.remember(key);
        }
        assert_eq!(checks.capacity().0, PART_LIMIT);
        assert!(!checks.contains(&key));
        key[0] = 1;
        checks.remember(key);
        assert!(checks.contains(&key));
        assert_eq!(checks.capacity().0, PART_LIMIT + 1);
    }

    #[test]
    fn offer_splices_only_original_tokens_and_revalidates_changed_inputs() {
        let id = "a".repeat(64);
        let rng = "b".repeat(64);
        let binding = r#"{"literal":"\u0002","other":123}"#;
        let data = format!(r#"{{"solver":"z3","rng_ref":"{rng}","rewrite":{{"version":"v"}}}}"#);
        let body = b"{\"id\":\"\x01\",\"solver\":\"z3\",\"rng_ref\":\"\x02\",\"rewrite\":{\"version\":\"v\"},\"copy\":\"\x01\x01\",\"bind\":\x00}";
        let expected = format!(
            r#"{{"id":"{id}","solver":"z3","rng_ref":"{rng}","rewrite":{{"version":"v"}},"copy":"{id}{id}","bind":{binding}}}"#
        );
        assert_eq!(offer(&data, &id, binding, body).unwrap(), expected);
        let mut checks = OfferChecks::default();
        checks.begin();
        for _ in 0..2 {
            assert_eq!(
                expand_offer(&data, &id, binding, body, Some(&mut checks)).unwrap(),
                expected
            );
        }
        assert!(expand_offer(&data, &id, "]", body, Some(&mut checks)).is_err());
        assert!(expand_offer(&data, &id, "]", body, Some(&mut checks)).is_err());
        assert_eq!(checks.finish(), [1, 3]);
        assert!(offer("{}", &id, binding, b"\x02").is_err());
        assert!(offer(&data, &id, &"x".repeat(LIMIT), body).is_err());
    }
}
