//! Seek by generation and rowid so gaps cannot omit or duplicate an occurrence.
//! Resolve each distinct dependency once per page, even with extreme fan-out.
use super::super::store::{read_row, sqlite_error, Row};
use pyo3::{exceptions::PyValueError, prelude::*};
use rusqlite::{params, types::ValueRef, Connection, OptionalExtension};
use sha2::{Digest, Sha256};
use std::collections::HashSet;

const EVENTS: &str = "SELECT e.id,e.generation,e.entry,e.representative,e.extra,p.rule,
    p.structure,p.wasm,p.assignment,p.literals,p.target,r.prompt,r.verdict,
    r.entry,r.band,r.held_out,r.stop_reason,m.generation,m.entry,m.structure,s.digest,e.rowid
    FROM clean_events e INDEXED BY clean_event_order
    LEFT JOIN clean_results r ON r.id=e.result LEFT JOIN clean_programs p ON p.id=r.program
    LEFT JOIN discovery_members m ON e.representative=1 AND m.audit_id=e.id AND m.generation<=?1
    LEFT JOIN evidence_seals s ON (s.revision,s.entry,s.structure)=(?2,m.entry,m.structure)
    WHERE e.generation=?3 AND e.rowid>=?4 ORDER BY e.rowid";

#[derive(Clone, Default)]
pub(super) struct Cursor {
    generation: i64,
    through: Option<i64>,
    pub seen: usize,
    pub representatives: usize,
    pub done: bool,
    pub order: String,
}

// Weigh borrowed SQLite values before allocating an owned row. This also
// covers fields outside clean_objects, including raw extras and memberships.
fn weight(row: &rusqlite::Row<'_>) -> PyResult<usize> {
    let mut size = 0usize;
    for index in 0..21 {
        let n = match row.get_ref(index).map_err(sqlite_error)? {
            ValueRef::Blob(bytes) | ValueRef::Text(bytes) => bytes.len(),
            _ => 8,
        };
        if n > super::super::active::LIMIT {
            return Ok(usize::MAX);
        }
        size = size.saturating_add(n);
    }
    Ok(size)
}

impl Cursor {
    // Both images are independently content-pinned. Recompute the producer's
    // order state from source keys while comparing every imported identity.
    // Never resolve programs or materialize Python records for this prefix.
    pub(super) fn skip(
        &mut self,
        source: &Connection,
        cut: &Connection,
        head: i64,
        count: usize,
    ) -> PyResult<()> {
        let mut source_rows = source.prepare(
           "SELECT id,generation,entry,representative,rowid FROM clean_events INDEXED BY clean_event_order
            WHERE generation>0 AND generation<=? ORDER BY generation,rowid"
        ).map_err(sqlite_error)?;
        let mut saved = cut
            .prepare(
                "SELECT lower(hex(identity)),generation,entry,representative,ordinal
            FROM audit_events NOT INDEXED ORDER BY ordinal",
            )
            .map_err(sqlite_error)?;
        let mut src = source_rows.query([head]).map_err(sqlite_error)?;
        let mut dst = saved.query([]).map_err(sqlite_error)?;
        let bad = || PyValueError::new_err("changed migration source range");
        for ordinal in 1..=count {
            let a = src.next().map_err(sqlite_error)?.ok_or_else(bad)?;
            let b = dst.next().map_err(sqlite_error)?.ok_or_else(bad)?;
            for i in 0..4 {
                if a.get_ref(i).map_err(sqlite_error)? != b.get_ref(i).map_err(sqlite_error)? {
                    return Err(bad());
                }
            }
            let identity = a
                .get_ref(0)
                .map_err(sqlite_error)?
                .as_str()
                .map_err(|_| bad())?;
            let rep: i64 = a.get(3).map_err(sqlite_error)?;
            if !matches!(rep, 0 | 1) || b.get::<_, usize>(4).map_err(sqlite_error)? != ordinal {
                return Err(bad());
            }
            self.generation = a.get(1).map_err(sqlite_error)?;
            self.through = a.get::<_, i64>(4).map_err(sqlite_error)?.checked_add(1);
            self.record(identity, rep);
        }
        Ok(())
    }

