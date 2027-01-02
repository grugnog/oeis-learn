//! Only unfinished recipients have a row. Waiting age is the tick of
//! admission or the last actual service, independent of assignment epochs.
use super::priority::indexed_priority as priority;
use rusqlite::{params, Connection, OptionalExtension, Result};

pub fn install(db: &Connection) -> Result<()> {
    db.execute_batch(include_str!("../service.sql"))
}

pub fn verify(db: &Connection) -> Result<bool> {
    if !super::capacity_valid(db)? {
        return Ok(false);
    }
    db.prepare_cached(
        "SELECT 1 FROM service_clock s CROSS JOIN work_clock c
         WHERE s.singleton=1 AND s.dispatched<=c.turn
          AND s.charged_ns=coalesce((SELECT sum(charged_ns) FROM service_effort),0)
          AND NOT EXISTS(SELECT 1 FROM service_effort WHERE last NOT BETWEEN 0 AND c.tick)
          AND NOT EXISTS(SELECT 1 FROM service_work t LEFT JOIN work_items w ON w.id=t.work
                WHERE w.id IS NULL OR t.audit AND w.queue!='rare')
          AND NOT EXISTS(SELECT 1 FROM service_recipient r LEFT JOIN service_work t USING(work)
                LEFT JOIN work_pages p USING(work,page)
                WHERE t.work IS NULL OR t.audit OR p.work IS NULL OR r.waiting>c.tick
                    OR r.born<0 OR (r.cursor IS NULL AND r.depth!=0))
          AND NOT EXISTS(SELECT 1 FROM service_assignment a LEFT JOIN work_items w ON w.id=a.work
                LEFT JOIN service_recipient r USING(work,entry)
                WHERE r.work IS NULL OR w.state!='leased' OR w.epoch!=a.epoch)
          AND NOT EXISTS(SELECT 1 FROM service_assignment GROUP BY work HAVING count(decision)!=1)",
    )?
    .exists([])
}

// A new claim must never give a fresh seal to a damaged old position.
fn checked_turn(db: &Connection) -> Result<u64> {
    db.prepare_cached(
        "SELECT turn FROM work_clock CROSS JOIN service_clock
         JOIN continuation_checks ON kind=24 AND key=1 AND part=0
         WHERE value=oeis_continuation(24,1,initialized,dispatched,oldest,charged_ns)",
    )?
    .query_row([], |r| r.get(0))
}

fn seal_clock(db: &Connection) -> Result<()> {
    db.prepare_cached(
        "INSERT OR REPLACE INTO continuation_checks
         SELECT 24,1,0,oeis_continuation(24,1,initialized,dispatched,oldest,charged_ns) FROM service_clock"
    )?.execute([])?;
    Ok(())
}

#[cfg(feature = "pyo3")]
pub fn start(db: &Connection) -> Result<bool> {
    checked_turn(db)?;
    if db.table_exists(Some("temp"), "service_ready")? {
        return Ok(false);
    }
    db.execute_batch(include_str!("index.sql"))?;
    for (name, event, entry) in [
        ("verdict", "INSERT ON main.recipient_verdicts", "new.entry"),
        (
            "withdraw",
            "INSERT ON main.membership_events WHEN new.kind='withdrawal'",
            "(SELECT entry FROM recipient_verdicts WHERE id=new.verdict)",
        ),
        (
            "conflict",
            "INSERT ON main.verdict_conflicts",
            "(SELECT entry FROM recipient_verdicts WHERE id=new.verdict)",
        ),
        ("repair", "UPDATE ON main.recipient_sources", "new.entry"),
        ("revision", "UPDATE ON main.recipient_verdicts", "new.entry"),
        ("removed", "DELETE ON main.recipient_verdicts", "old.entry"),
        (
            "resolved",
            "DELETE ON main.verdict_conflicts",
            "(SELECT entry FROM recipient_verdicts WHERE id=old.verdict)",
        ),
        ("offer", "INSERT ON main.current_examples", "new.entry"),
        ("replace", "UPDATE ON main.current_examples", "new.entry"),
        ("remove", "DELETE ON main.current_examples", "old.entry"),
    ] {
        db.execute_batch(&format!(
            "CREATE TEMP TRIGGER service_{name} AFTER {event} BEGIN
               DELETE FROM service_leaders WHERE entry={entry};
               INSERT INTO service_dirty SELECT work,entry FROM service_recipient r
               WHERE entry={entry} AND NOT EXISTS (SELECT 1 FROM service_new n WHERE n.work=r.work)
               ON CONFLICT DO NOTHING; END;"
        ))?;
    }
    let first = db.execute(
        "UPDATE service_clock SET initialized=1 WHERE initialized=0",
        [],
    )? == 1;
    if first {
        seal_clock(db)?;
    }
    Ok(first)
}

