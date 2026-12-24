//! Verifier-only, ordered stream merge for one frozen evaluation.
//! A shared execution can advance several different source ordinals. Only
//! each recipient's own authenticated value can confirm its next pair.
use super::FirstFailure;
use crate::{
    catalog::{Catalog, PublishedSource, SourceReceipt, Terms},
    identity,
    runtime::{Execution, ExecutionOwner},
};
use dashu_int::IBig;
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, BTreeSet, HashSet, VecDeque},
    sync::Arc,
};

pub const POLICY: &str = "oeis-original-pairs/v4";

#[derive(Clone, Default, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Verdict {
    source_id: String,
    matched: usize,
    held_out: usize,
    executed: usize,
    stop_reason: String,
    source_end: bool,
    first_failure: Option<Failure>,
    first_unresolved: Option<usize>,
    eligible: bool,
    weight: f64,
}

#[derive(Clone, Deserialize, Serialize, PartialEq)]
struct Failure {
    ordinal: usize,
    #[serde(flatten)]
    pair: FirstFailure,
}

#[derive(Clone, Deserialize, Serialize, PartialEq)]
struct Observation {
    #[serde(flatten)]
    observed: Failure,
    matched: bool,
}

impl Observation {
    fn new(ordinal: usize, expected: String, answer: &Execution) -> Self {
        let returned = answer.outcome == "value";
        Self {
            matched: returned && answer.value.as_ref() == Some(&expected),
            observed: Failure {
                ordinal,
                pair: FirstFailure {
                    index: answer.index.clone(),
                    expected,
                    actual: answer.value.clone(),
                    error: (!returned).then(|| answer.outcome.clone()),
                },
            },
        }
    }

    fn disproves(&self) -> bool {
        !self.matched
            && matches!(
                self.observed.pair.error.as_deref(),
                None | Some("invalid_operation")
            )
    }

    fn answer(&self) -> Execution {
        let pair = &self.observed.pair;
        Execution {
            index: pair.index.clone(),
            outcome: pair.error.clone().unwrap_or_else(|| "value".into()),
            value: pair.actual.clone(),
        }
    }
}

/// Successful escalations commonly occur in long runs. One range describes
/// the exact limits of all attempts, in order, at every ordinal in the run.
#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Retry {
    start: usize,
    end: usize,
    attempts: Vec<(u64, String)>,
}

#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Progress {
    receipt: SourceReceipt,
    matched: usize,
    held_out: usize,
    sparse: Vec<Observation>,
    retries: Vec<Retry>,
}

impl Progress {
    fn record_limits(&mut self, attempts: &[(u64, Execution)]) {
        if attempts.len() <= 1 {
            return;
        }
        let limits: Vec<_> = attempts
            .iter()
            .map(|(fuel, a)| (*fuel, a.outcome.clone()))
            .collect();
        if let Some(last) = self.retries.last_mut() {
            if last.end == self.matched && last.attempts == limits {
                last.end += 1;
                return;
            }
        }
        self.retries.push(Retry {
            start: self.matched,
            end: self.matched + 1,
            attempts: limits,
        });
    }

    fn verdict(&self, reason: &str) -> Verdict {
        let r = &self.receipt;
        let end = reason == "source_end" && r.verified_end && self.matched == r.count;
        let eligible = end
            && self.matched >= 20
            && self.held_out != 0
            && self.held_out == r.held_out(self.matched)
            && !self.sparse.iter().any(Observation::disproves);
        let h = self.held_out as f64;
        Verdict {
            source_id: r.source_id.clone(),
            matched: self.matched,
            held_out: self.held_out,
            executed: self.matched,
            stop_reason: reason.into(),
            source_end: end,
            eligible,
            weight: if eligible { h / (h + 80.0) } else { 0.0 },
            first_failure: None,
            first_unresolved: (!matches!(reason, "source_end" | "source_limited"))
                .then_some(self.matched),
        }
    }
}

struct Stream {
    source: PublishedSource,
    head: (String, String),
    progress: Progress,
}

impl Stream {
    fn entry(&self) -> &str {
        &self.progress.receipt.entry
    }

    fn observe(&mut self, answer: &Execution) -> Option<Verdict> {
        debug_assert_eq!(answer.index, self.head.0);
        let p = &mut self.progress;
        if answer.outcome == "value" && answer.value.as_ref() == Some(&self.head.1) {
            p.matched += 1;
            p.held_out = p.receipt.held_out(p.matched);
            if p.matched == p.receipt.count {
                return Some(p.verdict(if p.receipt.verified_end {
                    "source_end"
                } else {
                    "source_limited"
                }));
            }
            match self.source.pinned_pair(p.matched) {
                Ok(pair) => self.head = pair,
                Err((reason, _)) => return Some(p.verdict(reason)),
            }
            return None;
        }
        let sample = Observation::new(p.matched, self.head.1.clone(), answer);
        let mut v = p.verdict(sample.observed.pair.error.as_deref().unwrap_or("mismatch"));
        v.executed += 1;
        if sample.disproves() {
            v.first_unresolved = None;
            v.first_failure = Some(sample.observed);
        }
        Some(v)
    }
}

