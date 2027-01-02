//! Bounded review enrollment and reservation on the publisher's connection.
//! The request mailbox cannot grant itself work. The caller binds its input
//! to a verified image before the first page. Later pages read the persisted
//! watermarks and sibling cursor inside the publication transaction.
use super::{
    schedule,
    store::{sqlite_error, Store},
};
use pyo3::{exceptions::PyValueError, prelude::*};
use rusqlite::{named_params, params, Connection, OptionalExtension, Result};

type Cut = [i64; 4];
type Cursor = [i64; 5];
type Source = (String, String, String);
type Page = (Vec<Source>, Option<Cursor>);
const REPAIRS: &str = "original-rechecks";

fn exists(db: &Connection, table: &str) -> Result<bool> {
    db.prepare_cached("SELECT EXISTS(SELECT 1 FROM sqlite_schema WHERE name=?)")?
        .query_row([table], |r| r.get(0))
}

fn watermark(db: &Connection) -> Result<Cut> {
    let mut marks = [0; 4];
    for (index, table) in [
        "historical_audits",
        "recipient_verdicts",
        "original_rechecks",
        "fitted_proposals",
    ]
    .iter()
    .enumerate()
    {
        if exists(db, table)? {
            marks[index] = db
                .prepare_cached(&format!("SELECT coalesce(max(rowid),0) FROM {table}"))?
                .query_row([], |r| r.get(0))?;
        }
    }
    Ok(marks)
}

#[pyfunction]
fn review_watermark(py: Python<'_>, store: &Store) -> PyResult<Cut> {
    py.detach(|| store.with_db(|db| watermark(db).map_err(sqlite_error)))
}

// Omit reusable rows before ranking, so they never consume an entry's turn.
const ORDER: &str = "
    WITH candidates AS (
        SELECT rowid AS source,id,entry,representative,
            CASE WHEN reason LIKE '%cap%' AND json_extract(data,'$.coverage.count')>matched THEN 2
                 WHEN reason LIKE '%cap%' OR reason='extension' THEN 1 ELSE 0 END AS priority
        FROM historical_audits WHERE rowid>:previous AND rowid<=:through
        AND (:qualify=0 OR status!='reusable')),
    ranked AS (
        SELECT *,row_number() OVER(
            PARTITION BY entry ORDER BY priority DESC,representative DESC,id) AS ordinal FROM candidates)
    SELECT :qualify, row_number() OVER(ORDER BY ordinal,priority DESC,entry,id) AS position, source
    FROM ranked";

// The two full orders differ only in whether reusable rows take a turn.
// Compute both ordinals in the same window over the compact immutable
// inputs. Each (mode, entry, ordinal) is unique, so the second sort needs
// neither a duplicate identity nor an expanded historical audit.
const BOTH_ORDERS: &str = "
    WITH candidates AS (
        SELECT e.ordinal AS source,e.entry,e.identity,e.representative,e.status!='reusable' AS pending,
            CASE WHEN p.reason LIKE '%cap%' AND json_extract(p.data,'$.coverage.count')>e.matched THEN 2
                 WHEN p.reason LIKE '%cap%' OR p.reason='extension' THEN 1 ELSE 0 END AS priority
        FROM audit_events e CROSS JOIN audit_profiles p ON p.id=e.profile WHERE e.ordinal>0),
    ranked AS (
        SELECT source,entry,priority,pending,row_number() OVER preference AS full,
            sum(pending) OVER preference AS qualification FROM candidates
        WINDOW preference AS (PARTITION BY entry ORDER BY priority DESC,representative DESC,identity
                              ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)),
    modes(qualify) AS (VALUES(0),(1))
    SELECT qualify,source FROM ranked CROSS JOIN modes WHERE qualify=0 OR pending
    ORDER BY qualify,CASE qualify WHEN 0 THEN full ELSE qualification END,priority DESC,entry";

// Each record ends at the indexed position. A page of up to 64 members,
// including its lookahead, spans at most two 128-member records.
const RANK_BLOCK: usize = 128;

fn pack_ranks(db: &Connection, through: i64) -> Result<()> {
    let mut order = db.prepare(BOTH_ORDERS)?;
    let mut rows = order.query([])?;
    let mut insert = db.prepare("INSERT INTO audit_order VALUES(?,?,?)")?;
    let mut block = Vec::with_capacity(8 * RANK_BLOCK);
    let mut mode = false;
    let mut position = 0i64;
    while let Some(row) = rows.next()? {
        let qualify = row.get::<_, bool>(0)?;
        if qualify != mode {
            if !block.is_empty() {
                insert.execute(params![mode, position, block])?;
                block.clear();
            }
            mode = qualify;
            position = 0;
        }
        let source = row.get::<_, i64>(1)?;
        if through <= u32::MAX as i64 {
            block.extend_from_slice(&(source as u32).to_le_bytes());
        } else {
            block.extend_from_slice(&source.to_le_bytes());
        }
        position += 1;
        if position % RANK_BLOCK as i64 == 0 {
            insert.execute(params![mode, position, block])?;
            block.clear();
        }
    }
    if !block.is_empty() {
        insert.execute(params![mode, position, block])?;
    }
    Ok(())
}