fn refresh(db: &Connection) -> Result<()> {
    db.prepare_cached(
        "INSERT OR IGNORE INTO service_dirty SELECT r.work,r.entry FROM service_new n
         CROSS JOIN main.service_recipient r USING(work)",
    )?
    .execute([])?;
    db.prepare_cached("DELETE FROM service_new")?.execute([])?;
    let mut dirty = db.prepare_cached(
        "SELECT d.work,d.entry,r.depth,r.extent,r.waiting,t.evaluation,
            (SELECT count(*) FROM service_assignment WHERE entry=d.entry),coalesce(e.last,0),coalesce(e.charged_ns,0),
            EXISTS(SELECT 1 FROM recipient_verdicts WHERE entry=d.entry)
         FROM service_dirty d CROSS JOIN service_recipient r USING(work,entry)
         CROSS JOIN service_work t USING(work) LEFT JOIN service_effort e USING(entry)")?;
    let mut update =
        db.prepare_cached("INSERT OR REPLACE INTO service_ready VALUES(?,?,?,?,?,?,?)")?;
    let mut rows = dirty.query([])?;
    while let Some(row) = rows.next()? {
        let entry: String = row.get(1)?;
        // A virgin entry has neither direct evidence nor current support.
        // Avoid separate history lookups on a wide all-new match.
        let rank = if row.get::<_, bool>(9)? {
            priority(
                db,
                &row.get::<_, String>(5)?,
                &entry,
                row.get(2)?,
                row.get(3)?,
            )?
        } else {
            super::Priority {
                generation: 0,
                support: 0,
                improvement: false,
                addition: false,
                prior: super::History::Absent,
                depth: row.get(2)?,
                extent: row.get(3)?,
            }
        }
        .rank();
        update.execute(params![
            row.get::<_, String>(0)?,
            entry,
            rank.as_slice(),
            row.get::<_, u64>(4)?,
            row.get::<_, u64>(6)?,
            row.get::<_, u64>(7)?,
            row.get::<_, u64>(8)?
        ])?;
    }
    db.prepare_cached("DELETE FROM service_dirty")?
        .execute([])?;
    Ok(())
}

pub(super) fn candidate(
    db: &Connection,
    by_need: bool,
    tight: bool,
) -> Result<Option<(String, String, u64)>> {
    if !db
        // One outstanding wide execution can have many thousands of
        // members. An idle poll must not scan them while its lease is busy.
        .prepare_cached(
            "SELECT 1 FROM work_items w WHERE w.state='ready' AND w.queue='check'
             AND EXISTS(SELECT 1 FROM service_recipient r WHERE r.work=w.id)
             AND NOT EXISTS(SELECT 1 FROM work_items h WHERE h.state='leased' AND h.execution=w.execution)
             LIMIT 1",
        )?
        .exists([])?
    {
        return Ok(None);
    }
    // With little free space, keep an owner's existing cursors moving
    // before opening more. Filter *before* ordering, so a deferred sibling
    // cannot lend its age or priority to a different recipient. A fresh
    // owner with no active cursors is always eligible.
    macro_rules! eligible {
        ($source:literal, $order:literal) => {
            concat!(
                "SELECT r.work,r.entry,r.waiting FROM ", $source,
                " CROSS JOIN work_items w ON w.id=r.work
                  WHERE w.state='ready' AND w.queue='check'
                  AND NOT EXISTS(SELECT 1 FROM work_items h WHERE h.execution=w.execution AND h.state='leased')
                  AND (NOT ?1 OR NOT EXISTS(
                         SELECT 1 FROM service_recipient p WHERE p.work=r.work AND p.cursor IS NOT NULL)
                       OR EXISTS(SELECT 1 FROM service_recipient p
                         WHERE p.work=r.work AND p.entry=r.entry AND p.cursor IS NOT NULL))
                  ORDER BY ", $order, " LIMIT 1"
            )
        };
    }
    let sql = if by_need {
        refresh(db)?;
        eligible!(
            "service_ready r INDEXED BY service_order",
            "rank,owners,last,effort,r.waiting,r.work,r.entry"
        )
    } else {
        eligible!(
            "service_recipient r INDEXED BY service_fifo",
            "r.waiting,r.work,r.entry"
        )
    };
    db.prepare_cached(sql)?
        .query_row([tight], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))
        .optional()
}

