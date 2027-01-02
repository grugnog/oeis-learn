//! A physical checkpoint hash cannot authenticate damage that preceded the
//! backup. Bind each outstanding continuation at its own publication boundary.
//! Recompute one row at a time on freeze and immutable recovery selection.
use crate::training_seal::{hash_cell, query_digest};
use rusqlite::{functions::FunctionFlags, Connection, Result};
use sha2::{Digest, Sha256};

pub(super) fn register(db: &Connection) -> Result<()> {
    let flags = FunctionFlags::SQLITE_UTF8
        | FunctionFlags::SQLITE_DETERMINISTIC
        | FunctionFlags::SQLITE_INNOCUOUS;
    db.create_scalar_function("oeis_continuation", -1, flags, |ctx| {
        let mut hash = Sha256::new();
        hash.update(b"continuation/v1");
        for index in 0..ctx.len() {
            hash_cell(&mut hash, ctx.get_raw(index));
        }
        Ok(hash.finalize().to_vec())
    })
}

struct Check {
    kind: i64,
    table: &'static str,
    owner: &'static str,
    part: &'static str,
    fields: &'static str,
}

const CHECKS: &[Check] = &[
    Check {
        kind: 1,
        table: "work_items",
        owner: "id",
        part: "0",
        fields: "id,born,waiting,owner,state,reason,epoch,attempt,allowance,slice_limit",
    },
    Check {
        kind: 2,
        table: "work_load",
        owner: "id",
        part: "0",
        fields: "id,recipients,unresolved,gaps",
    },
    Check {
        kind: 3,
        table: "work_pages",
        owner: "work",
        part: "page",
        fields: "work,page,data",
    },
    Check {
        kind: 4,
        table: "work_gaps",
        owner: "work",
        part: "entry",
        fields: "work,entry,page,reason,cursor",
    },
    Check {
        kind: 5,
        table: "visible_order",
        owner: "seq",
        part: "0",
        fields: "seq,work,request,delta,slot,born",
    },
    Check {
        kind: 6,
        table: "work_clock",
        owner: "singleton",
        part: "0",
        fields: "singleton,tick,turn",
    },
    Check {
        kind: 7,
        table: "work_intake",
        owner: "singleton",
        part: "0",
        fields: "singleton,prior,next_turn",
    },
    Check {
        kind: 8,
        table: "work_repair",
        owner: "singleton",
        part: "0",
        fields: "singleton,through,visited,tiers",
    },
    Check {
        kind: 10,
        table: "screen_roots",
        owner: "evaluation",
        part: "0",
        fields: "evaluation,owner,identity,requested,certificate",
    },
    Check {
        kind: 11,
        table: "screen_waiters",
        owner: "work",
        part: "0",
        fields: "work,evaluation,origins",
    },
    Check {
        kind: 20,
        table: "service_work",
        owner: "work",
        part: "0",
        fields: "work,evaluation,audit",
    },
    Check {
        kind: 21,
        table: "service_recipient",
        owner: "work",
        part: "entry",
        fields: "work,entry,page,born,waiting,depth,extent,cursor",
    },
    Check {
        kind: 22,
        table: "service_assignment",
        owner: "work",
        part: "entry",
        fields: "work,entry,epoch,decision",
    },
    Check {
        kind: 23,
        table: "service_effort",
        owner: "entry",
        part: "0",
        fields: "entry,charged_ns,last,turns",
    },
    Check {
        kind: 24,
        table: "service_clock",
        owner: "singleton",
        part: "0",
        fields: "singleton,initialized,dispatched,oldest,charged_ns",
    },
];

impl Check {
    fn projection(&self) -> String {
        let Self {
            kind,
            table,
            owner,
            part,
            fields,
        } = self;
        format!(
            "SELECT {kind} AS kind,{owner} AS key,{part} AS part,
          oeis_continuation({kind},{fields}) AS value FROM {table}"
        )
    }
}

// A file-header capability survives a missing table, trigger or set of rows.
// Only a fresh database or the authenticated install of a predecessor can
// move from the unmarked header to this version.
pub(super) const PREVIOUS: i64 = 0x4f45_0001;
pub(super) const VERSION: i64 = 0x4f45_0002;

pub(super) fn version(db: &Connection) -> Result<i64> {
    db.query_row("PRAGMA main.user_version", [], |row| row.get(0))
}

