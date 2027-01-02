//! Durable outstanding work. Every mutation runs on the publisher connection
//! and can be rolled back with evidence, review effects, and successor claims.
//! One manifest pins each distinct address once. Duplicate references still
//! appear in their original order when reconstructing the worker payload.
use super::schedule::{self, service};
use crate::{
    identity,
    workers::{
        scheduler::{Obligation, Spans},
        supervisor::work_transition,
    },
};
use rusqlite::{params, Connection, OptionalExtension, Statement};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Debug)]
pub enum Error {
    Sql(rusqlite::Error),
    Invalid(String),
    Pressure(&'static str),
    Stale(String),
}
impl From<rusqlite::Error> for Error {
    fn from(err: rusqlite::Error) -> Self {
        Self::Sql(err)
    }
}
impl From<String> for Error {
    fn from(err: String) -> Self {
        Self::Invalid(err)
    }
}
impl From<&str> for Error {
    fn from(err: &str) -> Self {
        Self::Invalid(err.into())
    }
}
type Result<T> = std::result::Result<T, Error>;
type Objects = BTreeMap<Vec<u8>, Vec<u8>>;
type Keys<'a> = BTreeSet<&'a [u8]>;
const PAYLOAD: &str = "SELECT payload FROM work_objects WHERE digest=?";
pub type Page = (u64, Vec<u8>);
pub type Gap = (String, u64, String, Option<Vec<u8>>);

/// SAVEPOINT also works for standalone calls. SQLITE_FULL can roll back
/// even the outer transaction, so keep the original failure in that case.
pub(super) fn atomic<T, E: From<rusqlite::Error>>(
    db: &Connection,
    f: impl FnOnce() -> std::result::Result<T, E>,
) -> std::result::Result<T, E> {
    db.prepare_cached("SAVEPOINT work_ledger")?.execute([])?;
    let result = f().and_then(|value| {
        db.prepare_cached("RELEASE work_ledger")?.execute([])?;
        Ok(value)
    });
    if result.is_err() && !db.is_autocommit() {
        db.execute_batch("ROLLBACK TO work_ledger; RELEASE work_ledger")?;
    }
    result
}

pub struct Limits {
    pub max_pending: u64,
    pub max_bytes: u64,
    pub slice_limit: u64,
    pub allowances: Vec<u64>,
}

pub struct Ledger<'a> {
    pub db: &'a Connection,
    pub limits: &'a Limits,
}

#[derive(Clone)]
struct Item {
    manifest: Obligation,
    size: i64,
    born: u64,
    waiting: u64,
    owner: Option<String>,
    state: String,
    reason: String,
    epoch: u64,
    attempt: u64,
    allowance: u64,
    limit: u64,
}

impl Item {
    fn keys(&self) -> Keys<'_> {
        self.manifest.refs.iter().map(Vec::as_slice).collect()
    }
}

/// Age is an observation at the caller, never part of lease equality.
#[derive(Debug, PartialEq)]
#[cfg_attr(feature = "pyo3", derive(pyo3::FromPyObject))]
pub struct Lease {
    pub work_id: String,
    pub versions: Vec<u8>,
    pub queue: String,
    pub spans: Spans,
    pub cursor: u64,
    pub results: Vec<Vec<u8>>,
    pub owner: Option<String>,
    pub state: String,
    pub reason: String,
    pub epoch: u64,
    pub attempt: u64,
    pub allowance: u64,
    pub limit: u64,
}

pub struct Submission {
    pub work_id: String,
    pub versions: Vec<u8>,
    pub queue: String,
    pub spans: Spans,
    pub cursor: u64,
    pub results: Vec<Vec<u8>>,
    pub execution_key: Option<Vec<u8>>,
    pub successor: bool,
    pub allowance: Option<u64>,
}
pub struct Progress {
    pub cursor: u64,
    pub queue: String,
    pub spans: Spans,
    pub results: Option<Vec<Vec<u8>>>,
    pub reason: String,
}

fn address(data: &[u8]) -> Result<Vec<u8>> {
    let encoded = identity::encode("obligation-result/v1", &[data])?;
    Ok(Sha256::digest(&encoded).to_vec())
}