    fn record(&mut self, identity: &str, rep: i64) {
        self.order = crate::catalog::hex_digest(&Sha256::digest(format!(
            "{}/{}/{identity}/{rep}",
            self.order, self.generation
        )));
        self.seen += 1;
        self.representatives += rep as usize;
    }

    pub(super) fn advance(
        &mut self,
        db: &Connection,
        head: i64,
        revision: &str,
        limit: usize,
        mut budget: usize,
    ) -> PyResult<(Vec<Row>, Vec<Row>)> {
        let mut events = Vec::new();
        let mut objects = Vec::new();
        let mut ids = HashSet::new();
        let mut select = db.prepare_cached(EVENTS).map_err(sqlite_error)?;
        let mut lookup = db
            .prepare_cached(
                "SELECT id,CASE WHEN octet_length(value)<=?2 THEN value END
            FROM clean_objects WHERE id=?1",
            )
            .map_err(sqlite_error)?;
        while events.len() < limit && !self.done {
            if self.through.is_none() {
                let generation: Option<i64> = db.query_row(
                    "SELECT min(generation) FROM clean_events WHERE generation>?1 AND generation<=?2",
                    (self.generation,head),|r|r.get(0)).map_err(sqlite_error)?;
                let Some(generation) = generation else {
                    self.done = true;
                    break;
                };
                self.generation = generation;
                self.through = Some(i64::MIN);
            }
            let mut rows = select
                .query(params![head, revision, self.generation, self.through])
                .map_err(sqlite_error)?;
            while events.len() < limit {
                let Some(row) = rows.next().map_err(sqlite_error)? else {
                    self.through = None;
                    break;
                };
                let identity: &str = row
                    .get_ref(0)
                    .map_err(sqlite_error)?
                    .as_str()
                    .map_err(|_| PyValueError::new_err("wrong audit identity"))?;
                let rep: i64 = row.get(3).map_err(sqlite_error)?;
                let rowid: i64 = row.get(21).map_err(sqlite_error)?;
                if !matches!(rep, 0 | 1) || self.through.is_none_or(|next| rowid < next) {
                    return Err(PyValueError::new_err("invalid archived membership"));
                }
                let mut need = weight(row)?;
                let mark = objects.len();
                for col in 6..=12 {
                    if need > budget {
                        break;
                    }
                    let id: i64 = row.get(col).map_err(sqlite_error)?;
                    if !ids.insert(id) {
                        continue;
                    }
                    let available = budget
                        .saturating_sub(need)
                        .saturating_sub(8)
                        .min(super::super::active::LIMIT);
                    let object = lookup
                        .query_row(params![id, available], read_row)
                        .optional()
                        .map_err(sqlite_error)?
                        .ok_or_else(|| PyValueError::new_err("missing format-6 dependency"))?;
                    let n = match &object[1] {
                        rusqlite::types::Value::Blob(bytes) => bytes.len(),
                        rusqlite::types::Value::Text(text) => text.len(),
                        _ => usize::MAX,
                    };
                    need = need.saturating_add(8).saturating_add(n);
                    objects.push(object);
                }
                if need > budget {
                    if events.is_empty() {
                        return Err(PyValueError::new_err(format!(
                            "source ordinal {} exceeds page budget, preserve the cut and resume with sufficient resources",
                            self.seen + 1
                        )));
                    }
                    objects.truncate(mark);
                    return Ok((events, objects));
                }
                budget -= need;
                let mut event = read_row(row).map_err(sqlite_error)?;
                event.pop();
                self.record(identity, rep);
                events.push(event);
                self.through = rowid.checked_add(1);
                if self.through.is_none() {
                    break;
                }
            }
        }
        Ok((events, objects))
    }
}