fn schema(db: &Connection, extended: bool) -> Result<[u8; 32]> {
    // Include the exact definitions of the tables, indexes and triggers.
    // Upgraded tables may have been built with ALTER TABLE. A physical
    // repack can move root pages without changing any of these definitions.
    query_digest(
        db,
        "SELECT type,name,tbl_name,sql FROM main.sqlite_schema
        WHERE tbl_name IN ('work_items','work_gaps','work_load','work_pages','work_objects',
            'work_clock','work_flow','work_intake','work_repair','visible_order',
            'visible_load','continuation_checks')
         OR (? AND (tbl_name GLOB 'service_*' OR tbl_name GLOB 'screen_*'))
         ORDER BY type,name",
        [extended],
    )
}

pub(super) fn current(db: &Connection) -> Result<bool> {
    let version = version(db)?;
    if !matches!(version, VERSION | PREVIOUS)
        || !db.table_exists(Some("main"), "continuation_checks")?
    {
        return Ok(false);
    }
    db.prepare_cached(
        "SELECT 1 FROM continuation_checks WHERE kind=9 AND key=1 AND part=0 AND value=?",
    )?
    .exists([schema(db, version == VERSION)?])
}

/// Keep all earlier witnesses, including any damage, on upgrade. The five
/// original kinds are populated only if the predecessor predates them.
pub(super) fn initialize(db: &Connection, prior_checks: bool) -> Result<()> {
    let previous = version(db)? == PREVIOUS;
    if previous {
        // Only the verified predecessor can replace the old layout seal.
        // Kinds 1..8 are immutable inputs to the private conversion.
        db.execute("DELETE FROM continuation_checks WHERE kind=9", [])?;
    }
    for check in CHECKS
        .iter()
        .filter(|c| !prior_checks || c.kind > if previous { 9 } else { 5 })
    {
        db.execute(
            &format!("INSERT INTO continuation_checks {}", check.projection()),
            [],
        )?;
    }
    db.execute(
        "INSERT INTO continuation_checks VALUES(9,1,0,?)",
        [schema(db, true)?],
    )?;
    db.pragma_update(None, "user_version", VERSION)
}

pub(super) fn valid(db: &Connection, current: bool) -> Result<bool> {
    let last = if !current {
        5
    } else if version(db)? == PREVIOUS {
        9
    } else {
        24
    };
    // Reserved numbers are not an exemption from verification.
    let mut present = db.prepare_cached("SELECT DISTINCT kind FROM continuation_checks")?;
    let mut kinds = present.query([])?;
    while let Some(row) = kinds.next()? {
        let kind: i64 = row.get(0)?;
        if kind != 9 && !CHECKS.iter().any(|c| c.kind == kind) {
            return Ok(false);
        }
    }
    if db
        .prepare_cached(
            "SELECT 1 FROM continuation_checks WHERE kind<1 OR kind>? OR
            (kind=9 AND (key!=1 OR part!=0)) LIMIT 1",
        )?
        .exists([last])?
    {
        return Ok(false);
    }
    for check in CHECKS.iter().filter(|c| c.kind <= last) {
        let sql = format!(
            "SELECT NOT EXISTS(
          SELECT 1 FROM ({}) p LEFT JOIN continuation_checks c
          ON c.kind=p.kind AND c.key=p.key AND c.part=p.part WHERE c.value IS NOT p.value)
          AND (SELECT count(*) FROM continuation_checks WHERE kind={})=(SELECT count(*) FROM {})",
            check.projection(),
            check.kind,
            check.table
        );
        if !db
            .prepare_cached(&sql)?
            .query_row([], |r| r.get::<_, bool>(0))?
        {
            return Ok(false);
        }
    }
    Ok(true)
}

pub(super) fn legal_schedule(db: &Connection) -> Result<bool> {
    if version(db)? == VERSION && !super::schedule::verify(db)? {
        return Ok(false);
    }
    // An intake rotation may already be over. Its original width cannot
    // exceed the number of prior submissions. The repair pass can also be
    // exhausted before the next refill removes its cursor.
    db.prepare_cached(
        "SELECT 1 FROM work_clock c WHERE c.singleton=1 AND c.turn BETWEEN 0 AND c.tick
         AND NOT EXISTS(SELECT 1 FROM work_intake WHERE prior<0 OR next_turn NOT BETWEEN prior AND c.tick)
         AND NOT EXISTS(SELECT 1 FROM work_repair WHERE through NOT BETWEEN 0 AND c.tick
              OR visited NOT BETWEEN -1 AND through OR tiers NOT BETWEEN 0 AND 3)
         AND NOT EXISTS(SELECT 1 FROM work_items WHERE born<0 OR waiting NOT BETWEEN born AND c.tick
              OR epoch NOT BETWEEN 0 AND c.tick OR attempt<0 OR allowance<1 OR slice_limit<1)",
    )?.exists([])
}
