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

// Read the owner's pinned cut without a Python cursor or an overflow
// database. Return the full sum so later exact insertions follow the old
// arithmetic. Merge the optional seed only after Python verifies the seal.
#[cfg(feature = "pyo3")]
pub(super) fn commitment(
    db: &rusqlite::Connection,
    period: &str,
    generation: i64,
    seed: bool,
    census: bool,
) -> pyo3::PyResult<(Commitment, (u64, u64))> {
    use super::store::sqlite_error;
    use pyo3::exceptions::PyValueError;
    let mut seeded = seed
        .then(|| Variety::new(period))
        .transpose()
        .map_err(PyValueError::new_err)?;
    let mut prefix = Sha256::new();
    prefix.update(b"[");
    hash_string(&mut prefix, period);
    prefix.update(b",");
    let mut total = [0u64; 5];
    let mut count = 0;
    // The migration forecast needs all retained periods. Collect logical
    // UTF-8 byte lengths here, but keep the live learner's indexed seek.
    let mut coverage = (0u64, 0u64);
    let sql = if census {
        "SELECT digest,period FROM proposal_templates WHERE generation<=?2"
    } else {
        "SELECT digest FROM proposal_templates WHERE period=? AND generation<=?"
    };
    let mut stmt = db.prepare_cached(sql).map_err(sqlite_error)?;
    let mut rows = stmt
        .query(rusqlite::params![period, generation])
        .map_err(sqlite_error)?;
    while let Some(row) = rows.next().map_err(sqlite_error)? {
        let key = row
            .get_ref(0)
            .map_err(sqlite_error)?
            .as_str()
            .map_err(|_| PyValueError::new_err("invalid historical template key"))?;
        if census {
            let name = row
                .get_ref(1)
                .map_err(sqlite_error)?
                .as_str()
                .map_err(|_| PyValueError::new_err("invalid historical template period"))?;
            coverage.0 += 1;
            coverage.1 += (key.len() + name.len()) as u64;
            if name != period {
                continue;
            }
        }
        let mut term = prefix.clone();
        if canonical(key) {
            term.update(b"\"");
            term.update(key.as_bytes());
            term.update(b"\"");
        } else {
            hash_string(&mut term, key);
        }
        term.update(b"]");
        let mut carry = 0u128;
        for (word, chunk) in total.iter_mut().rev().zip(term.finalize().rchunks_exact(8)) {
            let sum = u128::from(*word)
                + u128::from(u64::from_be_bytes(chunk.try_into().unwrap()))
                + carry;
            *word = sum as u64;
            carry = sum >> 64;
        }
        total[0] += carry as u64;
        count += 1;
        if let Some(ref mut observer) = seeded {
            observer.observe(key);
        }
    }
    Ok((
        (
            count,
            total.into_iter().flat_map(u64::to_be_bytes).collect(),
            seeded.map(|v| v.encode()),
        ),
        coverage,
    ))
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