fn rank_page(
    db: &Connection,
    qualify: bool,
    through: i64,
    position: i64,
    size: i64,
) -> Result<String> {
    let mut read = db.prepare_cached(
        "SELECT position,source FROM audit_order WHERE qualify=? AND position>? ORDER BY position LIMIT 2")?;
    let mut rows = read.query(params![qualify, position])?;
    let width = if through <= u32::MAX as i64 { 4 } else { 8 };
    let mut page = Vec::with_capacity(size as usize);
    while let Some(row) = rows.next()? {
        let end: i64 = row.get(0)?;
        let bytes = row.get_ref(1)?.as_blob()?;
        let count = bytes.len() / width;
        let start = end - count as i64;
        if count == 0
            || count > RANK_BLOCK
            || bytes.len() % width != 0
            || start < 0
            || start > position + page.len() as i64
            || start % RANK_BLOCK as i64 != 0
        {
            return Err(rusqlite::Error::InvalidQuery);
        }
        for token in bytes
            .chunks_exact(width)
            .skip((position - start).max(0) as usize)
        {
            let mut raw = [0u8; 8];
            raw[..width].copy_from_slice(token);
            let source = i64::from_le_bytes(raw);
            if !(1..=through).contains(&source) {
                return Err(rusqlite::Error::InvalidQuery);
            }
            page.push(source);
            if page.len() == size as usize {
                break;
            }
        }
        if page.len() == size as usize {
            break;
        }
    }
    serde_json::to_string(&page).map_err(|_| rusqlite::Error::InvalidQuery)
}

// A rowid is a cursor, not a count. Rank only the immutable audit fields.
// The frozen image authenticates this table together with the order. The
// range cache is connection-local and never survives a restore.
fn rank_cut(db: &Connection, previous: i64, through: i64) -> Result<(i64, Vec<u8>)> {
    use sha2::{Digest, Sha256};
    let mut sum = Sha256::new();
    sum.update(b"review-rank/v1");
    sum.update(previous.to_be_bytes());
    sum.update(through.to_be_bytes());
    let header: String = db.query_row(
        "SELECT json_array(snapshot,epoch) FROM discovery_epoch",
        [],
        |row| row.get(0),
    )?;
    sum.update(header);
    let mut stmt = db.prepare_cached(
        "SELECT json_array(rowid,id,entry,representative,status,reason,
            CASE WHEN reason LIKE '%cap%' THEN json_extract(data,'$.coverage.count')>matched END)
         FROM historical_audits WHERE rowid>? AND rowid<=? ORDER BY rowid",
    )?;
    let mut rows = stmt.query([previous, through])?;
    let mut count = 0;
    while let Some(row) = rows.next()? {
        let value: String = row.get(0)?;
        sum.update(value.as_bytes());
        count += 1;
    }
    Ok((count, sum.finalize().to_vec()))
}

// Installed v1 orders predate both the approval-time import seal and the
// trigger guard. Only those archives may use this expensive compatibility
// check. Compare every source position against the original reference SQL.
pub(super) fn verify_legacy_order(db: &Connection) -> Result<bool> {
    if !db.query_row(
        "SELECT (SELECT count(*) FROM audit_rank_cut)=1
         AND EXISTS(SELECT 1 FROM audit_rank_cut a JOIN discovery_epoch d
            ON a.epoch=d.epoch AND a.snapshot=d.snapshot
            WHERE a.version=1 AND through=coalesce((SELECT max(ordinal) FROM audit_events),0))
         AND NOT EXISTS(SELECT 1 FROM sqlite_schema WHERE name GLOB 'invalidate_rank_*')
         AND EXISTS(SELECT 1 FROM evidence_inventory WHERE id=1
            AND json_type(CAST(data AS TEXT),'$.imported') IS NULL
            AND json_type(CAST(data AS TEXT),'$.transition') IS NULL)
         AND NOT EXISTS(SELECT 1 FROM audit_order WHERE qualify NOT IN (0,1))",
        [],
        |r| r.get::<_, bool>(0),
    )? {
        return Ok(false);
    }
    let (through, n, digest): (i64, i64, Vec<u8>) =
        db.query_row("SELECT through,n,root FROM audit_rank_cut", [], |r| {
            Ok((r.get(0)?, r.get(1)?, r.get(2)?))
        })?;
    if rank_cut(db, 0, through)? != (n, digest) {
        return Ok(false);
    }
    let mut expected = db.prepare(ORDER)?;
    let mut saved =
        db.prepare("SELECT position,source FROM audit_order WHERE qualify=? ORDER BY position")?;
    for mode in [0, 1] {
        let mut rows =
            expected.query(named_params! {":through":through,":previous":0,":qualify":mode})?;
        let mut actual = saved.query([mode])?;
        while let Some(row) = rows.next()? {
            let Some(stored) = actual.next()? else {
                return Ok(false);
            };
            if row.get_ref(1)? != stored.get_ref(0)? || row.get_ref(2)? != stored.get_ref(1)? {
                return Ok(false);
            }
        }
        if actual.next()?.is_some() {
            return Ok(false);
        }
    }
    Ok(true)
}