#[cfg(feature = "pyo3")]
fn seal_cursor(db: &Connection, work: &str, entry: &str) -> Result<()> {
    db.prepare_cached(
        "INSERT OR REPLACE INTO continuation_checks
         SELECT 21,work,entry,oeis_continuation(21,work,entry,page,born,waiting,depth,extent,cursor)
         FROM service_recipient WHERE work=? AND entry=?",
    )?
    .execute(params![work, entry])?;
    Ok(())
}

#[cfg(feature = "pyo3")]
pub type Cursor = (String, u64, Option<u64>, Vec<u8>);

#[cfg(feature = "pyo3")]
pub fn open(
    db: &Connection,
    work: &str,
    evaluation: &str,
    audit: bool,
    pages: Vec<(u64, Vec<String>)>,
    cursors: Vec<Cursor>,
) -> Result<()> {
    let (born, waiting): (u64, u64) = db
        .prepare_cached("SELECT born,waiting FROM work_items WHERE id=?")?
        .query_row([work], |r| Ok((r.get(0)?, r.get(1)?)))?;
    if audit
        && db
            .prepare_cached(
                "SELECT 1 FROM service_work t WHERE t.work=? AND NOT audit
         AND NOT EXISTS(SELECT 1 FROM service_recipient r WHERE r.work=t.work)",
            )?
            .exists([work])?
    {
        // A repaired visible layout can still require a detached audit
        // after its earlier recipients reached their last ordinary turn.
        forget(db, work)?;
    }
    db.prepare_cached("INSERT INTO service_work VALUES(?,?,?)")?
        .execute(params![work, evaluation, audit])?;
    db.prepare_cached(
        "INSERT INTO continuation_checks VALUES(20,?1,0,oeis_continuation(20,?1,?2,?3))",
    )?
    .execute(params![work, evaluation, audit])?;
    // A predecessor can contain a million pending recipients across
    // thousands of checks. Bind one bounded page per SQL invocation and
    // seal each owner's completed projection in a single indexed scan.
    let mut add = db.prepare_cached(
        "INSERT INTO service_recipient
         SELECT ?1,value,?2,?3,?4,0,NULL,NULL FROM json_each(?5)",
    )?;
    for (page, members) in pages {
        let batch = serde_json::to_string(&members).expect("entry keys encode as JSON");
        add.execute(params![work, page, born, waiting, batch])?;
    }
    for (entry, depth, extent, cursor) in cursors {
        if db
            .prepare_cached(
                "UPDATE service_recipient SET depth=?,extent=?,cursor=? WHERE work=? AND entry=?",
            )?
            .execute(params![depth, extent, cursor, work, entry])?
            != 1
        {
            return Err(rusqlite::Error::InvalidQuery);
        }
    }
    db.prepare_cached(
        "INSERT INTO continuation_checks
         SELECT 21,work,entry,oeis_continuation(21,work,entry,page,born,waiting,depth,extent,cursor)
         FROM service_recipient WHERE work=?",
    )?
    .execute([work])?;
    Ok(())
}

