//! Versioned extension of the existing learning aggregates. Do not include
//! these tables in the legacy training seals. A covered prefix is independently
//! reproducible even after all its representatives have been withdrawn.
use super::{
    learning::{Batch, Boundary, Error, Result},
    membership::{exists, linked, proof_weight},
};
use rusqlite::{CachedStatement, Connection, OptionalExtension, Row};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::{btree_map::Entry, BTreeMap, BTreeSet};

const INVALID: Error = Error::Invalid("invalid learning step history");
const SCHEMA: &str = "
CREATE TABLE learning_coverage(singleton INTEGER PRIMARY KEY CHECK(singleton=1),marker TEXT NOT NULL);
CREATE TABLE learning_baseline(verdict TEXT PRIMARY KEY REFERENCES recipient_verdicts,
    used INTEGER NOT NULL,generation INTEGER,first_step INTEGER,step INTEGER,version INTEGER);
CREATE TABLE learning_supports(id INTEGER PRIMARY KEY,verdict TEXT NOT NULL REFERENCES recipient_verdicts,
    proposal TEXT NOT NULL REFERENCES fitted_proposals,weight INTEGER NOT NULL,UNIQUE(verdict,proposal,weight));
INSERT INTO learning_baseline SELECT verdict,used,applied_generation,first_step,step,model_version
    FROM learning_use WHERE used>0;";

const ORIGINAL: &str = "CREATE TABLE learning_steps(
    step INTEGER PRIMARY KEY,consumed INTEGER NOT NULL,produced INTEGER NOT NULL,
    snapshot TEXT NOT NULL,epoch INTEGER NOT NULL,generation INTEGER NOT NULL,
    draws BLOB NOT NULL,refs BLOB NOT NULL)";
const SHARED: &str = "CREATE TABLE learning_steps(
    step INTEGER PRIMARY KEY,consumed INTEGER NOT NULL,produced INTEGER NOT NULL,
    generation INTEGER NOT NULL,draws BLOB NOT NULL,refs BLOB NOT NULL) STRICT";

#[derive(Serialize, Deserialize, PartialEq, Eq, Clone)]
#[serde(deny_unknown_fields)]
struct Marker {
    format: u8,
    baseline: i64,
    baseline_version: i64,
    baseline_uses: i64,
    baseline_digest: String,
    first: i64,
    last: i64,
    uses: i64,
    supports: i64,
    digest: String,
}

#[derive(Serialize, PartialEq, Eq, Default)]
struct Usage {
    used: i64,
    generation: Option<i64>,
    first: Option<i64>,
    step: Option<i64>,
    version: Option<i64>,
}

impl Usage {
    fn read(row: &Row<'_>) -> rusqlite::Result<Self> {
        Ok(Self {
            used: row.get(1)?,
            generation: row.get(2)?,
            first: row.get(3)?,
            step: row.get(4)?,
            version: row.get(5)?,
        })
    }
}

type Totals = BTreeMap<String, Usage>;

fn marker(db: &Connection) -> Result<Marker> {
    let data: String = db
        .query_row(
            "SELECT marker FROM learning_coverage WHERE singleton=1",
            [],
            |r| r.get(0),
        )
        .optional()?
        .ok_or(INVALID)?;
    serde_json::from_str(&data).map_err(|_| INVALID)
}

fn digest(hash: Sha256) -> String {
    crate::catalog::hex_digest(&hash.finalize())
}

