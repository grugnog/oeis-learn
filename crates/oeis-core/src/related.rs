//! Exact saved retrieval and incremental, bounded live retrieval. Postings use full
//! typed feature keys. Hashes of programs or bindings never decide equality.
#[cfg(feature = "pyo3")]
use crate::donors::VisibleIndex;
use crate::donors::{features, Feature, Features};
use crate::{grammar, language};
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

pub const VERSION: &str = "typed-state-roles/v2";
pub const RANKING: &str = "field-idf-jaccard-rrf/v1";

/// Entry, canonical ungrounded structure and binding identifier.
pub type Location = (String, String, String);
#[derive(Default)]
struct Posting {
    entries: usize,
    locations: BTreeSet<Arc<Location>>,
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

#[cfg_attr(feature = "pyo3", pyo3::pyclass)]
pub struct RelatedIndex {
    generation: u64,
    root: String,
    by_entry: BTreeMap<String, BTreeSet<Arc<Location>>>,
    programs: BTreeMap<String, Features>,
    references: BTreeMap<String, usize>,
    prefixes: BTreeMap<Vec<usize>, BTreeSet<Arc<Location>>>,
    #[cfg(feature = "pyo3")]
    visible: VisibleIndex,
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
    pub fn build(generation: u64, root: String, locations: Vec<Location>) -> Result<Self, String> {
        if root.is_empty() {
            return Err("missing related membership root".into());
        }
        let mut index = Self {
            generation,
            root,
            by_entry: BTreeMap::new(),
            programs: BTreeMap::new(),
            references: BTreeMap::new(),
            prefixes: BTreeMap::new(),
            #[cfg(feature = "pyo3")]
            visible: VisibleIndex::default(),
            postings: BTreeMap::new(),
        };
        index.insert(locations)?;
        Ok(index)
    }

    // A refresh supplies complete replacement rows for each changed entry.
    // Count each distinct feature once per entry, across all bindings.
    fn insert(&mut self, mut locations: Vec<Location>) -> Result<(), String> {
        locations.sort_unstable();
        locations.dedup();
        for chunk in locations.chunk_by(|a, b| a.0 == b.0) {
            let entry = &chunk[0].0;
            let mut seen = BTreeSet::new();
            let rows = self.by_entry.entry(entry.clone()).or_default();
            for row in chunk {
                let row = Arc::new(row.clone());
                let source = &row.1;
                *self.references.entry(source.clone()).or_default() += 1;
                if !self.programs.contains_key(source) {
                    self.programs.insert(source.clone(), features(source)?);
                }
                if let Ok(tokens) = grammar::encode(&language::parse(source, true)?) {
                    self.prefixes.entry(tokens).or_default().insert(row.clone());
                }
                for key in self.programs[source].keys() {
                    let posting = self.postings.entry(key.clone()).or_default();
                    posting.entries += usize::from(seen.insert(key.clone()));
                    posting.locations.insert(row.clone());
                }
                rows.insert(row);
            }
        }
        Ok(())
    }

    #[cfg(feature = "pyo3")]
    fn remove(&mut self, entry: &str) -> Result<(), String> {
        self.visible.remove(entry);
        let mut seen = BTreeSet::new();
        for row in self.by_entry.remove(entry).unwrap_or_default() {
            let source = &row.1;
            if let Ok(tokens) = grammar::encode(&language::parse(source, true)?) {
                let rows = self.prefixes.get_mut(&tokens).unwrap();
                rows.remove(&row);
                if rows.is_empty() {
                    self.prefixes.remove(&tokens);
                }
            }
            for key in self.programs[source].keys() {
                let posting = self.postings.get_mut(key).unwrap();
                posting.entries -= usize::from(seen.insert(key.clone()));
                posting.locations.remove(&row);
                if posting.locations.is_empty() {
                    self.postings.remove(key);
                }
            }
            let remaining = self.references.get_mut(source).unwrap();
            *remaining -= 1;
            if *remaining == 0 {
                self.references.remove(source);
                self.programs.remove(source);
            }
        }
        Ok(())
    }

    pub fn locations(&self) -> Vec<&Location> {
        self.by_entry
            .values()
            .flatten()
            .map(AsRef::as_ref)
            .collect()
    }

    pub fn require(&self, generation: u64, root: &str) -> Result<(), String> {
        if self.generation != generation || self.root != root {
            return Err("stale related membership".into());
        }
        Ok(())
    }

    pub fn frequency(&self, feature: &Feature) -> usize {
        self.postings.get(feature).map_or(0, |p| p.entries)
    }

    pub fn lookup(&self, feature: &Feature) -> impl Iterator<Item = &Location> {
        self.postings
            .get(feature)
            .into_iter()
            .flat_map(|p| &p.locations)
            .map(AsRef::as_ref)
    }

