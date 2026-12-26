//! Versioned, length-framed bytes for persisted identities. Hashes are lookup
//! addresses only. Compare the stored bytes at every conflicting address.
use crate::{
    grammar,
    language::parse,
    lowering::{lower, Lowered},
    score, GUEST,
};
use sha2::{Digest, Sha256};
use std::collections::HashSet;
use std::sync::LazyLock;

const VERSION: &[u8] = b"oeis-id\x01";
const GRAMMAR: &[u8] = b"oeis-typed-writer/v1";
const LOWERING: &[u8] = b"oeis-wasm-lowering/v1";
const SEMANTICS: &[u8] = b"oeis-wasmtime-51/v1";

/// Version, UTF-8 domain, number of fields, then fields in ordinal order.
/// Lengths (including the domain's) and counts are unsigned big-endian u64.
pub fn encode(domain: &str, fields: &[&[u8]]) -> Result<Vec<u8>, String> {
    if domain.is_empty() {
        return Err("empty identity domain".into());
    }
    let size = std::iter::once(domain.as_bytes())
        .chain(fields.iter().copied())
        .try_fold(VERSION.len() + 8, |n, field| {
            n.checked_add(8)?.checked_add(field.len())
        })
        .ok_or("identity size overflow")?;
    let mut bytes = Vec::new();
    bytes.try_reserve_exact(size).map_err(|e| e.to_string())?;
    frame(domain, fields, |part| bytes.extend_from_slice(part));
    Ok(bytes)
}

/// Hash and store precisely the same framing, including empty fields.
fn frame(domain: &str, fields: &[&[u8]], mut append: impl FnMut(&[u8])) {
    append(VERSION);
    append(&(domain.len() as u64).to_be_bytes());
    append(domain.as_bytes());
    append(&(fields.len() as u64).to_be_bytes());
    for field in fields {
        append(&(field.len() as u64).to_be_bytes());
        append(field);
    }
}

/// Receipts never need the intermediate concatenated byte string.
pub(crate) fn receipt(domain: &str, fields: &[&[u8]]) -> Result<String, String> {
    if domain.is_empty() {
        return Err("empty identity domain".into());
    }
    let mut hash = Sha256::new();
    frame(domain, fields, |part| hash.update(part));
    Ok(crate::catalog::hex_digest(&hash.finalize()))
}

// Both the worker and the publishing owner frame the same canonical bytes.
// Leave the ordered JSON untouched, including the exact spelling of weights.
#[cfg(feature = "pyo3")]
pub(crate) fn coverage_seal(
    evaluation: &str,
    policy: &str,
    visible: &[u8],
    fuel: &[u8],
    ordered: &[u8],
) -> Result<String, String> {
    receipt(
        "verified-source/v1",
        &[
            evaluation.as_bytes(),
            policy.as_bytes(),
            score::checks::POLICY.as_bytes(),
            visible,
            fuel,
            ordered,
        ],
    )
}

/// A second observation of the same execution and source has the same
/// claim. Its complete ordered record still needs a separate digest.
#[cfg(feature = "pyo3")]
pub(crate) fn verdict_receipt(
    evaluation: &str,
    rules: &[u8],
    visible: &[u8],
    source: &str,
    result: &[u8],
) -> Result<(String, String), String> {
    let claim = receipt(
        "verdict/v1",
        &[
            evaluation.as_bytes(),
            rules,
            visible,
            source.as_bytes(),
            score::checks::POLICY.as_bytes(),
        ],
    )?;
    let digest = receipt("ordered-coverage/v1", &[claim.as_bytes(), result])?;
    Ok((claim, digest))
}

/// Check lengths against actual remaining bytes before allocating or slicing.
pub fn decode<'a>(domain: &str, bytes: &'a [u8]) -> Result<Vec<&'a [u8]>, String> {
    fn size(input: &mut &[u8]) -> Result<usize, String> {
        let (word, tail) = input
            .split_first_chunk::<8>()
            .ok_or("truncated identity size")?;
        *input = tail;
        usize::try_from(u64::from_be_bytes(*word)).map_err(|_| "identity size overflow".into())
    }

    fn field<'a>(input: &mut &'a [u8]) -> Result<&'a [u8], String> {
        let len = size(input)?;
        input
            .split_off(..len)
            .ok_or_else(|| "truncated identity field".into())
    }

    let mut input = bytes
        .strip_prefix(VERSION)
        .ok_or("invalid identity version")?;
    if domain.is_empty() || field(&mut input)? != domain.as_bytes() {
        return Err("wrong identity domain".into());
    }
    let count = size(&mut input)?;
    if count > input.len() / 8 {
        return Err("invalid identity field count".into());
    }
    let mut fields = Vec::new();
    fields.try_reserve_exact(count).map_err(|e| e.to_string())?;
    for _ in 0..count {
        fields.push(field(&mut input)?);
    }
    if !input.is_empty() {
        return Err("trailing identity data".into());
    }
    Ok(fields)
}

