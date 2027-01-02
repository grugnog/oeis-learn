//! A verification grant is an upper bound. Only actual calls or compatible
//! observations enter the attempt ledger. Visible scoring always uses base.
use super::{reusable, Execution, ExecutionOwner};
use crate::identity;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, HashSet};

const OLD: &str = "execution-ledger/prefix-fuel-v1";
const POLICY: &str = "execution-ledger/sparse-v2";
const THRESHOLDS: [usize; 3] = [20, 1_000, 10_000];
const FACTORS: [u64; 7] = [1, 4, 16, 64, 256, 1_024, 4_096];

pub(crate) fn tiers(prefix: usize, allowance: usize) -> usize {
    THRESHOLDS.partition_point(|n| *n <= prefix) + allowance
}

pub(super) fn valid_limit(base: u64, limit: u64) -> bool {
    base != 0
        && (limit == base
            || FACTORS[1..]
                .iter()
                .chain([128].iter())
                .any(|&factor| base.checked_mul(factor) == Some(limit)))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum GrantPolicy {
    #[serde(rename = "prefix-fuel/v1")]
    V1,
    #[serde(rename = "prefix-fuel/v2")]
    V2,
}

/// Number of current structures, would replace incumbent, membership revision.
/// A missing snapshot is never shorthand for an unsupported entry.
pub type Priority = (u64, bool, u64);

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Grant {
    pub policy: GrantPolicy,
    pub limit: u64,
    pub allowance: usize,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub priority: Option<Priority>,
}

impl Grant {
    pub fn new(
        base: u64,
        policy: GrantPolicy,
        prefix: usize,
        extent: Option<usize>,
        allowance: usize,
        priority: Option<Priority>,
    ) -> Result<Self, String> {
        if allowance > 3 || base == 0 || extent.is_some_and(|n| n <= prefix) {
            return Err("invalid verification grant".into());
        }
        let explicit = FACTORS[tiers(prefix, allowance)];
        let sensitive = policy == GrantPolicy::V2 && (1000..10000).contains(&prefix);
        let priority = priority.filter(|_| policy == GrantPolicy::V2);
        if priority.is_some_and(|(supports, improves, _)| supports == 0 && improves) {
            return Err("inconsistent grant support snapshot".into());
        }
        let factor = if sensitive {
            let (supports, improves, _) = priority.ok_or("missing grant support snapshot")?;
            // Compare integers without computing 10 * (n - prefix).
            if supports == 0 || improves || extent.is_some_and(|n| n - prefix <= n / 10) {
                explicit.max(64)
            } else {
                explicit
            }
        } else if policy == GrantPolicy::V2 && prefix >= 10000 {
            explicit.max(128)
        } else {
            explicit
        };
        let limit = base
            .checked_mul(factor)
            .ok_or("verification grant overflow")?;
        Ok(Self {
            policy,
            limit,
            allowance,
            priority,
        })
    }
}

/// Price sparse observations by the prefix at issue. A compatible earlier
/// answer can have a smaller actual limit than this grant.
#[derive(Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProbeIssue {
    pub prefix: usize,
    pub grant: Grant,
    pub fuel: u64,
}

impl ProbeIssue {
    pub(crate) fn validate(
        &self,
        base: u64,
        extent: Option<usize>,
        allowance: usize,
        ordinal: usize,
        confirmed: usize,
    ) -> Result<(), String> {
        if self.prefix >= ordinal
            || self.prefix > confirmed
            || self.grant.allowance > allowance
            || self.fuel > self.grant.limit
            || !valid_limit(base, self.fuel)
            || self.grant
                != Grant::new(
                    base,
                    self.grant.policy,
                    self.prefix,
                    extent,
                    self.grant.allowance,
                    self.grant.priority,
                )?
        {
            return Err("incompatible sparse grant".into());
        }
        Ok(())
    }
}

/// The source receipt and ordinal identify the exact signed input. Consecutive
/// observations with identical permission and attempt metadata share one run.
/// A second grant on one ordinal records a deliberate retry, not a new prefix.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct GrantRun {
    pub start: usize,
    pub end: usize,
    pub grants: Vec<Grant>,
    /// Number of attempts on a legacy staircase at the activation gap.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub stepped: Option<usize>,
    pub attempts: Vec<(u64, String)>,
}