fn index_history(db: &Connection, temporary: bool) -> Result<()> {
    let through: i64 = db.query_row(
        "SELECT coalesce(max(rowid),0) FROM historical_audits",
        [],
        |r| r.get(0),
    )?;
    let mode = if temporary { "TEMP" } else { "" };
    db.execute(
        &format!(
            "CREATE {mode} TABLE audit_order(qualify INTEGER,position INTEGER,source INTEGER,
                  PRIMARY KEY(qualify,position)) WITHOUT ROWID"
        ),
        [],
    )?;
    let (count, root) = rank_cut(db, 0, through)?;
    db.execute(
        &format!(
            "CREATE {mode} TABLE audit_rank_cut(
        version INTEGER,through INTEGER,n INTEGER,root BLOB,snapshot TEXT,epoch INTEGER)"
        ),
        [],
    )?;
    db.execute(
        "INSERT INTO audit_rank_cut SELECT 1,?,?,?,snapshot,epoch FROM discovery_epoch",
        params![through, count, root],
    )?;
    // A compact import seals its occurrence partition and both rank
    // orders together. The outer work-image digest authenticates them on
    // open. On the writable copy invalidate that proof transactionally on
    // any change, even a same-count substitution or a rank-only change.
    if !temporary && exists(db, "audit_events")? {
        pack_ranks(db, through)?;
        db.execute_batch(
            "UPDATE audit_rank_cut SET version=3;
            CREATE TABLE audit_rank_guard AS SELECT * FROM audit_rank_cut;",
        )?;
        for table in [
            "audit_events",
            "audit_profiles",
            "audit_order",
            "audit_rank_cut",
        ] {
            for op in ["INSERT", "UPDATE", "DELETE"] {
                db.execute_batch(&format!(
                    "CREATE TRIGGER invalidate_rank_{table}_{op} AFTER {op} ON {table}
                     BEGIN DELETE FROM audit_rank_guard; END;"
                ))?;
            }
        }
    } else {
        let mut insert = db.prepare(&format!("INSERT INTO audit_order {ORDER}"))?;
        for qualify in [0, 1] {
            insert.execute(named_params! {":previous":0,":through":through,":qualify":qualify})?;
        }
    }
    Ok(())
}

#[pyfunction]
#[pyo3(signature=(store, *, temporary=false))]
fn review_index(py: Python<'_>, store: &Store, temporary: bool) -> PyResult<()> {
    py.detach(|| store.with_db(|db| index_history(db, temporary).map_err(sqlite_error)))
}

fn history(
    db: &Connection,
    qualify: bool,
    previous: i64,
    through: i64,
    position: i64,
    size: i64,
    page: &mut Vec<Source>,
) -> Result<i64> {
    let has_index = previous == 0 && db.query_row(
        "SELECT count(*)=2 FROM (SELECT name FROM sqlite_schema
            UNION SELECT name FROM temp.sqlite_schema) WHERE name IN ('audit_order','audit_rank_cut')",
        [], |r|r.get::<_,bool>(0))?;
    let guarded = has_index && exists(db, "audit_rank_guard")?;
    let version: i64 = if guarded {
        db.query_row("SELECT version FROM audit_rank_cut", [], |row| row.get(0))?
    } else {
        1
    };
    if guarded
        && !db.query_row(
            "SELECT EXISTS(SELECT 1 FROM audit_rank_guard JOIN audit_rank_cut
          USING(version,through,n,root,snapshot,epoch) WHERE version IN (2,3))
          AND 12=(SELECT count(*) FROM sqlite_schema
                  WHERE type='trigger' AND name GLOB 'invalidate_rank_*')",
            [],
            |r| r.get::<_, bool>(0),
        )?
    {
        return Err(rusqlite::Error::InvalidQuery);
    }
    let indexed = has_index
        && db.query_row(
            "SELECT EXISTS(SELECT 1 FROM audit_rank_cut a JOIN discovery_epoch d
                ON d.snapshot=a.snapshot AND d.epoch=a.epoch WHERE version=? AND through=?
                AND n=coalesce((SELECT max(position) FROM audit_order WHERE qualify=0),0))",
            [version, through],
            |r| r.get::<_, bool>(0),
        )?;
    let mut packed = None;
    let order = if indexed {
        if position == 0 && !guarded {
            let (count, root) = rank_cut(db, previous, through)?;
            if !db.query_row(
                "SELECT EXISTS(SELECT 1 FROM audit_rank_cut WHERE n=? AND root=?)",
                params![count, root],
                |r| r.get::<_, bool>(0),
            )? {
                return Err(rusqlite::Error::InvalidQuery);
            }
        }
        if version == 3 {
            packed = Some(rank_page(db, qualify, through, position, size + 1)?);
            "SELECT :position+key+1 AS position,value AS source FROM json_each(:ranks)"
        } else {
            "SELECT * FROM audit_order WHERE qualify=:qualify"
        }
    } else {
        // One bounded lifetime per connection. Switching scope evicts the
        // previous range. Publish the key only after the sort succeeds.
        db.execute_batch("CREATE TEMP TABLE IF NOT EXISTS review_range(
                  qualify INTEGER,position INTEGER PRIMARY KEY,source INTEGER);
            CREATE TEMP TABLE IF NOT EXISTS review_cut(
                  lo INTEGER,hi INTEGER,mode INTEGER,n INTEGER,root BLOB,snapshot TEXT,epoch INTEGER);")?;
        let current = db
            .query_row(
                "SELECT n,root FROM temp.review_cut c JOIN discovery_epoch d
            ON c.snapshot=d.snapshot AND c.epoch=d.epoch WHERE lo=? AND hi=? AND mode=?",
                params![previous, through, qualify],
                |r| Ok((r.get::<_, i64>(0)?, r.get::<_, Vec<u8>>(1)?)),
            )
            .optional()?;
        if position == 0 || current.is_none() {
            let cut = rank_cut(db, previous, through)?;
            if current.as_ref() != Some(&cut) {
                db.execute_batch("DELETE FROM temp.review_cut; DELETE FROM temp.review_range")?;
                db.execute(
                    &format!("INSERT INTO temp.review_range {ORDER}"),
                    named_params! {":previous":previous,":through":through,":qualify":qualify},
                )?;
                db.execute("INSERT INTO temp.review_cut SELECT ?,?,?,?,?,snapshot,epoch FROM discovery_epoch",
                    params![previous,through,qualify,cut.0,cut.1])?;
            }
        }
        "SELECT * FROM temp.review_range WHERE qualify=:qualify"
    };
    let blocked = if exists(db, "rewrite_revocations")? {
        "OR EXISTS(SELECT 1 FROM rewrite_revocations r
          WHERE r.version=json_extract(original,'$.history.version')
          AND r.rule IN (SELECT value FROM json_each(original,'$.history.trace')))"
    } else {
        ""
    };
    // The installed store indexes the 32-byte identity. Seek that key
    // before checking its exact public spelling. Expanded tables already
    // index the text id. A self LEFT JOIN can scan the entire nullable side.
    let locate = if exists(db, "audit_events")? {
        "AND h.rowid=(SELECT ordinal FROM audit_events
             WHERE identity=unhex(json_extract(a.data,'$.original_ref')))"
    } else {
        ""
    };
    let mut statement = db.prepare_cached(&format!("WITH page AS MATERIALIZED (
            SELECT position,source FROM ({order}) WHERE position>:position ORDER BY position LIMIT :size),
        selected AS (
            SELECT page.position,a.*,coalesce(
                (SELECT h.data FROM historical_audits h WHERE h.id=json_extract(a.data,'$.original_ref') {locate}),
                a.data) AS original
            FROM page JOIN historical_audits a ON a.rowid=page.source)
        SELECT id,entry,
            CASE WHEN reason='revoked_proof' OR json_extract(data,'$.revoked') {blocked}
                   OR (verdict IS NOT NULL AND NOT EXISTS(
                        SELECT 1 FROM current_support c WHERE c.verdict=selected.verdict))
                   OR (:qualify=0 AND json_extract(original,'$.history.original') IS NULL)
                 THEN 'unavailable' ELSE status END
        FROM selected ORDER BY position"))?;
    for (parameter, value) in [
        (":previous", previous),
        (":through", through),
        (":qualify", qualify as i64),
        (":position", position),
        (":size", size + 1),
    ] {
        if let Some(i) = statement.parameter_index(parameter)? {
            statement.raw_bind_parameter(i, value)?;
        }
    }
    if let Some(ranks) = packed {
        let index = statement
            .parameter_index(":ranks")?
            .ok_or(rusqlite::Error::InvalidQuery)?;
        statement.raw_bind_parameter(index, ranks)?;
    }
    let mut rows = statement.raw_query();
    for _ in 0..size {
        let Some(row) = rows.next()? else {
            return Ok(through);
        };
        page.push((row.get(0)?, row.get(1)?, row.get(2)?));
    }
    Ok(if rows.next()?.is_some() {
        position + size
    } else {
        through
    })
}

