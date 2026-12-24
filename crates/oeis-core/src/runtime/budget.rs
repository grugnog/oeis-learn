//! Higher verifier allowances never replace the origin's base-budget answer.
use super::{reusable, Execution, ExecutionOwner};
use crate::identity;
use std::collections::{BTreeMap, HashSet};
const POLICY: &str = "execution-ledger/prefix-fuel-v1";
const TIERS: [(usize, u64); 3] = [(20, 4), (1000, 16), (10_000, 64)];
type Retry = (String, Vec<(u64, Execution)>);

impl ExecutionOwner {
    pub fn pinned_indices(&self) -> HashSet<String> {
        self.ledger
            .lock()
            .unwrap()
            .results
            .keys()
            .cloned()
            .collect()
    }

    pub fn attempts(&self, index: &str) -> Vec<(u64, Execution)> {
        let ledger = self.ledger.lock().unwrap();
        ledger
            .results
            .get(index)
            .cloned()
            .map(|v| (self.prepared.rules.fuel, v))
            .into_iter()
            .chain(ledger.retries.get(index).into_iter().flatten().cloned())
            .collect()
    }

    pub fn demand_verified(&self, index: &str, prefix: usize) -> (Execution, usize) {
        let (mut answer, called) = self.demand(index, true).unwrap();
        let mut count = usize::from(called);
        if answer.outcome != "fuel_exhausted" || prefix < TIERS[0].0 {
            return (answer, count);
        }
        let mut ledger = self.ledger.lock().unwrap();
        for (tier, (threshold, factor)) in TIERS.iter().enumerate() {
            if prefix < *threshold || answer.outcome != "fuel_exhausted" {
                break;
            }
            let Some(fuel) = self.prepared.rules.fuel.checked_mul(*factor) else {
                break;
            };
            if let Some((_, saved)) = ledger.retries.get(index).and_then(|v| v.get(tier)) {
                answer = saved.clone();
                ledger.stats.hits += 1;
                continue;
            }
            let used;
            (answer, used) = self.prepared.execute_budget(index, fuel);
            ledger.stats.fuel_used = ledger.stats.fuel_used.saturating_add(used);
            ledger.stats.calls += 1;
            ledger.stats.retries += 1;
            count += 1;
            if !reusable(&answer) {
                ledger.stats.interrupted += 1;
                *ledger.interruptions.entry(index.into()).or_default() += 1;
                break;
            }
            ledger
                .retries
                .entry(index.into())
                .or_default()
                .push((fuel, answer.clone()));
        }
        (answer, count)
    }

    /// The caller authenticates the outer segment before importing live values.
    pub fn snapshot(&self) -> Result<Vec<u8>, String> {
        let ledger = self.ledger.lock().unwrap();
        let base: BTreeMap<_, _> = ledger.results.iter().collect();
        let retries: BTreeMap<_, _> = ledger.retries.iter().collect();
        let data = serde_json::to_vec(&(
            base.values().collect::<Vec<_>>(),
            retries.into_iter().collect::<Vec<_>>(),
        ))
        .map_err(|e| e.to_string())?;
        identity::encode(POLICY, &[self.identity(), &data])
    }
    pub fn import(&self, bytes: &[u8]) -> Result<(), String> {
        let fields = identity::decode(POLICY, bytes)?;
        if fields.len() != 2 || fields[0] != self.identity() {
            return Err("incompatible execution ledger".into());
        }
        let (rows, retries): (Vec<Execution>, Vec<Retry>) =
            serde_json::from_slice(fields[1]).map_err(|e| e.to_string())?;
        let mut ledger = self.ledger.lock().unwrap();
        let mut seen = BTreeMap::new();
        for row in &rows {
            identity::decimal(&row.index)?;
            if !reusable(row)
                || seen.insert(&row.index, row).is_some()
                || ledger.results.get(&row.index).is_some_and(|v| v != row)
            {
                return Err("conflicting execution segment".into());
            }
        }
        let mut unique = HashSet::new();
        for (i, records) in &retries {
            if !unique.insert(i)
                || records.is_empty()
                || records.len() > TIERS.len()
                || !seen.get(i).is_some_and(|r| r.outcome == "fuel_exhausted")
                || ledger
                    .retries
                    .get(i)
                    .is_some_and(|r| !r.starts_with(records) && !records.starts_with(r))
            {
                return Err("conflicting retry history".into());
            }
            for (j, (fuel, answer)) in records.iter().enumerate() {
                if answer.index != *i
                    || !reusable(answer)
                    || self.prepared.rules.fuel.checked_mul(TIERS[j].1) != Some(*fuel)
                    || j + 1 < records.len() && answer.outcome != "fuel_exhausted"
                {
                    return Err("invalid fuel receipt".into());
                }
            }
        }
        ledger.stats.restored += rows.len() as u64;
        for row in rows {
            ledger.results.insert(row.index.clone(), row);
        }
        for (i, records) in retries {
            let current = ledger.retries.entry(i).or_default();
            if current.len() < records.len() {
                *current = records;
            }
        }
        Ok(())
    }
}