impl GrantRun {
    pub(crate) fn validate(
        &self,
        base: u64,
        extent: Option<usize>,
        allowance: usize,
        terminal: Option<&str>,
    ) -> Result<(), String> {
        let invalid = "inconsistent verification grant or attempt";
        if self.start >= self.end
            || self.grants.is_empty()
            || self.grants.len() > 8
            || self.grants[0].allowance > 3
            || (self.grants.len() > 1 || self.stepped.is_some()) && self.end - self.start != 1
            || self.stepped.is_some_and(|n| {
                n == 0
                    || n > self.attempts.len()
                    || n > 1 + tiers(self.start, self.grants[0].allowance)
            })
            || terminal.is_some_and(|status| !matches!(status, "value" | "invalid_operation"))
        {
            return Err(invalid.into());
        }
        let mut previous = 0;
        let mut policy = None;
        for grant in &self.grants {
            let transition = policy == Some(GrantPolicy::V1) && grant.policy == GrantPolicy::V2;
            if grant.allowance > allowance
                || grant.limit < previous
                || grant.limit == previous && !transition
                || policy == Some(GrantPolicy::V2) && grant.policy != GrantPolicy::V2
            {
                return Err(invalid.into());
            }
            for p in [self.start, self.end - 1] {
                if *grant
                    != Grant::new(
                        base,
                        grant.policy,
                        p,
                        extent,
                        grant.allowance,
                        grant.priority,
                    )?
                {
                    return Err(invalid.into());
                }
            }
            previous = grant.limit;
            policy = Some(grant.policy);
        }
        let mut last = 0;
        for (i, (fuel, status)) in self.attempts.iter().enumerate() {
            let final_answer = terminal.filter(|_| i + 1 == self.attempts.len());
            // Nonterminal direct attempts must consume an actual grant.
            // A smaller definitive cache hit can end an authorized attempt,
            // but cannot create a missing lower exhaustion or staircase.
            if i < self.stepped.unwrap_or(0) {
                if status != "fuel_exhausted" || base.checked_mul(FACTORS[i]) != Some(*fuel) {
                    return Err(invalid.into());
                }
            } else if final_answer.is_none() && !self.grants.iter().any(|g| g.limit == *fuel) {
                return Err(invalid.into());
            }
            if *fuel <= last
                || *fuel > previous
                || !valid_limit(base, *fuel)
                || final_answer.is_some_and(|s| s != status)
                || final_answer.is_none()
                    && status != "fuel_exhausted"
                    && !(terminal.is_none()
                        && i + 1 == self.attempts.len()
                        && status == "memory_exhausted")
            {
                return Err(invalid.into());
            }
            last = *fuel;
        }
        if terminal.is_some() && self.attempts.is_empty() {
            return Err(invalid.into());
        }
        Ok(())
    }
}

/// The charge is physical, once per invocation. A cache hit spends no fuel.
#[derive(Clone)]
pub struct Attempt {
    pub answer: Execution,
    pub fuel: u64,
    pub used: u64,
    pub called: bool,
}

type Retry = (String, Vec<(u64, Execution)>);

impl ExecutionOwner {
    pub fn pinned_indices(&self) -> HashSet<String> {
        let ledger = self.ledger.lock().unwrap();
        ledger
            .results
            .keys()
            .chain(ledger.retries.keys())
            .cloned()
            .collect()
    }

    pub fn base_fuel(&self) -> u64 {
        self.prepared.rules.fuel
    }

    pub fn attempts(&self, index: &str) -> Vec<(u64, Execution)> {
        let ledger = self.ledger.lock().unwrap();
        ledger
            .results
            .get(index)
            .cloned()
            .map(|v| (self.base_fuel(), v))
            .into_iter()
            .chain(
                ledger
                    .retries
                    .get(index)
                    .into_iter()
                    .flatten()
                    .map(|(f, a)| (*f, a.clone())),
            )
            .collect()
    }

    /// The guest cannot observe the store's fuel. For identical memory and
    /// binding a completed smaller execution reaches exactly the same answer.
    /// A larger success is never evidence for an untested smaller budget.
    pub fn verify_at(&self, index: &str, limit: u64, allowed: bool) -> Option<Attempt> {
        self.at_limit(index, limit, allowed, true)
    }

    pub(crate) fn at_limit(
        &self,
        index: &str,
        limit: u64,
        allowed: bool,
        lower: bool,
    ) -> Option<Attempt> {
        self.at_limit_for(index, limit, allowed, lower, None)
    }