impl Ledger<'_> {
    fn tick(&self, claim: bool) -> Result<u64> {
        let (tick, turn): (u64, u64) = self
            .db
            .prepare_cached("UPDATE work_clock SET tick=tick+1,turn=turn+? RETURNING tick,turn")?
            .query_row([claim], |r| Ok((r.get(0)?, r.get(1)?)))?;
        // A later claim must not legitimize a damaged previous turn.
        if self
            .db
            .prepare_cached(
                "UPDATE continuation_checks SET value=oeis_continuation(6,1,?1,?2)
             WHERE kind=6 AND key=1 AND part=0 AND value=oeis_continuation(6,1,?1-1,?2-?3)",
            )?
            .execute(params![tick, turn, claim])?
            != 1
        {
            return Err("damaged continuation clock".into());
        }
        Ok(tick)
    }

    fn item(&self, id: &str) -> Result<Option<Item>> {
        let mut stmt = self.db.prepare_cached(
            "SELECT demand,queue,manifest,execution,born,waiting,owner,state,reason,
                    epoch,attempt,allowance,slice_limit FROM work_items WHERE id=?",
        )?;
        let mut rows = stmt.query([id])?;
        let Some(row) = rows.next()? else {
            return Ok(None);
        };
        let raw = row.get::<_, Vec<u8>>(2)?;
        let manifest = Obligation::decode(&raw)?;
        if manifest.id != id
            || manifest.demand != row.get::<_, String>(0)?
            || manifest.queue != row.get::<_, String>(1)?
            || manifest.refs.first() != Some(&row.get::<_, Vec<u8>>(3)?)
        {
            return Err("mismatched obligation manifest".into());
        }
        Ok(Some(Item {
            manifest,
            size: raw.len() as i64,
            born: row.get(4)?,
            waiting: row.get(5)?,
            owner: row.get(6)?,
            state: row.get(7)?,
            reason: row.get(8)?,
            epoch: row.get(9)?,
            attempt: row.get(10)?,
            allowance: row.get(11)?,
            limit: row.get(12)?,
        }))
    }

    fn object(fetch: &mut Statement<'_>, key: &[u8]) -> Result<Option<Vec<u8>>> {
        let payload: Option<Vec<u8>> = fetch.query_row([key], |r| r.get(0)).optional()?;
        if let Some(data) = &payload {
            if address(data)? != key {
                return Err("corrupt obligation result".into());
            }
        }
        Ok(payload)
    }

    fn snapshot(&self, item: &Item) -> Result<Lease> {
        let m = &item.manifest;
        let mut fetch = self.db.prepare_cached(PAYLOAD)?;
        let mut positions = BTreeMap::<_, usize>::new();
        let mut objects: Vec<Vec<u8>> = Vec::with_capacity(m.refs.len());
        for key in &m.refs {
            if let Some(&index) = positions.get(key) {
                objects.push(objects[index].clone());
            } else {
                positions.insert(key, objects.len());
                objects.push(Self::object(&mut fetch, key)?.ok_or("missing obligation result")?);
            }
        }
        Ok(Lease {
            work_id: m.id.clone(),
            versions: m.versions.clone(),
            queue: m.queue.clone(),
            spans: m.spans.clone(),
            cursor: m.cursor,
            // Verify the execution key too, but expose only result references.
            results: objects.into_iter().skip(1).collect(),
            owner: item.owner.clone(),
            state: item.state.clone(),
            reason: item.reason.clone(),
            epoch: item.epoch,
            attempt: item.attempt,
            allowance: item.allowance,
            limit: item.limit,
        })
    }

    fn owned(&self, lease: &Lease) -> Result<Item> {
        if let Some(item) = self.item(&lease.work_id)? {
            if item.state == "leased"
                && item.epoch == lease.epoch
                && self.snapshot(&item)? == *lease
            {
                return Ok(item);
            }
        }
        Err(Error::Stale(format!(
            "stale lease for {:?} owner={:?} epoch={}",
            lease.work_id, lease.owner, lease.epoch
        )))
    }

    fn with_age(&self, item: &Item, now: u64) -> Result<(Lease, u64)> {
        Ok((
            self.snapshot(item)?,
            now.checked_sub(item.born)
                .ok_or("invalid work birth tick")?,
        ))
    }

    pub fn get(&self, id: &str) -> Result<Option<(Lease, u64)>> {
        let Some(item) = self.item(id)? else {
            return Ok(None);
        };
        let now = self
            .db
            .prepare_cached("SELECT tick FROM work_clock")?
            .query_row([], |r| r.get(0))?;
        Ok(Some(self.with_age(&item, now)?))
    }

    fn payloads(
        &self,
        values: impl IntoIterator<Item = Vec<u8>>,
    ) -> Result<(Vec<Vec<u8>>, Objects)> {
        let mut refs = Vec::new();
        let mut objects = Objects::new();
        let mut used = 0u64;
        for payload in values {
            if payload.len() as u64 > self.limits.max_bytes
                || refs.len() as u64 >= self.limits.max_bytes / 32
            {
                return Err(Error::Pressure("work result exceeds storage budget"));
            }
            let key = address(&payload)?;
            if let Some(existing) = objects.get(&key) {
                if existing != &payload {
                    return Err("conflicting result bytes".into());
                }
            } else {
                used = used
                    .checked_add(32 + payload.len() as u64)
                    .ok_or("result size overflow")?;
                if used > self.limits.max_bytes {
                    return Err(Error::Pressure("result objects exceed storage budget"));
                }
                objects.insert(key.clone(), payload);
            }
            refs.push(key);
        }
        Ok((refs, objects))
    }

    fn pins(&self, old: Option<&Item>, after: &Keys<'_>, values: &Objects) -> Result<i64> {
        let mut delta = 0_i64;
        let before = old.map(Item::keys).unwrap_or_default();
        if !before.is_empty() {
            let mut remove = self.db.prepare_cached(
                "DELETE FROM work_objects WHERE digest=? AND pins=1 RETURNING length(payload)",
            )?;
            for key in before.difference(after) {
                let removed: Option<i64> = remove.query_row([key], |r| r.get(0)).optional()?;
                if let Some(n) = removed {
                    delta -= 32 + n;
                } else if self
                    .db
                    .prepare_cached("UPDATE work_objects SET pins=pins-1 WHERE digest=?")?
                    .execute([key])?
                    != 1
                {
                    return Err("missing obligation result".into());
                }
            }
        }
        if after.is_empty() {
            return Ok(delta);
        }
        // Insert fresh payloads in one step. A digest hit still requires
        // validating the stored address and comparing the exact bytes.
        let mut insert = self.db.prepare_cached(
            "INSERT INTO work_objects VALUES(?,?,1) ON CONFLICT(digest) DO NOTHING",
        )?;
        let mut fetch = self.db.prepare_cached(PAYLOAD)?;
        for &key in after {
            let pinned = before.contains(key);
            let supplied = values.get(key);
            if pinned && supplied.is_none() {
                continue;
            }
            if let Some(payload) = supplied.filter(|_| !pinned) {
                if insert.execute(params![key, payload])? == 1 {
                    delta += 32 + payload.len() as i64;
                    continue;
                }
            }
            let existing = Self::object(&mut fetch, key)?.ok_or("missing obligation result")?;
            if supplied.is_some_and(|data| data != &existing) {
                return Err("conflicting result bytes".into());
            }
            if !pinned {
                self.db
                    .prepare_cached("UPDATE work_objects SET pins=pins+1 WHERE digest=?")?
                    .execute([key])?;
            }
        }
        Ok(delta)
    }

    fn resize(
        db: &Connection,
        id: &str,
        size: i64,
        keys: Keys<'_>,
        values: &Objects,
    ) -> Result<()> {
        let mut charge = size;
        let mut lengths =
            db.prepare_cached("SELECT length(payload) FROM work_objects WHERE digest=?")?;
        for key in keys {
            // Supplied bytes were just inserted or compared by pins(). Only
            // inherited references and legacy backfill need a length lookup.
            let n = match values.get(key) {
                Some(data) => data.len() as i64,
                None => lengths
                    .query_row([key], |r| r.get(0))
                    .optional()?
                    .ok_or("missing obligation result")?,
            };
            charge = charge
                .checked_add(32 + n)
                .ok_or("obligation charge overflow")?;
        }
        db.prepare_cached(
            "INSERT INTO work_load(id,bytes) VALUES(?,?)
             ON CONFLICT(id) DO UPDATE SET bytes=excluded.bytes",
        )?
        .execute(params![id, charge])?;
        Ok(())
    }

    fn seal_state(&self, item: &Item) -> Result<()> {
        self.db
            .prepare_cached(
                "INSERT OR REPLACE INTO continuation_checks VALUES(
            1,?1,0,oeis_continuation(1,?1,?2,?3,?4,?5,?6,?7,?8,?9,?10))",
            )?
            .execute(params![
                item.manifest.id,
                item.born,
                item.waiting,
                item.owner,
                item.state,
                item.reason,
                item.epoch,
                item.attempt,
                item.allowance,
                item.limit
            ])?;
        Ok(())
    }

    fn check_storage(&self) -> Result<()> {
        if schedule::active(self.db)?.1 > self.limits.max_bytes {
            return Err(Error::Pressure(
                "work store full, retain the previous owner",
            ));
        }
        Ok(())
    }

    fn store(&self, old: Option<&Item>, new: Option<&Item>, values: &Objects) -> Result<()> {
        let keys = new.map(Item::keys).unwrap_or_default();
        let mut delta = self.pins(old, &keys, values)? - old.map_or(0, |i| i.size);
        if let Some(item) = new {
            let m = &item.manifest;
            let raw = m.encode()?;
            delta += raw.len() as i64;
            self.db
                .prepare_cached(
                    "INSERT INTO work_items VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                 ON CONFLICT(id) DO UPDATE SET queue=excluded.queue,manifest=excluded.manifest,
                 waiting=excluded.waiting,owner=excluded.owner,state=excluded.state,
                 reason=excluded.reason,epoch=excluded.epoch,attempt=excluded.attempt,
                 allowance=excluded.allowance,slice_limit=excluded.slice_limit",
                )?
                .execute(params![
                    m.id,
                    m.demand,
                    m.refs[0],
                    m.queue,
                    raw,
                    item.born,
                    item.waiting,
                    item.owner,
                    item.state,
                    item.reason,
                    item.epoch,
                    item.attempt,
                    item.allowance,
                    item.limit
                ])?;
            if old.is_none_or(|prev| prev.size != raw.len() as i64 || prev.manifest.refs != m.refs)
            {
                Self::resize(self.db, &m.id, raw.len() as i64, keys, values)?;
            }
            if old.is_none() {
                self.db
                    .prepare_cached(
                        "INSERT INTO continuation_checks VALUES(
                    2,?1,0,oeis_continuation(2,?1,0,0,'{}'))",
                    )?
                    .execute([&m.id])?;
            }
            self.seal_state(item)?;
        } else if let Some(item) = old {
            service::forget(self.db, &item.manifest.id)?;
            self.db
                .prepare_cached("DELETE FROM work_items WHERE id=?")?
                .execute([&item.manifest.id])?;
            self.db
                .prepare_cached("DELETE FROM continuation_checks WHERE kind IN (1,4) AND key=?")?
                .execute([&item.manifest.id])?;
        }
        if delta != 0 {
            self.db
                .prepare_cached("UPDATE work_clock SET used=used+?")?
                .execute([delta])?;
        }
        if new.is_some_and(|n| n.state != "parked") {
            self.check_storage()?;
        }
        Ok(())
    }

    // Claims, interruptions and activation preserve the manifest. Avoid
    // serializing it again or changing any object pins on this hot path.
    fn change_state(&self, item: &Item, previous: &str) -> Result<()> {
        self.db
            .prepare_cached(
                "UPDATE work_items SET waiting=?,owner=?,state=?,reason=?,epoch=?,
                   attempt=?,allowance=?,slice_limit=? WHERE id=?",
            )?
            .execute(params![
                item.waiting,
                item.owner,
                item.state,
                item.reason,
                item.epoch,
                item.attempt,
                item.allowance,
                item.limit,
                item.manifest.id
            ])?;
        self.seal_state(item)?;
        if previous == "parked" && item.state != "parked" {
            self.check_storage()?;
        }
        Ok(())
    }

    fn transition(&self, item: &mut Item, event: &str, owner: Option<String>) -> Result<()> {
        let now = self.tick(event == "claim")?;
        let saved = (
            item.state.clone(),
            item.reason.clone(),
            item.epoch,
            item.attempt,
            item.allowance,
        );
        let (state, reason, epoch, attempt, allowance) =
            work_transition(saved, event, now, &self.limits.allowances)?;
        if item.epoch != epoch {
            item.epoch = epoch;
            item.state = state;
            item.reason = reason;
            item.attempt = attempt;
            item.allowance = allowance;
            item.owner = owner;
            // Dispatch and loss do not earn service. Keep the previous
            // FIFO key until the worker actually returns its next turn.
            if !matches!(event, "claim" | "interrupted") {
                item.waiting = now;
            }
            if matches!(
                event,
                "interrupted" | "yielded" | "paused" | "exhausted" | "missing_source"
            ) {
                service::release(self.db, &item.manifest.id)?;
            }
            if event != "claim" {
                item.limit = self.limits.slice_limit;
            }
        }
        Ok(())
    }

    fn demand(&self, id: &str) -> Result<Option<String>> {
        Ok(self
            .db
            .prepare_cached("SELECT id FROM work_items WHERE demand=? LIMIT 1")?
            .query_row([id], |r| r.get(0))
            .optional()?)
    }

    fn active(&self) -> Result<(u64, u64, bool)> {
        let (count, charge) = schedule::active(self.db)?;
        // Reserve headroom for the successor of an admitted evaluation.
        let draining = count >= self.limits.max_pending
            || 4 * u128::from(charge) >= 3 * u128::from(self.limits.max_bytes);
        Ok((count, charge, draining))
    }

    pub fn draining(&self) -> Result<bool> {
        Ok(self.active()?.2)
    }

    pub fn submit(&self, request: Submission) -> Result<bool> {
        let encoded = match request.execution_key {
            Some(bytes) if bytes.is_empty() => {
                return Err("expected opaque execution identity".into())
            }
            Some(bytes) => identity::encode("work-execution/v1", &[&bytes])?,
            None => identity::encode("work-id/v1", &[request.work_id.as_bytes()])?,
        };
        let (refs, values) = self.payloads(std::iter::once(encoded).chain(request.results))?;
        let manifest = Obligation::new(
            request.work_id,
            request.versions,
            request.queue,
            request.cursor,
            request.spans,
            refs,
        )?;
        atomic(self.db, || {
            let id = &manifest.id;
            let previous = self.demand(id)?;
            if let Some(old) = self.item(previous.as_deref().unwrap_or(id))? {
                let prior = &old.manifest;
                if prior.refs[0] != manifest.refs[0] {
                    return Err("incompatible execution key".into());
                }
                if prior.includes(&manifest)? {
                    let mut fetch = self.db.prepare_cached(PAYLOAD)?;
                    for key in old.keys() {
                        if let Some(value) = values.get(key) {
                            if Self::object(&mut fetch, key)?.as_ref() != Some(value) {
                                return Err("conflicting result bytes".into());
                            }
                        }
                    }
                    if old.attempt == 0 && manifest.refs.len() > 1 && prior.refs != manifest.refs {
                        return Err("conflicting initial result references".into());
                    }
                    return Ok(false);
                }
                if old.attempt > 0
                    || &prior.id != id
                    || self
                        .db
                        .prepare_cached(
                            "SELECT EXISTS(SELECT 1 FROM work_items WHERE demand=?1 AND id!=?1)",
                        )?
                        .query_row([id], |r| r.get::<_, bool>(0))?
                {
                    return Err(Error::Pressure(
                        "drain prior slices before extending their scope",
                    ));
                }
                if !prior.has_full_scope() {
                    return Err(Error::Pressure(
                        "drain the remaining split before extending its scope",
                    ));
                }
                let next = Item {
                    manifest: prior.merge(&manifest)?,
                    ..old.clone()
                };
                self.store(Some(&old), Some(&next), &values)?;
            } else {
                if !request.successor && self.draining()? {
                    return Err(Error::Pressure("drain outstanding work before intake"));
                }
                if request
                    .allowance
                    .is_some_and(|a| !request.successor || !self.limits.allowances.contains(&a))
                {
                    return Err("invalid successor allowance".into());
                }
                let now = self.tick(false)?;
                let item = Item {
                    manifest,
                    size: 0,
                    born: now,
                    waiting: now,
                    owner: None,
                    state: "ready".into(),
                    reason: "submitted".into(),
                    epoch: 0,
                    attempt: 0,
                    allowance: request.allowance.unwrap_or(self.limits.allowances[0]),
                    limit: self.limits.slice_limit,
                };
                self.store(None, Some(&item), &values)?;
            }
            Ok(true)
        })
    }

    pub fn claim(
        &self,
        owner: String,
        review: bool,
        only_review: Option<&str>,
    ) -> Result<Option<(Lease, u64)>> {
        if !(1..=256).contains(&owner.len()) {
            return Err("expected bounded worker identity".into());
        }
        atomic(self.db, || {
            let (turn, charge): (u64, u64) = self
                .db
                .prepare_cached("SELECT turn,charge FROM work_clock CROSS JOIN work_flow")?
                .query_row([], |r| Ok((r.get(0)?, r.get(1)?)))?;
            // A full page can hold 64 cursor records. Use the same sizing
            // rate as at dispatch, solely for ordering under pressure.
            let tight = self.limits.max_bytes.saturating_sub(charge) < 64 * 1024;
            let Some(choice) = schedule::next_ready(self.db, turn, review, only_review, tight)?
            else {
                return Ok(None);
            };
            let mut item = self.item(&choice.work)?.ok_or("missing ready obligation")?;
            self.transition(&mut item, "claim", Some(owner))?;
            self.change_state(&item, "ready")?;
            if let Some(entry) = choice.recipient {
                let width = (self.limits.max_bytes / 1024)
                    .clamp(1, 64)
                    .min((item.limit.saturating_mul(64) / self.limits.slice_limit).max(1));
                service::assign(
                    self.db,
                    &choice.work,
                    &entry,
                    item.epoch,
                    choice.oldest,
                    width as usize,
                )?;
            }
            // The successful claim's epoch is the tick returned by transition.
            Ok(Some(self.with_age(&item, item.epoch)?))
        })
    }

    pub fn yield_work(&self, lease: &Lease, progress: Progress) -> Result<()> {
        if !matches!(
            progress.reason.as_str(),
            "yielded" | "exhausted" | "missing_source" | "paused"
        ) {
            return Err("invalid yield reason".into());
        }
        atomic(self.db, || {
            let old = self.owned(lease)?;
            let (refs, values) = match progress.results {
                Some(results) => {
                    let (mut refs, values) = self.payloads(results)?;
                    refs.insert(0, old.manifest.refs[0].clone());
                    (refs, values)
                }
                None => (old.manifest.refs.clone(), Objects::new()),
            };
            let manifest = old.manifest.successor(
                progress.cursor,
                old.limit,
                progress.queue,
                progress.spans,
                refs,
            )?;
            let mut next = Item {
                manifest,
                ..old.clone()
            };
            self.transition(&mut next, &progress.reason, None)?;
            self.store(Some(&old), Some(&next), &values)
        })
    }

    pub fn finish(&self, lease: &Lease) -> Result<()> {
        atomic(self.db, || {
            self.store(Some(&self.owned(lease)?), None, &Objects::new())
        })
    }

    // Only the stopped, authenticated transition invokes this. Both
    // suppliers have published their own occurrence and visible result.
    // A cursor with different evidence never subsumes an earlier cursor.
    #[cfg(feature = "pyo3")]
    fn coalesce_check(&self, target: &str, source: &str) -> Result<bool> {
        if self.db.is_autocommit() || target == source {
            return Err("missing private consolidation transaction".into());
        }
        let Some(keep) = self.item(target)? else {
            return Ok(false);
        };
        let Some(fold) = self.item(source)? else {
            return Ok(false);
        };
        if [&keep, &fold]
            .iter()
            .any(|v| v.state != "ready" || v.manifest.queue != "check")
            || keep.manifest.refs[0] != fold.manifest.refs[0]
            || keep.allowance != fold.allowance
            || keep.waiting > fold.waiting
        {
            return Ok(false);
        }
        let equivalent = self
            .db
            .prepare_cached(
                "SELECT 1 FROM service_work a JOIN service_work b USING(evaluation)
             WHERE a.work=?1 AND b.work=?2 AND a.audit=0 AND b.audit=0
               AND NOT EXISTS(SELECT 1 FROM work_gaps WHERE work IN (?1,?2))
               AND NOT EXISTS(SELECT 1 FROM screen_roots WHERE owner=?2)
               AND EXISTS(SELECT 1 FROM service_recipient WHERE work=?2)
               AND NOT EXISTS(SELECT 1 FROM visible_order WHERE work=?2 AND delta IS NULL)
               AND NOT EXISTS(SELECT 1 FROM service_recipient r
                 LEFT JOIN service_recipient k ON k.work=?1 AND k.entry=r.entry
                 WHERE r.work=?2 AND (k.entry IS NULL OR k.born>r.born OR
                   (r.cursor IS NOT NULL AND k.cursor IS NOT r.cursor)))",
            )?
            .exists(params![target, source])?;
        if equivalent {
            self.store(Some(&fold), None, &Objects::new())?;
        }
        Ok(equivalent)
    }

    pub fn discard_ready(&self, id: &str) -> Result<bool> {
        atomic(self.db, || {
            if let Some(item) = self.item(id)? {
                if item.manifest.queue == "maintenance" && item.state != "leased" {
                    self.store(Some(&item), None, &Objects::new())?;
                    return Ok(true);
                }
            }
            Ok(false)
        })
    }

    pub fn interrupt(&self, lease: &Lease, failure: Option<String>) -> Result<()> {
        atomic(self.db, || {
            let mut item = self.owned(lease)?;
            let limit = item.limit;
            self.transition(&mut item, "interrupted", None)?;
            if let Some(reason) = failure {
                if reason == "execution_full" || limit == 1 && item.attempt > 1 {
                    item.state = "parked".into();
                    // Exclude a newly parked attempt from the same repair pass.
                    item.waiting = item.epoch;
                }
                if reason != "execution_full" {
                    item.limit = (limit / 2).max(1);
                }
                item.reason = reason;
            }
            self.change_state(&item, "leased")
        })
    }

    pub fn recover(&self) -> Result<Vec<String>> {
        atomic(self.db, || {
            let ids = self
                .db
                .prepare_cached("SELECT id FROM work_items WHERE state='leased' ORDER BY epoch,id")?
                .query_map([], |r| r.get::<_, String>(0))?
                .collect::<rusqlite::Result<Vec<_>>>()?;
            for id in &ids {
                let mut item = self.item(id)?.ok_or("missing leased obligation")?;
                self.transition(&mut item, "interrupted", None)?;
                self.change_state(&item, "leased")?;
            }
            Ok(ids)
        })
    }

    fn activate(&self, id: &str, tiers: u8) -> Result<bool> {
        atomic(self.db, || {
            let Some(mut item) = self.item(id)? else {
                return Ok(false);
            };
            if item.state != "parked" {
                return Ok(false);
            }
            let allowance = item.allowance;
            self.transition(&mut item, "activate", None)?;
            if item.state == "parked" {
                return Ok(false);
            }
            if tiers > 3 {
                return Err("invalid extra fuel tiers".into());
            }
            item.allowance = allowance.max(1 << tiers);
            self.change_state(&item, "parked")?;
            Ok(true)
        })
    }

    pub fn request_repair(&self, extra_tiers: u8) -> Result<(u64, Option<String>)> {
        if extra_tiers > 3 {
            return Err("invalid extra fuel tiers".into());
        }
        atomic(self.db, || {
            self.db
                .prepare_cached(
                    "INSERT OR REPLACE INTO work_repair SELECT 1,tick,-1,? FROM work_clock",
                )?
                .execute([extra_tiers])?;
            self.seal_repair()?;
            let count = self
                .db
                .prepare_cached("SELECT count(*) FROM work_items WHERE state='parked'")?
                .query_row([], |r| r.get(0))?;
            Ok((count, self.refill_repair()?))
        })
    }

    fn seal_repair(&self) -> Result<()> {
        self.db
            .prepare_cached(
                "INSERT OR REPLACE INTO continuation_checks
             SELECT 8,1,0,oeis_continuation(8,1,through,visited,tiers) FROM work_repair",
            )?
            .execute([])?;
        Ok(())
    }

    /// Parked transitions get a new waiting tick. Retrying a failed attempt
    /// therefore requires a subsequent, explicitly requested pass.
    pub fn refill_repair(&self) -> Result<Option<String>> {
        let (pending, valid): (bool, bool) = self
            .db
            .prepare_cached(
                "SELECT EXISTS(SELECT 1 FROM work_repair),
                  (SELECT oeis_continuation(8,1,through,visited,tiers) FROM work_repair)
                  IS (SELECT value FROM continuation_checks WHERE kind=8 AND key=1 AND part=0)",
            )?
            .query_row([], |r| Ok((r.get(0)?, r.get(1)?)))?;
        if !valid {
            return Err("damaged continuation repair pass".into());
        }
        if !pending {
            return Ok(None);
        }
        atomic(self.db, || {
            while !self.draining()? {
                let row = self
                    .db
                    .prepare_cached(
                        "SELECT id,waiting,tiers FROM work_repair CROSS JOIN work_items
                     WHERE state='parked' AND waiting>visited AND waiting<=through
                     ORDER BY waiting,id LIMIT 1",
                    )?
                    .query_row([], |r| {
                        Ok((r.get::<_, String>(0)?, r.get::<_, u64>(1)?, r.get(2)?))
                    })
                    .optional()?;
                let Some((id, tick, tiers)) = row else {
                    self.db.execute("DELETE FROM work_repair", [])?;
                    self.db
                        .execute("DELETE FROM continuation_checks WHERE kind=8", [])?;
                    return Ok(None);
                };
                let activated = match self.activate(&id, tiers) {
                    Ok(active) => active,
                    Err(Error::Pressure(_)) => {
                        if schedule::active(self.db)?.0 > 0 {
                            return Ok(None);
                        }
                        false
                    }
                    Err(error) => return Err(error),
                };
                self.db
                    .prepare_cached("UPDATE work_repair SET visited=?")?
                    .execute([tick])?;
                self.seal_repair()?;
                if activated {
                    return Ok(Some(id));
                }
            }
            Ok(None)
        })
    }

    #[allow(clippy::too_many_arguments)]
    pub fn update_load(
        &self,
        key: &str,
        pages: Vec<Page>,
        resolved: Vec<String>,
        gaps: Vec<Gap>,
        recipients: u64,
        unresolved: u64,
        reasons: String,
    ) -> Result<()> {
        atomic(self.db, || {
            let changed = !(pages.is_empty() && resolved.is_empty() && gaps.is_empty());
            if !pages.is_empty() {
                let mut add = self
                    .db
                    .prepare_cached("INSERT INTO work_pages VALUES(?,?,?)")?;
                let mut seal = self.db.prepare_cached(
                    "INSERT INTO continuation_checks VALUES(
                    3,?1,?2,oeis_continuation(3,?1,?2,?3))",
                )?;
                for (number, data) in pages {
                    add.execute(params![key, number, data])?;
                    seal.execute(params![key, number, data])?;
                }
            }
            if !resolved.is_empty() {
                let mut delete = self
                    .db
                    .prepare_cached("DELETE FROM work_gaps WHERE work=? AND entry=?")?;
                let mut release = self.db.prepare_cached(
                    "DELETE FROM continuation_checks WHERE kind=4 AND key=? AND part=?",
                )?;
                for entry in resolved {
                    if delete.execute(params![key, entry])? == 1
                        && release.execute(params![key, entry])? != 1
                    {
                        return Err("missing continuation gap".into());
                    }
                }
            }
            if !gaps.is_empty() {
                let mut insert = self
                    .db
                    .prepare_cached("INSERT OR REPLACE INTO work_gaps VALUES(?,?,?,?,?)")?;
                let mut seal = self.db.prepare_cached(
                    "INSERT OR REPLACE INTO continuation_checks VALUES(
                    4,?1,?2,oeis_continuation(4,?1,?2,?3,?4,?5))",
                )?;
                for (entry, number, reason, cursor) in gaps {
                    insert.execute(params![key, entry, number, reason, cursor])?;
                    seal.execute(params![key, entry, number, reason, cursor])?;
                }
            }
            if self
                .db
                .prepare_cached("UPDATE work_load SET recipients=?,unresolved=?,gaps=? WHERE id=?")?
                .execute(params![recipients, unresolved, reasons, key])?
                != 1
            {
                return Err("missing work reservation".into());
            }
            self.db
                .prepare_cached(
                    "INSERT OR REPLACE INTO continuation_checks VALUES(
                2,?1,0,oeis_continuation(2,?1,?2,?3,?4))",
                )?
                .execute(params![key, recipients, unresolved, reasons])?;
            if changed {
                self.check_storage()?;
            }
            Ok(())
        })
    }
}

