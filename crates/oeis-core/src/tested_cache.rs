//! FIFO byte- and entry-bounded hash table. Full key equality resolves collisions.
use serde::Serialize;
use std::{
    collections::{HashMap, VecDeque},
    sync::Arc,
};
#[derive(Default, Clone, Serialize)]
pub struct Stats {
    pub hits: u64,
    pub misses: u64,
    pub evictions: u64,
    pub avoided_calls: u64,
    pub completed_calls: u64,
    pub score_computations: u64,
}
pub struct Cache<V, S = std::collections::hash_map::RandomState> {
    map: HashMap<Arc<[u8]>, (V, usize, u64), S>,
    order: VecDeque<Arc<[u8]>>,
    size: usize,
    entries: usize,
    budget: usize,
    pub stats: Stats,
}
impl<V: Clone, S: std::hash::BuildHasher + Default> Cache<V, S> {
    pub fn new(entries: usize, budget: usize) -> Self {
        Self {
            map: HashMap::with_hasher(S::default()),
            order: VecDeque::new(),
            size: 0,
            entries,
            budget,
            stats: Stats::default(),
        }
    }
    // The admission trial observes existing visible executions. It performs
    // no visible scoring request and must not charge a hit on that route.
    #[cfg(all(feature = "cache-trial", feature = "pyo3"))]
    pub(crate) fn peek(&self, key: &[u8]) -> Option<&V> {
        self.map.get(key).map(|(value, _, _)| value)
    }

    pub fn get(&mut self, key: &[u8]) -> Option<V> {
        if let Some((v, _, calls)) = self.map.get(key) {
            self.stats.hits += 1;
            self.stats.avoided_calls += calls;
            Some(v.clone())
        } else {
            self.stats.misses += 1;
            None
        }
    }
    pub fn put_checked(&mut self, key: Vec<u8>, value: V, bytes: usize, calls: u64)
    where V: PartialEq {
        // Full bytes, including ordered fit inputs, decide identity even on hash collision.
        if let Some((prior, size, _)) = self.map.get(key.as_slice()) {
            if prior != &value {
                self.size -= size;
                self.map.remove(key.as_slice());
                self.order.retain(|k| k.as_ref() != key);
                self.stats.evictions += 1;
            }
            return;
        }
        self.put(key, value, bytes, calls)
    }

    pub fn put(&mut self, key: Vec<u8>, value: V, bytes: usize, calls: u64) {
        let size = key.len().saturating_add(bytes).saturating_add(96);
        if size > self.budget || self.entries == 0 || self.map.contains_key(key.as_slice()) {
            return;
        }
        while self.size + size > self.budget || self.order.len() >= self.entries {
            let old = self.order.pop_front().unwrap();
            self.size -= self.map.remove(&old).unwrap().1;
            self.stats.evictions += 1;
        }
        let key: Arc<[u8]> = key.into();
        self.order.push_back(key.clone());
        self.map.insert(key, (value, size, calls));
        self.size += size;
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[derive(Default)]
    struct Collision;
    impl std::hash::Hasher for Collision {
        fn write(&mut self, _: &[u8]) {}
        fn finish(&self) -> u64 {
            0
        }
    }
    #[test]
    fn collision_and_capacity() {
        let mut c = Cache::<u8, std::hash::BuildHasherDefault<Collision>>::new(3, 220);
        for i in 0..2 {
            c.put(vec![i], i, 10, 1);
        }
        assert_eq!(c.get(&[0]), Some(0));
        assert_eq!(c.get(&[1]), Some(1));
        c.put(vec![2], 2, 10, 1);
        assert_eq!(c.get(&[0]), None);
        c.put(vec![3], 3, 1000, 1);
        assert_eq!(c.get(&[3]), None);
        c.put_checked(vec![2], 7, 10, 1);
        assert_eq!(c.get(&[2]), None);
        assert_eq!(c.get(&[1]), Some(1));
    }
}
