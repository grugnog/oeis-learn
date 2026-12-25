//! Select against the same connection as publication. A released lease or
//! new sibling is visible to the next claim, even within one poll group.
use crate::workers::scheduler::reserved_queue;
use rusqlite::{params, Connection, OptionalExtension, Result};

pub fn active(db: &Connection) -> Result<(u64, u64)> {
    let (count, charge): (u64, u64) = db
        .prepare_cached("SELECT active,charge FROM work_flow")?
        .query_row([], |row| Ok((row.get(0)?, row.get(1)?)))?;
    // Paused reviews keep their durable reservation. The review tables
    // do not exist in legacy ledgers.
    let reviews: bool = db
        .prepare_cached(
            "SELECT EXISTS(SELECT 1 FROM work_items WHERE state='ready' AND queue='maintenance')
         AND EXISTS(SELECT 1 FROM sqlite_schema WHERE name='review_runnable')",
        )?
        .query_row([], |r| r.get(0))?;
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
    let (count, _) = active(db)?;
    db.prepare_cached("INSERT OR REPLACE INTO work_intake SELECT 1,?1-?2,turn+?1 FROM work_clock")?
        .execute(params![count, admitted])?;
    Ok(())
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
    let mut sql = String::from(
        "SELECT id FROM work_items w WHERE state='ready'
         AND NOT EXISTS(SELECT 1 FROM work_items other
                    WHERE other.execution=w.execution AND other.state='leased')
         AND (w.queue!='check' OR NOT EXISTS(
               SELECT 1 FROM work_items o WHERE o.execution=w.execution
                 AND o.queue='check' AND o.state='ready' AND o.born<w.born))",
    );
    let mut args = Vec::new();
    if review {
        if let Some(id) = only_review.filter(|s| !s.is_empty()) {
            sql.push_str(" AND w.id IN (SELECT work FROM review_runnable WHERE id=?)");
            args.push(id);
        } else {
            sql.push_str(
                " AND (w.queue!='maintenance' OR w.id IN (SELECT work FROM review_runnable))",
            );
        }
    }
    const ORDER: &str = " ORDER BY waiting,id LIMIT 1";
    if let Some(class) = reserved_queue(turn) {
        args.push(class);
        let reserved = db
            .prepare_cached(&format!("{sql} AND queue=?{ORDER}"))?
            .query_row(rusqlite::params_from_iter(&args), |r| r.get(0))
            .optional()?;
        if reserved.is_some() {
            return Ok(reserved);
        }
        args.pop();
    }
    sql.push_str(ORDER);
    db.prepare_cached(&sql)?
        .query_row(rusqlite::params_from_iter(args), |r| r.get(0))
        .optional()
}
