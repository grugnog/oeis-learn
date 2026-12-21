//! Persistence boundary for the private cache owner. No acknowledgement or
//! mirror update may escape until the entire SQLite transaction commits.

use rusqlite::{
    params,
    types::{ToSqlOutput, Value, ValueRef},
    Connection, TransactionBehavior,
};
use sha2::{Digest, Sha256};
use std::{path::Path, time::Duration};

pub(super) struct Store {
    db: Connection,
}

pub(super) struct Mutation {
    pub fp: Vec<u8>,
    pub key: Vec<u8>,
    pub op: Operation,
}

pub(super) enum Operation {
    Load,
    Put(Vec<u8>),
    Reject(Value),
}

pub(super) struct Outcome {
    pub conflict: bool,
    pub wrote: bool,
    // State at this request in batch order. A reader still validates the
    // entire envelope, including the per-stage evidence, before reuse.
    pub current: Option<Vec<u8>>,
}

impl Store {
    pub(super) fn open(path: &Path) -> Result<Self, String> {
        let db = Connection::open(path).map_err(|e| e.to_string())?;
        db.busy_timeout(Duration::from_secs(30))
            .map_err(|e| e.to_string())?;
        let mode: String = db
            .query_row("PRAGMA journal_mode=WAL", [], |r| r.get(0))
            .map_err(|e| e.to_string())?;
        if mode != "wal" {
            return Err("tested cache requires SQLite WAL".into());
        }
        // All readers go through this owner. Keep a second writer from
        // silently invalidating LMDB between two committed batches.
        db.execute_batch(
            "PRAGMA locking_mode=EXCLUSIVE;
             PRAGMA synchronous=FULL;
             BEGIN EXCLUSIVE;
             CREATE TABLE IF NOT EXISTS completed(
                fingerprint BLOB NOT NULL, identity BLOB NOT NULL, value BLOB NOT NULL,
                PRIMARY KEY(fingerprint,identity)) WITHOUT ROWID;
             COMMIT;",
        )
        .map_err(|e| e.to_string())?;
        Ok(Self { db })
    }

    pub(super) fn apply(&mut self, ops: &[Mutation]) -> Result<Vec<Outcome>, String> {
        // Reject a broken envelope before doing any work in SQLite.
        for op in ops {
            if op.fp.len() != 16 || op.key.is_empty() {
                return Err("invalid tested cache identity".into());
            }
            if let Operation::Put(packed) = &op.op {
                if packed.len() <= 32
                    || Sha256::new()
                        .chain_update(&op.key)
                        .chain_update(&packed[32..])
                        .finalize()[..]
                        != packed[..32]
                {
                    return Err("invalid tested cache checksum".into());
                }
            }
        }
        self.commit(ops).map_err(|e| e.to_string())
    }

