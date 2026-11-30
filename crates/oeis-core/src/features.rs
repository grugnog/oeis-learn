use crate::catalog::Terms;
use dashu_base::BitTest;
use dashu_int::{IBig, UBig};
pub const PRIMES: [u32; 16] = [3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59];
pub const WIDTH: usize = 42;
struct Token {
    bytes: [Vec<u8>; 3],
    scalars: [f32; WIDTH],
}
pub struct Batch {
    pub shape: (usize, usize, usize),
    pub bytes: Vec<u8>,
    pub lengths: Vec<u8>,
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
                scalars[k * 3] = if *n < IBig::ZERO {
                    -1.
                } else if *n == IBig::ZERO {
                    0.
                } else {
                    1.
                };
                scalars[k * 3 + 1] = (n.bit_len() as f32).ln_1p();
                scalars[k * 3 + 2] = signed_log(n);
                raw
            });
            if t >= 2 {
                scalars[9] = signed_log(&(&delta - &previous_delta));
            }
            let mag = value.clone().into_parts().1;
            if mag == UBig::ZERO {
                scalars[26..].fill(32.0);
            } else {
                for (k, &p) in PRIMES.iter().enumerate() {
                    let prime = UBig::from(p);
                    let r = u32::try_from(&mag % &prime).unwrap();
                    let residue = if value < IBig::ZERO && r != 0 {
                        p - r
                    } else {
                        r
                    };
                    scalars[10 + k] = residue as f32;
                    let mut n = mag.clone();
                    let mut count = 0;
                    while count < 32 && &n % &prime == UBig::ZERO {
                        n /= &prime;
                        count += 1;
                    }
                    scalars[26 + k] = count as f32;
                }
            }
            previous = Some(value);
            previous_delta = delta;
            Ok(Token { bytes, scalars })
        })
        .collect()
}
pub fn batch(rows: &[Terms]) -> Result<Batch, String> {
    let rows = rows.iter().map(prepare).collect::<Result<Vec<_>, _>>()?;
    let time = rows
        .iter()
        .map(Vec::len)
        .max()
        .filter(|&v| v > 0)
        .ok_or("empty feature batch")?;
    let chunks = rows
        .iter()
        .flatten()
        .flat_map(|t| &t.bytes)
        .map(|v| v.len().div_ceil(8))
        .max()
        .unwrap();
    let total = rows.len() * time;
    let mut batch = Batch {
        shape: (rows.len(), time, chunks),
        bytes: vec![0; total * 3 * chunks * 8],
        lengths: vec![0; total * 3 * chunks],
        scalars: vec![0; total * WIDTH * 4],
    };
    for (b, row) in rows.into_iter().enumerate() {
        for (t, token) in row.into_iter().enumerate() {
            let at = b * time + t;
            for (k, bytes) in token.bytes.iter().enumerate() {
                let start = (at * 3 + k) * chunks;
                batch.bytes[start * 8..start * 8 + bytes.len()].copy_from_slice(bytes);
                for (c, part) in bytes.chunks(8).enumerate() {
                    batch.lengths[start + c] = part.len() as u8;
                }
            }
            for (k, f) in token.scalars.iter().enumerate() {
                let i = (at * WIDTH + k) * 4;
                batch.scalars[i..i + 4].copy_from_slice(&f.to_ne_bytes());
            }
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
            assert_eq!(token.scalars[10..26], [0.0; 16]);
            assert_eq!(token.scalars[26..], [32.0; 16]);
        }
        let s = &tokens[19].scalars;
        assert_eq!((s[26], s[27], s[28], s[12]), (2.0, 1.0, 0.0, 4.0));
    }
    #[test]
    fn wide_signed_chunks_and_padding() {
        let v = -(IBig::ONE << 5000usize);
        let r = batch(&[
            vec![("-7".into(), v.to_string()), ("3".into(), "0".into())],
            vec![("0".into(), "0".into())],
        ])
        .unwrap();
        let c = r.shape.2;
        assert!(c > 64);
        assert_eq!(r.bytes[(2 * c - 1) * 8 + 1], 1);
        assert_eq!(
            f32::from_ne_bytes(r.scalars[12..16].try_into().unwrap()),
            -1.
        );
        assert_eq!(r.lengths[7 * c], 1);
        assert!(r.lengths[9 * c..].iter().all(|&x| x == 0));
    }
}
