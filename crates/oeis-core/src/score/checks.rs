//! Verifier-only, ordered stream merge for one frozen evaluation.
//! A shared execution can advance several different source ordinals. Only
//! each recipient's own authenticated value can confirm its next pair.
use super::FirstFailure;
use crate::{
    catalog::{Catalog, Terms},
    runtime::{Execution, ExecutionOwner},
};
use dashu_int::IBig;
use serde::Serialize;
use std::{collections::BTreeMap, ops::Range, sync::Arc};

pub const POLICY: &str = "oeis-original-pairs/v4";

#[derive(Default, Serialize)]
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

#[derive(Serialize)]
struct Failure {
    ordinal: usize,
    #[serde(flatten)]
    pair: FirstFailure,
}

struct Stream {
    entry: String,
    prompt: Range<usize>,
    limited: bool,
    pairs: std::vec::IntoIter<(String, String)>,
    verdict: Verdict,
}

impl Stream {
    fn observe(&mut self, answer: &Execution) -> bool {
        let (index, expected) = self.pairs.next().expect("nonempty verifier stream");
        debug_assert_eq!(answer.index, index);
        let v = &mut self.verdict;
        let ordinal = v.matched;
        v.executed += 1;
        let returned = answer.outcome == "value";
        if returned && answer.value.as_ref() == Some(&expected) {
            v.held_out += usize::from(!self.prompt.contains(&ordinal));
            v.matched += 1;
            if self.pairs.len() > 0 {
                return true;
            }
            v.source_end = !self.limited;
            v.stop_reason = if self.limited {
                "source_limited"
            } else {
                "source_end"
            }
            .into();
            v.eligible = v.source_end && v.matched >= 20 && v.held_out != 0;
            if v.eligible {
                let h = v.held_out as f64;
                v.weight = h / (h + 80.0);
            }
        } else {
            v.stop_reason = if returned {
                "mismatch"
            } else {
                &answer.outcome
            }
            .into();
            if returned || answer.outcome == "invalid_operation" {
                v.first_failure = Some(Failure {
                    ordinal,
                    pair: FirstFailure {
                        index,
                        expected,
                        actual: answer.value.clone(),
                        error: (!returned).then(|| answer.outcome.clone()),
                    },
                });
            } else {
                v.first_unresolved = Some(ordinal);
            }
        }
        false
    }
}

pub struct Checks {
    owner: Arc<ExecutionOwner>,
    requests: BTreeMap<IBig, Vec<Stream>>,
    ready: BTreeMap<String, Verdict>,
}

#[derive(Serialize)]
pub struct Delta {
    pub checks: BTreeMap<String, Verdict>,
    pub pending: BTreeMap<String, usize>,
    pub positions: usize,
    pub calls: u64,
    pub new_calls: usize,
}

impl Checks {
    pub fn new(
        owner: Arc<ExecutionOwner>,
        catalog: &Catalog,
        recipients: BTreeMap<String, Terms>,
    ) -> Self {
        let mut this = Self {
            owner,
            requests: BTreeMap::new(),
            ready: BTreeMap::new(),
        };
        for (entry, prompt) in recipients {
            match catalog.complete_source(&entry, &prompt) {
                Ok(file) => this.request(Stream {
                    entry,
                    prompt: file.prompt_start..file.prompt_start + file.visible_count,
                    limited: file.source_limited,
                    pairs: file.terms.into_iter(),
                    verdict: Verdict {
                        source_id: file.source_id,
                        ..Verdict::default()
                    },
                }),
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
        let index = stream.pairs.as_slice()[0]
            .0
            .parse()
            .expect("authenticated signed index");
        self.requests.entry(index).or_default().push(stream);
    }

    pub fn advance(&mut self, budget: usize) -> Delta {
        let mut positions = 0;
        let mut new_calls = 0;
        while positions < budget {
            let Some((index, streams)) = self.requests.pop_first() else {
                break;
            };
            let (answer, executed) = self.owner.demand(&index.to_string(), true).unwrap();
            new_calls += usize::from(executed);
            positions += 1;
            for mut stream in streams {
                if stream.observe(&answer) {
                    self.request(stream);
                } else {
                    self.ready.insert(stream.entry, stream.verdict);
                }
            }
        }
        let pending = self
            .requests
            .values()
            .flatten()
            .map(|s| (s.entry.clone(), s.verdict.matched))
            .collect();
        Delta {
            positions,
            calls: self.owner.stats().calls,
            new_calls,
            pending,
            checks: std::mem::take(&mut self.ready),
        }
    }
}