pub struct Checks {
    owner: Arc<ExecutionOwner>,
    requests: BTreeMap<IBig, Vec<Stream>>,
    ready: BTreeMap<String, Verdict>,
    probes: VecDeque<(String, usize)>,
    completed: BTreeSet<String>,
    pinned: HashSet<String>,
    suspended: bool,
    pub escalating: bool,
    /// Only the coordinator can establish there are no future consumers.
    /// The visible owner's earlier calls remain pinned in either mode.
    pub release_completed: bool,
}

#[derive(Default, Serialize)]
pub struct Delta {
    pub checks: BTreeMap<String, Verdict>,
    pub pending: BTreeMap<String, usize>,
    pub positions: usize,
    pub pairs: usize,
    pub calls: u64,
    pub new_calls: usize,
    pub speculative_calls: usize,
    pub receipts: BTreeMap<String, SourceReceipt>,
    pub suspended: BTreeMap<String, String>,
    sparse: BTreeMap<String, Vec<Observation>>,
    retries: BTreeMap<String, Vec<Retry>>,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Checkpoint {
    policy: String,
    suspended: bool,
    escalating: bool,
    release_completed: bool,
    pending: BTreeMap<String, Progress>,
    ready: BTreeMap<String, Verdict>,
    probes: VecDeque<(String, usize)>,
    completed: BTreeSet<String>,
}

impl Checkpoint {
    fn seal(&self, binding: &[u8]) -> Result<String, String> {
        serde_json::to_string(&(self.digest(binding)?, self)).map_err(|e| e.to_string())
    }

    fn digest(&self, binding: &[u8]) -> Result<String, String> {
        let payload = serde_json::to_vec(self).map_err(|e| e.to_string())?;
        identity::digest(
            &identity::encode("recipient-check/v1", &[binding, &payload])?,
            None,
        )
    }
}

/// A prefix imported from an authenticated older receipt proves no fresh
/// termination. Leave at least one ordered comparison for the live verifier,
/// even on a shortened source. Restore rechecks the binding, split and source.
#[cfg(feature = "pyo3")]
pub(crate) fn prefix_checkpoint(
    binding: &[u8],
    receipt: &SourceReceipt,
    matched: usize,
    attempts: &str,
) -> Result<Option<String>, String> {
    identity::decode("binding/v1", binding)?;
    let matched = matched.min(receipt.count.saturating_sub(1));
    if !receipt.verified_end || matched == 0 {
        return Ok(None);
    }
    let mut retries: Vec<Retry> = serde_json::from_str(attempts).map_err(|e| e.to_string())?;
    retries.retain_mut(|r| {
        r.end = r.end.min(matched);
        r.start < r.end
    });
    let progress = Progress {
        receipt: receipt.clone(),
        matched,
        held_out: receipt.held_out(matched),
        sparse: Vec::new(),
        retries,
    };
    let state = Checkpoint {
        policy: POLICY.into(),
        suspended: false,
        escalating: true,
        release_completed: false,
        pending: BTreeMap::from([(receipt.entry.clone(), progress)]),
        ready: BTreeMap::new(),
        probes: VecDeque::new(),
        completed: BTreeSet::new(),
    };
    state.seal(binding).map(Some)
}

impl Checks {
    pub fn new(
        owner: Arc<ExecutionOwner>,
        catalog: &Catalog,
        recipients: BTreeMap<String, Terms>,
    ) -> Self {
        let mut this = Self {
            pinned: owner.pinned_indices(),
            owner,
            requests: BTreeMap::new(),
            ready: BTreeMap::new(),
            probes: VecDeque::new(),
            completed: BTreeSet::new(),
            suspended: false,
            escalating: false,
            release_completed: false,
        };
        for (entry, prompt) in recipients {
            let stream = catalog
                .published_source(&entry, &prompt)
                .and_then(|mut source| {
                    let head = source.pinned_pair(0)?;
                    let receipt = source.receipt().clone();
                    Ok(Stream {
                        source,
                        head,
                        progress: Progress {
                            receipt,
                            matched: 0,
                            held_out: 0,
                            sparse: Vec::new(),
                            retries: Vec::new(),
                        },
                    })
                });
            match stream {
                Ok(stream) => this.request(stream),
                Err((reason, _)) => {
                    let source_id = catalog.source_reference(&entry).unwrap_or_default();
                    this.ready.insert(
                        entry,
                        Verdict {
                            source_id,
                            stop_reason: reason.into(),
                            first_unresolved: Some(0),
                            ..Verdict::default()
                        },
                    );
                }
            }
        }
        this
    }