    fn score(&self, a: &Features, b: &Features) -> Scores {
        let mut num = [0.0f64; 4];
        let mut den = [0.0f64; 4];
        // Exact key order also fixes floating point accumulation order.
        for key in union(a, b) {
            let idf =
                1.0 + ((1 + self.by_entry.len()) as f64 / (1 + self.frequency(key)) as f64).ln();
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

        fn prepare(&mut self, visible: Vec<(String, Prompt)>) -> PyResult<()> {
            for (entry, prompt) in visible {
                self.visible
                    .insert(entry, prompt.into_iter().map(Into::into).collect())
                    .map_err(PyValueError::new_err)?;
            }
            Ok(())
        }

        fn refresh(
            &mut self,
            generation: u64,
            membership: String,
            changed: Vec<String>,
            rows: Vec<Location>,
            visible: Vec<(String, Prompt)>,
        ) -> PyResult<()> {
            let changed: BTreeSet<_> = changed.into_iter().collect();
            if generation <= self.generation
                || membership.is_empty()
                || rows.iter().any(|row| !changed.contains(&row.0))
                || visible.iter().any(|row| !changed.contains(&row.0))
            {
                return Err(PyValueError::new_err("stale related update"));
            }
            for entry in changed {
                self.remove(&entry).map_err(PyValueError::new_err)?;
            }
            self.insert(rows).map_err(PyValueError::new_err)?;
            self.prepare(visible)?;
            self.root = membership;
            self.generation = generation;
            Ok(())
        }

        /// Every channel reads bounded postings. Restrict only proposal work.
        /// Final learned ranking sees at most three times the requested depth.
        fn shortlist(
            &self,
            entry: &str,
            target: Prompt,
            queries: Vec<String>,
            proposals: Vec<String>,
            limit: usize,
        ) -> PyResult<Vec<(Location, Vec<String>)>> {
            let mut pool = BTreeMap::<Location, Vec<String>>::new();
            let mut add = |method: &str, mut scores: Vec<(&Location, f64)>| {
                scores.sort_by(|(a, x), (b, y)| y.total_cmp(x).then_with(|| a.cmp(b)));
                let mut seen = BTreeSet::new();
                for (row, _) in scores
                    .into_iter()
                    .filter(|(r, _)| r.0 != entry && seen.insert(&r.0))
                    .take(limit)
                {
                    pool.entry(row.clone()).or_default().push(method.into());
                }
            };
            let budget = limit.saturating_mul(4);
            if !queries.is_empty() {
                // Prefer rare matches. A common subtree can have millions of
                // locations, so never materialize an unbounded posting.
                let mut keys = BTreeSet::new();
                for query in &queries {
                    for key in features(query).map_err(PyValueError::new_err)?.into_keys() {
                        if let Some(posting) = self.postings.get(&key) {
                            keys.insert((posting.entries, key));
                        }
                    }
                }
                let mut candidates = BTreeSet::new();
                for (_, key) in keys {
                    let space = budget - candidates.len();
                    if space == 0 {
                        break;
                    }
                    candidates.extend(
                        self.lookup(&key)
                            .take(budget)
                            .filter(|r| r.0 != entry)
                            .take(space),
                    );
                }
                let programs = candidates.iter().map(|r| r.1.clone()).collect::<Vec<_>>();
                let rows = self
                    .best(&queries, &programs)
                    .map_err(PyValueError::new_err)?;
                add(
                    "structure",
                    candidates
                        .into_iter()
                        .zip(rows)
                        .map(|(r, (_, v))| (r, v.weighted))
                        .collect(),
                );
            }
            let neighbors = self
                .visible
                .neighbors(entry, target.into_iter().map(Into::into).collect(), limit)
                .map_err(PyValueError::new_err)?;
            add(
                "visible",
                neighbors
                    .into_iter()
                    .enumerate()
                    .filter_map(|(i, id)| {
                        Some((self.by_entry.get(id)?.first()?.as_ref(), -(i as f64)))
                    })
                    .collect(),
            );
            if !proposals.is_empty() {
                // Longest common token prefixes occur beside the query in
                // lexical order. Look in both directions with a fixed cap.
                let mut scores = BTreeMap::<&Location, usize>::new();
                for source in proposals {
                    let program = language::parse(&source, true).map_err(PyValueError::new_err)?;
                    let prefix = grammar::encode(&program).map_err(PyValueError::new_err)?;
                    let left = self.prefixes.range(..prefix.clone()).rev();
                    let right = self.prefixes.range(prefix.clone()..);
                    for (tokens, row) in left
                        .flat_map(locations)
                        .take(budget)
                        .chain(right.flat_map(locations).take(budget))
                    {
                        let n = prefix
                            .iter()
                            .zip(tokens)
                            .take_while(|(x, y)| x == y)
                            .count();
                        let best = scores.entry(row).or_default();
                        *best = (*best).max(n);
                    }
                }
                add(
                    "writer_prefix",
                    scores.into_iter().map(|(row, n)| (row, n as f64)).collect(),
                );
            }
            Ok(pool.into_iter().collect())
        }
    }

    fn locations<'a>(
        (tokens, rows): (&'a Vec<usize>, &'a BTreeSet<Arc<Location>>),
    ) -> impl Iterator<Item = (&'a Vec<usize>, &'a Location)> {
        rows.iter().map(move |row| (tokens, row.as_ref()))
    }
}
