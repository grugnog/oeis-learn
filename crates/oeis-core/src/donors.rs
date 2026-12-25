//! Sample distinct verified entries, then rank them using only visible pairs.
use crate::catalog::Terms;
use dashu_int::IBig;
use rand::{rngs::StdRng, seq::index::sample, SeedableRng};
use std::collections::BTreeMap;

struct Profile {
    values: BTreeMap<IBig, IBig>,
    bucket: usize,
}

impl Profile {
    fn new(terms: Terms) -> Result<Self, String> {
        let mut values = BTreeMap::new();
        for (i, v) in terms {
            values.insert(
                i.parse().map_err(|_| "invalid donor index")?,
                v.parse().map_err(|_| "invalid donor value")?,
            );
        }
        let mut bucket = 0;
        for (a, b) in values.values().zip(values.values().skip(1)) {
            bucket |= usize::from(a < b) | (usize::from(a > b) << 1);
        }
        Ok(Self { values, bucket })
    }

    fn similarity(&self, target: &Self) -> (usize, usize) {
        let shared: Vec<_> = target
            .values
            .iter()
            .filter_map(|(i, a)| self.values.get(i).map(|b| (a, b)))
            .collect();
        let exact = shared.iter().filter(|(a, b)| a == b).count();
        let mut direction = 0;
        for (i, (a, b)) in shared.iter().enumerate() {
            direction += shared[..i]
                .iter()
                .filter(|(c, d)| a.cmp(c) == b.cmp(d))
                .count();
        }
        (exact, direction)
    }
}

#[derive(Default)]
pub struct Donors {
    profiles: BTreeMap<String, Profile>,
    buckets: [Vec<String>; 4],
}

impl Donors {
    pub fn insert(&mut self, id: String, terms: Terms) -> Result<(), String> {
        if !self.profiles.contains_key(&id) {
            let profile = Profile::new(terms)?;
            let bucket = &mut self.buckets[profile.bucket];
            let pos = bucket.partition_point(|other| other < &id);
            bucket.insert(pos, id.clone());
            self.profiles.insert(id, profile);
        }
        Ok(())
    }

    pub fn remove(&mut self, id: &str) {
        if let Some(profile) = self.profiles.remove(id) {
            let bucket = &mut self.buckets[profile.bucket];
            let pos = bucket
                .binary_search_by(|key| key.as_str().cmp(id))
                .expect("donor profile must occur in its bucket");
            bucket.remove(pos);
        }
    }

