//! Select against the same connection as publication. A released lease or
//! new sibling is visible to the next claim, even within one poll group.
mod priority;
pub(super) mod service;
#[cfg(feature = "pyo3")]
pub(super) use priority::service_priority;
pub use priority::{priority, History, Priority};
pub use service::{install, verify};

use crate::workers::scheduler::reserved_queue;
use rusqlite::{params, params_from_iter, Connection, OptionalExtension, Result};

pub fn active(db: &Connection) -> Result<(u64, u64)> {
    // Paused reviews keep their durable reservation. Only look for the
    // optional review schema if there is maintenance work to subtract.
    let (count, charge, reviews): (u64, u64, bool) = db
        .prepare_cached(
            "SELECT active,charge,
                CASE WHEN EXISTS(SELECT 1 FROM work_items WHERE state='ready' AND queue='maintenance')
                     THEN EXISTS(SELECT 1 FROM sqlite_schema WHERE name='review_runnable')
                     ELSE 0 END FROM work_flow",
        )?
        .query_row([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))?;
    if !reviews {
        return Ok((count, charge));
    }
    db.prepare_cached(
        "SELECT ?1-count(*),?2-coalesce(sum(bytes+extra),0)
         FROM work_items w JOIN work_load USING(id) WHERE state='ready' AND queue='maintenance'
         AND NOT EXISTS(SELECT 1 FROM review_runnable WHERE work=w.id)",
    )?
    .query_row(params![count, charge], |r| Ok((r.get(0)?, r.get(1)?)))
}

pub fn ready_training(db: &Connection) -> Result<u64> {
    db.prepare_cached("SELECT ready FROM screen_capacity")?
        .query_row([], |r| r.get(0))
}

pub fn fresh_pending(db: &Connection) -> Result<bool> {
    db.prepare_cached("SELECT fresh>0 FROM screen_capacity")?
        .query_row([], |r| r.get(0))
}

pub(super) fn capacity_valid(db: &Connection) -> Result<bool> {
    db.query_row(
        "WITH actual AS (SELECT execution, sum(state='ready' AND queue!='maintenance') n,
          sum(state='leased') leased, sum(state='ready' AND queue='fresh') fresh,
          sum(state='leased' AND queue='fresh') serving FROM work_items
          WHERE state='leased' OR (state='ready' AND queue!='maintenance') GROUP BY execution)
        SELECT EXISTS(SELECT 1 FROM screen_capacity WHERE
          ready=(SELECT count(*) FROM actual WHERE n>0 AND NOT leased) AND
          fresh=(SELECT count(*) FROM actual WHERE serving OR (fresh AND NOT leased)))
        AND (SELECT count(*) FROM actual)=(SELECT count(*) FROM screen_runnable)
        AND NOT EXISTS(SELECT 1 FROM actual a LEFT JOIN screen_runnable r USING(execution)
          WHERE a.n IS NOT r.n OR a.leased IS NOT r.leased OR a.fresh IS NOT r.fresh
            OR a.serving IS NOT r.serving)",
        [],
        |row| row.get(0),
    )
}

pub fn record_intake(db: &Connection, admitted: u64) -> Result<()> {
    super::ledger::atomic(db, || {
        let (count, _) = active(db)?;
        let prior = count
            .checked_sub(admitted)
            .ok_or(rusqlite::Error::InvalidQuery)?;
        db.prepare_cached("INSERT OR REPLACE INTO work_intake SELECT 1,?,turn+? FROM work_clock")?
            .execute(params![prior, count])?;
        db.prepare_cached(
            "INSERT OR REPLACE INTO continuation_checks
             SELECT 7,1,0,oeis_continuation(7,1,prior,next_turn) FROM work_intake",
        )?
        .execute([])?;
        Ok(())
    })
}

pub fn awaiting_service(db: &Connection) -> Result<bool> {
    // Permit another page after matching retirements or one full rotation
    // of active owners. The logical turn is persistent across restarts.
    let prior = db
        .prepare_cached("SELECT prior FROM work_intake CROSS JOIN work_clock WHERE turn<next_turn")?
        .query_row([], |r| r.get::<_, i64>(0))
        .optional()?;
    match prior {
        Some(n) => Ok(active(db)?.0 as i64 > n),
        None => Ok(false),
    }
}

