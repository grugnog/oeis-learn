//! Compare frozen behaviors on published indices plus explicitly supported domain inputs.
use crate::{
    catalog::{PublishedSource, SourceReceipt, QUALIFICATION_CAP},
    identity,
    lowering::Lowered,
    runtime::{Execution, ExecutionOwner, Runtime},
};
use dashu_int::IBig;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{collections::BTreeMap, sync::Arc};

#[derive(Serialize)]
pub struct Inputs {
    pub indices: Vec<String>,
    pub published: usize,
    pub supplemental: usize,
    pub domain: String,
    pub source_id: String,
    pub source_context: String,
    pub published_coverage: &'static str,
    pub domain_exhausted: bool,
    pub identity: String,
}
pub fn select_inputs(mut indices: Vec<String>, domain: &str) -> Result<Inputs, String> {
    if !matches!(domain, "finite" | "infinite" | "unknown") {
        return Err("unknown comparison domain".into());
    }
    indices.truncate(QUALIFICATION_CAP);
    let published = indices.len();
    let mut last = None;
    for s in &indices {
        let n: IBig = s.parse().map_err(|_| "invalid comparison index")?;
        if last.as_ref().is_some_and(|p| p >= &n) || n.to_string() != *s {
            return Err("invalid comparison order".into());
        }
        last = Some(n);
    }
    if domain == "infinite" {
        if let Some(mut next) = last {
            while indices.len() < QUALIFICATION_CAP {
                next += IBig::ONE;
                indices.push(next.to_string());
            }
        }
    }
    let bytes = serde_json::to_vec(&("ordered-inputs/v1", domain, published, &indices))
        .map_err(|e| e.to_string())?;
    Ok(Inputs {
        supplemental: indices.len() - published,
        published,
        indices,
        domain: domain.into(),
        source_id: String::new(),
        source_context: String::new(),
        published_coverage: "unknown",
        domain_exhausted: false,
        identity: crate::catalog::hex_digest(&Sha256::digest(bytes)),
    })
}

#[derive(Serialize)]
pub struct Comparison {
    pub disposition: &'static str,
    pub executed: usize,
    pub numeric: usize,
    pub equal_errors: usize,
    pub improvements: usize,
    /// Recovery is provisional until the last input. Preserve it even on a later loss.
    pub recoveries: Vec<Execution>,
    pub stop_reason: &'static str,
    pub first_difference: Option<(Execution, Execution)>,
}

pub fn frozen(
    rt: &mut crate::runtime::Runtime,
    a: &crate::lowering::Lowered,
    b: &crate::lowering::Lowered,
    indices: &[String],
) -> Result<Comparison, String> {
    if a.rules != b.rules {
        return Err("different comparison limits".into());
    }
    let (a, b) = (rt.indexed(a)?, rt.indexed(b)?);
    let (mut left, mut right) = (a.stream(), b.stream());
    Ok(compare(indices, |i| (left(i), right(i))))
}

enum Relation {
    Equal,
    SameInvalid,
    Recovered,
    Unknown(&'static str),
    Different,
}

fn relation(a: &Execution, b: &Execution) -> Relation {
    match (a.outcome.as_str(), b.outcome.as_str()) {
        ("value", "value") if a.value == b.value => Relation::Equal,
        ("invalid_operation", "invalid_operation") => Relation::SameInvalid,
        ("fuel_exhausted" | "memory_exhausted", "value") => Relation::Recovered,
        ("worker_failure", _) | (_, "worker_failure") => Relation::Unknown("worker_failure"),
        ("fuel_exhausted" | "memory_exhausted", "fuel_exhausted" | "memory_exhausted") => {
            Relation::Unknown("dual_exhaustion")
        }
        _ => Relation::Different,
    }
}

pub fn compare(
    indices: &[String],
    mut execute: impl FnMut(&str) -> (Execution, Execution),
) -> Comparison {
    let mut r = Comparison {
        disposition: "inconclusive",
        executed: 0,
        numeric: 0,
        equal_errors: 0,
        improvements: 0,
        recoveries: Vec::new(),
        stop_reason: "missing_inputs",
        first_difference: None,
    };
    for index in indices {
        let (a, b) = execute(index);
        r.executed += 1;
        match relation(&a, &b) {
            Relation::Equal => r.numeric += 1,
            Relation::SameInvalid => r.equal_errors += 1,
            Relation::Recovered => {
                r.improvements += 1;
                r.recoveries.push(b);
            }
            result => {
                if let Relation::Unknown(reason) = result {
                    r.stop_reason = reason;
                } else {
                    r.stop_reason = "difference";
                    r.disposition = "rejected";
                }
                r.first_difference = Some((a, b));
                return r;
            }
        }
    }
    if !indices.is_empty() {
        r.stop_reason = "complete";
        r.disposition = if r.improvements > 0 {
            "improvement"
        } else {
            "agreement"
        };
    }
    r
}

/// Both complete bindings, including executable limits, participate in the
/// comparison identity. Revalidate the lowering before compiling either side.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BoundProgram {
    pub structure: String,
    pub assignment: Vec<String>,
    pub executable: Lowered,
}

