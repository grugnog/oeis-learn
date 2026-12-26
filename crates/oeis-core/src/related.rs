//! Exhaustive scoring for one saved publication, using exact typed feature keys.
use crate::donors::{features, Feature, Features};
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet};

pub const VERSION: &str = "typed-state-roles/v2";
pub const RANKING: &str = "field-idf-jaccard-rrf/v1";

#[derive(Debug, Default, Serialize, Clone)]
pub struct Scores {
    pub body: f64,
    pub updates: f64,
    pub idf: f64,
    pub weighted: f64,
}

#[derive(Serialize)]
pub struct Witness<'a> {
    pub key: &'a Feature,
    pub query: &'a [String],
    pub donor: &'a [String],
}

#[derive(Default, Serialize)]
pub struct Explanation<'a> {
    pub shared: Vec<Witness<'a>>,
    pub differences: Vec<Witness<'a>>,
}

#[cfg_attr(feature = "pyo3", pyo3::pyclass)]
pub struct RelatedIndex {
    entries: usize,
    programs: BTreeMap<String, Features>,
    frequencies: BTreeMap<Feature, usize>,
}

fn scale(field: &str) -> f64 {
    match field {
        "body" => 5.0,
        "update" => 4.0,
        "dependency" => 3.0,
        "control" | "bound" => 2.0,
        "subtree" => 0.5,
        _ => 1.0,
    }
}

fn union<'a>(a: &'a Features, b: &'a Features) -> BTreeSet<&'a Feature> {
    a.keys().chain(b.keys()).collect()
}

impl RelatedIndex {
    /// One group per verified entry. Bindings stay with their witnesses in the caller.
    pub fn build(by_entry: Vec<Vec<String>>) -> Result<Self, String> {
        let mut programs = BTreeMap::new();
        for source in by_entry.iter().flatten() {
            if !programs.contains_key(source) {
                programs.insert(source.clone(), features(source)?);
            }
        }

        // Count each feature once per entry, even if several structures share it.
        let mut frequencies = BTreeMap::new();
        for structures in &by_entry {
            let keys: BTreeSet<_> = structures.iter().flat_map(|s| programs[s].keys()).collect();
            for key in keys {
                *frequencies.entry(key.clone()).or_default() += 1;
            }
        }
        Ok(Self {
            entries: by_entry.len(),
            programs,
            frequencies,
        })
    }

    pub fn frequency(&self, feature: &Feature) -> usize {
        self.frequencies.get(feature).copied().unwrap_or_default()
    }

    fn score(&self, a: &Features, b: &Features) -> Scores {
        let mut num = [0.0f64; 4];
        let mut den = [0.0f64; 4];
        // Exact key order also fixes floating point accumulation order.
        for key in union(a, b) {
            let idf = 1.0 + ((1 + self.entries) as f64 / (1 + self.frequency(key)) as f64).ln();
            let weights = [
                f64::from(key.view == "literal" && key.field == "body"),
                f64::from(key.view == "literal" && key.field == "update"),
                idf,
                idf * scale(key.field),
            ];
            let shared = a.contains_key(key) && b.contains_key(key);
            for (i, w) in weights.into_iter().enumerate() {
                den[i] += w;
                if shared {
                    num[i] += w;
                }
            }
        }
        let ratio = |i: usize| if den[i] == 0.0 { 0.0 } else { num[i] / den[i] };
        Scores {
            body: ratio(0),
            updates: ratio(1),
            idf: ratio(2),
            weighted: ratio(3),
        }
    }

    fn program(&self, source: &str) -> Result<&Features, String> {
        self.programs
            .get(source)
            .ok_or_else(|| "missing related program".into())
    }

    pub fn compare(&self, query: &str, program: &str) -> Result<Scores, String> {
        Ok(self.score(&features(query)?, self.program(program)?))
    }

    pub fn explain(&self, query: &str, program: &str) -> Result<serde_json::Value, String> {
        let q = features(query)?;
        let p = self.program(program)?;
        let mut out = Explanation::default();
        for key in union(&q, p) {
            let item = Witness {
                key,
                query: q.get(key).map_or(&[], Vec::as_slice),
                donor: p.get(key).map_or(&[], Vec::as_slice),
            };
            if !item.query.is_empty() && !item.donor.is_empty() {
                out.shared.push(item);
            } else {
                out.differences.push(item);
            }
        }
        serde_json::to_value(out).map_err(|e| e.to_string())
    }

    pub fn best(
        &self,
        queries: &[String],
        programs: &[String],
    ) -> Result<Vec<(usize, Scores)>, String> {
        let keys = queries
            .iter()
            .map(|s| features(s))
            .collect::<Result<Vec<_>, _>>()?;
        programs
            .iter()
            .map(|s| {
                let p = self.program(s)?;
                keys.iter()
                    .enumerate()
                    .map(|(i, q)| (i, self.score(q, p)))
                    .max_by(|(a, x), (b, y)| {
                        x.weighted
                            .total_cmp(&y.weighted)
                            .then_with(|| queries[*b].cmp(&queries[*a]))
                    })
                    .ok_or_else(|| "missing query structures".into())
            })
            .collect()
    }

    /// Per-channel ranks start at one. The input order is fixed by the rank policy.
    pub fn reciprocal(ranks: &[usize]) -> f64 {
        ranks.iter().map(|&rank| 1.0 / (rank as f64 + 1.0)).sum()
    }
}

#[cfg(feature = "pyo3")]
mod python {
    use super::*;
    use crate::{grammar, language};
    use pyo3::{exceptions::PyValueError, prelude::*};

    #[pymethods]
    impl RelatedIndex {
        #[new]
        fn new(by_entry: Vec<Vec<String>>) -> PyResult<Self> {
            Self::build(by_entry).map_err(PyValueError::new_err)
        }

        #[staticmethod]
        fn policies() -> (&'static str, &'static str) {
            (VERSION, RANKING)
        }

        #[staticmethod]
        fn canonical(source: &str) -> PyResult<String> {
            let program = language::parse(source, true).map_err(PyValueError::new_err)?;
            grammar::encode(&program).map_err(PyValueError::new_err)?;
            Ok(program.source)
        }

        #[staticmethod]
        fn fuse(ranks: Vec<usize>) -> f64 {
            Self::reciprocal(&ranks)
        }

        fn scores(&self, queries: Vec<String>, programs: Vec<String>) -> PyResult<String> {
            let results = self
                .best(&queries, &programs)
                .map_err(PyValueError::new_err)?;
            serde_json::to_string(&results).map_err(|e| PyValueError::new_err(e.to_string()))
        }

        fn witness(&self, query: &str, program: &str) -> PyResult<String> {
            Ok(self
                .explain(query, program)
                .map_err(PyValueError::new_err)?
                .to_string())
        }
    }
}
