//! A physical checkpoint hash cannot authenticate damage that preceded the
//! backup. Bind each outstanding continuation at its own publication boundary.
//! Recompute one row at a time on freeze and immutable recovery selection.
use crate::training_seal::hash_cell;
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

/// Old images gain these checks only on the authenticated private install.
/// Normal opens never replace existing witnesses with newly observed bytes.
pub(super) fn backfill(db: &Connection) -> Result<()> {
    db.execute("DELETE FROM continuation_checks", [])?;
    for check in CHECKS {
        db.execute(
            &format!("INSERT INTO continuation_checks {}", check.projection()),
            [],
        )?;
    }
    Ok(())
}

pub(super) fn valid(db: &Connection) -> Result<bool> {
    for check in CHECKS {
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