impl BoundProgram {
    pub(crate) fn owner(&self, runtime: &mut Runtime) -> Result<Arc<ExecutionOwner>, String> {
        runtime.owner(&self.structure, &self.assignment, &self.executable)
    }
}

#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Side {
    pub binding: String,
    pub matched: usize,
    pub held_out: usize,
    pub first_stop: Option<Execution>,
    pub numeric: usize,
    pub invalid: usize,
    pub exhausted: usize,
    pub digest: String,
}

fn extend(previous: &str, input: &impl Serialize) -> Result<String, String> {
    let bytes = serde_json::to_vec(input).map_err(|e| e.to_string())?;
    let record = identity::encode("pair-observation/v1", &[previous.as_bytes(), &bytes])?;
    identity::digest(&record, None)
}

impl Side {
    fn observe(
        &mut self,
        source: &SourceReceipt,
        expected: &str,
        answer: &Execution,
    ) -> Result<(), String> {
        match answer.outcome.as_str() {
            "value" => self.numeric += 1,
            "invalid_operation" => self.invalid += 1,
            "fuel_exhausted" | "memory_exhausted" => self.exhausted += 1,
            _ => return Err("interrupted pair execution".into()),
        }
        if self.first_stop.is_none() {
            if answer.value.as_deref() == Some(expected) {
                self.matched += 1;
                self.held_out = source.held_out(self.matched);
            } else {
                self.first_stop = Some(answer.clone());
            }
        }
        self.digest = extend(&self.digest, answer)?;
        Ok(())
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Witness {
    pub supplemental: bool,
    /// Zero-based in the indicated input stream.
    pub ordinal: usize,
    pub original: Execution,
    pub replacement: Execution,
}

/// A fuel loss early in a sequence must never hide a semantic error later on.
/// Keep one reproducer per effect and count every affected position, even in
/// rejected or inconclusive windows. A limit is not an invalid operation.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Effect {
    pub count: usize,
    pub first: Witness,
}

pub type Effects = BTreeMap<String, Effect>;

fn effect(a: &Execution, b: &Execution) -> Option<&'static str> {
    Some(match (a.outcome.as_str(), b.outcome.as_str()) {
        ("worker_failure", _) | (_, "worker_failure") => "worker_failure",
        ("value", "value") if a.value != b.value => "numeric_disagreement",
        ("value", "invalid_operation") | ("invalid_operation", "value") => "invalid_change",
        ("fuel_exhausted", "fuel_exhausted") => "dual_fuel",
        ("memory_exhausted", "memory_exhausted") => "dual_memory",
        ("fuel_exhausted", "memory_exhausted") | ("memory_exhausted", "fuel_exhausted") => {
            "mixed_limits"
        }
        ("value", "fuel_exhausted") => "fuel_triggered",
        ("fuel_exhausted", "value") => "fuel_resolved",
        ("value", "memory_exhausted") => "memory_triggered",
        ("memory_exhausted", "value") => "memory_resolved",
        ("invalid_operation", "fuel_exhausted") => "invalid_to_fuel",
        ("invalid_operation", "memory_exhausted") => "invalid_to_memory",
        ("fuel_exhausted", "invalid_operation") => "fuel_to_invalid",
        ("memory_exhausted", "invalid_operation") => "memory_to_invalid",
        _ => return None,
    })
}

pub(crate) fn record_effect(
    effects: &mut Effects,
    a: &Execution,
    b: &Execution,
    supplemental: bool,
    ordinal: usize,
) {
    if let Some(kind) = effect(a, b) {
        let item = effects.entry(kind.to_owned()).or_insert_with(|| Effect {
            count: 0,
            first: Witness {
                supplemental,
                ordinal,
                original: a.clone(),
                replacement: b.clone(),
            },
        });
        item.count += 1;
    }
}

/// Bound the receipt independently of file length and number of disagreements.
/// The source and ordered outcome commitments permit deterministic replay.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PairEvidence {
    pub identity: String,
    pub source: SourceReceipt,
    pub published: usize,
    pub supplemental: usize,
    pub supplemental_digest: String,
    pub original: Side,
    pub replacement: Side,
    pub first_difference: Option<Witness>,
    pub first_inconclusive: Option<Witness>,
    pub first_recovery: Option<Witness>,
    pub effects: Effects,
    pub complete: bool,
    pub disposition: String,
}