pub(crate) fn assign(
    db: &Connection,
    work: &str,
    entry: &str,
    epoch: u64,
    oldest: bool,
    width: usize,
) -> Result<()> {
    let (evaluation, depth, extent, waiting, owners, last, effort): (
        String,
        u64,
        Option<u64>,
        u64,
        u64,
        u64,
        u64,
    ) = db
        .prepare_cached(
            "SELECT t.evaluation,r.depth,r.extent,r.waiting,
          (SELECT count(*) FROM service_assignment WHERE entry=r.entry),
          coalesce(e.last,0),coalesce(e.charged_ns,0)
          FROM service_recipient r JOIN service_work t USING(work)
          LEFT JOIN service_effort e USING(entry) WHERE r.work=? AND r.entry=?",
        )?
        .query_row(params![work, entry], |r| {
            Ok((
                r.get(0)?,
                r.get(1)?,
                r.get(2)?,
                r.get(3)?,
                r.get(4)?,
                r.get(5)?,
                r.get(6)?,
            ))
        })?;
    let turn = checked_turn(db)? - 1;
    let current = priority(db, &evaluation, entry, depth, extent)?;
    let decision = serde_json::json!({
        "priority":current,"oldest":oldest,"waiting":waiting,"turn":turn,
        "reservation":crate::workers::scheduler::reserved_queue(turn),
        "owners":owners,"last":last,"charged_ns":effort,
    })
    .to_string();
    // Reassemble at most one page of equally fresh or resumed streams.
    // A resumed cursor is checked before merging, never silently reset.
    db.prepare_cached(
        "INSERT INTO service_assignment
          SELECT r.work,r.entry,?3,CASE WHEN r.entry=?2 THEN ?4 END
          FROM service_recipient p JOIN service_recipient r USING(work,page)
          WHERE p.work=?1 AND p.entry=?2 AND (p.cursor IS NULL)=(r.cursor IS NULL)
          ORDER BY r.entry=?2 DESC,r.waiting,r.entry LIMIT ?5",
    )?
    .execute(params![work, entry, epoch, decision, width])?;
    db.prepare_cached(
        "INSERT INTO continuation_checks
         SELECT 22,work,entry,oeis_continuation(22,work,entry,epoch,decision)
         FROM service_assignment WHERE work=?",
    )?
    .execute([work])?;
    db.prepare_cached("UPDATE service_clock SET dispatched=dispatched+1,oldest=oldest+?")?
        .execute([oldest])?;
    seal_clock(db)
}

pub(crate) fn release(db: &Connection, work: &str) -> Result<()> {
    if db
        .prepare_cached("DELETE FROM service_assignment WHERE work=?")?
        .execute([work])?
        != 0
    {
        db.prepare_cached("DELETE FROM continuation_checks WHERE kind=22 AND key=?")?
            .execute([work])?;
    }
    Ok(())
}

pub(crate) fn forget(db: &Connection, work: &str) -> Result<()> {
    release(db, work)?;
    if db
        .prepare_cached("DELETE FROM service_work WHERE work=?")?
        .execute([work])?
        != 0
    {
        db.prepare_cached("DELETE FROM service_recipient WHERE work=?")?
            .execute([work])?;
        // Retire the marker after deleting the members. During a private
        // fold there is no materialized rank to delete per recipient.
        if db.table_exists(Some("temp"), "service_new")? {
            db.prepare_cached("DELETE FROM service_new WHERE work=?")?
                .execute([work])?;
        }
        db.prepare_cached("DELETE FROM continuation_checks WHERE kind IN (20,21) AND key=?")?
            .execute([work])?;
    }
    Ok(())
}

