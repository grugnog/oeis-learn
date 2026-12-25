//! Exact cross-slice executions. The durable evidence, cursors and active
//! visible answers live with the publisher. These derived pages let a
//! different worker consume a comparison, probe or sibling's earlier call.
//! Only the current signed-index page is decoded during an ordered scan.
use super::{reusable, Execution, ExecutionOwner, Ledger};
use crate::identity;
use rusqlite::{params, Connection, OptionalExtension, TransactionBehavior};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs::{File, OpenOptions},
    path::{Path, PathBuf},
    sync::Arc,
    time::Duration,
};

const CACHE_BYTES: i64 = 128 << 20;
type Result<T> = std::result::Result<T, String>;

type LiveOwners = Arc<dyn Fn(Vec<String>) -> Result<Vec<String>> + Send + Sync>;

#[derive(Clone)]
pub(super) struct Scope {
    path: PathBuf,
    work: String,
    live: Option<LiveOwners>,
}

pub(super) struct Pages {
    db: Connection,
    binding: String,
    bucket: Option<String>,
    answers: BTreeMap<(String, u64), Execution>,
    dirty: bool,
}

// Canonical decimal strings partition signed indices into pages of 100.
// Index equality and exact limits are still checked within every page.
fn bucket(index: &str) -> &str {
    &index[..index.len().saturating_sub(2)]
}

fn lock(path: &Path) -> Result<File> {
    let file = OpenOptions::new()
        .create(true)
        .append(true)
        .open(path)
        .map_err(|e| e.to_string())?;
    file.lock().map_err(|e| e.to_string())?;
    Ok(file)
}

fn sql(error: rusqlite::Error) -> String {
    format!("execution page store: {error}")
}