    pub fn select(&self, id: &str, terms: Terms, seed: u64) -> Result<Option<String>, String> {
        let target = Profile::new(terms)?;
        let bucket = &self.buckets[target.bucket];
        let excluded = bucket.binary_search_by(|other| other.as_str().cmp(id)).ok();
        let size = bucket.len() - usize::from(excluded.is_some());
        let mut rng = StdRng::seed_from_u64(seed);
        let mut best = None;
        for mut i in sample(&mut rng, size, size.min(8)) {
            if excluded.is_some_and(|pos| pos <= i) {
                i += 1;
            }
            let donor = &bucket[i];
            let rank = (
                self.profiles[donor].similarity(&target),
                std::cmp::Reverse(donor),
            );
            if best.as_ref().is_none_or(|old| &rank > old) {
                best = Some(rank);
            }
        }
        Ok(best.map(|(_, name)| name.0.clone()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sampling_is_stable_across_live_insertions_and_archive_rebuild() {
        let terms = || vec![("-3".into(), "-1".into()), ("8".into(), "4".into())];
        let mut live = Donors::default();
        let mut rebuilt = Donors::default();
        for n in 1..=24 {
            live.insert(format!("A{n:06}"), terms()).unwrap();
            rebuilt.insert(format!("A{:06}", 25 - n), terms()).unwrap();
        }
        for seed in 0..32 {
            let chosen = live.select("A000001", terms(), seed).unwrap();
            assert_ne!(chosen.as_deref(), Some("A000001"));
            assert_eq!(chosen, rebuilt.select("A000001", terms(), seed).unwrap());
        }
    }
}

/// These typed views are namespaced features, never input to lowering or execution.
#[derive(Clone, Debug, Eq, Ord, PartialEq, PartialOrd, serde::Serialize)]
pub struct Feature {
    pub field: &'static str,
    pub view: &'static str,
    pub value: String,
}

pub type Features = BTreeMap<Feature, Vec<String>>;

use crate::language::{parse, Expr, Program, Statement, Type};
use std::collections::BTreeSet;

struct Extract<'a> {
    program: &'a Program,
    view: &'static str,
    names: BTreeMap<String, String>,
    holes: BTreeMap<(char, String), usize>,
    features: &'a mut Features,
}

fn reads(expr: &Expr, out: &mut BTreeSet<String>) {
    match expr {
        Expr::Get(name) => {
            out.insert(name.clone());
        }
        Expr::Call(_, args, _) => args.iter().for_each(|e| reads(e, out)),
        _ => (),
    }
}

fn writes(body: &[Statement], out: &mut BTreeSet<String>) {
    for statement in body {
        match statement {
            Statement::Set(name, _) => {
                out.insert(name.clone());
            }
            Statement::Loop(counter, _, nested) => {
                out.insert(counter.clone());
                writes(nested, out);
            }
            Statement::If(_, left, right) => {
                writes(left, out);
                writes(right, out);
            }
        }
    }
}

impl Extract<'_> {
    fn record(&mut self, path: &str, field: &'static str, value: String) {
        self.features
            .entry(Feature {
                field,
                view: self.view,
                value,
            })
            .or_default()
            .push(path.into());
    }

    // The checker has already resolved references and prohibited shadowing.
    // Number definitions and uses in traversal order within each type, so
    // permuting declarations of two registers leaves the features unchanged.
    fn name(&mut self, name: &str) -> String {
        if let Some(role) = self.names.get(name) {
            return role.clone();
        }
        let prefix = match self.program.locals[name] {
            Type::Big => "big",
            Type::Control => "ctrl",
            Type::Bool => "bool",
        };
        let n = self
            .names
            .values()
            .filter(|s| s.starts_with(prefix))
            .count();
        let role = format!("{prefix}{n}");
        self.names.insert(name.into(), role.clone());
        role
    }

    fn literal(&mut self, kind: char, value: String) -> String {
        if self.view == "literal" {
            return format!("{kind}:{value}");
        }
        let n = self.holes.keys().filter(|(k, _)| *k == kind).count();
        let id = self.holes.entry((kind, value)).or_insert(n);
        format!("?{kind}{id}")
    }

    fn expression(&mut self, expr: &Expr, path: &str) -> String {
        let value = match expr {
            Expr::Index => "index".into(),
            Expr::Get(name) => self.name(name),
            Expr::Int(n) => self.literal('b', n.clone()),
            Expr::Control(n) => self.literal('c', n.to_string()),
            Expr::Param(n) => self.literal('p', n.to_string()),
            Expr::Bool(b) => b.to_string(),
            Expr::Call(op, args, ty) => {
                let children = args
                    .iter()
                    .enumerate()
                    .map(|(i, e)| self.expression(e, &format!("{path}/{i}")))
                    .collect::<Vec<_>>()
                    .join(" ");
                format!("({ty:?}.{op} {children})")
            }
        };
        self.record(path, "subtree", value.clone());
        value
    }

    fn body(&mut self, body: &[Statement], path: &str, depth: usize) -> String {
        let mut output = Vec::new();
        for (i, statement) in body.iter().enumerate() {
            let p = format!("{path}/{i}");
            output.push(match statement {
                Statement::Set(name, expr) => {
                    let role = self.name(name);
                    let rhs = self.expression(expr, &format!("{p}/rhs"));
                    let update = format!("{role} <- {rhs}");
                    self.record(
                        &p,
                        if depth == 0 {
                            "initialization"
                        } else {
                            "update"
                        },
                        update.clone(),
                    );
                    format!("({update})")
                }
                Statement::If(test, yes, no) => {
                    let condition = self.expression(test, &format!("{p}/condition"));
                    self.record(&p, "control", format!("if@{depth} {condition}"));
                    let a = self.body(yes, &format!("{p}/then"), depth);
                    let b = self.body(no, &format!("{p}/else"), depth);
                    format!("(if {condition} (then {a}) (else {b}))")
                }
                Statement::Loop(counter, bound, nested) => {
                    let role = self.name(counter);
                    let count = self.expression(bound, &format!("{p}/bound"));
                    self.record(&p, "bound", count.clone());
                    self.record(&p, "control", format!("loop@{depth} {role}"));
                    let children = self.body(nested, &format!("{p}/body"), depth + 1);
                    self.record(&p, "body", children.clone());
                    // Compute potential loop-carried reads separately from
                    // reads definitely reached by a definition this iteration.
                    let mut written = BTreeSet::new();
                    writes(nested, &mut written);
                    let mut defined = BTreeSet::from([counter.clone()]);
                    self.dependencies(
                        nested,
                        &format!("{p}/body"),
                        depth + 1,
                        &written,
                        &mut defined,
                    );
                    format!("(loop {role} {count} {children})")
                }
            });
        }
        output.join(" ")
    }

    fn dependencies(
        &mut self,
        body: &[Statement],
        path: &str,
        depth: usize,
        written: &BTreeSet<String>,
        defined: &mut BTreeSet<String>,
    ) {
        for (i, s) in body.iter().enumerate() {
            let p = format!("{path}/{i}");
            let (destination, expr) = match s {
                Statement::Set(name, expr) => (self.name(name), expr),
                Statement::Loop(name, bound, _) => (format!("bound({})", self.name(name)), bound),
                Statement::If(test, _, _) => ("condition".into(), test),
            };
            let mut sources = BTreeSet::new();
            reads(expr, &mut sources);
            for source in sources {
                let edge = if defined.contains(&source) {
                    "local"
                } else if written.contains(&source) {
                    "carried"
                } else {
                    "external"
                };
                let role = self.name(&source);
                self.record(
                    &p,
                    "dependency",
                    format!("{edge}@{depth} {role} -> {destination}"),
                );
            }
            match s {
                Statement::Set(name, _) => {
                    defined.insert(name.clone());
                }
                Statement::If(_, a, b) => {
                    let mut other = defined.clone();
                    self.dependencies(a, &format!("{p}/then"), depth, written, defined);
                    self.dependencies(b, &format!("{p}/else"), depth, written, &mut other);
                    defined.retain(|role| other.contains(role));
                }
                Statement::Loop(counter, _, nested) => {
                    // Lowering evaluates the bound, initializes the counter,
                    // then checks for zero trips. Only the body is conditional.
                    defined.insert(counter.clone());
                    self.dependencies(
                        nested,
                        &format!("{p}/body"),
                        depth,
                        written,
                        &mut defined.clone(),
                    );
                }
            }
        }
    }
}

pub fn features(source: &str) -> Result<Features, String> {
    let program = parse(source, true)?;
    let mut features = Features::new();
    for view in ["literal", "abstract"] {
        let mut visitor = Extract {
            program: &program,
            view,
            names: BTreeMap::new(),
            holes: BTreeMap::new(),
            features: &mut features,
        };
        let ordered = visitor.body(&program.body, "body", 0);
        let result = visitor.expression(&program.result, "return");
        visitor.record("return", "return", result.clone());
        visitor.record("program", "program", format!("{ordered} (return {result})"));
    }
    Ok(features)
}

/// Indexed visible values and direction buckets bound the candidate pool before
/// pairwise scoring. They never stand in for a visible match or a verdict.
#[cfg(feature = "pyo3")]
#[derive(Default)]
pub(crate) struct VisibleIndex {
    profiles: BTreeMap<String, Profile>,
    buckets: [BTreeSet<String>; 4],
    anchors: BTreeMap<(IBig, IBig), BTreeSet<String>>,
}

#[cfg(feature = "pyo3")]
impl Profile {
    fn anchors(&self) -> impl Iterator<Item = (IBig, IBig)> + '_ {
        self.values
            .iter()
            .take(3)
            .chain(
                self.values
                    .last_key_value()
                    .filter(|_| self.values.len() > 3),
            )
            .map(|(i, v)| (i.clone(), v.clone()))
    }
}