impl PairEvidence {
    fn classify(&mut self) {
        self.disposition = if self.effects.contains_key("worker_failure") {
            "inconclusive"
        } else if self.first_difference.is_some() {
            "rejected"
        } else if !self.complete || !self.source.verified_end || self.first_inconclusive.is_some() {
            "inconclusive"
        } else if self
            .first_recovery
            .as_ref()
            .is_some_and(|r| !r.supplemental)
        {
            "improvement"
        } else {
            "agreement"
        }
        .into();
    }

    fn observe(
        &mut self,
        expected: Option<&str>,
        a: Execution,
        b: Execution,
    ) -> Result<(), String> {
        let supplemental = expected.is_none();
        let ordinal = if supplemental {
            self.supplemental
        } else {
            self.published
        };
        record_effect(&mut self.effects, &a, &b, supplemental, ordinal);
        let target = match relation(&a, &b) {
            // Keep completed witnesses in this same slice. Never count an
            // interrupted pair toward the ordered comparison window.
            Relation::Unknown("worker_failure") => return Ok(()),
            Relation::Unknown(_) => Some(&mut self.first_inconclusive),
            Relation::Different => Some(&mut self.first_difference),
            Relation::Recovered => Some(&mut self.first_recovery),
            _ => None,
        };
        if let Some(expected) = expected {
            self.original.observe(&self.source, expected, &a)?;
            self.replacement.observe(&self.source, expected, &b)?;
            self.published += 1;
        } else {
            self.supplemental_digest = extend(&self.supplemental_digest, &(&a, &b))?;
            self.supplemental += 1;
        }
        if let Some(slot) = target {
            if slot.is_none() {
                *slot = Some(Witness {
                    supplemental,
                    ordinal,
                    original: a,
                    replacement: b,
                });
            }
        }
        Ok(())
    }

    fn seal(&self) -> Result<String, String> {
        let bytes = serde_json::to_vec(self).map_err(|e| e.to_string())?;
        identity::digest(&identity::encode("pair-progress/v1", &[&bytes])?, None)
    }
}

pub struct FullWindow {
    source: PublishedSource,
    original: Arc<ExecutionOwner>,
    replacement: Arc<ExecutionOwner>,
    supplemental: Vec<String>,
    state: PairEvidence,
}

fn diagnostic((reason, detail): (&str, String)) -> String {
    format!("{reason}: {detail}")
}

impl FullWindow {
    pub fn new(
        runtime: &mut Runtime,
        mut source: PublishedSource,
        original: &BoundProgram,
        replacement: &BoundProgram,
        policy: &str,
        supplemental: Vec<String>,
    ) -> Result<Self, String> {
        if original.executable.rules != replacement.executable.rules {
            return Err("different comparison limits".into());
        }
        let receipt = source.receipt().clone();
        if policy.is_empty() || receipt.count == 0 {
            return Err("missing comparison policy or inputs".into());
        }
        if !supplemental.is_empty() {
            let last = source.pair(receipt.count - 1).map_err(diagnostic)?.0;
            let mut previous: IBig = last.parse().map_err(|_| "invalid published index")?;
            for input in &supplemental {
                let next: IBig = input.parse().map_err(|_| "invalid supplemental index")?;
                if previous >= next || next.to_string() != *input {
                    return Err("invalid supplemental input order".into());
                }
                previous = next;
            }
        }
        let original = original.owner(runtime)?;
        let replacement = replacement.owner(runtime)?;
        let left = identity::digest(original.identity(), None)?;
        let right = identity::digest(replacement.identity(), None)?;
        let material = serde_json::to_vec(&(&receipt, policy, &left, &right, &supplemental))
            .map_err(|e| e.to_string())?;
        let identity =
            identity::digest(&identity::encode("full-comparison/v1", &[&material])?, None)?;
        let state = PairEvidence {
            identity,
            source: receipt,
            original: Side {
                binding: left,
                ..Side::default()
            },
            replacement: Side {
                binding: right,
                ..Side::default()
            },
            published: 0,
            supplemental: 0,
            supplemental_digest: String::new(),
            first_difference: None,
            first_inconclusive: None,
            first_recovery: None,
            effects: Effects::new(),
            complete: false,
            disposition: "inconclusive".into(),
        };
        Ok(Self {
            source,
            original,
            replacement,
            supplemental,
            state,
        })
    }