impl Pages {
    fn open(scope: &Scope, key: &[u8], binding: String) -> Result<Self> {
        let mut db = Connection::open(&scope.path).map_err(sql)?;
        db.busy_timeout(Duration::from_secs(30)).map_err(sql)?;
        if db
            .query_row("PRAGMA user_version", [], |r| r.get::<_, i64>(0))
            .map_err(sql)?
            == 0
        {
            let _init = lock(&scope.path.with_extension("init.lock"))?;
            db.execute_batch("
                PRAGMA journal_mode=WAL;
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS programs(id TEXT PRIMARY KEY, binding BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS owners(
                    id TEXT REFERENCES programs ON DELETE CASCADE, work TEXT, PRIMARY KEY(id,work)
                ) WITHOUT ROWID;
                CREATE INDEX IF NOT EXISTS work_owners ON owners(work);
                CREATE TABLE IF NOT EXISTS pages(
                    id TEXT REFERENCES programs ON DELETE CASCADE, bucket TEXT, data BLOB, seal TEXT,
                    PRIMARY KEY(id,bucket)
                ) WITHOUT ROWID;
                CREATE TABLE IF NOT EXISTS usage(singleton INTEGER PRIMARY KEY, bytes INTEGER);
                INSERT OR IGNORE INTO usage VALUES(1,0);
                CREATE TRIGGER IF NOT EXISTS bind_program AFTER INSERT ON programs BEGIN
                    UPDATE usage SET bytes=bytes+length(new.binding)+128;
                END;
                CREATE TRIGGER IF NOT EXISTS forget_program AFTER DELETE ON programs BEGIN
                    UPDATE usage SET bytes=bytes-length(old.binding)-128;
                END;
                CREATE TRIGGER IF NOT EXISTS pin_execution AFTER INSERT ON owners BEGIN
                    UPDATE usage SET bytes=bytes+length(new.work)+128;
                END;
                CREATE TRIGGER IF NOT EXISTS release_execution AFTER DELETE ON owners BEGIN
                    UPDATE usage SET bytes=bytes-length(old.work)-128;
                END;
                CREATE TRIGGER IF NOT EXISTS charge AFTER INSERT ON pages BEGIN
                    UPDATE usage SET bytes=bytes+length(new.data)+length(new.bucket)+128;
                END;
                CREATE TRIGGER IF NOT EXISTS release AFTER DELETE ON pages BEGIN
                    UPDATE usage SET bytes=bytes-length(old.data)-length(old.bucket)-128;
                END;
                PRAGMA user_version=1;
                COMMIT;").map_err(sql)?;
        }
        db.execute_batch(
            "PRAGMA foreign_keys=ON; PRAGMA recursive_triggers=ON; PRAGMA synchronous=NORMAL;",
        )
        .map_err(sql)?;
        let tx = db
            .transaction_with_behavior(TransactionBehavior::Immediate)
            .map_err(sql)?;
        tx.execute(
            "INSERT OR IGNORE INTO programs VALUES(?,?)",
            params![binding, key],
        )
        .map_err(sql)?;
        let saved: Vec<u8> = tx
            .query_row("SELECT binding FROM programs WHERE id=?", [&binding], |r| {
                r.get(0)
            })
            .map_err(sql)?;
        identity::digest(key, Some(&saved))?;
        tx.execute(
            "INSERT OR IGNORE INTO owners VALUES(?,?)",
            params![binding, scope.work],
        )
        .map_err(sql)?;
        let bytes: i64 = tx
            .query_row("SELECT bytes FROM usage", [], |r| r.get(0))
            .map_err(sql)?;
        if bytes > CACHE_BYTES {
            // Never evict an outstanding dependency, including a parked
            // stream or a different pending batch of the same evaluation.
            // Ask the worker's existing reader about small batches. Opening
            // its WAL with a second SQLite library can drop POSIX locks.
            let mut cursor = String::new();
            loop {
                let owners: Vec<String> = tx.prepare(
                    "SELECT DISTINCT work FROM owners WHERE work>? AND work!=? ORDER BY work LIMIT 256"
                ).map_err(sql)?.query_map(params![cursor, scope.work], |row| row.get(0))
                    .map_err(sql)?.collect::<std::result::Result<_, _>>().map_err(sql)?;
                let Some(last) = owners.last() else { break };
                cursor = last.clone();
                let candidates = serde_json::to_string(&owners).map_err(|e| e.to_string())?;
                let live = match &scope.live {
                    Some(lookup) => lookup(owners)?,
                    None => Vec::new(),
                };
                let active = serde_json::to_string(&live).map_err(|e| e.to_string())?;
                if tx
                    .execute(
                        "DELETE FROM owners WHERE work IN (SELECT value FROM json_each(?))
                        AND work NOT IN (SELECT value FROM json_each(?))",
                        params![candidates, active],
                    )
                    .map_err(sql)?
                    > 0
                {
                    break;
                }
            }
            tx.execute("DELETE FROM programs WHERE rowid IN
                (SELECT rowid FROM programs WHERE id NOT IN (SELECT id FROM owners) ORDER BY rowid LIMIT 256)", []).map_err(sql)?;
        }
        tx.commit().map_err(sql)?;
        Ok(Self {
            db,
            binding,
            bucket: None,
            answers: BTreeMap::new(),
            dirty: false,
        })
    }

    fn seal(&self, bucket: &str, data: &[u8]) -> Result<String> {
        identity::digest(
            &identity::encode(
                "execution-page/v1",
                &[self.binding.as_bytes(), bucket.as_bytes(), data],
            )?,
            None,
        )
    }

    fn flush(&mut self) -> Result<()> {
        if self.dirty {
            let key = self.bucket.as_deref().expect("dirty page has a key");
            let data = serde_json::to_vec(
                &self
                    .answers
                    .iter()
                    .map(|((_, fuel), answer)| (fuel, answer))
                    .collect::<Vec<_>>(),
            )
            .map_err(|e| e.to_string())?;
            let seal = self.seal(key, &data)?;
            self.db
                .execute(
                    "INSERT OR REPLACE INTO pages VALUES(?,?,?,?)",
                    params![self.binding, key, data, seal],
                )
                .map_err(sql)?;
            self.dirty = false;
        }
        Ok(())
    }

    fn load(&mut self, index: &str) -> Result<()> {
        let key = bucket(index);
        if self.bucket.as_deref() == Some(key) {
            return Ok(());
        }
        self.flush()?;
        self.answers.clear();
        self.bucket = Some(key.into());
        let row: Option<(Vec<u8>, String)> = self
            .db
            .query_row(
                "SELECT data,seal FROM pages WHERE id=? AND bucket=?",
                params![self.binding, key],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .optional()
            .map_err(sql)?;
        if let Some((data, seal)) = row {
            if self.seal(key, &data)? != seal {
                return Err("damaged execution page".into());
            }
            let rows: Vec<(u64, Execution)> =
                serde_json::from_slice(&data).map_err(|e| e.to_string())?;
            for (fuel, answer) in rows {
                identity::decimal(&answer.index)?;
                if !reusable(&answer)
                    || bucket(&answer.index) != key
                    || self
                        .answers
                        .insert((answer.index.clone(), fuel), answer)
                        .is_some()
                {
                    return Err("conflicting execution page".into());
                }
            }
        }
        Ok(())
    }
}

impl ExecutionOwner {
    #[cfg(feature = "pyo3")]
    pub(crate) fn share(&self, path: &str, work: &str, live: Option<LiveOwners>) -> Result<()> {
        if path.is_empty() || work.is_empty() {
            return Err("missing execution store identity".into());
        }
        self.ledger.lock().unwrap().scope = Some(Scope {
            path: path.into(),
            work: work.into(),
            live,
        });
        Ok(())
    }

    /// Acquire lock stripes in a global order for two-sided comparisons.
    /// SQLite owns only short page writes, never a guest call.
    pub(crate) fn with_pages<T>(
        &self,
        other: Option<&Self>,
        run: impl FnOnce() -> Result<T>,
    ) -> Result<T> {
        let scope = self.ledger.lock().unwrap().scope.clone();
        let Some(scope) = scope else { return run() };
        let mut owners = vec![self];
        if let Some(left) = other.filter(|left| left.identity() != self.identity()) {
            owners.push(left);
        }
        let bindings = owners
            .iter()
            .map(|o| identity::digest(o.identity(), None))
            .collect::<Result<Vec<_>>>()?;
        let stripes: BTreeSet<_> = bindings.iter().map(|id| &id[..2]).collect();
        let _locks = stripes
            .iter()
            .map(|stripe| lock(&scope.path.with_extension(format!("{stripe}.lock"))))
            .collect::<Result<Vec<_>>>()?;
        for (owner, binding) in owners.iter().zip(bindings) {
            let pages = Pages::open(&scope, owner.identity(), binding)?;
            let mut ledger = owner.ledger.lock().unwrap();
            ledger.pages = Some(pages);
            ledger.page_error = None;
        }
        let result = run();
        for owner in owners {
            let mut ledger = owner.ledger.lock().unwrap();
            if let Some(mut pages) = ledger.pages.take() {
                pages.flush()?;
            }
            if let Some(error) = ledger.page_error.take() {
                return Err(error);
            }
        }
        result
    }

    pub(super) fn invoke(
        &self,
        ledger: &mut Ledger,
        index: &str,
        fuel: u64,
    ) -> (Execution, u64, bool) {
        let Some(pages) = ledger.pages.as_mut() else {
            let (answer, used) = self.prepared.execute_budget(index, fuel);
            return (answer, used, true);
        };
        if let Err(error) = pages.load(index) {
            ledger.page_error = Some(error);
        }
        if ledger.page_error.is_some() {
            return (
                Execution {
                    index: index.into(),
                    outcome: "worker_failure".into(),
                    value: None,
                },
                0,
                false,
            );
        }
        let key = (index.to_owned(), fuel);
        if let Some(answer) = pages.answers.get(&key) {
            ledger.stats.hits += 1;
            return (answer.clone(), 0, false);
        }
        let (answer, used) = self.prepared.execute_budget(index, fuel);
        if reusable(&answer) {
            pages.dirty = true;
            pages.answers.insert(key, answer.clone());
        }
        (answer, used, true)
    }

    /// Compare or observe the base allowance. No optional prediction may
    /// masquerade as an ordered attempt, even when it fills the same page.
    fn auxiliary(&self, index: &str) -> (Execution, u64, bool) {
        let mut ledger = self.ledger.lock().unwrap();
        if let Some(answer) = ledger.results.get(index) {
            return (answer.clone(), 0, false);
        }
        let (answer, used, called) = self.invoke(&mut ledger, index, self.prepared.rules.fuel);
        // Standalone, in-process consumers have no durable page backing.
        if ledger.pages.is_none() && reusable(&answer) {
            ledger.results.insert(index.into(), answer.clone());
        }
        (answer, used, called)
    }

    pub(crate) fn compare(&self, index: &str, accounting: &Self) -> Execution {
        let (answer, used, called) = self.auxiliary(index);
        let mut ledger = accounting.ledger.lock().unwrap();
        ledger.stats.comparison_calls += u64::from(called);
        ledger.stats.comparison_fuel = ledger.stats.comparison_fuel.saturating_add(used);
        answer
    }

    #[cfg(feature = "pyo3")]
    pub(crate) fn predict(&self, index: &str) -> (Execution, bool) {
        let (answer, _, called) = self.auxiliary(index);
        (answer, called)
    }
}
