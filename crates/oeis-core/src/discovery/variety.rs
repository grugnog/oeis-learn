//! Versioned, bounded reporting of distinct independent template keys.
//! Never use this estimator to admit, suppress or qualify a proposal.
use sha2::{Digest, Sha256};

const HEADER: &[u8] = b"hll-v1\0\x0f";
const M: usize = 1 << 15;
const MAX_RANK: u8 = 50;
const SUM_BYTES: usize = 32;

pub(super) fn canonical(key: &str) -> bool {
    key.len() == 64 && key.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
}

// Escape JSON exactly as tested.encode does, including surrogate pairs.
fn hash_string(hasher: &mut Sha256, key: &str) {
    let json = serde_json::to_string(key).expect("string serialization");
    for unit in json.encode_utf16() {
        if unit < 127 {
            hasher.update([unit as u8]);
        } else {
            hasher.update(format!("\\u{unit:04x}").as_bytes());
        }
    }
}

// Noncanonical legacy text must not alias lowercase hexadecimal text.
fn word(key: &str) -> u64 {
    if canonical(key) {
        return u64::from_str_radix(&key[..16], 16).expect("checked lowercase hex");
    }
    let mut hasher = Sha256::new();
    hasher.update(b"hll-v1/text\0");
    hash_string(&mut hasher, key);
    u64::from_be_bytes(hasher.finalize()[..8].try_into().unwrap())
}

#[cfg(feature = "pyo3")]
pub(super) type Commitment = (u64, Vec<u8>, Option<Vec<u8>>);

#[cfg(feature = "pyo3")]
pub(super) type Census = (Commitment, (u64, u64));

// The transfer baseline commits typed keys and source generations. The
// learner independently commits the exact historical JSON representation of
// its current period. Both can consume one borrowed SQLite row.
#[cfg(feature = "pyo3")]
pub(super) struct Exact<'a> {
    period: &'a str,
    pub generation: i64,
    prefix: Sha256,
    total: [u64; 5],
    count: u64,
    seeded: Option<Variety>,
    other_keys: u64,
    logical_bytes: u64,
}

#[cfg(feature = "pyo3")]
impl<'a> Exact<'a> {
    pub fn new(period: &'a str, generation: i64, seed: bool) -> pyo3::PyResult<Self> {
        let seeded = seed
            .then(|| Variety::new(period))
            .transpose()
            .map_err(pyo3::exceptions::PyValueError::new_err)?;
        let mut prefix = Sha256::new();
        prefix.update(b"[");
        hash_string(&mut prefix, period);
        prefix.update(b",");
        Ok(Self {
            period,
            generation,
            prefix,
            total: [0; 5],
            count: 0,
            seeded,
            other_keys: 0,
            logical_bytes: 0,
        })
    }

    pub fn add(
        &mut self,
        name: &str,
        value: rusqlite::types::ValueRef<'_>,
        compact: bool,
    ) -> pyo3::PyResult<()> {
        use rusqlite::types::ValueRef;
        const HEX: &[u8; 16] = b"0123456789abcdef";
        let invalid = || pyo3::exceptions::PyValueError::new_err("invalid historical template key");
        let mut hex = [0u8; 64];
        let key = match value {
            ValueRef::Blob(data) if compact && data.len() == 32 => {
                // Other periods contribute their logical text length only.
                // Avoid allocating SQLite's uppercase and lowercase strings.
                if name == self.period {
                    for (&byte, pair) in data.iter().zip(hex.chunks_exact_mut(2)) {
                        pair[0] = HEX[(byte >> 4) as usize];
                        pair[1] = HEX[(byte & 15) as usize];
                    }
                }
                std::str::from_utf8(&hex).expect("ASCII hex")
            }
            ValueRef::Text(data) => std::str::from_utf8(data).map_err(|_| invalid())?,
            _ => return Err(invalid()),
        };
        self.logical_bytes += (key.len() + name.len()) as u64;
        if name != self.period {
            self.other_keys += 1;
            return Ok(());
        }
        let mut term = self.prefix.clone();
        if matches!(value, ValueRef::Blob(_)) || canonical(key) {
            term.update(b"\"");
            term.update(key.as_bytes());
            term.update(b"\"");
        } else {
            hash_string(&mut term, key);
        }
        term.update(b"]");
        let mut carry = 0u128;
        for (word, chunk) in self
            .total
            .iter_mut()
            .rev()
            .zip(term.finalize().rchunks_exact(8))
        {
            let sum = u128::from(*word)
                + u128::from(u64::from_be_bytes(chunk.try_into().unwrap()))
                + carry;
            *word = sum as u64;
            carry = sum >> 64;
        }
        self.total[0] += carry as u64;
        self.count += 1;
        if let Some(ref mut observer) = self.seeded {
            observer.observe(key);
        }
        Ok(())
    }

    pub fn finish(self) -> Census {
        (
            (
                self.count,
                self.total.into_iter().flat_map(u64::to_be_bytes).collect(),
                self.seeded.map(|v| v.encode()),
            ),
            (self.count + self.other_keys, self.logical_bytes),
        )
    }
}