#[cfg(feature = "pyo3")]
pub(super) use binding::backfill;
#[cfg(feature = "pyo3")]
pub use binding::register;

#[cfg(feature = "pyo3")]
mod binding {
    use super::*;
    use crate::discovery::store::{sqlite_error, Store};
    use pyo3::{
        exceptions::{PyBufferError, PyValueError},
        prelude::*,
    };

    pyo3::create_exception!(_native, WorkPressure, PyBufferError);
    pyo3::create_exception!(_native, StaleLease, PyValueError);

    fn failure(e: Error) -> PyErr {
        match e {
            Error::Sql(e) => sqlite_error(e),
            Error::Invalid(msg) => PyValueError::new_err(msg),
            Error::Pressure(msg) => WorkPressure::new_err(msg),
            Error::Stale(msg) => StaleLease::new_err(msg),
        }
    }

    /// This runs once on a verified private copy, before the first flow baseline.
    /// Use the same per-manifest accounting as a live submission.
    pub(crate) fn backfill(db: &Connection) -> PyResult<()> {
        let mut missing = db
            .prepare(
                "SELECT id,manifest FROM work_items WHERE NOT EXISTS(
             SELECT 1 FROM work_load WHERE id=work_items.id)",
            )
            .map_err(sqlite_error)?;
        let mut rows = missing.query([]).map_err(sqlite_error)?;
        while let Some(row) = rows.next().map_err(sqlite_error)? {
            let id: String = row.get(0).map_err(sqlite_error)?;
            let raw: Vec<u8> = row.get(1).map_err(sqlite_error)?;
            let item = Obligation::decode(&raw).map_err(PyValueError::new_err)?;
            let keys = item.refs.iter().map(Vec::as_slice).collect();
            Ledger::resize(db, &id, raw.len() as i64, keys, &Objects::new()).map_err(failure)?;
        }
        Ok(())
    }

    type Snapshot = (
        (String, Vec<u8>, String, Spans, u64, Vec<Vec<u8>>),
        (Option<String>, String, String, u64, u64, u64, u64, u64),
    );

    fn snapshot((l, age): (Lease, u64)) -> Snapshot {
        (
            (l.work_id, l.versions, l.queue, l.spans, l.cursor, l.results),
            (
                l.owner,
                l.state,
                l.reason,
                l.epoch,
                l.attempt,
                l.allowance,
                l.limit,
                age,
            ),
        )
    }

    #[pyclass(frozen)]
    struct WorkLimits(Limits);
    impl WorkLimits {
        fn run<T: Send>(
            &self,
            py: Python<'_>,
            store: &Store,
            f: impl FnOnce(Ledger<'_>) -> Result<T> + Send,
        ) -> PyResult<T> {
            py.detach(|| {
                store.with_db(|db| {
                    f(Ledger {
                        db,
                        limits: &self.0,
                    })
                    .map_err(failure)
                })
            })
        }
    }

    #[pymethods]
    impl WorkLimits {
        #[new]
        fn new(
            max_pending: u64,
            max_bytes: u64,
            slice_limit: u64,
            allowances: Vec<u64>,
        ) -> PyResult<Self> {
            if allowances.is_empty()
                || allowances.windows(2).any(|p| p[0] >= p[1])
                || [max_pending, max_bytes, slice_limit]
                    .iter()
                    .chain(&allowances)
                    .any(|&n| n == 0 || n > i64::MAX as u64)
            {
                return Err(PyValueError::new_err(
                    "expected positive limits and strictly increasing allowances",
                ));
            }
            Ok(Self(Limits {
                max_pending,
                max_bytes,
                slice_limit,
                allowances,
            }))
        }

        fn get(&self, py: Python<'_>, store: &Store, id: &str) -> PyResult<Option<Snapshot>> {
            self.run(py, store, |ledger| Ok(ledger.get(id)?.map(snapshot)))
        }
        fn active(&self, py: Python<'_>, store: &Store) -> PyResult<(u64, u64, bool)> {
            self.run(py, store, |l| l.active())
        }
        fn service_start(&self, py: Python<'_>, store: &Store) -> PyResult<bool> {
            self.run(py, store, |l| Ok(service::start(l.db)?))
        }
        #[allow(clippy::too_many_arguments)]
        fn service_open(
            &self,
            py: Python<'_>,
            store: &Store,
            work: &str,
            evaluation: &str,
            audit: bool,
            pages: Vec<(u64, Vec<String>)>,
            cursors: Vec<service::Cursor>,
        ) -> PyResult<()> {
            self.run(py, store, |l| {
                atomic(l.db, || {
                    service::open(l.db, work, evaluation, audit, pages, cursors)?;
                    Ok(())
                })
            })
        }
        #[allow(clippy::too_many_arguments)]
        fn service_commit(
            &self,
            py: Python<'_>,
            store: &Store,
            lease: Lease,
            elapsed: u64,
            beneficiaries: Vec<String>,
            settled: Vec<String>,
            pending: Vec<service::Cursor>,
        ) -> PyResult<()> {
            self.run(py, store, |l| {
                atomic(l.db, || {
                    l.owned(&lease)?;
                    service::commit(
                        l.db,
                        &lease.work_id,
                        lease.epoch,
                        elapsed,
                        beneficiaries,
                        settled,
                        pending,
                    )?;
                    Ok(())
                })
            })
        }
        fn ready_training(&self, py: Python<'_>, store: &Store) -> PyResult<u64> {
            self.run(py, store, |l| Ok(schedule::ready_training(l.db)?))
        }
        fn fresh_pending(&self, py: Python<'_>, store: &Store) -> PyResult<bool> {
            self.run(py, store, |l| Ok(schedule::fresh_pending(l.db)?))
        }
        fn record_intake(&self, py: Python<'_>, store: &Store, admitted: u64) -> PyResult<()> {
            self.run(py, store, |l| Ok(schedule::record_intake(l.db, admitted)?))
        }
        fn awaiting_service(&self, py: Python<'_>, store: &Store) -> PyResult<bool> {
            self.run(py, store, |l| Ok(schedule::awaiting_service(l.db)?))
        }
        fn training_room(
            &self,
            py: Python<'_>,
            store: &Store,
            idle: usize,
            queued: usize,
            refill: bool,
        ) -> PyResult<usize> {
            self.run(py, store, |l| {
                Ok(schedule::training_room(l.db, idle, queued, refill)?)
            })
        }
        #[allow(clippy::too_many_arguments)]
        fn submit(
            &self,
            py: Python<'_>,
            store: &Store,
            work_id: String,
            versions: Vec<u8>,
            spans: Spans,
            queue: String,
            cursor: u64,
            results: Vec<Vec<u8>>,
            execution_key: Option<Vec<u8>>,
            successor: bool,
            allowance: Option<u64>,
        ) -> PyResult<bool> {
            self.run(py, store, |l| {
                l.submit(Submission {
                    work_id,
                    versions,
                    spans,
                    queue,
                    cursor,
                    results,
                    execution_key,
                    successor,
                    allowance,
                })
            })
        }
        fn claim(
            &self,
            py: Python<'_>,
            store: &Store,
            owner: String,
            review: bool,
            only_review: Option<&str>,
        ) -> PyResult<Option<Snapshot>> {
            self.run(py, store, |l| {
                Ok(l.claim(owner, review, only_review)?.map(snapshot))
            })
        }
        #[allow(clippy::too_many_arguments)]
        fn yield_work(
            &self,
            py: Python<'_>,
            store: &Store,
            lease: Lease,
            cursor: u64,
            spans: Spans,
            results: Option<Vec<Vec<u8>>>,
            queue: String,
            reason: String,
        ) -> PyResult<()> {
            self.run(py, store, |l| {
                l.yield_work(
                    &lease,
                    Progress {
                        cursor,
                        spans,
                        results,
                        queue,
                        reason,
                    },
                )
            })
        }
        fn finish(&self, py: Python<'_>, store: &Store, lease: Lease) -> PyResult<()> {
            self.run(py, store, |l| l.finish(&lease))
        }
        fn interrupt(
            &self,
            py: Python<'_>,
            store: &Store,
            lease: Lease,
            failure: Option<String>,
        ) -> PyResult<()> {
            self.run(py, store, |l| l.interrupt(&lease, failure))
        }
        fn coalesce_check(
            &self,
            py: Python<'_>,
            store: &Store,
            target: &str,
            source: &str,
        ) -> PyResult<bool> {
            self.run(py, store, |l| l.coalesce_check(target, source))
        }
        fn discard_ready(&self, py: Python<'_>, store: &Store, id: &str) -> PyResult<bool> {
            self.run(py, store, |l| l.discard_ready(id))
        }
        fn recover(&self, py: Python<'_>, store: &Store) -> PyResult<Vec<String>> {
            self.run(py, store, |l| l.recover())
        }
        fn request_repair(
            &self,
            py: Python<'_>,
            store: &Store,
            extra_tiers: u8,
        ) -> PyResult<(u64, Option<String>)> {
            self.run(py, store, |l| l.request_repair(extra_tiers))
        }
        fn refill_repair(&self, py: Python<'_>, store: &Store) -> PyResult<Option<String>> {
            self.run(py, store, |l| l.refill_repair())
        }
        #[allow(clippy::too_many_arguments)]
        fn update_load(
            &self,
            py: Python<'_>,
            store: &Store,
            key: &str,
            pages: Vec<Page>,
            resolved: Vec<String>,
            gaps: Vec<Gap>,
            recipients: u64,
            unresolved: u64,
            reasons: String,
        ) -> PyResult<()> {
            self.run(py, store, |l| {
                l.update_load(key, pages, resolved, gaps, recipients, unresolved, reasons)
            })
        }
    }
    pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
        m.add("StaleLease", m.py().get_type::<StaleLease>())?;
        m.add("WorkPressure", m.py().get_type::<WorkPressure>())?;
        m.add_function(wrap_pyfunction!(schedule::service_priority, m)?)?;
        m.add_class::<WorkLimits>()
    }
}
