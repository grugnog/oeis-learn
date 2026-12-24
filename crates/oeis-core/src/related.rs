//! Exact immutable retrieval over a single generation. Postings use full
//! typed feature keys. Hashes of programs or bindings never decide equality.
use crate::donors::{Feature, Features, features};
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet};

pub const VERSION: &str = "typed-state-roles/v1";
pub const RANKING: &str = "field-idf-jaccard-rrf/v1";

/// Entry, canonical ungrounded structure and binding identifier.
pub type Location = (String, String, String);
#[derive(Default)]
struct Posting {
    entries: BTreeSet<usize>,
    locations: Vec<usize>,
}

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

#[cfg_attr(feature = "pyo3", pyo3::pyclass(frozen))]
pub struct RelatedIndex {
    generation: u64,
    root: String,
    entries: usize,
    locations: Vec<Location>,
    programs: BTreeMap<String, Features>,
    postings: BTreeMap<Feature, Posting>,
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
    pub fn build(
        generation: u64,
        root: String,
        mut locations: Vec<Location>,
    ) -> Result<Self, String> {
        if root.is_empty() {
            return Err("missing related membership root".into());
        }
        locations.sort_unstable();
        locations.dedup();
        let mut programs = BTreeMap::new();
        let mut postings = BTreeMap::<Feature, Posting>::new();
        let mut entries = BTreeMap::<&str, usize>::new();
        for (index, (entry, source, _)) in locations.iter().enumerate() {
            let n = entries.len();
            let id = *entries.entry(entry).or_insert(n);
            if !programs.contains_key(source) {
                programs.insert(source.clone(), features(source)?);
            }
            for key in programs[source].keys() {
                let p = postings.entry(key.clone()).or_default();
                p.entries.insert(id);
                p.locations.push(index);
            }
        }
        let entries = entries.len();
        Ok(Self {
            generation,
            root,
            entries,
            locations,
            programs,
            postings,
        })
    }

    pub fn locations(&self) -> &[Location] {
        &self.locations
    }

    pub fn require(&self, generation: u64, root: &str) -> Result<(), String> {
        if self.generation != generation || self.root != root {
            return Err("stale related membership".into());
        }
        Ok(())
    }

    pub fn frequency(&self, feature: &Feature) -> usize {
        self.postings.get(feature).map_or(0, |p| p.entries.len())
    }

    pub fn lookup(&self, feature: &Feature) -> impl Iterator<Item = &Location> {
        self.postings
            .get(feature)
            .into_iter()
            .flat_map(|p| &p.locations)
            .map(|&i| &self.locations[i])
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
    use crate::{donors, grammar, language};
    use pyo3::{exceptions::PyValueError, prelude::*};

    type Prompt = Vec<[String; 2]>;

    #[pymethods]
    impl RelatedIndex {
        #[new]
        fn new(generation: u64, membership: String, locations: Vec<Location>) -> PyResult<Self> {
            Self::build(generation, membership, locations).map_err(PyValueError::new_err)
        }

        #[staticmethod]
        fn policies() -> (&'static str, &'static str) {
            (VERSION, RANKING)
        }

        #[staticmethod]
        fn canonical(source: &str) -> PyResult<String> {
            Ok(language::parse(source, true)
                .map_err(PyValueError::new_err)?
                .source)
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

        /// Independent per-channel pools. An origin miss here has no bearing
        /// on the universal index or the recipient list of the eventual child.
        fn shortlist(
            &self,
            entry: &str,
            target: Prompt,
            visible: Vec<(String, Prompt)>,
            queries: Vec<String>,
            proposals: Vec<String>,
            limit: usize,
        ) -> PyResult<Vec<(Location, Vec<String>)>> {
            let programs: Vec<_> = self.programs.keys().cloned().collect();
            let mut pool = BTreeMap::<Location, Vec<String>>::new();
            let mut add = |method: &str, scores: BTreeMap<&str, f64>, by_entry: bool| {
                let mut sorted: Vec<_> = self
                    .locations
                    .iter()
                    .filter(|row| row.0 != entry)
                    .filter_map(|row| {
                        scores
                            .get(if by_entry { &*row.0 } else { &*row.1 })
                            .map(|score| (row, score))
                    })
                    .collect();
                sorted.sort_by(|(a, x), (b, y)| y.total_cmp(x).then_with(|| a.cmp(b)));
                let mut seen = BTreeSet::new();
                for (row, _) in sorted
                    .into_iter()
                    .filter(|(r, _)| seen.insert(&r.0))
                    .take(limit)
                {
                    pool.entry(row.clone()).or_default().push(method.into());
                }
            };
            if !queries.is_empty() {
                let rows = self
                    .best(&queries, &programs)
                    .map_err(PyValueError::new_err)?;
                add(
                    "structure",
                    programs
                        .iter()
                        .zip(rows)
                        .map(|(s, (_, v))| (s.as_str(), v.weighted))
                        .collect(),
                    false,
                );
            }
            let terms = |p: Prompt| p.into_iter().map(Into::into).collect();
            let neighbors = donors::neighbors(
                terms(target),
                visible
                    .into_iter()
                    .filter(|(id, _)| id != entry)
                    .map(|(id, p)| (id, terms(p)))
                    .collect(),
                limit,
            )
            .map_err(PyValueError::new_err)?;
            add(
                "visible",
                neighbors
                    .iter()
                    .enumerate()
                    .map(|(i, id)| (id.as_str(), -(i as f64)))
                    .collect(),
                true,
            );
            if !proposals.is_empty() {
                let tokens = |s: &String| grammar::encode(&language::parse(s, true)?);
                let prefixes = proposals
                    .iter()
                    .map(tokens)
                    .collect::<Result<Vec<_>, _>>()
                    .map_err(PyValueError::new_err)?;
                let mut scores = BTreeMap::new();
                for source in &programs {
                    if let Ok(row) = tokens(source) {
                        let overlap = prefixes
                            .iter()
                            .map(|p| p.iter().zip(&row).take_while(|(x, y)| x == y).count())
                            .max()
                            .unwrap_or(0);
                        scores.insert(source.as_str(), overlap as f64);
                    }
                }
                add("writer_prefix", scores, false);
            }
            Ok(pool.into_iter().collect())
        }
    }
}