fn baseline(db: &Connection, step: i64, version: i64) -> Result<(Marker, Totals)> {
    if !(0..i64::MAX).contains(&step) || !(0..i64::MAX).contains(&version) {
        return Err(INVALID);
    }
    let mut total = 0i64;
    let mut counts = BTreeMap::new();
    let mut hash = Sha256::new();
    hash.update(b"learning-baseline/v1\0");
    hash.update(step.to_be_bytes());
    hash.update(version.to_be_bytes());
    let mut stmt = db.prepare(
        "SELECT verdict,used,generation,first_step,step,version
        FROM learning_baseline ORDER BY verdict",
    )?;
    let mut rows = stmt.query([])?;
    while let Some(r) = rows.next()? {
        let verdict: String = r.get(0)?;
        let usage = Usage::read(r)?;
        if usage.used <= 0
            || !usage.step.is_some_and(|n| (1..=step).contains(&n))
            || usage.first.is_some_and(|n| n <= 0 || Some(n) > usage.step)
        {
            return Err(INVALID);
        }
        total = total.checked_add(usage.used).ok_or(INVALID)?;
        hash.update(serde_json::to_vec(&(&verdict, &usage)).map_err(|_| INVALID)?);
        counts.insert(verdict, usage);
    }
    let digest = digest(hash);
    Ok((
        Marker {
            format: 1,
            baseline: step,
            baseline_version: version,
            baseline_uses: total,
            baseline_digest: digest.clone(),
            first: step + 1,
            last: step,
            uses: 0,
            supports: 0,
            digest,
        },
        counts,
    ))
}

struct Step<'a> {
    number: i64,
    consumed: i64,
    produced: i64,
    snapshot: &'a str,
    epoch: i64,
    generation: i64,
    draws: &'a [u8],
    refs: &'a [u8],
}

// Resolve the layout once per verification or point read. Never substitute
// the active boundary for a missing header or hide a legacy row's metadata.
fn steps(db: &Connection, boundary: &Boundary) -> Result<&'static str> {
    let (_, shared) = super::recovery::layout(db)?;
    if shared != exists(db, "learning_boundary_v1")?
        || db.column_exists(None, "learning_steps", "snapshot")? == shared
        || db.column_exists(None, "learning_steps", "epoch")? == shared
    {
        return Err(INVALID);
    }
    if !shared {
        return Ok(
            "SELECT step,consumed,produced,snapshot,epoch,generation,draws,refs
                   FROM learning_steps",
        );
    }
    let valid: bool = db.query_row(
        "SELECT count(*)=1 AND count(*) FILTER(WHERE singleton=1 AND snapshot=? AND epoch=?)=1
         FROM learning_boundary_v1",
        (&boundary.snapshot, boundary.epoch),
        |r| r.get(0),
    )?;
    if !valid {
        return Err(INVALID);
    }
    Ok(
        "SELECT step,consumed,produced,snapshot,epoch,generation,draws,refs
        FROM learning_boundary_v1 CROSS JOIN learning_steps",
    )
}

impl<'a> Step<'a> {
    fn read(r: &'a Row<'_>) -> Result<Self> {
        // Consume the current SQLite row before advancing. A full replay
        // need not allocate copies of the snapshot and both blobs per step.
        let bytes = |i: usize, max: usize| -> Result<&'a [u8]> {
            let b = r.get_ref(i)?.as_blob().map_err(|_| INVALID)?;
            if b.is_empty() || b.len() > max {
                return Err(INVALID);
            }
            Ok(b)
        };
        let draws = bytes(6, 4)?;
        let refs = bytes(7, 32 * 8)?;
        if !matches!(draws.len(), 1 | 2 | 4)
            || draws.iter().any(|n| !(1..=8).contains(n))
            || refs.len() != draws.iter().map(|n| usize::from(*n) * 8).sum::<usize>()
        {
            return Err(INVALID);
        }
        Ok(Self {
            number: r.get(0)?,
            consumed: r.get(1)?,
            produced: r.get(2)?,
            snapshot: r.get_ref(3)?.as_str().map_err(|_| INVALID)?,
            epoch: r.get(4)?,
            generation: r.get(5)?,
            draws,
            refs,
        })
    }

    fn keys(&self) -> impl Iterator<Item = i64> + '_ {
        self.refs
            .chunks_exact(8)
            .map(|bytes| i64::from_be_bytes(bytes.try_into().unwrap()))
    }

    fn extend(&self, marker: &mut Marker) -> Result<Sha256> {
        if self.number != marker.last.checked_add(1).ok_or(INVALID)?
            || self.consumed
                != marker
                    .baseline_version
                    .checked_add(marker.last - marker.baseline)
                    .ok_or(INVALID)?
            || self.consumed.checked_add(1) != Some(self.produced)
        {
            return Err(INVALID);
        }
        let mut hash = Sha256::new();
        hash.update(b"learning-step/v1\0");
        hash.update(marker.digest.as_bytes());
        hash.update(self.snapshot.as_bytes());
        for value in [
            self.number,
            self.consumed,
            self.produced,
            self.epoch,
            self.generation,
        ] {
            hash.update(value.to_be_bytes());
        }
        hash.update([self.draws.len() as u8]);
        hash.update(self.draws);
        hash.update(self.refs);
        marker.last = self.number;
        marker.uses = marker
            .uses
            .checked_add(self.keys().count() as i64)
            .ok_or(INVALID)?;
        Ok(hash)
    }
}