// Return the full sum so later exact insertions follow the old arithmetic.
// Merge an optional seed only after Python validates the learner commitment.
#[cfg(feature = "pyo3")]
pub(super) fn commitment(
    db: &rusqlite::Connection,
    period: &str,
    generation: i64,
    seed: bool,
    census: bool,
) -> pyo3::PyResult<Census> {
    use super::store::sqlite_error;
    let mut exact = Exact::new(period, generation, seed)?;
    let compact = db
        .table_exists(Some("main"), "template_keys")
        .map_err(sqlite_error)?;
    let sql = match (compact, census) {
        (true, true) => {
            "SELECT k.key,p.name FROM template_keys k
            LEFT JOIN template_periods p ON p.id=k.period WHERE k.generation<=?2"
        }
        (true, false) => {
            "SELECT key FROM template_keys WHERE period=(
            SELECT id FROM template_periods WHERE name=?1) AND generation<=?2"
        }
        (false, true) => "SELECT digest,period FROM proposal_templates WHERE generation<=?2",
        (false, false) => "SELECT digest FROM proposal_templates WHERE period=? AND generation<=?",
    };
    let mut stmt = db.prepare_cached(sql).map_err(sqlite_error)?;
    let mut rows = stmt
        .query(rusqlite::params![period, generation])
        .map_err(sqlite_error)?;
    while let Some(row) = rows.next().map_err(sqlite_error)? {
        let name = if census {
            row.get_ref(1)
                .map_err(sqlite_error)?
                .as_str()
                .map_err(|_| {
                    pyo3::exceptions::PyValueError::new_err("invalid historical template period")
                })?
        } else {
            period
        };
        exact.add(name, row.get_ref(0).map_err(sqlite_error)?, compact)?;
    }
    Ok(exact.finish())
}

fn bucket(key: &str) -> (usize, u8) {
    let n = word(key);
    let index = (n >> 49) as usize;
    // Place a sentinel after the 49 suffix bits to give zero suffixes rank 50.
    let rank = ((n << 15) | (1 << 14)).leading_zeros() as u8 + 1;
    (index, rank)
}

#[derive(Clone)]
pub struct Variety {
    period: String,
    registers: Box<[u8]>,
}

impl Variety {
    pub fn new(period: &str) -> Result<Self, &'static str> {
        if period.is_empty() || period.len() > 65536 - HEADER.len() - 2 - M - SUM_BYTES {
            return Err("invalid variety period length");
        }
        Ok(Self {
            period: period.to_owned(),
            registers: vec![0; M].into_boxed_slice(),
        })
    }

    pub fn observe(&mut self, key: &str) {
        let (index, rank) = bucket(key);
        self.registers[index] = self.registers[index].max(rank);
    }

    pub fn estimate(&self) -> u128 {
        let empty = self.registers.iter().filter(|&&x| x == 0).count();
        let m = M as f64;
        let count = if empty >= 1024 {
            m * (m / empty as f64).ln()
        } else {
            // Fixed-point sum in 2^-50 units. No dependence on iteration order.
            let sum: u128 = self
                .registers
                .iter()
                .map(|&rank| 1u128 << (MAX_RANK - rank))
                .sum();
            let denominator = sum as f64 / ((1u64 << MAX_RANK) as f64);
            (0.7213 / (1.0 + 1.079 / m)) * (m * m) / denominator
        };
        count.round_ties_even() as u128
    }

    pub fn encode(&self) -> Vec<u8> {
        let mut out = Vec::with_capacity(HEADER.len() + 2 + self.period.len() + M + SUM_BYTES);
        out.extend_from_slice(HEADER);
        out.extend_from_slice(&(self.period.len() as u16).to_be_bytes());
        out.extend_from_slice(self.period.as_bytes());
        out.extend_from_slice(&self.registers);
        let sum = Sha256::digest(&out);
        out.extend_from_slice(&sum);
        out
    }

    pub fn decode(period: &str, data: &[u8]) -> Result<Self, &'static str> {
        let mut state = Self::new(period)?;
        let len = HEADER.len();
        let start = len + 2 + period.len();
        if data.len() != start + M + SUM_BYTES
            || !data.starts_with(HEADER)
            || data[len..len + 2] != (period.len() as u16).to_be_bytes()
            || &data[len + 2..start] != period.as_bytes()
            || Sha256::digest(&data[..start + M])[..] != data[start + M..]
            || data[start..start + M].iter().any(|&rank| rank > MAX_RANK)
        {
            return Err("invalid variety version, period, checksum or registers");
        }
        state.registers.copy_from_slice(&data[start..start + M]);
        Ok(state)
    }

    pub fn merge(&mut self, data: &[u8]) -> Result<(), &'static str> {
        let other = Self::decode(&self.period, data)?;
        for (a, &b) in self.registers.iter_mut().zip(other.registers.iter()) {
            *a = (*a).max(b);
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn golden_vectors() {
        assert_eq!(bucket(&"0".repeat(64)), (0, 50));
        assert_eq!(bucket(&"f".repeat(64)), (32767, 1));
        assert_eq!(bucket(""), (26183, 1));
        assert_eq!(bucket(&"A".repeat(64)), (21044, 1));
        assert_eq!(bucket("\n\"\\"), (17091, 5));
        assert_eq!(bucket("Ω"), (28052, 2));
        assert_eq!(bucket("🜁"), (15, 2));
        let mut state = Variety::new("period").unwrap();
        assert_eq!(state.estimate(), 0);
        for _ in 0..100 {
            state.observe("Ω");
        }
        assert_eq!(state.estimate(), 1);
        let bytes = state.encode();
        assert!(bytes.len() < 65536);
        assert_eq!(Variety::decode("period", &bytes).unwrap().encode(), bytes);
        assert!(Variety::decode("other", &bytes).is_err());
        assert!(Variety::decode("period", &bytes[1..]).is_err());
    }

    #[test]
    fn switch_and_rank_bounds() {
        for (empty, expected) in [(1025, 113533), (1024, 113565), (1023, 45839)] {
            let mut state = Variety::new("p").unwrap();
            state.registers[empty..].fill(1);
            assert_eq!(state.estimate(), expected);
            state.registers[0] = MAX_RANK + 1;
            assert!(Variety::decode("p", &state.encode()).is_err());
        }
    }
}