fn links(
    db: &Connection,
    index: usize,
    previous: Cut,
    through: Cut,
    cursor: &mut Cursor,
    size: i64,
    page: &mut Vec<Source>,
) -> Result<()> {
    // Cover new verdicts x captured proposals first. The inverse pass
    // considers only *older* verdicts for newly arrived origins.
    let (left, right, maximum) = if index == 1 {
        ("v", "p", through[3])
    } else {
        ("p", "v", previous[1])
    };
    let reviewed = if exists(db, "review_items")? {
        "AND NOT (json_extract(p.data,'$.solver')='review'
                      AND EXISTS (SELECT 1 FROM review_items i
                                  WHERE i.receipt=json_extract(p.data,'$.rng_ref')
                                    AND i.source LIKE 'current/%'))"
    } else {
        ""
    };
    // A correlated predicate on the compound selection view builds an
    // automatic index over all origins for each page. With a bound key
    // SQLite can seek both primary keys. Read it only for eligible links.
    let mut selection = if exists(db, "selection_history")? {
        Some(db.prepare_cached(
            "SELECT json_extract(history,'$.original') IS NOT NULL
             FROM selection_history WHERE proposal=? AND history IS NOT NULL",
        )?)
    } else {
        None
    };
    let indexed = exists(db, "proposal_keys")?;
    // CROSS JOIN fixes the outer traversal to the orientation of the cursor.
    // Imported owners are excluded by the live partial index, before the
    // recipient product. Older images still filter their solver projection.
    let source = match (indexed, index) {
        // The unique owner index also matches every live row under NULL.
        // For a bound recipient, seek its target and inner rowid together.
        (true, 1) if exists(db, "live_proposals")? => {
            "recipient_verdicts v
            CROSS JOIN evaluation_sizes z ON z.evaluation=v.evaluation
            CROSS JOIN proposal_keys p INDEXED BY live_proposals ON p.target=z.ref AND p.owner IS NULL
            CROSS JOIN proposal_profiles a ON a.id=p.profile"
        }
        (true, 1) => {
            "recipient_verdicts v
            CROSS JOIN evaluation_sizes z ON z.evaluation=v.evaluation
            CROSS JOIN proposal_keys p ON p.target=z.ref AND p.owner IS NULL
            CROSS JOIN proposal_profiles a ON a.id=p.profile"
        }
        (true, _) => {
            "proposal_keys p
            CROSS JOIN proposal_profiles a ON a.id=p.profile AND p.owner IS NULL
            CROSS JOIN evaluation_sizes z ON z.ref=p.target
            CROSS JOIN recipient_verdicts v ON v.evaluation=z.evaluation"
        }
        (false, 1) => {
            "recipient_verdicts v CROSS JOIN fitted_proposals p ON p.evaluation=v.evaluation"
        }
        (false, _) => {
            "fitted_proposals p CROSS JOIN recipient_verdicts v ON v.evaluation=p.evaluation"
        }
    };
    let data = if indexed { "a.data" } else { "p.data" };
    let reviewed = reviewed.replace("p.data", data);
    let mut first = cursor[index] + 1;
    let last = through[index].min(cursor[index].saturating_add(size));
    let mut remaining = size;
    while first <= last {
        // Finish exactly one partial key, then start the remaining whole
        // keys with an independent, indexable lower bound on the inner rowid.
        let end = if cursor[4] != 0 { first } else { last };
        let mut statement = db.prepare_cached(&format!(
            "SELECT {left}.rowid,{right}.rowid,v.id,p.id,v.entry,
                 CASE WHEN NOT EXISTS(SELECT 1 FROM revoked_proposals r WHERE r.proposal=p.id)
                 THEN json_extract({data},'$.rewrite.original') IS NOT NULL
                 END AS eligible
             FROM {source}
             JOIN fitted_evaluations e ON e.id=v.evaluation
             WHERE {left}.rowid BETWEEN ?1 AND ?2
               AND {right}.rowid>?3 AND {right}.rowid<=?4
               AND json_extract({data},'$.solver')!='reattest' {reviewed}
               AND EXISTS(SELECT 1 FROM current_support c WHERE c.verdict=v.id)
               AND json_extract(e.rules,'$[1]') !=
                   json_extract((SELECT config FROM replay_inputs WHERE id=1),'$.rules')
             ORDER BY {left}.rowid,{right}.rowid LIMIT ?5"
        ))?;
        let mut rows = statement.query([first, end, cursor[4], maximum, remaining])?;
        while let Some(row) = rows.next()? {
            if let Some(fallback) = row.get::<_, Option<bool>>(5)? {
                let verdict: String = row.get(2)?;
                let proposal: String = row.get(3)?;
                let original = match &mut selection {
                    Some(query) => query
                        .query_row([&proposal], |r| r.get::<_, bool>(0))
                        .optional()?
                        .unwrap_or(fallback),
                    None => fallback,
                };
                let status = if original { "current" } else { "unavailable" };
                page.push((
                    format!("current/{verdict}/{proposal}"),
                    row.get(4)?,
                    status.into(),
                ));
            }
            // A revoked live proposal still consumes its historical turn.
            remaining -= 1;
            if remaining == 0 {
                cursor[index] = row.get::<_, i64>(0)? - 1;
                cursor[4] = row.get(1)?;
                return Ok(());
            }
        }
        cursor[index] = end;
        cursor[4] = 0;
        if end == last {
            break;
        }
        first = end + 1;
    }
    Ok(())
}

