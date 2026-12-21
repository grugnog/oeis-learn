//! Only the owner writes this per-run, disposable LMDB. A read transaction
//! never spans a worker callback or computation.
use super::batch::{Mutation, Operation, Outcome};
use lmdb::{Database, Environment, EnvironmentFlags as Flags, Error, Transaction, WriteFlags};
use std::path::Path;

pub(super) struct Mirror {
    env: Environment,
    db: Database,
}

impl Mirror {
    pub fn open(dir: &Path, size: usize, reader: bool) -> lmdb::Result<Self> {
        let env = Environment::new()
            .set_map_size(size)
            .set_flags(
                Flags::NO_TLS
                    | if reader {
                        Flags::READ_ONLY
                    } else {
                        Flags::NO_SYNC
                    },
            )
            .open(dir)?;
        let db = env.open_db(None)?;
        Ok(Self { env, db })
    }

    pub fn get(&self, fp: &[u8], key: &[u8]) -> lmdb::Result<Option<Vec<u8>>> {
        let tx = self.env.begin_ro_txn()?;
        let row = match tx.get(self.db, &fp) {
            Err(Error::NotFound) => return Ok(None),
            result => result?,
        };
        // The full identity (including its length) must match even if two
        // clients deliberately use the same 16-byte index.
        Ok(row
            .strip_prefix(&(key.len() as u32).to_le_bytes())
            .and_then(|bytes| bytes.strip_prefix(key))
            .map(<[u8]>::to_vec))
    }

    pub fn invalidate(&self, requests: &[Mutation]) -> lmdb::Result<()> {
        let mut writes = requests
            .iter()
            .filter(|m| !matches!(m.op, Operation::Load))
            .peekable();
        if writes.peek().is_none() {
            return Ok(());
        }
        let mut tx = self.env.begin_rw_txn()?;
        for m in writes {
            match tx.del(self.db, &m.fp, None) {
                Err(Error::NotFound) => (),
                result => result?,
            }
        }
        tx.commit()
    }

    pub fn populate(&self, ops: &[Mutation], replies: &[Outcome]) -> lmdb::Result<()> {
        let mut tx = self.env.begin_rw_txn()?;
        // A later remove/repair in the same commit supersedes earlier loads.
        // The batch is bounded. Only the final state of each slot is visible.
        for (i, (m, r)) in ops.iter().zip(replies).enumerate() {
            if let Some(value) = &r.current {
                if ops[i + 1..].iter().any(|later| later.fp == m.fp) {
                    continue;
                }
                let mut row = Vec::with_capacity(4 + m.key.len() + value.len());
                row.extend_from_slice(&(m.key.len() as u32).to_le_bytes());
                row.extend_from_slice(&m.key);
                row.extend_from_slice(value);
                tx.put(self.db, &m.fp, &row, WriteFlags::empty())?;
            }
        }
        tx.commit()
    }

    pub fn clear(&self) -> lmdb::Result<()> {
        let mut tx = self.env.begin_rw_txn()?;
        tx.clear_db(self.db)?;
        tx.commit()
    }
}