    pub fn checkpoint(&self) -> Result<String, String> {
        serde_json::to_string(&(self.state.seal()?, &self.state)).map_err(|e| e.to_string())
    }

    pub fn restore(&mut self, checkpoint: &str) -> Result<(), String> {
        self.state = self.checked(checkpoint)?;
        Ok(())
    }

    /// A completed cache hit needs the same source and pair checks as a
    /// resumed slice. It needs no new guest ownership or writable pages.
    #[cfg(feature = "pyo3")]
    pub(crate) fn completed(&self, checkpoint: &str) -> Result<Option<PairEvidence>, String> {
        let mut saved = self.checked(checkpoint)?;
        saved.classify();
        // A main-entry-only source has a fixed, authenticated window too.
        // Reuse its diagnostic as a veto, never as evidence of a b-file end.
        // Resource or worker uncertainty must still be retried.
        let limited = !saved.source.verified_end && saved.first_inconclusive.is_none();
        Ok((saved.complete && (saved.disposition != "inconclusive" || limited)).then_some(saved))
    }

    fn checked(&self, checkpoint: &str) -> Result<PairEvidence, String> {
        let (seal, saved): (String, PairEvidence) =
            serde_json::from_str(checkpoint).map_err(|e| e.to_string())?;
        self.source.verify_current().map_err(diagnostic)?;
        if self.state.published != 0
            || self.state.identity != saved.identity
            || self.state.source != saved.source
            || self.state.original.binding != saved.original.binding
            || self.state.replacement.binding != saved.replacement.binding
            || saved.published > saved.source.count
            || saved.supplemental > self.supplemental.len()
            || saved.supplemental != 0 && saved.published != saved.source.count
            || saved.complete
                != (saved.published == saved.source.count
                    && saved.supplemental == self.supplemental.len())
            || saved.seal()? != seal
        {
            return Err("incompatible comparison checkpoint".into());
        }
        Ok(saved)
    }

    /// A shared wrong prediction stops neither side of a differential check.
    /// Commit the slice only after the original has remained current throughout.
    pub fn advance(&mut self, limit: usize) -> Result<&PairEvidence, String> {
        if limit == 0 {
            return Err("empty comparison allowance".into());
        }
        self.source.verify_current().map_err(diagnostic)?;
        let mut next = self.state.clone();
        let right = &self.replacement;
        let left = &self.original;
        right.with_pages(Some(left), || {
            for _ in 0..limit {
                if next.effects.contains_key("worker_failure") {
                    break;
                }
                let (index, value) = if next.published < next.source.count {
                    let (i, value) = self
                        .source
                        .pinned_pair(next.published)
                        .map_err(diagnostic)?;
                    (i, Some(value))
                } else if let Some(i) = self.supplemental.get(next.supplemental) {
                    (i.clone(), None)
                } else {
                    break;
                };
                next.observe(
                    value.as_deref(),
                    left.compare(&index, right),
                    right.compare(&index, right),
                )?;
            }
            Ok(())
        })?;
        self.source.verify_current().map_err(diagnostic)?;
        next.complete =
            next.published == next.source.count && next.supplemental == self.supplemental.len();
        next.classify();
        self.state = next;
        Ok(&self.state)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn independent_effects_keep_counts_and_late_validation_errors() {
        let mut effects = Effects::new();
        for (i, (l, r)) in [
            ("value", "fuel_exhausted"),
            ("fuel_exhausted", "value"),
            ("value", "fuel_exhausted"),
            ("fuel_exhausted", "fuel_exhausted"),
            ("memory_exhausted", "value"),
            ("invalid_operation", "value"),
            ("value", "invalid_operation"),
            ("value", "value"),
            ("worker_failure", "value"),
        ]
        .into_iter()
        .enumerate()
        {
            let answer = |outcome: &str, n: &str| Execution {
                index: i.to_string(),
                outcome: outcome.into(),
                value: (outcome == "value").then(|| n.to_owned()),
            };
            record_effect(&mut effects, &answer(l, "1"), &answer(r, "2"), false, i);
        }
        assert_eq!(effects["fuel_triggered"].count, 2);
        assert_eq!(effects["fuel_triggered"].first.ordinal, 0);
        assert_eq!(effects["fuel_resolved"].count, 1);
        assert_eq!(effects["dual_fuel"].count, 1);
        assert_eq!(effects["memory_resolved"].count, 1);
        assert_eq!(effects["invalid_change"].count, 2);
        assert_eq!(effects["numeric_disagreement"].first.ordinal, 7);
        assert_eq!(effects["worker_failure"].first.ordinal, 8);
    }
}