pub fn training_room(db: &Connection, idle: usize, queued: usize, refill: bool) -> Result<usize> {
    let review: bool = db
        .prepare_cached(
            "SELECT EXISTS(SELECT 1 FROM work_items WHERE queue='maintenance' AND state!='parked')",
        )?
        .query_row([], |r| r.get(0))?;
    let width = match (review, refill) {
        (true, true) => 0,
        (true, false) => 1,
        (false, _) => 8,
    };
    Ok(idle.saturating_mul(width).saturating_sub(queued))
}

/// Distinct prepared statements allow SQLite to use work_class for a
/// reservation and work_fifo for the fallback. Among check siblings only
/// the earliest birth can run.
pub struct Choice {
    pub work: String,
    pub recipient: Option<String>,
    pub oldest: bool,
}

pub fn next_ready(
    db: &Connection,
    turn: u64,
    review: bool,
    only_review: Option<&str>,
    tight: bool,
) -> Result<Option<Choice>> {
    // Build each pair of cache keys once, without formatting SQL per lease.
    macro_rules! queries {
        ($filter:literal) => {
            (queries!($filter, " AND queue=?"), queries!($filter, ""))
        };
        ($filter:literal, $class:literal) => {
            concat!(
                "SELECT id,waiting FROM work_items w WHERE state='ready'
                 AND (w.queue!='check' OR NOT EXISTS(SELECT 1 FROM service_work t WHERE t.work=w.id))
                 AND NOT EXISTS(SELECT 1 FROM work_items other
                            WHERE other.execution=w.execution AND other.state='leased')
                 AND (w.queue!='check' OR NOT EXISTS(
                       SELECT 1 FROM work_items o WHERE o.execution=w.execution
                         AND o.queue='check' AND o.state='ready' AND o.born<w.born))",
                $filter,
                $class,
                " ORDER BY waiting,id LIMIT 1"
            )
        };
    }
    let only = only_review.filter(|id| review && !id.is_empty());
    let (reservation, fallback) = match (review, only) {
        (false, _) => queries!(""),
        (true, Some(_)) => queries!(" AND w.id IN (SELECT work FROM review_runnable WHERE id=?)"),
        (true, None) => {
            queries!(" AND (w.queue!='maintenance' OR w.id IN (SELECT work FROM review_runnable))")
        }
    };
    let managed = |(work, entry, _), oldest| Choice {
        work,
        recipient: Some(entry),
        oldest,
    };
    let plain = |work, oldest| Choice {
        work,
        recipient: None,
        oldest,
    };
    if let Some(class) = reserved_queue(turn) {
        if only.is_none() && class == "rare" {
            // The old queue label remains readable. A detached audit and a
            // deliberate retry share the turn without starving each other.
            let audit = (turn / 6) % 2 != 0;
            if let Some(work) = db
                .prepare_cached(queries!(
                    " AND EXISTS(SELECT 1 FROM service_work t WHERE t.work=w.id AND t.audit)=?",
                    " AND queue='rare'"
                ))?
                .query_row([audit], |r| r.get(0))
                .optional()?
            {
                return Ok(Some(plain(work, false)));
            }
        }
        if only.is_none() && class == "check" {
            if let Some(candidate) = service::candidate(db, true, tight)? {
                return Ok(Some(managed(candidate, false)));
            }
        }
        let reserved = db
            .prepare_cached(reservation)?
            .query_row(params_from_iter(only.into_iter().chain([class])), |r| {
                r.get(0)
            })
            .optional()?;
        if let Some(work) = reserved {
            return Ok(Some(plain(work, false)));
        }
    }
    let row: Option<(String, u64)> = db
        .prepare_cached(fallback)?
        .query_row(params_from_iter(only), |r| Ok((r.get(0)?, r.get(1)?)))
        .optional()?;
    if only.is_none() {
        if let Some(candidate) = service::candidate(db, false, tight)? {
            if row
                .as_ref()
                .is_none_or(|(work, tick)| (candidate.2, &candidate.0) < (*tick, work))
            {
                return Ok(Some(managed(candidate, true)));
            }
        }
    }
    Ok(row.map(|(work, _)| plain(work, true)))
}
