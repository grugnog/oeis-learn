//! Verification-only decision inputs. All earlier revisions stay in the
//! publication. The ordered index on their matched count can skip the
//! current binding (including aliases), then seek a surviving replacement.
use rusqlite::{params, Connection, OptionalExtension, Result};
use serde::Serialize;

#[derive(Debug, PartialEq, Serialize)]
pub enum History {
    Absent,
    Unknown,
    Known {
        matched: u64,
        extent: Option<u64>,
        contributor: String,
    },
}

#[derive(Debug, Serialize)]
pub struct Priority {
    pub generation: u64,
    pub support: u64,
    pub improvement: bool,
    pub addition: bool,
    pub prior: History,
    pub depth: u64,
    pub extent: Option<u64>,
}

// Order integers directly. A missing end cannot satisfy the near-end test
// and no length is inferred from a partial run.
impl Priority {
    pub fn rank(&self) -> [u8; 18] {
        let near = self
            .extent
            .is_some_and(|n| n > 0 && 10 * u128::from(self.depth) >= 9 * u128::from(n));
        let breakthrough = matches!(self.prior,History::Known{matched,..} if self.depth>matched);
        let first = self.support == 0;
        let mut key = [0; 18];
        key[0] = match (
            first,
            near,
            self.support <= 1,
            self.improvement || self.addition,
        ) {
            (true, true, _, _) => 0,
            (true, _, _, _) => 1,
            (_, true, _, _) => 2,
            (_, _, true, true) => 3,
            (_, _, true, _) => 4,
            (_, _, _, true) => 5,
            _ => 6,
        };
        key[1] = u8::from(!breakthrough);
        key[2..10].copy_from_slice(&(!self.depth).to_be_bytes());
        // Equal weight to absolute depth (half scale at 100 pairs)
        // and its fraction of a known end. Unknowns receive the middle
        // of the scale. Preserve the distinction in the decision receipt.
        let need = if first {
            match self.prior {
                History::Absent => 0,
                History::Unknown => 1_000_001,
                History::Known {
                    matched, extent, ..
                } => {
                    let n = u128::from(matched);
                    let absolute = 1_000_000 * n / (n + 100);
                    let fraction = extent
                        .filter(|&e| e > 0)
                        .map_or(500_000, |e| 1_000_000 * n / u128::from(e));
                    (absolute + fraction) as u64 + 1
                }
            }
        } else {
            self.support
        };
        key[10..].copy_from_slice(&need.to_be_bytes());
        key
    }
}

pub fn support(db: &Connection, evaluation: &str, entry: &str) -> Result<(u64, bool, bool, u64)> {
    let (generation, support, incumbent): (u64, u64, Option<String>) = db
        .prepare_cached(
            "SELECT generation,(SELECT count(*) FROM current_examples WHERE entry=?1),
          (SELECT verdict FROM current_examples WHERE entry=?1 AND structure=(
            SELECT structure FROM fitted_evaluations WHERE id=?2))
         FROM discovery_epoch",
        )?
        .query_row(params![entry, evaluation], |r| {
            Ok((r.get(0)?, r.get(1)?, r.get(2)?))
        })?;
    let Some(incumbent) = incumbent else {
        return Ok((support, false, support > 0, generation));
    };
    // Use exactly the publisher's representative order, including expanded
    // executable bytes for the last tie in a compact publication.
    #[cfg(feature = "pyo3")]
    let bindings = super::super::active::tables(db)?.0;
    #[cfg(not(feature = "pyo3"))]
    let bindings = "fitted_evaluations";
    let improvement = db.prepare_cached(&format!(
        "SELECT e.id=?1 AND e.id!=v.evaluation FROM recipient_verdicts v
          CROSS JOIN {bindings} e ON e.id IN (?1,v.evaluation)
          WHERE v.id=?2 ORDER BY e.assignment,e.rules,json_extract(e.policy,'$[1]'),e.binding LIMIT 1"
    ))?.query_row(params![evaluation,incumbent], |r|r.get(0))?;
    Ok((support, improvement, false, generation))
}

// The expression index walks descending matched depth. Skip the entire
// winning binding when seeking the runner-up, including any number of
// aliases or superseded verdicts. Persist only two receipt IDs in TEMP.
fn leader(
    db: &Connection,
    evaluation: &str,
    entry: &str,
    exclude: Option<&str>,
) -> Result<Option<(String, String)>> {
    db.prepare_cached(
        "SELECT v.id,v.evaluation
         FROM fitted_evaluations own
         CROSS JOIN recipient_verdicts v ON v.entry=?1
         CROSS JOIN fitted_evaluations e ON e.id=v.evaluation
         CROSS JOIN recipient_sources s ON s.entry=v.entry
         WHERE own.id=?2
           AND (?3 IS NULL OR e.binding!=(SELECT binding FROM fitted_evaluations WHERE id=?3))
           AND e.revision=own.revision AND json_extract(v.result,'$.source_id')=s.source
           AND json_extract(e.policy,'$[0]')=json_extract(own.policy,'$[0]')
           AND json_extract(e.policy,'$[3]')=json_extract(own.policy,'$[3]')
           AND NOT EXISTS(SELECT 1 FROM membership_events m WHERE m.verdict=v.id AND m.kind='withdrawal')
           AND NOT EXISTS(SELECT 1 FROM verdict_conflicts c WHERE c.verdict=v.id)
         ORDER BY json_extract(v.result,'$.matched') DESC,v.evaluation LIMIT 1",
    )?
    .query_row(params![entry, evaluation, exclude], |r| Ok((r.get(0)?, r.get(1)?)))
    .optional()
}