    fn commit(&mut self, ops: &[Mutation]) -> rusqlite::Result<Vec<Outcome>> {
        let behavior = if ops.iter().all(|m| matches!(m.op, Operation::Load)) {
            TransactionBehavior::Deferred
        } else {
            TransactionBehavior::Immediate
        };
        let tx = self.db.transaction_with_behavior(behavior)?;
        let mut replies = Vec::with_capacity(ops.len());
        {
            let mut put = tx.prepare_cached(
                "INSERT INTO completed VALUES(?,?,?)
                 ON CONFLICT(fingerprint,identity) DO UPDATE SET value=excluded.value
                 WHERE length(completed.value)=0",
            )?;
            let mut get = tx
                .prepare_cached("SELECT value FROM completed WHERE fingerprint=? AND identity=?")?;
            let mut reject = tx.prepare_cached(
                "DELETE FROM completed WHERE fingerprint=? AND identity=? AND value=?",
            )?;
            for Mutation { fp, key, op } in ops {
                match op {
                    Operation::Put(value) => {
                        if put.execute(params![fp, key, value])? == 1 {
                            replies.push(Outcome {
                                conflict: false,
                                wrote: true,
                                current: Some(value.clone()),
                            });
                            continue;
                        }
                    }
                    Operation::Reject(observed) => {
                        reject.execute(params![fp, key, observed])?;
                    }
                    Operation::Load => {}
                }
                let mut reply = Outcome {
                    conflict: false,
                    wrote: false,
                    current: None,
                };
                let mut rows = get.query([fp, key])?;
                if let Some(row) = rows.next()? {
                    let observed = row.get_ref(0)?;
                    match observed {
                        ValueRef::Blob(data) if !matches!(op, Operation::Put(incoming) if data != incoming) =>
                        {
                            reply.current = Some(data.to_vec());
                        }
                        // A late rejection may delete only the exact observed value.
                        _ if matches!(op, Operation::Reject(_)) => {}
                        _ => {
                            // Preserve the SQL storage class, even for malformed text.
                            reject.execute(params![fp, key, ToSqlOutput::Borrowed(observed)])?;
                            reply.conflict = true;
                        }
                    }
                }
                replies.push(reply);
            }
        }
        tx.commit()?;
        Ok(replies)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{fs, path::PathBuf};

    struct Temp(PathBuf);
    impl Temp {
        fn new() -> Self {
            let path = std::env::temp_dir().join(format!("oeis-writer-{}", rand::random::<u64>()));
            fs::create_dir(&path).unwrap();
            Self(path)
        }
        fn file(&self) -> PathBuf {
            self.0.join("tested-v2.sqlite")
        }
    }
    impl Drop for Temp {
        fn drop(&mut self) {
            fs::remove_dir_all(&self.0).unwrap();
        }
    }

    fn pack(key: &[u8], data: &[u8]) -> Vec<u8> {
        let mut packed = Sha256::digest([key, data].concat()).to_vec();
        packed.extend_from_slice(data);
        packed
    }

    // Deliberately make every fingerprint collide.
    fn op(key: &[u8], op: Operation) -> Mutation {
        Mutation {
            fp: vec![1; 16],
            key: key.to_vec(),
            op,
        }
    }

    fn put(key: &[u8], data: &[u8]) -> Mutation {
        op(key, Operation::Put(pack(key, data)))
    }

    #[test]
    fn batch_preserves_conflicts_repair_and_durability() {
        let tmp = Temp::new();
        let mut store = Store::open(&tmp.file()).unwrap();
        let settings: (String, i64, i64) = store.db.query_row(
            "SELECT journal_mode, synchronous, timeout FROM pragma_journal_mode, pragma_synchronous, pragma_busy_timeout",
            [], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
        ).unwrap();
        assert_eq!(settings, ("wal".into(), 2, 30_000));
        let replies = store
            .apply(&[
                put(b"x", b"1"),
                put(b"y", b"2"),
                put(b"x", b"1"),
                put(b"x", b"3"),
                put(b"x", b"4"),
                op(b"x", Operation::Reject(pack(b"x", b"1").into())),
            ])
            .unwrap();
        assert_eq!(replies.len(), 6);
        assert!(replies[0].wrote);
        assert!(!replies[2].wrote && !replies[2].conflict);
        assert!(replies[3].conflict && replies[3].current.is_none());
        assert_eq!(replies[5].current, Some(pack(b"x", b"4")));
        drop(store);
        let check = Connection::open(tmp.file()).unwrap();
        let actual = check
            .prepare("SELECT value FROM completed ORDER BY identity")
            .unwrap()
            .query_map([], |r| r.get::<_, Vec<u8>>(0))
            .unwrap()
            .collect::<rusqlite::Result<Vec<_>>>()
            .unwrap();
        assert_eq!(actual, [pack(b"x", b"4"), pack(b"y", b"2")]);
    }

    #[test]
    fn empty_and_malformed_rows_are_repaired_conditionally() {
        let tmp = Temp::new();
        let mut store = Store::open(&tmp.file()).unwrap();
        for (key, v) in [
            (b"x", Value::Blob(vec![])),
            (b"y", Value::Text("broken".into())),
        ] {
            store
                .db
                .execute(
                    "INSERT INTO completed VALUES(?,?,?)",
                    params![vec![1u8; 16], key, v],
                )
                .unwrap();
        }
        let rows = store
            .apply(&[
                put(b"x", b"1"),
                op(b"y", Operation::Reject(Value::Text("broken".into()))),
                put(b"y", b"2"),
            ])
            .unwrap();
        assert!(rows[0].wrote && rows[2].wrote);
        assert_eq!(rows[0].current, Some(pack(b"x", b"1")));
        assert!(rows[1].current.is_none());
    }

    #[test]
    fn loads_distinguish_absence_malformed_sql_and_unverified_blobs() {
        let tmp = Temp::new();
        let mut store = Store::open(&tmp.file()).unwrap();
        for (key, v) in [(b"x", Value::Blob(vec![1])), (b"y", Value::Integer(7))] {
            store
                .db
                .execute(
                    "INSERT INTO completed VALUES(?,?,?)",
                    params![vec![1u8; 16], key, v],
                )
                .unwrap();
        }
        let rows = store
            .apply(&[
                op(b"x", Operation::Load),
                op(b"y", Operation::Load),
                op(b"y", Operation::Load),
            ])
            .unwrap();
        assert_eq!(rows[0].current, Some(vec![1]));
        assert!(rows[1].conflict && rows[1].current.is_none());
        assert!(!rows[2].conflict && rows[2].current.is_none());
    }

    #[test]
    fn owner_blocks_competing_writes_even_on_reopen() {
        let tmp = Temp::new();
        for _ in 0..2 {
            let mut store = Store::open(&tmp.file()).unwrap();
            let peer = Connection::open(tmp.file()).unwrap();
            peer.busy_timeout(Duration::ZERO).unwrap();
            let error = peer.execute_batch("BEGIN IMMEDIATE").unwrap_err();
            assert_eq!(
                error.sqlite_error_code(),
                Some(rusqlite::ErrorCode::DatabaseBusy)
            );
            store.apply(&[put(b"x", b"1")]).unwrap();
            drop(store);
            peer.execute_batch("BEGIN IMMEDIATE; ROLLBACK").unwrap();
        }
    }

    #[test]
    fn failed_batch_rolls_back_and_writer_can_be_reused() {
        let tmp = Temp::new();
        let mut store = Store::open(&tmp.file()).unwrap();
        assert!(store
            .apply(&[put(b"x", b"1"), op(b"y", Operation::Put(pack(b"x", b"1")))])
            .is_err());
        store
            .db
            .execute_batch(
                "CREATE TRIGGER stop BEFORE INSERT ON completed
            WHEN NEW.identity=x'79' BEGIN SELECT RAISE(ABORT, 'injected'); END;",
            )
            .unwrap();
        assert!(store.apply(&[put(b"x", b"1"), put(b"y", b"2")]).is_err());
        let rows = store.apply(&[put(b"x", b"3")]).unwrap();
        assert!(rows[0].wrote && !rows[0].conflict);
    }

    #[test]
    fn mirror_publishes_only_final_committed_slots() {
        use crate::cache_trial::mirror::Mirror;
        let tmp = Temp::new();
        let mut store = Store::open(&tmp.file()).unwrap();
        let mirror = Mirror::open(&tmp.0, 1 << 20, false).unwrap();
        let fp = [1; 16];
        let apply = |store: &mut Store, ops: &[Mutation]| {
            mirror.invalidate(ops).unwrap();
            let replies = store.apply(ops).unwrap();
            mirror.populate(ops, &replies).unwrap();
        };
        apply(&mut store, &[put(b"x", b"1"), put(b"y", b"2")]);
        assert_eq!(mirror.get(&fp, b"x").unwrap(), None);
        assert_eq!(mirror.get(&fp, b"y").unwrap(), Some(pack(b"y", b"2")));
        apply(
            &mut store,
            &[
                op(b"y", Operation::Load),
                op(b"y", Operation::Reject(pack(b"y", b"2").into())),
            ],
        );
        assert_eq!(mirror.get(&fp, b"y").unwrap(), None);
        apply(&mut store, &[op(b"x", Operation::Load)]);
        assert_eq!(mirror.get(&fp, b"x").unwrap(), Some(pack(b"x", b"1")));
        mirror.clear().unwrap();
        assert_eq!(mirror.get(&fp, b"x").unwrap(), None);
        assert!(store.apply(&[op(b"x", Operation::Load)]).unwrap()[0]
            .current
            .is_some());
    }
}
