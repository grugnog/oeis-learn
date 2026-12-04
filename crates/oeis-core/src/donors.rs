//! Sample distinct verified entries, then rank them using only visible pairs.
use crate::catalog::Terms;
use dashu_int::IBig;
use rand::{SeedableRng, rngs::StdRng, seq::index::sample};
use std::collections::BTreeMap;

struct Profile {
    values: BTreeMap<IBig, IBig>,
    bucket: usize,
}

impl Profile {
    fn new(terms: Terms) -> Result<Self, String> {
        let mut values = BTreeMap::new();
        for (i, v) in terms {
            values.insert(
                i.parse().map_err(|_| "invalid donor index")?,
                v.parse().map_err(|_| "invalid donor value")?,
            );
        }
        let mut bucket = 0;
        for (a, b) in values.values().zip(values.values().skip(1)) {
            bucket |= usize::from(a < b) | (usize::from(a > b) << 1);
        }
        Ok(Self { values, bucket })
    }

    fn similarity(&self, target: &Self) -> (usize, usize) {
        let shared: Vec<_> = target
            .values
            .iter()
            .filter_map(|(i, a)| self.values.get(i).map(|b| (a, b)))
            .collect();
        let exact = shared.iter().filter(|(a, b)| a == b).count();
        let mut direction = 0;
        for (i, (a, b)) in shared.iter().enumerate() {
            direction += shared[..i]
                .iter()
                .filter(|(c, d)| a.cmp(c) == b.cmp(d))
                .count();
        }
        (exact, direction)
    }
}

#[derive(Default)]
pub struct Donors {
    profiles: BTreeMap<String, Profile>,
    buckets: [Vec<String>; 4],
}

impl Donors {
    pub fn insert(&mut self, id: String, terms: Terms) -> Result<(), String> {
        if !self.profiles.contains_key(&id) {
            let profile = Profile::new(terms)?;
            let bucket = &mut self.buckets[profile.bucket];
            let pos = bucket.partition_point(|other| other < &id);
            bucket.insert(pos, id.clone());
            self.profiles.insert(id, profile);
        }
        Ok(())
    }

    pub fn select(&self, id: &str, terms: Terms, seed: u64) -> Result<Option<String>, String> {
        let target = Profile::new(terms)?;
        let bucket = &self.buckets[target.bucket];
        let excluded = bucket.binary_search_by(|other| other.as_str().cmp(id)).ok();
        let size = bucket.len() - usize::from(excluded.is_some());
        let mut rng = StdRng::seed_from_u64(seed);
        let mut best = None;
        for mut i in sample(&mut rng, size, size.min(8)) {
            if excluded.is_some_and(|pos| pos <= i) {
                i += 1;
            }
            let donor = &bucket[i];
            let rank = (
                self.profiles[donor].similarity(&target),
                std::cmp::Reverse(donor),
            );
            if best.as_ref().is_none_or(|old| &rank > old) {
                best = Some(rank);
            }
        }
        Ok(best.map(|(_, name)| name.0.clone()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sampling_is_stable_across_live_insertions_and_archive_rebuild() {
        let terms = || vec![("-3".into(), "-1".into()), ("8".into(), "4".into())];
        let mut live = Donors::default();
        let mut rebuilt = Donors::default();
        for n in 1..=24 {
            live.insert(format!("A{n:06}"), terms()).unwrap();
            rebuilt.insert(format!("A{:06}", 25 - n), terms()).unwrap();
        }
        for seed in 0..32 {
            let chosen = live.select("A000001", terms(), seed).unwrap();
            assert_ne!(chosen.as_deref(), Some("A000001"));
            assert_eq!(chosen, rebuilt.select("A000001", terms(), seed).unwrap());
        }
    }
}