    pub(crate) fn at_limit_for(
        &self,
        index: &str,
        limit: u64,
        allowed: bool,
        lower: bool,
        purpose: Option<&'static str>,
    ) -> Option<Attempt> {
        let base = self.base_fuel();
        if identity::decimal(index).is_err() || !valid_limit(base, limit) {
            return None;
        }
        let mut ledger = self.ledger.lock().unwrap();
        let compatible = |f: u64, a: &Execution| {
            f == limit
                || (lower
                    && f < limit
                    && matches!(a.outcome.as_str(), "value" | "invalid_operation"))
        };
        let cached = ledger
            .results
            .get(index)
            .filter(|a| compatible(base, a))
            .map(|a| (base, a))
            .or_else(|| {
                ledger
                    .retries
                    .get(index)?
                    .range(..=limit)
                    .find(|(f, a)| compatible(**f, a))
                    .map(|(f, a)| (*f, a))
            })
            .map(|(f, a)| (f, a.clone()))
            .or_else(|| self.page_answer(&mut ledger, index, base, limit, lower));
        let attempt = if let Some((fuel, answer)) = cached {
            ledger.stats.hits += 1;
            return Some(Attempt {
                fuel,
                answer,
                called: false,
                used: 0,
            });
        } else if allowed {
            let (answer, used, called) = self.invoke(&mut ledger, index, limit);
            if called {
                ledger.trace_call(self.identity(), &answer, limit, used, purpose);
            }
            let retry = ledger.results.contains_key(index) || ledger.retries.contains_key(index);
            ledger.stats.calls += u64::from(called);
            ledger.stats.retries += u64::from(called && retry);
            ledger.stats.fuel_used = ledger.stats.fuel_used.saturating_add(used);
            Attempt {
                answer,
                fuel: limit,
                used,
                called,
            }
        } else {
            return None;
        };
        if !reusable(&attempt.answer) {
            ledger.stats.interrupted += 1;
            *ledger.interruptions.entry(index.into()).or_default() += 1;
        } else if limit == base {
            ledger.results.insert(index.into(), attempt.answer.clone());
        } else {
            ledger
                .retries
                .entry(index.into())
                .or_default()
                .insert(limit, attempt.answer.clone());
        }
        Some(attempt)
    }

    /// Retain the historical staircase for exact replay and inherited claims.
    #[cfg(any(feature = "pyo3", test))]
    pub(crate) fn demand_counted(
        &self,
        index: &str,
        tiers: usize,
        limit: usize,
        charge: impl FnMut(u64),
    ) -> (Option<Execution>, usize) {
        self.demand_until(index, tiers, limit, None, charge)
    }

