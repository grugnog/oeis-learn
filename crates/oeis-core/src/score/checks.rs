//! Verifier-only, ordered stream merge for one frozen evaluation.
//! A shared execution can advance several different source ordinals. Only
//! each recipient's own authenticated value can confirm its next pair.
mod grants;
use super::FirstFailure;
use crate::runtime::{Grant, GrantPolicy, GrantRun, Priority, ProbeIssue};
use crate::{
    catalog::{Catalog, PublishedSource, SourceReceipt, Terms},
    identity,
    runtime::{tiers, Execution, ExecutionOwner},
};
use dashu_int::IBig;
use serde::{Deserialize, Serialize};
use std::time::{Duration, Instant};
use std::{
    collections::{BTreeMap, BTreeSet, HashSet, VecDeque},
    sync::Arc,
};

pub const POLICY: &str = "oeis-original-pairs/v4";
pub const PREFIX_FUEL_V2: &str = "prefix-fuel/v2";
pub const PREFIX_FUEL: &str = "prefix-fuel/v1";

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
    #[serde(default, skip_serializing_if = "Option::is_none")]
    issue: Option<ProbeIssue>,
    #[serde(flatten)]
    observed: Failure,
    matched: bool,
}

impl Observation {
    fn new(ordinal: usize, expected: String, answer: &Execution) -> Self {
        let returned = answer.outcome == "value";
        Self {
            issue: None,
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
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    grants: Vec<GrantRun>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    inherited: Option<usize>,
    // A suspended base attempt is an ordered execution, never a probe.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    base: Option<Execution>,
}

impl Progress {
    fn record_limits(&mut self, attempts: &[(u64, Execution)]) {
        // Replace an earlier suspension at this same ordinal. Its attempts
        // are already the prefix of the newly resolved history.
        if self.retries.last().is_some_and(|r| r.start == self.matched) {
            self.retries.pop();
        }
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
    pub(crate) owner: Arc<ExecutionOwner>,
    requests: BTreeMap<IBig, Vec<Stream>>,
    ready: BTreeMap<String, Verdict>,
    // Streams unavailable at reopen retain their exact authenticated gap.
    unavailable: BTreeMap<String, Progress>,
    probes: VecDeque<(String, usize)>,
    completed: BTreeSet<String>,
    pinned: HashSet<String>,
    suspended: bool,
    pub escalating: bool,
    policy: Option<GrantPolicy>,
    priority: BTreeMap<String, Priority>,
    replay: Option<Vec<GrantRun>>,
    preferred: Option<IBig>,
    pub target: Option<Duration>,
    pub allowance: usize,
    /// Only the coordinator can establish there are no future consumers.
    /// The visible owner's earlier calls remain pinned in either mode.
    pub release_completed: bool,
}

#[derive(Default, Serialize)]
pub struct Delta {
    pub checks: BTreeMap<String, Verdict>,
    pub beneficiaries: BTreeSet<String>,
    grants: BTreeMap<String, Vec<GrantRun>>,
    inherited: BTreeMap<String, usize>,
    pub pending: BTreeMap<String, usize>,
    pub positions: usize,
    pub pairs: usize,
    pub calls: u64,
    pub new_calls: usize,
    pub speculative_calls: usize,
    /// New probes and escalation attempts in this slice. Receipt histories
    /// can span many slices and can be shared by several recipients.
    pub observations: BTreeMap<String, usize>,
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
    #[serde(default, skip_serializing_if = "is_zero")]
    allowance: usize,
    release_completed: bool,
    pending: BTreeMap<String, Progress>,
    ready: BTreeMap<String, Verdict>,
    // Streams unavailable at reopen retain their exact authenticated gap.
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    unavailable: BTreeMap<String, Progress>,
    probes: VecDeque<(String, usize)>,
    completed: BTreeSet<String>,
}

fn is_zero(value: &usize) -> bool {
    *value == 0
}

#[cfg(feature = "pyo3")]
pub(crate) type ServiceCursor = (String, usize, Option<usize>, String);

/// Split only live cursors produced at a verifier yield. Unavailable
/// streams and final results have a different owner (gaps or publication).
#[cfg(feature = "pyo3")]
pub(crate) fn split_cursors(binding: &[u8], raw: &str) -> Result<Vec<ServiceCursor>, String> {
    let mut state = Checkpoint::live(binding, raw)?;
    state.completed.clear();
    let probes = std::mem::take(&mut state.probes);
    let mut out = Vec::with_capacity(state.pending.len());
    for (entry, p) in std::mem::take(&mut state.pending) {
        let depth = p.matched;
        let extent = p.receipt.verified_end.then_some(p.receipt.count);
        state.probes = probes
            .iter()
            .filter(|(e, _)| e == &entry)
            .cloned()
            .collect();
        state.pending.insert(entry.clone(), p);
        out.push((entry, depth, extent, state.seal(binding)?));
        state.pending.clear();
    }
    Ok(out)
}

/// The recipient set is checked a second time against authenticated page
/// membership, prompts and sources in Checks::restore. No pooling of grants.
#[cfg(feature = "pyo3")]
pub(crate) fn merge_cursors(binding: &[u8], inputs: Vec<String>) -> Result<String, String> {
    let mut inputs = inputs.into_iter();
    let mut state = Checkpoint::live(binding, &inputs.next().ok_or("empty verifier batch")?)?;
    if state.pending.len() != 1 {
        return Err("expected one pending recipient".into());
    }
    for raw in inputs {
        let mut other = Checkpoint::live(binding, &raw)?;
        if other.pending.len() != 1
            || other.allowance != state.allowance
            || other.escalating != state.escalating
            || other.release_completed != state.release_completed
            || !other.completed.is_empty()
        {
            return Err("incompatible verifier batch".into());
        }
        let (entry, progress) = other.pending.pop_first().unwrap();
        if state.pending.insert(entry, progress).is_some() {
            return Err("duplicate pending recipient".into());
        }
        state.probes.append(&mut other.probes);
    }
    state.seal(binding)
}

impl Checkpoint {
    #[cfg(feature = "pyo3")]
    fn live(binding: &[u8], raw: &str) -> Result<Self, String> {
        let (digest, state): (String, Self) =
            serde_json::from_str(raw).map_err(|e| e.to_string())?;
        if state.policy != POLICY
            || state.digest(binding)? != digest
            || state.suspended
            || !state.ready.is_empty()
            || !state.unavailable.is_empty()
            || state
                .probes
                .iter()
                .any(|(e, _)| !state.pending.contains_key(e))
        {
            return Err("incompatible verification checkpoint".into());
        }
        Ok(state)
    }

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
) -> Result<(usize, Option<String>), String> {
    #[derive(Deserialize)]
    #[serde(untagged, deny_unknown_fields)]
    enum History {
        Legacy(Vec<Retry>),
        Direct {
            retries: Vec<Retry>,
            grants: Vec<GrantRun>,
            inherited: Option<usize>,
        },
    }
    let fields = identity::decode("binding/v1", binding)?;
    if !receipt.verified_end || matched == 0 {
        return Ok((matched, None));
    }
    let history: History = serde_json::from_str(attempts).map_err(|e| e.to_string())?;
    let (mut retries, mut grants, inherited) = match history {
        History::Legacy(retries) => (retries, Vec::new(), None),
        History::Direct {
            retries,
            grants,
            inherited,
        } => (retries, grants, inherited),
    };
    let mut usable = matched;
    if !grants.is_empty() {
        let [.., fuel, _memory] = fields.as_slice() else {
            return Err("missing binding fuel".into());
        };
        let fuel = u64::from_be_bytes((*fuel).try_into().map_err(|_| "invalid binding fuel")?);
        for run in &mut grants {
            if run.start >= usable {
                break;
            }
            run.end = run.end.min(usable);
            if run.end <= run.start || run.grants.is_empty() {
                return Err("invalid imported grant range".into());
            }
            // An operator grant never authorizes a fresh lease. A changed
            // extent can also move the near-end threshold inside a run.
            let compatible = |ordinal| {
                run.grants.iter().all(|g| {
                    g.allowance == 0
                        && Grant::new(fuel, g.policy, ordinal, Some(receipt.count), 0, g.priority)
                            .is_ok_and(|current| *g == current)
                })
            };
            if !compatible(run.start) {
                usable = run.start;
                break;
            }
            if !compatible(run.end - 1) {
                // Limits are monotone within a fixed support snapshot.
                let mut lo = run.start;
                usable = run.end - 1;
                while usable - lo > 1 {
                    let mid = lo + (usable - lo) / 2;
                    if compatible(mid) {
                        lo = mid;
                    } else {
                        usable = mid;
                    }
                }
                break;
            }
        }
    }
    let matched = usable.min(receipt.count.saturating_sub(1));
    if matched == 0 {
        return Ok((usable, None));
    }
    retries.retain_mut(|r| {
        r.end = r.end.min(matched);
        r.start < r.end
    });
    grants.retain_mut(|r| {
        r.end = r.end.min(matched);
        r.start < r.end
    });
    let inherited = inherited.filter(|_| !grants.is_empty());
    let progress = Progress {
        receipt: receipt.clone(),
        matched,
        held_out: receipt.held_out(matched),
        sparse: Vec::new(),
        grants,
        inherited,
        base: None,
        retries,
    };
    let state = Checkpoint {
        policy: POLICY.into(),
        suspended: false,
        escalating: true,
        allowance: 0,
        release_completed: false,
        pending: BTreeMap::from([(receipt.entry.clone(), progress)]),
        ready: BTreeMap::new(),
        unavailable: BTreeMap::new(),
        probes: VecDeque::new(),
        completed: BTreeSet::new(),
    };
    Ok((usable, Some(state.seal(binding)?)))
}

impl Checks {
    pub fn new(
        owner: Arc<ExecutionOwner>,
        catalog: &Catalog,
        recipients: BTreeMap<String, Terms>,
    ) -> Self {
        let mut this = Self {
            pinned: owner.pinned_indices(),
            policy: None,
            priority: BTreeMap::new(),
            preferred: None,
            replay: None,
            target: None,
            owner,
            requests: BTreeMap::new(),
            ready: BTreeMap::new(),
            unavailable: BTreeMap::new(),
            probes: VecDeque::new(),
            completed: BTreeSet::new(),
            suspended: false,
            escalating: false,
            allowance: 0,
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
                            grants: Vec::new(),
                            inherited: None,
                            base: None,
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

    pub fn prefer(&mut self, entry: &str) -> Result<(), String> {
        if let Some((key, streams)) = self
            .requests
            .iter_mut()
            .find(|(_, s)| s.iter().any(|s| s.entry() == entry))
        {
            let at = streams.iter().position(|s| s.entry() == entry).unwrap();
            streams.swap(0, at);
            self.preferred = Some(key.clone());
        } else if !self.ready.contains_key(entry) {
            return Err("unknown preferred recipient".into());
        }
        Ok(())
    }

    pub fn has_grants(&self) -> bool {
        self.policy.is_some()
    }

    pub fn is_suspended(&self) -> bool {
        self.suspended
    }

    /// Keep only the affected recipient from the last acknowledged handoff.
    /// A late source change must discard this slice, including tentative probes.
    #[cfg(feature = "pyo3")]
    pub fn suspend_from(&self, saved: &str, entry: &str) -> Result<(String, usize), String> {
        let (digest, mut state): (String, Checkpoint) =
            serde_json::from_str(saved).map_err(|e| e.to_string())?;
        if state.policy != POLICY || state.digest(self.owner.identity())? != digest {
            return Err("incompatible verification checkpoint".into());
        }
        state.pending.retain(|e, _| e == entry);
        state.unavailable.retain(|e, _| e == entry);
        state.ready.retain(|e, _| e == entry);
        state.probes.retain(|(e, _)| e == entry);
        state.completed.clear();
        state.suspended = true;
        let prefix = state
            .pending
            .get(entry)
            .or_else(|| state.unavailable.get(entry));
        let matched = prefix.map_or(0, |p| p.matched);
        Ok((state.seal(self.owner.identity())?, matched))
    }

    pub fn checkpoint(&self) -> Result<String, String> {
        let mut pending = BTreeMap::new();
        for stream in self.requests.values().flatten() {
            // The cursor describes the earlier authenticated source. Reopen
            // each stream independently if its file moved after this slice.
            pending.insert(stream.entry().into(), stream.progress.clone());
        }
        let state = Checkpoint {
            policy: POLICY.into(),
            suspended: self.suspended,
            escalating: self.escalating,
            allowance: self.allowance,
            release_completed: self.release_completed,
            pending,
            ready: self.ready.clone(),
            unavailable: self.unavailable.clone(),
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
        if state.allowance > 3 {
            return Err("invalid verifier allowance".into());
        }
        recipients.retain(|entry, _| !state.completed.contains(entry));
        if recipients.len() != state.pending.len() + state.ready.len()
            || !recipients
                .keys()
                .all(|e| state.pending.contains_key(e) || state.ready.contains_key(e))
        {
            return Err("missing pending recipient".into());
        }
        let mut this = Self::new(owner, catalog, recipients);
        this.suspended = state.suspended;
        this.escalating = state.escalating;
        this.allowance = state.allowance;
        this.release_completed = state.release_completed;
        this.completed = state.completed;
        state.pending.append(&mut state.unavailable);
        // Older sealed cursors can describe an interrupted probe. It supplied
        // no evidence. Retry it only if it is still ahead of ordered coverage.
        for (entry, progress) in &mut state.pending {
            progress.sparse.retain(|sample| {
                if sample.observed.pair.error.as_deref() != Some("worker_failure") {
                    return true;
                }
                if sample.observed.ordinal > progress.matched {
                    state
                        .probes
                        .push_back((entry.clone(), sample.observed.ordinal));
                }
                false
            });
        }
        for (entry, verdict) in &mut this.ready {
            if let Some(progress) = state.pending.remove(entry) {
                *verdict = progress.verdict(&verdict.stop_reason);
                this.unavailable.insert(entry.clone(), progress);
            }
        }
        let mut sparse = Vec::new();
        let mut exhausted = Vec::new();
        'streams: for mut stream in std::mem::take(&mut this.requests).into_values().flatten() {
            let Some(mut p) = state.pending.remove(stream.entry()) else {
                // The pinned file has returned after an initial open failure.
                if !state.ready.contains_key(stream.entry()) {
                    return Err("unexpected recipient".into());
                }
                this.request(stream);
                continue;
            };
            // Pre-observer checkpoints carry the same full source and
            // authenticated metadata. Rebuild only this derived index.
            if p.receipt.next_unpublished.is_none() {
                p.receipt.next_unpublished = stream.source.receipt().next_unpublished.clone();
            }
            if p.receipt != *stream.source.receipt() {
                this.block(p, "source_conflict");
                continue;
            }
            if p.matched >= p.receipt.count || p.held_out != p.receipt.held_out(p.matched) {
                return Err("incompatible source or prefix".into());
            }
            let mut restored = Vec::new();
            for sample in &p.sparse {
                let ordinal = sample.observed.ordinal;
                let (index, expected) = match stream.source.pinned_pair(ordinal) {
                    Ok(pair) => pair,
                    Err((reason, _)) => {
                        this.block(p, reason);
                        continue 'streams;
                    }
                };
                let answer = sample.answer();
                let mut verified = Observation::new(ordinal, expected, &answer);
                verified.issue = sample.issue;
                if let Some(issue) = sample.issue {
                    issue.validate(
                        this.owner.base_fuel(),
                        p.extent(),
                        this.allowance,
                        ordinal,
                        p.matched,
                    )?;
                }
                if answer.index != index
                    || sample != &verified
                    || ordinal < p.matched && sample.disproves()
                {
                    return Err("conflicting sparse observation".into());
                }
                if ordinal >= p.matched {
                    if let Some(issue) = sample.issue {
                        this.owner.restore_attempt(issue.fuel, answer)?;
                    } else {
                        restored.push(answer);
                    }
                }
            }
            stream.head = match stream.source.pinned_pair(p.matched) {
                Ok(pair) => pair,
                Err((reason, _)) => {
                    this.block(p, reason);
                    continue;
                }
            };
            sparse.extend(restored);
            if let Some(base) = p.base.clone() {
                if base.index != stream.head.0 {
                    return Err("wrong suspended index".into());
                }
                sparse.push(base);
            }
            if let Some(retry) = p.retries.last().filter(|r| r.start == p.matched) {
                let prefix = if this.escalating { p.matched } else { 0 };
                exhausted.push((
                    stream.head.0.clone(),
                    retry.attempts.clone(),
                    tiers(prefix, this.allowance),
                ));
            }
            p.validate_grants(this.owner.base_fuel(), this.allowance)?;
            if let Some(open) = p.grants.last().filter(|r| r.start == p.matched) {
                this.owner.restore_limits(&stream.head.0, &open.attempts)?;
            }
            if let Some(grant) = p.grants.last().and_then(|r| r.grants.last()) {
                this.policy = Some(grant.policy);
                if let Some(snapshot) = grant.priority {
                    this.priority.insert(stream.entry().to_string(), snapshot);
                }
            }
            stream.progress = p;
            this.request(stream);
        }
        if !state.pending.is_empty() {
            return Err("missing pending recipient".into());
        }
        for (entry, ordinal) in state.probes {
            if this.ready.contains_key(&entry) {
                this.probes.push_back((entry, ordinal));
            } else {
                this.probe(&entry, ordinal)?;
            }
        }
        this.owner.restore(this.owner.identity(), &sparse)?;
        for (index, attempts, limit) in exhausted {
            this.owner.restore_exhausted(&index, &attempts, limit)?;
        }
        Ok(this)
    }

    fn block(&mut self, progress: Progress, reason: &str) {
        let entry = progress.receipt.entry.clone();
        self.ready.insert(entry.clone(), progress.verdict(reason));
        self.unavailable.insert(entry, progress);
    }

    /// Audit a sparse observation at its original prefix and actual limit,
    /// including a smaller compatible answer originally paid by a sibling.
    #[cfg(feature = "pyo3")]
    pub(crate) fn replay_probe(&mut self, entry: &str, raw: &str) -> Result<(), String> {
        let sample: Observation = serde_json::from_str(raw).map_err(|e| e.to_string())?;
        let issue = sample.issue;
        let ordinal = sample.observed.ordinal;
        let stream = self
            .requests
            .values_mut()
            .flatten()
            .find(|s| s.entry() == entry)
            .ok_or("missing replay recipient")?;
        let p = &mut stream.progress;
        if self.replay.is_none()
            || p.matched != issue.map_or(0, |v| v.prefix)
            || ordinal == 0
            || ordinal >= p.receipt.count
            || p.sparse.iter().any(|v| {
                v.observed.ordinal == ordinal || (v.observed.ordinal < ordinal && v.disproves())
            })
        {
            return Err("incompatible sparse replay".into());
        }
        if let Some(issue) = issue {
            issue.validate(
                self.owner.base_fuel(),
                p.extent(),
                self.allowance,
                ordinal,
                p.matched,
            )?;
        }
        let (index, expected) = stream
            .source
            .pair(ordinal)
            .map_err(|(reason, _)| reason.to_string())?;
        let attempt = self
            .owner
            .at_limit_for(
                &index,
                issue.map_or(self.owner.base_fuel(), |v| v.fuel),
                true,
                false,
                Some("probe"),
            )
            .ok_or("missing sparse replay attempt")?;
        let mut observed = Observation::new(ordinal, expected, &attempt.answer);
        observed.issue = issue;
        p.sparse.push(observed);
        Ok(())
    }

    /// Inspect a previously paid answer. Never convert a miss, an outdated
    /// source, an unearned allowance or another binding into new execution.
    pub fn probe_compatible(&mut self, entry: &str, ordinal: usize) -> Result<bool, String> {
        let stream = self
            .requests
            .values_mut()
            .flatten()
            .find(|s| s.entry() == entry)
            .ok_or("missing pending recipient")?;
        let p = &mut stream.progress;
        if ordinal <= p.matched
            || ordinal >= p.receipt.count
            || p.sparse.iter().any(|v| {
                v.observed.ordinal == ordinal || (v.observed.ordinal < ordinal && v.disproves())
            })
        {
            return Ok(false);
        }
        let Ok((index, expected)) = stream.source.pair(ordinal) else {
            return Ok(false);
        };
        let base = self.owner.base_fuel();
        let grant = match self.policy {
            Some(policy) => Some(Grant::new(
                base,
                policy,
                p.matched,
                p.extent(),
                self.allowance,
                self.priority.get(entry).copied(),
            )?),
            None => None,
        };
        let Some(attempt) = self
            .owner
            .verify_at(&index, grant.map_or(base, |g| g.limit), false)
        else {
            return Ok(false);
        };
        let mut sample = Observation::new(ordinal, expected, &attempt.answer);
        sample.issue = grant.map(|grant| ProbeIssue {
            prefix: p.matched,
            grant,
            fuel: attempt.fuel,
        });
        p.sparse.push(sample);
        self.probes.retain(|(e, i)| e != entry || *i != ordinal);
        Ok(true)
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
            let Some((key, streams, position)) =
                self.requests.iter_mut().find_map(|(key, streams)| {
                    let position = streams.iter().position(|s| s.entry() == entry)?;
                    Some((key, streams, position))
                })
            else {
                continue;
            };
            let stream = &mut streams[position];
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
            let p = &stream.progress;
            let (answer, executed, issue) = if let Some(policy) = self.policy {
                let grant = Grant::new(
                    self.owner.base_fuel(),
                    policy,
                    p.matched,
                    p.extent(),
                    self.allowance,
                    self.priority.get(&entry).copied(),
                )
                .expect("validated grant");
                let attempt = self
                    .owner
                    .at_limit_for(&index, grant.limit, true, true, Some("probe"))
                    .unwrap();
                let issue = ProbeIssue {
                    prefix: p.matched,
                    grant,
                    fuel: attempt.fuel,
                };
                (attempt.answer, attempt.called, Some(issue))
            } else {
                let attempt = self
                    .owner
                    .at_limit_for(&index, self.owner.base_fuel(), true, false, Some("probe"))
                    .unwrap();
                (attempt.answer, attempt.called, None)
            };
            delta.beneficiaries.insert(entry.clone());
            delta.speculative_calls += usize::from(executed);
            delta.new_calls += usize::from(executed);
            delta.positions += 1;
            if answer.outcome == "worker_failure" {
                // Park just this recipient. Its successor owns the request,
                // never a speculative failure or a fabricated ordered attempt.
                let stream = streams.remove(position);
                if streams.is_empty() {
                    let key = key.clone();
                    self.requests.remove(&key);
                }
                self.probes.push_front((entry, ordinal));
                let verdict = stream.progress.verdict("worker_failure");
                self.finish(stream, verdict, delta);
                self.probes.pop_front();
                return true;
            }
            let mut sample = Observation::new(ordinal, expected, &answer);
            sample.issue = issue;
            stream.progress.sparse.push(sample);
            delta.pairs += 1;
            *delta.observations.entry("sparse".into()).or_default() += 1;
            return true;
        }
        false
    }

    fn finish(&mut self, stream: Stream, mut verdict: Verdict, delta: &mut Delta) {
        if let Err((reason, _)) = stream.source.verify_current() {
            verdict = stream.progress.verdict(reason);
        }
        let mut progress = stream.progress;
        if matches!(
            verdict.stop_reason.as_str(),
            "fuel_exhausted" | "memory_exhausted" | "worker_failure"
        ) {
            progress.base = self.owner.known(&stream.head.0);
        }
        self.settle(progress, verdict, delta);
    }

    fn settle(&self, progress: Progress, verdict: Verdict, delta: &mut Delta) {
        let entry = progress.receipt.entry.clone();
        if verdict.first_unresolved.is_some() && progress.matched < progress.receipt.count {
            let paused = Checkpoint {
                policy: POLICY.into(),
                suspended: true,
                escalating: self.escalating,
                allowance: self.allowance,
                release_completed: self.release_completed,
                pending: BTreeMap::from([(entry.clone(), progress.clone())]),
                ready: BTreeMap::new(),
                unavailable: BTreeMap::new(),
                probes: self
                    .probes
                    .iter()
                    .filter(|(e, _)| e == &entry)
                    .cloned()
                    .collect(),
                completed: BTreeSet::new(),
            };
            delta.suspended.insert(
                entry.clone(),
                paused
                    .seal(self.owner.identity())
                    .expect("finite, serializable verification checkpoint"),
            );
        }
        if !progress.sparse.is_empty() {
            delta.sparse.insert(entry.clone(), progress.sparse);
        }
        if !progress.retries.is_empty() {
            delta.retries.insert(entry.clone(), progress.retries);
        }
        if !progress.grants.is_empty() {
            delta.grants.insert(entry.clone(), progress.grants);
        }
        if let Some(prefix) = progress.inherited {
            delta.inherited.insert(entry.clone(), prefix);
        }
        delta.receipts.insert(entry.clone(), progress.receipt);
        delta.checks.insert(entry, verdict);
    }

    pub fn advance(&mut self, budget: usize) -> Delta {
        let start = self.target.map(|_| Instant::now());
        self.suspended = false;
        let mut delta = Delta {
            checks: std::mem::take(&mut self.ready),
            ..Delta::default()
        };
        for (entry, progress) in std::mem::take(&mut self.unavailable) {
            let verdict = delta.checks.remove(&entry).expect("unavailable stream");
            self.settle(progress, verdict, &mut delta);
        }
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
        while delta.positions < budget && delta.new_calls < budget {
            if delta.positions > 0
                && start
                    .zip(self.target)
                    .is_some_and(|(s, t)| s.elapsed() >= t)
            {
                *delta.observations.entry("turn_yields".into()).or_default() += 1;
                break;
            }
            if self.speculate(&mut delta) {
                continue;
            }
            let Some((key, streams)) = self
                .preferred
                .take()
                .and_then(|k| self.requests.remove_entry(&k))
                .or_else(|| self.requests.pop_first())
            else {
                break;
            };
            let index = key.to_string();
            delta.positions += 1;
            let initial = delta.new_calls;
            for mut stream in streams {
                let before = delta.new_calls;
                // The target also applies between unequal grants at one
                // signed index. Cheap compatible answers can still advance.
                let limit = if before > initial
                    && start
                        .zip(self.target)
                        .is_some_and(|(s, t)| s.elapsed() >= t)
                {
                    before
                } else {
                    budget
                };
                let Some(answer) =
                    self.ordered(&mut stream, limit, start.zip(self.target), &mut delta)
                else {
                    if before != delta.new_calls {
                        delta.beneficiaries.insert(stream.entry().to_owned());
                    }
                    stream.progress.base = self.owner.known(&index);
                    self.request(stream);
                    continue;
                };
                stream.progress.base = None;
                delta.beneficiaries.insert(stream.entry().to_owned());
                delta.pairs += 1;
                if let Some(verdict) = stream.observe(&answer) {
                    self.finish(stream, verdict, &mut delta);
                } else {
                    self.request(stream);
                }
            }
            // All streams are strictly increasing and the smallest live index
            // just drained. Later consumers can no longer demand this value.
            if self.release_completed
                && !self.pinned.contains(&index)
                && self
                    .requests
                    .first_key_value()
                    .is_none_or(|(k, _)| k > &key)
            {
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
        self.probes
            .retain(|(entry, _)| !self.completed.contains(entry));
        delta.calls = self.owner.stats().calls;
        delta
    }
}