fn bind(hash: &mut Sha256, verdict: &str, proposal: &str, weight: i64) {
    for field in [verdict, proposal] {
        hash.update((field.len() as u64).to_be_bytes());
        hash.update(field.as_bytes());
    }
    hash.update(weight.to_be_bytes());
}

pub(super) fn append(db: &Connection, batch: &Batch) -> Result<()> {
    let cursor = &batch.boundary;
    let (_, shared) = super::recovery::layout(db)?;
    let covered = exists(db, "learning_coverage")?;
    let mut coverage = if covered {
        marker(db)?
    } else {
        // The working copy alone receives the extension. Never infer steps
        // before this boundary from the endpoints of aggregate-only saves.
        if exists(db, "proposal_keys")? {
            db.execute_batch(
                &SCHEMA.replace("REFERENCES fitted_proposals", "REFERENCES proposal_keys"),
            )?;
        } else {
            db.execute_batch(SCHEMA)?;
        }
        db.execute_batch(if shared { SHARED } else { ORIGINAL })?;
        baseline(db, cursor.step, batch.consumed)?.0
    };
    let mut refs = Vec::with_capacity(8 * batch.ordered.len());
    let mut insert = db.prepare_cached(
        "INSERT INTO learning_supports(verdict,proposal,weight)
        VALUES(?,?,?) ON CONFLICT(verdict,proposal,weight) DO NOTHING",
    )?;
    let mut find = db.prepare_cached(
        "SELECT id FROM learning_supports WHERE verdict=? AND proposal=? AND weight=?",
    )?;
    for s in &batch.ordered {
        let key = (&s.verdict, &s.proposal, s.weight);
        coverage.supports += insert.execute(key)? as i64;
        let id: i64 = find.query_row(key, |r| r.get(0))?;
        refs.extend_from_slice(&id.to_be_bytes());
    }
    let step = Step {
        number: cursor.step + 1,
        consumed: batch.consumed,
        produced: batch.consumed + 1,
        snapshot: &cursor.snapshot,
        epoch: cursor.epoch,
        generation: cursor.generation,
        draws: &batch.draws,
        refs: &refs,
    };
    let mut hash = step.extend(&mut coverage)?;
    for s in &batch.ordered {
        bind(&mut hash, &s.verdict, &s.proposal, s.weight);
    }
    coverage.digest = digest(hash);
    let sql = if shared {
        "INSERT INTO learning_steps SELECT ?1,?2,?3,?6,?7,?8 FROM learning_boundary_v1
         WHERE singleton=1 AND snapshot=?4 AND epoch=?5"
    } else {
        "INSERT INTO learning_steps VALUES(?,?,?,?,?,?,?,?)"
    };
    let changed = db.prepare_cached(sql)?.execute((
        step.number,
        step.consumed,
        step.produced,
        step.snapshot,
        step.epoch,
        step.generation,
        step.draws,
        step.refs,
    ))?;
    if changed != 1 {
        return Err(INVALID);
    }
    db.prepare_cached(
        "INSERT INTO learning_coverage VALUES(1,?)
        ON CONFLICT(singleton) DO UPDATE SET marker=excluded.marker",
    )?
    .execute([serde_json::to_string(&coverage).map_err(|_| INVALID)?])?;
    Ok(())
}

struct Reference {
    verdict: String,
    proposal: String,
    weight: i64,
    entry: String,
    offered: i64,
    withdrawn: Option<i64>,
}