    fn request(&mut self, stream: Stream) {
        let index = stream.head.0.parse().expect("authenticated signed index");
        self.requests.entry(index).or_default().push(stream);
    }

    pub fn is_suspended(&self) -> bool {
        self.suspended
    }

    pub fn checkpoint(&self) -> Result<String, String> {
        let mut pending = BTreeMap::new();
        for stream in self.requests.values().flatten() {
            stream.source.verify_current().map_err(|(_, d)| d)?;
            pending.insert(stream.entry().into(), stream.progress.clone());
        }
        let state = Checkpoint {
            policy: POLICY.into(),
            suspended: self.suspended,
            escalating: self.escalating,
            release_completed: self.release_completed,
            pending,
            ready: self.ready.clone(),
            probes: self.probes.clone(),
            completed: self.completed.clone(),
        };
        state.seal(self.owner.identity())
    }

    pub fn restore(
        owner: Arc<ExecutionOwner>,
        catalog: &Catalog,
        mut recipients: BTreeMap<String, Terms>,
        checkpoint: &str,
    ) -> Result<Self, String> {
        let (digest, mut state): (String, Checkpoint) =
            serde_json::from_str(checkpoint).map_err(|e| e.to_string())?;
        if state.policy != POLICY || state.digest(owner.identity())? != digest {
            return Err("incompatible verification checkpoint".into());
        }
        recipients.retain(|entry, _| !state.completed.contains(entry));
        let mut this = Self::new(owner, catalog, recipients);
        if this.ready != state.ready {
            return Err("changed source availability at restart".into());
        }
        let mut sparse = Vec::new();
        for mut stream in std::mem::take(&mut this.requests).into_values().flatten() {
            let mut p = state
                .pending
                .remove(stream.entry())
                .ok_or("unexpected recipient")?;
            // Pre-observer checkpoints carry the same full source and
            // authenticated metadata. Rebuild only this derived index.
            if p.receipt.next_unpublished.is_none() {
                p.receipt.next_unpublished = stream.source.receipt().next_unpublished.clone();
            }
            if p.receipt != *stream.source.receipt()
                || p.matched >= p.receipt.count
                || p.held_out != p.receipt.held_out(p.matched)
            {
                return Err("incompatible source or prefix".into());
            }
            for sample in &p.sparse {
                let ordinal = sample.observed.ordinal;
                let (index, expected) = stream.source.pinned_pair(ordinal).map_err(|(_, d)| d)?;
                let answer = sample.answer();
                if answer.index != index || sample != &Observation::new(ordinal, expected, &answer)
                {
                    return Err("conflicting sparse observation".into());
                }
                if ordinal >= p.matched && answer.outcome != "worker_failure" {
                    this.pinned.remove(&index);
                    sparse.push(answer);
                }
            }
            stream.head = stream.source.pinned_pair(p.matched).map_err(|(_, d)| d)?;
            stream.progress = p;
            this.request(stream);
        }
        if !state.pending.is_empty() {
            return Err("missing pending recipient".into());
        }
        this.suspended = state.suspended;
        this.escalating = state.escalating;
        this.release_completed = state.release_completed;
        this.completed = state.completed;
        for (entry, ordinal) in state.probes {
            this.probe(&entry, ordinal)?;
        }
        this.owner.restore(this.owner.identity(), &sparse)?;
        Ok(this)
    }

    /// Queue a bounded verifier-only demand. It consumes the next advance
    /// allowance and cannot advance a prefix until its own turn in order.
    pub fn probe(&mut self, entry: &str, ordinal: usize) -> Result<(), String> {
        let stream = self
            .requests
            .values()
            .flatten()
            .find(|s| s.entry() == entry)
            .ok_or("missing pending recipient")?;
        let p = &stream.progress;
        if ordinal <= p.matched || ordinal >= p.receipt.count {
            return Err("probe outside remaining source".into());
        }
        if p.sparse.iter().any(|v| {
            v.observed.ordinal == ordinal || (v.observed.ordinal < ordinal && v.disproves())
        }) || self.probes.iter().any(|(e, i)| e == entry && *i == ordinal)
        {
            return Ok(());
        }
        self.probes.push_back((entry.into(), ordinal));
        Ok(())
    }