fn page(
    db: &Connection,
    operation: &str,
    previous: Cut,
    through: Cut,
    cursor: Option<Cursor>,
    size: i64,
    repairs: bool,
) -> Result<Page> {
    let [a, b, c, d] = previous;
    let mut next = cursor.unwrap_or([a, b, c, d, 0]);
    if !(1..=64).contains(&size)
        || !matches!(operation, "qualify" | "simplify" | "both")
        || next[4] < 0
        || (0..4).any(|i| {
            previous[i] < 0
                || previous[i] > through[i]
                || next[i] < 0
                || next[i] > through[i]
                || (i > 0 && next[i] < previous[i])
        })
    {
        return Err(rusqlite::Error::InvalidQuery);
    }
    let mut page = Vec::new();
    if operation == "both" && next[2] < through[2] {
        let mut statement = db.prepare_cached("SELECT rowid,'revoked/'||proposal,json_extract(data,'$.prompt.entry')
            FROM original_rechecks WHERE rowid>? AND rowid<=? AND NOT completed ORDER BY rowid LIMIT ?")?;
        let mut rows = statement.query([next[2], through[2], size + 1])?;
        let mut last = next[2];
        next[2] = through[2];
        for n in 0..=size {
            let Some(row) = rows.next()? else { break };
            if n == size {
                next[2] = last;
                break;
            }
            last = row.get(0)?;
            page.push((row.get(1)?, row.get(2)?, "revoked".into()));
        }
    } else {
        next[2] = through[2]
    }
    let qualify = operation == "qualify";
    next[0] = if !repairs && next[0] < through[0] {
        history(
            db,
            qualify,
            a,
            through[0],
            if cursor.is_some() { next[0] } else { 0 },
            size,
            &mut page,
        )?
    } else {
        through[0]
    };
    if qualify || repairs {
        next[1] = through[1];
        next[3] = through[3];
    } else {
        for i in [1, 3] {
            if next[i] == through[i] {
                continue;
            }
            if i == 3 && b == 0 {
                next[i] = through[i];
                break;
            }
            links(db, i, previous, through, &mut next, size, &mut page)?;
            if next[i] < through[i] {
                break;
            }
        }
    }
    Ok((page, (next[..4] != through).then_some(next)))
}

#[pyfunction]
fn review_page(
    py: Python<'_>,
    store: &Store,
    operation: &str,
    previous: Cut,
    through: Cut,
    size: i64,
    cursor: Option<Cursor>,
) -> PyResult<Page> {
    py.detach(|| {
        store.with_db(|db| {
            page(db, operation, previous, through, cursor, size, false).map_err(sqlite_error)
        })
    })
}

// Python's persisted receipt = sha256(json.dumps([identity,source],
// ensure_ascii=True, separators=(",",":"))). Escape supplementary characters
// as a surrogate pair, including on pre-index historical source IDs.
fn receipt(identity: &str, source: &str) -> Result<String> {
    let encoded =
        serde_json::to_string(&[identity, source]).map_err(|_| rusqlite::Error::InvalidQuery)?;
    let mut ascii = String::with_capacity(encoded.len());
    for unit in encoded.encode_utf16() {
        if unit <= 126 {
            ascii.push(unit as u8 as char);
        } else {
            ascii.push_str(&format!("\\u{unit:04x}"));
        }
    }
    crate::identity::digest(ascii.as_bytes(), None).map_err(|_| rusqlite::Error::InvalidQuery)
}

type Pin = (i64, String, Cut);

// Convert unfinished rowid positions when the ranked index is first
// installed. The original receipt keys still deduplicate enrolled work.
fn index_pending_scans(db: &Connection, through: Cut, cursor: &mut Option<Cursor>) -> Result<()> {
    index_history(db, false)?;
    db.execute("UPDATE review_scans SET cursor=json_set(cursor,'$[0]',0)
                WHERE cursor IS NOT NULL AND json_extract(cursor,'$[0]')<json_extract(through,'$[0]')",[])?;
    if let Some(current) = cursor {
        if current[0] < through[0] {
            current[0] = 0;
        }
    }
    Ok(())
}

fn enroll(
    db: &Connection,
    job: &str,
    operation: &str,
    identity: &str,
    pin: Pin,
    follow: bool,
    size: i64,
) -> Result<bool> {
    let (generation, digest, mut through) = pin;
    let scan = db
        .query_row(
            "SELECT through,cursor,previous,next_number FROM review_scans WHERE id=?",
            [job],
            |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, Option<String>>(1)?,
                    r.get::<_, String>(2)?,
                    r.get::<_, i64>(3)?,
                ))
            },
        )
        .optional()?;
    let (previous, mut cursor, mut number) = if let Some((saved, cursor, previous, number)) = scan {
        through = serde_json::from_str(&saved).map_err(|_| rusqlite::Error::InvalidQuery)?;
        if let Some(raw) = cursor {
            (
                serde_json::from_str(&previous).map_err(|_| rusqlite::Error::InvalidQuery)?,
                Some(
                    serde_json::from_str::<Cursor>(&raw)
                        .map_err(|_| rusqlite::Error::InvalidQuery)?,
                ),
                number,
            )
        } else {
            if !follow {
                return Ok(false);
            }
            let previous = through;
            through = watermark(db)?;
            if previous == through {
                return Ok(false);
            }
            (previous, None, number)
        }
    } else {
        let number = db.query_row(
            "SELECT coalesce(max(number)+1,0) FROM review_items WHERE id=?",
            [job],
            |r| r.get(0),
        )?;
        ([0; 4], None, number)
    };

    if job != REPAIRS && through[0] > 0 && !exists(db, "audit_order")? {
        index_pending_scans(db, through, &mut cursor)?;
    }
    let (sources, next) = page(
        db,
        operation,
        previous,
        through,
        cursor,
        size,
        job == REPAIRS,
    )?;
    let mut insert = db.prepare_cached(
        "INSERT INTO review_items
             SELECT ?1,?2,?3,?4,?5,?6,NULL,0 WHERE
               NOT EXISTS(SELECT 1 FROM review_history WHERE receipt=?5)
               AND NOT EXISTS(SELECT 1 FROM review_items WHERE id=?1 AND receipt=?5)",
    )?;
    for (source, entry, status) in sources {
        let key = receipt(identity, &source)?;
        let state = match status.as_str() {
            "quarantined" | "unavailable" => "unavailable",
            _ => "queued",
        };
        let added = insert.execute(params![job, number, source, entry, key, state])?;
        number = number
            .checked_add(added as i64)
            .ok_or(rusqlite::Error::InvalidQuery)?;
    }
    // Debug-format integer arrays use the same decimal representation and
    // whitespace as the persisted request_scope and old review_scans rows.
    db.execute(
        "INSERT INTO review_scans(id,generation,digest,through,cursor,previous,next_number)
        VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET through=excluded.through,
        cursor=excluded.cursor,previous=excluded.previous,next_number=excluded.next_number",
        params![
            job,
            generation,
            digest,
            format!("{through:?}"),
            next.map(|c| format!("{c:?}")),
            format!("{previous:?}"),
            number
        ],
    )?;
    Ok(next.is_some())
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn review_enroll(
    py: Python<'_>,
    store: &Store,
    job: &str,
    operation: &str,
    identity: &str,
    pin: Pin,
    follow: bool,
    size: i64,
) -> PyResult<bool> {
    py.detach(|| {
        store.with_db(|db| {
            if db.is_autocommit() {
                return Err(PyValueError::new_err(
                    "review enrollment requires a publication transaction",
                ));
            }
            enroll(db, job, operation, identity, pin, follow, size).map_err(sqlite_error)
        })
    })
}

