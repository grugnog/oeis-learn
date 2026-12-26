//! Higher verifier allowances never replace the origin's base-budget answer.
use super::{reusable, Execution, ExecutionOwner};
use crate::identity;
use std::collections::{BTreeMap, HashSet};
const POLICY: &str = "execution-ledger/prefix-fuel-v1";
// The first three are the prefix-fuel/v1 automatic tiers. A compatible
// policy revision can authorize up to three further factors of four.
const THRESHOLDS: [usize; 3] = [20, 1_000, 10_000];
const FACTORS: [u64; 6] = [4, 16, 64, 256, 1_024, 4_096];

pub(crate) fn tiers(prefix: usize, allowance: usize) -> usize {
    THRESHOLDS.partition_point(|n| *n <= prefix) + allowance
}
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

    /// Report actual attempts as they occur, including a slice ending
    /// between the base exhaustion and the next authorized tier.
    pub(crate) fn demand_counted(
        &self,
        index: &str,
        tiers: usize,
        limit: usize,
        mut charge: impl FnMut(u64),
    ) -> (Option<Execution>, usize) {
        let Some((mut answer, called)) = self.demand(index, limit != 0) else {
            return (None, 0);
        };
        let mut count = usize::from(called);
        if answer.outcome != "fuel_exhausted" || tiers == 0 {
            return (Some(answer), count);
        }
        if called {
            charge(self.prepared.rules.fuel);
        }
        let mut ledger = self.ledger.lock().unwrap();
        for (tier, factor) in FACTORS.iter().take(tiers).enumerate() {
            if answer.outcome != "fuel_exhausted" {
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
            if count == limit {
                return (None, count);
            }
            let used;
            let called;
            (answer, used, called) = self.invoke(&mut ledger, index, fuel);
            ledger.stats.fuel_used = ledger.stats.fuel_used.saturating_add(used);
            ledger.stats.calls += u64::from(called);
            ledger.stats.retries += u64::from(called);
            count += usize::from(called);
            if called {
                charge(fuel);
            }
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
        (Some(answer), count)
    }

    /// A suspended ordinal may outlive its owner. The ordered checkpoint
    /// records every deterministic lower-tier outcome even after release.
    pub(crate) fn restore_exhausted(
        &self,
        index: &str,
        attempts: &[(u64, String)],
        limit: usize,
    ) -> Result<(), String> {
        if attempts.len() > 1 + limit || attempts.len() > 1 + FACTORS.len() {
            return Err("incompatible exhausted tiers".into());
        }
        let mut retries = Vec::new();
        for (tier, (fuel, outcome)) in attempts.iter().enumerate() {
            let factor = if tier == 0 { 1 } else { FACTORS[tier - 1] };
            if self.prepared.rules.fuel.checked_mul(factor) != Some(*fuel)
                || !(outcome == "fuel_exhausted"
                    || tier + 1 == attempts.len() && outcome == "memory_exhausted")
            {
                return Err("invalid suspended fuel receipt".into());
            }
            if tier > 0 {
                retries.push((
                    *fuel,
                    Execution {
                        index: index.into(),
                        outcome: outcome.clone(),
                        value: None,
                    },
                ));
            }
        }
        if !retries.is_empty() {
            let mut ledger = self.ledger.lock().unwrap();
            let saved = ledger.retries.entry(index.to_owned()).or_default();
            if !saved.starts_with(&retries) && !retries.starts_with(saved) {
                return Err("conflicting suspended retries".into());
            }
            if saved.len() < retries.len() {
                *saved = retries;
            }
        }
        Ok(())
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
                || records.len() > FACTORS.len()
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
                    || self.prepared.rules.fuel.checked_mul(FACTORS[j]) != Some(*fuel)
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

#[cfg(test)]
#[test]
fn ordered_fuel_retries_share_only_a_compatible_attempt() {
    use crate::{language::parse, lowering::lower, runtime::Runtime, GUEST};

    fn demand(owner: &ExecutionOwner, index: &str, prefix: usize) -> (Execution, usize) {
        let (answer, calls) = owner.demand_counted(index, tiers(prefix, 0), usize::MAX, |_| {});
        (answer.unwrap(), calls)
    }
    let source = "(program (return (to_bigint (to_control $index))))";
    let mut exe = lower(&parse(source, false).unwrap()).unwrap();
    let mut rt = Runtime::new(GUEST).unwrap();
    let ordinary = rt.owner(source, &[], &exe).unwrap();
    assert_eq!(
        demand(&ordinary, "-8", 100_000).0.outcome,
        "invalid_operation"
    );
    let before = ordinary.stats().fuel_used;
    assert_eq!(
        demand(&ordinary, "8", 100_000).0.value.as_deref(),
        Some("8")
    );
    assert_eq!(ordinary.stats().calls, 2);
    let used = ordinary.stats().fuel_used - before;
    assert!(used > 0);
    exe.rules.fuel = 1;
    let bounded = rt.owner(source, &[], &exe).unwrap();
    for (prefix, calls) in [
        (0, 1),
        (19, 0),
        (20, 1),
        (1_000, 1),
        (100_000, 1),
        (100_001, 0),
    ] {
        assert_eq!(demand(&bounded, "8", prefix).1, calls);
    }
    assert_eq!(bounded.stats().calls, 4);
    assert_eq!(bounded.stats().retries, 3);
    assert_eq!(bounded.execute("8").outcome, "fuel_exhausted");
    assert_eq!(
        bounded
            .attempts("8")
            .iter()
            .map(|(f, _)| *f)
            .collect::<Vec<_>>(),
        [1, 4, 16, 64]
    );

    // Derive an allowance from this guest instead of pinning a compiler cost.
    exe.rules.fuel = used.div_ceil(8);
    let marginal = rt.owner(source, &[], &exe).unwrap();
    assert_eq!(marginal.execute("8").outcome, "fuel_exhausted");
    let (result, _) = demand(&marginal, "8", 1000);
    assert_eq!(result.value.as_deref(), Some("8"));
    assert_eq!(demand(&marginal, "8", 100_000).1, 0);
    assert_eq!(marginal.execute("8").outcome, "fuel_exhausted");
    let bytes = marginal.snapshot().unwrap();
    let fresh = Runtime::new(GUEST)
        .unwrap()
        .owner(source, &[], &exe)
        .unwrap();
    assert!(bounded.import(&bytes).is_err());
    fresh.import(&bytes).unwrap();
    assert_eq!(demand(&fresh, "8", 1000), (result, 0));
    assert_eq!(fresh.execute("8").outcome, "fuel_exhausted");
}