/// Supply the old bytes when resolving a digest hit or a conflicting insert.
pub fn digest(bytes: &[u8], stored: Option<&[u8]>) -> Result<String, String> {
    if stored.is_some_and(|existing| existing != bytes) {
        return Err("conflicting bytes for identity digest".into());
    }
    Ok(crate::catalog::hex_digest(&Sha256::digest(bytes)))
}

// Avoid narrowing (or converting arbitrarily large integers to a machine type).
pub(crate) fn decimal(value: &str) -> Result<(), String> {
    let magnitude = value.strip_prefix('-').unwrap_or(value);
    if value != "0"
        && (magnitude.is_empty()
            || magnitude.starts_with('0')
            || !magnitude.bytes().all(|byte| byte.is_ascii_digit()))
    {
        return Err("noncanonical integer".into());
    }
    Ok(())
}

pub fn prompt(entry: &str, split: &str, terms: &[(String, String)]) -> Result<Vec<u8>, String> {
    if entry.is_empty() || split.is_empty() || terms.is_empty() {
        return Err("incomplete visible prompt".into());
    }
    let mut fields = Vec::with_capacity(2 + 2 * terms.len());
    fields.extend([entry.as_bytes(), split.as_bytes()]);
    let mut indices = HashSet::with_capacity(terms.len());
    for (index, value) in terms {
        decimal(index)?;
        decimal(value)?;
        if !indices.insert(index) {
            return Err("duplicate prompt position".into());
        }
        fields.extend([index.as_bytes(), value.as_bytes()]);
    }
    encode("prompt/v1", &fields)
}

/// Reconstruct the ground artifact before accepting a supplied binding.
pub(crate) fn validate_frozen(
    structure: &str,
    assignment: &[String],
    wasm: &[u8],
    literals: &[String],
) -> Result<String, String> {
    for value in assignment {
        decimal(value)?;
    }
    let (program, ground) = score::grounded(structure, assignment)?;
    grammar::encode(&program)?;
    if program.source != structure {
        return Err("noncanonical archived structure".into());
    }
    let expected = lower(&parse(&ground, false)?)?;
    if expected.wasm != wasm || expected.literals != literals {
        return Err("misaligned_binding".into());
    }
    Ok(ground)
}

/// Guest bytes are a separately stored immutable object, checked on conflict
/// using digest(). Reuse the built-in digest only after exact guest comparison.
pub fn binding(
    structure: &str,
    assignment: &[String],
    executable: &Lowered,
    guest: &[u8],
) -> Result<Vec<u8>, String> {
    let ground = validate_frozen(
        structure,
        assignment,
        &executable.wasm,
        &executable.literals,
    )?;
    let rules = &executable.rules;
    if rules.abi != crate::runtime::Rules::default().abi || guest.is_empty() {
        return Err("incompatible frozen execution".into());
    }

    // Every param.get slot is a bigint in this grammar. A repeated use is
    // part of the typed structure and does not introduce a second assignment.
    let parameters = assignment
        .iter()
        .flat_map(|value| [b"bigint".as_slice(), value.as_bytes()])
        .collect::<Vec<_>>();
    let literals = executable
        .literals
        .iter()
        .map(|value| value.as_bytes())
        .collect::<Vec<_>>();
    static DEFAULT_GUEST: LazyLock<[u8; 32]> = LazyLock::new(|| Sha256::digest(GUEST).into());
    let guest_id: [u8; 32] = if guest == GUEST {
        *DEFAULT_GUEST
    } else {
        Sha256::digest(guest).into()
    };
    encode(
        "binding/v1",
        &[
            GRAMMAR,
            structure.as_bytes(),
            &encode("parameters/v1", &parameters)?,
            ground.as_bytes(),
            LOWERING,
            &executable.wasm,
            &encode("literals/v1", &literals)?,
            &guest_id,
            SEMANTICS,
            rules.abi.as_bytes(),
            &rules.fuel.to_be_bytes(),
            &(rules.memory_bytes as u64).to_be_bytes(),
        ],
    )
}

/// Extra origins share work under the same selected binding, snapshot and policy.
pub fn evaluation(binding: &[u8], snapshot: &str, policy: &str) -> Result<Vec<u8>, String> {
    if snapshot.is_empty() || policy.is_empty() {
        return Err("incomplete evaluation identity".into());
    }
    decode("binding/v1", binding)?;
    encode(
        "evaluation/v1",
        &[binding, snapshot.as_bytes(), policy.as_bytes()],
    )
}
