//! Select against the same connection as publication. A released lease or
//! new sibling is visible to the next claim, even within one poll group.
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
    db.prepare_cached(
        "SELECT count(DISTINCT execution) FROM work_items w
         WHERE state='ready' AND queue!='maintenance' AND NOT EXISTS(
            SELECT 1 FROM work_items l WHERE l.execution=w.execution AND l.state='leased')",
    )?
    .query_row([], |r| r.get(0))
}

pub fn fresh_pending(db: &Connection) -> Result<bool> {
    db.prepare_cached(
        "SELECT EXISTS(SELECT 1 FROM work_items w WHERE state!='parked' AND queue='fresh'
            AND (state='leased' OR (state='ready' AND NOT EXISTS(
                SELECT 1 FROM work_items l WHERE l.execution=w.execution AND l.state='leased'))))",
    )?
    .query_row([], |r| r.get(0))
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
pub fn next_ready(
    db: &Connection,
    turn: u64,
    review: bool,
    only_review: Option<&str>,
) -> Result<Option<String>> {
    // Build each pair of cache keys once, without formatting SQL per lease.
    macro_rules! queries {
        ($filter:literal) => {
            (queries!($filter, " AND queue=?"), queries!($filter, ""))
        };
        ($filter:literal, $class:literal) => {
            concat!(
                "SELECT id FROM work_items w WHERE state='ready'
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
    if let Some(class) = reserved_queue(turn) {
        let reserved = db
            .prepare_cached(reservation)?
            .query_row(params_from_iter(only.into_iter().chain([class])), |r| {
                r.get(0)
            })
            .optional()?;
        if reserved.is_some() {
            return Ok(reserved);
        }
    }
    db.prepare_cached(fallback)?
        .query_row(params_from_iter(only), |r| r.get(0))
        .optional()
}
