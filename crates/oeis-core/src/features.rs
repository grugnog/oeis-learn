use crate::catalog::Terms;
use dashu_base::BitTest;
use dashu_int::{IBig, UBig};
pub const PRIMES: [u32; 16] = [3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59];
pub const WIDTH: usize = 41;
struct Token {
    bytes: [Vec<u8>; 3],
    scalars: [f32; WIDTH],
}
/// Compact, immutable CPU preparation for a single catalog entry.
pub struct Row {
    bytes: Vec<u8>,
    widths: Vec<usize>,
    scalars: Vec<u8>,
}

#[derive(Default)]
pub struct Group {
    pub indices: Vec<i64>,
    pub bytes: Vec<u8>,
    pub lengths: Vec<u8>,
}

pub struct Batch {
    pub shape: (usize, usize),
    pub groups: std::collections::BTreeMap<usize, Group>,
    pub padding: Vec<u8>,
    pub scalars: Vec<u8>,
}
fn signed_log(n: &IBig) -> f32 {
    if *n == IBig::ZERO {
        return 0.;
    }
    let mag = n.clone().into_parts().1 + UBig::ONE;
    let shift = mag.bit_len().saturating_sub(53);
    let top = u64::try_from(mag >> shift).unwrap();
    let log = (1. + (top as f64).log10() + shift as f64 * std::f64::consts::LOG10_2) as f32;
    if *n < IBig::ZERO {
        -log
    } else {
        log
    }
}
fn prepare(terms: &Terms) -> Result<Vec<Token>, String> {
    let mut previous = None;
    let mut previous_delta = IBig::ZERO;
    terms
        .iter()
        .enumerate()
        .map(|(t, (i, v))| {
            let index = i.parse::<IBig>().map_err(|_| "invalid index")?;
            let value = v.parse::<IBig>().map_err(|_| "invalid value")?;
            let delta = previous
                .as_ref()
                .map(|n: &IBig| &value - n)
                .unwrap_or(IBig::ZERO);
            let mut scalars = [0.; WIDTH];
            let inputs = [&index, &value, &delta];
            let bytes = std::array::from_fn(|k| {
                let n = inputs[k];
                let mut raw = n.clone().into_parts().1.to_le_bytes().into_vec();
                if raw.is_empty() {
                    raw.push(0);
                }
                scalars[k * 2] = if *n < IBig::ZERO {
                    -1.
                } else if *n == IBig::ZERO {
                    0.
                } else {
                    1.
                };
                scalars[k * 2 + 1] = (n.bit_len() as f32).ln_1p();
                raw
            });
            scalars[6] = signed_log(&value);
            scalars[7] = signed_log(&delta);
            if t >= 2 {
                scalars[8] = signed_log(&(&delta - &previous_delta));
            }
            let mag = value.clone().into_parts().1;
            if mag == UBig::ZERO {
                scalars[25..].fill(32.0);
            } else {
                for (k, &p) in PRIMES.iter().enumerate() {
                    let prime = UBig::from(p);
                    let r = u32::try_from(&mag % &prime).unwrap();
                    let residue = if value < IBig::ZERO && r != 0 {
                        p - r
                    } else {
                        r
                    };
                    scalars[9 + k] = residue as f32;
                    let mut n = mag.clone();
                    let mut count = 0;
                    while count < 32 && &n % &prime == UBig::ZERO {
                        n /= &prime;
                        count += 1;
                    }
                    scalars[25 + k] = count as f32;
                }
            }
            previous = Some(value);
            previous_delta = delta;
            Ok(Token { bytes, scalars })
        })
        .collect()
}
pub fn prepare_row(terms: &Terms) -> Result<Row, String> {
    let mut row = Row {
        bytes: Vec::new(),
        widths: Vec::new(),
        scalars: Vec::new(),
    };
    for token in prepare(terms)? {
        for number in token.bytes {
            row.widths.push(number.len());
            row.bytes.extend(number);
        }
        for scalar in token.scalars {
            row.scalars.extend(scalar.to_ne_bytes());
        }
    }
    Ok(row)
}

/// Each occupied number enters one size bucket. Power-of-two widths use less
/// than twice the occupied chunks, independent of widths in the other rows.
pub fn batch(rows: &[&Row]) -> Result<Batch, String> {
    let time = rows
        .iter()
        .map(|r| r.widths.len() / 3)
        .max()
        .filter(|&n| n > 0)
        .ok_or("empty feature batch")?;
    let mut batch = Batch {
        shape: (rows.len(), time),
        groups: Default::default(),
        padding: vec![1; rows.len() * time],
        scalars: vec![0; rows.len() * time * WIDTH * 4],
    };
    for (i, row) in rows.iter().enumerate() {
        let start = i * time;
        let n = row.widths.len() / 3;
        batch.padding[start..start + n].fill(0);
        let at = start * WIDTH * 4;
        batch.scalars[at..at + row.scalars.len()].copy_from_slice(&row.scalars);
        let mut offset = 0;
        for (j, &width) in row.widths.iter().enumerate() {
            let chunks = width.div_ceil(8);
            let bucket = chunks.next_power_of_two();
            let group = batch.groups.entry(bucket).or_default();
            group.indices.push((start * 3 + j) as i64);
            let begin = group.bytes.len();
            group.bytes.resize(begin + bucket * 8, 0);
            group.bytes[begin..begin + width].copy_from_slice(&row.bytes[offset..offset + width]);
            offset += width;
            let begin = group.lengths.len();
            group.lengths.resize(begin + bucket, 0);
            group.lengths[begin..begin + chunks].fill(8);
            group.lengths[begin + chunks - 1] = ((width - 1) % 8 + 1) as u8;
        }
    }
    Ok(batch)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn capped_zero_and_negative_prime_features() {
        let mut row = vec![("0".into(), "0".into()); 20];
        row[19].1 = "-45".into();
        let tokens = prepare(&row).unwrap();
        for token in &tokens[..19] {
            assert_eq!(token.scalars[9..25], [0.0; 16]);
            assert_eq!(token.scalars[25..], [32.0; 16]);
        }
        let s = &tokens[19].scalars;
        assert_eq!((s[25], s[26], s[27], s[11]), (2.0, 1.0, 0.0, 4.0));
    }
    #[test]
    fn wide_signed_chunks_and_padding() {
        let v = -(IBig::ONE << 5000usize);
        let a = prepare_row(&vec![
            ("-7".into(), v.to_string()),
            ("3".into(), "0".into()),
        ])
        .unwrap();
        let b = prepare_row(&vec![("0".into(), "0".into())]).unwrap();
        let r = batch(&[&a, &b]).unwrap();
        let (_, wide) = r.groups.last_key_value().unwrap();
        assert_eq!(wide.indices[0], 1);
        assert_eq!(wide.bytes[625], 1);
        assert_eq!(
            f32::from_ne_bytes(r.scalars[8..12].try_into().unwrap()),
            -1.
        );
        assert_eq!(r.padding, [0, 0, 0, 1]);
        assert!(r.groups.values().all(|g| g.indices.iter().all(|&i| i < 9)));
    }
}