type Limits = (i64, i64);
type Pricing = (i64, i64, Option<&'static str>);

fn price(
    db: &Connection,
    job: &str,
    running: bool,
    (workers, budget): Limits,
    (max_pending, max_bytes): Limits,
) -> Result<Pricing> {
    db.prepare_cached("DELETE FROM review_runnable WHERE id=?")?
        .execute([job])?;
    let (mut slots, mut space): (i64, i64) = db
        .prepare_cached(
            "SELECT ?2-count(*),?3-coalesce(sum(i.reserved),0)
            FROM review_items i JOIN work_items w ON w.id=i.work
            WHERE i.id=?1 AND i.state='sent' AND w.state='leased'",
        )?
        .query_row(params![job, workers, budget], |r| {
            Ok((r.get(0)?, r.get(1)?))
        })?;
    let mut waiting = (space < 0).then_some("space");
    if running {
        // Compute available global seats after dropping old reservations.
        // A payload may fit the review budget but exhaust manifest headroom.
        let (count, charge) = schedule::active(db)?;
        let mut seats = max_pending - count as i64;
        let mut remaining = max_bytes - charge as i64;
        let mut statement = db.prepare_cached(
            "SELECT i.work,i.reserved,w.state,l.bytes+l.extra FROM review_items i
                JOIN work_items w ON w.id=i.work JOIN work_load l ON l.id=i.work
                WHERE i.id=? AND i.state='sent' AND w.state!='leased'
                ORDER BY i.entry=(SELECT entry FROM review_turn WHERE id=i.id),w.waiting,i.number",
        )?;
        let mut rows = statement.query([job])?;
        let mut runnable = db.prepare_cached("INSERT INTO review_runnable VALUES(?,?)")?;
        while let Some(row) = rows.next()? {
            let state: String = row.get(2)?;
            let cost: i64 = row.get(1)?;
            let reserve: i64 = row.get(3)?;
            if state == "parked" {
                waiting = waiting.or(Some("blocked"));
            } else if cost > space {
                waiting = Some("space");
            } else if slots <= 0 {
                waiting = waiting.or(Some("workers"));
                break;
            } else if seats <= 0 || reserve > remaining {
                waiting = waiting.or(Some("queue"));
            } else {
                remaining -= reserve;
                seats -= 1;
                let work: String = row.get(0)?;
                runnable.execute(params![job, work])?;
                space -= cost;
                slots -= 1;
            }
        }
    }
    Ok((slots, space, waiting))
}

#[pyfunction]
fn review_price(
    py: Python<'_>,
    store: &Store,
    job: &str,
    running: bool,
    limits: Limits,
    global: Limits,
) -> PyResult<Pricing> {
    py.detach(|| {
        store.with_db(|db| {
            if db.is_autocommit() || limits.0 <= 0 || limits.1 <= 0 {
                return Err(PyValueError::new_err(
                    "invalid review transaction or limits",
                ));
            }
            price(db, job, running, limits, global).map_err(sqlite_error)
        })
    })
}

type QueuedItem = (i64, String, String, String);

fn queued(row: &rusqlite::Row<'_>) -> Result<QueuedItem> {
    Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?))
}