#[cfg(feature = "pyo3")]
pub fn commit(
    db: &Connection,
    work: &str,
    epoch: u64,
    elapsed: u64,
    beneficiaries: Vec<String>,
    settled: Vec<String>,
    pending: Vec<Cursor>,
) -> Result<()> {
    use std::collections::BTreeSet;
    checked_turn(db)?;
    let assigned = db
        .prepare_cached(
            "SELECT a.entry FROM service_assignment a
             JOIN continuation_checks c ON c.kind=22 AND c.key=a.work AND c.part=a.entry
             JOIN service_recipient r ON a.work=r.work AND a.entry=r.entry
             JOIN continuation_checks p ON p.kind=21 AND p.key=r.work AND p.part=r.entry
             WHERE a.work=? AND a.epoch=?
             AND c.value=oeis_continuation(22,a.work,a.entry,a.epoch,a.decision)
             AND p.value=oeis_continuation(21,r.work,r.entry,r.page,r.born,r.waiting,r.depth,r.extent,r.cursor)",
        )?
        .query_map(params![work, epoch], |r| r.get::<_, String>(0))?
        .collect::<Result<BTreeSet<_>>>()?;
    let supplied: BTreeSet<_> = settled
        .iter()
        .chain(pending.iter().map(|p| &p.0))
        .cloned()
        .collect();
    let served: BTreeSet<_> = beneficiaries.into_iter().collect();
    if assigned.is_empty()
        || assigned != supplied
        || assigned.len() != settled.len() + pending.len()
        || served.is_empty()
        || !served.is_subset(&assigned)
    {
        return Err(rusqlite::Error::InvalidQuery);
    }
    let tick: u64 = db
        .prepare_cached("SELECT tick FROM work_clock")?
        .query_row([], |r| r.get(0))?;
    let n = served.len() as u64;
    for (i, entry) in served.iter().enumerate() {
        let share = elapsed / n + u64::from((i as u64) < elapsed % n);
        if db.prepare_cached(
            "INSERT INTO service_effort VALUES(?,?,?,1) ON CONFLICT(entry)
             DO UPDATE SET charged_ns=charged_ns+excluded.charged_ns,last=excluded.last,turns=turns+1
             WHERE EXISTS(SELECT 1 FROM continuation_checks WHERE kind=23 AND key=service_effort.entry
              AND part=0 AND value=oeis_continuation(23,service_effort.entry,
                service_effort.charged_ns,service_effort.last,service_effort.turns))"
        )?.execute(params![entry,share,tick])? != 1 {
            return Err(rusqlite::Error::InvalidQuery);
        }
        db.prepare_cached(
            "INSERT OR REPLACE INTO continuation_checks
             SELECT 23,entry,0,oeis_continuation(23,entry,charged_ns,last,turns)
             FROM service_effort WHERE entry=?",
        )?
        .execute([entry])?;
    }
    db.prepare_cached("UPDATE service_clock SET charged_ns=charged_ns+?")?
        .execute([elapsed])?;
    seal_clock(db)?;
    for entry in settled {
        db.prepare_cached("DELETE FROM service_recipient WHERE work=? AND entry=?")?
            .execute(params![work, entry])?;
        db.prepare_cached("DELETE FROM continuation_checks WHERE kind=21 AND key=? AND part=?")?
            .execute(params![work, entry])?;
    }
    for (entry, depth, extent, cursor) in pending {
        if db.prepare_cached(
            "UPDATE service_recipient SET depth=?1,extent=?2,cursor=?3,waiting=CASE WHEN ?4 THEN ?5 ELSE waiting END
             WHERE work=?6 AND entry=?7 AND depth<=?1 AND (extent IS NULL OR extent=?2)"
        )?.execute(params![depth,extent,cursor,served.contains(&entry),tick,work,entry])?!=1 {
            return Err(rusqlite::Error::InvalidQuery);
        }
        seal_cursor(db, work, &entry)?;
    }
    release(db, work)
}