    /// Interrupted legacy work still uses its original staircase. Stop
    /// before the next invocation even if it would be at the same ordinal.
    pub(crate) fn demand_until(
        &self,
        index: &str,
        tiers: usize,
        limit: usize,
        turn: Option<(std::time::Instant, std::time::Duration)>,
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
            charge(self.base_fuel());
        }
        for factor in FACTORS[1..].iter().take(tiers) {
            if answer.outcome != "fuel_exhausted" {
                break;
            }
            let Some(fuel) = self.base_fuel().checked_mul(*factor) else {
                break;
            };
            let permitted = count < limit
                && (count == 0 || !turn.is_some_and(|(start, target)| start.elapsed() >= target));
            let Some(result) = self.at_limit(index, fuel, permitted, false) else {
                return (None, count);
            };
            // A restored physical page must also participate in v1 histories.
            if !result.called && reusable(&result.answer) {
                self.ledger
                    .lock()
                    .unwrap()
                    .retries
                    .entry(index.into())
                    .or_default()
                    .insert(fuel, result.answer.clone());
            }
            answer = result.answer;
            if result.called {
                charge(fuel);
                count += 1;
            }
        }
        (Some(answer), count)
    }

    pub(crate) fn restore_exhausted(
        &self,
        index: &str,
        attempts: &[(u64, String)],
        limit: usize,
    ) -> Result<(), String> {
        if attempts.len() > 1 + limit || attempts.len() > FACTORS.len() {
            return Err("incompatible exhausted tiers".into());
        }
        for (tier, (fuel, outcome)) in attempts.iter().enumerate() {
            if self.base_fuel().checked_mul(FACTORS[tier]) != Some(*fuel)
                || !(outcome == "fuel_exhausted"
                    || tier + 1 == attempts.len() && outcome == "memory_exhausted")
            {
                return Err("invalid suspended fuel receipt".into());
            }
        }
        self.restore_limits(index, attempts)
    }

    pub(crate) fn restore_limits(
        &self,
        index: &str,
        attempts: &[(u64, String)],
    ) -> Result<(), String> {
        for (fuel, outcome) in attempts {
            self.restore_attempt(
                *fuel,
                Execution {
                    index: index.into(),
                    outcome: outcome.clone(),
                    value: None,
                },
            )?;
        }
        Ok(())
    }

    pub(crate) fn restore_attempt(&self, fuel: u64, result: Execution) -> Result<(), String> {
        if fuel == self.base_fuel() {
            return self.restore(self.identity(), &[result]);
        }
        if !valid_limit(self.base_fuel(), fuel) || !reusable(&result) {
            return Err("incompatible restored attempt".into());
        }
        let mut ledger = self.ledger.lock().unwrap();
        let saved = ledger.retries.entry(result.index.clone()).or_default();
        if saved.get(&fuel).is_some_and(|old| old != &result) {
            return Err("conflicting suspended attempt".into());
        }
        saved.insert(fuel, result);
        Ok(())
    }

    pub fn snapshot(&self) -> Result<Vec<u8>, String> {
        let ledger = self.ledger.lock().unwrap();
        let base: BTreeMap<_, _> = ledger.results.iter().collect();
        let retries: BTreeMap<_, _> = ledger
            .retries
            .iter()
            .map(|(index, history)| (index, history.iter().collect::<Vec<_>>()))
            .collect();
        let data = serde_json::to_vec(&(
            base.values().collect::<Vec<_>>(),
            retries.into_iter().collect::<Vec<_>>(),
        ))
        .map_err(|e| e.to_string())?;
        identity::encode(POLICY, &[self.identity(), &data])
    }

    /// The caller authenticates the outer segment before importing live values.
    pub fn import(&self, bytes: &[u8]) -> Result<(), String> {
        let (fields, legacy) = match identity::decode(POLICY, bytes) {
            Ok(fields) => (fields, false),
            Err(_) => (identity::decode(OLD, bytes)?, true),
        };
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
            identity::decimal(i)?;
            if !unique.insert(i)
                || records.is_empty()
                || records.len() > FACTORS.len()
                || legacy
                    && (records.len() >= FACTORS.len()
                        || !seen.get(i).is_some_and(|r| r.outcome == "fuel_exhausted"))
            {
                return Err("conflicting retry history".into());
            }
            let mut last = self.base_fuel();
            let mut earlier = seen.get(i).copied().or_else(|| ledger.results.get(i));
            for (j, (fuel, answer)) in records.iter().enumerate() {
                if answer.index != *i
                    || !reusable(answer)
                    || *fuel <= last
                    || earlier.is_some_and(|v| {
                        matches!(v.outcome.as_str(), "value" | "invalid_operation") && v != answer
                    })
                    || !valid_limit(self.base_fuel(), *fuel)
                    || legacy
                        && (self.base_fuel().checked_mul(FACTORS[j + 1]) != Some(*fuel)
                            || j + 1 < records.len() && answer.outcome != "fuel_exhausted")
                    || ledger
                        .retries
                        .get(i)
                        .and_then(|old| old.get(fuel))
                        .is_some_and(|old| old != answer)
                {
                    return Err("invalid fuel receipt".into());
                }
                last = *fuel;
                earlier = Some(answer);
            }
        }
        ledger.stats.restored +=
            rows.len() as u64 + retries.iter().map(|(_, row)| row.len() as u64).sum::<u64>();
        for row in rows {
            ledger.results.insert(row.index.clone(), row);
        }
        for (i, records) in retries {
            ledger.retries.entry(i).or_default().extend(records);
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

#[cfg(test)]
#[test]
fn malformed_import_cannot_overflow_staircase_length() {
    let mut grant = Grant::new(1, GrantPolicy::V1, 20, None, 0, None).unwrap();
    grant.allowance = usize::MAX;
    let run = GrantRun {
        start: 20,
        end: 21,
        grants: vec![grant],
        stepped: Some(1),
        attempts: vec![(1, "fuel_exhausted".into())],
    };
    assert!(run.validate(1, None, 0, None).is_err());
}