fn candidates(
    db: &Connection,
    job: &str,
    (workers, budget): Limits,
    size: i64,
) -> Result<(i64, i64, Vec<QueuedItem>)> {
    db.prepare_cached("UPDATE review_turn SET due=0 WHERE id=?")?
        .execute([job])?;
    let (busy, admitted, used): (i64,i64,i64) = db.prepare_cached(
        "SELECT count(*) FILTER(WHERE w.state='leased' OR w.attempt=0),count(*),coalesce(sum(i.reserved),0)
            FROM review_items i JOIN work_items w ON w.id=i.work
            WHERE i.id=? AND i.state='sent' AND w.state!='parked'
            AND (w.state='leased' OR i.reserved<=?)")?.query_row(params![job,budget], |r|Ok((r.get(0)?,r.get(1)?,r.get(2)?)))?;
    // A yielded cursor holds storage but no worker. At most one competing
    // cursor per worker can be started beside an in-flight reservation.
    let slots = (workers - busy).min(workers.saturating_mul(2) - admitted);
    let space = budget - used;
    if slots <= 0 || space <= 0 {
        return Ok((slots, space, Vec::new()));
    }
    let start: i64 = db
        .prepare_cached("SELECT rotate FROM review_scans WHERE id=?")?
        .query_row([job], |r| r.get(0))?;
    let mut queue = db.prepare_cached(
        "SELECT number,source,entry,receipt FROM review_items
                       WHERE id=? AND state='queued' AND number>? ORDER BY number LIMIT ?",
    )?;
    let mut items = queue
        .query_map(params![job, start, size], queued)?
        .collect::<Result<Vec<_>>>()?;
    if items.is_empty() && start >= 0 {
        items = queue
            .query_map(params![job, -1, size], queued)?
            .collect::<Result<Vec<_>>>()?;
    }
    let last = db
        .prepare_cached("SELECT entry FROM review_turn WHERE id=?")?
        .query_row([job], |r| r.get::<_, String>(0))
        .optional()?;
    if let Some(entry) = last.filter(|e| items.first().is_some_and(|item| item.2 == *e)) {
        // A single verdict may have a full page of alternatives. Seek
        // another entry by index without consuming that page's entire tail.
        for direction in [">", "<"] {
            let other = db
                .prepare_cached(&format!(
                    "SELECT number,source,entry,receipt FROM review_items
                        WHERE id=? AND state='queued' AND entry{direction}?
                        ORDER BY entry,number LIMIT 1"
                ))?
                .query_row(params![job, entry], queued)
                .optional()?;
            if let Some(item) = other {
                items.retain(|old| old.0 != item.0);
                items.insert(0, item);
                items.truncate(size as usize);
                break;
            }
        }
    }
    Ok((slots, space, items))
}

#[pyfunction]
fn review_candidates(
    py: Python<'_>,
    store: &Store,
    job: &str,
    limits: Limits,
    size: i64,
) -> PyResult<(i64, i64, Vec<QueuedItem>)> {
    py.detach(|| {
        store.with_db(|db| {
            if db.is_autocommit() || !(1..=64).contains(&size) || limits.0 <= 0 || limits.1 <= 0 {
                return Err(PyValueError::new_err(
                    "invalid review transaction or limits",
                ));
            }
            candidates(db, job, limits, size).map_err(sqlite_error)
        })
    })
}

// Subscriber actions are applied to the frozen receipt, in the same
// transaction as the ledger lease. Keep the worker's original job pointer
// and source unchanged when transferring the work and its byte reservation.
#[pyfunction]
fn review_transfer(
    py: Python<'_>,
    store: &Store,
    job: &str,
    canceled: bool,
    running: Vec<String>,
) -> PyResult<Vec<(String, i64)>> {
    let running =
        serde_json::to_string(&running).map_err(|e| PyValueError::new_err(e.to_string()))?;
    py.detach(|| {
        store.with_db(|db| {
            if db.is_autocommit() {
                return Err(PyValueError::new_err(
                    "review cancellation requires a publication transaction",
                ));
            }
            transfer(db, job, canceled, &running).map_err(sqlite_error)
        })
    })
}

fn transfer(
    db: &Connection,
    job: &str,
    canceled: bool,
    running: &str,
) -> Result<Vec<(String, i64)>> {
    let items = db
        .prepare_cached(
            "SELECT work,number,receipt,reserved FROM review_items
            WHERE id=? AND state='sent' ORDER BY rowid",
        )?
        .query_map([job], |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, i64>(1)?,
                r.get::<_, String>(2)?,
                r.get::<_, i64>(3)?,
            ))
        })?
        .collect::<Result<Vec<_>>>()?;
    let mut successor = db.prepare_cached("SELECT i.id,i.number FROM review_items i
            JOIN review_jobs j ON j.id=i.id WHERE i.receipt=? AND i.state='queued'
            AND j.state!='unavailable' AND i.id IN (SELECT value FROM json_each(?)) ORDER BY i.rowid LIMIT 1")?;
    let mut abandoned = Vec::new();
    for (work, number, receipt, cost) in items {
        let owner = successor
            .query_row(params![receipt, running], |r| {
                Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?))
            })
            .optional()?;
        if let Some((other, index)) = owner {
            let state = if canceled { "canceled" } else { "queued" };
            db.execute(
                "UPDATE review_items SET work=NULL,reserved=0,state=? WHERE id=? AND number=?",
                params![state, job, number],
            )?;
            db.execute(
                "UPDATE review_items SET work=?,reserved=?,state='sent' WHERE id=? AND number=?",
                params![work, cost, other, index],
            )?;
        } else if canceled {
            // Only WorkLedger can release ready work and its durable pins.
            // A leased owner survives until its completion is invalidated.
            abandoned.push((work, number));
        }
    }
    if canceled {
        db.execute(
            "UPDATE review_items SET state='canceled' WHERE id=? AND state='queued'",
            [job],
        )?;
    }
    Ok(abandoned)
}