// Resolve the schema once per verification or lookup. The selected origin
// must still match this verdict and exist by the step's generation.
fn prepare_references(db: &Connection) -> Result<CachedStatement<'_>> {
    let links = linked(db)?;
    let (_, _, verdicts) = super::active::tables(db)?;
    let sql = format!(
        "SELECT s.verdict,s.proposal,s.weight,v.result,r.source,v.entry,e.revision,
        u.offered_generation,(SELECT min(m.generation) FROM membership_events m
        WHERE m.verdict=v.id AND m.kind='withdrawal')
        FROM learning_supports s JOIN {verdicts} v ON v.id=s.verdict
        JOIN recipient_sources r ON r.entry=v.entry JOIN fitted_evaluations e ON e.id=v.evaluation
        JOIN learning_use u ON u.verdict=v.id
        JOIN fitted_proposals p ON p.id=s.proposal AND p.evaluation=v.evaluation
        JOIN origin_summary a ON a.proposal=p.id
        WHERE s.id=? AND a.generation<=? AND {links}"
    );
    Ok(db.prepare_cached(&sql)?)
}

fn reference(stmt: &mut CachedStatement<'_>, id: i64, generation: i64) -> Result<Reference> {
    let mut rows = stmt.query((id, generation))?;
    let r = rows.next()?.ok_or(INVALID)?;
    let reference = Reference {
        verdict: r.get(0)?,
        proposal: r.get(1)?,
        weight: r.get(2)?,
        entry: r.get(5)?,
        offered: r.get(7)?,
        withdrawn: r.get(8)?,
    };
    if id <= 0
        || reference.weight
            != proof_weight(
                &r.get::<_, String>(3)?,
                &r.get::<_, String>(4)?,
                &reference.entry,
                &r.get::<_, String>(6)?,
            )
            .map_err(|_| INVALID)?
    {
        return Err(INVALID);
    }
    Ok(reference)
}

fn reconcile(db: &Connection, expected: Totals) -> Result<()> {
    let mut stmt = db.prepare(
        "SELECT verdict,used,applied_generation,first_step,step,model_version
        FROM learning_use WHERE used>0 ORDER BY verdict",
    )?;
    let mut rows = stmt.query([])?;
    for (verdict, usage) in expected {
        let r = rows.next()?.ok_or(INVALID)?;
        if r.get::<_, String>(0)? != verdict || Usage::read(r)? != usage {
            return Err(INVALID);
        }
    }
    if rows.next()?.is_some() {
        return Err(INVALID);
    }
    let ok: bool = db.query_row(
        "WITH entries AS (
        SELECT v.entry,max(u.sampled>0) sampled,max(u.used>0) used
        FROM learning_use u JOIN recipient_verdicts v ON v.id=u.verdict GROUP BY v.entry)
        SELECT l.offered=(SELECT count(*) FROM learning_use)
        AND l.used=(SELECT coalesce(sum(used),0) FROM learning_use)
        AND l.sampled=(SELECT coalesce(sum(sampled),0) FROM learning_use)
        AND NOT EXISTS(SELECT 1 FROM learning_use WHERE used<0 OR used>sampled
                       OR typeof(used)!='integer' OR typeof(sampled)!='integer')
        AND d.offers=(SELECT count(*) FROM entries)
        AND d.samples=(SELECT coalesce(sum(sampled),0) FROM entries)
        AND d.uses=(SELECT coalesce(sum(used),0) FROM entries)
        AND NOT EXISTS(SELECT * FROM learning_entries EXCEPT SELECT * FROM entries)
        AND NOT EXISTS(SELECT * FROM entries EXCEPT SELECT * FROM learning_entries)
        FROM learning_state l CROSS JOIN discovery_totals d",
        [],
        |r| r.get(0),
    )?;
    if !ok {
        return Err(INVALID);
    }
    Ok(())
}