fn independent(db: &Connection, evaluation: &str, entry: &str) -> Result<Option<String>> {
    let key: Option<String> = db
        .prepare_cached(
            "SELECT json_array(revision,json_extract(policy,'$[0]'),json_extract(policy,'$[3]'))
         FROM fitted_evaluations WHERE id=?",
        )?
        .query_row([evaluation], |r| r.get(0))
        .optional()?;
    let Some(signature) = key else {
        return Ok(None);
    };
    if !db
        .prepare_cached("SELECT 1 FROM service_leaders WHERE entry=? AND signature=?")?
        .exists(params![entry, signature])?
    {
        let pair = leader(db, evaluation, entry, None)?;
        let first = pair.as_ref().map(|(verdict, _)| verdict);
        let other = match pair.as_ref() {
            Some((_, identity)) => leader(db, evaluation, entry, Some(identity))?.map(|v| v.0),
            None => None,
        };
        db.prepare_cached("INSERT INTO service_leaders VALUES(?,?,?,?)")?
            .execute(params![entry, signature, first, other])?;
    }
    db.prepare_cached(
        "SELECT CASE WHEN e.binding=own.binding THEN p.alternate ELSE p.leader END
         FROM service_leaders p CROSS JOIN fitted_evaluations own
         LEFT JOIN recipient_verdicts v ON v.id=p.leader
         LEFT JOIN fitted_evaluations e ON e.id=v.evaluation
         WHERE p.entry=? AND p.signature=? AND own.id=?",
    )?
    .query_row(params![entry, signature, evaluation], |r| r.get(0))
}

pub(super) fn indexed_priority(
    db: &Connection,
    evaluation: &str,
    entry: &str,
    depth: u64,
    extent: Option<u64>,
) -> Result<Priority> {
    let prior = independent(db, evaluation, entry)?;
    current(db, evaluation, entry, depth, extent, prior)
}

pub fn priority(
    db: &Connection,
    evaluation: &str,
    entry: &str,
    depth: u64,
    extent: Option<u64>,
) -> Result<Priority> {
    let prior = leader(db, evaluation, entry, Some(evaluation))?.map(|p| p.0);
    current(db, evaluation, entry, depth, extent, prior)
}

fn current(
    db: &Connection,
    evaluation: &str,
    entry: &str,
    depth: u64,
    extent: Option<u64>,
    receipt: Option<String>,
) -> Result<Priority> {
    let (support, improvement, addition, generation) = support(db, evaluation, entry)?;
    let prior = if let Some(contributor) = receipt {
        #[cfg(feature="pyo3")]
        let verdicts = super::super::active::tables(db)?.2;
        #[cfg(not(feature="pyo3"))]
        let verdicts = "recipient_verdicts";
        let (matched, extent) = db.prepare_cached(&format!(
            "SELECT json_extract(result,'$.matched'),
                CASE WHEN json_extract(result,'$.coverage.verified_end')
                    THEN json_extract(result,'$.coverage.count') END FROM {verdicts} WHERE id=?"
        ))?.query_row([&contributor], |r| Ok((r.get(0)?, r.get(1)?)))?;
        History::Known { matched, extent, contributor }
    } else if db.prepare_cached(
        "SELECT 1 FROM recipient_verdicts v JOIN fitted_evaluations e ON e.id=v.evaluation
         WHERE v.entry=?1 AND e.binding!=(SELECT binding FROM fitted_evaluations WHERE id=?2) LIMIT 1"
    )?.exists(params![entry,evaluation])? {
        History::Unknown
    } else {
        History::Absent
    };
    Ok(Priority {
        generation,
        support,
        improvement,
        addition,
        prior,
        depth,
        extent,
    })
}

#[cfg(feature = "pyo3")]
#[pyo3::pyfunction]
pub fn service_priority(
    py: pyo3::Python<'_>,
    store: &super::super::store::Store,
    evaluation: &str,
    entries: Vec<String>,
) -> pyo3::PyResult<std::collections::BTreeMap<String, (u64, bool, u64)>> {
    py.detach(|| {
        store.with_db(|db| {
            entries
                .into_iter()
                .map(|entry| {
                    let (count, improvement, _, revision) = support(db, evaluation, &entry)
                        .map_err(super::super::store::sqlite_error)?;
                    Ok((entry, (count, improvement, revision)))
                })
                .collect()
        })
    })
}