    fn speculate(&mut self, delta: &mut Delta) -> bool {
        while let Some((entry, ordinal)) = self.probes.pop_front() {
            let Some(stream) = self
                .requests
                .values_mut()
                .flatten()
                .find(|s| s.entry() == entry)
            else {
                continue;
            };
            if stream
                .progress
                .sparse
                .iter()
                .any(|v| v.disproves() && v.observed.ordinal <= ordinal)
            {
                continue;
            }
            let Ok((index, expected)) = stream.source.pair(ordinal) else {
                // The ordered source check below handles a missing or replaced object.
                continue;
            };
            let (answer, executed) = self.owner.demand(&index, true).unwrap();
            stream
                .progress
                .sparse
                .push(Observation::new(ordinal, expected, &answer));
            delta.pairs += 1;
            delta.speculative_calls += usize::from(executed);
            delta.new_calls += usize::from(executed);
            delta.positions += 1;
            return true;
        }
        false
    }

    fn finish(&mut self, stream: Stream, mut verdict: Verdict, delta: &mut Delta) {
        if let Err((reason, _)) = stream.source.verify_current() {
            verdict = stream.progress.verdict(reason);
        }
        let entry = stream.entry().to_owned();
        if matches!(
            verdict.stop_reason.as_str(),
            "fuel_exhausted" | "memory_exhausted" | "worker_failure"
        ) {
            // An interrupted invocation is never a reusable observation. Keep
            // a deterministic lower-tier exhaustion across an allowance change.
            let mut progress = stream.progress.clone();
            if let Some(base) = self.owner.known(&stream.head.0) {
                if !progress
                    .sparse
                    .iter()
                    .any(|v| v.observed.ordinal == progress.matched)
                {
                    progress.sparse.push(Observation::new(
                        progress.matched,
                        stream.head.1.clone(),
                        &base,
                    ));
                }
            }
            let paused = Checkpoint {
                policy: POLICY.into(),
                suspended: true,
                escalating: self.escalating,
                release_completed: self.release_completed,
                pending: BTreeMap::from([(entry.clone(), progress)]),
                ready: BTreeMap::new(),
                probes: VecDeque::new(),
                completed: BTreeSet::new(),
            };
            delta.suspended.insert(
                entry.clone(),
                paused
                    .seal(self.owner.identity())
                    .expect("finite, serializable verification checkpoint"),
            );
        }
        if !stream.progress.sparse.is_empty() {
            delta.sparse.insert(entry.clone(), stream.progress.sparse);
        }
        if !stream.progress.retries.is_empty() {
            delta.retries.insert(entry.clone(), stream.progress.retries);
        }
        delta
            .receipts
            .insert(entry.clone(), stream.progress.receipt);
        delta.checks.insert(entry, verdict);
    }

    pub fn advance(&mut self, budget: usize) -> Delta {
        self.suspended = false;
        let mut delta = Delta {
            checks: std::mem::take(&mut self.ready),
            ..Delta::default()
        };
        // Check the current object before consuming prefetched answers.
        for (index, mut streams) in std::mem::take(&mut self.requests) {
            let mut live = Vec::new();
            for stream in streams.drain(..) {
                if let Err((reason, _)) = stream.source.verify_current() {
                    let v = stream.progress.verdict(reason);
                    self.finish(stream, v, &mut delta);
                } else {
                    live.push(stream);
                }
            }
            if !live.is_empty() {
                self.requests.insert(index, live);
            }
        }
        while delta.positions < budget {
            if self.speculate(&mut delta) {
                continue;
            }
            let Some((index, streams)) = self.requests.pop_first() else {
                break;
            };
            let index = index.to_string();
            delta.positions += 1;
            delta.pairs += streams.len();
            let mut answers = BTreeMap::new();
            for mut stream in streams {
                let prefix = if self.escalating {
                    stream.progress.matched
                } else {
                    0
                };
                let (answer, attempts) = answers.entry(prefix).or_insert_with(|| {
                    let (answer, calls) = self.owner.demand_verified(&index, prefix);
                    delta.new_calls += calls;
                    let attempts = if prefix >= 20 {
                        self.owner.attempts(&index)
                    } else {
                        Vec::new()
                    };
                    (answer, attempts)
                });
                stream.progress.record_limits(attempts);
                if let Some(verdict) = stream.observe(answer) {
                    self.finish(stream, verdict, &mut delta);
                } else {
                    self.request(stream);
                }
            }
            // All streams are strictly increasing and the smallest live index
            // just drained. Later consumers can no longer demand this value.
            if self.release_completed && !self.pinned.contains(&index) {
                self.owner.release(&index);
            }
        }
        for stream in self.requests.values().flatten() {
            delta
                .pending
                .insert(stream.entry().into(), stream.progress.matched);
            if !stream.progress.sparse.is_empty() {
                delta
                    .sparse
                    .insert(stream.entry().into(), stream.progress.sparse.clone());
            }
        }
        if self.release_completed && self.requests.is_empty() {
            for index in self.owner.pinned_indices().difference(&self.pinned) {
                self.owner.release(index);
            }
        }
        self.completed.extend(delta.checks.keys().cloned());
        delta.calls = self.owner.stats().calls;
        delta
    }
}