pub(super) fn verify(db: &Connection, parent: Option<i64>) -> Result<Option<String>> {
    let tables: i64 = db.query_row(
        "SELECT count(*) FROM sqlite_schema WHERE type='table'
        AND name IN ('learning_coverage','learning_baseline','learning_steps','learning_supports')",
        [],
        |r| r.get(0),
    )?;
    if tables == 0 {
        return Ok(None);
    }
    if tables != 4 {
        return Err(INVALID);
    }
    let declared = marker(db)?;
    let (mut actual, mut totals) = baseline(db, declared.baseline, declared.baseline_version)?;
    let boundary = Boundary::read(db)?;
    let mut generation = 0;
    let mut known = BTreeMap::new();
    let mut prefix = None;
    let mut references = prepare_references(db)?;
    let sql = steps(db, &boundary)?;
    let mut stmt = db.prepare(&format!("{sql} ORDER BY step"))?;
    let mut rows = stmt.query([])?;
    while let Some(r) = rows.next()? {
        let step = Step::read(r)?;
        if step.snapshot != boundary.snapshot
            || step.epoch != boundary.epoch
            || !(generation..=boundary.generation).contains(&step.generation)
        {
            return Err(INVALID);
        }
        generation = step.generation;
        let mut hash = step.extend(&mut actual)?;
        let mut keys = step.keys();
        for size in step.draws {
            let mut drawn = BTreeSet::new();
            for _ in 0..*size {
                let key = keys.next().ok_or(INVALID)?;
                let s = match known.entry(key) {
                    Entry::Occupied(e) => e.into_mut(),
                    Entry::Vacant(e) => e.insert(reference(&mut references, key, generation)?),
                };
                if s.offered > generation
                    || s.withdrawn.is_some_and(|n| n <= generation)
                    || !drawn.insert(s.entry.clone())
                {
                    return Err(INVALID);
                }
                bind(&mut hash, &s.verdict, &s.proposal, s.weight);
                let use_count = totals.entry(s.verdict.clone()).or_default();
                if use_count.used == 0 {
                    use_count.first = Some(step.number);
                }
                use_count.used = use_count.used.checked_add(1).ok_or(INVALID)?;
                use_count.generation = Some(generation);
                use_count.step = Some(step.number);
                use_count.version = Some(step.produced);
            }
        }
        actual.digest = digest(hash);
        actual.supports = known.len() as i64;
        if parent == Some(step.number) {
            prefix = Some(actual.clone());
        }
    }
    if actual != declared
        || actual.last != boundary.step
        || actual.last < actual.first
        || boundary.version
            != actual
                .baseline_version
                .checked_add(actual.last - actual.baseline)
        || actual.supports
            != db.query_row("SELECT count(*) FROM learning_supports", [], |r| {
                r.get::<_, i64>(0)
            })?
    {
        return Err(INVALID);
    }
    reconcile(db, totals)?;
    Ok(Some(json!({"marker":actual,"parent":prefix}).to_string()))
}

pub(super) fn lookup(db: &Connection, number: i64) -> Result<Option<String>> {
    if !exists(db, "learning_coverage")? || number < marker(db)?.first {
        return Ok(None);
    }
    let boundary = Boundary::read(db)?;
    let sql = steps(db, &boundary)?;
    let mut stmt = db.prepare_cached(&format!("{sql} WHERE step=?"))?;
    let mut rows = stmt.query([number])?;
    let Some(row) = rows.next()? else {
        return Ok(None);
    };
    let step = Step::read(row)?;
    if step.snapshot != boundary.snapshot || step.epoch != boundary.epoch {
        return Err(INVALID);
    }
    let mut references = prepare_references(db)?;
    let supports: Vec<Value> = step
        .keys()
        .map(|id| -> Result<_> {
            let s = reference(&mut references, id, step.generation)?;
            Ok(
                json!({"id":id,"entry":s.entry,"verdict":s.verdict,"proposal":s.proposal,
            "weight":f64::from_bits(s.weight as u64)}),
            )
        })
        .collect::<Result<_>>()?;
    Ok(Some(
        json!({"step":step.number,"consumed":step.consumed,"produced":step.produced,
        "snapshot":step.snapshot,"epoch":step.epoch,"generation":step.generation,
        "draws":step.draws,"supports":supports})
        .to_string(),
    ))
}