fn finish(
    db: &Connection,
    (job, number): (String, i64),
    operation: &str,
    status: &str,
    evidence: Vec<u8>,
    canceled: String,
) -> Result<()> {
    let (key, source, work): (String, String, Option<String>) = db
        .prepare_cached("SELECT receipt,source,work FROM review_items WHERE id=? AND number=?")?
        .query_row(params![job, number], |r| {
            Ok((r.get(0)?, r.get(1)?, r.get(2)?))
        })?;
    if matches!(status, "done" | "stale") {
        db.prepare_cached("INSERT OR IGNORE INTO review_history VALUES(?,?,?,?)")?
            .execute(params![key, source, operation, evidence])?;
        db.prepare_cached(
            "UPDATE review_items SET state=CASE WHEN id IN
              (SELECT value FROM json_each(?)) THEN 'canceled' ELSE ? END
              WHERE receipt=? AND state='queued'",
        )?
        .execute(params![canceled, status, key])?;
        if let Some(proposal) = source.strip_prefix("revoked/").filter(|_| status == "done") {
            db.execute(
                "UPDATE original_rechecks SET completed=1 WHERE proposal=?",
                [proposal],
            )?;
        }
    }
    if matches!(status, "done" | "stale" | "queued") {
        db.prepare_cached("DELETE FROM review_settled WHERE receipt=?")?
            .execute([key])?;
    }
    db.prepare_cached("DELETE FROM review_runnable WHERE work=?")?
        .execute([work])?;
    db.prepare_cached(
        "UPDATE review_items SET state=?,reserved=0,work=NULL WHERE id=? AND number=?",
    )?
    .execute(params![status, job, number])?;
    Ok(())
}

#[pyfunction]
fn review_finish(
    py: Python<'_>,
    store: &Store,
    item: (String, i64),
    operation: &str,
    status: &str,
    evidence: Vec<u8>,
    canceled: Vec<String>,
) -> PyResult<()> {
    let canceled =
        serde_json::to_string(&canceled).map_err(|e| PyValueError::new_err(e.to_string()))?;
    py.detach(|| {
        store.with_db(|db| {
            if db.is_autocommit()
                || !matches!(
                    status,
                    "done" | "stale" | "queued" | "canceled" | "unavailable"
                )
            {
                return Err(PyValueError::new_err(
                    "invalid review completion transaction or status",
                ));
            }
            finish(db, item, operation, status, evidence, canceled).map_err(sqlite_error)
        })
    })
}

pub(crate) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(review_index, m)?)?;
    m.add_function(wrap_pyfunction!(review_watermark, m)?)?;
    m.add_function(wrap_pyfunction!(review_page, m)?)?;
    m.add_function(wrap_pyfunction!(review_enroll, m)?)?;
    m.add_function(wrap_pyfunction!(review_transfer, m)?)?;
    m.add_function(wrap_pyfunction!(review_candidates, m)?)?;
    m.add_function(wrap_pyfunction!(review_finish, m)?)?;
    m.add_function(wrap_pyfunction!(review_price, m)?)
}