#[cfg(feature = "pyo3")]
impl VisibleIndex {
    pub fn remove(&mut self, id: &str) {
        if let Some(profile) = self.profiles.remove(id) {
            self.buckets[profile.bucket].remove(id);
            for key in profile.anchors() {
                if let Some(rows) = self.anchors.get_mut(&key) {
                    rows.remove(id);
                    if rows.is_empty() {
                        self.anchors.remove(&key);
                    }
                }
            }
        }
    }

    pub fn insert(&mut self, id: String, terms: Terms) -> Result<(), String> {
        let profile = Profile::new(terms)?;
        self.buckets[profile.bucket].insert(id.clone());
        for key in profile.anchors() {
            self.anchors.entry(key).or_default().insert(id.clone());
        }
        self.profiles.insert(id, profile);
        Ok(())
    }

    pub fn neighbors<'a>(
        &'a self,
        entry: &str,
        target: Terms,
        limit: usize,
    ) -> Result<Vec<&'a str>, String> {
        let prompt = Profile::new(target)?;
        let mut pool = BTreeSet::new();
        for key in prompt.anchors() {
            // Read up to k neighbors on either side of each visible value.
            // Adjacent values distinguish long runs of same-shape programs
            // when there is no shared exact term.
            let left = self.anchors.range(..key.clone()).rev();
            let right = self.anchors.range(key.clone()..);
            let nearby = |row: &(&(IBig, IBig), &BTreeSet<String>)| row.0 .0 == key.0;
            pool.extend(
                left.take_while(nearby)
                    .flat_map(|(_, rows)| rows)
                    .filter(|id| *id != entry)
                    .take(limit),
            );
            pool.extend(
                right
                    .take_while(nearby)
                    .flat_map(|(_, rows)| rows)
                    .filter(|id| *id != entry)
                    .take(limit),
            );
        }
        for bucket in &self.buckets {
            pool.extend(bucket.iter().filter(|id| *id != entry).take(limit));
        }
        let mut ranked = pool
            .into_iter()
            .map(|id| {
                let candidate = &self.profiles[id];
                let score = (
                    candidate.bucket == prompt.bucket,
                    candidate.similarity(&prompt),
                );
                let distance = prompt
                    .values
                    .iter()
                    .filter_map(|(i, a)| {
                        let b = candidate.values.get(i)?;
                        Some(a.max(b) - a.min(b))
                    })
                    .fold(IBig::ZERO, |sum, term| sum + term);
                (std::cmp::Reverse(score), distance, id.as_str())
            })
            .collect::<Vec<_>>();
        ranked.sort_unstable();
        Ok(ranked
            .into_iter()
            .take(limit)
            .map(|(_, _, id)| id)
            .collect())
    }
}
